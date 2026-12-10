"""Bridge Hivemind-managed tools into CrewAI ``BaseTool`` instances."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from app.adapters.adapter_tools import AdapterToolSurface
from app.adapters.base import AdapterContext
from app.adapters.tool_registry import ToolDefinition
from crewai.tools import BaseTool


def build_tools(
    surface: AdapterToolSurface,
    ctx: AdapterContext,
    *,
    step_index: int,
    loop: asyncio.AbstractEventLoop,
) -> list[BaseTool]:
    """Create CrewAI tools that delegate execution to ``AdapterToolSurface``."""
    return [
        _make_tool(surface, ctx, step_index=step_index, definition=definition, loop=loop)
        for definition in surface.tools
    ]


def inject_tools(crew: Any, extra_tools: list[BaseTool]) -> Any:
    """Attach bridged tools to each agent on a Crew when possible."""
    if not extra_tools:
        return crew

    for agent in getattr(crew, "agents", None) or []:
        current = getattr(agent, "tools", None)
        if current is None:
            agent.tools = list(extra_tools)
            continue
        if not isinstance(current, list):
            continue
        existing = {getattr(tool, "name", None) for tool in current}
        for tool in extra_tools:
            if tool.name not in existing:
                current.append(tool)
    return crew


def _make_tool(
    surface: AdapterToolSurface,
    ctx: AdapterContext,
    *,
    step_index: int,
    definition: ToolDefinition,
    loop: asyncio.AbstractEventLoop,
) -> BaseTool:
    properties = (definition.parameters or {}).get("properties") or {}
    description = definition.description or f"Invoke the {definition.name} tool."
    if properties:
        keys = ", ".join(properties)
        description = f"{description} Pass a JSON object with keys: {keys}."

    class HivemindTool(BaseTool):
        name: str = definition.name
        description: str = description

        def _run(self, tool_input: str = "", **kwargs: Any) -> str:
            if kwargs and not tool_input:
                tool_input = json.dumps(kwargs, ensure_ascii=False)
            arguments = _parse_arguments(tool_input, properties)
            future = asyncio.run_coroutine_threadsafe(
                surface.execute(
                    ctx,
                    step_index=step_index,
                    name=definition.name,
                    arguments=arguments,
                ),
                loop,
            )
            result = future.result()
            return _stringify_result(result)

    return HivemindTool()


def _parse_arguments(raw: str, properties: dict[str, Any]) -> dict[str, Any]:
    text = raw or ""
    if not properties:
        return {}
    if set(properties) == {"text"}:
        return {"text": text}
    if not text.strip():
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        if len(properties) == 1:
            return {next(iter(properties)): text}
        return {"raw": text}
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _stringify_result(result: dict[str, Any]) -> str:
    if not result:
        return ""
    if len(result) == 1 and "result" in result:
        value = result["result"]
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)
