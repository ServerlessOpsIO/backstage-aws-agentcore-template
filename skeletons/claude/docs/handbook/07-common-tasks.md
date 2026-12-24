# Common tasks

## Validate and deploy changes

```bash
pipenv install --dev
pipenv run test-unit
sam validate --lint
```

Push the branch. The `Branches` workflow tests, builds and deploys a stack for it. Merge to
`main` to deploy the `main` stack.

## Run the agent locally

{% if values.claude_credential == 'oauth_token' %}Needs a Claude Code OAuth token in `CLAUDE_CODE_OAUTH_TOKEN`, and no `ANTHROPIC_API_KEY`,
which the SDK's program would use first.{% else %}Needs an Anthropic API key in `ANTHROPIC_API_KEY`.{% endif %} Without `MEMORY_ID` the agent keeps
nothing between requests, so each message begins a new conversation.

```bash
cd src/agent
MODEL_ID=${{ values.model_id }} pipenv run python main.py
```

In another terminal:

```bash
curl -s localhost:8080/ping
curl -s -X POST localhost:8080/invocations \
  -H 'Content-Type: application/json' \
  -d '{"prompt": "What can you do?"}'
```

## Ask the deployed agent

```bash
export AGENT_RUNTIME_ARN=$(aws cloudformation describe-stacks \
  --stack-name <repository>-<branch slug> \
  --query "Stacks[0].Outputs[?OutputKey=='AgentRuntimeArn'].OutputValue" --output text)

uv run --with boto3 scripts/invoke.py "What can you do?"
```

To hold a conversation, send every message with the same `--session-id` and a `--speaker`.
Documents in a reply are saved to the current folder.

```bash
SESSION=$(uuidgen)-$(uuidgen)
uv run --with boto3 scripts/invoke.py --session-id $SESSION --speaker "Ana Souza" "What can you help us with?"
```

## Change who the agent is and what it does

Edit `src/agent/persona.md`. It is the agent's initial prompt: who it is, what it does, how
it speaks and the rules that always hold. While the agent has no skills it is the whole of
what the model is told. Add a test to `tests/unit/test_prompt.py` for each rule it must keep.

## Give the agent a skill

A skill has the agent lead people through a structured session and give them a written
document. The project starts with none. Add one as a folder under `src/agent/skills/`;
[Guided sessions](10-guided-sessions.md#writing-a-skill) says how. How any session is led
is in `src/common/common/session/guide.md`.

## Play a fixed session

Once the agent has a skill and you have written a fixed session for it:

```bash
export AGENT_RUNTIME_ARN=<as above>
pipenv run play-session
```

See [Guided sessions](10-guided-sessions.md#playing-a-fixed-session).

## Change the model

Set `ModelId` in `cfn-parameters.json` and deploy. It must be the name of a Claude model on
the Anthropic API, which starts with `claude-`. Confirm the {% if values.claude_credential == 'oauth_token' %}token's subscription{% else %}API key's organization{% endif %} may use
the model first.

The rest of the name is not checked. A mistyped value that still starts with `claude-`
deploys and then fails at the first request.

A model of another provider, or a Claude model on Amazon Bedrock, is not a change of this
parameter: the agent's loop is the Claude Agent SDK's, and the template grants no
permission for a model on AWS.
{%- if values.claude_credential == 'oauth_token' %}

## Replace the token

A token lasts a year and does not renew itself. When it has expired or been revoked, every
request fails and the log shows `modelError` as `authentication_failed`.

1. Create a new token, signed in to the subscription the agent should use:

   ```bash
   claude setup-token
   ```

2. Store it as the repository's secret. The command asks for the value, so the token is
   not kept in the shell's history:

   ```bash
   gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo ${{ values.github_org }}/${{ values.component_name }}
   ```

3. Deploy: run the `Main` workflow again, or merge a change to `main`. The deployment puts
   the new token in the stack's secret, and the agent reads it at its next request after a
   refusal, or when a new runtime session starts.

A branch stack has a secret of its own, filled when the branch is deployed. Deploy each
branch that is still in use.
{%- endif %}

## Change how much the model reasons

Set `ReasoningEffort` in `cfn-parameters.json` and deploy. The values are `default`,
`low`, `medium`, `high`, `xhigh` and `max`. `default` leaves the choice to the model.
Reasoning is billed as output, so lower levels cost less and answer sooner.

## Give the agent a tool

A tool that records what participants give in a session needs no code: name the kind of
entry in the skill's `session.yaml` and the tool is made from it. See
[Guided sessions](10-guided-sessions.md#the-session-file).

For any other tool, write a function that returns a sentence for the model, with type hints
and a docstring, and add it to `OWN_TOOLS` in `src/agent/main.py` under the name the model
should call it by. The docstring describes the tool; after a line `Args:`, one line for each
argument, as `name: what it is`, describes the arguments. An argument is text, a number, a
true-or-false, a list or an object, by its type hint, and may be left out by the model when
it has a default. The function may be `def`, not `async def`: it is run on a thread, one
tool at a time. It is offered on every call to the model, in and out of a session. The
model sees it as `mcp__session__<name>`. Say when to use it in the skill or in
`src/common/common/session/guide.md`. If the tool calls an AWS
service, add a statement to `AgentExecutionRole` in `template.yaml` scoped to the resources
it uses. What a tool is given and what it answers must not be logged.

## Grant a caller access

Give the caller's role `bedrock-agentcore:InvokeAgentRuntime` on the stack's `AgentRuntimeArn`
output.

## Change the SDK's version

The Claude Agent SDK is pinned in the `Pipfile`, and each version brings one version of the
Claude Code program. What that program sends to the model besides the agent's own words
can change between versions, so run the unit tests after changing it: they run the real
program, and `tests/unit/test_main.py` checks what the model is sent.

## Add a dependency

Add it, pinned, to `[packages]` in the `Pipfile`. Use `[dev-packages]` for tools that are not
needed in the image. Then run `pipenv lock` and commit `Pipfile.lock` with the `Pipfile`.

## Continue or separate conversations

Requests that share a `runtimeSessionId` and `actorId` continue one conversation, and with it
one session. Send a new session ID to start a new one. The conversation and the session
record expire after `MemoryEventExpiryDays`, each event that many days after it was
written: a conversation that is still in use after that long loses its oldest part first.
