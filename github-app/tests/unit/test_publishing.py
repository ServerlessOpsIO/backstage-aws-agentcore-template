"""Unit tests for publishing as an optional part of the agent: what it keeps in the session
record, what it tells the model, and a whole request through the entry point.

GitHub is a stand-in: nothing here uses the network or AWS. The tools are tested in
tests/unit/session/test_publishing_tools.py and the steps in tests/unit/test_publish.py.
"""

import pytest

import example
import main
import prompt
import publishing
from common.github import app as github_app
from fake_github import ERROR_TEXT, Clock, FakeGitHub, app_for, key_pem
from common.session.record import Record, Refused
from common.session import record as rec
from common.session import tools
from test_main import (  # noqa: F401  (fixtures, and the helpers that drive a request)
    context, invoke, load, model, not_on_offer, own_tools, records, remembered, say, start,
)

ANA = "Ana Souza"


def new():
    return Record.start(example.SKILL, example.SCHEMA, "Login service", ANA, "2026-11-21")


def ended(action="finish"):
    s = new()
    s.request_change(action)
    s.next_turn()
    s.resolve_change(True)
    return s


class Turn:
    """As much of a turn as publishing needs to be made."""

    def __init__(self):
        self.after_finish = []


def part(set_up=True):
    """Publishing, with or without an app to publish as."""
    class App:
        pass
    app = App()
    app.set_up = True
    return publishing.Publishing(Turn(), app if set_up else None)


# --- the module is found by the entry point -----------------------------------


def test_the_agent_finds_publishing_by_its_name():
    assert "publishing" in main.OPTIONAL_PARTS
    assert publishing in main.EXTENSIONS


# --- what the session record holds ---------------------------------------------


def test_a_new_record_has_no_publication_and_none_pending():
    s = new()
    assert publishing.publications(s) == [] and publishing.pending(s) is None


def test_a_record_made_before_publishing_was_added_reads_as_having_neither():
    old = ended().to_dict()
    assert "publications" not in old and "pendingPublication" not in old
    s = Record.from_dict(old, example.SCHEMA)
    assert publishing.publications(s) == [] and publishing.pending(s) is None


def test_a_publication_is_known_by_its_repository_and_path_whatever_the_case():
    s = ended()
    publishing.set_publication(s, "Billing", "docs/a.md", "docs/review/a", 4, "https://x/4", True, [ANA])
    assert publishing.publication(s, "billing", "docs/a.md") == {
        "repository": "Billing", "path": "docs/a.md", "branch": "docs/review/a", "number": 4,
        "url": "https://x/4", "public": True, "warnedNames": [ANA], "publishedOnTurn": s["turn"],
    }
    assert publishing.publication(s, "billing", "docs/A.md") is None
    assert publishing.publication(s, "other", "docs/a.md") is None


def test_publishing_again_there_replaces_the_entry_and_elsewhere_adds_one():
    s = ended()
    publishing.set_publication(s, "billing", "docs/a.md", "b", 4, "u4", False, [])
    publishing.set_publication(s, "BILLING", "docs/a.md", "b", 9, "u9", False, [])
    publishing.set_publication(s, "other", "docs/a.md", "b", 1, "u1", False, [])
    assert [(p["repository"], p["number"]) for p in publishing.publications(s)] == [
        ("BILLING", 9), ("other", 1)]


def test_at_most_one_publication_is_pending_and_a_second_replaces_it():
    s = ended()
    publishing.set_pending(s, "billing", "docs/a.md", False, ["group"])
    waiting = publishing.set_pending(s, "open", "docs/a.md", True, ["group", "public"], ["Ben"],
                                     {"number": 1, "url": "u"})
    assert publishing.pending(s) == waiting == {
        "repository": "open", "path": "docs/a.md", "announcedOnTurn": s["turn"], "public": True,
        "reasons": ["group", "public"], "newNames": ["Ben"], "existing": {"number": 1, "url": "u"},
    }
    publishing.drop_pending(s)
    assert publishing.pending(s) is None


