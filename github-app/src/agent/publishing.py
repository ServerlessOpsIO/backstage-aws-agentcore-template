"""Publishing a finished session's document to GitHub: the agent's optional part for it.

This module is in the project only because publishing to GitHub was chosen when
the project was generated. main.py finds it by its name and attaches it to each
request (see main.OPTIONAL_PARTS). It gives the agent two tools, a section of
the guide, a few lines about the session, and an offer made when a session
finishes.

- The tools are offered only where publishing is set up, and only for a session
  that finished: not one in progress, and not an abandoned one.
- Nothing is written to GitHub before a person has agreed. With several
  participants, or a public repository, the agreement comes on a later message.
- What was published, and what is waiting for an answer, is kept in the session
  record, so it is put back with the record when a message is handled twice.

The steps of publishing are in common.github.pulls and the words are in
publish.py. Nothing here logs what a tool was given or what it answered.
"""

import re
from pathlib import Path

import publish
from common.github import app as github_app
from common.github.app import Failed
from common.session import record as rec
from common.session import render
from common.session.record import Refused
from common.session.tools import _answers, _changes

GUIDE = (Path(__file__).parent / "publishing.md").read_text(encoding="utf-8").strip()

PUBLISH_TOOLS = ("request_publication", "resolve_publication")
REASONS = ("group", "public", "other_session", "other_subject", "closed_before")

NOT_SET_UP = (
    "Publishing to GitHub is not set up for this deployment. Do not offer it. If asked to "
    "publish or to open a pull request, say that it is not set up and that the owner can turn it on."
)
ABANDONED_NOT_PUBLISHED = (
    "An abandoned session is not published to GitHub. If asked, say so."
)
WAITING_ON = {
    "group": "the announcement", "public": "the public warning",
    "other_session": "the question about another session's pull request",
    "closed_before": "the question about the pull request that was closed",
    "other_subject": "the question about the document that is already there",
}


# --- what the session record holds about publishing ---------------------------
# Two keys of the record's data. A record made before publishing was added has
# neither, and reads as having published nothing.


def publications(record):
    """Return the session's publications: one for each repository and path."""
    found = record.data.get("publications")
    if not isinstance(found, list):
        found = record.data["publications"] = []
    return found


def pending(record):
    """Return the publication that has been announced and is waiting for an answer, or None."""
    waiting = record.data.get("pendingPublication")
    return waiting if isinstance(waiting, dict) else None


def publication(record, repository, path):
    """Return this session's publication to a repository and path, or None."""
    for entry in publications(record):
        if entry["repository"].lower() == repository.lower() and entry["path"] == path:
            return entry
    return None


def set_publication(record, repository, path, branch, number, url, public, warned_names):
    """Record a publication, in place of any earlier one to the same repository and path."""
    kept = [p for p in publications(record)
            if not (p["repository"].lower() == repository.lower() and p["path"] == path)]
    entry = {
        "repository": repository, "path": path, "branch": branch, "number": number,
        "url": url, "public": bool(public), "warnedNames": list(warned_names),
        "publishedOnTurn": record["turn"],
    }
    record.data["publications"] = kept + [entry]
    return entry


def set_pending(record, repository, path, public, reasons, new_names=(), existing=None):
    """Record a request to publish that has been announced. It replaces any other."""
    for reason in reasons:
        if reason not in REASONS:
            raise Refused(f"The reason must be one of: {', '.join(REASONS)}.")
    record.data["pendingPublication"] = {
        "repository": repository, "path": path, "announcedOnTurn": record["turn"],
        "public": bool(public), "reasons": list(reasons), "newNames": list(new_names),
        "existing": existing or None,
    }
    return record.data["pendingPublication"]


def drop_pending(record):
    record.data["pendingPublication"] = None


# --- what the model is told, in words fixed here ------------------------------

