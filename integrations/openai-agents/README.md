# Hivemind OpenAI Agents SDK adapter

This optional plugin runs an existing [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/)
`Agent` and translates its text stream, usage, handoffs, and tool events to
Hivemind's shared runtime contract.

## Install

Install the backend and plugin in every Python worker, then restart the worker
so entry-point discovery runs again:

```bash
pip install agentflow agentflow-openai-agents
```

From this repository:

```bash
pip install -e ./backend -e ./integrations/openai-agents
```

The package registers `openai-agents` in the `agentflow.adapters` entry-point
group. It does not add the Agents SDK to Hivemind's core dependencies.

## Define the Agent

Expose a zero-argument factory from code installed in the worker environment:

```python
from agents import Agent


def create_agent(*, agentflow_tools=None) -> Agent:
    tools = list(agentflow_tools or [])
    return Agent(
        name="assistant",
        instructions="Use tools when they help.",
        model="gpt-4.1-mini",
        tools=tools,
    )
```

The factory owns the model, instructions, native tools, handoffs, guardrails,
and output type. Returning a fresh Agent per run avoids accidental state
sharing between runs. If the factory does not accept `agentflow_tools`, the
adapter appends bridged tools onto `agent.tools`.

## Hivemind config

```json
{
  "adapter": "openai-agents",
  "config": {
    "agent_factory": "myapp.agents:create_agent",
    "tools": ["echo"],
    "max_turns": 10,
    "stream_tokens": true,
    "per_agent_steps": false,
    "tracing_disabled": true
  }
}
```

`tools`, `mcp_servers`, and `mcp_auto_register` use the same format as other
Hivemind adapters. When configured, the adapter exposes resolved tools to the
Agents SDK for the current run and delegates their execution back to
`AdapterToolSurface`.

`agent_factory` imports and executes trusted Python code in the worker
process. Only administrators should be allowed to configure it; this plugin
is not a sandbox.

One agent run maps to one Hivemind step. Set `per_agent_steps` to emit a new
step when a handoff switches agents. The plugin emits user and assistant
messages, token deltas, provider usage when available, and Hivemind-owned
ToolCall IDs for native function tools. SDK tracing is disabled unless
`tracing_disabled` is set to `false`.

The plugin deliberately does not rebuild agents from JSON or implement
checkpoint/retry or human approval resumes. OpenAI Agents SDK 0.6 or later in
the 0.x series is supported.
