"""Unit tests for the rules and the steps of publishing, against a stand-in for GitHub."""

import pytest

import example
import publish
from fake_github import ERROR_TEXT, Clock, FakeGitHub, app_for
from common.github import pulls
from common.github.app import Failed
from common.session import render
from common.session.record import Record

ORG = "ExampleOrg"
AGENT = "Dee"
BRANCH = "docs/review/billing-service"
PATH = "docs/review/billing-service.md"
BASE = "/repos/ExampleOrg/billing"


def session(subject="Billing service", people=("Ana Souza",)):
    s = Record.start(example.SKILL, example.SCHEMA, subject, people[0], "2026-11-20")
    for name in people[1:]:
        s.add_person(name)
    s.complete_stage()
    s.add_item("part", {"name": "API"})
    s.complete_stage()
    s.add_item("finding", {"part": "P1", "text": "A forged token is accepted", "level": "high"})
    s.complete_stage()
    s.complete_stage()
    s.add_item("fix", {"text": "Shorten the token's life", "findings": ["F1"],
                       "agreed_by": [people[0]], "owner": "Platform team"})
    for _ in range(2):
        s.complete_stage()
    s.request_change("finish")
    s.next_turn()
    s.resolve_change(True)
    return s


def model(record, today="2026-11-29"):
    return render.written_document(record, [], today, AGENT)


@pytest.fixture
def github():
    hub = FakeGitHub()
    hub.add("billing")
    yield hub
    hub.check()


@pytest.fixture
def record():
    return session()


class Publisher:
    """Publishes a record's model the way the tools do, one fresh look at GitHub each time."""

    def __init__(self, github, clock=None):
        self.github = github
        self.clock = clock or Clock()
        self.app = app_for(github, self.clock)

    def survey(self, record, name="billing", path=PATH, today="2026-11-29"):
        repo = self.app.open(name)
        return repo, publish.survey(repo, record, path, model(record, today))

    def __call__(self, record, name="billing", path=PATH, today="2026-11-29"):
        repo, found = self.survey(record, name, path, today)
        return publish.carry_out(repo, record, found, path, model(record, today), AGENT)


@pytest.fixture
def go(github):
    return Publisher(github)


def reason(call):
    with pytest.raises(Failed) as caught:
        call()
    assert ERROR_TEXT not in str(caught.value) + repr(caught.value.link) + repr(caught.value.detail)
    return caught.value.reason


def never_forbidden(github):
    """Nothing is ever merged, closed, removed, commented on or written to a default branch.

    The stand-in itself refuses a write to a default branch and has no answer
    for merging, closing or deleting, so reaching here already means none was
    tried. This checks the record of calls as well.
    """
    for method, path in github.writes():
        assert method != "DELETE"
        assert not any(word in path for word in ("/merge", "/comments", "/reviews", "/issues"))
        assert method in ("POST", "PUT", "PATCH")
    return True


# --- the repository's name ----------------------------------------------------


@pytest.mark.parametrize("given, name", [
    ("billing", "billing"), ("  Billing  ", "Billing"), ("ExampleOrg/billing", "billing"),
    ("exampleorg/billing.git", "billing"),
    ("https://github.com/ExampleOrg/billing", "billing"),
    ("https://github.com/ExampleOrg/billing/", "billing"),
    ("github.com/ExampleOrg/my.repo-1", "my.repo-1"),
])
def test_a_name_or_an_address_in_the_organisation_is_accepted(given, name):
    assert publish.repository_name(given, ORG) == name


@pytest.mark.parametrize("given", [
    "", "  ", "someone-else/billing", "https://github.com/someone-else/billing",
    "https://gitlab.com/ExampleOrg/billing", "bill ing", "..", ".", "a/b/c", "billing?x=1",
    "x" * 101,
])
def test_anything_else_is_not_a_repository(given):
    assert reason(lambda: publish.repository_name(given, ORG)) == "bad_repository"


# --- the path -----------------------------------------------------------------


def test_the_default_path(record):
    assert publish.check_path("", record) == PATH == publish.check_path("   ", record)


@pytest.mark.parametrize("given, path", [
    ("docs/review/billing.md", "docs/review/billing.md"),
    ("  /SECURITY/model.MD ", "SECURITY/model.MD"),
    ("model.md", "model.md"),
    ("a" * 197 + ".md", "a" * 197 + ".md"),
])
def test_a_participants_path_is_tidied_and_accepted(given, path, record):
    assert publish.check_path(given, record) == path


