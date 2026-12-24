# Project handbook

This handbook describes the agent generated for **${{ values.component_name }}**. Keep it
current as the agent, its infrastructure and its workflows change.

- [Features](01-features.md): what the generated project contains.
- [Creating a component](02-creating-a-component.md): the Backstage form and what it produces.
- [Configuration](03-configuration.md): deployment parameters, tags, secrets and prerequisites.
- [Architecture](04-architecture.md): AWS resources, the request flow and the invoke interface.
- [CI/CD pipeline](05-ci-cd.md): tests, image build, deployment and branch stacks.
- [Observability](06-observability.md): logs, traces and metrics.
- [Common tasks](07-common-tasks.md): change the persona, the model, tools and permissions.
{%- if values.enable_slack_app %}
- [The Slack app](08-slack-app.md): create, change and repair the Slack app.
- [Slack messaging](09-slack-messaging.md): how a Slack message reaches the agent and the
  reply gets back, first-time setup, and finding a failure.
{%- endif %}
{%- if values.enable_github %}
- [GitHub](11-github.md): how the agent reads repositories, and how it opens a pull
  request with a finished session's document, setting that up, and what to do when it fails.
{%- endif %}
{%- if values.read_code %}
- [Reading code](12-reading-code.md): how the agent reads and searches a repository's code,
  what it may reach, and how to change that.
{%- endif %}

- [Guided sessions](10-guided-sessions.md): how the agent leads a session, how to write a
  skill of your own, what the code enforces, and how to check a change.

## Reading in Backstage

The component's `catalog-info.yaml` contains `backstage.io/techdocs-ref: dir:.`. The
`Techdocs - Docs` workflow in this repository builds the documentation from `docs/index.md`
and the Markdown files in `docs/handbook/`, and publishes it. Open the component in the
catalog and select **Docs**. See [CI/CD pipeline](05-ci-cd.md#the-documentation-workflows).

This repository intentionally has no `mkdocs.yml`: the workflow generates the MkDocs
configuration when it builds the site. Pushes that change only `docs/**` or `specs/**` run
the documentation workflows and do not run `Main` or `Branches`, so a change to the
documentation does not deploy the agent.

## Content review

Before treating this starter handbook as the agent's operational reference, review its
instructions, IAM permissions, deployment assumptions and limits. Template-generated
documentation does not constitute human approval.