def test_a_pending_publication_has_only_the_known_reasons():
    with pytest.raises(Refused):
        publishing.set_pending(ended(), "billing", "docs/a.md", False, ["because"])


def test_publications_survive_being_stored_and_are_put_back_for_a_repeated_message(state):
    s = ended()
    rec.save(state, s)
    rec.begin_message(state, "m1")
    publishing.set_publication(s, "billing", "docs/a.md", "b", 4, "u", False, [])
    publishing.set_pending(s, "billing", "docs/a.md", False, ["group"])
    rec.save(state, s)
    kept = rec.load(state, example.SKILLS)
    assert publishing.publications(kept)[0]["number"] == 4 and publishing.pending(kept)

    rec.begin_message(state, "m1")
    again = rec.load(state, example.SKILLS)
    assert publishing.publications(again) == [] and publishing.pending(again) is None


# --- what the model is told ------------------------------------------------------


def test_nothing_is_said_about_publishing_while_a_session_is_in_progress_or_before_one():
    for set_up in (True, False):
        assert part(set_up).lines(new()) == [] and part(set_up).lines(None) == []


def test_a_finished_session_is_told_when_publishing_is_not_set_up():
    assert part(set_up=False).lines(ended()) == [publishing.NOT_SET_UP]
    assert "Do not offer it" in publishing.NOT_SET_UP and "the owner can turn it on" in publishing.NOT_SET_UP
    assert part().lines(ended()) == []


def test_an_abandoned_session_is_told_it_is_not_published():
    assert part().lines(ended("abandon")) == [publishing.ABANDONED_NOT_PUBLISHED]
    assert part(set_up=False).lines(ended("abandon")) == []


def test_publications_and_a_pending_one_are_shown():
    s = ended()
    path = "docs/review/login-service.md"
    publishing.set_publication(s, "billing", path, "docs/review/login-service", 4,
                               "https://github.com/ExampleOrg/billing/pull/4", False, [])
    publishing.set_pending(s, "open", path, True, ["group", "public", "other_subject"])
    text = "\n".join(part().lines(s))
    assert "Published to GitHub:" in text
    assert f"billing at {path}: https://github.com/ExampleOrg/billing/pull/4" in text
    assert (f"A publication to open at {path} is waiting on: the announcement, the public warning, "
            "the question about the document that is already there.") in text
    assert "false unless this message agrees" in text


def test_the_offer_is_added_to_a_finish_only_where_publishing_is_set_up():
    turn = Turn()
    publishing.Publishing(turn, None)
    assert turn.after_finish == []
    assert len(part().turn.after_finish) == 1


# What the publishing guide must keep.
PUBLISHING_RULES = [
    "the facilitator's notes stay in the conversation",
    "**Offer once.**",
    "say the path the file would have",
    "a participant may ask at any time, without being\n  offered",
    "**Write nothing until a participant agrees.**",
    "**With several participants**, announce the repository and the path",
    "call `resolve_publication` with `confirmed` true, unless that message objects",
    "**only when the next message plainly\n    agrees**",
    "a yes with a condition",
    "**Give the link** when it is published",
    "Asked to publish a session in progress, say it\n  must be finished first",
    "An abandoned session is not published; say so.",
    "say the reason you were given and add nothing to it",
    "DO NOT\n  try again unasked",
    "DO NOT say a pull request was\n  merged, closed or deleted",
    "closing it does not make unread\n  what was already read",
    "When the record says publishing is not set up, DO NOT offer it.",
]


@pytest.mark.parametrize("phrase", PUBLISHING_RULES)
def test_the_publishing_guide_keeps_each_rule(phrase):
    assert phrase in publishing.GUIDE


def test_the_publishing_guide_names_its_tools_and_not_the_agent():
    import re
    named = set(re.findall(r"`([a-z]+_[a-z_]+)`", publishing.GUIDE))
    assert named == set(publishing.PUBLISH_TOOLS)
    assert prompt.AGENT_NAME not in publishing.GUIDE


