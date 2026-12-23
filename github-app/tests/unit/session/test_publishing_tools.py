"""Unit tests for the tools that publish a finished session's document to GitHub.

GitHub is a stand-in: nothing here uses the network or AWS.
"""

import json
import logging

import pytest

import example
import publish
import publishing
from example import FakeState
from fake_github import ERROR_TEXT, Clock, FakeGitHub, app_for
from common.session import record as rec
from common.session import render
from common.session import tools
from test_tools import load, next_message, turn_for

BRANCH = "docs/review/login-service"


@pytest.fixture
def turn(state):
    t = turn_for(state)
    t.start_session(example.SKILL, "Login service")
    return t

PATH = "docs/review/login-service.md"
URL = "https://github.com/ExampleOrg/{}/pull/{}"


@pytest.fixture
def github():
    hub = FakeGitHub()
    hub.add("billing")
    hub.add("open", public=True)
    yield hub
    hub.check()


@pytest.fixture
def app(github):
    return app_for(github, Clock())


class Both:
    """A turn and its publishing as one, so that a test can call the tools of either."""

    def __init__(self, turn, app):
        self.turn = turn
        self.publishing = publishing.Publishing(turn, app)

    def __getattr__(self, name):
        if name in publishing.PUBLISH_TOOLS or name == "publication":
            return getattr(self.publishing, name)
        return getattr(self.turn, name)


def said(state, app, speaker="Ana Souza"):
    """The next message, from a turn that can publish."""
    return Both(next_message(state, speaker), app)


def without(state, speaker="Ana Souza"):
    """The next message, where publishing has not been set up."""
    return Both(next_message(state, speaker), None)


def finished(state, app, people=("Ana Souza",), subject="Login service"):
    """Finish a session with a finding and a fix, and return the answer to the finish."""
    t = turn_for(state, people[0])
    t.start_session(example.SKILL, subject)
    for name in people[1:]:
        next_message(state, name)
    t = next_message(state, people[0])
    t.complete_stage()
    t.add_item("part", {"name": "API"})
    t.complete_stage()
    t.add_item("finding", {"part": "P1", "text": "A forged token is accepted", "level": "high"})
    t.complete_stage()
    t.complete_stage()
    t.add_item("fix", {"text": "Shorten the token's life", "findings": ["F1"], "agreed_by": [people[0]]})
    t.request_change("finish")
    t = said(state, app, people[0])
    return t.resolve_change(True)


def the_document(state):
    return render.written_document(load(state), rec.load_repositories(state), "2026-11-22", "Dee")


def offered(state, app):
    record = load(state) if state.get(rec.KEY_SESSION) else None
    return set(publishing.Publishing(turn_for(state), app).offered(record))


# when the tools are offered, and the offer


def test_the_publishing_tools_are_offered_only_after_a_finish_where_publishing_is_set_up(state, app, turn):
    assert not set(publishing.PUBLISH_TOOLS) & offered(state, app)
    finished(FakeState(), app)
    other = FakeState()
    finished(other, app)
    assert set(publishing.PUBLISH_TOOLS) == offered(other, app)
    assert offered(other, None) == set()  # publishing is not set up
    assert publishing.Publishing(turn_for(other), None).tools() == {}  # and then it has no tools to list
    assert offered(FakeState(), app) == set()  # no session at all
    assert not set(publishing.PUBLISH_TOOLS) & set(tools.tools_for(load(other)))  # not the engine's own


def test_an_abandoned_session_is_not_offered_the_publishing_tools(state, app, turn):
    t = next_message(state)
    t.request_change("abandon")
    said(state, app).resolve_change(True)
    assert load(state)["status"] == "abandoned"
    assert not set(publishing.PUBLISH_TOOLS) & offered(state, app)


def test_no_tool_speaks_of_merging_closing_or_deleting(state, app):
    turn = turn_for(state)
    made = tools.make_tools(turn, extra=publishing.Publishing(turn, app).tools())
    assert set(publishing.PUBLISH_TOOLS) <= set(made)
    for name, made_tool in made.items():
        text = (name + " " + made_tool.description).lower()
        for word in ("merge", "close a", "delete", "force"):
            assert word not in text, name


