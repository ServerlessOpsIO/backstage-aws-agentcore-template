"""Unit tests for the agent's tools as the Claude Agent SDK takes them."""

import asyncio
import logging

import pytest

import example
import harness
from common.session import record as rec
from common.session import tools
from common.session.tools import Tool, Turn

ANA = "Ana Souza"


def turn_for(state, skills=None):
    return Turn(state, ANA, example.SKILLS if skills is None else skills, today="2026-11-22", agent_name="Dee")


def load(state):
    return rec.load(state, example.SKILLS)


@pytest.fixture
def turn(state):
    t = turn_for(state)
    t.start_session(example.SKILL, "Login service")
    return t


def run(tool, **arguments):
    """Call a tool the way the SDK does, and return its result."""
    return asyncio.run(harness.sdk_tool(tool, asyncio.Lock()).handler(arguments))


def offered(turn, made, record, always=()):
    """Return the short names of the tools a call to would be let through."""
    names = {harness.full_name(harness.SERVER, name): name for name in made}
    for skill_name, skill in turn.skills.items():
        names.update({harness.full_name(skill_name, name): name for name in turn.entry_tools(skill.schema)})
    assert set(names) == set(harness.all_names(turn, made))
    return {short for full, short in names.items() if harness.allowed(turn, full, made, record, always)}


def greet(name: str) -> str:
    """Greet someone.

    Args:
        name: Who to greet.
    """
    return f"Hello, {name}."


# --- a tool as the SDK takes it ------------------------------------------------------


def test_a_tool_reaches_the_sdk_with_its_name_description_and_arguments():
    made = harness.sdk_tool(tools.function_tool("greet", greet), asyncio.Lock())
    assert made.name == "greet" and made.description == "Greet someone."
    assert made.input_schema == {
        "type": "object",
        "properties": {"name": {"type": "string", "description": "Who to greet."}},
        "required": ["name"],
    }
    assert run(tools.function_tool("greet", greet), name="Ana") == {
        "content": [{"type": "text", "text": "Hello, Ana."}]}


def test_a_tool_that_fails_answers_with_a_sentence_and_logs_only_the_kind_of_failure(caplog):
    def fail(**arguments):
        raise ValueError("what a person wrote")

    caplog.set_level(logging.ERROR, logger="agent")
    logging.getLogger("agent").addHandler(caplog.handler)
    try:
        result = run(Tool("fail", "Fails.", {"type": "object"}, fail), text="x")
    finally:
        logging.getLogger("agent").removeHandler(caplog.handler)

    assert result == {"content": [{"type": "text", "text": tools.SOMETHING_WENT_WRONG}], "is_error": True}
    assert "Tool fail failed: ValueError" in caplog.text and "what a person wrote" not in caplog.text


def test_a_tool_of_the_session_is_called_with_its_arguments_and_changes_the_record(turn, state):
    made = tools.make_tools(turn)
    assert run(made["add_open_question"], text="Who owns the queue?")["content"][0]["text"].startswith(
        "Recorded as Q1")
    assert run(made["complete_stage"])["content"][0]["text"].startswith("The scope stage is complete.")
    assert load(state)["stage"] == "parts"
    entry = turn.entry_tools(example.SCHEMA)
    assert "Recorded as P1" in run(entry["add_part"], name="API")["content"][0]["text"]


# --- the servers, and what is let through --------------------------------------------


def test_every_tool_is_held_by_a_server_whatever_the_stage(turn):
    """What the model is shown never changes, so it is cached. Only what is let through does."""
    static = tools.make_tools(turn)
    held = harness.servers(turn, static)
    assert set(held) == {harness.SERVER, example.SKILL}
    assert all(server["type"] == "sdk" for server in held.values())
    names = harness.all_names(turn, static)
    assert "mcp__session__start_session" in names and "mcp__session__complete_stage" in names
    assert "mcp__test-review__add_scope_item" in names and "mcp__test-review__update_fix" in names


def test_the_tools_let_through_are_exactly_those_offered(turn, state):
    static = tools.make_tools(turn, extra={"list_repository_files": lambda repository: ""})
    assert set(static) == set(tools.STATIC_TOOLS) | {"list_repository_files"}

    none = offered(turn_for(example.FakeState()), static, None)
    assert none == {"start_session", "list_repository_files"}  # only what exists is offered

    current = offered(turn, static, load(state))
    assert {"add_scope_item", "update_scope_item", "complete_stage"} <= current
    assert "add_part" not in current and "start_session" not in current


def test_a_tool_of_another_skill_or_of_no_server_is_not_let_through(turn, state):
    static = tools.make_tools(turn)
    record = load(state)
    assert harness.allowed(turn, "mcp__test-review__add_scope_item", static, record)
    assert not harness.allowed(turn, "mcp__another-skill__add_scope_item", static, record)
    assert not harness.allowed(turn, "mcp__test-review__complete_stage", static, record)
    assert not harness.allowed(turn, "mcp__session__add_scope_item", static, record)
    assert not harness.allowed(turn, "mcp__test-review__add_scope_item", static, None)
    assert not harness.allowed(turn, "Bash", static, record)


def test_tools_named_as_always_offered_are_let_through_whatever_the_record(turn, state):
    static = tools.make_tools(turn, extra={"an_extra": lambda: ""})
    assert "an_extra" not in offered(turn, static, load(state))
    assert "an_extra" in offered(turn, static, load(state), always=("an_extra",))
    assert "an_extra" in offered(turn, static, None, always=("an_extra",))


def test_an_agent_with_no_skills_has_one_server_and_no_session_to_start(state):
    turn = turn_for(state, skills={})
    static = tools.make_tools(turn, extra={name: (lambda repository: "") for name in tools.READING_TOOLS})
    assert set(static) == set(tools.READING_TOOLS) == offered(turn, static, None)
    assert set(harness.servers(turn, static)) == {harness.SERVER}
