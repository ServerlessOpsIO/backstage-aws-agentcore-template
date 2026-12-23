"""Unit tests for the agent's tools as Strands takes them."""

import asyncio
import logging

import harness
from common.session import tools
from common.session.tools import Tool


def run(strands_tool, **arguments):
    """Call a tool the way the framework does, and return its result."""
    async def stream():
        return [event async for event in strands_tool.stream({"toolUseId": "t1", "input": arguments}, {})]
    return asyncio.run(stream())[-1].tool_result


def greet(name: str) -> str:
    """Greet someone.

    Args:
        name: Who to greet.
    """
    return f"Hello, {name}."


def test_a_tool_reaches_strands_with_its_name_description_and_arguments():
    made = harness.strands_tool(tools.function_tool("greet", greet))
    assert made.tool_name == "greet"
    assert made.tool_spec == {
        "name": "greet",
        "description": "Greet someone.",
        "inputSchema": {"json": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Who to greet."}},
            "required": ["name"],
        }},
    }
    assert run(made, name="Ana") == {
        "toolUseId": "t1", "status": "success", "content": [{"text": "Hello, Ana."}]}


def test_a_tool_that_fails_answers_with_a_sentence_and_logs_only_the_kind_of_failure(caplog):
    def fail(**arguments):
        raise ValueError("what a person wrote")

    caplog.set_level(logging.ERROR, logger="agent")
    logging.getLogger("agent").addHandler(caplog.handler)
    try:
        result = run(harness.strands_tool(Tool("fail", "Fails.", {"type": "object"}, fail)), text="x")
    finally:
        logging.getLogger("agent").removeHandler(caplog.handler)

    assert result["status"] == "error" and result["content"] == [{"text": tools.SOMETHING_WENT_WRONG}]
    assert "Tool fail failed: ValueError" in caplog.text and "what a person wrote" not in caplog.text


class Registry:
    """Stands in for the agent's tool registry."""

    def __init__(self):
        self.registry = {}

    def remove(self, name):
        del self.registry[name]

    def register_tool(self, made):
        self.registry[made.tool_name] = made


class Agent:
    def __init__(self):
        self.tool_registry = Registry()


def test_the_registry_is_made_to_hold_exactly_the_tools_on_offer():
    agent = Agent()
    one, two = tools.function_tool("one", greet), tools.function_tool("two", greet)

    harness.sync_tools(agent, {"one": one, "two": two})
    assert set(agent.tool_registry.registry) == {"one", "two"}
    kept = agent.tool_registry.registry["one"]

    harness.sync_tools(agent, {"one": one})
    assert set(agent.tool_registry.registry) == {"one"}
    assert agent.tool_registry.registry["one"] is kept  # a tool already in place is left there
