"""A scripted stand-in for the Anthropic Messages API, for tests.

It listens on this machine and answers POST /v1/messages from a script, so a
test that points the Claude Agent SDK at it runs the SDK's own program and its
loop for real: the hooks, the permission rules, the skills and the tools. Only
the model is played.

Each step of the script is one answer of the model: a string for words, a list
of (tool name, arguments) for tool calls, or a Failure for an error. A tool may
be named without its server: "start_session" calls the tool the request lists
as "mcp__session__start_session".
"""

import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

INPUT_TOKENS = 11
OUTPUT_TOKENS = 7


class Failure:
    """An error the API answers with: by default, that it is overloaded.

    The SDK's program reports it at once only because the tests tell it not to
    try again (see conftest.py). A request the API calls invalid, status 400,
    it asks again several times whatever it is told.
    """

    def __init__(self, message, status=529, kind="overloaded_error"):
        self.message, self.status, self.kind = message, status, kind


def _text(content):
    """Return the text in a message's content, which is a string or a list of blocks."""
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content if block.get("type") == "text")


class Call:
    """One request for the model's next answer, as the SDK's program sent it."""

    def __init__(self, body):
        self.body = body
        self.messages = body.get("messages", [])

    @property
    def system(self):
        """The system prompt, as one text."""
        return _text(self.body.get("system") or "")

    @property
    def tools(self):
        """The names of the tools the model was given, as it was given them."""
        return [tool["name"] for tool in self.body.get("tools", [])]

    def _of(self, role):
        return [_text(message["content"]) for message in self.messages if message["role"] == role]

    @property
    def said(self):
        """What was sent as a person's words, oldest first: each message's text."""
        return [text for text in self._of("user") if text]

    @property
    def context(self):
        """What the application put before the model besides, oldest first."""
        return self._of("system")

    @property
    def record(self):
        """What the model was last told of the session record, or "" when nothing."""
        told = [text for text in self.context if "hook additional context" in text]
        return told[-1] if told else ""

    @property
    def tool_results(self):
        """What every tool call in the conversation was answered with, oldest first."""
        return [
            (block.get("is_error") is True, _text(block.get("content") or ""))
            for message in self.messages if message["role"] == "user"
            and isinstance(message["content"], list)
            for block in message["content"] if block.get("type") == "tool_result"
        ]

    def full_name(self, name):
        """Return the name the request gives a tool that the script named without its server."""
        if name in self.tools:
            return name
        matches = [tool for tool in self.tools if tool.endswith(f"__{name}")]
        return matches[0] if len(matches) == 1 else name


class FakeAnthropic:
    def __init__(self, script=()):
        self.script = list(script)
        self.calls = []
        self.elsewhere = []  # Requests for anything but the model's next answer.
        self.keys = []  # The API key each request for an answer came with.
        self.tokens = []  # The OAuth token each came with, in place of a key.
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *arguments):
                pass

            def _send(self, status, kind, data):
                self.send_response(status)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _error(self, status, kind, message):
                self._send(status, "application/json", json.dumps(
                    {"type": "error", "error": {"type": kind, "message": message}}).encode())

            def do_GET(self):
                fake.elsewhere.append(("GET", self.path))
                self._error(404, "not_found_error", "Not found.")

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                if self.headers.get("content-encoding") == "gzip":
                    raw = gzip.decompress(raw)
                if self.path.split("?")[0] != "/v1/messages":
                    fake.elsewhere.append(("POST", self.path))
                    return self._error(404, "not_found_error", "Not found.")
                call = Call(json.loads(raw))
                fake.calls.append(call)
                fake.keys.append(self.headers.get("x-api-key"))
                bearer = self.headers.get("authorization") or ""
                fake.tokens.append(bearer[len("Bearer "):] if bearer.startswith("Bearer ") else None)
                step = fake.script.pop(0) if fake.script else "The reply."
                if isinstance(step, Failure):
                    return self._error(step.status, step.kind, step.message)
                self._send(200, "text/event-stream", fake._events(call, step, len(fake.calls)))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @staticmethod
    def _events(call, step, number):
        """Return one answer as the API streams it."""
        events = []

        def event(name, **data):
            events.append(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n")

        event("message_start", message={
            "id": f"msg_{number}", "type": "message", "role": "assistant",
            "model": call.body.get("model"), "content": [], "stop_reason": None,
            "stop_sequence": None, "usage": {"input_tokens": INPUT_TOKENS, "output_tokens": 0},
        })
        if isinstance(step, str):
            event("content_block_start", index=0, content_block={"type": "text", "text": ""})
            event("content_block_delta", index=0, delta={"type": "text_delta", "text": step})
            event("content_block_stop", index=0)
        else:
            for index, (name, arguments) in enumerate(step):
                event("content_block_start", index=index, content_block={
                    "type": "tool_use", "id": f"toolu_{number}_{index}",
                    "name": call.full_name(name), "input": {}})
                event("content_block_delta", index=index, delta={
                    "type": "input_json_delta", "partial_json": json.dumps(arguments)})
                event("content_block_stop", index=index)
        event("message_delta",
              delta={"stop_reason": "end_turn" if isinstance(step, str) else "tool_use",
                     "stop_sequence": None},
              usage={"output_tokens": OUTPUT_TOKENS})
        event("message_stop")
        return "".join(events).encode()
