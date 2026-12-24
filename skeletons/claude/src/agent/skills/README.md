# Skills

This agent starts with no skills. With none, it is a conversational agent that follows
`../persona.md` and nothing else.

A skill makes the agent able to lead people through one kind of session, stage by stage,
and give them a written document at the end. Add one as a folder here:

```text
skills/<name>/
├── SKILL.md         # Front matter, and what is particular to this kind of session
├── session.yaml     # The stages, what is recorded in each, and the document
├── SOURCE.md        # Where the skill came from and its licence
└── references/      # One file for each stage
```

How to write each file is in `docs/handbook/10-guided-sessions.md`. A complete, small skill
to copy from is in `tests/unit/support/skills/test-review/`, which the unit tests use.

The agent reads every folder here when it starts, and does not start with one that is
malformed. This file is not a skill and is ignored.

`../.claude-plugin/plugin.json` makes this folder a plugin named `agent`, which is how the
Claude Agent SDK finds the skills. The SDK lists each skill for the model as
`agent:<name>`, with its `description`, and gives the model the body of `SKILL.md` when the
model takes the skill up. Leave the plugin's name as it is.
