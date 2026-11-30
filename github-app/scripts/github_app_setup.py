#!/usr/bin/env python3
"""Create the agent's GitHub App from its manifest, and store what the deployment needs.

    pipenv run github-app create

GitHub will not create an app without a person agreeing in a browser, so this
is run by hand, once, by an owner of the organisation. It:

1. opens a page on this computer that sends apps/github/manifest.json to GitHub;
2. waits while you choose "Create GitHub App" there;
3. takes the app's client ID and its first private key from GitHub;
4. stores the client ID as this repository's variable X_GITHUB_APP_CLIENT_ID and
   the key, base64-encoded, as its secret X_GITHUB_APP_PRIVATE_KEY_B64, with the
   gh command.

The key is never written to a file and never printed. It is held in memory for
the seconds between GitHub giving it and gh storing it. The app's client secret
and webhook secret, which the agent does not use, are thrown away.

    pipenv run github-app manifest

prints the manifest and does nothing else.

See docs/handbook/11-github.md. The flow is GitHub's "registering
a GitHub App from a manifest".

Exit codes: 0 done, 1 failed, 2 wrong usage.
"""

import argparse
import base64
import hmac
import html
import http.server
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "apps" / "github" / "manifest.json"

DEFAULT_ORG = "${{ values.github_org }}"
CLIENT_ID_VARIABLE = "X_GITHUB_APP_CLIENT_ID"
KEY_SECRET = "X_GITHUB_APP_PRIVATE_KEY_B64"

API = "https://api.github.com"
WAIT_SECONDS = 15 * 60          # GitHub allows an hour for the whole flow.
CALL_SECONDS = 20
CREATED_PATH = "/created"


class SetupError(Exception):
    """The app could not be set up. The message is fit to print: it holds nothing secret."""


# --- the manifest -------------------------------------------------------------


def load_manifest(path=MANIFEST):
    manifest = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not manifest.get("url"):
        raise SetupError(f"{path} is not a manifest: it needs at least a url.")
    return manifest


def with_redirect(manifest, redirect_url):
    """Return the manifest as it is sent: with where GitHub sends the person afterwards."""
    return {**manifest, "redirect_url": redirect_url}


def new_app_address(org, state):
    return (f"https://github.com/organizations/{urllib.parse.quote(org, safe='')}"
            f"/settings/apps/new?state={urllib.parse.quote(state, safe='')}")


def form_page(org, state, manifest):
    """Return the page that sends the manifest to GitHub. It holds nothing secret."""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Create the agent's GitHub App</title></head>
<body>
<p>Sending the app's manifest to GitHub. If nothing happens, press the button.</p>
<form id="send" method="post" action="{html.escape(new_app_address(org, state), quote=True)}">
<input type="hidden" name="manifest" value="{html.escape(json.dumps(manifest), quote=True)}">
<button type="submit">Continue to GitHub</button>
</form>
<script>document.getElementById("send").submit();</script>
</body></html>
"""


DONE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Done</title></head>
<body><p>{message}</p><p>You can close this tab and go back to the terminal.</p></body></html>
"""


# --- waiting for the person to agree on GitHub --------------------------------


def code_from(query, state):
    """Return the code GitHub sent back, or None when the request is not GitHub's answer to us."""
    values = urllib.parse.parse_qs(query)
    given = (values.get("state") or [""])[0]
    code = (values.get("code") or [""])[0]
    if not code or not hmac.compare_digest(given.encode(), state.encode()):
        return None
    return code if code.isalnum() and len(code) <= 200 else None


def wait_for_code(org, state, manifest, open_browser=webbrowser.open, out=print,
                  wait_seconds=WAIT_SECONDS, clock=time.monotonic):
    """Serve the form on this computer only, and return the code GitHub sends back."""
    found = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):  # The request line holds the code: log nothing.
            pass

        def _page(self, status, body):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if path == "/":
                redirect = f"http://127.0.0.1:{self.server.server_port}{CREATED_PATH}"
                self._page(200, form_page(org, state, with_redirect(manifest, redirect)))
            elif path == CREATED_PATH and "code" not in found:
                code = code_from(query, state)
                if code is None:
                    self._page(400, DONE_PAGE.format(message="That was not GitHub's answer. Nothing was done."))
                else:
                    found["code"] = code
                    self._page(200, DONE_PAGE.format(message="GitHub has created the app."))
            else:
                self._page(404, DONE_PAGE.format(message="Nothing is here."))

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 1
    address = f"http://127.0.0.1:{server.server_port}/"
    try:
        out("Opening your browser. On GitHub, check the name and the permissions, then choose "
            "\"Create GitHub App\".")
        out(f"If the browser does not open, go to {address}")
        open_browser(address)
        deadline = clock() + wait_seconds
        while "code" not in found and clock() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    if "code" not in found:
        raise SetupError("No answer came back from GitHub in time. Nothing was created by this "
                         "command; if an app was created, delete it in the organisation's settings "
                         "and run this again.")
    return found["code"]


