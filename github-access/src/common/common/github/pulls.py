"""Publishing a document to a repository as a pull request, as a GitHub App.

- One file is put on the app's own branch and a pull request is opened into the
  default branch. Nothing is written to a default branch, and there is no
  function here that merges, closes or removes anything.
- GitHub is asked what is there before anything is written, so that asking
  twice leaves one branch and one pull request.
- `survey` only reads. `carry_out` writes, and is for the caller to use only
  after a person has agreed.

The steps take a branch, a document, a path, a title, a description and commit
messages, and know nothing of what the document is.

Nothing here logs. A failure is a key (app.Failed), never GitHub's words.
"""

import base64
import re
import urllib.parse
from dataclasses import dataclass, field

from common.github.app import NAME, Failed

MAX_PATH_CHARS = 200
MAX_COMMITS_LOOKED_AT = 250

OPENED, ADDED, UNCHANGED = "opened", "added", "unchanged"


# --- the rules that touch nothing ---------------------------------------------


def repository_name(text, org):
    """Return the repository's name from what a person gave: a name, or an address in the organisation."""
    text = (text or "").strip()
    text = re.sub(r"^(https?://)?(www\.)?github\.com/", "", text, flags=re.IGNORECASE).strip("/")
    owner, slash, name = text.rpartition("/")
    if slash and owner.lower() != org.lower():
        raise Failed("bad_repository")
    if name.lower().endswith(".git"):
        name = name[:-4]
    if not NAME.match(name) or name in (".", ".."):
        raise Failed("bad_repository")
    return name


def check_path(text, default):
    """Return the path a file will have, or raise Failed("bad_path"). An empty one is the default."""
    path = (text or "").strip()
    if not path:
        return default
    if path.startswith("/"):
        path = path[1:]
    parts = path.split("/")
    if (len(path) > MAX_PATH_CHARS
            or any(part in ("", ".", "..") for part in parts)
            or re.search(r"[\\\x00-\x1f\x7f]", path)
            or any(part != part.strip() for part in parts)
            or not path.lower().endswith(".md") or parts[-1].lower() == ".md"
            or parts[0].lower() in (".github", ".git")):
        raise Failed("bad_path")
    return path


# --- what is there ------------------------------------------------------------


@dataclass
class Survey:
    """What GitHub says is there, read just before deciding or writing. Nothing of a file's content."""

    name: str                      # the repository's name, in GitHub's spelling
    public: bool
    base: str                      # the default branch
    base_sha: str
    at_path: str                   # "nothing", "same" or "other"
    other: str = ""                # for "other": what the file says it is of
    base_file_sha: str = ""        # the file at the path on the default branch, when there is one
    already_there: bool = False    # the default branch already holds this document
    open_pull: dict = field(default_factory=dict)    # {"number", "url"} when the app's is open
    closed_pull: dict = field(default_factory=dict)  # the same, when the latest was closed unmerged
    branch_exists: bool = False
    branch_file_sha: str = ""      # the file on the app's branch, when a pull request is open
    unchanged: bool = False        # the open pull request already holds this document


def _quote(path):
    return urllib.parse.quote(path, safe="/")


def _file(repo, path, ref):
    """Return (kind, text, sha) for what is at a path: "nothing", "folder" or "file"."""
    status, found = repo.get(f"/contents/{_quote(path)}?ref={urllib.parse.quote(ref, safe='')}",
                             accept=(200, 404))
    if status == 404:
        return "nothing", "", ""
    if isinstance(found, list) or not isinstance(found, dict) or found.get("type") != "file":
        return "folder", "", ""
    try:
        text = base64.b64decode(found.get("content") or "").decode("utf-8", errors="replace")
    except ValueError:
        text = ""
    return "file", text, str(found.get("sha") or "")


def _pull(found):
    return {"number": found["number"], "url": found["html_url"]}


def _is_the_apps(repo, base, branch):
    """Say whether the app's branch holds nothing but the app's own commits."""
    _, compared = repo.get(
        f"/compare/{urllib.parse.quote(base, safe='')}...{urllib.parse.quote(branch, safe='')}")
    commits = compared.get("commits") or []
    if compared.get("total_commits", len(commits)) > len(commits) or len(commits) > MAX_COMMITS_LOOKED_AT:
        return False
    return all(
        ((commit.get("author") or {}).get("login") == repo.bot
         and ((commit.get("commit") or {}).get("verification") or {}).get("verified") is True)
        for commit in commits
    )