STILL_HERE = (
    "Nothing was lost: the document is still in this conversation as a file, and asking "
    "again is safe."
)
NOT_PUBLISHED = {
    "not_set_up": "Publishing to GitHub is not set up for this deployment. The owner can turn it on.",
    "in_progress": "Only a finished session is published, and this one is still in progress. "
                   "Say the session must be finished first.",
    "abandoned": "An abandoned session is not published. Say so.",
    "bad_repository": "That is not a repository of the organisation. Documents are published only "
                      "within the organisation. Ask for the repository's name alone, as GitHub spells it.",
    "bad_path": "That path is not allowed. It must be a Markdown file inside the repository, at "
                "most 200 characters, and not under .github or .git. Ask for another path.",
    "folder": "That path is a folder, not a file. Ask for another path.",
    "other_file": "A file that is not a document of this kind is already at that path, and it is "
                  "not replaced. Ask for another path.",
    "not_installed": "Your GitHub app is not installed on that repository. The owner can install it there.",
    "not_visible": "You cannot see a repository of that name. Either there is none, or it is "
                   "private and your GitHub app is not installed on it. The two look the same from here.",
    "moved": "That repository has been renamed or moved. Ask for its name as it is now.",
    "suspended": "The access of your GitHub app has been suspended. The owner needs to look at it.",
    "cannot_write": "You may not write to that repository: it is archived, or empty, or its "
                    "rules do not allow it.",
    "other_path_open": "A pull request of yours for this document at another path is open in that "
                       "repository: {link} . It must be merged or closed by a person before the "
                       "document can be published to a different path there.",
    "branch_not_mine": "The branch you use for this document there holds work that is not yours, "
                       "so nothing was changed. A person needs to look at that branch.",
    "no_identity": "You could not reach GitHub as yourself. The owner needs to look at the set-up.",
    "unavailable": "GitHub did not answer in time, or is limiting requests. Do not try again "
                   "yourself; say the person can ask again later.",
}
PLAIN_YES = (
    "On the next message call resolve_publication: confirmed true ONLY if that message plainly "
    "agrees and adds no condition, such as \"yes\", \"go ahead\" or \"publish it\". A question, "
    "a yes with a condition, a change of subject or anything else is false."
)
UNLESS_OBJECTS = (
    "On the next message call resolve_publication: confirmed true unless that message objects."
)


def _plain(text):
    """Return a few words taken from a repository, made safe to put in front of the model."""
    return re.sub(r"[^\w .,:()'/-]", "", str(text or "")).strip()[:60]