# --- taking the app from GitHub -----------------------------------------------


def post(url, timeout=CALL_SECONDS):
    """POST with no body and no credential. Return (status, parsed body or None)."""
    request = urllib.request.Request(url, data=b"", method="POST", headers={
        "Accept": "application/vnd.github+json", "User-Agent": "agentcore-agent-setup",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, None
    except (OSError, ValueError):
        return 0, None


def exchange(code, post=post):
    """Give GitHub the code and return the app it made: its name, addresses, client ID and key.

    Whatever else GitHub sends, such as the client secret, is not kept.
    """
    status, body = post(f"{API}/app-manifests/{urllib.parse.quote(code, safe='')}/conversions")
    if status != 201 or not isinstance(body, dict):
        raise SetupError(f"GitHub would not hand over the app (status {status}). If an app was "
                         "created, delete it in the organisation's settings and run this again.")
    app = {key: body.get(key) for key in ("name", "slug", "html_url", "client_id", "pem")}
    if not app["client_id"] or not app["pem"] or "PRIVATE KEY" not in str(app["pem"]):
        raise SetupError("GitHub's answer had no client ID or no key. Delete the app in the "
                         "organisation's settings and run this again.")
    return app


# --- storing what the deployment needs ----------------------------------------


def encoded(pem):
    """Return the key as the deployment needs it: base64, on one line."""
    return base64.b64encode(pem.encode("ascii")).decode("ascii")


def gh(arguments, value=None, run=subprocess.run):
    """Run gh, giving a value on standard input so that it is in no process list. Return True if it worked."""
    try:
        done = run(["gh", *arguments], input=value, text=True, capture_output=True, check=False)
    except OSError:
        return False
    return done.returncode == 0


def already_set_up(repository, gh=gh):
    return gh(["variable", "get", CLIENT_ID_VARIABLE, *repository])


def store(app, repository, gh=gh):
    """Store the key, then the client ID. The key goes first: without it the client ID turns nothing on."""
    if not gh(["secret", "set", KEY_SECRET, *repository], encoded(app["pem"])):
        raise SetupError(
            f"The app was created, but its key could not be stored as {KEY_SECRET}. The key has "
            "been thrown away. On the app's page, delete that key and generate a new one, and "
            "store it as the handbook says: docs/handbook/11-github.md.")
    if not gh(["variable", "set", CLIENT_ID_VARIABLE, *repository], app["client_id"]):
        raise SetupError(
            f"The key is stored, but the client ID could not be stored as {CLIENT_ID_VARIABLE}. "
            f"Set it by hand: {' '.join(['gh', 'variable', 'set', CLIENT_ID_VARIABLE, '--body', app['client_id'], *repository])}")


# --- the commands -------------------------------------------------------------


def create(args, out=print, wait=wait_for_code, exchange=exchange, gh=gh):
    repository = ["--repo", args.repo] if args.repo else []
    if not gh(["auth", "status"]):
        raise SetupError("The gh command is not signed in. Run: gh auth login")
    if already_set_up(repository, gh) and not args.replace:
        raise SetupError(
            f"{CLIENT_ID_VARIABLE} is already set, so an app seems to exist. To replace its key, "
            "follow the handbook. To make a new app anyway, run this again with --replace.")
    manifest = load_manifest(args.manifest)
    code = wait(args.org, secrets.token_urlsafe(32), manifest)
    app = exchange(code)
    try:
        store(app, repository, gh)
    finally:
        app["pem"] = None
    out("")
    out(f"Created the app \"{app['name']}\": {app['html_url']}")
    out(f"Stored its client ID as the variable {CLIENT_ID_VARIABLE} and its key as the secret {KEY_SECRET}.")
    out("")
    out("Two things are left, and both are yours:")
    out(f"  1. Install it, on chosen repositories only: https://github.com/apps/{app['slug']}/installations/new")
    out("  2. Run the Main workflow, so that the deployment picks the two values up.")
    return 0


def main(argv=None, out=print):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("create", help="Create the app and store its client ID and key.")
    make.add_argument("--org", default=os.environ.get("GITHUB_ORG") or DEFAULT_ORG,
                      help="The organisation that will own the app.")
    make.add_argument("--repo", help="The repository whose variable and secret are set, as OWNER/NAME. "
                                     "Left out: the one this folder belongs to.")
    make.add_argument("--manifest", default=str(MANIFEST))
    make.add_argument("--replace", action="store_true", help="Create an app although one seems to exist.")
    show = commands.add_parser("manifest", help="Print the manifest.")
    show.add_argument("--manifest", default=str(MANIFEST))
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            out(json.dumps(load_manifest(args.manifest), indent=4))
            return 0
        return create(args, out)
    except SetupError as problem:
        out(f"Not done. {problem}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
