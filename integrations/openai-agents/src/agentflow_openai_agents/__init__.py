"""Official OpenAI Agents SDK adapter plugin for Hivemind."""

from agentflow_openai_agents.adapter import OpenAIAgentsAdapter

__all__ = ["OpenAIAgentsAdapter", "create_adapter"]


def create_adapter() -> OpenAIAgentsAdapter:
    """Entry-point factory discovered through ``agentflow.adapters``."""
    return OpenAIAgentsAdapter()