class Publishing:
    """Publishing, for one request. Its public methods named in PUBLISH_TOOLS are the tools."""

    def __init__(self, turn, publisher):
        self.turn = turn
        self.publisher = publisher  # the agent's app on GitHub, or None where it has none
        self.publication = None     # for the log: {"outcome", "repository", "number"}, no more
        self.guide = GUIDE
        if self.set_up:
            turn.after_finish.append(self._offer)

    # What the decorators shared with the session's own tools expect of a tool's owner.

    @property
    def state(self):
        return self.turn.state

    @property
    def skills(self):
        return self.turn.skills

    @property
    def tool_calls(self):
        return self.turn.tool_calls

    @tool_calls.setter
    def tool_calls(self, value):
        self.turn.tool_calls = value

    # --- what main.py asks of an optional part --------------------------------

    @property
    def set_up(self):
        return self.publisher is not None and bool(self.publisher.set_up)

    def tools(self):
        """Return the tools the model may be given: none where publishing is not set up.

        A tool that can never be called here would only mislead a model that is
        shown it.
        """
        if not self.set_up:
            return {}
        return {name: getattr(self, name) for name in PUBLISH_TOOLS}

    def offered(self, record):
        """Return the tools to offer: both, for a finished session where publishing is set up."""
        return PUBLISH_TOOLS if self.set_up and record is not None and record.finished else ()

    def lines(self, record):
        """Return what the model needs to know about publishing a session that has ended."""
        if record is None or record.in_progress:
            return []
        if not self.set_up:
            return [NOT_SET_UP] if record.finished else []
        if not record.finished:
            return [ABANDONED_NOT_PUBLISHED]
        lines = []
        if publications(record):
            lines.append("Published to GitHub:")
            lines += [f"  {p['repository']} at {p['path']}: {p['url']}" for p in publications(record)]
        waiting = pending(record)
        if waiting:
            lines.append(
                f"A publication to {waiting['repository']} at {waiting['path']} is waiting on: "
                + ", ".join(WAITING_ON[reason] for reason in waiting["reasons"])
                + ". Settle it with resolve_publication on this message, as you were told when you "
                "announced it: false unless this message agrees."
            )
        return lines

    def log(self):
        """Return how a publication ended, where, and the pull request's number. No path, no title, no text."""
        if not self.publication:
            return {}
        fields = {"publication": self.publication["outcome"]}
        if self.publication.get("repository"):
            fields["publicationRepository"] = self.publication["repository"]
        if self.publication.get("number"):
            fields["publicationPullRequest"] = self.publication["number"]
        return fields

    # --- publishing -----------------------------------------------------------

    def _document(self, session):
        return render.written_document(
            session, rec.load_repositories(self.state), self.turn.today, self.turn.agent_name)

    def _offer(self, session):
        read = [r["name"] for r in rec.load_repositories(self.state) if r.get("listed")]
        which = (f"Propose the repository {read[0]}, which was read in this session; they may "
                 "agree or name another." if len(read) == 1 else "Ask which repository.")
        return (
            "Then offer, once, to open a pull request on GitHub that adds the document to "
            f"a repository, at the path {publish.default_path(session)}; say the path. {which} "
            "Publish nothing until a participant agrees; then call request_publication."
        )

    def _not_published(self, problem):
        """Note the reason for the log and refuse with its fixed sentence. Nothing of GitHub's is kept."""
        self.publication = {"repository": None, **(self.publication or {}),
                            "outcome": problem.reason, "number": None}
        sentence = NOT_PUBLISHED[problem.detail if problem.detail in NOT_PUBLISHED else problem.reason]
        if "{link}" in sentence:
            sentence = sentence.format(link=problem.link or "")
        raise Refused(f"Nothing was published. {sentence} {STILL_HERE}")

    def _reasons(self, session, found, path):
        """Return what must be said and agreed before publishing: (reasons, newly named, existing)."""
        reasons, new_names, existing = [], [], {}
        if found.open_pull and found.unchanged:
            # The open pull request already holds this very document, so nothing will
            # be written and there is nothing to agree to. This is also what a message
            # handled twice finds: the pull request its first handling opened.
            return reasons, new_names, existing
        entry = publication(session, found.name, path)
        mine = bool(entry and found.open_pull and entry["number"] == found.open_pull["number"])
        if len(session.people()) > 1:
            reasons.append("group")
        if found.public:
            warned = entry["warnedNames"] if mine and entry["public"] else None
            if warned is None:
                reasons.append("public")
            else:
                new_names = [name for name in publish.names(session) if name not in warned]
                if new_names:
                    reasons.append("public")
        if found.open_pull and not mine:
            reasons.append("other_session")
            existing.update(found.open_pull)
        if found.closed_pull:
            reasons.append("closed_before")
            existing.update(found.closed_pull)
        if found.at_path == "other":
            reasons.append("other_subject")
            existing["subject"] = _plain(found.other)
        return reasons, new_names, existing

    def _say_first(self, waiting):
        name, path, existing = waiting["repository"], waiting["path"], waiting["existing"] or {}
        say = []
        if "group" in waiting["reasons"]:
            say.append(f"Tell the participants you are about to open a pull request in {name} "
                       f"that adds the document at {path}.")
        if "public" in waiting["reasons"]:
            warning = (f"Give the public warning: {name} is a public repository, so the pull "
                       "request will be readable by anyone from the moment it is opened, and the "
                       "document names the participants and who decided what.")
            if waiting["newNames"]:
                warning += (" Say that you are warning again because the document now also names: "
                            + ", ".join(waiting["newNames"]) + ".")
            say.append(warning)
        if "other_session" in waiting["reasons"]:
            say.append("Say that a pull request of yours for this path is already open there, "
                       f"opened from another session: {existing.get('url')} . Ask whether to add "
                       "this document to it.")
        if "closed_before" in waiting["reasons"]:
            say.append("Say that the earlier pull request there was closed without being merged: "
                       f"{existing.get('url')} . Ask whether to open a new one.")
        if "other_subject" in waiting["reasons"]:
            say.append(f"Say that a document of the same kind, for \"{existing.get('subject')}\", is "
                       f"already at {path}. Ask whether to replace it or to use another path; if "
                       "they give another path, call request_publication with it.")
        ending = UNLESS_OBJECTS if waiting["reasons"] == ["group"] else PLAIN_YES
        return ("Pending. Nothing has been written to GitHub. Say all of this now, in one reply. "
                + " ".join(say) + " " + ending)

    def _publish(self, session, repository, path, announced=()):
        """Check, and publish unless something must be said first. Never writes before agreement."""
        try:
            if not self.set_up:
                raise Failed("not_set_up")
            if not session.finished:
                raise Failed("not_finished", detail="in_progress" if session.in_progress else "abandoned")
            name = publish.repository_name(repository, self.publisher.org)
            self.publication = {"outcome": None, "repository": name, "number": None}
            path = publish.check_path(path, session)
            document = self._document(session)
            repo = self.publisher.open(name)
            found = publish.survey(repo, session, path, document)
            self.publication["repository"] = found.name

            reasons, new_names, existing = self._reasons(session, found, path)
            if set(reasons) - set(announced):
                waiting = set_pending(session,                     found.name, path, found.public, reasons, new_names, existing)
                self.publication["outcome"] = "pending"
                return self._say_first(waiting)

            outcome, number, url = publish.carry_out(
                repo, session, found, path, document, self.turn.agent_name)
        except Failed as problem:
            self._not_published(problem)

        drop_pending(session)
        self.publication.update(outcome=outcome, number=number)
        if number is None:
            return (f"Nothing was written: {found.name} already holds this document at {path} on "
                    "its default branch. Say so.")
        set_publication(session, found.name, path, publish.branch(session), number, url, found.public,
                                publish.names(session) if found.public else [])
        if outcome == publish.OPENED:
            return (f"Published. A pull request is open: {url} . Give the link, and say it awaits "
                    "review by someone with rights on the repository. You have not merged anything.")
        if outcome == publish.ADDED:
            return (f"Published. The change was added to the pull request that was already open: "
                    f"{url} . Give the link and say that you added to the existing pull request.")
        return (f"Nothing was written: the document has not changed since it was last published. "
                f"The pull request is {url} . Give the link and say so.")

    @_answers
    @_changes
    def request_publication(self, session, repository: str, path: str = "") -> str:
        """Ask to publish the finished session's document to a repository, as a pull request. Use only after a participant has agreed to publish and named the repository.

        Args:
            repository: The repository's name, as the participant gave it.
            path: The file's path, only when a participant gave one. Leave empty otherwise.
        """
        drop_pending(session)
        return self._publish(session, repository, path)

    @_answers
    @_changes
    def resolve_publication(self, session, confirmed: bool) -> str:
        """Confirm or drop the publication that was announced. Use on the message after the announcement or warning.

        Args:
            confirmed: True only when the message agrees as you were told it must. False when it objects, asks a question, adds a condition or is about something else.
        """
        waiting = pending(session)
        if not waiting:
            raise Refused("No publication is waiting. If the participants want one, they ask again.")
        if not confirmed:
            drop_pending(session)
            self.publication = {"outcome": "dropped", "repository": waiting["repository"], "number": None}
            return ("Dropped. Nothing was written to GitHub. Say so. If they ask again later, "
                    "call request_publication afresh.")
        if waiting["announcedOnTurn"] >= session["turn"]:
            raise Refused(
                "It was only just announced. Wait for the next message, and confirm then only "
                "if that message agrees."
            )
        if session["turn"] > waiting["announcedOnTurn"] + 1:
            drop_pending(session)
            self.publication = {"outcome": "dropped", "repository": waiting["repository"], "number": None}
            return ("Not done. That was announced more than one message ago, so it has been "
                    "dropped and nothing was written. If they still want it, call "
                    "request_publication afresh.")
        return self._publish(session, waiting["repository"], waiting["path"], waiting["reasons"])


def attach(turn, org, person_texts=None):
    """Return publishing for one request. It can publish only where the deployment has been
    given an organisation and the app's client ID and key."""
    publisher = github_app.app(org) if org and github_app.set_up() else None
    return Publishing(turn, publisher)
