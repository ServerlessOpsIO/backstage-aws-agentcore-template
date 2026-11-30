"""Reading repositories on GitHub: the agent's optional part for it.

This module is in the project only because GitHub access was chosen when the
project was generated. main.py finds it by its name and attaches it to each
request (see main.OPTIONAL_PARTS). It gives the agent the two tools that read a
public repository of one organisation, and a section of the guide.

The tools themselves, and every limit on them, are in common.github.reading,
which knows nothing of a session. What a session does with what was read is the
session's own: its hold_finding tool is made when these tools are present.

With no organisation given to the deployment, nothing is read and no tool is
offered.
"""

from pathlib import Path

from common.github import reading
from common.session.tools import AFTER_READING, READING_TOOLS

GUIDE = (Path(__file__).parent / "repositories.md").read_text(encoding="utf-8").strip()


class Reading:
    """Reading repositories, for one request."""

    # A repository can be read in any conversation, so the guide is given to an
    # agent that has no skills, and so no sessions, as well.
    without_session = True

    def __init__(self, state, org, person_texts):
        self.org = org
        self.repositories = reading.Repositories(
            state, person_texts, org=org or None, after_reading=AFTER_READING)
        self.guide = GUIDE if org else ""

    @property
    def tool_calls(self):
        return self.repositories.tool_calls

    def tools(self):
        return self.repositories.tools() if self.org else {}

    def offered(self, record):
        """The session's tools already name the reading tools for every state of a session,
        so there is nothing to add."""
        return ()

    def lines(self, record):
        return []

    def log(self):
        """Return the repository's name and a count of files. No path, and no content."""
        if not self.repositories.repository:
            return {}
        return {"repository": self.repositories.repository,
                "repositoryFilesRead": self.repositories.files_this_request}


def attach(turn, org, person_texts):
    """Return reading for one request. person_texts gives what people have written, so that
    a repository is read only after a person has named it."""
    return Reading(turn.state, org, person_texts)
