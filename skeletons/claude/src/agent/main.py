"""Agent entry point for Amazon Bedrock AgentCore Runtime.

Serves POST /invocations and GET /ping on port 8080 through BedrockAgentCoreApp.
The wire format is described in docs/handbook/04-architecture.md.

The agent itself is the Claude Agent SDK: for each request it starts the Claude
Code program that comes with the SDK, which holds the conversation with the
model on the Anthropic API and calls back here for the agent's tools and hooks.
What the model is told of the session record is given with each message and
again after a tool call that changes it, and a call to a tool that is not on
offer for the record as it stands is refused before it runs.

Prompt text, reply text, people's names, tool arguments and documents are never
logged.
"""

import asyncio
import datetime
import importlib
import json
import logging
import os
import re
import sys
import time
import uuid
from pathlib import Path

from bedrock_agentcore import BedrockAgentCoreApp
from bedrock_agentcore.runtime.context import BedrockAgentCoreContext
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    MirrorErrorMessage,
    ResultMessage,
    project_key_for_directory,
)
from starlette.responses import JSONResponse

import harness
import loader
import memory
import prompt as prompts
from common.session import record as rec
from common.session import tools as session_tools
from common.session.tools import CHANNEL_THREAD, DIRECT_MESSAGE, Turn


def _require_env(name):
    """Return a required environment variable, or stop the agent from starting."""
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"The {name} environment variable is not set.")
    return value


# The Claude model the agent uses, by its name on the Anthropic API.
MODEL_ID = _require_env("MODEL_ID")
# How much the model reasons before answering. Unset, empty or "default" leaves
# the choice to the model.
REASONING_EFFORT = os.environ.get("REASONING_EFFORT")
MAX_PROMPT_CHARS = int(os.environ.get("MAX_PROMPT_CHARS", "4000"))
MEMORY_ID = os.environ.get("MEMORY_ID")
# The Secrets Manager secret that holds the Anthropic API key. Unset where the
# key is given as ANTHROPIC_API_KEY instead, as when the agent runs on your own
# machine.
API_KEY_SECRET = os.environ.get("ANTHROPIC_API_KEY_SECRET_ARN")
# The Secrets Manager secret that holds a Claude Code OAuth token, for an agent
# that uses a Claude subscription in place of an API key. Where it is set the
# agent uses the token and no API key. Unset where the token is given as
# CLAUDE_CODE_OAUTH_TOKEN instead, as when the agent runs on your own machine.
OAUTH_TOKEN_SECRET = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN_SECRET_ARN")
# The GitHub organisation the agent may work in, where the project has GitHub
# access. Empty where it has none.
GITHUB_ORG = os.environ.get("GITHUB_ORG") or ""
DEFAULT_ACTOR_ID = "default"
# The most calls to the model one message may lead to, tool calls included. No
# reply needs this many: it stops a run that has gone wrong.
MAX_MODEL_CALLS = 50

AGENT_DIR = Path(__file__).parent
# Where the agent's state keeps the SDK's own name for the conversation, and the
# last line of it that belongs to a message answered to its end.
KEY_CONVERSATION = "conversation"
KEY_CONVERSATION_END = "conversationEnd"

EMPTY_PROMPT_TEXT = "Please send a prompt."
LONG_PROMPT_TEXT = "The prompt is too long. The limit is {limit} characters."
ERROR_TEXT = "The agent could not produce a reply. Try again later."

# Tools of your own, as {name: function}. They are offered on every call to the
# model, whether or not a session is in progress. A function's type hints and
# docstring become the tool's description (see function_tool in
# common/session/tools.py). See docs/handbook/07-common-tasks.md.
OWN_TOOLS = {}

# Optional parts of the agent. Each is a module beside this one that is in the
# project only when its option was chosen when the project was generated, so it
# is used when it is there and not missed when it is not. A module has one
# function, attach(turn, org, person_texts), which is given the request's Turn,
# the GitHub organisation the deployment may work in, and a function returning
# what people have written in the conversation. It returns an object with:
#
#   guide            a section added to how a session is led, or ""
#   lines(record)    lines added to what the model is told of the session
#   tools()          its tools, as {name: function}
#   offered(record)  the names of those to offer for the record as it stands
#   log()            fields for the request's log record: no text people wrote
#   tool_calls       optionally, how many tool calls it counted itself
#   sdk_tools        optionally, the names of tools of the SDK's own that it
#                    turns on, such as Read
#   permits(name, given)
#                    for each call to one of those: None to let it run, or a
#                    sentence for the model that says why it was refused
#
# It may also add to turn.after_finish (see common/session/tools.py).
#
# A module may name other parts it takes the place of, as REPLACES: those are
# then not used, though they are in the project.
OPTIONAL_PARTS = ("repositories", "workspace", "publishing")
SDK_TOOL_REFUSED = "That tool cannot be used here."