def test_the_finish_ends_with_the_offer_and_asks_which_repository(state, app):
    answer = finished(state, app)
    assert "offer, once, to open a pull request" in answer
    assert "at the path docs/review/login-service.md; say the path" in answer
    assert "Ask which repository." in answer
    assert "Publish nothing until a participant agrees" in answer


def with_repositories(state, *names):
    rec.save_repositories(state, [
        {"name": name, "listed": listed, "commit": "c", "paths": [], "pathsLeftOut": 0,
         "filesRead": [], "unread": None} for name, listed in names])


def test_the_offer_proposes_the_one_repository_that_was_read(state, app):
    t = turn_for(state)
    t.start_session(example.SKILL, "Login service")
    with_repositories(state, ("billing", True), ("named-but-refused", False))
    t = next_message(state)
    t.request_change("finish")
    answer = said(state, app).resolve_change(True)
    assert "Propose the repository billing, which was read in this session" in answer


def test_with_two_repositories_read_the_offer_asks_which(state, app):
    t = turn_for(state)
    t.start_session(example.SKILL, "Login service")
    with_repositories(state, ("billing", True), ("open", True))
    next_message(state).request_change("finish")
    answer = said(state, app).resolve_change(True)
    assert "Ask which repository." in answer and "Propose" not in answer


def test_an_abandoned_session_gets_no_offer(state, app, turn):
    next_message(state).request_change("abandon")
    assert "pull request" not in said(state, app).resolve_change(True)


def test_with_publishing_off_there_is_no_offer_and_nothing_is_asked_of_secrets_manager(state, app):
    t = turn_for(state)
    t.start_session(example.SKILL, "Login service")
    next_message(state).request_change("finish")
    answer = without(state).resolve_change(True)
    assert "pull request" not in answer
    assert app._secrets.reads == 0

    answer = without(state).request_publication("billing")
    assert answer.startswith("Not done. Nothing was published. Publishing to GitHub is not set up")


# one participant, a repository that is not public


def test_one_person_and_a_private_repository_publishes_at_once(state, app, github):
    finished(state, app)
    t = said(state, app)
    answer = t.request_publication("billing")
    assert answer.startswith("Published. A pull request is open: " + URL.format("billing", 1))
    assert "You have not merged anything" in answer
    assert github.repos["billing"].files(BRANCH)[PATH] == the_document(state)
    assert publishing.publications(load(state)) == [{
        "repository": "billing", "path": PATH, "branch": BRANCH, "number": 1,
        "url": URL.format("billing", 1), "public": False, "warnedNames": [],
        "publishedOnTurn": load(state)["turn"],
    }]
    assert t.publication == {"outcome": "opened", "repository": "billing", "number": 1}


def test_the_published_file_is_the_document_posted_in_slack(state, app, github):
    finished(state, app)
    t = said(state, app)
    t.write_document()
    t.request_publication("billing")
    posted = next(d for d in t.documents if d["filename"].startswith("review"))
    assert github.repos["billing"].files(BRANCH)[PATH] == posted["markdown"]
    everything = repr(github.repos["billing"].branches) + repr(github.repos["billing"].pulls)
    notes = next(d for d in t.documents if d["filename"].startswith("facilitator"))
    assert notes["markdown"].splitlines()[0] not in everything


def test_a_participants_path_is_used(state, app, github):
    finished(state, app)
    said(state, app).request_publication("billing", "security/login.md")
    assert "security/login.md" in github.repos["billing"].files(BRANCH)
    assert publishing.publications(load(state))[0]["path"] == "security/login.md"


def test_nobody_s_rights_are_checked_and_a_person_who_joined_after_may_ask(state, app, github):
    finished(state, app)
    t = said(state, app, "Late Joiner")
    assert load(state)["joinedAfter"] == ["Late Joiner"]
    answer = t.request_publication("billing")
    assert answer.startswith("Pending.")  # two people now, so it is announced
    assert not any("/collaborators" in path or "/permission" in path or "/users" in path
                   for _, path, _ in github.calls)
    assert said(state, app).resolve_publication(True).startswith("Published.")