def test_the_guide_reaches_the_model_after_the_shared_guide_and_before_the_persona(test_skill):
    text = prompt.build_system_prompt(skills=example.SKILLS, extensions=[part()])
    assert (text.index("# LEADING A SESSION") < text.index("## Publishing to GitHub")
            < text.index("# PERSONA"))


# --- a whole request, through the entry point -------------------------------------

PUBLISH = {"request_publication", "resolve_publication"}
PULL = "https://github.com/ExampleOrg/billing/pull/1"


@pytest.fixture
def hub(monkeypatch):
    """Publishing set up, against the stand-in for GitHub."""
    hub = FakeGitHub()
    hub.add("billing")
    hub.add("open", public=True)
    app = app_for(hub, Clock())
    monkeypatch.setattr(main, "EXTENSIONS", [publishing])
    monkeypatch.setattr(github_app, "set_up", lambda: True)
    monkeypatch.setattr(github_app, "app", lambda org: app)
    hub.app = app
    yield hub
    hub.check()


@pytest.fixture
def publishing_off(monkeypatch):
    monkeypatch.setattr(main, "EXTENSIONS", [publishing])
    monkeypatch.setattr(github_app, "set_up", lambda: False)
    monkeypatch.setattr(github_app, "app", lambda org: pytest.fail("the app must not be made"))


def finish_session(model, context, begun=False):
    if not begun:
        start(model, context)
    say(model, [("request_change", {"action": "finish"})], "The review is about to be posted.")
    invoke({"prompt": "we are done, finish please", "speakerName": "Ana Souza"}, context)
    say(model, [("resolve_change", {"confirmed": True})], "Posted. Shall I open a pull request?")
    return invoke({"prompt": "yes go on", "speakerName": "Ana Souza"}, context)


def tool_answer(model, call=-1):
    """The text of the last tool result the model had been sent by one of its calls."""
    return model.calls[call].tool_results[-1][1]


def test_the_finish_carries_the_offer_and_the_publishing_tools_follow(remembered, model, context, hub):
    start(model, context)
    say(model, [("request_publication", {"repository": "billing", "path": ""})], "Not before the session ends.")
    invoke({"prompt": "publish what we have", "speakerName": "Ana Souza"}, context)
    assert not_on_offer(model.calls[-1].tool_results[-1]) and hub.writes() == []  # not during the session

    finish_session(model, context, begun=True)
    assert "offer, once, to open a pull request" in tool_answer(model)
    assert PUBLISH <= set(own_tools(model.calls[-1]))


def test_a_finished_session_is_published_and_the_log_says_only_that(remembered, model, context, records, hub):
    finish_session(model, context)
    say(model, [("request_publication", {"repository": "billing", "path": ""})], f"It is open: {PULL}")
    reply = invoke({"prompt": "yes, to billing", "speakerName": "Ana Souza"}, context)

    assert reply["kind"] == "answer" and PULL in reply["text"]
    assert tool_answer(model).startswith("Published. A pull request is open: " + PULL)
    assert len(hub.open_pulls("billing")) == 1
    log = records.json[-1]
    assert (log["publication"], log["publicationRepository"], log["publicationPullRequest"]) == (
        "opened", "billing", 1)
    assert "Published to GitHub:" in model.calls[-1].record and PULL in model.calls[-1].record


def test_a_refused_publication_is_an_ordinary_reply_and_is_logged_by_its_key(remembered, model, context,
                                                                             records, hub):
    finish_session(model, context)
    hub.fail(503, on="GET /repos/ExampleOrg/billing")
    say(model, [("request_publication", {"repository": "billing"})], "GitHub is not answering.")
    reply = invoke({"prompt": "yes, to billing", "speakerName": "Ana Souza"}, context)

    assert reply == {"kind": "answer", "text": "GitHub is not answering.", "requestId": reply["requestId"]}
    log = records.json[-1]
    assert (log["kind"], log["publication"], log["publicationRepository"]) == ("answer", "unavailable", "billing")
    assert "publicationPullRequest" not in log
    assert hub.writes() == []