def survey(repo, branch, path, document, recognise, same):
    """Read what is there, without writing. Raises Failed when publishing cannot go on.

    recognise(text) says what a file is: None when it is not this kind of
    document, else ("same" or "other", what it is of). same(a, b) says whether
    two documents are the same for the purpose of publishing.
    """
    repo.connect()
    _, about = repo.get("")
    if str((about.get("owner") or {}).get("login", "")).lower() != repo.app.org.lower():
        raise Failed("bad_repository")
    if about.get("archived") or about.get("disabled"):
        raise Failed("cannot_write")
    repo.name = str(about.get("name") or repo.name)
    base = str(about.get("default_branch") or "")
    if not base or base == branch:
        # the app's branch is never the default branch: nothing is written there.
        raise Failed("branch_not_mine" if base else "cannot_write")
    status, ref = repo.get(f"/git/ref/heads/{_quote(base)}", accept=(200, 404, 409))
    if status != 200:
        raise Failed("cannot_write")  # an empty repository has no branch to start from
    found = Survey(
        name=repo.name,
        public=about.get("private") is not True or about.get("visibility") == "public",
        base=base, base_sha=ref["object"]["sha"], at_path="nothing",
    )

    kind, text, sha = _file(repo, path, base)
    if kind == "folder":
        raise Failed("bad_path", detail="folder")
    if kind == "file":
        what = recognise(text)
        if what is None:
            raise Failed("bad_path", detail="other_file")
        found.at_path, found.other = what[0], (what[1] if what[0] == "other" else "")
        found.base_file_sha = sha
        found.already_there = what[0] == "same" and same(text, document)

    head = urllib.parse.quote(f"{repo.app.org}:{branch}", safe="")
    _, pulls = repo.get(f"/pulls?head={head}&state=all&per_page=100")
    pulls = [p for p in pulls or [] if (p.get("head") or {}).get("ref") == branch]
    opened = [p for p in pulls if p.get("state") == "open"]
    status, _ = repo.get(f"/git/ref/heads/{_quote(branch)}", accept=(200, 404))
    found.branch_exists = status == 200

    if opened:
        pull = opened[0]
        if (pull.get("user") or {}).get("login") != repo.bot:
            raise Failed("branch_not_mine")
        _, files = repo.get(f"/pulls/{pull['number']}/files?per_page=100")
        if path not in [f.get("filename") for f in files or []]:
            raise Failed("other_path_open", link=pull["html_url"])
        found.open_pull = _pull(pull)
        kind, text, sha = _file(repo, path, branch)
        if kind != "file":
            raise Failed("branch_not_mine")
        found.branch_file_sha = sha
        found.unchanged = same(text, document)
        return found

    if found.branch_exists and not _is_the_apps(repo, base, branch):
        raise Failed("branch_not_mine")
    if pulls and pulls[0].get("state") == "closed" and not pulls[0].get("merged_at"):
        found.closed_pull = _pull(pulls[0])
    return found


# --- writing ------------------------------------------------------------------


def _put(repo, branch, path, document, message, sha):
    body = {
        "message": message,
        "content": base64.b64encode(document.encode("utf-8")).decode("ascii"),
        "branch": branch,
    }
    if sha:
        body["sha"] = sha
    # No author and no committer: the commit is then the app's, and GitHub marks it so.
    repo.write("PUT", f"/contents/{_quote(path)}", body, accept=(200, 201))


def carry_out(repo, branch, found, path, document, title, description, add_message, update_message):
    """Publish, from what `survey` just found. Return (outcome, number, address).

    Called only after a person has agreed. The number and address are None when
    nothing was written because the default branch already holds the document.
    """
    if found.base == branch:
        raise Failed("branch_not_mine")

    if found.open_pull:
        if found.unchanged:
            return UNCHANGED, found.open_pull["number"], found.open_pull["url"]
        _put(repo, branch, path, document, update_message, found.branch_file_sha)
        repo.write("PATCH", f"/pulls/{found.open_pull['number']}",
                   {"title": title, "body": description}, accept=(200,))
        return ADDED, found.open_pull["number"], found.open_pull["url"]

    if found.already_there:
        return UNCHANGED, None, None

    if found.branch_exists:
        # the app's own branch, holding only its own commits: start again from the default branch.
        repo.write("PATCH", f"/git/refs/heads/{_quote(branch)}",
                   {"sha": found.base_sha, "force": True}, accept=(200,))
    else:
        status, _ = repo.write("POST", "/git/refs",
                               {"ref": f"refs/heads/{branch}", "sha": found.base_sha},
                               accept=(201, 422))
        if status == 422 and not _is_the_apps(repo, found.base, branch):
            # It appeared since the survey, and is not the app's.
            raise Failed("branch_not_mine")

    kind, text, sha = _file(repo, path, branch)
    if kind == "folder":
        raise Failed("bad_path", detail="folder")
    if kind != "file" or text != document:
        _put(repo, branch, path, document, update_message if kind == "file" else add_message, sha)

    status, pull = repo.write(
        "POST", "/pulls", {"title": title, "head": branch, "base": found.base, "body": description},
        accept=(201, 422))
    if status == 422:
        # One was opened since the survey: use it.
        head = urllib.parse.quote(f"{repo.app.org}:{branch}", safe="")
        _, pulls = repo.get(f"/pulls?head={head}&state=all&per_page=100")
        opened = [p for p in pulls or [] if p.get("state") == "open"
                  and (p.get("user") or {}).get("login") == repo.bot]
        if not opened:
            raise Failed("cannot_write")
        pull = opened[0]
    return OPENED, pull["number"], pull["html_url"]