# sessions that cannot be published


def test_a_session_in_progress_is_refused(state, app, github, turn):
    t = said(state, app)
    answer = t.request_publication("billing")
    assert "this one is still in progress" in answer
    assert github.calls == []
    assert t.publication["outcome"] == "not_finished"


def test_an_abandoned_session_is_refused_even_if_the_tool_is_called(state, app, github, turn):
    next_message(state).request_change("abandon")
    said(state, app).resolve_change(True)
    answer = said(state, app).request_publication("billing")
    assert "An abandoned session is not published" in answer
    assert github.calls == []


# several participants


def test_with_several_participants_it_is_announced_and_nothing_is_written(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    answer = said(state, app).request_publication("billing")
    assert answer.startswith("Pending. Nothing has been written to GitHub.")
    assert "about to open a pull request in billing that adds the document at " + PATH in answer
    assert "confirmed true unless that message objects" in answer
    assert github.writes() == []
    pending = publishing.pending(load(state))
    assert (pending["repository"], pending["path"], pending["reasons"]) == ("billing", PATH, ["group"])


def test_it_cannot_be_confirmed_on_the_message_that_asked(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    t = said(state, app)
    t.request_publication("billing")
    assert "only just announced" in t.resolve_publication(True)
    assert github.writes() == []


def test_the_next_message_that_does_not_object_publishes(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    said(state, app).request_publication("billing")
    answer = said(state, app, "Ben Okafor").resolve_publication(True)
    assert answer.startswith("Published.")
    assert publishing.pending(load(state)) is None
    assert len(github.open_pulls("billing")) == 1


def test_an_objection_drops_it(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    said(state, app).request_publication("billing")
    t = said(state, app, "Ben Okafor")
    assert t.resolve_publication(False).startswith("Dropped. Nothing was written")
    assert publishing.pending(load(state)) is None
    assert github.writes() == []
    assert t.publication["outcome"] == "dropped"
    assert "No publication is waiting" in said(state, app).resolve_publication(True)


def test_a_confirmation_that_comes_a_message_late_is_dropped(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    said(state, app).request_publication("billing")
    said(state, app)  # a message about something else, and the model did nothing
    answer = said(state, app).resolve_publication(True)
    assert "more than one message ago" in answer
    assert publishing.pending(load(state)) is None
    assert github.writes() == []


def test_a_second_request_replaces_the_one_waiting(state, app, github):
    github.add("other")
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    said(state, app).request_publication("billing")
    said(state, app, "Ben Okafor").request_publication("other")
    assert publishing.pending(load(state))["repository"] == "other"
    said(state, app).resolve_publication(True)
    assert github.open_pulls("billing") == [] and len(github.open_pulls("other")) == 1


# a public repository


def test_a_public_repository_gets_the_warning_and_nothing_is_written(state, app, github):
    finished(state, app)
    t = said(state, app)
    answer = t.request_publication("open")
    assert answer.startswith("Pending.")
    assert "open is a public repository" in answer
    assert "readable by anyone from the moment it is opened" in answer
    assert "names the participants and who decided what" in answer
    assert "ONLY if that message plainly" in answer
    assert github.writes() == []
    assert t.publication == {"outcome": "pending", "repository": "open", "number": None}
    assert "only just announced" in t.resolve_publication(True)
    assert github.writes() == []


def test_a_plain_yes_after_the_warning_publishes_and_remembers_who_was_named(state, app, github):
    finished(state, app)
    said(state, app).request_publication("open")
    assert said(state, app).resolve_publication(True).startswith("Published.")
    published = publishing.publications(load(state))[0]
    assert published["public"] is True
    assert published["warnedNames"] == ["Ana Souza"]


def test_anything_but_a_yes_writes_nothing(state, app, github):
    finished(state, app)
    said(state, app).request_publication("open")
    said(state, app).resolve_publication(False)
    assert github.writes() == []


def test_a_private_repository_gets_no_warning(state, app):
    finished(state, app)
    assert "public" not in said(state, app).request_publication("billing")


def test_a_group_and_a_public_repository_are_one_pending_request_and_one_yes(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    answer = said(state, app).request_publication("open")
    assert "about to open a pull request in open" in answer and "public repository" in answer
    assert "ONLY if that message plainly" in answer and "unless that message objects" not in answer
    assert publishing.pending(load(state))["reasons"] == ["group", "public"]
    assert said(state, app, "Ben Okafor").resolve_publication(True).startswith("Published.")
    assert len(github.open_pulls("open")) == 1


def test_a_repository_that_turns_public_before_the_yes_gets_the_warning_first(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    said(state, app).request_publication("billing")
    github.repos["billing"].public = True
    answer = said(state, app).resolve_publication(True)
    assert answer.startswith("Pending.") and "public repository" in answer
    assert github.writes() == []
    assert said(state, app).resolve_publication(True).startswith("Published.")


def test_a_repository_that_turns_private_before_the_yes_needs_no_warning(state, app, github):
    finished(state, app)
    said(state, app).request_publication("open")
    github.repos["open"].public = False
    assert said(state, app).resolve_publication(True).startswith("Published.")
    assert publishing.publications(load(state))[0]["warnedNames"] == []


# publishing again


def publish_to(state, app, name):
    answer = said(state, app).request_publication(name)
    if answer.startswith("Pending."):
        answer = said(state, app).resolve_publication(True)
    assert answer.startswith("Published."), answer


def test_a_changed_document_is_added_to_the_open_pull_request(state, app, github):
    finished(state, app)
    publish_to(state, app, "billing")
    t = said(state, app)
    t.add_open_question("Who rotates the keys?")
    answer = t.request_publication("billing")
    assert answer.startswith("Published. The change was added to the pull request that was already open")
    assert "say that you added to the existing pull request" in answer
    assert len(github.repos["billing"].pulls) == 1
    assert t.publication["outcome"] == "added"


def test_an_unchanged_document_writes_nothing_and_gives_the_link(state, app, github):
    finished(state, app)
    publish_to(state, app, "billing")
    before = len(github.writes())
    t = said(state, app)
    answer = t.request_publication("billing")
    assert answer.startswith("Nothing was written: the document has not changed")
    assert URL.format("billing", 1) in answer
    assert len(github.writes()) == before
    assert t.publication["outcome"] == "unchanged"


def test_publishing_again_to_a_public_repository_naming_nobody_new_gives_no_second_warning(state, app, github):
    finished(state, app)
    publish_to(state, app, "open")
    t = said(state, app)
    t.add_open_question("Who rotates the keys?")
    assert t.request_publication("open").startswith("Published. The change was added")


@pytest.mark.parametrize("change, name", [
    (lambda t: t.add_item("fix", {"text": "Sign the rows", "findings": ["F1"],
                                  "agreed_by": ["Late Joiner"]}), "Late Joiner"),
    (lambda t: t.update_item("FX1", {"agreed_by": ["Ana Souza", "Late Joiner"]}), "Late Joiner"),
])
def test_a_newly_named_person_brings_the_warning_again_and_is_named_in_it(state, app, github, change, name):
    finished(state, app)
    publish_to(state, app, "open")
    before = len(github.writes())
    t = said(state, app, "Late Joiner")
    change(t)
    answer = t.request_publication("open")
    assert answer.startswith("Pending.") and "public repository" in answer
    assert "the document now also names: " in answer and name in answer
    assert "Ana Souza" not in answer.split("now also names:")[1]
    assert len(github.writes()) == before
    assert said(state, app).resolve_publication(True).startswith("Published. The change was added")
    assert name in publishing.publications(load(state))[0]["warnedNames"]


def test_a_second_public_repository_is_always_warned(state, app, github):
    github.add("open-two", public=True)
    finished(state, app)
    publish_to(state, app, "open")
    answer = said(state, app).request_publication("open-two")
    assert answer.startswith("Pending.") and "now also names" not in answer


def test_after_a_merge_a_changed_document_opens_a_new_pull_request_at_once_when_private(state, app, github):
    finished(state, app)
    publish_to(state, app, "billing")
    github.merge("billing", 1)
    t = said(state, app)
    t.add_open_question("Who rotates the keys?")
    assert t.request_publication("billing").startswith("Published. A pull request is open: " + URL.format("billing", 2))
    assert [p["number"] for p in publishing.publications(load(state))] == [2]


def test_after_a_merge_a_public_repository_is_warned_again_in_full(state, app, github):
    finished(state, app)
    publish_to(state, app, "open")
    github.merge("open", 1)
    t = said(state, app)
    t.add_open_question("Who rotates the keys?")
    answer = t.request_publication("open")
    assert answer.startswith("Pending.") and "public repository" in answer
    assert "now also names" not in answer


def test_after_a_merge_the_same_document_is_already_there(state, app, github):
    finished(state, app)
    publish_to(state, app, "billing")
    github.merge("billing", 1)
    before = len(github.writes())
    t = said(state, app)
    answer = t.request_publication("billing")
    assert answer.startswith("Nothing was written: billing already holds this document")
    assert len(github.writes()) == before
    assert t.publication == {"outcome": "unchanged", "repository": "billing", "number": None}


def test_a_pull_request_closed_without_merging_is_asked_about_first(state, app, github):
    finished(state, app)
    publish_to(state, app, "billing")
    github.close("billing", 1)
    before = len(github.writes())
    answer = said(state, app).request_publication("billing")
    assert answer.startswith("Pending.")
    assert "closed without being merged: " + URL.format("billing", 1) in answer
    assert "Ask whether to open a new one." in answer and "ONLY if that message plainly" in answer
    assert publishing.pending(load(state))["reasons"] == ["closed_before"]
    assert len(github.writes()) == before

    answer = said(state, app).resolve_publication(True)
    assert answer.startswith("Published. A pull request is open: " + URL.format("billing", 2))


def test_a_closed_pull_request_in_a_public_repository_is_also_warned_again(state, app, github):
    finished(state, app)
    publish_to(state, app, "open")
    github.close("open", 1)
    said(state, app).request_publication("open")
    assert publishing.pending(load(state))["reasons"] == ["public", "closed_before"]


def test_another_sessions_open_pull_request_is_not_added_to_unasked(state, app, github):
    first = FakeState()
    finished(first, app)
    publish_to(first, app, "billing")
    before = len(github.writes())

    finished(state, app)
    t = said(state, app)
    t.add_open_question("A different question")
    answer = t.request_publication("billing")
    assert answer.startswith("Pending.")
    assert "already open there, opened from another session: " + URL.format("billing", 1) in answer
    assert "Ask whether to add this document to it." in answer
    pending = publishing.pending(load(state))
    assert pending["reasons"] == ["other_session"]
    assert pending["existing"] == {"number": 1, "url": URL.format("billing", 1)}
    assert len(github.writes()) == before

    answer = said(state, app).resolve_publication(True)
    assert answer.startswith("Published. The change was added")
    assert len(github.repos["billing"].pulls) == 1
    assert publishing.publications(load(state))[0]["number"] == 1


def test_another_path_is_refused_while_a_pull_request_is_open(state, app, github):
    finished(state, app)
    publish_to(state, app, "billing")
    before = len(github.writes())
    t = said(state, app)
    answer = t.request_publication("billing", "docs/review/other.md")
    assert "A pull request of yours for this document at another path is open in that repository: " + URL.format("billing", 1) in answer
    assert "must be merged or closed by a person" in answer
    assert len(github.writes()) == before
    assert t.publication["outcome"] == "other_path_open"


def test_a_document_for_something_else_is_not_replaced_unasked(state, app, github):
    github.push("billing", "main", {PATH: "# Review: Payments `x` [y]\n\nSECRET-BODY\n"})
    finished(state, app)
    answer = said(state, app).request_publication("billing")
    assert answer.startswith("Pending.")
    assert 'a document of the same kind, for "Payments x y", is already at ' + PATH in answer
    assert "Ask whether to replace it or to use another path" in answer
    assert "SECRET-BODY" not in answer + repr(load(state).to_dict())
    assert github.writes() == []

    assert said(state, app).resolve_publication(True).startswith("Published.")
    assert github.repos["billing"].files(BRANCH)[PATH] == the_document(state)


def test_another_path_may_be_given_instead(state, app, github):
    github.push("billing", "main", {PATH: "# Review: Payments\n"})
    finished(state, app)
    said(state, app).request_publication("billing")
    answer = said(state, app).request_publication("billing", "docs/review/login.md")
    assert answer.startswith("Published.")
    files = github.repos["billing"].files(BRANCH)
    assert files[PATH] == "# Review: Payments\n"
    assert "docs/review/login.md" in files


def test_a_document_for_the_same_subject_is_replaced_without_a_question(state, app, github):
    github.push("billing", "main", {PATH: "# Review: LOGIN service\n\nolder\n"})
    finished(state, app)
    assert said(state, app).request_publication("billing").startswith("Published.")


# when it cannot be done


def refusal(state, app, repository="billing", path=""):
    t = said(state, app)
    answer = t.request_publication(repository, path)
    assert answer.startswith("Not done. Nothing was published. "), answer
    assert "still in this conversation as a file, and asking again is safe" in answer
    assert ERROR_TEXT not in answer
    return answer, t.publication["outcome"]


@pytest.mark.parametrize("arrange, repository, path, key, words", [
    (None, "someone-else/billing", "", "bad_repository", "only within the organisation"),
    (None, "https://example.com/x", "", "bad_repository", "only within the organisation"),
    (None, "billing", "../x.md", "bad_path", "That path is not allowed"),
    (None, "billing", ".github/workflows/x.md", "bad_path", "That path is not allowed"),
    (None, "billing", "notes.txt", "bad_path", "That path is not allowed"),
    (None, "billing", "README.md", "bad_path", "A file that is not a document of this kind is already at that path"),
    (lambda hub: hub.push("billing", "main", {"docs/x.md/y.md": "y"}), "billing", "docs/x.md", "bad_path",
     "That path is a folder"),
    (lambda hub: hub.add("unreached", public=True, installed=False), "unreached", "", "not_installed",
     "app is not installed on that repository"),
    (lambda hub: hub.add("hidden", installed=False), "hidden", "", "not_visible",
     "Either there is none, or it is private"),
    (None, "no-such-repository", "", "not_visible", "Either there is none, or it is private"),
    (lambda hub: hub.add("renamed", moved=True), "renamed", "", "moved", "renamed or moved"),
    (lambda hub: hub.add("paused", suspended=True), "paused", "", "suspended", "has been suspended"),
    (lambda hub: hub.add("billing", archived=True), "billing", "", "cannot_write", "may not write to that repository"),
    (lambda hub: hub.add("billing", empty=True), "billing", "", "cannot_write", "may not write to that repository"),
    (lambda hub: hub.push("billing", BRANCH, {"x.md": "a person's"}), "billing", "",
     "branch_not_mine", "holds work that is not yours"),
    (lambda hub: hub.fail(401, on="/installation"), "billing", "", "no_identity",
     "could not reach GitHub as yourself"),
    (lambda hub: hub.fail(503, on="GET /repos/ExampleOrg/billing"), "billing", "", "unavailable",
     "did not answer in time, or is limiting requests"),
    (lambda hub: hub.fail(403, on="/installation", headers={"x-ratelimit-remaining": "0"}), "billing", "",
     "unavailable", "Do not try again"),
    (lambda hub: hub.fail(timeout=True, on="GET /repos/ExampleOrg/billing/pulls"), "billing", "",
     "unavailable", "did not answer in time"),
])
def test_each_reason_has_its_own_sentence_and_nothing_is_written(state, app, github, arrange, repository,
                                                                 path, key, words):
    finished(state, app)
    if arrange:
        arrange(github)
    answer, outcome = refusal(state, app, repository, path)
    assert outcome == key
    assert words in answer
    assert github.writes() == []
    assert publishing.publications(load(state)) == []


def test_every_refusal_has_a_sentence():
    for key in ("not_set_up", "bad_repository", "bad_path", "not_installed", "not_visible", "moved",
                "suspended", "cannot_write", "other_path_open", "branch_not_mine", "no_identity",
                "unavailable", "in_progress", "abandoned", "folder", "other_file"):
        assert publishing.NOT_PUBLISHED[key]
    sentences = list(publishing.NOT_PUBLISHED.values())
    assert len(set(sentences)) == len(sentences)


def test_nothing_is_tried_again_by_the_code(state, app, github):
    finished(state, app)
    github.fail(500, on="PUT /repos/ExampleOrg/billing/contents")
    answer, outcome = refusal(state, app)
    assert outcome == "unavailable"
    assert [path for method, path in github.writes() if method == "PUT"] == [
        "/repos/ExampleOrg/billing/contents/docs/review/login-service.md"]
    assert publishing.publications(load(state)) == []


def test_a_failure_changes_nothing_in_the_session_and_asking_again_carries_on(state, app, github):
    finished(state, app)
    before = load(state).to_dict()
    github.fail(500, on="POST /repos/ExampleOrg/billing/pulls")
    refusal(state, app)
    after = load(state).to_dict()
    assert {**after, "turn": 0} == {**before, "turn": 0}

    assert said(state, app).request_publication("billing").startswith("Published.")
    assert set(github.repos["billing"].branches) == {"main", BRANCH}
    assert len(github.repos["billing"].pulls) == 1


def test_a_failure_while_confirming_keeps_nothing_and_says_why(state, app, github):
    finished(state, app, ("Ana Souza", "Ben Okafor"))
    said(state, app).request_publication("billing")
    github.fail(502, on="/git/refs")
    answer = said(state, app).resolve_publication(True)
    assert answer.startswith("Not done. Nothing was published.") and "did not answer in time" in answer


def test_the_same_message_handled_twice_leaves_one_pull_request(state, app, github):
    """The receiving service asks twice for one message: the record is put back, GitHub is not."""
    finished(state, app)
    saved = json.loads(json.dumps(state.values))
    said(state, app).request_publication("billing")
    state.values = saved  # as begin_message does for a repeat
    answer = said(state, app).request_publication("billing")
    assert answer.startswith("Nothing was written: the document has not changed")
    assert URL.format("billing", 1) in answer
    assert publishing.publications(load(state))[0]["number"] == 1
    assert len(github.repos["billing"].pulls) == 1
    assert set(github.repos["billing"].branches) == {"main", BRANCH}


def test_nothing_forbidden_was_ever_asked_of_github(state, app, github):
    """Across a whole life of a publication, nothing is merged, closed, removed or commented on."""
    finished(state, app)
    publish_to(state, app, "billing")
    t = said(state, app)
    t.add_open_question("Who rotates the keys?")
    t.request_publication("billing")
    github.merge("billing", 1)
    t = said(state, app)
    t.add_open_question("And who checks?")
    t.request_publication("billing")
    for method, path in github.writes():
        assert method in ("POST", "PUT", "PATCH")
        assert not any(word in path for word in ("/merge", "/comments", "/reviews", "/issues"))
        assert not (method == "PATCH" and path.endswith("/git/refs/heads/main"))
    assert len(github.repos["billing"].branches["main"]) == 2  # the first commit and the person's merge


def test_publishing_logs_nothing(state, app, github, caplog):
    caplog.set_level(logging.DEBUG)
    finished(state, app)
    publish_to(state, app, "billing")
    github.fail(500, on="GET /repos")
    said(state, app).request_publication("billing", "security/secret-path.md")
    for secret in ("Ana Souza", "forged token", "secret-path", ERROR_TEXT, "ghs_fake", "Login service"):
        assert secret not in caplog.text