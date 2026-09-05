"""Unit tests for the agent's local analysis mode."""

from relog_agent.analyzer import LocalAnalyzer, _detect


def test_detect_flags_errors_and_ignores_info():
    assert _detect("INFO  server started") == (False, "")
    assert _detect("ERROR Database connection refused")[0]
    assert _detect("Traceback (most recent call last):")[0]
    assert _detect("AttributeError: 'NoneType' object has no attribute 'id'")[0]
    assert _detect("WARNING timeout waiting for queue")[0]


def test_local_analyzer_without_groq_key_flags_only():
    lines = [
        "INFO boot",
        "ERROR Database connection refused on 5432",
        "INFO retrying",
        "Traceback (most recent call last):",
    ]
    reports = LocalAnalyzer(groq_api_key="", model="x").analyze(lines)
    assert len(reports) == 2
    assert reports[0]["error"] == "ERROR Database connection refused on 5432"
    assert reports[0]["summary"].startswith("Flagged because")
    assert reports[0]["line_no"] == 1
    assert set(reports[0]) == {"error", "summary", "level", "line_no"}