"""A scripted model for tests: it says what it is told to, and remembers what it was sent.

It is a real Strands model, so a test that uses it runs the framework's own loop:
hooks, the tool registry and the tools themselves.
"""

import json
import re

from strands.models import Model

_RECORD = re.compile(r"^# (?:SESSION RECORD|THIS CONVERSATION)\n\n(.*?)(?=^# |\Z)", re.MULTILINE | re.DOTALL)


class Call:
    """One request for the model's next answer, as the framework sent it."""

    def __init__(self, system, tools, messages):
        self.system = system  # The system prompt.
        self.tools = tools  # The names of the tools the model was given.
        self.messages = messages

    def _blocks(self, key):
        return [block[key] for message in self.messages if message["role"] == "user"
                for block in message["content"] if key in block]

    @property
    def said(self):
        """What was sent as a person's words, oldest first."""
        return self._blocks("text")

    @property
    def record(self):
        """What the model was last told of the session record, or "" when nothing."""
        told = _RECORD.search(self.system)
        return told.group(1).strip() if told else ""

    @property
    def tool_results(self):
        """What every tool call still in the conversation was answered with, oldest first.

        Each is (whether it was an error, the text).
        """
        return [(result.get("status") == "error",
                 "\n".join(block.get("text", "") for block in result["content"]))
                for result in self._blocks("toolResult")]


class FakeModel(Model):
    """Plays a script. Each step is a string (words) or a list of (tool name, arguments)."""

    def __init__(self, script=()):
        self.script = list(script)
        self.calls = []  # One Call for each call to the model.

    def update_config(self, **model_config):
        pass

    def get_config(self):
        return {"model_id": "fake"}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError
        yield  # pragma: no cover

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.calls.append(Call(
            system_prompt or "",
            [spec["name"] for spec in tool_specs or []],
            json.loads(json.dumps(messages)),
        ))
        step = self.script.pop(0) if self.script else "The reply."
        if isinstance(step, Exception):
            raise step
        yield {"messageStart": {"role": "assistant"}}
        if isinstance(step, str):
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": step}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        else:
            for number, (name, arguments) in enumerate(step):
                yield {"contentBlockStart": {"start": {"toolUse": {
                    "toolUseId": f"tool-{len(self.calls)}-{number}", "name": name}}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(arguments)}}}}
                yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        yield {"metadata": {
            "usage": {"inputTokens": 11, "outputTokens": 7, "totalTokens": 18},
            "metrics": {"latencyMs": 1},
        }}
