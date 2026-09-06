"""The :class:`RelogAgent` SDK: tail log files and ship batches to Relog."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from .config import AgentConfig
from .exceptions import AuthenticationError
from .ingester import LogTailer, read_existing_lines
from .shipper import Shipper

logger = logging.getLogger("relog_agent")

ReportHandler = Callable[[dict[str, Any]], None]

_MODES = ("backend", "local")


class RelogAgent:
    """Continuous pipeline: multiple log tails -> error analysis.

    Analysis happens through one of two backends, chosen at construction:

    * **backend** (default): tail -> batch -> `POST /api/v1/logs/stream` on
      the Relog server, using a Relog API key (``relog_...``).
    * **local**: tail -> batch -> analyze *on this machine* using the user's
      own Groq API key. No Relog server required.

    Typical usage::

        agent = RelogAgent(AgentConfig(log_paths=["logs/app.log"], api_key="relog_..."))
        agent.run()

        agent2 = RelogAgent(AgentConfig(log_paths=["logs/app.log"], groq_api_key="gsk_..."))
        agent2.run()
    """

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        # Accept plain strings too; the config layer may not always coerce.
        self.config.log_paths = [Path(p) for p in config.log_paths]
        self.mode = self._pick_mode(config)
        self.backend: ShipBackend | LocalBackend = (
            ShipBackend(config) if self.mode == "backend" else LocalBackend(config)
        )
        self.on_report: ReportHandler | None = None
        self._buffers: dict[str, list[str]] = {}
        self._last_flush: dict[str, float] = {}
        self._stop = threading.Event()

    @staticmethod
    def _pick_mode(config: AgentConfig) -> str:
        if config.groq_api_key and not config.api_key:
            return "local"
        if config.api_key:
            return "backend"
        raise ValueError(
            "Provide AgentConfig.api_key (Relog key, e.g. 'relog_...') "
            "or AgentConfig.groq_api_key (your own Groq key) to analyze locally."
        )

    # -- public API ----------------------------------------------------------

    def run(self, *, once: bool = False, max_lines: int | None = None) -> int:
        """Blocking loop. Returns the number of batches shipped."""
        shipped = 0
        try:
            for source, line in self._lines(once=once, max_lines=max_lines):
                if line is None:
                    # Idle tick (nothing new since the last poll): flush any
                    # source whose window elapsed, so a lone error line in a
                    # quiet file is still analysed on schedule.
                    shipped += self._flush_due()
                    continue
                self._buffer(source, line)
                if self._should_flush(source):
                    shipped += self._flush(source)
        except AuthenticationError:
            logger.error("API key rejected: %s", self)
            raise
        finally:
            # Flush anything still buffered.
            for source in list(self._buffers):
                if self._buffers[source]:
                    shipped += self._flush(source)
            self.backend.close()
        return shipped

    def start(self) -> None:
        """Run the loop in a background thread (non-blocking)."""
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_async, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    # -- internals -----------------------------------------------------------

    def _run_async(self) -> None:
        try:
            self.run()
        except Exception:  # noqa: BLE001 - keep the thread alive/logged
            logger.exception("agent crashed in background thread")

    def _lines(self, *, once: bool, max_lines: int | None) -> Iterator[tuple[str | None, str | None]]:
        """Yield ``(source, line)`` pairs, or ``(None, None)`` idle ticks.

        When tailing (not ``once``) and every watched file is quiet, an idle
        tick is yielded so the caller can flush on a time budget instead of
        waiting for the next line to arrive.
        """
        merged: list[tuple[str, LogTailer]] = []
        for path in self.config.log_paths:
            source = self._source_name(path)
            if not path.exists():
                logger.warning("log file not found, skipping: %s", path)
                continue
            if once:
                for line in read_existing_lines(path):
                    yield source, line
            else:
                merged.append((source, LogTailer(path)))

        if once or not merged:
            return

        iterators: list[Iterator[str | None]] = [
            t.lines(yield_idle=True) for _, t in merged
        ]
        sources: list[str] = [s for s, _ in merged]
        consumed = [False] * len(sources)

        while not self._stop.is_set():
            advanced = False
            for i, it in enumerate(iterators):
                if consumed[i]:
                    continue
                try:
                    line = next(it, None)
                except OSError:
                    consumed[i] = True
                    continue
                if line is None:
                    continue
                advanced = True
                yield sources[i], line

                if max_lines is not None:
                    max_lines -= 1
                    if max_lines <= 0:
                        return

            if all(consumed):
                return
            if not advanced:
                # Nothing new anywhere: hand control back so the caller can
                # flush sources whose idle window has elapsed.
                yield None, None
            time.sleep(0.05)

    def _source_name(self, path: Path) -> str:
        prefix = self.config.source_prefix
        if prefix:
            return f"{prefix.rstrip('/')}/{path.name}"
        return path.name

    def _buffer(self, source: str, line: str) -> None:
        self._buffers.setdefault(source, []).append(line)
        self._last_flush.setdefault(source, time.monotonic())

    def _should_flush(self, source: str) -> bool:
        buf = self._buffers.get(source, [])
        elapsed = time.monotonic() - self._last_flush.get(source, 0)
        return len(buf) >= self.config.batch_size or elapsed >= self.config.flush_seconds

    def _flush_due(self) -> int:
        """Flush any source whose batch-or-idle window has elapsed."""
        shipped = 0
        for source in list(self._buffers):
            if self._buffers[source] and self._should_flush(source):
                shipped += self._flush(source)
        return shipped

    def _flush(self, source: str) -> int:
        lines = self._buffers.pop(source, [])
        self._last_flush.pop(source, None)
        if not lines:
            return 0
        reports = self.backend.analyze(source, lines)
        if reports and self.on_report:
            for report in reports:
                report = dict(report)
                report.setdefault("source", source)
                self.on_report(report)
        logger.debug("analyzed %d lines from %s", len(lines), source)
        return 1


class ShipBackend:
    """Analysis via the Relog server: batch -> POST -> parsed reports."""

    def __init__(self, config: AgentConfig) -> None:
        self._shipper = Shipper(
            url=config.url,
            api_key=config.api_key,
            retry_max=config.retry_max,
            retry_base_seconds=config.retry_base_seconds,
            timeout=config.request_timeout,
        )

    def analyze(self, source: str, lines: list[str]) -> list[dict]:
        data = self._shipper.send(source, lines)
        return data.get("reports", []) if isinstance(data, dict) else []

    def close(self) -> None:
        self._shipper.close()


class LocalBackend:
    """Analysis on this machine using the user's own Groq API key."""

    def __init__(self, config: AgentConfig) -> None:
        from .analyzer import LocalAnalyzer

        self._analyzer = LocalAnalyzer(config.groq_api_key, config.groq_model)

    def analyze(self, source: str, lines: list[str]) -> list[dict]:
        return self._analyzer.analyze(lines)

    def close(self) -> None:
        pass


