"""Tests for the agent's local (Groq-key) mode: .env pickup, error
detection and the httpx-based Groq client (no groq SDK needed).
"""

from __future__ import annotations

import relog_agent.analyzer as analyzer
from relog_agent.analyzer import LocalAnalyzer, _detect
from relog_agent.config import load_env_file


class _FakeResponse:
    def __init__(self, status_code=200):
        self.status_code = status_code

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "Meaning: it broke.\nNext step: fix it."}}]}


def test_detect_flags_uppercase_error_line():
    """Bare uppercase 'ERROR' (no keyword marker) must be flagged."""
    assert _detect("2026-09-06 10:00:00 ERROR Database connection refused on 5432")[0]
    assert _detect("psycopg2.OperationalError: could not connect to server")[0]


def test_load_env_file_parses_dotenv(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# Groq key\nGROQ_API_KEY = gsk_abc123\nGROQ_MODEL=\"x\"\n")
    loaded = load_env_file(env)
    assert loaded == {"GROQ_API_KEY": "gsk_abc123", "GROQ_MODEL": "x"}
    assert load_env_file(tmp_path / "missing.env") == {}


def test_groq_local_client_posts_to_groq(monkeypatch):
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["headers"] = kwargs["headers"]
        captured["messages"] = kwargs["json"]["messages"]
        return _FakeResponse()

    monkeypatch.setattr(analyzer.httpx, "post", fake_post)

    client = analyzer.GroqLocalClient("gsk_test123", "qwen/qwen3.8-27b")
    out = client.explain("ERROR boom", ["ctx line"])

    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer gsk_test123"
    assert "boom" in captured["messages"][1]["content"]
    assert "fix it." in out


def test_groq_local_client_surfaces_provider_error(monkeypatch):
    class _Err:
        def raise_for_status(self):
            raise RuntimeError("Client error '401 Unauthorized'")

    monkeypatch.setattr(analyzer.httpx, "post", lambda *a, **k: _Err())

    client = analyzer.GroqLocalClient("gsk_bad", "qwen/qwen3.8-27b")
    out = client.explain("ERROR boom", [])
    assert "401" in out


def test_local_analyzer_builds_reports(monkeypatch):
    class _FakeGroq:
        def __init__(self, api_key, model):
            self.model = model

        def explain(self, line, context):
            return "Meaning: x.\nLikely cause: y.\nNext step: z."

    monkeypatch.setattr(analyzer, "GroqLocalClient", _FakeGroq)

    reports = LocalAnalyzer("gsk_key", "qwen/qwen3.8-27b").analyze(
        ["all good here", "ERROR boom happened", "clean again"]
    )

    assert len(reports) == 1
    assert reports[0]["error"] == "ERROR boom happened"
    assert "Likely cause" in reports[0]["summary"]
    assert reports[0]["line_no"] == 1