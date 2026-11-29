"""A stand-in for GitHub, for tests.

It holds repositories, branches, files and pull requests, answers the calls the
agent makes as GitHub would, and remembers every call. A call it does not know
fails the test, so the agent cannot quietly start doing something new: there is
no answer here for merging, closing or deleting anything.
"""

import base64
import hashlib
import json
import re
import urllib.parse

API = "https://api.github.com"
ERROR_TEXT = "GITHUB-ERROR-TEXT-that-must-never-be-repeated"
WRITES = ("POST", "PUT", "PATCH", "DELETE")


def _sha(*parts):
    return hashlib.sha1("\x00".join(str(p) for p in parts).encode()).hexdigest()


class Repo:
    def __init__(self, name, public, default, installed, archived, empty, suspended, moved):
        self.name = name
        self.public = public
        self.default = default
        self.installed = installed
        self.archived = archived
        self.suspended = suspended
        self.moved = moved
        self.branches = {}  # name -> list of commits; a commit is {"sha", "author", "verified", "files"}
        self.pulls = []     # {"number", "head", "base", "state", "merged", "user", "title", "body"}
        self.refuses_branches = False
        if not empty:
            self.branches[default] = [self.commit({"README.md": "# A repository\n"}, "a-person", False)]

    def commit(self, files, author, verified, message=""):
        return {"sha": _sha(self.name, json.dumps(files, sort_keys=True), author, message),
                "author": author, "verified": verified, "files": dict(files), "message": message}

    def files(self, branch):
        return self.branches[branch][-1]["files"]

    def head(self, branch):
        return self.branches[branch][-1]["sha"]


