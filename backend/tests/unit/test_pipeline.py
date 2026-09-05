"""Unit tests for the LangGraph pipeline (dry-run, no LLM)."""

from app.services.pipeline import RelogPipeline


def test_no_errors_yields_empty_reports():
    lines = [
        "2025-09-05 15:30:01 INFO  server started",
        "2025-09-05 15:30:02 INFO  health check ok",
    ]
    reports = RelogPipeline(explainer=None).process(lines)
    assert reports == []


def test_errors_are_reported_with_line_numbers():
    lines = [
        "2025-09-05 15:30:01 INFO  server started",
        "2025-09-05 15:30:02 ERROR Database connection refused",
        "2025-09-05 15:30:03 INFO  retrying",
    ]
    reports = RelogPipeline(explainer=None).process(lines)
    assert len(reports) == 1
    assert reports[0].lineno == 1
    assert reports[0].level == "error"


def test_start_at_offsets_line_numbers():
    reports = RelogPipeline(explainer=None).process(
        ["2025-09-05 15:30:02 ERROR Database connection refused"], start_at=50
    )
    assert reports[0].lineno == 50


def test_multiple_errors_reported():
    lines = [
        "Traceback (most recent call last):",
        "AttributeError: 'NoneType' object has no attribute 'id'",
        "2025-09-05 15:30:05 ERROR timeout",
    ]
    reports = RelogPipeline(explainer=None).process(lines)
    assert len(reports) == 3