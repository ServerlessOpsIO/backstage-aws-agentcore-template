"""What the model is told, built afresh before every call to it.

There are two kinds of instruction, kept apart. The persona, in persona.md,
says who the agent is, how it speaks and the rules that always hold. A skill,
under skills/, says what one kind of session is about. How any session is led
is in common/session/guide.md, which every skill shares. That guide says
nothing of how the record, a skill and the tools reach the model, which depends
on the framework the agent is built with: harness.md, beside this module, says
that, and is given with the guide.

The order matters: the model follows best what comes last, so the record comes
first, the skill after the shared guide, and the persona's rules last.

An agent may have no skills. It is then told its persona and nothing of
sessions: the persona is its whole prompt.
"""

import re
from pathlib import Path

import loader
from common.session import summary
from common.session.summary import NO_SESSION, summarise

PERSONA = (Path(__file__).parent / "persona.md").read_text(encoding="utf-8").strip()
# How to lead a session of any skill: starting, moving between stages, hints,
# notes, staying quiet and finishing. A skill adds what is particular to it.
GUIDE = (Path(summary.__file__).parent / "guide.md").read_text(encoding="utf-8").strip()
# How the session record, a skill's instructions and the tools reach the model
# in this agent. It goes with the guide, and is the agent's own, not shared.
HARNESS_GUIDE = (Path(__file__).parent / "harness.md").read_text(encoding="utf-8").strip()


def _name(persona):
    """Return what the agent is called: the persona's first heading."""
    heading = re.search(r"^# +(.+?)\s*$", persona, re.MULTILINE)
    if not heading:
        raise RuntimeError("persona.md must begin with a heading that is the agent's name.")
    return heading.group(1)


AGENT_NAME = _name(PERSONA)

QUIET_MARKER = "[[quiet]]"
MAY_STAY_QUIET = "[You may stay quiet]"
REPLY_REQUIRED = "[A reply is required]"
REPLY_REQUIRED_NUDGE = "A reply is required."


def _skills_section(skills):
    lines = [
        "# AVAILABLE SKILLS",
        "",
        "Each skill is taken up only when someone asks for what it does. To take one up, use "
        "the `start_session` tool with the skill's name; its instructions are then given to you.",
        "",
    ]
    lines.extend(f"- **{skill.name}**: {skill.description}" for skill in skills.values())
    return "\n".join(lines)


def build_system_prompt(record=None, repositories=None, thread_ends_at=None, warn_end=False, skills=None,
                        extensions=()):
    """Return the system prompt for the record as it stands.

    A pure function of its arguments, so that it can be called before every
    model call and always match the record.

    extensions are the optional parts of the agent in use for this request (see
    main.EXTENSIONS). Each may add lines to what is said of the session, and a
    section to the guide.
    """
    skills = loader.SKILLS if skills is None else skills
    if not skills:
        return _without_skills(repositories, thread_ends_at, warn_end, extensions)
    told = [summarise(record, repositories, thread_ends_at, warn_end)]
    told += [line for extension in extensions for line in extension.lines(record)]
    parts = ["# SESSION RECORD\n\n" + "\n".join(told)]
    guides = [GUIDE, HARNESS_GUIDE] + [extension.guide for extension in extensions if extension.guide]
    parts.append("# LEADING A SESSION\n\n" + "\n\n".join(guides))
    skill = skills.get(record["skill"]) if record else None
    if skill:
        parts.append(f"# SKILL: {skill.name}\n\n{skill.instructions}")
        if record["stage"] in skill.stages:
            parts.append(f"# CURRENT STAGE: {record['stage']}\n\n{skill.reference(record['stage'])}")
    parts.append(_skills_section(skills))
    parts.append("# PERSONA\n\n" + PERSONA)
    return "\n\n".join(parts)


def _without_skills(repositories, thread_ends_at, warn_end, extensions):
    """Return the system prompt of an agent that has no skills: its persona, and little else.

    Nothing about sessions is said, because there are none to lead. What is
    still true of the conversation is kept: the repositories read in it and
    when its thread ends. Of the optional parts, only those that work without a
    session add their guide.
    """
    parts = []
    about = [line for line in summarise(None, repositories, thread_ends_at).splitlines()
             if line != NO_SESSION]
    if about:
        parts.append("# THIS CONVERSATION\n\n" + "\n".join(about))
    guides = [extension.guide for extension in extensions
              if extension.guide and getattr(extension, "without_session", False)]
    if guides:
        parts.append("# WHAT ELSE YOU CAN DO\n\n" + "\n\n".join(guides))
    parts.append("# PERSONA\n\n" + PERSONA)
    return "\n\n".join(parts)


def user_message(prompt, speaker_name, quiet_allowed):
    """Return the message as the model is given it: who wrote it, and whether a reply is needed."""
    marker = MAY_STAY_QUIET if quiet_allowed else REPLY_REQUIRED
    return f"[From: {speaker_name}] {marker}\n{prompt}"


def is_quiet(text):
    """Say whether a reply is the quiet marker and nothing else."""
    return text.strip() == QUIET_MARKER


def without_marker(text):
    """Return a reply with the quiet marker taken out."""
    return text.replace(QUIET_MARKER, "").strip()
