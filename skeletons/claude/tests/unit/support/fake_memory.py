"""A stand-in for Amazon Bedrock AgentCore Memory: the three calls the agent makes of it.

It keeps events in a list and answers as the service does where that matters to
the agent: a page holds a limited number of events, the newest come first, and
an event is found only by the metadata it was given.
"""

import itertools
import json


class FakeMemoryClient:
    def __init__(self, page_size=3):
        self.events = []
        self.page_size = page_size
        self.calls = []
        self._ids = itertools.count(1)

    def create_event(self, memoryId, actorId, sessionId, eventTimestamp, payload, metadata):
        self.calls.append("create_event")
        for part in payload:
            json.loads(part["blob"])  # A blob is JSON text.
        event = {
            "eventId": f"event-{next(self._ids)}", "memoryId": memoryId, "actorId": actorId,
            "sessionId": sessionId, "eventTimestamp": eventTimestamp, "payload": payload,
            "metadata": metadata,
        }
        self.events.append(event)
        return {"event": event}

    def list_events(self, memoryId, actorId, sessionId, includePayloads, maxResults, filter,
                    nextToken=None):
        self.calls.append("list_events")
        wanted = filter["eventMetadata"][0]
        assert wanted["operator"] == "EQUALS_TO"
        key, value = wanted["left"]["metadataKey"], wanted["right"]["metadataValue"]
        found = [event for event in reversed(self.events)
                 if (event["memoryId"], event["actorId"], event["sessionId"]) == (memoryId, actorId, sessionId)
                 and event["metadata"].get(key) == value]
        start = int(nextToken or 0)
        size = min(maxResults, self.page_size)
        page = {"events": found[start:start + size]}
        if start + size < len(found):
            page["nextToken"] = str(start + size)
        return page

    def delete_event(self, memoryId, actorId, sessionId, eventId):
        self.calls.append("delete_event")
        self.events = [event for event in self.events if event["eventId"] != eventId]

    def of_kind(self, kind):
        return [event for event in self.events if event["metadata"]["kind"] == {"stringValue": kind}]