def test_a_public_repository_is_published_only_after_a_later_message(remembered, model, context, records, hub):
    finish_session(model, context)
    say(model, [("request_publication", {"repository": "open"})],
        [("resolve_publication", {"confirmed": True})],  # tried at once: refused by the code
        "It is public; anyone can read it. Shall I?")
    invoke({"prompt": "yes, to open", "speakerName": "Ana Souza"}, context)
    assert hub.writes() == []
    assert "only just announced" in tool_answer(model)
    assert records.json[-1]["publication"] == "pending"

    say(model, [("resolve_publication", {"confirmed": False})], "Nothing was written.")
    invoke({"prompt": "hmm, who can see it exactly?", "speakerName": "Ana Souza"}, context)
    assert hub.writes() == []
    assert records.json[-1]["publication"] == "dropped"

    say(model, [("request_publication", {"repository": "open"})], "It is public. Shall I?")
    invoke({"prompt": "ok publish to open", "speakerName": "Ana Souza"}, context)
    say(model, [("resolve_publication", {"confirmed": True})], "Open.")
    invoke({"prompt": "yes", "speakerName": "Ana Souza"}, context)
    assert len(hub.open_pulls("open")) == 1
    assert records.json[-1]["publication"] == "opened"


def test_a_message_asked_for_twice_leaves_one_pull_request(remembered, model, context, hub):
    finish_session(model, context)
    for _ in range(2):
        say(model, [("request_publication", {"repository": "billing"})], "Done.")
        invoke({"prompt": "yes, to billing", "speakerName": "Ana Souza", "messageId": "m-9"}, context)
    assert len(hub.repos["billing"].pulls) == 1
    assert set(hub.repos["billing"].branches) == {"main", "docs/review/login-service"}
    assert publishing.publications(load(remembered))[0]["number"] == 1


def test_nothing_about_a_publication_reaches_the_log_but_its_three_fields(remembered, model, context, records,
                                                                          hub):
    finish_session(model, context)
    say(model, [("request_publication", {"repository": "billing", "path": "security/DISTINCT-PATH.md"})], "Open.")
    invoke({"prompt": "yes, to billing", "speakerName": "Ana Souza"}, context)
    hub.fail(500, on="GET /repos/ExampleOrg/billing")
    say(model, [("request_publication", {"repository": "billing", "path": "security/DISTINCT-PATH.md"})], "Failed.")
    invoke({"prompt": "again please", "speakerName": "Ana Souza"}, context)

    logged = "\n".join(records.lines)
    token = next(iter(hub.tokens))
    for secret in (token, key_pem().splitlines()[1], "Ana Souza", "DISTINCT-PATH", "Login service",
                   "Review:", ERROR_TEXT, "Opened by"):
        assert secret not in logged
    assert {"publication", "publicationRepository"} <= set(records.json[-1])


def test_with_publishing_off_nothing_about_it_is_offered_and_the_model_is_told(remembered, model, context,
                                                                               records, publishing_off):
    finish_session(model, context)
    assert "pull request" not in tool_answer(model)
    say(model, "Publishing is not set up here.")
    invoke({"prompt": "can you open a pull request?", "speakerName": "Ana Souza"}, context)
    assert all(not PUBLISH & set(own_tools(call)) for call in model.calls)
    assert publishing.NOT_SET_UP in model.calls[-1].record
    assert all(publishing.NOT_SET_UP not in call.record for call in model.calls[:2])  # not during the session
    assert "publication" not in records.json[-1]

def test_without_an_organisation_there_is_no_publishing(remembered, model, context, monkeypatch):
    monkeypatch.setattr(main, "EXTENSIONS", [publishing])
    monkeypatch.setattr(main, "GITHUB_ORG", "")
    monkeypatch.setattr(github_app, "set_up", lambda: True)
    monkeypatch.setattr(github_app, "app", lambda org: pytest.fail("the app must not be made"))
    finish_session(model, context)
    assert publishing.NOT_SET_UP in model.calls[-1].record
    assert all(not PUBLISH & set(own_tools(call)) for call in model.calls)
