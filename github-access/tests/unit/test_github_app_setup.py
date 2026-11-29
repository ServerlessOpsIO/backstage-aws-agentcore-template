"""Unit tests for the command that creates the agent's GitHub App. Nothing here contacts GitHub."""

import base64
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from common.github import app as github_app
import github_app_setup as setup

PEM = "-----BEGIN RSA PRIVATE KEY-----\nKEY-LINE-ONE\nKEY-LINE-TWO\n-----END RSA PRIVATE KEY-----\n"
ANSWER = {
    "id": 7, "name": "Dee", "slug": "dee", "html_url": "https://github.com/apps/dee",
    "client_id": "Iv23liCLIENT", "client_secret": "CLIENT-SECRET-VALUE",
    "webhook_secret": "WEBHOOK-SECRET-VALUE", "pem": PEM,
}


class Gh:
    """The gh command: remembers what it was run with, and can be told to fail."""

    def __init__(self, failing=(), variable_exists=False):
        self.runs = []
        self.failing = failing
        self.variable_exists = variable_exists

    def __call__(self, arguments, value=None, run=None):
        self.runs.append((arguments, value))
        if arguments[:2] == ["variable", "get"]:
            return self.variable_exists
        return not any(arguments[:len(f)] == list(f) for f in self.failing)

    def said(self):
        return json.dumps(self.runs)


# --- the manifest -------------------------------------------------------------


def test_the_manifest_asks_for_exactly_what_the_agent_uses():
    manifest = setup.load_manifest()
    assert manifest["default_permissions"] == github_app.PERMISSIONS
    assert manifest["public"] is False
    assert manifest["default_events"] == []
    assert manifest["hook_attributes"]["active"] is False
    assert "workflows" not in manifest["default_permissions"]
    assert manifest["name"] == ${{ values.github_app_name | dump }} and manifest["url"].startswith("https://github.com/")
    assert "redirect_url" not in manifest  # added when it is sent, to wherever this computer listens


