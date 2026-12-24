# Architecture

## AWS resources

| Resource | Type | Purpose |
| --- | --- | --- |
| `AgentRuntime` | `AWS::BedrockAgentCore::Runtime` | Runs the agent's container image. HTTP protocol, public network mode, IAM authorization. |
| `AgentExecutionRole` | `AWS::IAM::Role` | What the agent may do: write its logs, traces and metrics, pull its image, use its memory and read its secrets. |
| `AgentMemory` | `AWS::BedrockAgentCore::Memory` | Keeps each conversation as the SDK holds it, and its session record, so the agent can continue a session. |
{%- if values.claude_credential == 'oauth_token' %}
| `ClaudeCodeOauthTokenStore` | `AWS::SecretsManager::Secret` | The Claude Code OAuth token, readable only by the agent. |
{%- else %}
| `AnthropicApiKeyStore` | `AWS::SecretsManager::Secret` | The Anthropic API key, readable only by the agent. |
{%- endif %}
{%- if values.enable_github %}
| `GitHubAppKeyStore` | `AWS::SecretsManager::Secret` | The private key of the agent's GitHub App, readable only by the agent. Exists only once publishing is set up. |
{%- endif %}

The model is not an AWS resource. The agent calls the Anthropic API over the internet, which
the runtime's public network mode allows.
{%- if values.enable_slack_app %}

The stack deployed from `main` also has the Slack receiving service, once the Slack app's
secrets exist. A branch stack does not.

| Resource | Type | Purpose |
| --- | --- | --- |
| `RestApi` | `AWS::Serverless::Api` | The public address Slack sends events to, defined in `openapi.yaml`. Throttled; access log only. |
| `SiteCertificate` | `AWS::CertificateManager::Certificate` | Certificate for the hostname, validated through the hosted zone. |
| `SlackSigningSecretStore`, `SlackBotTokenStore` | `AWS::SecretsManager::Secret` | The two Slack secrets, filled at deployment from GitHub secrets. Each is readable only by the functions that use it. |
| `ReceiveSlackEventFunction` | `AWS::Serverless::Function` | Checks Slack's signature, answers Slack, queues the message. |
| `SlackMessageQueue` | `AWS::SQS::Queue` (FIFO) | Messages waiting to be answered, one group per Slack thread. |
| `AnswerSlackMessageFunction` | `AWS::Serverless::Function` | Asks the agent and posts the reply in the thread. |
| `SlackHeldBackQueue` | `AWS::SQS::Queue` (FIFO) | Messages the worker did not finish. |
| `CleanUpSlackMessageFunction` | `AWS::Serverless::Function` | Posts the apology if one is owed and removes the eyes reaction. |
| Three log groups | `AWS::Logs::LogGroup` | One per function, kept 30 days. The API's access log is kept 7. |

How a message travels through these is in [Slack messaging](09-slack-messaging.md).
{%- endif %}

The image repository is not in the template. The workflows create it in the CI/CD account as
`<owner>/<repository>` and apply `.github/workflows/ecr-policy.json`, which lets principals in
the AWS organization pull from it.

Sessions end after 5 idle minutes and live for at most 30 (`LifecycleConfiguration`). Raise
both for agents that run long tasks.

## Repository layout

```text
src/agent/            # The code that ships in the image
├── persona.md        # Who the agent is and the rules that always hold. Yours to write.
├── skills/           # One folder for each kind of session. Yours to write.
├── .claude-plugin/   # Makes the skills folder a plugin, which is how the SDK finds skills
├── main.py           # Entry point: input checks, one request through the SDK, logging, errors
├── prompt.py         # Builds what the model is told: the system prompt, and the record
├── harness.py        # Hands the tools to the SDK, and says which may be called
├── harness.md        # How the record, a skill and the tools reach the model, for the model
├── loader.py         # Checks the skills and reads their session files when the agent starts
├── memory.py         # Keeps the agent's state and the SDK's conversation in AgentCore Memory
{%- if values.enable_github %}
├── repositories.py   # Reading repositories: gives the agent the two reading tools
├── repositories.md   # How to read a repository, for the model
├── publishing.py     # Publishing to GitHub: its tools, and what the model is told
├── publishing.md     # How to offer and carry out a publication
├── publish.py        # The branch, the path and the words of a pull request
{%- endif %}
{%- if values.read_code %}
├── workspace.py      # Reading code: opens a repository, and decides what Read, Glob and Grep may reach
├── workspace.md      # How to read code, for the model
{%- endif %}
└── Dockerfile        # arm64 image, non-root user, port 8080
src/common/common/    # Code the agent shares{% if values.enable_slack_app %} with the Slack functions{% endif %}. Copied into the image.
├── session/          # The session engine. A new kind of session needs no change here.
│   ├── guide.md      # How any session is led: stages, hints, notes, quiet, finishing
│   ├── schema.py     # Reads a skill's session.yaml
│   ├── record.py     # The session record and the rules code keeps
│   ├── tools.py      # The tools the model calls, some made from session.yaml, and which are on offer
│   ├── summary.py    # The record as text for the model
│   └── render.py     # The written document and the facilitator's notes
{%- if values.enable_slack_app %}
├── slack/, model/, util/  # What the Slack functions use, packaged with each
{%- endif %}
{%- if values.enable_github %}
├── github/           # All of the agent's GitHub code
│   ├── public.py     # Reads GitHub with no credential
│   ├── reading.py    # The tools that read public repositories of one organisation
│   ├── app.py        # Acts on GitHub as the agent's own app
│   {% if values.read_code %}├{% else %}└{% endif %}── pulls.py      # The steps of opening a pull request
{%- if values.read_code %}
│   └── checkout.py   # Copies a public repository's files into a folder
{%- endif %}
{%- endif %}
data/sessions/        # Fixed sessions to play against the deployed agent. You add them.
{%- if values.enable_slack_app %}
src/handlers/         # The Lambda functions of the Slack receiving service
├── ReceiveSlackEvent/    # function.py and the requirements.txt packaged with it
├── AnswerSlackMessage/
└── CleanUpSlackMessage/
data/handlers/        # Sample events and schemas for the functions
openapi.yaml          # The one route of the public address
apps/slack/           # The Slack app's definition
scripts/slack_app/    # The program that applies the definition to Slack
Pipfile               # Dependencies: the agent's in [packages]; test tools and what the
                      # functions import in [dev-packages]
{%- else %}
Pipfile               # Dependencies: runtime in [packages], test tools in [dev-packages]
{%- endif %}
{%- if values.enable_github %}
apps/github/manifest.json  # The agent's GitHub App: its name and its three permissions
scripts/github_app_setup.py  # Creates the app and stores its client ID and key
{%- endif %}
Pipfile.lock          # Exact versions that CI and the image install
.dockerignore         # Limits the Docker build context to the Pipfile and src/agent/
tests/unit/           # Unit tests; never packaged
scripts/invoke.py     # Send a deployed agent one message
scripts/play_session.py  # Play a fixed session against a deployed agent and check it
template.yaml         # Runtime, execution role, memory, the {% if values.claude_credential == 'oauth_token' %}token's{% else %}API key's{% endif %} secret{% if values.enable_slack_app %}; the Slack receiving service{% endif %}
cfn-parameters.json   # Deployment parameters
cfn-tags.json         # Resource tags
.github/workflows/    # Branch and main workflows, image repository policy
```

