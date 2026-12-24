# ${{ values.system_name }} / ${{ values.component_name }}

${{ values.description }}

A conversational AI agent, ${{ values.agent_name }}. It is built with the
[Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python), uses a Claude
model on the Anthropic API, and is hosted on
[Amazon Bedrock AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agents-tools-runtime.html).
Infrastructure is defined with [AWS SAM](https://aws.amazon.com/serverless/sam/) and deployed by
GitHub Actions.

The agent starts with an initial prompt, its persona, and no skills: it holds a
conversation as the persona describes. Give it a skill and it can lead people through a
structured session and give them a written document at the end. The project came with
everything a session needs except its subject: the session record, stages, hints, the
facilitator's notes, the written document, conversation memory and delivery.

The [project handbook](docs/handbook/00-index.md) covers features, configuration, architecture,
CI/CD, observability and common tasks. It is also in the component's **Docs** tab in Backstage.

## New Project Getting Started

This repository was generated from a template. Before the first deployment succeeds, complete
the [deployment prerequisites](docs/handbook/03-configuration.md#deployment-prerequisites):
{%- if values.claude_credential == 'oauth_token' %}

1. The `CLAUDE_CODE_OAUTH_TOKEN` secret is available to this repository: the token the agent
   calls its model with, which uses your Claude subscription.
{%- else %}

1. The `ANTHROPIC_API_KEY` secret is available to this repository: the key the agent calls
   its model with.
{%- endif %}
2. CloudWatch Transaction Search is enabled in the deployment account and region (for traces).
3. The `AWS_ECR_REPO` secret is available to this repository.

Then make the agent your own. Your work is the subject and the conversation:

- **Who the agent is and what it does**: edit [`src/agent/persona.md`](src/agent/persona.md).
  It is the agent's whole prompt until you add a skill.
- **What it leads people through**: add a skill under
  [`src/agent/skills/`](src/agent/skills/). A skill is Markdown and one YAML file: what a
  session is about, its stages, what the participants give in each, and the questions to
  ask. [Guided sessions](docs/handbook/10-guided-sessions.md) says how.
- **Checking a skill**: write a fixed session for it in `data/sessions/` and play it
  against the deployed agent.

You should not need to change the code in `src/agent/` to do any of that.

## Run the tests

```bash
pipenv install --dev
pipenv run test-unit
sam validate --lint
```

## Ask the deployed agent

```bash
export AGENT_RUNTIME_ARN=$(aws cloudformation describe-stacks \
  --stack-name ${{ values.component_name | lower }}-main \
  --query "Stacks[0].Outputs[?OutputKey=='AgentRuntimeArn'].OutputValue" --output text)

uv run --with boto3 scripts/invoke.py "What can you do?"
```

Your AWS credentials need `bedrock-agentcore:InvokeAgentRuntime` on the runtime.