@pytest.mark.parametrize("given", [
    "a" * 198 + ".md", "../x.md", "docs/../x.md", "docs/./x.md", "docs//x.md", "//x.md",
    "docs\\x.md", "docs/x\n.md", "docs/x\x00.md", "notes.txt", "docs/model", "docs/", ".md",
    "docs/.md", ".github/workflows/model.md", ".GitHub/model.md", ".git/model.md",
    "docs/ x.md",
])
def test_a_path_that_is_not_allowed_is_refused(given, record):
    assert reason(lambda: publish.check_path(given, record)) == "bad_path"


# --- the names in a model -----------------------------------------------------


def test_the_names_are_everyone_the_document_names(record):
    record.add_person("Ben Okafor")  # joined after the session
    record.add_person("Cai Lin")
    record.add_item("fix", {"text": "Sign the rows", "findings": ["F1"], "agreed_by": ["Cai Lin", "Ana Souza"],
                            "owner": "Data team"})
    # An owner is text a participant typed, not known to be a person, so it is not counted.
    assert publish.names(record) == ["Ana Souza", "Ben Okafor", "Cai Lin"]


# --- where a document goes ----------------------------------------------------


def test_each_document_has_a_branch_and_a_path_of_its_own(record):
    assert publish.branch(record) == BRANCH
    assert publish.default_path(record) == PATH
    other = session("Login: the new flow!")
    assert publish.branch(other) == "docs/review/login-the-new-flow"
    assert publish.default_path(other) == "docs/review/login-the-new-flow.md"
    assert publish.check_path("", record) == PATH
    assert publish.check_path("security/billing.md", record) == "security/billing.md"


def test_a_subject_with_no_letters_or_a_very_long_one_still_has_a_path():
    assert publish.default_path(session("¡¡¡")) == "docs/review/index.md"
    assert publish.default_path(session("A" * 200)) == "docs/review/" + "a" * 60 + ".md"


# --- the words the program writes ---------------------------------------------


def test_the_title_and_the_commit_messages_name_the_subject(record):
    assert publish.title(record) == "Review: Billing service"
    assert publish.commit_message(record, new=True) == "Add review: Billing service"
    assert publish.commit_message(record, new=False) == "Update review: Billing service"


def test_a_long_or_broken_subject_is_one_line_of_sixty_characters():
    long = session("A" * 80)
    assert publish.title(long) == "Review: " + "A" * 60
    broken = session("Billing\nservice\n# Heading")
    assert publish.title(broken) == "Review: Billing service # Heading"
    assert "\n" not in publish.commit_message(broken, True)


def test_the_description_is_laid_out_from_the_record(record):
    text = publish.description(record, PATH, AGENT)
    assert text.startswith("Review for **Billing service**, from a session on 2026-11-20.")
    assert "| Participants | Ana Souza |" in text
    assert "| Recorded | Scope 0, Parts 1, Findings 1, Fixes 1 |" in text
    assert f"The document is at `{PATH}`." in text
    assert "Opened by Dee, an AI agent." in text
    assert "was said or decided by the\nparticipants" in text
    for absent in ("Joined after", "Stages skipped", "Stages not finished"):
        assert absent not in text


def test_the_description_says_who_joined_after_and_what_was_skipped():
    s = Record.start(example.SKILL, example.SCHEMA, "Billing", "Ana Souza", "2026-11-20")
    s.request_change("skip_stage")
    s.complete_stage()
    s.request_change("finish")
    s.next_turn()
    s.resolve_change(True)
    s.add_person("Ben Okafor")
    text = publish.description(s, PATH, AGENT)
    assert "| Joined after the session | Ben Okafor |" in text
    assert "| Stages skipped | Scope |" in text
    assert "| Stages not finished | Findings, Rating, Plan |" in text