def test_a_file_that_is_not_a_manifest_is_refused(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text("{}")
    with pytest.raises(setup.SetupError):
        setup.load_manifest(path)


def test_the_form_sends_the_manifest_to_the_organisation_with_the_state():
    page = setup.form_page("ExampleOrg", "STATE-1", {"name": 'A "quoted" <name>', "url": "u"})
    assert 'action="https://github.com/organizations/ExampleOrg/settings/apps/new?state=STATE-1"' in page
    assert 'method="post"' in page and 'name="manifest"' in page
    assert "\\&quot;quoted\\&quot; &lt;name&gt;" in page and "<name>" not in page


# --- GitHub's answer in the browser -------------------------------------------


@pytest.mark.parametrize("query, expected", [
    ("code=abc123&state=STATE-1", "abc123"),
    ("state=STATE-1&code=abc123", "abc123"),
    ("code=abc123&state=OTHER", None),
    ("code=abc123", None),
    ("state=STATE-1", None),
    ("code=abc/../x&state=STATE-1", None),
    ("code=" + "a" * 201 + "&state=STATE-1", None),
])
def test_only_githubs_answer_to_this_run_is_taken(query, expected):
    assert setup.code_from(query, "STATE-1") == expected


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def test_the_page_is_served_on_this_computer_and_the_code_comes_back():
    seen = {}

    def browser(address):
        def person():
            seen["address"] = address
            seen["form"] = fetch(address)
            seen["wrong"] = fetch(address + "created?code=stolen&state=WRONG")
            seen["elsewhere"] = fetch(address + "anything")
            seen["right"] = fetch(address + "created?code=abc123&state=STATE-1")
        seen["thread"] = threading.Thread(target=person)
        seen["thread"].start()

    said = []
    code = setup.wait_for_code("ExampleOrg", "STATE-1", {"name": "Dee", "url": "u"},
                               open_browser=browser, out=said.append, wait_seconds=10)
    seen["thread"].join(5)
    assert code == "abc123"
    assert seen["address"].startswith("http://127.0.0.1:")
    status, form = seen["form"]
    assert status == 200 and "settings/apps/new?state=STATE-1" in form
    assert "&quot;redirect_url&quot;: &quot;" + seen["address"] + "created&quot;" in form
    assert seen["wrong"][0] == 400 and seen["elsewhere"][0] == 404 and seen["right"][0] == 200
    assert "abc123" not in "".join(said)


def test_no_answer_in_time_is_a_failure():
    with pytest.raises(setup.SetupError) as caught:
        setup.wait_for_code("ExampleOrg", "STATE-1", {"url": "u"}, open_browser=lambda a: None,
                            out=lambda line: None, wait_seconds=0)
    assert "No answer came back" in str(caught.value)


# --- taking the app from GitHub -----------------------------------------------


def test_the_code_is_exchanged_and_only_what_is_needed_is_kept():
    asked = []
    app = setup.exchange("abc123", post=lambda url: (asked.append(url), (201, dict(ANSWER)))[1])
    assert asked == ["https://api.github.com/app-manifests/abc123/conversions"]
    assert app == {"name": "Dee", "slug": "dee", "html_url": "https://github.com/apps/dee",
                   "client_id": "Iv23liCLIENT", "pem": PEM}


@pytest.mark.parametrize("answer", [
    (404, None), (422, None), (0, None), (201, None), (201, {**ANSWER, "pem": ""}),
    (201, {**ANSWER, "client_id": None}), (201, {**ANSWER, "pem": "not a key"}),
])
def test_an_answer_that_is_not_an_app_is_a_failure_that_says_nothing_secret(answer):
    with pytest.raises(setup.SetupError) as caught:
        setup.exchange("abc123", post=lambda url: answer)
    for secret in ("KEY-LINE", "CLIENT-SECRET", "WEBHOOK-SECRET", "abc123"):
        assert secret not in str(caught.value)


# --- storing ------------------------------------------------------------------


def test_the_key_is_stored_base64_on_one_line_and_the_agent_can_read_it():
    value = setup.encoded(PEM)
    assert "\n" not in value and " " not in value
    assert base64.b64decode(value).decode() == PEM
    assert github_app.read_key(value) == PEM.strip().encode()


def test_the_key_and_the_client_id_go_to_gh_on_standard_input_and_nowhere_else():
    gh = Gh()
    setup.store({"client_id": "Iv23liCLIENT", "pem": PEM}, ["--repo", "o/r"], gh)
    assert gh.runs == [
        (["secret", "set", "X_GITHUB_APP_PRIVATE_KEY_B64", "--repo", "o/r"], setup.encoded(PEM)),
        (["variable", "set", "X_GITHUB_APP_CLIENT_ID", "--repo", "o/r"], "Iv23liCLIENT"),
    ]
    for arguments, _ in gh.runs:
        assert "KEY-LINE" not in " ".join(arguments) and setup.encoded(PEM) not in arguments


def test_gh_is_given_a_value_on_standard_input():
    ran = {}

    def run(command, **options):
        ran.update(command=command, **options)
        return SimpleNamespace(returncode=0)

    assert setup.gh(["secret", "set", "NAME"], "the value", run=run) is True
    assert ran["command"] == ["gh", "secret", "set", "NAME"] and ran["input"] == "the value"
    assert setup.gh(["x"], run=lambda *a, **k: SimpleNamespace(returncode=1)) is False

    def missing(*a, **k):
        raise FileNotFoundError("gh")

    assert setup.gh(["x"], run=missing) is False


def test_when_the_key_cannot_be_stored_the_client_id_is_not_and_the_person_is_told_what_to_do():
    gh = Gh(failing=[("secret", "set")])
    with pytest.raises(setup.SetupError) as caught:
        setup.store({"client_id": "Iv23liCLIENT", "pem": PEM}, [], gh)
    assert "delete that key and generate a new one" in str(caught.value)
    assert "KEY-LINE" not in str(caught.value) and setup.encoded(PEM) not in str(caught.value)
    assert not any(arguments[:2] == ["variable", "set"] for arguments, _ in gh.runs)


def test_when_only_the_client_id_cannot_be_stored_the_person_is_given_the_command():
    with pytest.raises(setup.SetupError) as caught:
        setup.store({"client_id": "Iv23liCLIENT", "pem": PEM}, [], Gh(failing=[("variable", "set")]))
    assert "gh variable set X_GITHUB_APP_CLIENT_ID --body Iv23liCLIENT" in str(caught.value)


# --- the whole command --------------------------------------------------------


def run_create(gh, argv=("create",), answer=ANSWER, monkeypatch=None):
    said = []
    monkeypatch.setattr(setup, "gh", gh)
    monkeypatch.setattr(setup, "wait_for_code", lambda org, state, manifest: "abc123")
    monkeypatch.setattr(setup, "post", lambda url: (201, dict(answer)))
    monkeypatch.setattr(setup, "create", lambda args, out: create(args, out, gh))
    code = setup.main(list(argv), out=said.append)
    return code, "\n".join(said)


create_command = setup.create


def create(args, out, gh):
    return create_command(args, out, wait=lambda org, state, manifest: "abc123",
                          exchange=lambda code: setup.exchange(code, post=lambda url: (201, dict(ANSWER))),
                          gh=gh)


def test_creating_stores_both_values_and_says_what_is_left(monkeypatch):
    gh = Gh()
    code, said = run_create(gh, monkeypatch=monkeypatch)
    assert code == 0
    assert 'Created the app "Dee": https://github.com/apps/dee' in said
    assert "https://github.com/apps/dee/installations/new" in said
    assert "Run the Main workflow" in said
    assert [arguments[:3] for arguments, _ in gh.runs] == [
        ["auth", "status"], ["variable", "get", "X_GITHUB_APP_CLIENT_ID"],
        ["secret", "set", "X_GITHUB_APP_PRIVATE_KEY_B64"], ["variable", "set", "X_GITHUB_APP_CLIENT_ID"]]
    for secret in ("KEY-LINE", setup.encoded(PEM), "CLIENT-SECRET", "WEBHOOK-SECRET", "abc123"):
        assert secret not in said
    assert "CLIENT-SECRET" not in gh.said() and "WEBHOOK-SECRET" not in gh.said()


def test_an_app_that_seems_to_exist_is_not_made_again(monkeypatch):
    gh = Gh(variable_exists=True)
    code, said = run_create(gh, monkeypatch=monkeypatch)
    assert code == 1 and "already set" in said and "--replace" in said
    assert not any(arguments[0] == "secret" for arguments, _ in gh.runs)

    gh = Gh(variable_exists=True)
    code, _ = run_create(gh, ("create", "--replace"), monkeypatch=monkeypatch)
    assert code == 0 and any(arguments[0] == "secret" for arguments, _ in gh.runs)


def test_without_gh_signed_in_nothing_is_started(monkeypatch):
    gh = Gh(failing=[("auth", "status")])
    code, said = run_create(gh, monkeypatch=monkeypatch)
    assert code == 1 and "gh auth login" in said and len(gh.runs) == 1


def test_another_repository_can_be_named(monkeypatch):
    gh = Gh()
    run_create(gh, ("create", "--repo", "ExampleOrg/other"), monkeypatch=monkeypatch)
    assert all(arguments[-2:] == ["--repo", "ExampleOrg/other"] for arguments, _ in gh.runs[1:])


def test_the_manifest_can_be_printed(capsys):
    said = []
    assert setup.main(["manifest"], out=said.append) == 0
    assert json.loads(said[0]) == setup.load_manifest()
