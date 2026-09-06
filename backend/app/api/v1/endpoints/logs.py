"""Ingest raw log lines and stream live reports to the dashboard.

Two ways into the system:

* **Agent / one-shot**: ``POST /logs/stream`` (batches shipped by the user's
  agent) and ``POST /logs/analyze`` (the backend reads the tail of a file).
* **Continuous**: ``POST /logs/watch`` starts a background ``tail -f`` on a
  backend file, and ``GET /logs/events`` streams reports to the dashboard in
  real time over server-sent events.

The uploader may authenticate with a Relog API key or JWT. If they instead
provide their **own Groq key** in the body, we explain errors with that key
and attribute reports to an ephemeral per-key user.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ....api.deps import get_current_user_id, get_current_user_id_optional, rate_limit_stream
from ....core import config
from ....core.database import get_db
from ....schemas.log import (
    AnalyzeRequest,
    AnalyzeResponse,
    LogBatchIn,
    LogReportOut,
    LogStreamOut,
    WatchInfo,
    WatchRequest,
    WatchStopRequest,
    WatchStopStatus,
)
from ....services.analyzer import analyze_and_persist
from ....services.event_bus import bus
from ....services.explainer import GroqErrorExplainer
from ....services.watcher import watch_registry

router = APIRouter(prefix="/logs", tags=["logs"])


def _ephemeral_user(groq_key: str) -> str:
    import hashlib

    digest = hashlib.sha256(groq_key.encode("utf-8")).hexdigest()[:12]
    return f"groq-{digest}"


def _resolve_allowed_log_path(requested: str) -> Path:
    """Resolve a requested log path and verify it stays inside an allowed base dir.

    This is the security boundary for file-reading endpoints: we never accept an
    arbitrary absolute path from the client. The path is expanded, resolved
    (following symlinks) and rejected unless the *resolved* result is inside one
    of the configured ``allowed_log_dirs`` bases. Because symlinks are followed
    before the ``is_relative_to`` check, a symlink pointing outside an allowed
    base is refused rather than escaped through.
    """
    candidate = Path(requested).expanduser()
    if not candidate.is_absolute():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="path must be an absolute path inside an allowed log directory",
        )

    allowed_bases = config.settings.allowed_log_dirs or []
    if not allowed_bases:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "No allowed log directories are configured on the server "
                "(set ALLOWED_LOG_DIRS in the backend .env)."
            ),
        )
    bases = [Path(base).expanduser().resolve() for base in allowed_bases]
    resolved = candidate.resolve()
    if not any(resolved.is_relative_to(base) for base in bases):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="path is outside the configured allowed log directories",
        )
    return resolved


def _pick_explainer(groq_api_key: str | None, groq_model: str | None) -> GroqErrorExplainer | None:
    """Prefer the caller's own Groq key, else fall back to the server's."""
    if groq_api_key:
        return GroqErrorExplainer(
            model=groq_model or config.settings.groq_model,
            api_key=groq_api_key,
        )
    return None


async def _sse_stream(user_id: str):
    """Yield SSE frames for a user's live reports.

    Polls the event-bus queue with ``get_nowait`` (rather than awaiting
    ``get``) so publishes arriving from the event-bus's own thread never touch
    cross-loop future semantics.
    """
    queue = bus.subscribe(user_id)
    try:
        yield ": connected\n\n"
        while True:
            try:
                event = queue.get_nowait()
            except asyncio.QueueEmpty:
                await asyncio.sleep(0.5)
                continue
            yield f"data: {json.dumps(event, separators=(',', ':'))}\n\n"
    finally:
        bus.unsubscribe(user_id, queue)


@router.post("/stream", response_model=LogStreamOut)
def stream_logs(
    batch: LogBatchIn,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit_stream),
    user_id: str | None = Depends(get_current_user_id_optional),
):
    """Analyze a batch of log lines, explain any errors, and persist them."""
    explainer = _pick_explainer(batch.groq_api_key, batch.groq_model)

    # Auth: prefer Relog credentials; a plain Groq key is also accepted if
    # no Relog auth was supplied (the Groq key doubles as identity).
    if user_id is None:
        if not batch.groq_api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Provide an X-API-Key header, a bearer token, or a groq_api_key",
            )
        user_id = _ephemeral_user(batch.groq_api_key)

    results = analyze_and_persist(
        db,
        user_id=user_id,
        source=batch.source,
        lines=batch.lines,
        explainer=explainer,
    )

    return LogStreamOut(
        source=batch.source,
        total_lines=len(batch.lines),
        errors_found=len(results),
        reports=results,
    )


@router.post("/analyze", response_model=AnalyzeResponse)
def analyze_source(
    body: AnalyzeRequest,
    db: Session = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """One-shot: read a log file tail on the backend, analyze, persist."""
    path = _resolve_allowed_log_path(body.path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Log file not found: {body.path}",
        )

    source = body.source or path.name

    # Read the last ``tail_lines`` lines.
    lines: list[str] = []
    try:
        with open(path, "rb") as handle:
            # Walk backwards for the tail without loading the whole file.
            size = handle.seek(0, 2)
            block_size = 8192
            data = b""
            offset = size
            while offset > 0 and len(lines) < body.tail_lines:
                read = min(block_size, offset)
                offset -= read
                handle.seek(offset)
                data = handle.read(read) + data
                decoded = data.decode("utf-8", errors="replace")
                if "\n" in decoded:
                    chunks = decoded.splitlines()
                    lines = chunks[-body.tail_lines :] + lines
                    data = decoded.split("\n", 1)[0].encode("utf-8")
            if lines:
                lines = lines[-body.tail_lines :]
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot read log file: {exc}",
        )

    # Strip the typical first-line mangle when the tail cut mid-line.
    lines = [ln.rstrip("\n") for ln in lines]

    if not lines:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The log file is empty — no lines to analyze.",
        )

    results = analyze_and_persist(
        db,
        user_id=user_id,
        source=source,
        lines=lines,
        explainer=_pick_explainer(body.groq_api_key, body.groq_model),
    )

    return AnalyzeResponse(
        source=source,
        total_lines=len(lines),
        errors_found=len(results),
        reports=results,
    )


@router.get("/events")
async def stream_events(
    user_id: str = Depends(get_current_user_id),
):
    """Server-sent events: live reports for the authenticated user.

    The dashboard subscribes here and renders each ``report`` event as it is
    produced by the agent, a gated watcher, or a one-shot analysis.
    """
    return StreamingResponse(
        _sse_stream(user_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/watch", response_model=WatchInfo)
def watch_source(
    body: WatchRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Start continuously tailing a log file inside an allowed directory.

    New lines are analyzed periodically in the background; reports are
    persisted and pushed to the user's live feed.
    """
    path = _resolve_allowed_log_path(body.path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Log file not found: {body.path}",
        )
    info = watch_registry.start(user_id, path, body.source)
    return WatchInfo(path=info.path, source=info.source)


@router.post("/watch/stop", response_model=WatchStopStatus)
def stop_watch(
    body: WatchStopRequest,
    user_id: str = Depends(get_current_user_id),
):
    """Stop the watcher for a path (idempotent)."""
    stopped = watch_registry.stop(user_id, body.path)
    return WatchStopStatus(stopped=stopped)


@router.get("/watchers", response_model=list[WatchInfo])
def list_watchers(
    user_id: str = Depends(get_current_user_id),
):
    """Return the user's currently running watchers."""
    return watch_registry.list(user_id)