## Request flow

1. A caller invokes the runtime with IAM credentials. Callers without
   `bedrock-agentcore:InvokeAgentRuntime` on the runtime are rejected by the service before the
   agent runs.
2. `main.py` reads the request ID and session ID, trims the prompt and applies the empty and
   length checks. A failed check returns an `input_rejection` without calling the model.
3. It reads the agent's state, which holds the session record, from AgentCore Memory, and
   starts the SDK's program for this request. The SDK asks `memory.py` for the conversation
   so far and carries it on.
4. The SDK's program calls the model on the Anthropic API, and calls back into the agent
   for its tools and for three hooks. The session engine describes each tool without
   naming a framework and says which are on offer; `harness.py` hands them to the SDK. The
   hooks are in `main.py`:
   - with the person's message, a hook gives the model the session record and the current
     stage's guidance;
   - before a tool runs, a hook refuses it when it is not on offer for the record as it
     stands;
   - after a tool has run, a hook gives the model the record again if the tool changed it.
     A tool call that changes the stage changes what is on offer for the very next call.
5. The SDK hands each part of the conversation to `memory.py` as it goes, tool calls and
   their results included. When the model has replied, the state is saved. A conversation
   that grows too long for the model is shortened by the SDK.
6. It writes one log record and returns the reply, with any documents the tools attached.
7. Any failure returns HTTP 500 with a generic message. Details go to the log. The state
   is not saved, so what the message had led the agent to record is undone, and what the
   message left in the conversation is deleted when the conversation is next read.

### What the SDK adds that the agent does not write

The SDK's program is Claude Code. The agent turns off everything of it that works on a
machine, but two things of its own still reach the model on every request:

- one sentence before the agent's system prompt, saying the model is an agent built on the
  Claude Agent SDK;
- a short note of the environment: the folder the program runs in, the platform, the
  model's name and today's date.

Skills are also listed by the program, in its own words, from each skill's `name` and
`description`.

## Invoke interface

Operation: `InvokeAgentRuntime`, signed with IAM (SigV4), on the stack's `AgentRuntimeArn`
output. `runtimeSessionId` must be 33 to 256 characters.

Request body:

```json
{ "prompt": "What can you do?", "speakerName": "Ana Souza" }
```

| Field | Type | Required | Rules |
| --- | --- | --- | --- |
| `prompt` | string | yes | Trimmed. Must not be empty. At most `MaxPromptChars` characters. |
| `actorId` | string | no | Separates conversations in memory; `default` when absent. Everyone in one conversation must send the same value, or each gets a conversation of their own. |
| `speakerName` | string | no | Who wrote the message. It is cleaned and given to the model, and the person becomes a participant of the session. `Someone` when absent. |
| `conversationType` | string | no | `direct_message` (the default) or `channel_thread`. Only in a channel thread may the agent stay quiet. |
| `addressed` | boolean | no | Whether the message was put to the agent. `false` allows it to stay quiet during a session in a channel thread. |
| `messageId` | string | no | The same on a second attempt at one message, so that what the message leads to is recorded once. |
| `threadEndsAt` | string | no | For a channel thread: when it stops being answered, as an ISO 8601 time. The agent says it in the opening and warns when a day is left. |

Response body:

```json
{ "kind": "answer", "text": "...", "requestId": "0f6c1a52-...",
  "documents": [{ "filename": "review-login-service.md", "title": "Review: Login service", "markdown": "..." }] }
```

`documents` is present only when the reply carries some.

| Situation | HTTP | `kind` |
| --- | --- | --- |
| The agent replied | 200 | `answer` |
| The agent judged that the message needed nothing from it | 200 | `no_reply` |
| Empty, missing or over-length prompt | 200 | `input_rejection` |
| The agent could not reply | 500 | `error` |
| Body is not valid JSON | 400 | n/a, returned by the runtime SDK |
| Caller lacks permission | 403 | n/a, `AccessDeniedException` from the service |

The reply is one JSON document, not a stream.