def _optional_parts():
    found = []
    for name in OPTIONAL_PARTS:
        try:
            found.append(importlib.import_module(name))
        except ModuleNotFoundError as missing:
            if missing.name != name:
                raise  # the part is here, and something it needs is not
    replaced = {name for part in found for name in getattr(part, "REPLACES", ())}
    return [part for part in found if part.__name__ not in replaced]


EXTENSIONS = _optional_parts()

UNKNOWN_SPEAKER = "Someone"
NAME_CHARS = 80
END_WARNING_SECONDS = 24 * 60 * 60

logger = logging.getLogger("agent")
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.propagate = False

app = BedrockAgentCoreApp()

_credential = None
_secrets = None


class QuietWhenAReplyWasRequired(Exception):
    """The model stayed quiet twice when it had to reply. The caller treats it as a failure."""


class ModelFailed(Exception):
    """The SDK got no reply from the model. It carries why, for the log, and no text."""

    def __init__(self, reason, model_error=None, api_status=None):
        super().__init__(reason)
        self.log = {"failure": reason}
        if model_error:
            self.log["modelError"] = model_error
        if api_status:
            self.log["apiStatus"] = api_status


def model_credential():
    """Return what the agent calls the model with, as the SDK's name for it and its value.

    It is a Claude Code OAuth token where a secret is named for one, and an
    Anthropic API key otherwise. It is read from Secrets Manager on first use.
    (None, None) means no secret is named: the environment then holds the
    credential itself, and the SDK uses it as it is.
    """
    global _credential, _secrets
    secret = OAUTH_TOKEN_SECRET or API_KEY_SECRET
    if not secret:
        return None, None
    if _credential is None:
        held = None
        try:
            if _secrets is None:
                import boto3
                _secrets = boto3.client("secretsmanager")
            held = _secrets.get_secret_value(SecretId=secret)["SecretString"].strip()
        except Exception:
            pass  # Its text may name the secret; none of it is kept.
        if not held:
            raise ModelFailed("no_oauth_token" if OAUTH_TOKEN_SECRET else "no_api_key")
        _credential = held
    return ("CLAUDE_CODE_OAUTH_TOKEN" if OAUTH_TOKEN_SECRET else "ANTHROPIC_API_KEY"), _credential


def forget_credential():
    """Read the credential again at the next request: the one held was refused, so it may have changed."""
    global _credential
    _credential = None


