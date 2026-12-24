# Backstage AWS AgentCore Template

This repository holds three Backstage scaffolder templates for creating a new AI agent. Each
generates a repository, publishes it to GitHub and registers it in the catalog.

All host the agent on
[Amazon Bedrock AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agents-tools-runtime.html).
They differ in what the agent is built with, where its model is and whether it reads code:

| Template | Agent | Harness | Model access |
| --- | --- | --- | --- |
| `template-bedrock.yaml` | Conversational | [Strands Agents SDK](https://strandsagents.com/) (Python) | Amazon Bedrock |
| `template-claude.yaml` | Conversational | [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python) (Python) | A Claude model on the Anthropic API, called with a key |
| `template-claude-code.yaml` | Reads code | Claude Agent SDK (Python) | A Claude model through one person's Claude subscription, called with a Claude Code OAuth token |

Everything else is the same in all three: the session engine, skills, conversation memory,
the pipeline, and the optional Slack front end and Spec Kit. GitHub access is optional in
the first two and always there in the third.

## What these agents are for

Agents made from these templates hold a conversation with people. They are for general or
specialized knowledge, and for facilitating processes and exercises.

An agent from the first two templates is not a coding agent. It has no workspace, runs no
commands and changes no repository.

An agent from `template-claude-code.yaml` also reads code. Once a person names a public
repository of the organisation, the agent copies its files onto the machine it runs on and
reads and searches the copy with the SDK's `Read`, `Glob` and `Grep` tools. It answers
questions about the code and checks what people say against it. It cannot change a file or
run a command. No template here creates an agent that writes or changes code.

That agent calls its model with a Claude Code OAuth token, which uses one person's Claude
subscription in place of an API key. Anthropic's terms do not allow offering a
subscription to other people through an agent, so it is for the token's owner to use. For
an agent other people use, generate from `template-claude.yaml`.

A generated agent starts with an initial prompt and no skills: it holds a conversation as
the prompt describes. With a skill, it leads people through a structured session, stage by
stage, and gives them a written document at the end. Everything a session needs except its
subject comes with the project. The owner's work is the subject and the conversation: the
persona, and any skills, each written as Markdown and one YAML file.

## What a template creates

- A Python agent with input checks, structured request logging and unit tests, built with
  the [Strands Agents SDK](https://strandsagents.com/) and using a model on Amazon Bedrock,
  or built with the Claude Agent SDK and using a Claude model on the Anthropic API
- An initial prompt, the persona (`src/agent/persona.md`), set from the form, and no skills.
  A new agent holds a conversation as its persona describes
- A session engine (`src/common/common/session/`) for the skills the owner adds. It works from a skill's `session.yaml`: the
  session record, the tools the model is offered in each stage, hints, facilitator's notes,
  and the written document. A new kind of session needs no new code
- A command that plays a fixed session against the deployed agent and checks the result
- An AWS SAM `template.yaml` with an AgentCore Runtime, a least-privilege IAM execution role
  and an AgentCore Memory, which holds each conversation and its session record. A Claude
  agent also has a Secrets Manager secret that holds its Anthropic API key
- A Dockerfile for the agent's Linux arm64 container image
- GitHub Actions workflows that test the agent, build and push the image to ECR, and deploy
  with AWS SAM
- A project handbook under `docs/`, and two workflows that build and publish `docs/` and each
  spec under `specs/` as Backstage TechDocs
- Backstage catalog metadata in `catalog-info.yaml`
- Optionally, a Slack front end:
  - a Slack app: an app manifest in the repository, and a workflow that validates it on
    branches, applies it on `main`, reapplies it daily and creates the app when started by hand
  - a receiving service that passes Slack messages to the agent and posts its replies: an API
    Gateway address, three Lambda functions, two SQS queues and two Secrets Manager secrets
- Optionally, GitHub access, for repositories of one organisation:
  - reading: once a person names a public repository, the agent may read its files to check
    what it is told
  - publishing: when a session finishes, the agent offers to open a pull request that adds
    the session's document to a repository. It acts as a GitHub App of its own, created from
    a manifest in the repository by one command
- Optionally, Spec Kit initialized for Claude, Copilot or Codex

## Repository layout

- `template-bedrock.yaml`: the Backstage scaffolder template for a Strands agent
- `template-claude.yaml`: the Backstage scaffolder template for a Claude Agent SDK agent. The
  two forms are the same except for the model, the reasoning effort and the folders they copy.
  A change to one usually belongs in both
- `template-claude-code.yaml`: the Backstage scaffolder template for a Claude Agent SDK agent
  that reads code. It is `template-claude.yaml` with three differences: it sets
  `claude_credential` to `oauth_token` and `read_code` to true, it always copies `github-app/`,
  and it copies `claude-workspace/` last. A change to the Claude template's form usually
  belongs here too
- `skeletons/`: files copied into the generated project. A project is put together from
  `skeletons/common/` and one of the harness folders, copied over it:
  - `skeletons/common/`: what every agent has, whatever it is built with: the session engine
    (`src/common/common/session/`), its tests and the skill they use, the persona, the
    command that plays a fixed session, and the project's settings files
  - `skeletons/strands/` and `skeletons/claude/`: what belongs to one harness. Each has the
    agent's entry point (`src/agent/main.py`), `harness.py` and `harness.md`, the prompt and
    skill loading, the Dockerfile, `Pipfile` and `Pipfile.lock`, the SAM `template.yaml`,
    `cfn-parameters.json`, the tests of those, and the handbook pages that describe them. The
    Claude folder also has `memory.py`, which keeps the SDK's conversation in AgentCore Memory
  - `skeletons/strands-slack/` and `skeletons/claude-slack/`: one `Pipfile.lock` each, copied
    over the harness's own when the Slack front end is selected. It adds the development
    packages the Slack code needs. Regenerate a harness's two lock files together when one
    of its dependencies changes
- `pipeline/`: GitHub Actions workflows and the ECR repository policy used by the generated
  project. `techdocs-docs.yml` and `techdocs-specs.yml` come from the workflows in
  `backstage-app` and are copied into a project without being rendered. They differ from the
  originals in one place: they publish with a role in the CI/CD account, where the TechDocs
  bucket is, and not in the account the project deploys to
- `slack-app/`: the Slack app and the receiving service's code, tests and handbook pages, copied
  over the project only when the Slack front end is selected. The receiving service's resources
  are in each harness's `template.yaml`, inside `{% if values.enable_slack_app %}`, so a change
  to them is made in both.

- `github-app/`: all of the generated agent's GitHub code, copied over the project only when
  GitHub access is selected: the tools that read repositories, the code that publishes, the
  GitHub client they share (`src/common/common/github/`), the manifest of the agent's GitHub App,
  the command that creates the app, their tests and a handbook page. Its resources are in
  each harness's `template.yaml`, inside `{% if values.enable_github %}`. A project without the
  option has no GitHub code.

  The session engine knows nothing of GitHub. Each harness's `src/agent/main.py` looks for
  optional parts by name (`OPTIONAL_PARTS`) and attaches the ones it finds to each request.
  `github-app/src/agent/repositories.py` and `publishing.py` are two of them. A further
  optional capability is added the same way: a module in an overlay, and its name in that
  list.

- `claude-workspace/`: reading code, copied over the project by `template-claude-code.yaml`
  only. `src/agent/workspace.py` is an optional part like the two above: it gives the agent a
  tool that copies a repository into a folder, and turns on the SDK's `Read`, `Glob` and
  `Grep` for those copies. It belongs to the Claude harness, whose `main.py` lets a part turn
  on tools of the SDK's own and asks the part before each call to one. It takes the place of
  `repositories.py`, and it uses the GitHub client in `github-app/`, which is why that
  template always copies both. `src/common/common/github/checkout.py` finds a repository and
  unpacks its files, with every limit on that.

  In `skeletons/claude/`, what depends on the credential is inside
  `{% if values.claude_credential == 'oauth_token' %}`: the SAM parameter, the secret, the
  permission to read it and the handbook's words. The agent's code takes either credential
  and needs no such condition.

  Two runtime packages that only publishing imports, `pyjwt` and `cryptography`, are declared
  in every project's `Pipfile`. Both are in the image anyway, brought in by other packages,
  and declaring them always keeps each harness to two lock files.

### What is shared and what is not

The session engine is written once and knows nothing of either SDK. It describes each tool
as a name, a description, the arguments it takes and a function to call
(`common.session.tools.Tool`), and says which tools are on offer at each point in a session.
A harness's `harness.py` turns that into what its SDK needs, and its `harness.md` is the part
of the agent's instructions that depends on how the SDK gives the model its tools and the
session record.

The overlays (`slack-app/`, `github-app/`) are also written once. Their code depends on the
session engine and on the few names both harnesses' `main.py` share, and their tests use
helpers that both harnesses' `tests/unit/test_main.py` provide under the same names.

Files under `skeletons/`, `pipeline/`, `slack-app/`, `github-app/` and `claude-workspace/` are rendered by the scaffolder, so `${{ values.* }}`
and `{% ... %}` are template syntax. GitHub Actions expressions in the workflows are wrapped in
`{% raw %}`.

## Typical use in Backstage

Each template asks for:

- component name, description, owning group, domain, system, environment and AWS account
- the agent's name and role, its model, how much it reasons, the Python version, and how
  long conversations are remembered
- whether to add a Slack front end, and the app's name, description, workspace and hostname
- whether the agent has GitHub access, which an agent that reads code always has, and its
  GitHub App's name and description
- whether to initialize Spec Kit, and for which coding agent
- whether to launch a Copilot cloud agent task

It then fetches the catalog entities, copies the shared skeleton, the harness's own files, the
pipeline, the Slack files and the GitHub access files, initializes Spec Kit, publishes the
repository, registers the component and launches the Copilot task.

Each template is registered in the Backstage catalog by its own file.

## Requirements

- Backstage with the Scaffolder plugin, the GitHub publisher, and the `github:speckit:*` and
  `github:copilot:agent:launch` actions
- Catalog entities for domain, system, owner, environment and cloud account
- The organization variable `TECHDOCS_BUCKET`, naming the S3 bucket TechDocs are stored in,
  available to generated repositories
- The organization secrets `AWS_CICD_ACCOUNT_ID` and `AWS_ECR_REPO` available to generated
  repositories
- In the deployment account: CloudWatch Transaction Search enabled for traces
- For a Strands agent: access to the chosen Bedrock model in the deployment account
- For a Claude agent: the secret `ANTHROPIC_API_KEY`, an Anthropic API key with access to the
  chosen model, available to the generated repository. The template does not set it
- For a Claude agent that reads code: the secret `CLAUDE_CODE_OAUTH_TOKEN`, made with
  `claude setup-token` by a person whose Claude subscription has access to the chosen model,
  available to the generated repository. The template does not set it. A token lasts a year
- For the Slack front end:
  - a Slack workspace where the project's owner can create and install apps. The owner creates
    two credentials by hand after the project is generated; the generated handbook lists the
    steps
  - a Route 53 hosted zone for the hostname in the deployment account, with its ID in the
    Parameter Store parameter `/org/dns/ZoneId`

- For publishing to GitHub: an owner of the GitHub organisation, who creates the agent's
  GitHub App after the project is generated and installs it on chosen repositories. The
  generated handbook lists the steps

## Origin

The generated project generalizes [Bill-GN](https://github.com/ServerlessOpsIO/Bill-GN), using
its specifications and its plan for the core agent. The image build follows the container
workflows in `backstage-aws-sam-ecs-template`. The Slack front end comes from
`engineering-agents`, features 006 (Slack app deployment) and 007 (Slack agent messaging).

The session engine generalizes `engineering-agents` feature 008 (threat modelling session),
whose agent leads one kind of session with a record written in code. Here the record, the
tools and the document are made from each skill's `session.yaml`, and what is common to
leading any session is in one shared guide. Three things feature 008 does are left out
because a session file cannot express them: a rating worked out from a table, a table of
which combinations have been covered, and a diagram drawn from the entries. A project that
needs one adds it in `src/common/common/session/record.py` and `render.py`.

Publishing to GitHub generalizes `engineering-agents` feature 009. There the agent has one
branch and one path in a repository, for one threat model. Here each document has a branch
and a path of its own, made from the skill's `document.filename` and from what the session
is about, so that one agent can publish many documents to one repository.

The Claude harness comes from `agent-franklloydwrite`, an agent generated from the Strands
template and then rebuilt on the Claude Agent SDK.

## Changing the templates

`skeletons/common/tests/unit/` tests the session engine against a skill of its own, in
`skeletons/common/tests/unit/support/skills/`, so that a generated project's tests keep
passing when its owner adds, changes or removes skills. To run the tests, render a template
first: the files hold template syntax. A change to `skeletons/common/`, `slack-app/` or
`github-app/` reaches both harnesses, so run the tests of both.

## Not included

An API front end, reference knowledge, multi-agent orchestration, and Datadog dashboards or
alarms are not generated.
