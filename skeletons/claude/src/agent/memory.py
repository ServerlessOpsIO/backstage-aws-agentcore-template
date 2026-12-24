"""What the agent keeps between requests, in Amazon Bedrock AgentCore Memory.

A runtime session is a machine that is thrown away when idle, so nothing a
conversation needs may be left on it. Two things are kept, as events of one
memory session, told apart by a metadata key:

- the **state**: the session record and what else the agent's code keeps for a
  conversation, as one JSON document. The newest is the state; an older one is
  deleted once a newer is saved.
- the **transcript**: the conversation as the Claude Agent SDK holds it. The SDK
  writes it to the machine's disk and hands each batch of lines to a session
  store, which is the Transcript class here. When a later request resumes the
  conversation on another machine, the SDK asks the store for the lines back.

A transcript line is the SDK's own and is kept as it came. Nothing here reads
one, except to find what people wrote (see Transcript.person_texts).

The state is saved only when a message has been answered. The transcript is
written as a request goes on, so a request that fails leaves lines behind: a
message nobody answered, and calls to tools whose effect on the record was
never saved. They are dropped, and deleted, when the conversation is next
loaded (see Transcript.load), so the two never disagree.

Events expire after the memory's own retention period, so a conversation left
alone for that long starts afresh.

Nothing in this module logs: every event holds what people said.
"""

import asyncio
import copy
import datetime
import itertools
import json
import time
import uuid

# The metadata key that tells the two kinds of event apart, and its values.
KIND = "kind"
STATE = "state"
TRANSCRIPT = "transcript"

# The most text put in one event. A batch of transcript lines longer than this
# is spread over several events.
MAX_EVENT_CHARS = 200_000
PAGE_SIZE = 100

_client = None
_sequence = itertools.count()


def client():
    """Create the AgentCore client on first use so importing this module calls nothing."""
    global _client
    if _client is None:
        import boto3
        _client = boto3.client("bedrock-agentcore")
    return _client


def _stamp():
    """Return a number that orders what one conversation writes, across machines."""
    return time.time_ns() * 1000 + next(_sequence) % 1000


class State:
    """The agent's state for one conversation: JSON values by key."""

    def __init__(self, values=None):
        self.values = dict(values or {})

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        json.dumps(value)  # Only what can be kept may be set.
        self.values[key] = copy.deepcopy(value)


class Conversation:
    """One conversation's events in a memory.

    memory_id is the AgentCore Memory, actor_id separates one caller's
    conversations from another's, and session_id is the caller's own name for
    the conversation.
    """

    def __init__(self, memory_id, actor_id, session_id, client=None):
        self.memory_id = memory_id
        self.actor_id = actor_id
        self.session_id = session_id
        self._client = client
        self._state_events = []

    @property
    def client(self):
        return self._client or client()

    def _where(self):
        return {"memoryId": self.memory_id, "actorId": self.actor_id, "sessionId": self.session_id}

    def events(self, kind):
        """Return every event of one kind as (event ID, document), oldest first."""
        found, token = [], None
        while True:
            request = dict(self._where(), includePayloads=True, maxResults=PAGE_SIZE, filter={
                "eventMetadata": [{
                    "left": {"metadataKey": KIND}, "operator": "EQUALS_TO",
                    "right": {"metadataValue": {"stringValue": kind}},
                }],
            })
            if token:
                request["nextToken"] = token
            page = self.client.list_events(**request)
            for event in page.get("events", []):
                for part in event.get("payload", []):
                    if "blob" in part:
                        found.append((event["eventId"], json.loads(part["blob"])))
            token = page.get("nextToken")
            if not token:
                break
        # The service's own order is not relied on: each document says when it was written.
        return sorted(found, key=lambda pair: pair[1]["at"])

    def put(self, kind, document):
        """Write one event and return its ID."""
        event = self.client.create_event(
            **self._where(),
            eventTimestamp=datetime.datetime.now(datetime.timezone.utc),
            payload=[{"blob": json.dumps(dict(document, at=_stamp()))}],
            metadata={KIND: {"stringValue": kind}},
        )
        return event["event"]["eventId"]

    def delete(self, event_id):
        self.client.delete_event(**self._where(), eventId=event_id)

    # --- the state --------------------------------------------------------------

    def load_state(self):
        """Return the conversation's state, empty when it has none."""
        events = self.events(STATE)
        self._state_events = [event_id for event_id, _ in events]
        return State(events[-1][1]["values"] if events else None)

    def save_state(self, state):
        """Keep the state as it stands, in place of what was kept before."""
        kept = self.put(STATE, {"values": state.values})
        for event_id in self._state_events:
            self.delete(event_id)
        self._state_events = [kept]


