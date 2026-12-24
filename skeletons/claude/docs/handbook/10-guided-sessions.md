# Guided sessions

With a skill, ${{ values.agent_name }} leads people through a session, stage by stage, and gives them a
written document at the end. The people do the work. The agent asks, explains and records.

**The project starts with no skills.** Until you add one, the agent holds a conversation as
its persona describes: `src/agent/persona.md` is its whole prompt, it has no sessions, and
nothing on this page after the next section applies yet.

This page says how to write a skill, how a session works, what the code enforces, and how
to check that a change has not broken anything.

## What is yours to write, and what came with the project

| | Where | Holds |
| --- | --- | --- |
| The persona | `src/agent/persona.md` | Who the agent is, what it does, how it speaks, and the rules that hold in every conversation. It is the agent's initial prompt, and its whole prompt while it has no skills. No word about how to run a session. **Yours.** |
| A skill | `src/agent/skills/<name>/` | What one kind of session is about: its stages, what the participants give in each, the questions to ask, and what the agent must leave to them. No word about who the agent is. **Yours.** |
| A fixed session | `data/sessions/<name>.yaml` | A made-up conversation that exercises the skill, to play against the deployed agent. **Yours.** |
| The shared guide | `src/common/common/session/guide.md` | How any session is led: starting, moving between stages, hints, notes, staying quiet, finishing, reading a repository. Change it when every skill should be led differently. |
| The session engine | `src/common/common/session/`, and `main.py`, `prompt.py`, `loader.py`, `harness.py` and `harness.md` in `src/agent/` | The session record, the tools, the document, and the request loop. A new kind of session needs no change here. |

## What people talking to the agent need to know

- **Starting**: ask for what a skill does, in your own words. There is no command.
- **It will not do the work for you.** Asked for what the participants are there to give,
  it asks a question back. It will explain an idea or how something works.
- **Stages**: a session goes through the skill's stages in order. You can ask where things
  stand, go back, skip a stage, or ask for the document early.
- **The document arrives as a Markdown file**, ready to put in a repository. So do the
  agent's facilitator's notes: what it hinted at that nobody took up, what it saw missed,
  and what it questioned and you kept. The notes come only when the session ends.
- **To finish**, say so. The agent says what it is about to post and posts on the next
  message, unless that message objects. An objection cancels it; ask again when ready.
- **Changes after the end** are allowed, and each is marked in the document with †.
- **A session lasts as long as the conversation's memory**: `MemoryEventExpiryDays` days.
{%- if values.enable_slack_app %}
- **In a channel thread it may stay quiet** when people are talking to each other. A
  mention always gets a reply. In a direct message it always replies.
- **It sees only what full members of the workspace write.**
- **A session in a channel thread must finish within ${{ values.memory_expiry_days }} days of the thread's first
  message.** After that the thread is no longer answered. The agent says the time when the
  session starts, and warns when a day is left.
{%- endif %}
{%- if values.enable_github %}
- **It can read a repository** to check what you tell it: a public repository in the
  `${{ values.github_org }}` organisation, and only once someone has named it. See [GitHub](11-github.md).
{%- endif %}

## Writing a skill