class FakeGitHub:
    def __init__(self, org="ExampleOrg", slug="dee"):
        self.org = org
        self.slug = slug
        self.bot = f"{slug}[bot]"
        self.repos = {}
        self.calls = []       # (method, path, is a write)
        self.tokens = {}      # token -> repository's name in lower case
        self.token_requests = []
        self.proofs = []
        self._failures = []
        self._next_pull = 0
        self.broken = []      # rules the agent broke: an unknown call, or a forbidden write

    # --- arranging ------------------------------------------------------------

    def add(self, name, public=False, default="main", installed=True, archived=False, empty=False,
            suspended=False, moved=False):
        repo = Repo(name, public, default, installed, archived, empty, suspended, moved)
        self.repos[name.lower()] = repo
        return repo

    def fail(self, status=None, on="", headers=None, timeout=False, after=0):
        """Make a later call fail: the first whose "METHOD path" holds `on`, after `after` such calls."""
        self._failures.append({"status": status, "on": on, "headers": headers or {},
                               "timeout": timeout, "after": after})

    def push(self, name, branch, files, author="a-person", verified=False):
        """Put a commit on a branch as a person would, making the branch from the default if need be."""
        repo = self.repos[name.lower()]
        commits = repo.branches.setdefault(branch, list(repo.branches[repo.default]))
        commits.append(repo.commit({**commits[-1]["files"], **files}, author, verified))

    def merge(self, name, number, delete_branch=False):
        """Merge a pull request by squashing, as a person with rights would."""
        repo = self.repos[name.lower()]
        pull = self._pull(repo, number)
        files = {**repo.files(pull["base"]), **repo.files(pull["head"])}
        repo.branches[pull["base"]].append(repo.commit(files, "a-person", True, f"merge {number}"))
        pull.update(state="closed", merged=True)
        if delete_branch:
            del repo.branches[pull["head"]]

    def close(self, name, number):
        self._pull(self.repos[name.lower()], number).update(state="closed")

    def open_pull(self, name, head, user="a-person", title="A pull request"):
        repo = self.repos[name.lower()]
        return self._new_pull(repo, head, repo.default, title, "", user)

    # --- looking --------------------------------------------------------------

    def writes(self):
        """Every call that changed a repository. Asking for a token changes nothing."""
        return [(method, path) for method, path, write in self.calls
                if write and not path.startswith("/app/")]

    def open_pulls(self, name):
        return [p for p in self.repos[name.lower()].pulls if p["state"] == "open"]

    # --- answering ------------------------------------------------------------

    def send(self, method, url, headers, body, timeout):
        assert url.startswith(API), url
        path = url[len(API):]
        self.calls.append((method, path, method in WRITES))
        for failure in self._failures:
            if failure["on"] in f"{method} {path}":
                if failure["after"]:
                    failure["after"] -= 1
                    continue
                self._failures.remove(failure)
                if failure["timeout"]:
                    raise TimeoutError(ERROR_TEXT)
                return failure["status"], failure["headers"], json.dumps({"message": ERROR_TEXT}).encode()
        try:
            status, answer = self._route(method, path, headers, json.loads(body) if body else None)
        except AssertionError as broken:
            # The agent turns any error into "unavailable", so a broken rule is kept
            # here as well, for the test to find when it ends (see `check`).
            self.broken.append(f"{method} {path}: {broken}")
            raise
        return status, {}, json.dumps(answer).encode()

    def check(self):
        """Fail the test if the agent asked for something GitHub's stand-in forbids or does not know."""
        assert self.broken == [], self.broken

    def _auth(self, headers):
        value = headers.get("Authorization", "")
        return value[len("Bearer "):] if value.startswith("Bearer ") else None

    def _error(self, status, message=None):
        return status, {"message": f"{message or ''} {ERROR_TEXT}"}

    def _route(self, method, path, headers, body):
        bearer = self._auth(headers)
        path, _, query = path.partition("?")
        query = dict(urllib.parse.parse_qsl(query))

        found = re.fullmatch(r"/app/installations/(\d+)/access_tokens", path)
        if found and method == "POST":
            self.proofs.append(bearer)
            self.token_requests.append(body)
            names = body.get("repositories") or []
            repo = self.repos.get(names[0].lower()) if len(names) == 1 else None
            if repo is None:
                return self._error(422)
            token = f"ghs_fake_{len(self.tokens) + 1}_SECRET-TOKEN"
            self.tokens[token] = repo.name.lower()
            return 201, {"token": token, "expires_at": "2099-01-01T00:00:00Z"}

        found = re.fullmatch(r"/repos/([^/]+)/([^/]+)(/.*)?", path)
        assert found, f"The stand-in for GitHub does not know {method} {path}"
        owner, name, rest = found.group(1), urllib.parse.unquote(found.group(2)), found.group(3) or ""
        repo = self.repos.get(name.lower()) if owner.lower() == self.org.lower() else None

        if rest == "/installation" and method == "GET":
            self.proofs.append(bearer)
            if repo is None or not repo.installed:
                return self._error(404, "Not Found")
            if repo.moved:
                return self._error(301, "Moved Permanently")
            return 200, {"id": 4242, "app_slug": self.slug,
                         "suspended_at": "2026-01-01T00:00:00Z" if repo.suspended else None}

        if bearer is None:
            # Anyone may see a public repository, and nothing else.
            if rest == "" and method == "GET" and repo is not None and repo.public:
                return 200, self._about(repo)
            return self._error(404, "Not Found")
        if repo is None or self.tokens.get(bearer) != repo.name.lower():
            return self._error(401, "Bad credentials")

        if method != "GET" and repo.archived:
            return self._error(403, "Repository was archived so is read-only.")

        if rest == "" and method == "GET":
            return 200, self._about(repo)

        found = re.fullmatch(r"/git/ref/heads/(.+)", rest)
        if found and method == "GET":
            if not repo.branches:
                return self._error(409, "Git Repository is empty.")
            branch = urllib.parse.unquote(found.group(1))
            if branch not in repo.branches:
                return self._error(404, "Not Found")
            return 200, {"ref": f"refs/heads/{branch}", "object": {"sha": repo.head(branch)}}

        if rest == "/git/refs" and method == "POST":
            branch = body["ref"][len("refs/heads/"):]
            if repo.refuses_branches:
                return self._error(403, "Resource not accessible by integration")
            if branch in repo.branches:
                return self._error(422, "Reference already exists")
            repo.branches[branch] = self._history(repo, body["sha"])
            return 201, {"ref": body["ref"], "object": {"sha": body["sha"]}}

        found = re.fullmatch(r"/git/refs/heads/(.+)", rest)
        if found and method == "PATCH":
            branch = urllib.parse.unquote(found.group(1))
            assert body.get("force") is True, "a branch is only ever moved by force"
            assert branch != repo.default, "the default branch must never be moved"
            repo.branches[branch] = self._history(repo, body["sha"])
            return 200, {"object": {"sha": body["sha"]}}

        found = re.fullmatch(r"/contents/(.+)", rest)
        if found and method == "GET":
            return self._read(repo, urllib.parse.unquote(found.group(1)), query.get("ref") or repo.default)
        if found and method == "PUT":
            return self._put(repo, urllib.parse.unquote(found.group(1)), body)

        if rest == "/pulls" and method == "GET":
            assert query.get("state") == "all"
            owner, _, head = query["head"].partition(":")
            listed = [p for p in repo.pulls if p["head"] == head and owner.lower() == self.org.lower()]
            return 200, [self._pull_json(repo, p) for p in reversed(listed)]

        if rest == "/pulls" and method == "POST":
            assert set(body) == {"title", "head", "base", "body"}, "no reviewer, label or draft is given"
            if any(p["head"] == body["head"] and p["state"] == "open" for p in repo.pulls):
                return self._error(422, "A pull request already exists")
            assert body["head"] in repo.branches
            pull = self._new_pull(repo, body["head"], body["base"], body["title"], body["body"], self.bot)
            return 201, self._pull_json(repo, pull)

        found = re.fullmatch(r"/pulls/(\d+)", rest)
        if found and method == "PATCH":
            pull = self._pull(repo, int(found.group(1)))
            assert set(body) <= {"title", "body"}, "only the title and the description may be changed"
            pull.update(body)
            return 200, self._pull_json(repo, pull)

        found = re.fullmatch(r"/pulls/(\d+)/files", rest)
        if found and method == "GET":
            pull = self._pull(repo, int(found.group(1)))
            base, head = repo.files(pull["base"]), repo.files(pull["head"])
            changed = sorted(p for p in set(base) | set(head) if base.get(p) != head.get(p))
            return 200, [{"filename": p} for p in changed]

        found = re.fullmatch(r"/compare/(.+)\.\.\.(.+)", rest)
        if found and method == "GET":
            base, head = (urllib.parse.unquote(part) for part in found.groups())
            known = {c["sha"] for c in repo.branches[base]}
            ahead = [c for c in repo.branches[head] if c["sha"] not in known]
            return 200, {"total_commits": len(ahead), "commits": [
                {"sha": c["sha"], "author": {"login": c["author"]},
                 "commit": {"verification": {"verified": c["verified"]}}} for c in ahead]}

        raise AssertionError(f"The stand-in for GitHub does not know {method} {path}")

    # --- parts ----------------------------------------------------------------

    def _about(self, repo):
        return {"name": repo.name, "owner": {"login": self.org}, "private": not repo.public,
                "visibility": "public" if repo.public else "private",
                "default_branch": repo.default, "archived": repo.archived, "disabled": False}

    def _history(self, repo, sha):
        for commits in repo.branches.values():
            for position, commit in enumerate(commits):
                if commit["sha"] == sha:
                    return list(commits[:position + 1])
        raise AssertionError("no such commit")

    def _read(self, repo, path, ref):
        if ref not in repo.branches:
            return self._error(404, "No commit found for the ref")
        files = repo.files(ref)
        if path in files:
            content = files[path]
            return 200, {"type": "file", "path": path, "sha": _sha("blob", content),
                         "encoding": "base64",
                         "content": base64.encodebytes(content.encode()).decode()}
        inside = [p for p in files if p.startswith(path.rstrip("/") + "/")]
        if inside:
            return 200, [{"type": "file", "path": p} for p in inside]
        return self._error(404, "Not Found")

    def _put(self, repo, path, body):
        assert set(body) <= {"message", "content", "branch", "sha"}, "no author or committer is given"
        branch = body["branch"]
        assert branch != repo.default, "nothing may be written to the default branch"
        if branch not in repo.branches:
            return self._error(404, "Branch not found")
        files = repo.files(branch)
        if path in files and body.get("sha") != _sha("blob", files[path]):
            return self._error(409, "does not match")
        if path not in files and body.get("sha"):
            return self._error(409, "does not match")
        content = base64.b64decode(body["content"]).decode()
        commit = repo.commit({**files, path: content}, self.bot, True, body["message"])
        repo.branches[branch].append(commit)
        return (200 if path in files else 201), {"content": {"path": path}, "commit": {"sha": commit["sha"]}}

    def _new_pull(self, repo, head, base, title, body, user):
        self._next_pull += 1
        pull = {"number": self._next_pull, "head": head, "base": base, "state": "open",
                "merged": False, "user": user, "title": title, "body": body}
        repo.pulls.append(pull)
        return pull

    def _pull(self, repo, number):
        return next(p for p in repo.pulls if p["number"] == number)

    def _pull_json(self, repo, pull):
        return {"number": pull["number"], "state": pull["state"],
                "html_url": f"https://github.com/{self.org}/{repo.name}/pull/{pull['number']}",
                "merged_at": "2026-11-01T00:00:00Z" if pull["merged"] else None,
                "user": {"login": pull["user"]}, "head": {"ref": pull["head"]},
                "base": {"ref": pull["base"]}, "title": pull["title"], "body": pull["body"]}


# --- the app, for tests -------------------------------------------------------

_KEY = None


def key_pem():
    """Return a key made for the tests, as PEM text. Made once: it is slow to make."""
    global _KEY
    if _KEY is None:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        _KEY = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption()).decode()
    return _KEY


class FakeSecrets:
    """Secrets Manager, holding one secret."""

    def __init__(self, value):
        self.value = value
        self.reads = 0

    def get_secret_value(self, SecretId):
        self.reads += 1
        if self.value is None:
            raise RuntimeError("AccessDenied SECRET-ERROR-TEXT")
        return {"SecretString": self.value}


class Clock:
    """A clock the test moves. Sleeping moves it too."""

    def __init__(self, now=1_800_000_000.0):
        self.now = now
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def app_for(github, clock=None, secret=None):
    """Return the agent's app, talking to the stand-in."""
    from common.github import app as github_app

    clock = clock or Clock()
    secrets = FakeSecrets(key_pem() if secret is None else secret)
    return github_app.App(github.org, client_id="Iv23liCLIENTID", secret_id="arn:secret",
                          secrets=secrets, send=github.send, clock=clock, sleep=clock.sleep)
