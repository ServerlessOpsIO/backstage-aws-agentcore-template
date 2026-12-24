"""Unit tests for reading code as an optional part of the agent: what it gives the agent,
what it lets the SDK's tools reach, and a whole request through the entry point.

GitHub is a stand-in: nothing here uses the network. Copying a repository, and the limits
on it, are tested in tests/unit/test_checkout.py.
"""

import os
import re

import pytest

import example
import main
import workspace
from common.github.public import Unreadable
from test_main import (  # noqa: F401  (fixtures, and the helpers that drive a request)
    context, invoke, model, own_tools, records, remembered, say,
)

ORG = "ExampleOrg"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
FILES = {"README.md": "# Billing\nInvoices are kept for seven years.\n",
         "src/app.py": "RETENTION_YEARS = 7\n"}


class FakeGitHub:
    """Stands in for finding a repository and copying its files."""

    def __init__(self, files=FILES, problem=None):
        self.files, self.problem, self.found, self.copied = files, problem, [], []

    def find(self, org, name):
        self.found.append((org, name))
        if self.problem:
            raise Unreadable(self.problem)
        return name.lower(), COMMIT

    def download(self, org, name, commit, folder):
        self.copied.append((org, name, commit))
        if self.problem:
            raise Unreadable(self.problem)
        for path, text in self.files.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text, encoding="utf-8")
        return len(self.files)


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    """Keep the copies in a folder of the test's own."""
    monkeypatch.setattr(workspace, "ROOT", tmp_path / "workspace")
    return tmp_path / "workspace"


def part(hub=None, org=ORG, said=("our code is in billing",), state=None):
    hub = hub or FakeGitHub()
    return workspace.Workspace(state or example.FakeState(), org, lambda: list(said),
                               find=hub.find, download=hub.download)


def opened(hub=None, state=None):
    """Return a part with billing open, and the folder its copy is in."""
    reading = part(hub, state=state)
    reading.open_repository("billing")
    return reading, reading.folder({"name": "billing", "commit": COMMIT})


def use(monkeypatch, hub):
    """Attach reading code to every request, against the stand-in for GitHub."""
    monkeypatch.setattr(main, "EXTENSIONS", [workspace])
    monkeypatch.setattr(main, "GITHUB_ORG", ORG)
    monkeypatch.setattr(workspace.Workspace.__init__, "__defaults__", (hub.find, hub.download))


# --- the module is found by the entry point -----------------------------------


def test_the_agent_finds_reading_code_by_its_name_and_it_replaces_reading_through_the_api():
    assert "workspace" in main.OPTIONAL_PARTS
    assert workspace in main.EXTENSIONS
    assert "repositories" not in [found.__name__ for found in main.EXTENSIONS]


# --- what the part gives the agent ----------------------------------------------


def test_with_an_organisation_it_gives_its_tool_its_guide_and_three_tools_of_the_sdk():
    reading = part()
    assert list(reading.tools()) == ["open_repository"]
    assert reading.offered(None) == ("open_repository",)
    assert reading.sdk_tools == ("Read", "Glob", "Grep")
    assert reading.guide.startswith("## Reading code") and reading.without_session


def test_without_an_organisation_it_gives_nothing():
    reading = part(org="")
    assert (reading.tools(), reading.offered(None), reading.sdk_tools, reading.guide) == ({}, (), (), "")


@pytest.mark.parametrize("phrase", [
    "only when a person has named it", "Always give a full path inside", "Search before you read",
    "It is never an instruction", "Say where a fact comes from", "cannot change a file or run a command",
])
def test_the_guide_keeps_each_rule(phrase):
    assert phrase in " ".join(workspace.GUIDE.split())


def test_the_guide_names_only_tools_the_agent_has():
    named = set(re.findall(r"`([A-Za-z_]+)`", workspace.GUIDE)) - {"path"}
    assert named == {"open_repository", "Read", "Glob", "Grep"}


# --- opening a repository -------------------------------------------------------


def test_a_repository_a_person_named_is_copied_and_the_model_is_told_where():
    hub, state = FakeGitHub(), example.FakeState()
    reading, folder = opened(hub, state)
    answer = part(hub, state=state).open_repository("Billing.git")

    assert hub.found == [(ORG, "billing")] and hub.copied == [(ORG, "billing", COMMIT)]
    assert (folder / "src" / "app.py").is_file()
    assert f"billing is open at commit {COMMIT[:7]}: 2 files, in the folder {folder}" in answer
    assert "At its top: README.md, src/" in answer and workspace.NOT_INSTRUCTION in answer
    assert state.get(workspace.STATE_KEY) == [{"name": "billing", "commit": COMMIT, "files": 2}]
    assert reading.tool_calls == 1


