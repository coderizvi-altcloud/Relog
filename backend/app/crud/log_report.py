"""CRUD for persisted log reports."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.log_report import LogReport


def create_log_report(
    db: Session,
    *,
    user_id: str,
    source: str,
    line_no: int,
    level: str,
    error_line: str,
    summary: str,
) -> LogReport:
    row = LogReport(
        user_id=user_id,
        source=source,
        line_no=line_no,
        level=level,
        error_line=error_line,
        summary=summary,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_log_reports(db: Session, user_id: str, limit: int = 50) -> list[LogReport]:
    return (
        db.query(LogReport)
        .filter(LogReport.user_id == user_id)
        .order_by(LogReport.created_at.desc())
        .limit(limit)
        .all()
    )