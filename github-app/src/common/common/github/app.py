"""Acting on GitHub as the agent's own app.

The agent publishes as a GitHub App, not as a person. This module knows
how to be that app and how to call GitHub, and nothing about what is published:

- The app's key is read from Secrets Manager and kept in memory for five minutes.
- A short proof of identity is signed with it, and exchanged for a token that
  lasts an hour and is narrowed to one repository.
- Every call is made here. A failure is turned into one key, a reason a person
  can act on, at the place it happens. Only the key travels on.
- Writes are made one at a time, a second apart, as GitHub asks.
- One call has ten seconds and one publication forty-five in all.

Nothing here logs a request, a response, an exception, a token or the key.
GitHub's errors can quote what was sent, so none of their text is kept.

There is no function here that merges, closes or removes anything.
"""

import base64
import datetime
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
USER_AGENT = "agentcore-agent"

# A repository's name, as GitHub allows it. Shared with the tools that read.
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")

CALL_SECONDS = 10
PUBLICATION_SECONDS = 45
SECONDS_BETWEEN_WRITES = 1
KEY_KEPT_SECONDS = 5 * 60
TOKEN_MARGIN_SECONDS = 5 * 60
PROOF_BACKDATED_SECONDS = 60
PROOF_LASTS_SECONDS = 9 * 60  # GitHub allows ten minutes at most.

PERMISSIONS = {"contents": "write", "pull_requests": "write", "metadata": "read"}

ENV_CLIENT_ID = "GITHUB_APP_CLIENT_ID"
ENV_KEY_SECRET = "GITHUB_APP_KEY_SECRET_ARN"

REDIRECTS = (301, 302, 307, 308)


class Failed(Exception):
    """Publishing cannot go on. The reason is one of a fixed set of keys, and nothing else."""

    def __init__(self, reason, link=None, detail=None):
        super().__init__(reason)
        self.reason = reason
        self.link = link      # a pull request's address, when the reason is about one
        self.detail = detail  # which form of the reason, from a fixed few words


def set_up():
    """Say whether this deployment has been given the app's client ID and its key."""
    return bool(os.environ.get(ENV_CLIENT_ID) and os.environ.get(ENV_KEY_SECRET))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(method, url, headers, body, timeout):
    """Make one call to GitHub, following no redirect. Return (status, headers, body).

    Raises Failed("unavailable") when there is no answer in time.
    """
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as error:
        try:
            content = error.read()
        except Exception:
            content = b""
        return error.code, {k.lower(): v for k, v in (error.headers or {}).items()}, content
    except Exception:
        pass
    # Raised here, outside the handler, so that nothing of the error travels with it.
    raise Failed("unavailable")


def _limited(status, headers):
    return status == 429 or (
        status == 403 and (headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers)
    )


def _reason(status, headers):
    """Return the key for an answer that was not expected."""
    if status == 401:
        return "no_identity"
    if status in REDIRECTS:
        return "moved"
    if _limited(status, headers) or status >= 500:
        return "unavailable"
    if status == 404:
        return "not_visible"
    return "cannot_write"


def read_key(text):
    """Return the app's key as PEM bytes, from PEM or from base64 of PEM.

    Raises Failed("no_identity") when it is neither.
    """
    text = (text or "").strip()
    if "-----BEGIN" not in text:
        try:
            text = base64.b64decode("".join(text.split()), validate=True).decode("ascii").strip()
        except Exception:
            text = ""
    if "-----BEGIN" not in text or "PRIVATE KEY-----" not in text:
        raise Failed("no_identity")
    return text.encode("ascii")


def _expiry(value):
    try:
        when = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return when.timestamp()
    except ValueError:
        return 0


