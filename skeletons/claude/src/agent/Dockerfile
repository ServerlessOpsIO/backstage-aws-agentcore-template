# AgentCore Runtime runs Linux arm64 images. The workflows build this on an
# arm64 runner. The base image comes from ECR Public to avoid Docker Hub pull
# limits in CI.
FROM public.ecr.aws/docker/library/python:${{ values.python_version }}-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# The build context is the repository root, where the Pipfile lives. Only the
# runtime packages in Pipfile.lock are installed, into the system Python.
# The Claude Agent SDK brings the Claude Code program it runs, as one file of
# about 400 MB for this architecture, so nothing else is installed for it.
COPY Pipfile Pipfile.lock ./
RUN pip install --no-cache-dir pipenv \
    && pipenv install --system --deploy \
    && pip uninstall --yes pipenv \
    && rm -rf /root/.cache Pipfile Pipfile.lock

COPY src/agent/ .
# The agent uses the session engine and the GitHub code in the common module.
# The package is copied beside the agent, not installed.
COPY src/common/common/ ./common/

# The SDK's program keeps its working files in the user's home folder, so the
# user has one.
RUN useradd --create-home --uid 1000 agent
USER agent

EXPOSE 8080

# opentelemetry-instrument sends the agent's traces to AgentCore observability.
# They cover the request and the agent's calls to AWS. The calls to the model
# are made by the SDK's program and are not in them: see
# docs/handbook/06-observability.md.
CMD ["opentelemetry-instrument", "python", "main.py"]
