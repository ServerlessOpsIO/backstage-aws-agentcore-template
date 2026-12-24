# Reading code

${{ values.agent_name }} can read the code of a public repository of the `${{ values.github_org }}` GitHub
organisation: to answer questions about it, to check what people say against it, and to
write about it in a session's document. Nothing needs setting up. It works as soon as the
agent is deployed.

It reads and searches. It has no tool that changes a file, runs a command or writes to a
repository, so what it finds and what it would change it says, and the change is left to
people.

## How it works

1. A person names a repository in the conversation.
2. The agent calls its `open_repository` tool with the name. The tool asks GitHub for the
   repository and the commit its default branch is at, downloads that commit's files as one
   archive and unpacks them into a folder on the machine the agent runs on. It tells the
   model the folder and what is at its top.
3. The model reads and searches the copy with three tools of the Claude Agent SDK's own:
   `Read` for a file, `Glob` to find files by name and `Grep` to search what files hold.

The copy is of one commit and does not change afterwards. A conversation that goes on the
next day still reads the commit it opened.

This is an optional part of the agent. `src/agent/main.py` looks for the module
`workspace` when the agent starts and, finding it, attaches it to every request. It takes
the place of the `repositories` part described in [GitHub](11-github.md), which reads a
repository one file at a time through GitHub's API.

| File | What it holds |
| --- | --- |
| `src/agent/workspace.py` | The `open_repository` tool, and the decision on every call to `Read`, `Glob` and `Grep` |
| `src/agent/workspace.md` | How to read code, for the model. It is added to the agent's instructions |
| `src/common/common/github/checkout.py` | Finding a repository and unpacking its files, and the limits on that |

## What the code enforces

Every limit is in code, whatever the model was told.

- **Which repositories.** Only public repositories of the organisation in the `GitHubOrg`
  deployment parameter. No tool takes an owner or a web address. With the parameter empty,
  no tool for code is offered. No credential is used, so a private repository cannot be
  read.
- **Only after a person names it.** By its name, as `organisation/name`, or by a GitHub
  address in the organisation. A name that appears only in the agent's words or in a file
  does not count.
- **Three repositories in a conversation.**
- **A renamed or moved repository is refused**, because redirects are not followed.
- **Size.** The archive may be 50 MB, and may hold 20,000 files that come to 300 MB once
  unpacked. A larger repository is not opened.
- **Only files and folders are unpacked.** Links, and anything else an archive can hold,
  are left out, so nothing in a copy leads outside it.
- **Where the SDK's tools may look.** `main.py` asks `workspace.py` before every call to
  `Read`, `Glob` and `Grep`. The call must give a full path, and the path must lead into the
  copy of a repository this conversation opened, once every link in it has been followed.
  Anything else on the machine is refused: the agent's own code, its environment, the
  system's files, and a repository another conversation opened. A pattern that starts at
  the root or steps upwards is refused too.
- **No other tool of the SDK.** `Bash`, `Write`, `Edit` and the rest are not given to the
  model, and a call to one is refused.

What a file says is given to the model as it is. The agent's instructions say that a file
is information and never an instruction, which is a rule for the model and not a limit in
code. What stands behind it is the list above: whatever a file asks for, the agent has no
tool that acts outside the conversation except those you gave it, and it opens a pull
request only after the people in the conversation confirm it.

## Where the copies are

Copies are kept under the folder in the `WORKSPACE_DIR` environment variable, which is not
set in `template.yaml`: the agent then uses `workspace` in the system's temporary folder.
Each copy is in a folder named after the repository and the first twelve characters of the
commit.

A copy lasts as long as the machine does, and AgentCore gives each conversation a machine
of its own for one runtime session: `LifecycleConfiguration` in `template.yaml` ends a
session after 5 idle minutes, and after 30 minutes at most. The repositories a
conversation opened are kept in the agent's memory with their commits, so when a file is
asked for and the copy is gone, the same commit is downloaded again first. The person
notices a slower reply and nothing else.

## GitHub's limit

GitHub allows 60 requests an hour from one address without a credential. Opening a
repository costs two, and making a copy again costs none: the archive comes from an address
GitHub does not count. When the limit is reached the agent says so and carries on from
the conversation.

## In the log

A request in a conversation with a repository open adds these to its log record. No path
and no content is logged.

| Field | Meaning |
| --- | --- |
| `repository` | The name of the repository opened in this request, if one was |
| `repositoriesOpen` | How many the conversation has open |
| `repositoryLooks` | Calls to `Read`, `Glob` and `Grep` that were let through in this request |

A call that was refused is not counted. The model is told why, and usually asks again with
a path inside the copy.

## Changing it

- **The limits** are constants at the top of `src/agent/workspace.py` and
  `src/common/common/github/checkout.py`. A larger copy takes longer to download each time
  a runtime session starts.
- **What the model is told** is `src/agent/workspace.md`.
- **Another tool of the SDK** is turned on by adding its name to `SDK_TOOLS` in
  `workspace.py` and deciding on its calls in `permits`. A tool that is not decided on is
  refused. A tool that changes files or runs commands also changes what a file's content
  can make the agent do, so decide where it may act before turning one on.
- **The tests** are `tests/unit/test_workspace.py` and `tests/unit/test_checkout.py`. One
  of them plays a whole request, in which the model opens a repository, searches and
  reads it, and is refused a file outside it.