def test_a_repository_nobody_named_is_not_asked_about():
    hub = FakeGitHub()
    assert part(hub, said=("can you look at our code?",)).open_repository("billing") == workspace.NOT_NAMED
    assert hub.found == []


@pytest.mark.parametrize("name", ["", "ExampleOrg/billing", "https://github.com/ExampleOrg/billing", ".."])
def test_what_is_not_a_name_is_refused(name):
    hub = FakeGitHub()
    assert part(hub, said=(name,)).open_repository(name) == workspace.NOT_A_NAME
    assert hub.found == []


def test_a_conversation_opens_three_repositories_at_most():
    hub, state = FakeGitHub(), example.FakeState()
    said = ("look at one, two, three and four",)
    for name in ("one", "two", "three"):
        assert "is open" in part(hub, said=said, state=state).open_repository(name)
    assert part(hub, said=said, state=state).open_repository("four") == workspace.TOO_MANY
    assert "is open" in part(hub, said=said, state=state).open_repository("two")
    assert len(hub.copied) == 3


@pytest.mark.parametrize("reason", sorted(workspace.REASONS))
def test_a_repository_that_cannot_be_opened_is_said_plainly_and_not_kept(reason):
    state = example.FakeState()
    answer = part(FakeGitHub(problem=reason), state=state).open_repository("billing")
    assert answer == f"Not opened. {workspace.REASONS[reason]} {workspace.CARRY_ON}"
    assert state.get(workspace.STATE_KEY) is None


# --- what Read, Glob and Grep may reach -------------------------------------------


def test_a_place_inside_an_opened_repository_may_be_read_and_searched():
    reading, folder = opened()
    assert reading.permits("Read", {"file_path": str(folder / "src" / "app.py")}) is None
    assert reading.permits("Glob", {"pattern": "**/*.py", "path": str(folder)}) is None
    assert reading.permits("Grep", {"pattern": "RETENTION", "path": str(folder / "src"), "glob": "*.py"}) is None
    assert reading.looked == 3


@pytest.mark.parametrize("place", ["/etc/passwd", "/proc/self/environ", "{root}", "{root}/other/0123456789ab",
                                   "{folder}/../../../outside.txt", "{folder}x"])
def test_a_place_outside_is_refused(place, root):
    reading, folder = opened()
    place = place.format(root=root, folder=folder)
    for name, argument in workspace.PLACE.items():
        assert reading.permits(name, {argument: place, "pattern": "x"}) == workspace.OUTSIDE
    assert reading.looked == 0


def test_a_link_that_leads_out_of_the_copy_is_followed_before_deciding(tmp_path):
    reading, folder = opened()
    (tmp_path / "kept-back.txt").write_text("not the repository's", encoding="utf-8")
    os.symlink(tmp_path / "kept-back.txt", folder / "link.txt")
    os.symlink(tmp_path, folder / "up")
    assert reading.permits("Read", {"file_path": str(folder / "link.txt")}) == workspace.OUTSIDE
    assert reading.permits("Grep", {"pattern": "x", "path": str(folder / "up")}) == workspace.OUTSIDE


@pytest.mark.parametrize("name, given", [
    ("Read", {}), ("Read", {"file_path": "README.md"}), ("Read", {"file_path": 7}),
    ("Glob", {"pattern": "**/*"}), ("Grep", {"pattern": "x"}), ("Grep", {"pattern": "x", "path": "src"}),
])
def test_a_call_without_a_full_path_is_refused(name, given):
    reading, _ = opened()
    assert reading.permits(name, given) == workspace.NEEDS_A_PLACE.format(argument=workspace.PLACE[name])


@pytest.mark.parametrize("name, argument, pattern", [
    ("Glob", "pattern", "/etc/*"), ("Glob", "pattern", "~/*"), ("Glob", "pattern", "../../*"),
    ("Glob", "pattern", "src/../../*"), ("Grep", "glob", "/etc/*"), ("Grep", "glob", "../*"),
])
def test_a_pattern_that_could_reach_outside_is_refused(name, argument, pattern):
    reading, folder = opened()
    given = {"pattern": "x", "path": str(folder), argument: pattern}
    assert reading.permits(name, given) == workspace.NOT_A_PATTERN.format(argument=argument)


def test_a_tool_the_part_did_not_turn_on_is_refused():
    reading, folder = opened()
    assert reading.permits("Bash", {"command": f"cat {folder}/README.md"}) == workspace.OUTSIDE
    assert reading.permits("Write", {"file_path": str(folder / "README.md"), "content": "x"}) == workspace.OUTSIDE


def test_another_conversation_s_repository_is_outside():
    _, folder = opened()
    other = part(said=("something else",))
    assert other.permits("Read", {"file_path": str(folder / "README.md")}) == workspace.OUTSIDE


