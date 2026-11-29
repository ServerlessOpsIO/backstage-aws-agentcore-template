"""Publishing a session's written document to a repository as a pull request.

The steps of publishing are in common.github.pulls, which knows nothing of
sessions. This module fixes what is the agent's own: the branch, the default
path, what makes a file a document of this skill, and the words of the commit
and the pull request, all laid out by the program from the session's record
and its skill's session.yaml.

Each document has a branch and a path of its own, made from the skill's
document.filename and from what the session is about:

    branch  docs/<filename>/<subject>
    path    docs/<filename>/<subject>.md

Nothing here logs.
"""

import re

from common.github import pulls
from common.github.app import Failed  # noqa: F401  (re-exported for callers)
from common.github.pulls import ADDED, OPENED, UNCHANGED, repository_name  # noqa: F401
from common.session import render
from common.session import schema as sch

SUBJECT_CHARS = 60
SLUG_CHARS = 60
NO_SUBJECT = "index"

_DATE_LINE = re.compile(r"^- \*\*Date\*\*: .*$", re.MULTILINE)


def _slug(record):
    slug = re.sub(r"[^a-z0-9]+", "-", str(record["subject"] or "").lower()).strip("-")
    return slug[:SLUG_CHARS].rstrip("-") or NO_SUBJECT


def branch(record):
    """Return the agent's branch for this session's document."""
    return f"docs/{record.schema.document_filename}/{_slug(record)}"


def default_path(record):
    """Return where the document goes unless a participant gives another path."""
    return f"docs/{record.schema.document_filename}/{_slug(record)}.md"


def check_path(text, record):
    """Return the path the document's file will have, or raise Failed("bad_path")."""
    return pulls.check_path(text, default_path(record))


def survey(repo, record, path, document):
    """Read what is there on the agent's branch and at the path, without writing."""
    return pulls.survey(repo, branch(record), path, document, recogniser(record), same_document)


def carry_out(repo, record, found, path, document, agent_name):
    """Publish to the agent's branch, from what `survey` just found. Only after a person has agreed."""
    return pulls.carry_out(
        repo, branch(record), found, path, document, title(record),
        description(record, path, agent_name),
        commit_message(record, new=True), commit_message(record, new=False),
    )


# --- what is particular to a document -----------------------------------------


def _key(subject):
    return re.sub(r"\s+", " ", str(subject or "")).strip().casefold()


def recogniser(record):
    """Return the function that says whether a file is a document of this skill, and of this subject.

    It answers None for any other file, ("same", "") for this subject's
    document, and ("other", <its subject>) for another subject's.
    """
    heading = re.compile(r"^# " + re.escape(record.schema.document_title) + r": (.*)$")
    mine = _key(render._text(record["subject"]))

    def recognise(text):
        first = (text or "").splitlines()[0] if text else ""
        found = heading.match(first.strip())
        if not found:
            return None
        other = found.group(1).strip()
        return ("same", "") if _key(other) == mine else ("other", other[:SUBJECT_CHARS])

    return recognise


def same_document(one, other):
    """Say whether two written documents are the same, leaving out the date they were written on."""
    return _DATE_LINE.sub("", one or "") == _DATE_LINE.sub("", other or "")


def names(record):
    """Return every person the written document names, in the order they appear.

    These are the participants, those who joined after, and whoever is named in
    a field of the type `people`. A name a participant typed into a text field
    is not known to be a name, and is not counted.
    """
    found = list(record["participants"]) + list(record["joinedAfter"])
    for item in record["items"]:
        kind = record.schema.kinds[item["kind"]]
        for field in kind.fields:
            if field.type == sch.PEOPLE:
                found.extend(item["values"].get(field.name) or [])
    return list(dict.fromkeys(name.strip() for name in found if isinstance(name, str) and name.strip()))


def _subject(record):
    return re.sub(r"\s+", " ", str(record["subject"])).strip()[:SUBJECT_CHARS].strip()


def title(record):
    return f"{record.schema.document_title}: {_subject(record)}"


def commit_message(record, new):
    return f"{'Add' if new else 'Update'} {record.schema.document_title.lower()}: {_subject(record)}"


def description(record, path, agent_name):
    """Return the pull request's description, laid out from the record."""
    schema = record.schema
    stages = [(stage, status) for stage, status in record.unfinished_stages()
              if stage != schema.last_stage]
    skipped = [schema.stage_title(stage) for stage, status in stages if status == "skipped"]
    unfinished = [schema.stage_title(stage) for stage, status in stages if status != "skipped"]

    rows = [("Participants", ", ".join(render._text(n) for n in record["participants"]) or render.EMPTY)]
    if record["joinedAfter"]:
        rows.append(("Joined after the session", ", ".join(render._text(n) for n in record["joinedAfter"])))
    rows.append(("Recorded", ", ".join(
        f"{kind.title} {len(record.items_of(kind.name))}" for kind in schema.kinds.values()
    )))
    if skipped:
        rows.append(("Stages skipped", ", ".join(skipped)))
    if unfinished:
        rows.append(("Stages not finished", ", ".join(unfinished)))

    return "\n".join([
        f"{schema.document_title} for **{render._text(_subject(record))}**, from a session on "
        f"{record['startedOn']}.",
        "",
        "| | |",
        "|---|---|",
        *(f"| {label} | {value} |" for label, value in rows),
        "",
        f"The document is at `{path}`.",
        "",
        "---",
        "",
        f"Opened by {agent_name}, an AI agent. What the document records was said or decided by the",
        f"participants; {agent_name} asked the questions and recorded the answers. Please review it as",
        "you would any change: it becomes this repository's record when it is merged.",
        "",
    ])