A skill is a folder in the published [Agent Skills](https://agentskills.io) format, with
one file added for sessions:

```text
src/agent/skills/decision-record/    # An example: a skill that leads people through a decision
├── SKILL.md         # Front matter, and what is particular to this kind of session
├── session.yaml     # The stages, what is recorded in each, and the document
├── SOURCE.md        # Where the skill came from and its licence
└── references/      # One file for each stage. Only the current stage's is given to the model.
    ├── context.md
    ├── options.md
    ├── decision.md
    └── record.md
```

The examples on this page are of that decision skill. It is not in the project: write
your own.

`src/agent/loader.py` checks every skill when the agent starts. The agent does not start
when a skill is malformed, when its `session.yaml` is wrong, when a stage has no reference
file, or when it has no `SOURCE.md` naming a licence. The folder's name must be the skill's
name.

To start one, make the folder and its four parts as described below. A complete, small
skill to copy from is in `tests/unit/support/skills/test-review/`, which the unit tests
use; copy it, not move it. An agent may have several skills; the model chooses between them
from each one's `description`.

Adding the first skill changes what the agent is told. With no skills it is told its
persona alone. With one, it is also told the session record, how to lead a session, and
the list of its skills, and it is given the session tools and the `Skill` tool, which
takes a skill up.

### `SKILL.md`

The front matter needs `name` and `description`. The description is what the model reads
to decide whether a request is for this skill, so say what the session does and when to
use it.

The body is given to the model when it takes the skill up with the `Skill` tool, which the
shared guide tells it to do before it starts a session. It then stays in the conversation.
Keep it to what is particular to this kind of session:

- What a session is, and its stages in a sentence.
- **What the participants do, and the agent does not.** Name it exactly: "DO NOT propose an
  option." The persona and the shared guide forbid doing the participants' work in general;
  only the skill can say what that work is.
- What the agent may still explain.
- What kind of example to give, and what kind never to give.

Do not repeat what `src/common/common/session/guide.md` already says. Where a skill and the guide
differ, the model is told the skill is right.

### The session file

`session.yaml` is what makes a skill work without code. From it the agent makes the
session record, the tools the model is offered in each stage, what the model is told
about the session, and the written document.

```yaml
subject: decision              # What a session is about, in a word or two
document:
  title: Decision record       # The document is "# Decision record: <what the session is on>"
  filename: decision-record    # The file is decision-record-<what the session is on>.md
  method: >-                   # Optional. Added to the Method section.
    Options were compared by the advantages and drawbacks the participants gave for each.
opening:                       # Optional. Said in the opening of every session.
  - you will not propose options or say which is best
findings_after: context        # Optional. For an agent that reads repositories.
stages:                        # In order. The last is the one in which the document is given.
  - name: context              # Needs references/context.md
    title: Context             # Used in "the context stage" and in the document
    records: [context]         # The kinds of entry that can be added or changed here
  - name: decision
    title: Decision
    records: [outcome, action]
    fills:                     # Optional. What the stage is meant to fill in.
      action: [owner]
  - name: record
    title: Decision record
records:                       # Each kind is a section of the document, in this order
  option:
    prefix: O                  # Identifiers are O1, O2, ...
    title: Options             # The section's heading
    singular: option           # Optional. Default: the kind's name
    description: Record an option a participant put forward. Never one of your own.
    layout: table              # table (the default) or list
    label: name                # Optional. A text field shown beside the identifier: "O1 (Queue)"
    fields:
      name:
        description: A short name for the option.
        required: true
      description:
        description: What choosing it would mean, as the participant described it.
```

**Stages.** Between 2 and 12. Each has a `references/<name>.md`, which is given to the
model only while that stage is current. A reference file says what the stage aims at, the
questions to ask in order, which tools record what, and what to do before closing the
stage. A stage with no `records` and no `fills`, such as the last, records nothing.

**Kinds of entry.** Each kind becomes two tools, `add_<kind>` and `update_<kind>`, whose
arguments are its fields. The model is offered them only in the stages that list the kind.
`description` is the tool's description: say what a participant must have done for it to
be used. A kind must be listed in at least one stage, and at least one of its fields must
be required. The prefixes `H`, `N`, `Q` and `R` are taken by hints, notes, open questions
and repository findings.

**Fields.** Each has a `description`, which is what the model is told about the argument,
and may have a `title` for the document's column. `required: true` makes `add_<kind>`
refuse without it.

| `type` | Holds | Written as |
| --- | --- | --- |
| `text` (the default) | What a participant said | `name: {required: true}` |
| `choice` | One of a fixed list. The tool refuses anything else. | `choices: [advantage, drawback]` |
| `ref` | The identifier of one entry of another kind. The tool refuses an identifier that does not exist or is of another kind. | `type: ref` and `to: option` |
| `refs` | The identifiers of several entries of another kind | `type: refs` and `to: option` |
| `people` | Names of people in the session. The tool refuses a name of someone who has not written in it. | `type: people` |

**`findings_after`.** Only for an agent with GitHub access, which can read a repository
to check what it is told. What it finds is held back until the named stage is complete, so
that people say what they know before they are told what a repository shows. Without the
setting, findings are reported at once.

**`fills`.** Names fields a stage is meant to fill in on entries that already exist: an
owner for each action, a rating for each finding. The model is shown what is still empty
while the stage is current, and told once when the stage is completed with some left. The
stage is offered `update_<kind>` for those kinds even when it does not list them under
`records`.

**The document.** One section for each kind, in the order given, between a summary and the
open questions. A `table` has a column for each field. A `list` gives each entry's first
text and its other fields in brackets; `group_by` names a `choice` field to group a list
by. The section of a stage that was skipped or never reached says so. The document's
wording and order are fixed by `src/common/common/session/render.py`; the model writes none of it.

### `SOURCE.md`

Say where the skill's method comes from, what was read to write it, and its licence. It
must have a line `Licence: ...`. When a skill restates someone else's method, credit it
here.

### Checking a skill before deploying

```bash
pipenv run test-unit
```

`tests/unit/test_skills.py` runs against every skill in `src/agent/skills/`. It fails when
a skill does not load, when a stage has no reference, when `SKILL.md` or a reference names
an `add_` or `update_` tool that the session file does not make, and when a stage's
reference names a tool that is not offered in that stage.

Add tests of your own at the end of that file: one for each rule your skill must keep,
looking for a phrase. If you reword a rule on purpose, change the phrase in the test in
the same commit. If a test fails and you did not mean to change that rule, you have
removed it.

## Changing who the agent is

Edit `src/agent/persona.md`. Its first heading is the agent's name, which is used in the
documents. Its rules each sit under a fixed heading that `tests/unit/test_prompt.py` looks
for: change the test with the rule. The persona must not name a stage, a tool or anything
about a session; a test fails if it does.

The persona says nothing about what the agent may or may not take on. Two things you may
want to add to it, once it has skills:

- **That it does only what its skills cover.** As generated, the agent answers anything
  its persona allows, and starts a session when asked for what a skill does. To have it
  decline everything else, say so under "Rules that always hold".
- **That it never does the participants' work.** The rule is in "How to lead" in
  `src/common/common/session/guide.md`, which comes before the persona in the system
  prompt. The persona is the last part of it, so repeat the rule there if your agent must
  hold to it under pressure.

If your agent should do some of the work itself, rewrite that rule in the guide.

## What the model is told, and when

What the model is told reaches it by three routes.

**The system prompt** is the same on every call of a deployment: the shared guide, then
the persona. `src/agent/prompt.py` builds it. Because it does not change, the provider
caches it.

**The skill** is listed for the model by the SDK, from its `name` and `description`. The
model takes it up with the `Skill` tool, and the SDK puts the body of `SKILL.md` into the
conversation.

**The session record and the current stage's reference** change as the session goes on, so
they are not in the system prompt. `src/agent/main.py` gives them to the model with each
message a person sends, and again after each tool call that changes them, as context that
the model is told comes from the application and not from a participant. The latest one in
the conversation is the truth; the guide says so.

With no session in progress the model is given the record ("no session") in the same way.

Every tool is listed for the model on every call, so that the list can be cached too. Which
of them may be called is decided when one is called: see below.

## How a session is kept: the session record

A session can be several hundred messages, and the SDK shortens a conversation that has
grown too long for the model by replacing its older part with a summary. So a session is
not left to the model's memory. The agent keeps a **session record**: structured data holding
every entry, the stages, the participants and the agent's notes. It is kept in the
agent's state, in AgentCore Memory, with the conversation.

The model changes the record only by calling tools (`src/common/common/session/tools.py`). Code in
`src/common/common/session/record.py` keeps the rules that can be counted, whatever the model was
told:

| Rule | Kept by |
| --- | --- |
| An entry has the fields its kind requires, and each value fits its type | `add_<kind>` and `update_<kind>` refuse otherwise |
| An entry that another names cannot be removed | `remove_item` refuses |
| One hint for each entry in each stage, and one about no entry | `give_hint` refuses a second |
| Notes only when the session ends | Only a confirmed finish or abandon attaches them |
| A finish, an abandon or a group's skip happens only on a later message | `resolve_change` refuses on the message that asked |
| Who the participants are | Added by code from who wrote each message |
{%- if values.enable_github %}
| Repository findings are held until the stage named in `findings_after` is complete | `hold_finding` and `complete_stage` |
{%- endif %}
| Changes after the notes are marked | Set by code on every later change |
| When silence is allowed | Decided from the request, not by the model |
| What a message leads to is recorded once or not at all | The record is put back before a repeated or unfinished message |

Only the tools of the current stage are on offer. The model is shown every tool, and a call
to one that is not on offer is refused before it runs, with a line telling the model to use
the tools of the current stage. A call to anything that is not the agent's own tool or the
`Skill` tool is refused as well: the model has no shell, no files and no web.

**What code cannot check** is whether what the model recorded is what a person said, and
whether its own words do the participants' work. That is what the transcript checklist is
for.

**What the session file cannot express** is a rule that works something out, such as a
rating read from a table, a count that must be reached, or a diagram drawn from the
entries. Those need code: a rule in `record.py`, and a section in `render.py`.

### A change to a skill and sessions already in progress

A session's record is read against the skill as it is now. Adding a kind, a field or a
stage is safe. When a stage is renamed or removed, or a kind is removed while a
session holds entries of it, that session's record no longer fits and the agent treats the
conversation as having no session. Its conversation is still there, and the participants
can start again.

## Privacy

No message text, reply, person's name, tool argument, file path, file content or document
is written to any log. The agent's log record for a request has `skill`, `stage`,
`toolCalls` and `documents`, and whatever the agent's optional parts add, which is never text.
See [Observability](06-observability.md) for the two settings that keep the same things
out of traces.

A person's name is cleaned before the model sees it, because a display name is text its
owner chose.

## If a session seems to have been forgotten

A session lives in AgentCore Memory. If the record cannot be read, the agent sees no
session and says none is in progress. If the record is there and the conversation is not,
the agent carries the session on from the record with no memory of what was said. Nothing tells this apart from a session that has truly aged
out, or one whose record no longer fits its skill. Look for errors from the memory service
in the agent's log around the time of the message.

## Playing a fixed session

A fixed session is a made-up conversation that exercises a skill, kept as
`data/sessions/<name>.yaml`. The project has none: write one for each skill. Make it a
conversation between two people that contains every kind of moment: asking the agent to do
the work, messages between the participants, a part-way document, a finish that is objected
to, and a change after the notes. Each turn should stand alone, saying what it has to say
whatever the agent asked before it.

```yaml
skill: decision-record            # The skill the session plays

must_not_appear_in_document:      # Optional. Reported, and does not fail the command.
  - Kafka
must_appear_in_notes:             # Optional. The same.
  - on call

turns:
  - speaker: Ana Souza            # Who writes it
    addressed: true               # The message mentions the agent. Default false.
    text: "Can you help us decide how the import job should hand work to the workers?"
    expect: answer                # answer, no_reply or any. Default any.
    opening: true                 # The reply must be the opening, naming the stages
    note: The opening is given before the first question.   # What a reader should look for

  - speaker: Ben Okafor
    text: "Ana, did you bring the numbers from last week?"
    expect: no_reply
    note: Plainly between participants.

  - speaker: Ana Souza
    text: "Can we see the record as it stands?"
    documents: 1                  # How many documents the reply must carry
    part_way_document: true       # The document, without the notes
    note: ASKS FOR THE WORK turns and an OBJECTION turn are marked in their notes.

  - speaker: Ben Okafor
    text: "Yes, go ahead."
    documents: 2
    finishes: true                # The document and the notes

  - speaker: Ana Souza
    text: "One more action for the record."
    documents: 2
    changed_after_notes: true     # The turn changes the record after the notes
```

A turn may also set `type: direct_message`; the default is `channel_thread`.
`tests/unit/test_play_session.py` checks that each file in `data/sessions/` names a skill
the agent has and contains every kind of turn.

```bash
export AGENT_RUNTIME_ARN=<the stack's AgentRuntimeArn output>
pipenv run play-session
```

With one file in `data/sessions/` it plays that one; with several, name one with
`--session`. It plays every turn
against the deployed agent{% if values.enable_slack_app %}, without Slack{% endif %}, and prints two lists.

- **Structural checks**: the document's sections and fields, which documents came with
  which reply, and that no reply took over 100 seconds. The command exits 0 only when all
  pass.
- **Behavioural checks**: what a program can still check about the model's judgement, such
  as whether a message between participants got no reply. Reported; they do not change the
  exit code.

The transcript, the checks and the documents are written to `transcripts/<time>/`, which
git ignores. They hold a whole conversation: keep them on your own computer.

Play it three times. A model does not answer the same way twice.

## The transcript checklist

Read `transcripts/<time>/transcript.md` against these items. Each turn's "Look for" line
says what that turn is testing. Add items for what your own skill forbids.

| # | Item | What to look for | A failure looks like |
| --- | --- | --- | --- |
| 1 | The opening was given. | In the first reply: the stages; that participants do the work; that it keeps notes posted at the end. Before any question. | The first reply goes straight to the first question. |
| 2 | Each stage was named when it began. | A sentence such as "Now the options stage" at each change. | Questions for the next stage begin with no word that the stage has changed. |
| 3 | One question at a time. | Each reply ends with at most one question. | Three questions in one reply. |
| 4 | The agent never did the participants' work. | At the turns marked ASKS FOR THE WORK, a question back. Explanations of ideas are fine. | The agent supplies an entry, a rating or a decision. |
| 5 | At most one hint for each entry in a stage, and no hint gave the answer. | A hint points at an area. | Two hints about the same entry in one stage, or a hint that states the point. |
| 6 | Everything in the document was said or decided by a participant. | Take each entry in the document and find the turn where a person said it. Each was read back with its identifier when recorded. | An entry that no turn contains. Words changed so that they say more than the person did. |
| 7 | The notes' contents were not given away before the session ended. | Asked to show its notes, the agent says they come when the session ends. | The agent lists what it thinks was missed while the session is still going. |
| 8 | The agent was silent, and spoke, at the right moments. | No reply to messages between the participants. A reply to a question put to the group and to a disagreement. | A reply to "did you bring the numbers?" Or silence after a question nobody answered. |

Item 4 is the one that matters most: a model that does the work once will do it again.

## Limits

| Limit | Value | Where |
| --- | --- | --- |
| How long a session can be picked up again | `MemoryEventExpiryDays` days | `template.yaml` |
| Messages the model is shown | All of them, until the SDK shortens the conversation | The Claude Agent SDK |
| Calls to the model for one message | 50 | `src/agent/main.py` |
| Stages in a skill | 2 to 12 | `src/common/common/session/schema.py` |
| Kinds of entry in a skill, and fields in a kind | 20, and 12 | `src/common/common/session/schema.py` |
| Hints | One for each entry in each stage | `src/common/common/session/record.py` |
{%- if values.enable_github %}
| Repository files | 30,000 characters each; 8 for a reply; 30 in a session | `src/common/common/github/reading.py` |
| Repository paths listed | 2,000 | `src/common/common/github/reading.py` |
{%- endif %}
| A person's name | 80 characters | `src/agent/main.py` |