def create_agent(
    log_paths: Iterable[str | Path] | None = None,
    *,
    url: str | None = None,
    api_key: str | None = None,
    groq_api_key: str | None = None,
    groq_model: str | None = None,
    config_file: str | Path | None = None,
    **overrides: Any,
) -> RelogAgent:
    """Convenience factory: builds an :class:`AgentConfig` then an agent."""
    config = _build_config_from_args(
        log_paths or [],
        url=url,
        api_key=api_key,
        groq_api_key=groq_api_key,
        groq_model=groq_model,
        config_file=config_file,
        **overrides,
    )
    return RelogAgent(config)


def _build_config_from_args(
    log_paths: Iterable[str | Path],
    *,
    url: str | None,
    api_key: str | None,
    groq_api_key: str | None,
    groq_model: str | None,
    config_file: str | Path | None,
    **overrides: Any,
) -> AgentConfig:
    config = AgentConfig()
    if config_file:
        config = AgentConfig.from_file(config_file)
    config.apply_env()
    if log_paths:
        config.log_paths = [Path(p) for p in log_paths]
    if url:
        config.url = url
    if api_key:
        config.api_key = api_key
    if groq_api_key:
        config.groq_api_key = groq_api_key
    if groq_model:
        config.groq_model = groq_model
    for key, value in overrides.items():
        if value is not None:
            setattr(config, key, value)
    return config