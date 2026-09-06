"""Tests for the agent-side summary output and CLI report printing."""

import io
import json
from contextlib import redirect_stdout

from relog_agent.agent import RelogAgent
from relog_agent.cli import _build_report_handler, build_parser
from relog_agent.config import AgentConfig


class _FakeBackend:
    def __init__(self, reports):
        self._reports = reports
        self.calls = []

    def analyze(self, source, lines):
        self.calls.append((source, lines))
        return list(self._reports)

    def close(self):
        pass


def test_flush_enriches_report_with_source():
    backend = _FakeBackend([{"error": "boom", "summary": "explained", "level": "error"}])
    seen = []
    agent = RelogAgent(
        AgentConfig(log_paths=["/tmp/nonexistent-x.log"], api_key="relog_x")
    )
    agent.backend = backend
    agent.on_report = seen.append
    agent._buffers["app.log"] = ["line one"]

    shipped = agent._flush("app.log")

    assert shipped == 1
    assert backend.calls[0] == ("app.log", ["line one"])
    assert seen[0]["source"] == "app.log"
    assert seen[0]["error"] == "boom"
    assert seen[0]["summary"] == "explained"


def test_flush_due_flushes_quiet_source_on_schedule():
    """A lone error line in a quiet file must flush on the idle window."""
    backend = _FakeBackend([{"error": "boom", "summary": "s", "level": "error"}])
    seen = []
    agent = RelogAgent(
        AgentConfig(
            log_paths=["/tmp/nonexistent-x.log"], api_key="relog_x", flush_seconds=1
        )
    )
    agent.backend = backend
    agent.on_report = seen.append
    agent._buffer("app.log", "2025-09-06 00:00:01 ERROR boom")
    agent._last_flush["app.log"] = agent._last_flush["app.log"] - 10  # window elapsed

    shipped = agent._flush_due()

    assert shipped == 1
    assert seen[0]["source"] == "app.log"
    assert "boom" in seen[0]["error"]


def test_config_accepts_string_log_paths():
    agent = RelogAgent(
        AgentConfig(log_paths=["/tmp/nonexistent-y.log"], api_key="relog_x")
    )
    assert all(isinstance(p, __import__("pathlib").Path) for p in agent.config.log_paths)


def test_default_printer_installed():
    args = build_parser().parse_args(["--log", "/tmp/x.log", "--api-key", "relog_x"])
    handler = _build_report_handler(args)
    assert handler is not None

    buf = io.StringIO()
    with redirect_stdout(buf):
        handler({"level": "error", "source": "app.log", "line_no": 4,
                 "error": "boom", "summary": "the summary"})
    out = buf.getvalue()
    assert "[ERROR] app.log line 4: boom" in out
    assert "the summary" in out


def test_quiet_suppresses_printer():
    args = build_parser().parse_args(
        ["--log", "/tmp/x.log", "--api-key", "relog_x", "--quiet"]
    )
    assert _build_report_handler(args) is None


def test_json_mode_prints_json_lines():
    args = build_parser().parse_args(
        ["--log", "/tmp/x.log", "--api-key", "relog_x", "--json"]
    )
    handler = _build_report_handler(args)

    buf = io.StringIO()
    with redirect_stdout(buf):
        handler({"level": "error", "source": "app.log", "line_no": 4,
                 "error": "boom", "summary": "s"})
    assert json.loads(buf.getvalue())["error"] == "boom"


def test_print_reports_overrides_quiet():
    args = build_parser().parse_args(
        ["--log", "/tmp/x.log", "--api-key", "relog_x", "--quiet", "--print-reports"]
    )
    assert _build_report_handler(args) is not None