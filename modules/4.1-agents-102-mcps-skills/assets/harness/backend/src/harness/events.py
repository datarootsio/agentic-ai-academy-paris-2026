"""A tiny in-process pub/sub broker for the live "behind the scenes" SSE stream.

The harness narrates itself: MCP servers starting, every tool call and its
arguments, every tool result's size, overflows, and the running budget. Each of
those is an :class:`Event`; the :class:`EventBroker` fans them out to every
connected browser over Server-Sent Events.

Design notes:

* **Fan-out** — one bounded queue per subscriber; a publish offers the event to
  every queue.
* **Boot buffer** — ``server_ready`` / ``server_failed`` events are emitted once,
  at startup, before any browser connects. They are buffered and *replayed* to
  each new subscriber so a late-loading page still sees which servers came up.
* **Drop-oldest backpressure** — publishing never blocks (``put_nowait``); if a
  slow consumer's queue is full, its oldest event is dropped to make room. The
  agent loop must never stall on a browser.
* **Clean deregistration** — a subscriber's queue is removed when its generator
  is closed (browser disconnect).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

# Replayed to every new subscriber so a late page still sees server startup.
_BOOT_KINDS = frozenset({"server_ready", "server_failed"})

# Per-subscriber queue bound and the arg-preview cap (chars).
_QUEUE_MAXSIZE = 512
_ARGS_PREVIEW_CHARS = 4_000


def truncate_args(args: object) -> object:
    """Cap an args payload so a giant blob never bloats the SSE stream.

    Small dicts pass through untouched (the UI pretty-prints them); anything
    whose JSON form is too long is replaced with a truncated string preview.
    """
    try:
        encoded = json.dumps(args, default=str)
    except (TypeError, ValueError):
        encoded = str(args)
    if len(encoded) <= _ARGS_PREVIEW_CHARS:
        return args
    return f"{encoded[:_ARGS_PREVIEW_CHARS]}… (truncated, {len(encoded)} chars)"


@dataclass(frozen=True)
class Event:
    """One narrated moment: a sequence number, a timestamp, a kind, a payload."""

    seq: int
    ts: float
    kind: str
    data: dict[str, object]

    def sse(self) -> dict[str, str]:
        """Render as an ``sse-starlette`` message (full event JSON in ``data``)."""
        payload = {"seq": self.seq, "ts": self.ts, "kind": self.kind, **self.data}
        return {"id": str(self.seq), "data": json.dumps(payload, default=str)}


class EventBroker:
    """Fan out :class:`Event`s to every SSE subscriber (drop-oldest, boot-replay)."""

    def __init__(self, *, queue_maxsize: int = _QUEUE_MAXSIZE) -> None:
        """Start empty: no subscribers, no boot buffer, sequence at zero."""
        self._subscribers: set[asyncio.Queue[Event]] = set()
        self._boot_buffer: list[Event] = []
        self._seq = 0
        self._queue_maxsize = queue_maxsize

    def publish(self, kind: str, **data: object) -> Event:
        """Stamp and fan out an event; never blocks the caller.

        ``server_*`` events are also kept in the boot buffer for later replay.
        Returns the stamped :class:`Event` so callers can log it too.
        """
        self._seq += 1
        event = Event(seq=self._seq, ts=time.time(), kind=kind, data=dict(data))
        if kind in _BOOT_KINDS:
            self._boot_buffer.append(event)
        for queue in self._subscribers:
            self._offer(queue, event)
        return event

    def _offer(self, queue: asyncio.Queue[Event], event: Event) -> None:
        """Enqueue ``event``, dropping the oldest item if the queue is full."""
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def subscribe(self) -> AsyncIterator[dict[str, str]]:
        """Yield SSE messages for one browser: boot replay, then live events.

        Snapshotting the boot buffer and registering the queue happen with no
        ``await`` between them, so a concurrent ``publish`` is delivered exactly
        once — either it is already in the snapshot, or it arrives via the queue.
        """
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._queue_maxsize)
        boot = list(self._boot_buffer)
        self._subscribers.add(queue)
        try:
            for event in boot:
                yield event.sse()
            while True:
                event = await queue.get()
                yield event.sse()
        finally:
            self._subscribers.discard(queue)
