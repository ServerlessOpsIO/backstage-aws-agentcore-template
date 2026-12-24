# Features

## The agent

- A Python ${{ values.python_version }} program in `src/agent/` using the Claude Agent SDK. The SDK runs the Claude
  Code program that comes with it, which holds the conversation with the model and calls
  the agent's tools. The model is given none of that program's own tools for working on a
  machine: no shell, no files, no web.
- A persona in `src/agent/persona.md`: who ${{ values.agent_name }} is, how it speaks, and three rules that
  hold in every conversation. Its name and role were set from the Backstage form.
- Skills in `src/agent/skills/`, in the published Agent Skills format, which the SDK lists
  for the model and hands over when the model takes one up. A skill says what one kind of
  session is about. The project starts with none: until one is added, the persona is the
  agent's whole prompt.
- A Claude model on the Anthropic API, chosen by the `ModelId` deployment parameter. It is
  set to `${{ values.model_id }}` in `cfn-parameters.json`. The agent calls the API with a {% if values.claude_credential == 'oauth_token' %}Claude
  Code OAuth token, which uses one person's Claude subscription in place of an API key. It is{% else %}key{% endif %}
  kept in AWS Secrets Manager. Requests leave AWS for Anthropic.
- A reasoning effort setting, `ReasoningEffort`, for how much the model reasons before it
  answers. It is set to `${{ values.reasoning_effort }}`; `default` leaves the choice to the model.
- Input checks before the model is called: empty prompts and prompts over `MaxPromptChars`
  (4,000 characters by default) are rejected without spending tokens.
- A generic error reply. Failure details go to the log and never to the caller.
- Conversation memory in AgentCore Memory. Requests that share a session ID continue one
  conversation; the conversation as the SDK holds it and the session record are kept for
  `MemoryEventExpiryDays` (${{ values.memory_expiry_days }} days by default). The SDK shortens a conversation that grows
  too long for the model.

## Guided sessions

These apply once the agent has a skill.

${{ values.agent_name }} leads people through a session of one of its skills, stage by stage, and gives them
a written document at the end. The participants do the work; the agent asks, explains and
records. See [Guided sessions](10-guided-sessions.md).

- A skill declares its stages, what is recorded in each, and its document in one YAML
  file. The tools the model is offered, the session record and the document are made from
  it. A new kind of session needs no new code.
- The session is kept as a record in the agent's state, not left to the model's memory of
  the conversation. The model changes it only through tools, and code keeps the rules that
  can be counted.
- The model is given the record with every message and again after each tool call that
  changes it, and a call to a tool that is not on offer for the record as it stands is
  refused before it runs.
- Hints, at most one for each entry in each stage, and facilitator's notes that are posted
  only when the session ends.
- The written document and the notes are laid out by code from the record, as Markdown
  files. The model writes neither.
- In a conversation with several people the agent may stay quiet when they talk among
  themselves.
- A command plays a fixed session against the deployed agent and checks the result.
{%- if values.read_code %}

## Reading code

- The agent can read and search the code of public repositories of the `${{ values.github_org }}`
  organisation, once a person has named one. It works on a copy of the repository's files
  and cannot change a file or run a command. See [Reading code](12-reading-code.md).
{%- endif %}
{%- if values.enable_github %}

## GitHub

{% if not values.read_code -%}
- The agent can read files from public repositories of the `${{ values.github_org }}` organisation, once
  a person has named one, to check what it is told.
{% endif -%}
- When a session finishes, the agent offers to open a pull request that adds the
  session's document to a repository of the `${{ values.github_org }}` organisation.
- It acts as a GitHub App of its own. It only opens pull requests and adds to its own. It
  never writes to a default branch and never merges, closes or deletes.
- It writes nothing until a person agrees, and warns first when the repository is public.
- Publishing is off until the app is created and installed. See [GitHub](11-github.md).
{%- endif %}

## Hosting

- An Amazon Bedrock AgentCore Runtime, which runs the agent as a Linux arm64 container image
  and costs nothing while idle.
- Callers authenticate with IAM. There is no public, unauthenticated endpoint.
- An IAM execution role scoped to the agent's log groups, image repository, memory and
  secrets.

## Delivery

- Unit tests that play the model with a scripted stand-in for the Anthropic API, so they
  call nothing outside the machine but run the SDK's own loop.
- GitHub Actions workflows that test the agent, build and push its image, and deploy the stack.
  Every deploying branch gets its own stack and its own runtime.
{%- if values.enable_slack_app %}

## The Slack app

- A Slack app for the agent, named ${{ values.slack_app_name }}. Its definition is `apps/slack/manifest.yaml`.
- A workflow that checks the definition on branches, applies it to Slack when it changes on
  `main`, reapplies it once a day, and creates the app only when started by hand.
- The app's ID, signing secret, client ID, client secret and bot token stored as GitHub
  values.
- **The agent answers in Slack.** A mention in a channel gets the agent's reply in a thread,
  and a direct message gets it in the direct message. See
  [Slack messaging](09-slack-messaging.md).

## The Slack receiving service

- A public address on API Gateway that accepts a request only when Slack's signature proves
  Slack sent it.
- Three Lambda functions in `src/handlers/`: one receives and queues, one asks the agent and
  posts the reply, one cleans up after a message that was not finished.
- Two SQS queues. No database: which threads ${{ values.slack_app_name }} takes part in is read from Slack.
- One Slack thread is one agent session, shared by everyone in the thread. A direct message
  is one continuous session, answered without threads. A thread's earlier messages are given
  to the agent the first time ${{ values.slack_app_name }} answers in it.
- Only full members of the workspace are answered.
- What people write is never logged, and waits in a queue for at most an hour.
- Present only in the stack deployed from `main`, once the Slack app's secrets exist.
{%- endif %}

## Observability

- One structured JSON log record per request, with a correlation ID, outcome, duration and
  token usage. Prompt and reply text are not logged, nor are people's names or documents.
- OpenTelemetry traces through the AWS distribution, delivered to AWS X-Ray. They cover the
  request and the agent's calls to AWS, not the calls to the model.

## Not included

These are left for the project to add when it needs them: {% if values.enable_slack_app %}a chat front end other than Slack{% else %}a chat or API front end{% endif %}, reference
knowledge, gateways, multi-agent orchestration, and dashboards or alerts.