def test_a_name_cannot_break_the_table_and_nothing_private_is_in_it(record):
    record.data["participants"] = ["Ana | Souza"]
    record.add_note("not_raised", "NOTE-TEXT-nobody-raised-logging", "P1")
    record.give_hint("P1", "HINT-TEXT-think-about-replay")
    text = (publish.description(record, PATH, AGENT) + publish.title(record)
            + publish.commit_message(record, True))
    assert "Ana \\| Souza" in text
    for absent in ("NOTE-TEXT", "HINT-TEXT", "slack", "Slack", "@", "Co-authored-by"):
        assert absent not in text


# --- what is at the path, and whose a branch is -------------------------------


def test_a_document_is_known_by_its_first_line():
    recognise = publish.recogniser(session("Billing  service"))
    assert recognise("# Review: billing service\n\nbody") == ("same", "")
    assert recognise("# Review:  BILLING SERVICE  ") == ("same", "")
    assert recognise("# Review: Login\n") == ("other", "Login")
    assert recognise("# Readme\n# Review: Billing service") is None
    assert recognise("# Threat model: Billing service") is None  # another skill's document
    assert recognise("") is None


def test_two_documents_are_the_same_whatever_the_day(record):
    assert model(record, "2026-11-29") != model(record, "2026-11-30")
    assert publish.same_document(model(record, "2026-11-29"), model(record, "2026-11-30"))
    record.add_open_question("Who rotates the keys?")
    assert not publish.same_document(model(session()), model(record))


def test_nothing_at_the_path(go, record):
    _, found = go.survey(record)
    assert (found.at_path, found.already_there, found.public, found.base) == ("nothing", False, False, "main")
    assert not found.open_pull and not found.closed_pull and not found.branch_exists


def test_a_folder_at_the_path_is_refused(go, github, record):
    github.push("billing", "main", {"docs/review/billing-service.md/x.md": "x"})
    with pytest.raises(Failed) as caught:
        go.survey(record)
    assert (caught.value.reason, caught.value.detail) == ("bad_path", "folder")


def test_a_file_that_is_not_a_document_is_refused_and_nothing_is_written(go, github, record):
    with pytest.raises(Failed) as caught:
        go.survey(record, path="README.md")
    assert (caught.value.reason, caught.value.detail) == ("bad_path", "other_file")
    assert github.writes() == []


def test_a_model_of_another_system_gives_its_name_and_nothing_else(go, github, record):
    github.push("billing", "main", {PATH: "# Review: Login\n\nSECRET-BODY-of-the-other-model\n"})
    _, found = go.survey(record)
    assert (found.at_path, found.other) == ("other", "Login")
    assert "SECRET-BODY" not in repr(found)


def test_a_model_of_the_same_system_is_to_be_replaced(go, github, record):
    github.push("billing", "main", {PATH: "# Review: billing SERVICE\n\nolder\n"})
    _, found = go.survey(record)
    assert (found.at_path, found.already_there) == ("same", False)
    assert "older" not in repr(found)


def test_the_survey_writes_nothing(go, github, record):
    go.survey(record)
    assert github.writes() == []


def test_a_public_repository_is_seen_as_public(go, github, record):
    github.add("open", public=True)
    assert go.survey(record, "open")[1].public is True


def test_the_name_is_given_in_githubs_spelling(go, github, record):
    assert go.survey(record, "BILLING")[1].name == "billing"


@pytest.mark.parametrize("arrange, expected", [
    (lambda hub: hub.add("billing", archived=True), "cannot_write"),
    (lambda hub: hub.add("billing", empty=True), "cannot_write"),
    (lambda hub: hub.add("billing", default="docs/review/billing-service"), "branch_not_mine"),
])
def test_repositories_that_cannot_be_written_to(github, record, arrange, expected):
    arrange(github)
    assert reason(lambda: Publisher(github).survey(record)) == expected
    assert github.writes() == []


def test_a_branch_a_person_made_is_not_the_agents(go, github, record):
    github.push("billing", "docs/review/billing-service", {"x.md": "mine"})
    assert reason(lambda: go.survey(record)) == "branch_not_mine"
    assert github.writes() == []


def test_a_commit_in_the_apps_name_that_github_did_not_verify_is_not_trusted(go, github, record):
    github.push("billing", "docs/review/billing-service", {"x.md": "x"}, author="dee[bot]", verified=False)
    assert reason(lambda: go.survey(record)) == "branch_not_mine"


