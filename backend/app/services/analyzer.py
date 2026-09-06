"""Shared analysis, persistence and live-event publishing for log batches.

Every end-to-end path ships its lines through this module, so reports are
persisted exactly once and are also forwarded to the in-process event bus,
which the live-feed SSE endpoint reads from. This keeps the one-shot flows
(``/logs/stream``, ``/logs/analyze``) and the continuous watcher producing
identical behaviour.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..core import config
from ..crud.log_report import create_log_report
from ..schemas.log import LogReportOut
from .event_bus import bus
from .explainer import GroqErrorExplainer
from .pipeline import RelogPipeline

_explainer: GroqErrorExplainer | None = None


def get_pipeline(explainer: GroqErrorExplainer | None) -> RelogPipeline:
    """Build a pipeline, using ``explainer`` when supplied, else the server's."""
    global _explainer
    if explainer is not None:
        return RelogPipeline(explainer=explainer)
    if _explainer is None and config.settings.groq_key:
        _explainer = GroqErrorExplainer(model=config.settings.groq_model)
    return RelogPipeline(explainer=_explainer)


def analyze_and_persist(
    db: Session,
    *,
    user_id: str,
    source: str,
    lines: list[str],
    explainer: GroqErrorExplainer | None,
) -> list[LogReportOut]:
    """Run the pipeline over ``lines``, persist the reports, and stream them live.

    Published events mirror the ``LogReportOut`` fields plus ``source`` and
    ``ts`` so the dashboard can render a report card without any extra fetch.
    """
    pipeline = get_pipeline(explainer)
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
        bus.publish(
            user_id,
            {
                "type": "report",
                "source": source,
                "line_no": r.lineno,
                "level": r.level,
                "error": r.line,
                "summary": summary,
                "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
        )
    return results