def sdk_environment():
    """Return what the SDK's program is given besides the agent's own environment."""
    environment = {
        # The program calls the model and nothing else: no update check, no usage reports.
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    name, value = model_credential()
    if name:
        environment[name] = value
    if name == "CLAUDE_CODE_OAUTH_TOKEN":
        # The program uses an API key before a token when it has both. An empty
        # key counts as none, so one in the agent's own environment is not used.
        environment["ANTHROPIC_API_KEY"] = ""
    return environment


def _sdk_wrote(line):
    """Take a line the SDK's program wrote to its error output.

    Nothing here knows what such a line holds, and it may quote the
    conversation, so it is dropped. With LOG_LEVEL set to DEBUG it is logged,
    to find out why the program will not start or stops.
    """
    logger.debug("sdk: %s", line)


def _sdk_tools(extensions):
    """Return the names of the SDK's own tools that the optional parts turn on."""
    return [name for extension in extensions for name in getattr(extension, "sdk_tools", ())]


def build_options(turn, tools, extensions, hooks, store=None, conversation=None):
    """Return the SDK's options for one request.

    The model is given the agent's own tools and the tool that takes up a
    skill. Of the tools Claude Code has for working on a machine it is given
    only those an optional part turns on, and each call to one is put to that
    part first (see before_an_sdk_tool). A call to anything else is refused,
    not asked about: nobody is there to ask.

    store keeps the conversation off this machine. conversation is the SDK's
    name for the conversation to carry on; without one a new one is begun.
    """
    skills = turn.skills
    sdk_tools = _sdk_tools(extensions)
    options = ClaudeAgentOptions(
        model=MODEL_ID,
        system_prompt=prompts.build_system_prompt(skills, extensions),
        tools=(["Skill"] if skills else []) + sdk_tools,
        skills=[skill.qualified_name for skill in skills.values()],
        # A skills folder and the manifest beside it are a plugin: see loader.py.
        plugins=[{"type": "local", "path": str(path)}
                 for path in sorted({skill.path.parent.parent for skill in skills.values()})],
        mcp_servers=harness.servers(turn, tools),
        allowed_tools=harness.all_names(turn, tools) + sdk_tools,
        permission_mode="dontAsk",
        # No settings file on the machine is read: what is set here is all there is.
        setting_sources=[],
        hooks=hooks,
        max_turns=MAX_MODEL_CALLS,
        # The SDK names a conversation after the folder it runs in, so it is the
        # same folder on every machine.
        cwd=str(AGENT_DIR),
        env=sdk_environment(),
        stderr=_sdk_wrote,
        session_store=store,
    )
    if REASONING_EFFORT and REASONING_EFFORT != "default":
        options.effort = REASONING_EFFORT
    if conversation:
        options.resume = conversation
    else:
        options.session_id = str(uuid.uuid4())
    return options


def clean_name(name):
    """Return a person's name made safe to put in front of the model.

    A display name is text its owner chose. Line breaks and markup are removed
    and its length is limited, so it cannot pass for anything but a name.
    """
    if not isinstance(name, str):
        return UNKNOWN_SPEAKER
    name = re.sub(r"[\x00-\x1f\x7f]", " ", name)
    name = re.sub(r"[<>`\[\]]", "", name)
    name = re.sub(r"\s+", " ", name).strip()[:NAME_CHARS].strip()
    return name or UNKNOWN_SPEAKER


def _end_time(value):
    """Return when the thread stops being answered as (text, datetime), or (None, None)."""
    if not isinstance(value, str):
        return None, None
    try:
        when = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None, None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    when = when.astimezone(datetime.timezone.utc)
    return when.strftime("%Y-%m-%d %H:%M"), when


def _log_request(record, started):
    """Write the one log record for a request. Prompt and reply text are never logged."""
    record["durationMs"] = int((time.monotonic() - started) * 1000)
    logger.info(json.dumps(record))


class Exchange:
    """What came of the calls to the model that one request led to."""

    def __init__(self):
        self.input = self.output = self.cache_read = 0
        self.conversation = self.end = None
        self.transcript_kept = True

    def add(self, result):
        usage = result.usage or {}
        read = usage.get("cache_read_input_tokens") or 0
        # Everything the model was sent, whether or not the provider had it cached.
        self.input += ((usage.get("input_tokens") or 0)
                       + (usage.get("cache_creation_input_tokens") or 0) + read)
        self.cache_read += read
        self.output += usage.get("output_tokens") or 0
        self.conversation = result.session_id


async def _say(client, text, exchange):
    """Send one message through the SDK and return the model's reply to it, as text."""
    await client.query(text)
    result, model_error = None, None
    async for message in client.receive_response():
        if isinstance(message, MirrorErrorMessage):
            exchange.transcript_kept = False
        elif isinstance(message, AssistantMessage) and message.error:
            model_error = message.error
        elif isinstance(message, AssistantMessage):
            exchange.end = message.uuid
        elif isinstance(message, ResultMessage):
            result = message
    if model_error == "authentication_failed":
        forget_credential()
    if result is None:
        raise ModelFailed("no_result", model_error)
    if result.is_error or model_error:
        raise ModelFailed(result.terminal_reason or result.subtype, model_error,
                          result.api_error_status)
    exchange.add(result)
    return (result.result or "").strip()


def _context(hook, text):
    """Return what a hook answers to put text before the model, or to put nothing."""
    if not text:
        return {}
    return {"hookSpecificOutput": {"hookEventName": hook, "additionalContext": text}}


async def _answer(state, store, payload, prompt, log, now):
    """Run one message through the agent. Return (kind, text, documents)."""
    speaker = clean_name(payload.get("speakerName"))
    conversation_type = payload.get("conversationType")
    if conversation_type != CHANNEL_THREAD:
        conversation_type = DIRECT_MESSAGE
    addressed = payload.get("addressed") is not False
    message_id = payload.get("messageId")
    message_id = message_id if isinstance(message_id, str) and message_id else None
    ends_text, ends_at = _end_time(payload.get("threadEndsAt"))
    if conversation_type != CHANNEL_THREAD:
        ends_text, ends_at = None, None

    rec.begin_message(state, message_id)
    session = rec.load(state, loader.SKILLS)
    warn_end = False
    if session:
        session.next_turn()
        session.add_person(speaker)
        left = (ends_at - now).total_seconds() if ends_at else None
        if (session.in_progress and left is not None and 0 < left < END_WARNING_SECONDS
                and not session["endWarned"]):
            session.data["endWarned"] = True
            warn_end = True
        rec.save(state, session)
    quiet_allowed = bool(
        session and session.in_progress and conversation_type == CHANNEL_THREAD and not addressed
    )

    turn = Turn(state, speaker, loader.SKILLS, conversation_type, ends_text,
                today=now.date().isoformat(), agent_name=prompts.AGENT_NAME)

    def person_texts():
        """What people have written: this message, and theirs earlier in the conversation."""
        return [prompt] + (store.person_texts() if store else [])

    extensions = [part.attach(turn, GITHUB_ORG, person_texts) for part in EXTENSIONS]
    extra = dict(OWN_TOOLS)
    for extension in extensions:
        extra.update(extension.tools())
    tools = session_tools.make_tools(turn, extra=extra)

    told = None  # What the model was last told of the record, in this request.

    def context():
        return prompts.turn_context(
            rec.load(state, loader.SKILLS), rec.load_repositories(state), ends_text, warn_end,
            skills=loader.SKILLS, extensions=extensions)

    async def with_the_message(hook_input, tool_use_id, hook_context):
        """Give the model the record as it stands, with each message a person sends."""
        nonlocal told
        if context() == told:
            return {}  # The second asking of one message: see REPLY_REQUIRED_NUDGE.
        told = context()
        return _context("UserPromptSubmit", told)

    async def before_a_tool(hook_input, tool_use_id, hook_context):
        """Refuse a call to a tool that is not on offer for the record as it stands."""
        current = rec.load(state, loader.SKILLS)
        always = tuple(OWN_TOOLS) + tuple(
            name for extension in extensions for name in extension.offered(current))
        if harness.allowed(turn, hook_input["tool_name"], tools, current, always):
            return {}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": harness.NOT_ON_OFFER,
        }}

    async def before_an_sdk_tool(hook_input, tool_use_id, hook_context):
        """Put a call to one of the SDK's own tools to the part that turned the tool on.

        The call runs only when that part lets it. A part that fails refuses it.
        """
        name, refusal = hook_input["tool_name"], SDK_TOOL_REFUSED
        try:
            for extension in extensions:
                if name in getattr(extension, "sdk_tools", ()):
                    # On a thread: a part may have to fetch what the call is about.
                    refusal = await asyncio.to_thread(
                        extension.permits, name, hook_input.get("tool_input") or {})
                    break
        except Exception as error:  # Its text may hold what the tool was given.
            logger.error("Deciding on %s failed: %s", name, type(error).__name__)
            refusal = SDK_TOOL_REFUSED
        if refusal is None:
            return {}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": refusal,
        }}

    async def after_a_tool(hook_input, tool_use_id, hook_context):
        """Give the model the record again when a tool changed what it was last told."""
        nonlocal told
        if context() == told:
            return {}
        told = context()
        return _context("PostToolUse", told)

    hooks = {
        "UserPromptSubmit": [HookMatcher(hooks=[with_the_message])],
        "PreToolUse": [HookMatcher(matcher="^mcp__", hooks=[before_a_tool])],
        "PostToolUse": [HookMatcher(matcher="^mcp__", hooks=[after_a_tool])],
    }
    if _sdk_tools(extensions):
        hooks["PreToolUse"].append(
            HookMatcher(matcher="|".join(_sdk_tools(extensions)), hooks=[before_an_sdk_tool]))

    conversation = state.get(KEY_CONVERSATION)
    if conversation and store and await store.load(
            {"project_key": project_key_for_directory(AGENT_DIR), "session_id": conversation}) is None:
        conversation = None  # Its lines have expired. The record, if any, carries the session on.
    options = build_options(turn, tools, extensions, hooks, store, conversation)

    exchange = Exchange()
    async with ClaudeSDKClient(options) as client:
        text = await _say(client, prompts.user_message(prompt, speaker, quiet_allowed), exchange)
        if prompts.is_quiet(text) and not quiet_allowed:
            text = await _say(client, prompts.REPLY_REQUIRED_NUDGE, exchange)
            if prompts.is_quiet(text):
                raise QuietWhenAReplyWasRequired()

    rec.end_message(state)
    # A conversation that could not all be written down is not carried on: the
    # next message begins a new one, and the record carries the session over.
    state.set(KEY_CONVERSATION, exchange.conversation if exchange.transcript_kept else None)
    state.set(KEY_CONVERSATION_END, exchange.end)

    current = rec.load(state, loader.SKILLS)
    if current:
        log["skill"], log["stage"] = current["skill"], current["stage"]
    log["toolCalls"] = turn.tool_calls + sum(
        getattr(extension, "tool_calls", 0) for extension in extensions)
    log["documents"] = len(turn.documents)
    for extension in extensions:
        log.update(extension.log())
    log["inputTokens"], log["outputTokens"] = exchange.input, exchange.output
    log["cacheReadTokens"] = exchange.cache_read
    if not exchange.transcript_kept:
        log["transcriptKept"] = False

    if prompts.is_quiet(text):
        return "no_reply", "", []
    text = prompts.without_marker(text)
    if not text:
        raise QuietWhenAReplyWasRequired()
    return "answer", text, turn.documents


