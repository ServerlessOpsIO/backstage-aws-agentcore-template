"""A copy of a public repository's files, in a folder on this machine.

An agent that reads code works on a copy: it is given the files of one commit
and reads and searches them where they lie. Every limit on that is kept here,
in code, whatever the model was told:

- The organisation is given by the caller. Only a public repository of it is
  copied, and no credential is used.
- Redirects are not followed, so a renamed or transferred repository is refused.
- A copy is of one commit: the head of the default branch when the repository
  was found.
- The archive GitHub sends is limited in size, and so are the number of files
  in it and their size once unpacked.
- Only files and folders are unpacked, under the folder given and nowhere
  else. Links, and anything else an archive can hold, are left out, so nothing
  in a copy leads outside it.

GitHub allows 60 requests an hour from one address without a credential.
Finding a repository costs two. The archive comes from codeload.github.com,
which is not counted in the 60.

Nothing here logs a path or a file's content.
"""

import json
import re
import shutil
import tarfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

from common.github import public
from common.github.public import API, Unreadable

ARCHIVES = "https://codeload.github.com"
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_FILES = 20000
MAX_UNPACKED_BYTES = 300 * 1024 * 1024
DOWNLOAD_SECONDS = 60


def _json(fetch, url):
    status, headers, body = fetch(url)
    public.check(status, headers)
    try:
        return json.loads(body)
    except ValueError:
        raise Unreadable("unavailable") from None


def find(org, name, fetch=public.fetch):
    """Return a public repository's name as GitHub spells it, and the commit its default branch is at.

    Raises Unreadable, with the reason, for a repository that is not there, is
    not public, is not the organisation's, or cannot be asked about now.
    """
    if not NAME.match(name or "") or name in (".", ".."):
        raise Unreadable("not_found")
    quoted = urllib.parse.quote(name, safe="")
    try:
        about = _json(fetch, f"{API}/repos/{org}/{quoted}")
        owner = str((about.get("owner") or {}).get("login", ""))
        if (owner.lower() != org.lower() or about.get("private") is not False
                or about.get("visibility", "public") != "public"):
            raise Unreadable("outside")
        # From here on the repository is asked for in GitHub's own spelling.
        name = str(about.get("name") or name)
        quoted = urllib.parse.quote(name, safe="")
        branch = urllib.parse.quote(str(about.get("default_branch") or ""), safe="")
        commit = str(_json(fetch, f"{API}/repos/{org}/{quoted}/commits/{branch}")["sha"])
    except (KeyError, TypeError, AttributeError):
        raise Unreadable("unavailable") from None
    if not NAME.match(name) or not COMMIT.match(commit):
        raise Unreadable("unavailable")
    return name, commit


def open_archive(url):
    """GET an archive without a credential and without following redirects.

    Returns the answer, to read the archive from. Raises Unreadable when there
    is none.
    """
    request = urllib.request.Request(url, headers={"User-Agent": public.USER_AGENT})
    opener = urllib.request.build_opener(public._NoRedirect)
    try:
        return opener.open(request, timeout=DOWNLOAD_SECONDS)
    except urllib.error.HTTPError as error:
        public.check(error.code, {k.lower(): v for k, v in (error.headers or {}).items()})
        raise Unreadable("unavailable") from None
    except Exception:
        raise Unreadable("unavailable") from None


class _Limited:
    """What an archive is read through, so that no more than a limit is taken of it."""

    def __init__(self, source, most):
        self.source, self.most, self.taken = source, most, 0

    def read(self, size=-1):
        data = self.source.read(size)
        self.taken += len(data)
        if self.taken > self.most:
            raise Unreadable("too_large")
        return data


def download(org, name, commit, folder, open_archive=open_archive):
    """Unpack the files of one commit of a repository into folder, and return how many there are.

    The files are unpacked beside the folder and moved into place when all of
    them are there, so a copy is whole or it is absent. A copy already in the
    folder is replaced. Raises Unreadable, with the reason, when there is no
    copy to give.
    """
    if not NAME.match(name or "") or not COMMIT.match(commit or ""):
        raise Unreadable("unavailable")
    folder = Path(folder)
    part = folder.with_name(folder.name + ".part")
    url = f"{ARCHIVES}/{org}/{urllib.parse.quote(name, safe='')}/tar.gz/{commit}"
    files = size = 0
    try:
        shutil.rmtree(part, ignore_errors=True)
        with open_archive(url) as answer, tarfile.open(
                fileobj=_Limited(answer, MAX_ARCHIVE_BYTES), mode="r|gz") as archive:
            for member in archive:
                # The archive holds one folder, named after the repository and
                # the commit. What is in it is unpacked without that folder.
                inside = PurePosixPath(member.name).parts[1:]
                if not inside or any(piece in ("", ".", "..", "/") for piece in inside):
                    continue
                target = part.joinpath(*inside)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isfile():
                    files += 1
                    size += member.size
                    if files > MAX_FILES or size > MAX_UNPACKED_BYTES:
                        raise Unreadable("too_large")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, open(target, "wb") as copy:
                        shutil.copyfileobj(source, copy)
        if not files:
            raise Unreadable("unavailable")
        folder.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(folder, ignore_errors=True)
        part.rename(folder)
    except Unreadable:
        shutil.rmtree(part, ignore_errors=True)
        raise
    except Exception:
        shutil.rmtree(part, ignore_errors=True)
        raise Unreadable("unavailable") from None
    return files
