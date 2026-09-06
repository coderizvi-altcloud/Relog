"""Continuous log tailing inside the backend process.

A *watcher* keeps reading a source file like ``tail -f``, accumulating lines
and analysing them periodically (when ``batch_size`` lines pile up or
``flush_seconds`` elapse). Reports are persisted and published exactly like
agent-shipped batches, so the dashboard's live feed shows them in real time.
The path is validated against ``ALLOWED_LOG_DIRS`` before a watcher is started.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..core.database import SessionLocal
from .analyzer import analyze_and_persist
from .explainer import GroqErrorExplainer
from .ingester import LogIngester

logger = logging.getLogger("relog.watcher")


@dataclass
class WatcherInfo:
    """Handle for one running watcher (path, source, stop signal)."""

    path: str
    source: str
    started_at: float = field(default_factory=time.monotonic)
    stop: threading.Event = field(default_factory=threading.Event)
    explainer: GroqErrorExplainer | None = field(default=None, repr=False)
    thread: threading.Thread | None = field(default=None, repr=False)

    def snapshot(self) -> dict[str, str]:
        return {"path": self.path, "source": self.source}


class WatcherRegistry:
    """Own the full lifecycle of per-user, per-path tail workers."""

    def __init__(
        self,
        *,
        flush_seconds: float = 3.0,
        batch_size: int = 100,
        explainer: GroqErrorExplainer | None = None,
    ) -> None:
        self._watchers: dict[tuple[str, str], WatcherInfo] = {}
        self._lock = threading.Lock()
        self.flush_seconds = flush_seconds
        self.batch_size = batch_size
        self._explainer = explainer

    def start(
        self,
        user_id: str,
        path: Path,
        source: str | None,
        explainer: GroqErrorExplainer | None = None,
    ) -> WatcherInfo:
        """Begin tailing ``path`` for ``user_id`` (idempotent per path)."""
        key = (user_id, str(path))
        with self._lock:
            existing = self._watchers.get(key)
            if existing is not None and not existing.stop.is_set():
                return existing
            info = WatcherInfo(
                path=str(path),
                source=source or path.name,
                explainer=explainer if explainer is not None else self._explainer,
            )
            info.thread = threading.Thread(
                target=self._tail_loop,
                args=(user_id, info),
                name=f"relog-watch-{path.name}",
                daemon=True,
            )
            self._watchers[key] = info
        assert info.thread is not None
        info.thread.start()
        return info

    def stop(self, user_id: str, path: str) -> bool:
        """Ask a watcher to exit; returns False if none was running."""
        with self._lock:
            info = self._watchers.pop((user_id, path), None)
            if info is None:
                return False
            info.stop.set()
        return True

    def list(self, user_id: str) -> list[dict[str, str]]:
        with self._lock:
            return [
                w.snapshot()
                for (key_user, _path), w in self._watchers.items()
                if key_user == user_id and not w.stop.is_set()
            ]

    def _tail_loop(self, user_id: str, info: WatcherInfo) -> None:
        """Ship new lines to the analyzer, flushing on size or idle time.

        The tailing ``LogIngester`` is a blocking generator, so it runs in a
        reader thread that pushes lines into a queue; this thread applies the
        batching window and an idle timeout so a lone error line (or an
        otherwise quiet file) is still flushed on schedule.
        """
        import queue as queue_mod

        ingester = LogIngester(info.path)
        ingester.start()
        inbox: queue_mod.Queue[tuple[str, object]] = queue_mod.Queue(maxsize=2000)

        def reader() -> None:
            try:
                for line in ingester.lines():
                    inbox.put(("line", line))
                    if info.stop.is_set():
                        break
            except Exception as exc:  # file deleted, IO error, ...
                inbox.put(("error", exc))
            finally:
                inbox.put(("done", None))

        threading.Thread(
            target=reader, daemon=True, name=f"relog-watch-reader-{info.path}"
        ).start()

        buffer: list[str] = []
        try:
            while True:
                if info.stop.is_set():
                    break
                try:
                    kind, payload = inbox.get(timeout=self.flush_seconds)
                except queue_mod.Empty:
                    # Idle window elapsed with no new line: flush what we have.
                    if buffer:
                        self._flush(user_id, info, buffer)
                        buffer.clear()
                    continue
                if kind == "line":
                    buffer.append(payload)  # type: ignore[arg-type]
                    if len(buffer) >= self.batch_size:
                        self._flush(user_id, info, buffer)
                        buffer.clear()
                elif kind == "error":
                    raise payload  # type: ignore[misc]
                else:  # done
                    break
            if buffer:
                self._flush(user_id, info, buffer)
        except Exception:
            logger.exception("watcher crashed for %s", info.path)
        finally:
            # ``stop`` already removed the entry; this is a safety net for an
            # entry that removed itself (only if it still points at this watcher).
            with self._lock:
                if self._watchers.get((user_id, info.path)) is info:
                    self._watchers.pop((user_id, info.path), None)

    def _flush(self, user_id: str, info: WatcherInfo, buffer: list[str]) -> None:
        with SessionLocal() as db:
            analyze_and_persist(
                db,
                user_id=user_id,
                source=info.source,
                lines=buffer,
                explainer=info.explainer,
            )


watch_registry = WatcherRegistry()