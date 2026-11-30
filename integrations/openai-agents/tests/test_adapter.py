from __future__ import annotations

from typing import Any

import pytest
from agents import Agent, function_tool, handoff
from agents.testing import ScriptedModel, assistant_message, function_call
from agents.usage import Usage
from app.adapters.base import AdapterContext
from app.adapters.tool_registry import register_tool
from app.models.run import RunStatus

from agentflow_openai_agents import OpenAIAgentsAdapter, create_adapter
from agentflow_openai_agents.tools import openai_tool_name


class RecordingContext(AdapterContext):
    def __init__(
        self,
        config: dict[str, Any],
        *,
        prompt: str = "hello",
        thread_messages: list[dict[str, Any]] | None = None,
    ) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        super().__init__(
            run_id="01OPENAIAGENTS",
            agent_id="01AGENT",
            agent_config=config,
            input={"prompt": prompt},
            thread_messages=list(thread_messages or []),
            emit=self._emit,
        )

    async def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        self.events.append((event_type, data))

    def event(self, event_type: str) -> list[dict[str, Any]]:
        return [data for current, data in self.events if current == event_type]


def factory_reference(name: str) -> str:
    return f"{__name__}:{name}"


def _usage() -> Usage:
    return Usage(requests=1, input_tokens=5, output_tokens=2, total_tokens=7)


def _agent(
    model: ScriptedModel, *, name: str = "assistant", tools: list[Any] | None = None, **kwargs: Any
) -> Agent:
    return Agent(
        name=name,
        instructions="test",
        model=model,
        tools=list(tools or []),
        **kwargs,
    )


def text_agent(*, agentflow_tools=None) -> Agent:
    model = ScriptedModel(
        [[assistant_message("Hello from OpenAI Agents")]],
        default_usage=_usage(),
    )
    return _agent(model, tools=list(agentflow_tools or []))


@function_tool
def echo(text: str) -> str:
    return f"echo:{text}"


@function_tool
def local_upper(text: str) -> str:
    return text.upper()


def tool_agent(*, agentflow_tools=None) -> Agent:
    model = ScriptedModel(
        [
            [function_call("echo", {"text": "ping"}, call_id="provider-call-id")],
            [assistant_message("done")],
        ],
        default_usage=_usage(),
    )
    tools = [echo, *(agentflow_tools or [])]
    return _agent(model, tools=tools)


def bridged_tool_agent(*, agentflow_tools=None) -> Agent:
    model = ScriptedModel(
        [
            [function_call("echo", {"text": "ping"}, call_id="bridge-call")],
            [assistant_message("bridged")],
        ],
        default_usage=_usage(),
    )
    return _agent(model, tools=list(agentflow_tools or []))


def mixed_tool_agent(*, agentflow_tools=None) -> Agent:
    model = ScriptedModel(
        [
            [
                function_call("echo", {"text": "ping"}, call_id="bridge-call"),
                function_call("local_upper", {"text": "ab"}, call_id="local-call"),
            ],
            [assistant_message("mixed")],
        ],
        default_usage=_usage(),
    )
    tools = [local_upper, *(agentflow_tools or [])]
    return _agent(model, tools=tools)


def failing_bridged_agent(*, agentflow_tools=None) -> Agent:
    model = ScriptedModel(
        [[function_call("bridge_failure", {}, call_id="bridge-call")]],
        default_usage=_usage(),
    )
    return _agent(model, tools=list(agentflow_tools or []))


def failing_model_agent() -> Agent:
    return _agent(ScriptedModel([RuntimeError("model down")]))


def not_an_agent() -> object:
    return object()


_HISTORY_MODEL = ScriptedModel(
    [[assistant_message("continued")]],
    default_usage=_usage(),
)


def history_agent() -> Agent:
    return _agent(_HISTORY_MODEL)


def triage_agent() -> Agent:
    billing = _agent(
        ScriptedModel([[assistant_message("billed")]], default_usage=_usage()),
        name="billing",
    )
    triage_model = ScriptedModel(default_usage=_usage())
    triage_model.enqueue([function_call("transfer_to_billing", {}, call_id="handoff-1")])
    return _agent(triage_model, name="triage", handoffs=[handoff(billing)])


def test_mcp_tool_names_are_provider_safe() -> None:
    assert openai_tool_name("mcp/knowledge/search") == "mcp__knowledge__search"
    assert len(openai_tool_name("mcp/" + "x" * 100)) == 64


