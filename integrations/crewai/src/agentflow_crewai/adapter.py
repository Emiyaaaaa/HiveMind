"""Run an existing CrewAI crew on Hivemind's adapter surface."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import AsyncExitStack
from importlib import import_module
from inspect import signature
from typing import Any

from app.adapters.adapter_tools import open_tool_surface
from app.adapters.base import AdapterContext, AdapterResult, OrchestratorAdapter
from app.core.logging import get_logger
from app.models.run import RunStatus

from agentflow_crewai.tools import build_tools, inject_tools

logger = get_logger("adapter.crewai")

DEFAULT_NODE = "crewai"
_PROMPT_KEYS = ("prompt", "message", "text", "input", "task", "topic")


class CrewAIAdapter(OrchestratorAdapter):
    """Load a trusted Crew factory and translate one kickoff into one step."""

    name = "crewai"

    async def run(self, ctx: AdapterContext) -> AdapterResult:
        config = ctx.agent_config
        step_index = ctx.step_index_base
        node = str(config.get("node") or DEFAULT_NODE)
        prompt = prompt_from_input(ctx.input)
        started = time.monotonic()

        await ctx.emit_step_started(index=step_index, node=node)
        await ctx.emit_message(role="user", content=prompt, step_index=step_index)

        try:
            async with AsyncExitStack() as stack:
                bridged_tools: list[Any] = []
                if uses_agentflow_tools(config):
                    surface = await stack.enter_async_context(open_tool_surface(config))
                    if surface.tools:
                        bridged_tools = build_tools(
                            surface,
                            ctx,
                            step_index=step_index,
                            loop=asyncio.get_running_loop(),
                        )

                crew = load_crew(config.get("crew_factory"), bridged_tools=bridged_tools)
                result = await crew.kickoff_async(inputs=kickoff_inputs(ctx))
                result = await consume_stream(ctx, step_index, result)

            output = adapter_output(result)
            emitted: list[str] = []
            for task in output.get("tasks") or []:
                content = str(task.get("raw") or "")
                if not content:
                    continue
                emitted.append(content)
                await ctx.emit_message(
                    role="assistant",
                    content=content,
                    name=str(task.get("name") or "") or None,
                    step_index=step_index,
                )
            reply = str(output.get("reply") or "")
            if reply and reply not in emitted:
                await ctx.emit_message(role="assistant", content=reply, step_index=step_index)

            metrics = usage_metrics(result, started_at=started)
            await ctx.emit_step_completed(
                index=step_index,
                node=node,
                output=output,
                **metrics,
            )
            return AdapterResult(status=RunStatus.SUCCEEDED, output=output)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("crewai_run_failed", run_id=ctx.run_id)
            error = str(exc) or type(exc).__name__
            await ctx.emit_step_failed(index=step_index, node=node, error=error)
            return AdapterResult(status=RunStatus.FAILED, error=error)


def uses_agentflow_tools(config: dict[str, Any]) -> bool:
    return bool(config.get("tools") or config.get("mcp_auto_register"))


def load_crew(reference: Any, *, bridged_tools: list[Any]) -> Any:
    """Load ``module:factory`` from trusted worker code and create a Crew."""
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("crew_factory must be a non-empty 'module:factory' string")

    module_name, separator, factory_name = reference.strip().partition(":")
    if not separator or not module_name or not factory_name:
        raise ValueError("crew_factory must use the 'module:factory' format")

    factory = getattr(import_module(module_name), factory_name, None)
    if not callable(factory):
        raise TypeError(f"crew_factory {reference!r} is not callable")

    kwargs: dict[str, Any] = {}
    if bridged_tools and "agentflow_tools" in signature(factory).parameters:
        kwargs["agentflow_tools"] = bridged_tools

    crew = factory(**kwargs)
    if not hasattr(crew, "kickoff_async"):
        raise TypeError("crew_factory must return an object with kickoff_async()")
    return inject_tools(crew, bridged_tools)


def prompt_from_input(run_input: dict[str, Any]) -> str:
    for key in _PROMPT_KEYS:
        if key in run_input:
            value = run_input[key]
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return json.dumps(run_input, ensure_ascii=False)


def kickoff_inputs(ctx: AdapterContext) -> dict[str, Any]:
    """Turn run input into CrewAI interpolation values and seed thread history."""
    inputs: dict[str, Any] = {}
    for key, value in ctx.input.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            inputs[key] = value
        else:
            inputs[key] = json.dumps(value, ensure_ascii=False)
    if "prompt" not in inputs:
        inputs["prompt"] = prompt_from_input(ctx.input)

    history = format_history(ctx.thread_messages)
    if not history:
        return inputs

    inputs.setdefault("history", history)
    if "prompt" not in ctx.input and isinstance(inputs.get("prompt"), str):
        inputs["prompt"] = _with_history(inputs["prompt"], history)
    for key in _PROMPT_KEYS:
        if key in ctx.input and isinstance(inputs.get(key), str):
            inputs[key] = _with_history(inputs[key], history)
    return inputs


def _with_history(text: str, history: str) -> str:
    if not text or history in text:
        return text
    return f"{history}\n\n{text}"


def format_history(messages: list[dict[str, Any]] | None) -> str:
    if not messages:
        return ""
    lines: list[str] = []
    for message in messages:
        content = str(message.get("content") or "").strip()
        if not content:
            continue
        role = str(message.get("role") or "user")
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


async def consume_stream(ctx: AdapterContext, step_index: int, result: Any) -> Any:
    """Drain a streaming kickoff, forwarding chunks as token deltas."""
    if result is None or not hasattr(result, "__aiter__") or hasattr(result, "raw"):
        return result

    async for chunk in result:
        text = chunk_text(chunk)
        if text:
            await ctx.emit_token_delta(step_index=step_index, delta=text)

    final = getattr(result, "result", None)
    if final is None:
        raise RuntimeError("CrewAI stream ended without a final result")
    return final


def chunk_text(chunk: Any) -> str:
    if isinstance(chunk, str):
        return chunk
    for attr in ("content", "text", "delta", "chunk"):
        value = getattr(chunk, attr, None)
        if isinstance(value, str) and value:
            return value
    return ""


def adapter_output(result: Any) -> dict[str, Any]:
    raw = str(getattr(result, "raw", "") or "")
    tasks: list[dict[str, Any]] = []
    for task in getattr(result, "tasks_output", None) or []:
        content = str(getattr(task, "raw", "") or "")
        if not content:
            continue
        name = str(getattr(task, "name", "") or getattr(task, "agent", "") or "")
        tasks.append({"name": name, "raw": content})

    reply = raw or (tasks[-1]["raw"] if tasks else "")
    output: dict[str, Any] = {"reply": reply}
    if tasks:
        output["tasks"] = tasks
    json_dict = getattr(result, "json_dict", None)
    if isinstance(json_dict, dict):
        output["json"] = json_dict
    return output


def usage_metrics(result: Any, *, started_at: float) -> dict[str, Any]:
    usage = getattr(result, "token_usage", None)
    metrics: dict[str, Any] = {"latency_ms": int((time.monotonic() - started_at) * 1000)}
    if usage is None:
        return metrics
    metrics["tokens_in"] = int(getattr(usage, "prompt_tokens", 0) or 0)
    metrics["tokens_out"] = int(getattr(usage, "completion_tokens", 0) or 0)
    requests = getattr(usage, "successful_requests", None)
    if requests is not None:
        metrics["requests"] = int(requests or 0)
    return metrics
