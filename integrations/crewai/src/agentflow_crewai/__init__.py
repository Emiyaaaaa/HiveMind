"""Official CrewAI adapter plugin for Hivemind."""

from agentflow_crewai.adapter import CrewAIAdapter

__all__ = ["CrewAIAdapter", "create_adapter"]


def create_adapter() -> CrewAIAdapter:
    """Entry-point factory discovered through ``agentflow.adapters``."""
    return CrewAIAdapter()