@pytest.mark.asyncio
async def test_factory_run_streams_messages_and_usage() -> None:
    adapter = create_adapter()
    ctx = RecordingContext({"agent_factory": factory_reference("text_agent")})

    result = await adapter.run(ctx)

    assert isinstance(adapter, OpenAIAgentsAdapter)
    assert result.status == RunStatus.SUCCEEDED
    assert result.output == {"reply": "Hello from OpenAI Agents"}
    assert ctx.event("step.started") == [{"index": 0, "node": "assistant"}]
    assert "".join(item["delta"] for item in ctx.event("token.delta")) == "Hello from OpenAI Agents"
    assert [item["role"] for item in ctx.event("message.created")] == ["user", "assistant"]
    assert ctx.event("step.completed")[0]["tokens_in"] == 5
    assert ctx.event("step.completed")[0]["tokens_out"] == 2
    assert ctx.event("step.completed")[0]["output"] == result.output


@pytest.mark.asyncio
async def test_native_tool_events_use_agentflow_ids() -> None:
    ctx = RecordingContext({"agent_factory": factory_reference("tool_agent")})

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.SUCCEEDED
    started = ctx.event("tool_call.started")[0]
    completed = ctx.event("tool_call.completed")[0]
    assert started["name"] == "echo"
    assert started["arguments"] == {"text": "ping"}
    assert len(started["call_id"]) == 26
    assert started["call_id"] != "provider-call-id"
    assert completed["call_id"] == started["call_id"]
    assert completed["result"] == {"result": "echo:ping"}
    assert completed["error"] is None


@pytest.mark.asyncio
async def test_agentflow_builtin_tool_is_injected_without_duplicate_events() -> None:
    ctx = RecordingContext(
        {
            "agent_factory": factory_reference("bridged_tool_agent"),
            "tools": ["echo"],
        }
    )

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.SUCCEEDED
    started = ctx.event("tool_call.started")
    completed = ctx.event("tool_call.completed")
    assert len(started) == len(completed) == 1
    assert started[0]["name"] == "echo"
    assert completed[0]["result"] == {"text": "ping"}
    assert completed[0]["call_id"] == started[0]["call_id"]


@pytest.mark.asyncio
async def test_agentflow_and_factory_tools_can_run_together() -> None:
    ctx = RecordingContext(
        {
            "agent_factory": factory_reference("mixed_tool_agent"),
            "tools": ["echo"],
        }
    )

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.SUCCEEDED
    assert {event["name"] for event in ctx.event("tool_call.started")} == {
        "echo",
        "local_upper",
    }
    assert len(ctx.event("tool_call.completed")) == 2


@pytest.mark.asyncio
async def test_agentflow_tool_failure_fails_the_run() -> None:
    async def fail(_arguments: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("bridge exploded")

    register_tool("bridge_failure", fail, overwrite=True)
    ctx = RecordingContext(
        {
            "agent_factory": factory_reference("failing_bridged_agent"),
            "tools": ["bridge_failure"],
        }
    )

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.FAILED
    assert "bridge exploded" in (result.error or "")
    assert len(ctx.event("tool_call.started")) == 1
    assert len(ctx.event("tool_call.completed")) == 1
    assert ctx.event("tool_call.completed")[0]["error"] == "bridge exploded"


@pytest.mark.asyncio
async def test_thread_history_is_sent_to_the_model() -> None:
    ctx = RecordingContext(
        {"agent_factory": factory_reference("history_agent")},
        thread_messages=[
            {"role": "user", "content": "earlier"},
            {"role": "assistant", "content": "noted"},
        ],
    )

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.SUCCEEDED
    assert _HISTORY_MODEL.first_call is not None
    assert _HISTORY_MODEL.first_call.input == [
        {"role": "user", "content": "earlier"},
        {"role": "assistant", "content": "noted"},
        {"role": "user", "content": "hello"},
    ]


@pytest.mark.asyncio
async def test_handoff_can_emit_one_step_per_agent() -> None:
    ctx = RecordingContext(
        {
            "agent_factory": factory_reference("triage_agent"),
            "per_agent_steps": True,
        }
    )

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.SUCCEEDED
    assert result.output["reply"] == "billed"
    assert [step["node"] for step in ctx.event("step.started")] == ["triage", "billing"]
    assert len(ctx.event("step.completed")) == 2
    assert ctx.event("step.completed")[-1]["tokens_in"] == 10


@pytest.mark.asyncio
async def test_model_error_becomes_a_failed_step() -> None:
    ctx = RecordingContext({"agent_factory": factory_reference("failing_model_agent")})

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.FAILED
    assert result.error == "model down"
    assert ctx.event("step.failed")[0]["error"] == "model down"


@pytest.mark.asyncio
async def test_invalid_factory_becomes_a_failed_step() -> None:
    ctx = RecordingContext({"agent_factory": factory_reference("not_an_agent")})

    result = await OpenAIAgentsAdapter().run(ctx)

    assert result.status == RunStatus.FAILED
    assert "must return agents.Agent" in (result.error or "")
    assert ctx.event("step.failed")[0]["error"] == result.error
