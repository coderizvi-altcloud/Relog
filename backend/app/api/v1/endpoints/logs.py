"""Ingest raw log lines (shipped by the user's agent) and return JSON reports.

The uploader may authenticate with a Relog API key or JWT. If they instead
provide their **own Groq key** in the body, we explain errors with that key
and attribute reports to an ephemeral per-key user.

Also exposes ``POST /logs/analyze`` which drives the "connect a source" flow
from the web UI: the backend reads the tail of a log file, runs the agent
pipeline, and returns errors plus solutions.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ....api.deps import get_current_user_id_optional, rate_limit_stream
from ....core import config
from ....crud.log_report import create_log_report
from ....schemas.log import (
    AnalyzeRequest,
    AnalyzeResponse,
    LogBatchIn,
    LogReportOut,
    LogStreamOut,
)
from ....core.database import get_db
from ....services.event_bus import bus
from ....services.explainer import GroqErrorExplainer
from ....services.pipeline import RelogPipeline

from ....api.deps import get_current_user_id

router = APIRouter(prefix="/logs", tags=["logs"])

_explainer: GroqErrorExplainer | None = None


def _get_pipeline(explainer: GroqErrorExplainer | None) -> RelogPipeline:
    global _explainer
    if explainer is not None:
        return RelogPipeline(explainer=explainer)
    if _explainer is None and config.settings.groq_key:
        _explainer = GroqErrorExplainer(model=config.settings.groq_model)
    return RelogPipeline(explainer=_explainer)


def _ephemeral_user(groq_key: str) -> str:
    import hashlib

    digest = hashlib.sha256(groq_key.encode("utf-8")).hexdigest()[:12]
    return f"groq-{digest}"


def _analyze_and_persist(
    db: Session,
    *,
    user_id: str,
    source: str,
    lines: list[str],
    explainer: GroqErrorExplainer | None,
) -> list[LogReportOut]:
    """Run the pipeline over ``lines`` and persist + return the reports."""
    pipeline = _get_pipeline(explainer)
    reports = pipeline.process(lines)
    results: list[LogReportOut] = []
    for r in reports:
        summary = r.meaning or f"Flagged because: {r.reason}"
        create_log_report(
            db,
            user_id=user_id,
            source=source,
            line_no=r.lineno,
            level=r.level,
            error_line=r.line,
            summary=summary,
        )
        results.append(
            LogReportOut(
                error=r.line,
                summary=summary,
                level=r.level,
                line_no=r.lineno,
            )
        )
    return results


@router.post("/stream", response_model=LogStreamOut)
def stream_logs(
    batch: LogBatchIn,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit_stream),
    user_id: str | None = Depends(get_current_user_id_optional),
):
    """Analyze a batch of log lines, explain any errors, and persist them."""
    # Choose the AI provider: the uploader's own Groq key wins, else the server's.
    explainer: GroqErrorExplainer | None = None
    if batch.groq_api_key:
        explainer = GroqErrorExplainer(
            model=batch.groq_model or config.settings.groq_model,
            api_key=batch.groq_api_key,
        )

    # Auth: prefer Relog credentials; a plain Groq key is also accepted if
    # no Relog auth was supplied (the Groq key doubles as identity).
    if user_id is None:
        if not batch.groq_api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Provide an X-API-Key header, a bearer token, or a groq_api_key",
            )
        user_id = _ephemeral_user(batch.groq_api_key)

    results = _analyze_and_persist(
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
    """Connect a source and run the agent: read a log file tail, analyze, persist."""
    path = Path(body.path).expanduser()
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Log file not found: {body.path}",
        )

    source = body.source or path.name

    # Read the last ``tail_lines`` lines.
    lines: list[str] = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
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

    explainer: GroqErrorExplainer | None = None
    if body.groq_api_key:
        explainer = GroqErrorExplainer(
            model=body.groq_model or config.settings.groq_model,
            api_key=body.groq_api_key,
        )

    results = _analyze_and_persist(
        db,
        user_id=user_id,
        source=source,
        lines=lines,
        explainer=explainer,
    )

    return AnalyzeResponse(
        source=source,
        total_lines=len(lines),
        errors_found=len(results),
        reports=results,
    )