async def _handle(session_id, actor_id, payload, prompt, log, now):
    """Answer one message with what the conversation has kept, and keep what it leads to.

    With MEMORY_ID set, the agent's state, which holds the session record, and
    the conversation are read from AgentCore Memory. The conversation is
    written back as it goes on. The state is written only when the message has
    been answered, so a message whose handling fails leaves the record as it
    was, and what it left in the conversation is dropped when the conversation
    is next read. Without MEMORY_ID, the agent starts empty.
    """
    if not (MEMORY_ID and session_id):
        return await _answer(memory.State(), None, payload, prompt, log, now)
    kept = memory.Conversation(MEMORY_ID, actor_id, session_id)
    state = await asyncio.to_thread(kept.load_state)
    store = memory.Transcript(kept, state.get(KEY_CONVERSATION_END))
    reply = await _answer(state, store, payload, prompt, log, now)
    await asyncio.to_thread(kept.save_state, state)
    return reply


@app.entrypoint
async def invoke(payload, context):
    started = time.monotonic()
    request_id = BedrockAgentCoreContext.get_request_id()
    session_id = getattr(context, "session_id", None)
    payload = payload if isinstance(payload, dict) else {}
    prompt = payload.get("prompt")
    prompt = prompt.strip() if isinstance(prompt, str) else ""
    actor_id = payload.get("actorId")
    actor_id = actor_id if isinstance(actor_id, str) and actor_id else DEFAULT_ACTOR_ID

    record = {
        "requestId": request_id,
        "sessionId": session_id,
        "promptChars": len(prompt),
    }

    if not prompt:
        record["kind"] = "input_rejection"
        _log_request(record, started)
        return {"kind": "input_rejection", "text": EMPTY_PROMPT_TEXT, "requestId": request_id}

    if len(prompt) > MAX_PROMPT_CHARS:
        record["kind"] = "input_rejection"
        _log_request(record, started)
        return {
            "kind": "input_rejection",
            "text": LONG_PROMPT_TEXT.format(limit=MAX_PROMPT_CHARS),
            "requestId": request_id,
        }

    record["modelId"] = MODEL_ID
    try:
        now = datetime.datetime.now(datetime.timezone.utc)
        kind, text, documents = await _handle(session_id, actor_id, payload, prompt, record, now)
    except Exception as error:  # Any failure becomes a generic reply; detail goes to the log.
        record["kind"] = "error"
        record["errorType"] = type(error).__name__
        record.update(getattr(error, "log", {}))
        _log_request(record, started)
        # The traceback names the place, not the words: no exception here carries what
        # a person wrote, and tools log their own faults by type alone.
        logger.exception("Request %s failed", request_id)
        return JSONResponse(
            {"kind": "error", "text": ERROR_TEXT, "requestId": request_id},
            status_code=500,
        )

    record["kind"] = kind
    _log_request(record, started)
    reply = {"kind": kind, "text": text, "requestId": request_id}
    if documents:
        reply["documents"] = documents
    return reply


if __name__ == "__main__":
    app.run()
