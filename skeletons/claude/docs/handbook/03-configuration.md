# Configuration

## Deployment prerequisites

Do these once before the first deployment.
{%- if values.claude_credential == 'oauth_token' %}

1. **A Claude Code OAuth token.** The `CLAUDE_CODE_OAUTH_TOKEN` secret must be available to
   this repository. Create the token with `claude setup-token`, signed in to a Claude
   subscription that may use the configured model. The deployment puts it in AWS Secrets
   Manager, and the agent reads it from there. Three things follow from using a
   subscription in place of an API key:
   - The agent's use counts against that person's plan limits, together with their own use
     of Claude Code. When the limit is reached, both wait.
   - The token lasts a year and does not renew itself. See
     [Replace the token](07-common-tasks.md#replace-the-token).
   - Anthropic's terms do not allow offering a subscription's sign-in or limits to other
     people through an agent built with the Agent SDK. This agent is for the token's owner
     to use. For an agent other people use, call the model with an API key. See
     [Anthropic's page on authentication and credential use](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use).
{%- else %}

1. **An Anthropic API key.** The `ANTHROPIC_API_KEY` secret must be available to this
   repository. It holds a key of an Anthropic organization that may use the configured
   model. The deployment puts it in AWS Secrets Manager, and the agent reads it from there.
{%- endif %}
2. **Data leaving AWS.** The agent sends each conversation to the Anthropic API over the
   internet, not to a model inside the AWS account. The AWS organization's region
   restrictions do not apply to that call. Confirm that this is acceptable for what people
   will tell the agent, and under which terms the {% if values.claude_credential == 'oauth_token' %}token's subscription{% else %}key's organization{% endif %} keeps data.
3. **Transaction Search.** Enable CloudWatch Transaction Search in the deployment account and
   region. Without it the agent's traces are not delivered. This is an account-level setting,
   so it is not in the template.
4. **Image registry secret.** The `AWS_ECR_REPO` secret must be available to this repository.
   It holds the CI/CD account's registry host, for example
   `123456789012.dkr.ecr.us-east-1.amazonaws.com`.
{%- if values.enable_slack_app %}
5. **The hosted zone.** The Parameter Store parameter `/org/dns/ZoneId` must hold the ID of
   the Route 53 hosted zone that `${{ values.slack_hostname }}` belongs to, in the deployment account.
6. **Slack secrets.** The GitHub secrets `SLACK_SIGNING_SECRET` and `SLACK_BOT_TOKEN` must
   exist before the Slack receiving service is deployed. The Slack app's setup stores both;
   see [The Slack app](08-slack-app.md#first-time-setup). Without them `Main` deploys the
   agent alone.
{%- endif %}

The `AWS_CICD_ACCOUNT_ID` secret is expected from the organization, and `DEPLOYMENT_ACCOUNT_ID`
was set on this repository when it was created.

## Deployment parameters

`cfn-parameters.json` supplies the template's parameters. The deploy action resolves the
`$env.` and `$secrets.` references when it runs.

| Parameter | Value | Purpose |
| --- | --- | --- |
| `Domain`, `System` | Fixed at creation | Organization identity |
| `Component` | Repository name slug | Start of the runtime name |
| `CodeBranch` | Branch slug | Rest of the runtime name |
| `ContainerRepo` | `AWS_ECR_REPO` secret | Registry host of the agent image |
| `ContainerOrg` | Repository owner slug | First part of the image repository name |
| `ContainerImage` | Repository name slug | Second part of the image repository name |
| `ContainerTag` | Commit SHA | Image tag to run |
| `ModelId` | `${{ values.model_id }}` | The Claude model the agent uses, by its name on the Anthropic API |
{%- if values.claude_credential == 'oauth_token' %}
| `ClaudeCodeOauthToken` | `CLAUDE_CODE_OAUTH_TOKEN` secret | The token the agent calls the Anthropic API with |
{%- else %}
| `AnthropicApiKey` | `ANTHROPIC_API_KEY` secret | The key the agent calls the Anthropic API with |
{%- endif %}
| `ReasoningEffort` | `${{ values.reasoning_effort }}` | How much the model reasons before answering |
{%- if values.enable_slack_app %}
| `MaxPromptChars` | `16000` | Longest prompt the agent accepts. Raised from the default so a Slack thread's earlier messages fit. It applies to every caller of the agent. |
| `Hostname` | `${{ values.slack_hostname }}` | Hostname Slack sends events to |
| `DnsZoneId` | `/org/dns/ZoneId` | Name of the Parameter Store parameter holding the hosted zone's ID |
| `SlackSigningSecret` | `SLACK_SIGNING_SECRET` secret | The Slack signing secret. Hidden; kept in Secrets Manager by the stack. |
| `SlackBotToken` | `SLACK_BOT_TOKEN` secret | The Slack bot token. Hidden; kept in Secrets Manager by the stack. |
{%- endif %}

These parameters have defaults in `template.yaml`. Add them to `cfn-parameters.json` to
override one:

| Parameter | Default | Purpose |
| --- | --- | --- |
| `MaxPromptChars` | `4000` | Longest prompt accepted |
| `LogLevel` | `INFO` | Agent log level |
| `MemoryEventExpiryDays` | `${{ values.memory_expiry_days }}` | Days a conversation's messages and its session record are kept, and so how long a session can be picked up again.{% if values.enable_slack_app %} Also how old a Slack thread may be before ${{ values.slack_app_name }} asks for a new one, and so how long a session in a thread has to finish.{% endif %} |
{%- if values.enable_github %}
| `GitHubOrg` | `${{ values.github_org }}` | The GitHub organisation whose public repositories the agent may read. It reads no other. Set it to an empty string and the agent reads none. |
| `GitHubAppClientId` | from the variable `X_GITHUB_APP_CLIENT_ID` | The client ID of the agent's GitHub App. Empty turns publishing off. |
| `GitHubAppPrivateKey` | from the secret `X_GITHUB_APP_PRIVATE_KEY_B64` | The app's private key, base64 on one line. Empty turns publishing off. See [GitHub](11-github.md). |
{%- endif %}

`ModelId` has no default in `template.yaml`, so it must be set in `cfn-parameters.json`. It
must be the name of a Claude model on the Anthropic API, which starts with `claude-`, such
as `claude-opus-5-6`. The rest of the name is not checked, so a mistyped value deploys and
then fails at the first request.
{%- if values.claude_credential == 'oauth_token' %}

No IAM permission is about the model: whether the agent may use it is decided by the
token's subscription. `ClaudeCodeOauthToken` must not be empty, and a deployment without
the secret is refused. The token is kept in a Secrets Manager secret of the stack, which
only the agent's execution role is allowed to read. To replace the token, change the GitHub
secret and deploy again. The agent reads it once in the life of a runtime session, and
again after the API refuses it.
{%- else %}

No IAM permission is about the model: whether the agent may use it is decided by the API
key. `AnthropicApiKey` must not be empty, and a deployment without the secret is refused.
The key is kept in a Secrets Manager secret of the stack, which only the agent's execution
role is allowed to read. To replace the key, change the GitHub secret and deploy again.
The agent reads it once in the life of a runtime session, and again after the API refuses
it.
{%- endif %}

`ReasoningEffort` is one of `default`, `low`, `medium`, `high`, `xhigh` and `max`.
`default` sends nothing and leaves the choice to the SDK and the model. Reasoning is billed
as output, so a lower level costs less and answers sooner. A level the configured model
does not accept makes requests fail until it is corrected.

## Environment variables

The runtime passes these to the agent: `MODEL_ID`, {% if values.claude_credential == 'oauth_token' %}`CLAUDE_CODE_OAUTH_TOKEN_SECRET_ARN`{% else %}`ANTHROPIC_API_KEY_SECRET_ARN`{% endif %},
`REASONING_EFFORT`, `MAX_PROMPT_CHARS`, `LOG_LEVEL`{% if values.enable_github %}, `MEMORY_ID` and `GITHUB_ORG`{% else %} and `MEMORY_ID`{% endif %}.
Add more under `EnvironmentVariables` in `template.yaml`.

`MODEL_ID` is required. The agent has no fallback model and does not start without it.
`REASONING_EFFORT` is optional; without it the model uses its own default.
{%- if values.claude_credential == 'oauth_token' %}
`CLAUDE_CODE_OAUTH_TOKEN_SECRET_ARN` names the secret that holds the token. Where it is set,
the agent uses the token and no API key. Where it is not set, as on your own machine, the
SDK's program uses what it finds in the environment: `ANTHROPIC_API_KEY` if there is one,
and `CLAUDE_CODE_OAUTH_TOKEN` otherwise.
{%- else %}
`ANTHROPIC_API_KEY_SECRET_ARN` names the secret that holds the API key. Where it is not
set, as on your own machine, the agent uses the key in `ANTHROPIC_API_KEY`.
{%- endif %}

The SDK's program is started with the agent's environment. Variables whose names start
with `CLAUDE_` or `ANTHROPIC_` are settings of that program, so add one only on purpose.

{%- if values.enable_slack_app %}

Do not put secrets in environment variables. Keep them as GitHub secrets, pass them to the
template as `NoEcho` parameters, store them in AWS Secrets Manager from there, and grant
only the role that needs one permission to read it. The Slack secrets below are the example
to follow.

## Slack secrets in AWS

The Slack receiving service reads two secrets when it runs. Both come from GitHub secrets
at deployment; nothing is created by hand in AWS.

| Secret in the stack | From the GitHub secret | Read by | Used for |
| --- | --- | --- | --- |
| `SlackSigningSecretStore` | `SLACK_SIGNING_SECRET` | `ReceiveSlackEvent` | Checking that a request came from Slack |
| `SlackBotTokenStore` | `SLACK_BOT_TOKEN` | `AnswerSlackMessage`, `CleanUpSlackMessage` | Every call to Slack |

To replace one, change the GitHub secret and run **Main** again. See
[Replacing a secret](09-slack-messaging.md#replacing-a-secret).
{%- else %}

Do not put secrets in environment variables or parameters. Store them in AWS Secrets Manager
and grant the execution role permission to read them.
{%- endif %}
{%- if values.enable_slack_app %}

## Slack app values

The `Slack app` workflow uses these repository-level GitHub values. None of them is in
`cfn-parameters.json` except the signing secret and the bot token, which the deployment
passes to the stack as described above. How each is created is in
[The Slack app](08-slack-app.md#first-time-setup).

| Name | Kind | Written by | Read by |
| --- | --- | --- | --- |
| `SLACK_SERVICE_TOKEN` | Secret | You | The `Slack app` workflow |
| `SLACK_GHA_STORE_TOKEN` | Secret | You | The `create` job of the `Slack app` workflow |
| `SLACK_APP_ID` | Variable | The creation run | The `Slack app` workflow |
| `SLACK_SIGNING_SECRET` | Secret | The creation run | The **Main** deployment, for the receiving service |
| `SLACK_CLIENT_ID` | Secret | The creation run | Nothing yet |
| `SLACK_CLIENT_SECRET` | Secret | The creation run | Nothing yet |
| `SLACK_BOT_TOKEN` | Secret | You, after installing the app | The `Slack app` workflow; the **Main** deployment, for the receiving service |

GitHub is the one place these are kept by hand. Only the `Slack app` workflow calls Slack's
app definition service.
{%- endif %}

## Tags

`cfn-tags.json` sets `org:domain`, `org:system` and `org:component` on the stack's resources.
The deploy action adds `org:repo`, `org:branch` and `org:stackName`.