class App:
    """The agent's app: its key, its tokens and the calls it makes."""

    def __init__(self, org, client_id=None, secret_id=None, secrets=None, send=send,
                 clock=time.time, sleep=time.sleep):
        self.org = org
        self.client_id = client_id if client_id is not None else os.environ.get(ENV_CLIENT_ID)
        self.secret_id = secret_id if secret_id is not None else os.environ.get(ENV_KEY_SECRET)
        self._secrets = secrets
        self.send = send
        self.clock = clock
        self.sleep = sleep
        self._key = None        # (PEM bytes, when it was read)
        self._tokens = {}       # repository's name in lower case -> (token, slug, expires at)
        self._last_write = None

    @property
    def set_up(self):
        return bool(self.client_id and self.secret_id)

    # --- the key and the proof ------------------------------------------------

    def _secrets_client(self):
        if self._secrets is None:
            import boto3  # Not needed, and not loaded, where publishing is off.
            self._secrets = boto3.client("secretsmanager")
        return self._secrets

    def key(self):
        """Return the key, read from Secrets Manager at most once in five minutes."""
        now = self.clock()
        if self._key and now - self._key[1] < KEY_KEPT_SECONDS:
            return self._key[0]
        if not self.set_up:
            raise Failed("not_set_up")
        held = None
        try:
            held = self._secrets_client().get_secret_value(SecretId=self.secret_id)["SecretString"]
        except Exception:
            pass  # Its text may name the secret; none of it is kept.
        if held is None:
            raise Failed("no_identity")
        self._key = (read_key(held), now)
        return self._key[0]

    def proof(self):
        """Return a signed proof that this is the app, good for a few minutes."""
        import jwt  # PyJWT, with cryptography, already in the image.

        now = int(self.clock())
        key = self.key()
        try:
            return jwt.encode(
                {"iat": now - PROOF_BACKDATED_SECONDS, "exp": now + PROOF_LASTS_SECONDS,
                 "iss": self.client_id},
                key, algorithm="RS256",
            )
        except Exception:
            pass  # A signing error can quote the key.
        raise Failed("no_identity")

    # --- one repository -------------------------------------------------------

    def open(self, repository):
        """Return a way to call GitHub about one repository, with its time started."""
        return Repository(self, repository)

    def _call(self, method, url, bearer, body, deadline, write=False):
        """Make one call within what is left of the time. Return (status, headers, parsed body)."""
        if write and self._last_write is not None:
            wait = self._last_write + SECONDS_BETWEEN_WRITES - self.clock()
            if wait >= deadline - self.clock():
                raise Failed("unavailable")
            if wait > 0:
                self.sleep(wait)
        left = deadline - self.clock()
        if left <= 0:
            raise Failed("unavailable")
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        answer = None
        try:
            answer = self.send(method, url, headers, data, min(CALL_SECONDS, left))
        except Exception:
            pass  # Whatever went wrong, only "unavailable" is kept.
        if write:
            self._last_write = self.clock()
        if answer is None:
            raise Failed("unavailable")
        status, answered, content = answer
        try:
            parsed = json.loads(content) if content else None
        except ValueError:
            parsed = None
        return status, answered, parsed

    def _token(self, repository, deadline):
        """Return (token, the app's account name) for one repository."""
        held = self._tokens.get(repository.lower())
        if held and held[2] - self.clock() > TOKEN_MARGIN_SECONDS:
            return held[0], held[1]

        quoted = urllib.parse.quote(repository, safe="")
        proof = self.proof()
        status, headers, found = self._call(
            "GET", f"{API}/repos/{self.org}/{quoted}/installation", proof, None, deadline)
        if status == 404:
            # GitHub will not say whether it is missing or private. A public one can be seen.
            seen, _, about = self._call("GET", f"{API}/repos/{self.org}/{quoted}", None, None, deadline)
            public = seen == 200 and isinstance(about, dict) and about.get("private") is False
            raise Failed("not_installed" if public else "not_visible")
        if status != 200 or not isinstance(found, dict):
            raise Failed(_reason(status, headers))
        if found.get("suspended_at"):
            raise Failed("suspended")

        status, headers, given = self._call(
            "POST", f"{API}/app/installations/{found.get('id')}/access_tokens", proof,
            {"repositories": [repository], "permissions": PERMISSIONS}, deadline)
        if status != 201 or not isinstance(given, dict) or not given.get("token"):
            raise Failed(_reason(status, headers))
        slug = f"{found.get('app_slug')}[bot]"
        self._tokens[repository.lower()] = (given["token"], slug, _expiry(given.get("expires_at")))
        return given["token"], slug


class Repository:
    """Calls to GitHub about one repository, as the app, within one publication's time."""

    def __init__(self, app, name):
        self.app = app
        self.name = name
        self.deadline = app.clock() + PUBLICATION_SECONDS
        self._token = None
        self.bot = None  # the app's account name, as GitHub shows it on what the app made

    def _base(self):
        return f"{API}/repos/{self.app.org}/{urllib.parse.quote(self.name, safe='')}"

    def connect(self):
        """Prove who the agent is and get a token for this repository."""
        if self._token is None:
            self._token, self.bot = self.app._token(self.name, self.deadline)
        return self

    def call(self, method, path, body=None, write=False, accept=(200,)):
        """Make one call. Return (status, parsed body) when the status is one of `accept`.

        Any other answer raises Failed with its reason.
        """
        self.connect()
        status, headers, parsed = self.app._call(
            method, self._base() + path, self._token, body, self.deadline, write=write)
        if status not in accept:
            raise Failed(_reason(status, headers))
        return status, parsed

    def get(self, path, accept=(200,)):
        return self.call("GET", path, accept=accept)

    def write(self, method, path, body, accept):
        return self.call(method, path, body=body, write=True, accept=accept)


_app = None


def app(org):
    """Return the one App of this process, so that its key and tokens are kept between requests."""
    global _app
    if _app is None or _app.org != org:
        _app = App(org)
    return _app