def test_an_open_pull_request_a_person_opened_from_the_branch(go, github, record):
    github.push("billing", "docs/review/billing-service", {PATH: model(record)})
    github.open_pull("billing", "docs/review/billing-service")
    assert reason(lambda: go.survey(record)) == "branch_not_mine"
    assert github.writes() == []


# --- a new pull request -------------------------------------------------------


def test_a_first_publication_makes_a_branch_a_file_and_a_pull_request(go, github, record):
    outcome, number, url = go(record)
    assert (outcome, number) == ("opened", 1)
    assert url == "https://github.com/ExampleOrg/billing/pull/1"
    assert github.writes() == [
        ("POST", f"{BASE}/git/refs"),
        ("PUT", f"{BASE}/contents/docs/review/billing-service.md"),
        ("POST", f"{BASE}/pulls"),
    ]
    repo = github.repos["billing"]
    assert repo.files("docs/review/billing-service")[PATH] == model(record)
    assert PATH not in repo.files("main")
    assert len(repo.branches["main"]) == 1
    pull = repo.pulls[0]
    assert (pull["head"], pull["base"], pull["user"], pull["state"]) == (
        "docs/review/billing-service", "main", "dee[bot]", "open")
    assert pull["title"] == "Review: Billing service"
    assert pull["body"] == publish.description(record, PATH, AGENT)
    commit = repo.branches["docs/review/billing-service"][-1]
    assert (commit["author"], commit["verified"], commit["message"]) == (
        "dee[bot]", True, "Add review: Billing service")
    assert never_forbidden(github)


def test_one_file_is_changed_and_no_other(go, github, record):
    go(record)
    repo = github.repos["billing"]
    assert set(repo.files("docs/review/billing-service")) - set(repo.files("main")) == {PATH}
    assert repo.files("docs/review/billing-service")["README.md"] == repo.files("main")["README.md"]


def test_the_notes_are_nowhere_on_github(go, github, record):
    record.add_note("not_raised", "NOTE-TEXT-nobody-raised-logging", "P1")
    go(record)
    repo = github.repos["billing"]
    everything = repr(repo.branches) + repr(repo.pulls)
    assert "NOTE-TEXT" not in everything
    assert "Facilitator" not in everything


def test_writes_are_a_second_apart(github, record):
    go = Publisher(github)
    go(record)
    assert go.clock.slept == [pytest.approx(1), pytest.approx(1)]


def test_a_participants_path(go, github, record):
    outcome, _, _ = go(record, path="security/billing.md")
    assert outcome == "opened"
    assert "security/billing.md" in github.repos["billing"].files("docs/review/billing-service")


def test_a_model_already_there_is_replaced_and_the_pull_request_shows_it(go, github, record):
    github.push("billing", "main", {PATH: "# Review: Billing service\n\nolder\n"})
    outcome, _, _ = go(record)
    assert outcome == "opened"
    repo = github.repos["billing"]
    assert repo.files("docs/review/billing-service")[PATH] == model(record)
    assert repo.files("main")[PATH].endswith("older\n")
    assert repo.branches["docs/review/billing-service"][-1]["message"] == "Update review: Billing service"


def test_when_the_default_branch_already_holds_the_model_nothing_is_written(go, github, record):
    github.push("billing", "main", {PATH: model(record, "2026-11-01")})
    assert go(record, today="2026-11-29") == ("unchanged", None, None)
    assert github.writes() == []


# --- adding to an open pull request -------------------------------------------


def test_publishing_again_unchanged_writes_nothing_even_on_another_day(go, github, record):
    go(record)
    before = len(github.writes())
    assert go(record, today="2026-12-05") == (
        "unchanged", 1, "https://github.com/ExampleOrg/billing/pull/1")
    assert len(github.writes()) == before


def test_a_changed_model_is_added_to_the_open_pull_request(go, github, record):
    go(record)
    before = len(github.writes())
    record.add_person("Ben Okafor")
    record.add_open_question("Who rotates the keys?")
    assert go(record)[:2] == ("added", 1)
    assert github.writes()[before:] == [
        ("PUT", f"{BASE}/contents/docs/review/billing-service.md"), ("PATCH", f"{BASE}/pulls/1")]
    repo = github.repos["billing"]
    assert len(repo.pulls) == 1
    assert repo.files("docs/review/billing-service")[PATH] == model(record)
    assert repo.branches["docs/review/billing-service"][-1]["message"] == "Update review: Billing service"
    assert "Ben Okafor" in repo.pulls[0]["body"]
    assert never_forbidden(github)


