"""Reads the agent's skills.

A skill is a folder under skills/ in the published Agent Skills format: a
SKILL.md with front matter and instructions, a session.yaml naming the stages
of a session and what it records, one reference file for each stage, and a
SOURCE.md saying where the skill came from and under what licence.

The model is given the skills by the Claude Agent SDK, not by this module. The
agent's folder is a plugin (.claude-plugin/plugin.json), so the SDK finds every
folder under skills/ itself, lists each skill's name and description for the
model, and hands over a SKILL.md's instructions when the model takes the skill
up with the Skill tool. What is read here is what the SDK knows nothing of: the
session.yaml a session is led by, and the checks that a skill is whole.

Skills are read once, when the agent starts, and the agent does not start with
a skill that is malformed. Nothing is fetched: a skill is whatever is in the
image.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from common.session import schema as sch

# The plugin the agent's skills belong to. Its root is this folder.
PLUGIN_DIR = Path(__file__).parent
SKILLS_DIR = PLUGIN_DIR / "skills"
PLUGIN = json.loads((PLUGIN_DIR / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["name"]

_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.DOTALL)

_LICENCE = re.compile(r"^\s*(?:[-*]\s*)?\**licen[cs]e\**\s*:\s*\S+", re.IGNORECASE | re.MULTILINE)


class SkillError(Exception):
    """A skill cannot be used as it is."""


@dataclass(frozen=True)
class LoadedSkill:
    name: str
    description: str
    instructions: str
    schema: sch.Schema
    path: Path

    @property
    def stages(self):
        return self.schema.stage_names

    @property
    def qualified_name(self):
        """The skill's name as the SDK lists it and the Skill tool takes it."""
        return f"{PLUGIN}:{self.name}"

    def reference(self, stage):
        """Return the reference text for one stage."""
        return (self.path / "references" / f"{stage}.md").read_text(encoding="utf-8").strip()


def _read(folder):
    """Return a SKILL.md's name, description and instructions, checked against the published format."""
    try:
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise SkillError(f"{folder.name}: no SKILL.md") from error
    parts = _FRONT_MATTER.match(text)
    if not parts:
        raise SkillError(f"{folder.name}: SKILL.md must begin with front matter between two lines of ---")
    try:
        front = yaml.safe_load(parts.group(1))
    except yaml.YAMLError as error:
        raise SkillError(f"{folder.name}: SKILL.md front matter is not YAML") from error
    front = front if isinstance(front, dict) else {}
    name, description = front.get("name"), front.get("description")
    if not isinstance(name, str) or not _NAME.match(name) or len(name) > 64:
        raise SkillError(f"{folder.name}: the name must be lower-case letters, digits and hyphens")
    if name != folder.name:
        raise SkillError(f"{folder.name}: the name '{name}' must be the folder's name")
    if not isinstance(description, str) or not description.strip():
        raise SkillError(f"{folder.name}: SKILL.md has no description")
    if not parts.group(2).strip():
        raise SkillError(f"{folder.name}: SKILL.md has no instructions")
    return name, " ".join(description.split()), parts.group(2).strip()


def _load(folder):
    name, description, instructions = _read(folder)

    try:
        schema = sch.load(folder)
    except sch.SchemaError as error:
        raise SkillError(f"{folder.name}: session.yaml: {error}") from error
    for stage in schema.stage_names:
        if not (folder / "references" / f"{stage}.md").is_file():
            raise SkillError(f"{folder.name}: no references/{stage}.md for the stage '{stage}'")

    source = folder / "SOURCE.md"
    if not source.is_file():
        raise SkillError(f"{folder.name}: no SOURCE.md saying where the skill came from")
    if not _LICENCE.search(source.read_text(encoding="utf-8")):
        raise SkillError(f"{folder.name}: SOURCE.md names no licence (a line 'Licence: …')")

    return LoadedSkill(
        name=name,
        description=description,
        instructions=instructions,
        schema=schema,
        path=folder,
    )


def load_skills(directory=SKILLS_DIR):
    """Return every skill in the directory, by name. Raises SkillError for a bad one.

    An agent may have no skills: an empty or missing directory gives none.
    """
    directory = Path(directory)
    skills = {}
    if not directory.is_dir():
        return skills
    for folder in sorted(p for p in directory.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        skill = _load(folder)
        skills[skill.name] = skill
    return skills


SKILLS = load_skills()
