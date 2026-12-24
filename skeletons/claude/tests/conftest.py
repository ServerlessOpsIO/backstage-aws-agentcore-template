"""Test setup that must run before the agent module is imported, and shared fixtures."""

import os
import tempfile

# main.py refuses to start without MODEL_ID. The tests play the model, so any
# value works here.
os.environ.setdefault("MODEL_ID", "claude-test-model")

# The Claude Agent SDK starts a program of its own, which reads its settings
# from the environment and from the home folder. The tests give it an empty
# home and none of the settings of the machine they run on, so that a test
# does the same on every machine and can never reach the real API. A named AWS
# profile goes too: it is kept in the home folder, which the tests replace, so
# the AWS SDK would look for it and fail.
for _name in list(os.environ):
    if _name.startswith(("CLAUDE", "ANTHROPIC")) or _name.upper() in (
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
            "AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        del os.environ[_name]
_home = tempfile.mkdtemp(prefix="agent-tests-")
os.environ.update({
    "HOME": _home,
    "CLAUDE_CONFIG_DIR": os.path.join(_home, ".claude"),
    # Nothing answers at this address: a test that plays no model fails at once.
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
    "ANTHROPIC_API_KEY": "test-key",
    # The SDK's program tries a failed call to the model again, after a wait. A
    # test of a failure wants the failure.
    "CLAUDE_CODE_MAX_RETRIES": "0",
    "MEMORY_ID": "",
    "ANTHROPIC_API_KEY_SECRET_ARN": "",
})
{%- if values.enable_slack_app %}

from collections import namedtuple
{%- endif %}

import pytest


@pytest.fixture
def state():
    """Stand in for the agent's state."""
    import example
    return example.FakeState()


@pytest.fixture
def test_skill(monkeypatch):
    """Give the agent the tests' own skill in place of its real ones."""
    import example
    import loader
    monkeypatch.setattr(loader, "SKILLS", example.SKILLS)
    return example.SKILLS[example.SKILL]
{%- if values.enable_slack_app %}


@pytest.fixture()
def lambda_function_context():
    """Return a factory for the context object Lambda passes to a handler."""
    def _factory(function_name: str, object_name: str = 'LambdaContext'):
        context_info = {
            'aws_request_id': '00000000-0000-0000-0000-000000000000',
            'function_name': function_name,
            'invoked_function_arn': f'arn:aws:lambda:us-east-1:012345678910:function:{function_name}',
            'memory_limit_in_mb': 128,
        }
        Context = namedtuple(object_name, context_info.keys())
        return Context(*context_info.values())
    return _factory
{%- endif %}


@pytest.fixture
def api(monkeypatch):
    """Play the model: a scripted Anthropic API that the SDK is pointed at."""
    from fake_anthropic import FakeAnthropic
    fake = FakeAnthropic()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
    yield fake
    fake.close()
