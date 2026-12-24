"""The agent's tools as Strands takes them.

The session engine in common/session describes a tool without naming a
framework (see Tool in common/session/tools.py). This module is where those
descriptions become Strands tools, and where the model is kept to the tools on
offer: before each call to the model the agent's registry is made to hold
exactly those, so the model is shown no other.

Nothing here logs what a tool was given or what it answered.
"""

import logging

from strands.tools.tools import PythonAgentTool

from common.session.tools import SOMETHING_WENT_WRONG

logger = logging.getLogger("agent")


def strands_tool(tool):
    """Return a Tool as a Strands tool."""
    spec = {"name": tool.name, "description": tool.description, "inputSchema": {"json": tool.schema}}

    def run(tool_use, **_):
        try:
            answer, status = tool.call(**dict(tool_use.get("input") or {})), "success"
        except Exception as error:  # A fault must not cost the reply, or reach a log with its text.
            logger.error("Tool %s failed: %s", tool.name, type(error).__name__)
            answer, status = SOMETHING_WENT_WRONG, "error"
        return {"toolUseId": tool_use["toolUseId"], "status": status, "content": [{"text": answer}]}

    return PythonAgentTool(tool.name, spec, run)


def sync_tools(agent, offered):
    """Make the agent's tool registry hold exactly the offered tools, given as {name: Tool}."""
    registry = agent.tool_registry
    for name in list(registry.registry):
        if name not in offered:
            registry.remove(name)
    for name, tool in offered.items():
        if name not in registry.registry:
            registry.register_tool(strands_tool(tool))
