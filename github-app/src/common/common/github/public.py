"""Reading a public repository of one organisation, with no credential.

GitHub allows 60 requests an hour from one address without a credential. Files
are read from raw.githubusercontent.com, which is not counted in the 60.
Redirects are not followed, so a renamed or transferred repository is refused.

Nothing here logs a path or a file's content.
"""

import re
import urllib.error
import urllib.request

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
USER_AGENT = "agentcore-agent"
TIMEOUT_SECONDS = 10


class Unreadable(Exception):
    """GitHub would not give what was asked for. The reason is a key of REASONS."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url):
    """GET a URL without a credential and without following redirects.

    Returns (status, headers, body). Raises Unreadable when there is no answer.
    """
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept": "application/vnd.github+json",
    })
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as error:
        return error.code, {k.lower(): v for k, v in (error.headers or {}).items()}, b""
    except Exception:
        raise Unreadable("unavailable") from None


def check(status, headers):
    """Raise Unreadable unless GitHub answered 200."""
    if status == 200:
        return
    if status in (301, 302, 307, 308):
        raise Unreadable("moved")
    if status == 429 or (status == 403 and headers.get("x-ratelimit-remaining") == "0"):
        raise Unreadable("rate_limited")
    if status == 404:
        raise Unreadable("not_found")
    raise Unreadable("unavailable")


def named_in(name, texts, org):
    """Say whether a person named the repository in any of the texts.

    The name must stand as a whole name: not inside a longer one. A name given
    with an owner counts only when the owner is the organisation.
    """
    pattern = re.compile(
        r"(?<![A-Za-z0-9._-])" + re.escape(name) + r"(?:\.git)?(?![A-Za-z0-9_-])(?!\.[A-Za-z0-9])",
        re.IGNORECASE,
    )
    for text in texts:
        for match in pattern.finditer(text or ""):
            owner = re.search(r"([A-Za-z0-9._-]+)/$", text[:match.start()])
            if owner is None or owner.group(1).lower() == org.lower():
                return True
    return False
