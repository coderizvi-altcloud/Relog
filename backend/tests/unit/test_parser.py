"""Unit tests for the log parser and error-line heuristics."""

from app.services.parser import is_error_line, parse_line


def test_benign_info_line_not_error():
    is_err, _ = is_error_line("2025-09-05 15:30:01 INFO  server started")
    assert not is_err


def test_level_token_error_detected():
    is_err, reason = is_error_line("15:30:02 ERROR connection refused")
    assert is_err
    assert "error" in reason


def test_traceback_marker_detected():
    is_err, _ = is_error_line("Traceback (most recent call last):")
    assert is_err


def test_timeout_marker_detected():
    assert is_error_line("WARNING timeout waiting for queue")[0]


def test_parse_line_assigns_arguably_error_level_when_no_token():
    rec = parse_line("Traceback (most recent call last):", 3)
    assert rec.is_error
    assert rec.level == "error"
    assert rec.lineno == 3


def test_parse_line_infers_level_from_token():
    rec = parse_line("15:30:02 ERROR boom", 0)
    assert rec.level == "error"
    rec = parse_line("15:30:02 WARNING slow", 0)
    assert rec.level == "warning"


def test_parse_line_extracts_timestamp():
    rec = parse_line("2025-09-05 15:30:02 ERROR boom", 0)
    assert rec.timestamp == "2025-09-05 15:30:02"