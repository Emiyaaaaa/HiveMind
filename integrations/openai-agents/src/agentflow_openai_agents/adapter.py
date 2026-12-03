"""Run an existing OpenAI Agents SDK agent on Hivemind's adapter surface."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import AsyncExitStack
from importlib import import_module
from inspect import signature
from typing import Any

from agents import Agent, ItemHelpers, RunConfig, Runner
from agents.stream_events import (
    AgentUpdatedStreamEvent,
    RawResponsesStreamEvent,
    RunItemStreamEvent,
)
from app.adapters.adapter_tools import open_tool_surface
from app.adapters.base import AdapterContext, AdapterResult, OrchestratorAdapter
from app.core.logging import get_logger
from app.models.run import RunStatus

from agentflow_openai_agents.tools import attach_tools, build_function_tools

logger = get_logger("adapter.openai_agents")

DEFAULT_NODE = "openai_agents"
_TEXT_DELTA = "response.output_text.delta"
_REASONING_DELTAS = frozenset(
    {
        "response.reasoning_text.delta",
        "response.reasoning_summary_text.delta",
    }
)


class OpenAIAgentsAdapter(OrchestratorAdapter):
    """Load a trusted Agent factory and translate one streamed run."""

    name = "openai-agents"

    async def run(self, ctx: AdapterContext) -> AdapterResult:
        config = ctx.agent_config
        node = str(config.get("node") or DEFAULT_NODE)
        prompt = prompt_from_input(ctx.input)
        session = _RunSession(
            ctx=ctx,
            node=node,
            step_index_base=ctx.step_index_base,
            per_agent_steps=bool(config.get("per_agent_steps", False)),
            stream_tokens=bool(config.get("stream_tokens", True)),
        )
        bridged_failure: list[str] = []

        try:
            async with AsyncExitStack() as stack:
                bridged_tools: list[Any] = []
                bridged_names: frozenset[str] = frozenset()
                if uses_agentflow_tools(config):
                    surface = await stack.enter_async_context(open_tool_surface(config))
                    if surface.tools:
                        bridged_tools, bridged_names = build_function_tools(
                            surface,
                            ctx,
                            step_index=session.current_step_index,
                            on_tool_error=bridged_failure.append,
                        )

                agent = load_agent(config.get("agent_factory"), bridged_tools=bridged_tools)
                if not config.get("node"):
                    session.node = str(getattr(agent, "name", None) or DEFAULT_NODE)

                await session.begin_step(session.node)
                await session.emit_user_prompt(prompt)
                result = Runner.run_streamed(
                    agent,
                    input=build_run_input(prompt, ctx.thread_messages),
                    context=dict(ctx.metadata) or None,
                    max_turns=max_turns_from_config(config),
                    run_config=RunConfig(
                        tracing_disabled=bool(config.get("tracing_disabled", True)),
                        workflow_name=str(config.get("workflow_name") or ctx.run_id),
                    ),
                )
                async for event in result.stream_events():
                    await session.handle(event, bridged_names=bridged_names)

                if bridged_failure:
                    raise RuntimeError(bridged_failure[0])
                if not result.is_complete:
                    raise RuntimeError("OpenAI Agents run ended before completion")

                output = session.finish(result.final_output)
                await session.ensure_assistant_message(output["reply"])
                await session.complete_step(output, usage=_usage_metrics(result))
                return AdapterResult(status=RunStatus.SUCCEEDED, output=output)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("openai_agents_run_failed", run_id=ctx.run_id)
            error = str(exc) or type(exc).__name__
            await session.fail_step(error)
            return AdapterResult(status=RunStatus.FAILED, error=error)


class _RunSession:
    """Translate Agents SDK stream events into Hivemind adapter events."""

    def __init__(
        self,
        *,
        ctx: AdapterContext,
        node: str,
        step_index_base: int,
        per_agent_steps: bool,
        stream_tokens: bool,
    ) -> None:
        self.ctx = ctx
        self.node = node
        self.per_agent_steps = per_agent_steps
        self.stream_tokens = stream_tokens
        self._next_step_index = step_index_base
        self._step_index = step_index_base
        self.step_started = False
        self.step_completed = False
        self._seen_agent_update = False
        self._started_at = 0.0
        self._final_reply = ""
        self._step_reply = ""
        self._replies: list[str] = []
        self._active_tools: dict[str, tuple[str, str, float]] = {}

    def current_step_index(self) -> int:
        return self._step_index

    async def begin_step(self, node: str) -> None:
        if self.step_started and not self.step_completed:
            return
        self.node = node
        self._step_index = self._next_step_index
        self._next_step_index += 1
        self.step_started = True
        self.step_completed = False
        self._started_at = time.monotonic()
        self._step_reply = ""
        await self.ctx.emit_step_started(index=self._step_index, node=self.node)

    async def emit_user_prompt(self, prompt: str) -> None:
        await self.ctx.emit_message(role="user", content=prompt, step_index=self._step_index)

    async def handle(self, event: Any, *, bridged_names: frozenset[str]) -> None:
        if isinstance(event, AgentUpdatedStreamEvent):
            await self._handle_agent_updated(event)
            return
        if isinstance(event, RawResponsesStreamEvent):
            await self._handle_raw_event(event)
            return
        if isinstance(event, RunItemStreamEvent):
            await self._handle_run_item(event, bridged_names=bridged_names)

    async def _handle_agent_updated(self, event: AgentUpdatedStreamEvent) -> None:
        name = str(getattr(event.new_agent, "name", None) or self.node)
        if not self._seen_agent_update:
            self._seen_agent_update = True
            return
        if not self.per_agent_steps or name == self.node:
            return
        await self.complete_step({"reply": self._step_reply})
        await self.begin_step(name)

    async def _handle_raw_event(self, event: RawResponsesStreamEvent) -> None:
        if not self.stream_tokens:
            return
        data = event.data
        kind = getattr(data, "type", None)
        delta = getattr(data, "delta", None)
        if not isinstance(delta, str) or not delta:
            return
        if kind == _TEXT_DELTA:
            await self.ctx.emit_token_delta(step_index=self._step_index, delta=delta)
        elif kind in _REASONING_DELTAS:
            await self.ctx.emit_token_delta(
                step_index=self._step_index,
                delta=delta,
                part="reasoning",
            )

    async def _handle_run_item(
        self,
        event: RunItemStreamEvent,
        *,
        bridged_names: frozenset[str],
    ) -> None:
        if event.name == "message_output_created":
            text = str(ItemHelpers.text_message_output(event.item) or "")
            if not text:
                return
            self._remember_reply(text)
            await self.ctx.emit_message(
                role="assistant",
                content=text,
                name=self.node,
                step_index=self._step_index,
            )
            return

        if event.name == "tool_called":
            await self._handle_tool_called(event.item, bridged_names=bridged_names)
            return

        if event.name == "tool_output":
            await self._handle_tool_output(event.item, bridged_names=bridged_names)

    async def _handle_tool_called(self, item: Any, *, bridged_names: frozenset[str]) -> None:
        name = str(getattr(item, "tool_name", None) or "unknown")
        provider_id = str(getattr(item, "call_id", None) or name)
        if name in bridged_names:
            self._active_tools[provider_id] = (name, "", 0.0)
            return
        arguments = _tool_arguments(getattr(item, "raw_item", None))
        call_id = await self.ctx.emit_tool_call_started(
            step_index=self._step_index,
            name=name,
            arguments=arguments,
        )
        self._active_tools[provider_id] = (name, call_id, time.monotonic())

    async def _handle_tool_output(self, item: Any, *, bridged_names: frozenset[str]) -> None:
        provider_id = str(getattr(item, "call_id", None) or "")
        active = self._active_tools.pop(provider_id, None)
        name = active[0] if active else "unknown"
        if name in bridged_names or (active is not None and active[1] == ""):
            return
        if active is None:
            call_id = await self.ctx.emit_tool_call_started(
                step_index=self._step_index,
                name=name,
                arguments={},
            )
            started = time.monotonic()
        else:
            _, call_id, started = active
        await self.ctx.emit_tool_call_completed(
            step_index=self._step_index,
            name=name,
            call_id=call_id,
            result=_tool_result_payload(getattr(item, "output", None)),
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    def _remember_reply(self, text: str) -> None:
        self._step_reply = text
        self._final_reply = text
        if text not in self._replies:
            self._replies.append(text)

    def finish(self, final_output: Any) -> dict[str, Any]:
        output = adapter_output(final_output)
        reply = output.get("reply") or ""
        if reply:
            self._final_reply = reply
            if reply not in self._replies:
                self._replies.append(reply)
        elif self._final_reply and not output.get("reply"):
            output["reply"] = self._final_reply
        if len(self._replies) > 1:
            output["replies"] = list(self._replies)
        return output

    async def ensure_assistant_message(self, reply: str) -> None:
        if reply and reply not in self._replies:
            self._remember_reply(reply)
            await self.ctx.emit_message(
                role="assistant",
                content=reply,
                name=self.node,
                step_index=self._step_index,
            )

    async def complete_step(
        self,
        output: dict[str, Any],
        *,
        usage: dict[str, Any] | None = None,
    ) -> None:
        if not self.step_started or self.step_completed:
            return
        metrics: dict[str, Any] = {
            "latency_ms": int((time.monotonic() - self._started_at) * 1000),
        }
        if usage:
            metrics.update(usage)
        await self.ctx.emit_step_completed(
            index=self._step_index,
            node=self.node,
            output=output,
            **metrics,
        )
        self.step_completed = True

    async def fail_step(self, error: str) -> None:
        if self.step_completed:
            return
        if not self.step_started:
            await self.begin_step(self.node)
        await self._close_active_tools(error)
        await self.ctx.emit_step_failed(index=self._step_index, node=self.node, error=error)
        self.step_completed = True

    async def _close_active_tools(self, error: str) -> None:
        for name, call_id, started in self._active_tools.values():
            if not call_id:
                continue
            await self.ctx.emit_tool_call_completed(
                step_index=self._step_index,
                name=name,
                call_id=call_id,
                error=error,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        self._active_tools.clear()


def uses_agentflow_tools(config: dict[str, Any]) -> bool:
    return bool(config.get("tools") or config.get("mcp_auto_register"))


def load_agent(reference: Any, *, bridged_tools: list[Any]) -> Agent[Any]:
    """Load ``module:factory`` from trusted worker code and create an Agent."""
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("agent_factory must be a non-empty 'module:factory' string")

    module_name, separator, factory_name = reference.strip().partition(":")
    if not separator or not module_name or not factory_name:
        raise ValueError("agent_factory must use the 'module:factory' format")

    factory = getattr(import_module(module_name), factory_name, None)
    if not callable(factory):
        raise TypeError(f"agent_factory {reference!r} is not callable")

    kwargs: dict[str, Any] = {}
    if bridged_tools and "agentflow_tools" in signature(factory).parameters:
        kwargs["agentflow_tools"] = bridged_tools

    agent = factory(**kwargs)
    if not isinstance(agent, Agent):
        raise TypeError(f"agent_factory {reference!r} must return agents.Agent")
    return attach_tools(agent, bridged_tools)


def max_turns_from_config(config: dict[str, Any]) -> int | None:
    raw = config.get("max_turns")
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValueError("max_turns must be a positive integer")
    return raw


def prompt_from_input(run_input: dict[str, Any]) -> str:
    for key in ("prompt", "message", "text", "input"):
        if key in run_input:
            value = run_input[key]
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return json.dumps(run_input, ensure_ascii=False)


def build_run_input(
    prompt: str, thread_messages: list[dict[str, Any]] | None
) -> str | list[dict[str, Any]]:
    """Seed the Agents SDK with prior thread turns when present."""
    if not thread_messages:
        return prompt
    history: list[dict[str, Any]] = []
    for message in thread_messages:
        role = message.get("role")
        if role not in {"system", "user", "assistant"}:
            continue
        content = message.get("content")
        if content is None:
            continue
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
        if text:
            history.append({"role": role, "content": text})
    if not history:
        return prompt
    history.append({"role": "user", "content": prompt})
    return history


def adapter_output(value: Any) -> dict[str, Any]:
    normalized = _jsonable(value)
    if isinstance(normalized, str):
        return {"reply": normalized}
    if normalized is None:
        return {"reply": ""}
    reply = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    return {"reply": reply, "structured_output": normalized}


def _usage_metrics(result: Any) -> dict[str, Any]:
    usage = getattr(getattr(result, "context_wrapper", None), "usage", None)
    return {
        "tokens_in": int(getattr(usage, "input_tokens", 0) or 0),
        "tokens_out": int(getattr(usage, "output_tokens", 0) or 0),
        "requests": int(getattr(usage, "requests", 0) or 0),
    }


def _tool_arguments(raw_item: Any) -> dict[str, Any]:
    raw = getattr(raw_item, "arguments", None)
    if raw is None and isinstance(raw_item, dict):
        raw = raw_item.get("arguments")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {}


def _tool_result_payload(output: Any) -> dict[str, Any]:
    if isinstance(output, dict):
        return output
    return {"result": _jsonable(output)}


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _jsonable(model_dump())
    return str(value)