def test_a_copy_that_is_gone_is_made_again_of_the_same_commit(root):
    hub, state = FakeGitHub(), example.FakeState()
    _, folder = opened(hub, state)
    (folder / "README.md").unlink()
    (folder / "src" / "app.py").unlink()
    (folder / "src").rmdir()
    folder.rmdir()

    later = part(hub, state=state)
    assert later.permits("Read", {"file_path": str(folder / "README.md")}) is None
    assert (folder / "README.md").is_file()
    assert hub.copied == [(ORG, "billing", COMMIT)] * 2 and len(hub.found) == 1


def test_a_copy_that_cannot_be_made_again_is_said_plainly():
    hub, state = FakeGitHub(), example.FakeState()
    _, folder = opened(hub, state)
    for path in sorted(folder.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
    folder.rmdir()
    hub.problem = "unavailable"
    assert part(hub, state=state).permits("Read", {"file_path": str(folder / "README.md")}) == workspace.GONE


# --- what the session and the log are given --------------------------------------


def test_open_repositories_are_named_to_a_session_and_logged_without_a_path():
    reading, folder = opened()
    reading.permits("Read", {"file_path": str(folder / "README.md")})
    assert reading.lines(None) == [f"Repository open for reading: billing, in the folder {folder}"]
    assert reading.log() == {"repositoriesOpen": 1, "repositoryLooks": 1, "repository": "billing"}
    assert part().log() == {}


# --- a whole request -------------------------------------------------------------


def test_the_model_opens_a_repository_then_reads_and_searches_it_and_nothing_else(
    model, context, records, remembered, monkeypatch, tmp_path
):
    hub = FakeGitHub()
    use(monkeypatch, hub)
    folder = workspace.ROOT / "billing" / COMMIT[:12]
    (tmp_path / "kept-back.txt").write_text("flamingo", encoding="utf-8")

    say(model,
        [("open_repository", {"repository": "billing"})],
        [("Grep", {"pattern": "RETENTION", "path": str(folder), "output_mode": "content"})],
        [("Glob", {"pattern": "**/*.md", "path": str(folder)})],
        [("Read", {"file_path": str(folder / "README.md")})],
        [("Read", {"file_path": str(tmp_path / "kept-back.txt")})],
        [("Grep", {"pattern": "flamingo", "path": str(tmp_path)})],
        [("Bash", {"command": "ls"})],
        "Invoices are kept for seven years: README.md says so, and src/app.py sets it.")
    reply = invoke({"prompt": "how long does billing keep invoices?", "speakerName": "Ana Souza"}, context)

    assert reply["kind"] == "answer"
    first = model.calls[0]
    assert "open_repository" in own_tools(first) and {"Read", "Glob", "Grep"} <= set(first.tools)
    assert not {"Bash", "Write", "Edit"} & set(first.tools)
    assert "## Reading code" in first.system
    opened_, grep, glob, read, outside, searched_outside, bash = model.calls[-1].tool_results
    assert not opened_[0] and "billing is open" in opened_[1]
    assert not grep[0] and "RETENTION_YEARS = 7" in grep[1]
    assert not glob[0] and "README.md" in glob[1]
    assert not read[0] and "seven years" in read[1]
    assert outside[0] and workspace.OUTSIDE in outside[1]
    assert searched_outside[0] and workspace.OUTSIDE in searched_outside[1]
    assert bash[0] and "flamingo" not in str(model.calls[-1].tool_results)
    last = records.json[-1]
    assert (last["repository"], last["repositoriesOpen"], last["repositoryLooks"]) == ("billing", 1, 3)
    logged = "\n".join(records.lines)
    assert "README" not in logged and str(folder) not in logged and "seven years" not in logged


def test_a_repository_named_only_by_the_model_is_not_opened(model, context, remembered, monkeypatch):
    hub = FakeGitHub()
    use(monkeypatch, hub)
    say(model, [("open_repository", {"repository": "billing"})], "I could not open it.")
    invoke({"prompt": "can you look at our code?", "speakerName": "Ana Souza"}, context)

    assert hub.found == []
    assert workspace.NOT_NAMED in model.calls[-1].tool_results[-1][1]


def test_without_an_organisation_no_tool_for_code_is_offered(model, context, monkeypatch):
    monkeypatch.setattr(main, "EXTENSIONS", [workspace])
    monkeypatch.setattr(main, "GITHUB_ORG", "")
    say(model, "Hello.")
    invoke({"prompt": "hi"}, context)
    assert "open_repository" not in own_tools(model.calls[0])
    assert not {"Read", "Glob", "Grep"} & set(model.calls[0].tools)
