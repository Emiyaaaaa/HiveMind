# Hivemind CrewAI adapter

This optional plugin runs an existing CrewAI `Crew` and translates its kickoff
result, task outputs, and token usage to Hivemind's shared runtime contract.

## Install

Install the backend and plugin in every Python worker, then restart the worker
so entry-point discovery runs again:

```bash
pip install agentflow agentflow-crewai
```

From this repository:

```bash
pip install -e ./backend -e ./integrations/crewai
```

The package registers `crewai` in the `agentflow.adapters` entry-point group.
It does not add CrewAI to Hivemind's core dependencies.

## Define the crew

Expose a zero-argument factory from code installed in the worker environment:

```python
from crewai import Agent, Crew, Process, Task


def create_crew(*, agentflow_tools=None) -> Crew:
    tools = list(agentflow_tools or [])
    writer = Agent(
        role="Writer",
        goal="Answer the user request.",
        backstory="You write short, accurate answers.",
        tools=tools,
    )
    task = Task(
        description="{prompt}",
        expected_output="A concise answer.",
        agent=writer,
    )
    return Crew(agents=[writer], tasks=[task], process=Process.sequential)
```

The factory owns the CrewAI agents, tasks, process, and native tools. Returning
a fresh crew per run avoids accidental state sharing between runs. Task
descriptions can interpolate `{prompt}` and `{history}`.

## Hivemind config

```json
{
  "adapter": "crewai",
  "config": {
    "crew_factory": "myapp.crews:create_crew",
    "tools": ["echo"]
  }
}
```

`tools`, `mcp_servers`, and `mcp_auto_register` use the same format as other
Hivemind adapters. When configured, the adapter exposes resolved tools to each
agent for the current run and delegates their execution back to
`AdapterToolSurface`. Factories may accept an optional `agentflow_tools`
keyword to attach those tools themselves.

`crew_factory` imports and executes trusted Python code in the worker process.
Only administrators should be allowed to configure it; this plugin is not a
sandbox.

One crew kickoff maps to one Hivemind step. The plugin emits the user prompt,
one assistant message per task output, and provider token counts when CrewAI
reports them. A streaming crew forwards chunks as token deltas.

The plugin deliberately does not rebuild crews from JSON or implement
checkpoint/retry or human approval resumes. CrewAI 0.86 or later, below 2.x,
is supported.
