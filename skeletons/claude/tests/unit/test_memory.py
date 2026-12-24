"""Unit tests for what the agent keeps between requests in AgentCore Memory."""

import asyncio
import json

import pytest
from claude_agent_sdk.testing import run_session_store_conformance

import memory
from fake_memory import FakeMemoryClient

KEY = {"project_key": "-app", "session_id": "11111111-1111-1111-1111-111111111111"}


@pytest.fixture
def service():
    return FakeMemoryClient()


def conversation(service, session="session-1", actor="default"):
    return memory.Conversation("memory-1", actor, session, client=service)


def line(number, kind="user", **more):
    return {"type": kind, "uuid": f"u{number}", **more}


# --- the state ---------------------------------------------------------------------


def test_a_conversation_with_nothing_kept_has_an_empty_state(service):
    state = conversation(service).load_state()
    assert state.get("session") is None and state.values == {}


def test_the_state_is_kept_and_read_back_by_another_machine(service):
    first = conversation(service)
    state = first.load_state()
    state.set("session", {"skill": "test-review", "items": [1, 2]})
    first.save_state(state)

    assert conversation(service).load_state().get("session") == {"skill": "test-review", "items": [1, 2]}


def test_only_the_newest_state_is_kept(service):
    here = conversation(service)
    state = here.load_state()
    for turn in range(1, 5):
        state.set("turn", turn)
        here.save_state(state)

    assert len(service.of_kind(memory.STATE)) == 1
    assert conversation(service).load_state().get("turn") == 4


def test_an_older_state_left_behind_is_removed_at_the_next_save(service):
    """A machine that stopped between writing the new state and deleting the old leaves two."""
    for turn in (1, 2):
        conversation(service).put(memory.STATE, {"values": {"turn": turn}})
    here = conversation(service)
    state = here.load_state()
    assert state.get("turn") == 2

    here.save_state(state)
    assert len(service.of_kind(memory.STATE)) == 1


def test_the_state_takes_only_what_can_be_kept_and_keeps_its_own_copy():
    state = memory.State()
    with pytest.raises(TypeError):
        state.set("session", {"when": object()})
    given = {"items": []}
    state.set("session", given)
    given["items"].append("changed afterwards")
    assert state.get("session") == {"items": []}


def test_one_conversation_s_state_is_not_another_s(service):
    for session, actor in (("session-1", "ana"), ("session-2", "ana"), ("session-1", "ben")):
        here = conversation(service, session, actor)
        state = here.load_state()
        state.set("who", f"{session}/{actor}")
        here.save_state(state)

    assert conversation(service, "session-2", "ana").load_state().get("who") == "session-2/ana"
    assert conversation(service, "session-1", "ben").load_state().get("who") == "session-1/ben"


# --- the transcript ----------------------------------------------------------------


def test_the_store_does_what_the_sdk_asks_of_a_session_store():
    """The SDK's own checks of a session store, each against a memory of its own."""
    asyncio.run(run_session_store_conformance(
        lambda: memory.Transcript(conversation(FakeMemoryClient()))))


def test_a_transcript_is_read_back_in_order_across_pages_and_machines(service):
    lines = [line(number) for number in range(1, 9)]
    for start in range(0, 8, 2):  # four batches, each written by a store of its own
        asyncio.run(memory.Transcript(conversation(service)).append(KEY, lines[start:start + 2]))

    assert service.page_size < len(service.of_kind(memory.TRANSCRIPT))
    assert asyncio.run(memory.Transcript(conversation(service)).load(KEY)) == lines


def test_a_transcript_that_was_never_written_is_none_and_the_state_is_not_part_of_one(service):
    here = conversation(service)
    here.save_state(memory.State({"turn": 1}))

    assert asyncio.run(memory.Transcript(here).load(KEY)) is None
    asyncio.run(memory.Transcript(here).append(KEY, [line(1)]))
    assert here.load_state().get("turn") == 1
    assert asyncio.run(memory.Transcript(here).load(dict(KEY, session_id="another"))) is None


def test_a_line_handed_over_twice_is_read_back_once(service):
    store = memory.Transcript(conversation(service))
    asyncio.run(store.append(KEY, [line(1), line(2)]))
    asyncio.run(store.append(KEY, [line(2), line(3), {"type": "title"}, {"type": "title"}]))

    assert asyncio.run(store.load(KEY)) == [line(1), line(2), line(3), {"type": "title"}, {"type": "title"}]