def _same(key, document):
    return (document["project"] == key["project_key"] and document["session"] == key["session_id"]
            and document["subpath"] == key.get("subpath"))


class Transcript:
    """The Claude Agent SDK's session store, kept in a conversation's events.

    The SDK calls append with each batch of transcript lines as a request goes
    on, and load once before it resumes a conversation. Both are asked for by
    a key: the SDK's own name for the project and the session, and a subpath
    for a transcript beside the main one.

    kept is the identifier of the last line that belongs to a message answered
    to its end, as the state has it. Without one, everything written is kept.
    """

    def __init__(self, conversation, kept=None):
        self.conversation = conversation
        self.kept = kept
        self._request = uuid.uuid4().hex  # Marks what this request writes.
        self._main = []  # The lines of main transcripts that passed through, oldest first.
        self._loaded = {}

    async def append(self, key, entries):
        await asyncio.to_thread(self._append, key, entries)

    def _append(self, key, entries):
        self._loaded.clear()
        if not key.get("subpath"):
            self._main += entries
        batch, size = [], 0
        for entry in entries:
            length = len(json.dumps(entry))
            if batch and size + length > MAX_EVENT_CHARS:
                self._put(key, batch)
                batch, size = [], 0
            batch.append(entry)
            size += length
        if batch:
            self._put(key, batch)

    def _put(self, key, entries):
        self.conversation.put(TRANSCRIPT, {
            "project": key["project_key"], "session": key["session_id"],
            "subpath": key.get("subpath"), "entries": entries, "request": self._request,
        })

    async def load(self, key):
        return await asyncio.to_thread(self._load, key)

    def _answered(self, events):
        """Return the events up to the end of the last answered message, deleting the rest.

        The last answered message ends in the event that holds the kept line,
        and in what the same request wrote after it. None when the kept line
        is not there, as when it has expired: the rest cannot be relied on.
        """
        if self.kept is None:
            return events
        last = None
        for number, (_, document) in enumerate(events):
            if any(entry.get("uuid") == self.kept for entry in document["entries"]):
                last = number
        if last is None:
            return None
        request = events[last][1].get("request")
        while last + 1 < len(events) and events[last + 1][1].get("request") == request:
            last += 1
        for event_id, _ in events[last + 1:]:
            self.conversation.delete(event_id)
        self.kept = None  # Done once: what this request goes on to write is kept.
        return events[:last + 1]

    def _load(self, key):
        """Return a transcript's lines in the order they were written, or None when it has none.

        A line that was handed over twice is returned once: most lines carry
        an identifier of their own.
        """
        name = (key["project_key"], key["session_id"], key.get("subpath"))
        if name not in self._loaded:
            events = [event for event in self.conversation.events(TRANSCRIPT) if _same(key, event[1])]
            if not key.get("subpath"):
                events = self._answered(events)
            found, seen = [], set()
            for _, document in events or []:
                for entry in document["entries"]:
                    identifier = entry.get("uuid")
                    if identifier and identifier in seen:
                        continue
                    seen.add(identifier)
                    found.append(entry)
            self._loaded[name] = found if events else None
            if events and not key.get("subpath"):
                self._main = list(found)
        found = self._loaded[name]
        return None if found is None else list(found)

    def person_texts(self):
        """Return what people wrote in the conversation, from the lines that passed through.

        A person's message is a line of type "user" whose content is text. What
        a tool answered is also a "user" line, but its content is a tool
        result, and what the application itself put in is marked as such.
        """
        texts = []
        for entry in self._main:
            if entry.get("type") != "user" or entry.get("isMeta"):
                continue
            content = (entry.get("message") or {}).get("content")
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                texts += [block["text"] for block in content
                          if isinstance(block, dict) and block.get("type") == "text"]
        return texts
