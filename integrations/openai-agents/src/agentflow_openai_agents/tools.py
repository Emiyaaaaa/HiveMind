"""Bridge Hivemind-managed tools into OpenAI Agents SDK function tools."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from agents.tool import FunctionTool, set_function_tool_failure_error_function
from app.adapters.adapter_tools import AdapterToolSurface
from app.adapters.base import AdapterContext
from app.adapters.tool_registry import ToolDefinition

_MAX_TOOL_NAME_LENGTH = 64
_SAFE_TOOL_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
_UNSAFE_TOOL_NAME = re.compile(r"[^A-Za-z0-9_-]+")


def openai_tool_name(name: str) -> str:
    """Return a provider-safe tool name while keeping common registry keys readable."""
    if name and len(name) <= _MAX_TOOL_NAME_LENGTH and _SAFE_TOOL_NAME.fullmatch(name):
        return name

    normalized = _UNSAFE_TOOL_NAME.sub("__", name).strip("_") or "tool"
    if len(normalized) <= _MAX_TOOL_NAME_LENGTH:
        return normalized

    digest = hashlib.sha256(name.encode()).hexdigest()[:8]
    prefix_length = _MAX_TOOL_NAME_LENGTH - len(digest) - 1
    return f"{normalized[:prefix_length]}_{digest}"


def build_function_tools(
    surface: AdapterToolSurface,
    ctx: AdapterContext,
    *,
    step_index: Callable[[], int],
    on_tool_error: Callable[[str], None] | None = None,
) -> tuple[list[FunctionTool], frozenset[str]]:
    """Create Agents SDK tools that delegate execution to ``AdapterToolSurface``.

    Tool failures propagate to the runner. The SDK's default error formatter is
    disabled so a Hivemind tool error fails the run instead of becoming model
    feedback.
    """
    tools: list[FunctionTool] = []
    exposed: dict[str, str] = {}

    for definition in surface.tools:
        name = openai_tool_name(definition.name)
        existing = exposed.get(name)
        if existing is not None and existing != definition.name:
            raise ValueError(
                "Hivemind tool names "
                f"{existing!r} and {definition.name!r} both map to "
                f"OpenAI Agents name {name!r}"
            )
        exposed[name] = definition.name
        tool = FunctionTool(
            name=name,
            description=definition.description or f"Invoke the {definition.name} tool.",
            params_json_schema=_parameters_schema(definition),
            on_invoke_tool=_make_handler(
                surface,
                ctx,
                step_index=step_index,
                definition=definition,
                on_tool_error=on_tool_error,
            ),
            strict_json_schema=False,
        )
        set_function_tool_failure_error_function(tool, None)
        tools.append(tool)

    return tools, frozenset(exposed)


def attach_tools(agent: Any, extra_tools: list[FunctionTool]) -> Any:
    """Append bridged tools that the factory did not already include."""
    if not extra_tools:
        return agent

    current = list(getattr(agent, "tools", []) or [])
    names = {getattr(tool, "name", None) for tool in current}
    for tool in extra_tools:
        if tool.name not in names:
            current.append(tool)
            names.add(tool.name)
    agent.tools = current
    return agent


def _parameters_schema(definition: ToolDefinition) -> dict[str, Any]:
    schema = deepcopy(definition.parameters) if isinstance(definition.parameters, dict) else {}
    if schema.get("type") is None:
        schema["type"] = "object"
    schema.setdefault("properties", {})
    return schema


def _make_handler(
    surface: AdapterToolSurface,
    ctx: AdapterContext,
    *,
    step_index: Callable[[], int],
    definition: ToolDefinition,
    on_tool_error: Callable[[str], None] | None,
):
    async def on_invoke_tool(_tool_ctx: Any, args: str) -> str:
        arguments = _parse_arguments(args)
        try:
            result = await surface.execute(
                ctx,
                step_index=step_index(),
                name=definition.name,
                arguments=arguments,
            )
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            if on_tool_error is not None:
                on_tool_error(message)
            raise
        return _stringify_result(result)

    return on_invoke_tool


def _parse_arguments(raw: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _stringify_result(result: dict[str, Any]) -> str:
    if not result:
        return ""
    if len(result) == 1 and "result" in result:
        value = result["result"]
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)