def test_a_long_batch_is_spread_over_several_events(service, monkeypatch):
    monkeypatch.setattr(memory, "MAX_EVENT_CHARS", 200)
    lines = [line(number, text="x" * 90) for number in range(1, 6)] + [line(6, text="y" * 500)]
    store = memory.Transcript(conversation(service))
    asyncio.run(store.append(KEY, lines))

    events = service.of_kind(memory.TRANSCRIPT)
    assert len(events) > 2
    assert all(len(event["payload"]) == 1 for event in events)
    assert asyncio.run(memory.Transcript(conversation(service)).load(KEY)) == lines


def test_a_transcript_beside_the_main_one_is_kept_apart(service):
    store = memory.Transcript(conversation(service))
    beside = dict(KEY, subpath="subagents/agent-1")
    asyncio.run(store.append(KEY, [line(1)]))
    asyncio.run(store.append(beside, [line(2)]))

    assert asyncio.run(store.load(KEY)) == [line(1)]
    assert asyncio.run(store.load(beside)) == [line(2)]


def test_what_a_message_that_was_not_answered_left_behind_is_dropped_and_deleted(service):
    answered = memory.Transcript(conversation(service))
    asyncio.run(answered.append(KEY, [line(1), line(2)]))
    asyncio.run(answered.append(KEY, [{"type": "mode"}]))  # written after the last line with a name
    for attempt in (3, 5):
        asyncio.run(memory.Transcript(conversation(service), kept="u2").append(KEY, [line(attempt), line(attempt + 1)]))
    beside = dict(KEY, subpath="subagents/agent-1")
    asyncio.run(memory.Transcript(conversation(service)).append(beside, [line(9)]))

    store = memory.Transcript(conversation(service), kept="u2")
    assert asyncio.run(store.load(KEY)) == [line(1), line(2), {"type": "mode"}]
    assert asyncio.run(store.load(beside)) == [line(9)]
    assert len(service.of_kind(memory.TRANSCRIPT)) == 3

    asyncio.run(store.append(KEY, [line(7)]))
    assert asyncio.run(memory.Transcript(conversation(service), kept="u7").load(KEY)) == [
        line(1), line(2), {"type": "mode"}, line(7)]


def test_a_transcript_without_the_line_it_was_kept_up_to_is_not_relied_on(service):
    asyncio.run(memory.Transcript(conversation(service)).append(KEY, [line(1), line(2)]))

    assert asyncio.run(memory.Transcript(conversation(service), kept="u9").load(KEY)) is None
    assert len(service.of_kind(memory.TRANSCRIPT)) == 1  # and nothing is deleted on a guess


def test_a_transcript_is_listed_once_for_the_two_times_it_is_asked_for(service):
    asyncio.run(memory.Transcript(conversation(service)).append(KEY, [line(1)]))
    store = memory.Transcript(conversation(service), kept="u1")
    service.calls.clear()

    assert asyncio.run(store.load(KEY)) == asyncio.run(store.load(KEY)) == [line(1)]
    assert service.calls.count("list_events") == 1
    asyncio.run(store.append(KEY, [line(2)]))
    assert asyncio.run(store.load(KEY)) == [line(1), line(2)]


def test_what_people_wrote_is_found_among_the_lines(service):
    lines = [
        line(1, message={"role": "user", "content": "[From: Ana] let's look at the shop repository"}),
        line(2, "assistant", message={"role": "assistant", "content": [{"type": "text", "text": "the model"}]}),
        line(3, message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "what a tool answered"}]}),
        line(4, message={"role": "user", "content": "what the application put in"}, isMeta=True),
        line(5, message={"role": "user", "content": [{"type": "text", "text": "[From: Ben] and billing"}]}),
        {"type": "title", "title": "a title"},
    ]
    asyncio.run(memory.Transcript(conversation(service)).append(KEY, lines[:3]))

    store = memory.Transcript(conversation(service))
    assert store.person_texts() == []  # nothing has passed through this store yet
    asyncio.run(store.load(KEY))
    asyncio.run(store.append(KEY, lines[3:]))
    assert store.person_texts() == ["[From: Ana] let's look at the shop repository", "[From: Ben] and billing"]


def test_an_event_is_a_json_document_under_one_metadata_key(service):
    asyncio.run(memory.Transcript(conversation(service)).append(KEY, [line(1)]))
    event = service.events[0]

    assert event["metadata"] == {"kind": {"stringValue": "transcript"}}
    document = json.loads(event["payload"][0]["blob"])
    assert document["entries"] == [line(1)] and document["session"] == KEY["session_id"]
    assert sorted(document) == ["at", "entries", "project", "request", "session", "subpath"]
    assert (event["memoryId"], event["actorId"], event["sessionId"]) == ("memory-1", "default", "session-1")