def test_a_persons_commit_on_an_open_pull_request_is_kept(go, github, record):
    go(record)
    github.push("billing", "docs/review/billing-service", {"docs/review/notes.md": "a reviewer's file"})
    record.add_open_question("Who rotates the keys?")
    assert go(record)[0] == "added"
    files = github.repos["billing"].files("docs/review/billing-service")
    assert files["docs/review/notes.md"] == "a reviewer's file"
    assert not any(method == "PATCH" and "/git/refs" in path for method, path in github.writes())


def test_an_open_pull_request_for_another_path_stops_it(go, github, record):
    _, _, url = go(record)
    before = len(github.writes())
    with pytest.raises(Failed) as caught:
        go(record, path="docs/review/billing.md")
    assert (caught.value.reason, caught.value.link) == ("other_path_open", url)
    assert len(github.writes()) == before


# --- after a merged or closed pull request ------------------------------------


def test_after_a_merge_that_removed_the_branch_a_new_pull_request_is_opened(go, github, record):
    go(record)
    github.merge("billing", 1, delete_branch=True)
    record.add_open_question("Who rotates the keys?")
    outcome, number, _ = go(record)
    assert (outcome, number) == ("opened", 2)
    assert [p["state"] for p in github.repos["billing"].pulls] == ["closed", "open"]


def test_after_a_merge_that_left_the_branch_it_is_moved_to_the_default_branch(go, github, record):
    go(record)
    github.merge("billing", 1)
    record.add_open_question("Who rotates the keys?")
    before = len(github.writes())
    assert go(record)[:2] == ("opened", 2)
    assert github.writes()[before:] == [
        ("PATCH", f"{BASE}/git/refs/heads/docs/review/billing-service"),
        ("PUT", f"{BASE}/contents/docs/review/billing-service.md"),
        ("POST", f"{BASE}/pulls"),
    ]
    repo = github.repos["billing"]
    ahead = [c for c in repo.branches["docs/review/billing-service"] if c not in repo.branches["main"]]
    assert len(ahead) == 1
    assert len(github.open_pulls("billing")) == 1
    assert never_forbidden(github)


def test_after_a_merge_the_same_model_is_not_published_again(go, github, record):
    go(record)
    github.merge("billing", 1)
    assert go(record, today="2026-12-05") == ("unchanged", None, None)
    assert len(github.repos["billing"].pulls) == 1


def test_a_closed_pull_request_is_reported_so_that_a_person_can_be_asked(go, github, record):
    _, _, url = go(record)
    github.close("billing", 1)
    _, found = go.survey(record)
    assert found.closed_pull == {"number": 1, "url": url}
    assert not found.open_pull


def test_a_merged_pull_request_is_not_reported_as_closed(go, github, record):
    go(record)
    github.merge("billing", 1)
    record.add_open_question("Who rotates the keys?")
    assert not go.survey(record)[1].closed_pull


def test_a_persons_commit_on_the_branch_after_a_merge_is_not_undone(go, github, record):
    go(record)
    github.merge("billing", 1)
    github.push("billing", "docs/review/billing-service", {"extra.md": "a person's work"})
    record.add_open_question("Who rotates the keys?")
    before = len(github.writes())
    assert reason(lambda: go(record)) == "branch_not_mine"
    assert len(github.writes()) == before
    assert github.repos["billing"].files("docs/review/billing-service")["extra.md"] == "a person's work"


# --- a repeat is safe ---------------------------------------------------------


def one_branch_and_one_pull(github):
    repo = github.repos["billing"]
    return (set(repo.branches) == {"main", "docs/review/billing-service"}
            and len(github.open_pulls("billing")) == 1)


def test_the_same_request_twice_leaves_one_branch_and_one_pull_request(go, github, record):
    go(record)
    assert go(record)[0] == "unchanged"
    assert one_branch_and_one_pull(github)
    assert len(github.repos["billing"].pulls) == 1


@pytest.mark.parametrize("failing", ["POST /repos/ExampleOrg/billing/git/refs",
                                     "PUT /repos/ExampleOrg/billing/contents",
                                     "POST /repos/ExampleOrg/billing/pulls"])
