"""The agent's tools as the Claude Agent SDK takes them.

The session engine in common/session describes a tool without naming a
framework (see Tool in common/session/tools.py). This module is where those
descriptions become in-process MCP tools of the SDK, and where it is said
which of them may be called.

The model is shown every tool of the agent on every call, so that what it is
sent stays the same and is cached. A call to a tool that is not on offer for
the session record as it stands is refused before it runs: main.py asks
allowed, from a hook the SDK calls before each tool.

Nothing here logs what a tool was given or what it answered.
"""

import asyncio
import logging

from claude_agent_sdk import SdkMcpTool, create_sdk_mcp_server

from common.session import tools as session_tools
from common.session.tools import SOMETHING_WENT_WRONG

logger = logging.getLogger("agent")

# The MCP server that holds every tool but those made from a skill's
# session.yaml. Each skill has a server of its own, under its own name, for
# those: two skills may then both record a kind of entry called the same.
SERVER = "session"
NOT_ON_OFFER = (
    "That tool is not on offer at this point of the session. Use the tools of the "
    "current stage, as the session record gives it."
)


def sdk_tool(tool, one_at_a_time):
    """Return a Tool as a tool of the SDK.

    The tools change one record, so they run one after another, whatever the
    model asked for at once: one_at_a_time is the lock they share. A tool runs
    on a thread of its own, so that one that waits for GitHub does not hold up
    the conversation with the model.
    """
    async def handler(arguments):
        async with one_at_a_time:
            try:
                answer = await asyncio.to_thread(tool.call, **dict(arguments or {}))
            except Exception as error:  # A fault must not cost the reply, or reach a log with its text.
                logger.error("Tool %s failed: %s", tool.name, type(error).__name__)
                return {"content": [{"type": "text", "text": SOMETHING_WENT_WRONG}], "is_error": True}
        return {"content": [{"type": "text", "text": answer}]}
    return SdkMcpTool(tool.name, tool.description, tool.schema, handler)


def servers(turn, tools):
    """Return the MCP servers that hold every tool of the agent, by server name.

    tools is what make_tools returned. One server holds those. Each skill has
    one of its own, under the skill's name, for the tools made from its
    session.yaml.
    """
    one_at_a_time = asyncio.Lock()

    def server(name, held):
        return create_sdk_mcp_server(name, tools=[sdk_tool(tool, one_at_a_time) for tool in held.values()])

    found = {SERVER: server(SERVER, tools)}
    for name, skill in turn.skills.items():
        found[name] = server(name, turn.entry_tools(skill.schema))
    return found


def full_name(server, name):
    """Return a tool's name as the model is given it."""
    return f"mcp__{server}__{name}"


def all_names(turn, tools):
    """Return the full name of every tool the servers hold, for the SDK to let them run."""
    names = [full_name(SERVER, name) for name in tools]
    for skill_name, skill in turn.skills.items():
        names += [full_name(skill_name, name) for name in turn.entry_tools(skill.schema)]
    return names


def allowed(turn, called, tools, record, always=()):
    """Say whether a tool, by its full name, is on offer for the record as it stands.

    always names tools that are on offer whatever the session's state. A tool
    made from a skill's session.yaml is on offer only in a session of that skill.
    """
    on_offer = session_tools.current_tools(turn, tools, record, always)
    for name in tools:
        if called == full_name(SERVER, name):
            return name in on_offer
    if record is not None:
        prefix = full_name(record["skill"], "")
        if called.startswith(prefix):
            name = called[len(prefix):]
            return name in on_offer and name in turn.entry_tools(record.schema)
    return False
