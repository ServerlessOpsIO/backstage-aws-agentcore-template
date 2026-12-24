# Observability

## Logs

The agent's logs are in the CloudWatch log group
`/aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT`. The runtime ID is the stack's
`AgentRuntimeId` output.

The agent writes one JSON record per request:

| Field | Notes |
| --- | --- |
| `requestId` | Correlation identifier. Also returned to the caller. |
| `sessionId` | The caller's `runtimeSessionId`. |
| `kind` | `answer`, `no_reply`, `input_rejection` or `error`. |
| `durationMs` | Time spent inside the agent. |
| `promptChars` | Length only. Prompt and reply text are never logged. |
| `modelId` | Absent for `input_rejection`. |
| `inputTokens`, `outputTokens` | Over every call to the model the request led to. `inputTokens` counts everything the model was sent, cached or not. |
| `cacheReadTokens` | How much of `inputTokens` the provider read from its cache, which is billed at a lower rate. |
| `skill`, `stage` | The skill in use and the stage of the session, when there is one. |
| `toolCalls` | How many tools the model called. Not which, and not with what. |
| `documents` | How many documents were attached to the reply. |
{%- if values.enable_github %}
| `repository`, `repositoryFilesRead` | When a repository was read: its name, and how many files. No path. |
| `publication`, `publicationRepository`, `publicationPullRequest` | When publishing to GitHub was tried: how it ended, the repository's name, and the pull request's number. No path and no title. |
{%- endif %}
| `errorType` | Exception class name, for `error` only. A stack trace follows in a separate log line. |
| `failure`, `modelError`, `apiStatus` | For an `error` of type `ModelFailed`: why the SDK's run ended, the kind of error the model's API gave, and its HTTP status. |
| `transcriptKept` | `false` when part of the conversation could not be written to memory. The reply was still given; the next message begins a new conversation, with the session record carried over. |

Keep prompt and reply text out of the logs when you add fields: whatever reaches a log group
may be forwarded to other systems. The same goes for people's names, what a tool was given
or answered, the paths and content of repository files, and documents.

## Find a request

Take the `requestId` from a reply and search the log group for it. Expect one record with that
ID.

Calls rejected for lack of permission (403) never reach the agent, so they do not appear in
its logs. AWS CloudTrail records them if the account logs AgentCore data events.

## Tell a failure of the model apart

When the model cannot be reached or refuses, `kind` is `error`, `errorType` is
`ModelFailed`, and three more fields say why. The caller sees the same generic error in
every case. The rows below were each produced in the unit tests, against a stand-in for the
API; other values of `modelError` exist.

| `failure` | `modelError` | `apiStatus` | Cause | Fix |
| --- | --- | --- | --- | --- |
{%- if values.claude_credential == 'oauth_token' %}
| `no_oauth_token` | | | The secret holding the token could not be read, or is empty | Check the secret and the execution role's statement for it |
| `api_error` | `authentication_failed` | 401 | The API refused the token: it has expired or was revoked | [Replace the token](07-common-tasks.md#replace-the-token) |
| `api_error` | `rate_limit` | 429 | The subscription's limit was reached, after the SDK's own retries | Wait for the limit to reset |
{%- else %}
| `no_api_key` | | | The secret holding the API key could not be read, or is empty | Check the secret and the execution role's statement for it |
| `api_error` | `authentication_failed` | 401 | The API refused the key | Replace the `ANTHROPIC_API_KEY` secret and deploy |
| `api_error` | `rate_limit` | 429 | The organization's rate limit was reached, after the SDK's own retries | Wait, or raise the limit |
{%- endif %}
| `api_error` | `server_error` | 5xx | The API was overloaded or failed, after the SDK's own retries | Try again later |
| `api_error` | `unknown` | 400 | The API called the request invalid | Check `ModelId` and `ReasoningEffort` |
| `max_turns` | | | The model kept calling tools past the limit in `main.py` | Read the conversation: the model is going round in circles |

The SDK's program retries some failures itself before it reports one, so a failing request
can take much longer than a successful one.

What that program writes to its error output is dropped, because nothing guarantees it
holds no text of the conversation. Set `LogLevel` to `DEBUG` to log it, as lines starting
`sdk:`, when the program will not start or stops. Do that only where the conversations may
be logged.

## Traces

The container runs the agent under `opentelemetry-instrument` from the AWS OpenTelemetry
distribution. Traces are delivered to AWS X-Ray once CloudWatch Transaction Search is
enabled in the account and region (see
[deployment prerequisites](03-configuration.md#deployment-prerequisites)).

A trace covers the request and the calls the agent's own process makes to AWS: AgentCore
Memory, Secrets Manager. **It does not cover the calls to the model or the tool calls.**
Those are made by the SDK's program, which is a separate process that the instrumentation
does not reach. The request's log record gives the number of tool calls and the tokens
used; nothing gives the time each call to the model took.

The SDK's program can send its own OpenTelemetry data, including a span for each call to
the model, when `CLAUDE_CODE_ENABLE_TELEMETRY` and the standard `OTEL_` exporter settings
are given to it. It is not set up here: that program cannot sign requests for the AWS
endpoint the agent's own traces go to, so it needs a collector to send to. If you add one,
leave `OTEL_LOG_USER_PROMPTS` and `OTEL_LOG_TOOL_DETAILS` unset: with them the program puts
what people write on its telemetry.

### What people write is kept out of traces

Nothing in the agent's process puts the conversation on a span: no instrumented library
there sees it. That has not been checked against a deployed agent. To check: send the
agent a message containing an unusual word, open that request's trace, and confirm the
word is nowhere in it. Do it once for this agent, and again after adding a library or
turning on the SDK's telemetry.

## Metrics

AgentCore Runtime publishes invocation, error, throttle and latency metrics for the runtime to
Amazon CloudWatch.

## Dashboards and alerts

None are created with this project. Build them from the log records and metrics above, and
select this agent's data with its tags: `org:component`, `org:branch` and `org:stackName`.
