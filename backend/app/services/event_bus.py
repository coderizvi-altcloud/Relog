"""In-process async pub/sub so the web dashboard sees reports in real time.

The ``/logs/stream`` endpoint runs from a worker thread (sync), while SSE
clients run in the event loop. We bridge the two by running a dedicated
loop on a background thread and posting publishes into it thread-safely.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any


class EventBus:
    """Publish/subscribe of report events keyed by user id."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue]] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the dedicated publisher loop (idempotent)."""
        if self._loop is not None and not self._loop.is_closed():
            return
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever,
            daemon=True,
            name="relog-event-bus",
        )
        self._thread.start()

    def subscribe(self, user_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        with self._lock:
            self._subscribers.setdefault(user_id, set()).add(q)
        return q

    def unsubscribe(self, user_id: str, queue: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(user_id)
            if subs is not None:
                subs.discard(queue)
                if not subs:
                    self._subscribers.pop(user_id, None)

    def publish(self, user_id: str, event: dict[str, Any]) -> None:
        """Thread-safe publish from any thread."""
        if self._loop is None or self._loop.is_closed():
            return
        asyncio.run_coroutine_threadsafe(
            self._publish_async(user_id, event), self._loop
        )

    async def _publish_async(self, user_id: str, event: dict[str, Any]) -> None:
        with self._lock:
            queues = list(self._subscribers.get(user_id, ()))
        for queue in queues:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(event)


bus = EventBus()