@pytest.mark.parametrize("lost_answer", [False, True])
def test_asking_again_after_a_failure_carries_on_from_what_is_there(github, record, failing, lost_answer):
    """Each write fails in turn. With lost_answer the write happened and only its answer was lost."""
    go = Publisher(github)
    if lost_answer:
        send = github.send
        state = {"done": False}

        def lossy(method, url, headers, body, timeout):
            answer = send(method, url, headers, body, timeout)
            if not state["done"] and failing in f"{method} {url.replace('https://api.github.com', '')}":
                state["done"] = True
                raise TimeoutError("lost")
            return answer

        go.app.send = lossy
    else:
        github.fail(500, on=failing)
    assert reason(lambda: go(record)) == "unavailable"

    outcome, number, _ = go(record)
    assert outcome in ("opened", "unchanged") and number == 1
    assert one_branch_and_one_pull(github)
    assert github.repos["billing"].files("docs/review/billing-service")[PATH] == model(record)
    assert never_forbidden(github)


def test_github_saying_the_pull_request_already_exists_is_treated_as_found(go, github, record):
    repo, found = go.survey(record)
    Publisher(github)(record)  # another request got there first
    outcome, number, _ = publish.carry_out(repo, record, found, PATH, model(record), AGENT)
    assert (outcome, number) == ("opened", 1)
    assert one_branch_and_one_pull(github)


def test_a_branch_that_appeared_and_is_not_the_agents_stops_it(go, github, record):
    repo, found = go.survey(record)
    github.push("billing", "docs/review/billing-service", {"x.md": "a person's"})
    before = len(github.writes())
    assert reason(lambda: publish.carry_out(
        repo, record, found, PATH, model(record), AGENT)) == "branch_not_mine"
    assert github.writes()[before:] == [("POST", f"{BASE}/git/refs")]
    assert "x.md" in github.repos["billing"].files("docs/review/billing-service")


def test_a_rule_that_forbids_the_branch_is_cannot_write(go, github, record):
    github.repos["billing"].refuses_branches = True
    assert reason(lambda: go(record)) == "cannot_write"


def test_a_publication_that_runs_out_of_time_between_writes_stops(github, record):
    go = Publisher(github)
    sleep = go.clock.sleep

    def slow(seconds):
        sleep(seconds)
        go.clock.now += 50  # GitHub is very slow after the first write

    go.app.sleep = slow
    assert reason(lambda: go(record)) == "unavailable"
    assert github.writes() == [("POST", f"{BASE}/git/refs")]
    go.app.sleep = sleep
    assert go(record)[0] == "opened"
    assert one_branch_and_one_pull(github)


# --- a document of any kind ---------------------------------------------------


def test_the_steps_know_nothing_of_sessions(github):
    """The steps take a branch, a document, a path and the words, whatever the document is."""
    app = app_for(github)
    repo = app.open("billing")
    recognise = lambda text: ("same", "") if text.startswith("# Notes") else None
    found = pulls.survey(repo, "docs/notes", "docs/notes.md", "# Notes\n\nbody\n", recognise,
                         lambda a, b: a == b)
    outcome, _, _ = pulls.carry_out(repo, "docs/notes", found, "docs/notes.md", "# Notes\n\nbody\n",
                                    "Some notes", "About them", "Add notes", "Update notes")
    assert outcome == "opened"
    assert github.repos["billing"].pulls[0]["title"] == "Some notes"


# --- the stand-in itself ------------------------------------------------------


def test_the_stand_in_reports_a_write_to_the_default_branch_and_an_unknown_call(record):
    """What the other tests rely on: the agent hides errors, the stand-in does not."""
    hub = FakeGitHub()
    hub.add("billing")
    repo = app_for(hub).open("billing")
    with pytest.raises(Failed):
        repo.write("PUT", "/contents/x.md", {"message": "m", "content": "eA==", "branch": "main"},
                   accept=(201,))
    with pytest.raises(Failed):
        repo.write("PUT", "/pulls/1/merge", {}, accept=(200,))
    with pytest.raises(Failed):
        repo.write("DELETE", "/git/refs/heads/docs/review/billing-service", None, accept=(204,))
    assert len(hub.broken) == 3
    with pytest.raises(AssertionError):
        hub.check()
