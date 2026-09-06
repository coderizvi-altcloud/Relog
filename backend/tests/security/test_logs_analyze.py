"""Regression tests for the arbitrary-file-read fix on POST /logs/analyze.

The endpoint must only ever read files whose *resolved* path lies inside a
configured allowlisted base directory — not arbitrary client-supplied paths.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from app.core import config
from app.api.v1.endpoints import logs as logs_ep


class _FakeExplainer:
    """Deterministic stand-in for the Groq explainer (no network).

    ``_pick_explainer`` is monkeypatched to return one of these so the positive
    analyze tests exercise persistence/publishing without burning (or tripping
    the rate limit on) the real free-tier key.
    """

    def explain(self, error_line: str, context: list[str] | None = None) -> str:
        return "Meaning: fake explanation\nLikely cause: fake\nNext step: fake"


@pytest.fixture(autouse=True)
def _offline_explainer(monkeypatch):
    monkeypatch.setattr(logs_ep, "_pick_explainer", lambda *a, **k: _FakeExplainer())


def test_analyze_rejects_absolute_path_outside_allowed_dir(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": "/etc/passwd", "tail_lines": 100},
    )
    assert resp.status_code == 403


def test_analyze_rejects_relative_path(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": "app.log", "tail_lines": 100},
    )
    assert resp.status_code == 400


def test_analyze_rejects_when_no_allowed_dir_configured(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [])
    log = allowed_log_dir / "app.log"
    log.write_text("2025-09-05 15:30:02 ERROR boom\n")
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": str(log), "tail_lines": 100},
    )
    assert resp.status_code == 403


def test_analyze_rejects_nested_path_escaping_allowed_dir(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    outside = Path(tempfile.mkdtemp(prefix="relog-secret-")) / "secret.txt"
    outside.write_text("secret contents")
    evil = allowed_log_dir / ".." / outside.parent.name / "secret.txt"
    evil.parent.mkdir(parents=True, exist_ok=True)
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": str(evil), "tail_lines": 100},
    )
    assert resp.status_code == 403


def test_analyze_rejects_symlink_that_escapes_allowed_dir(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    outside = Path(tempfile.mkdtemp(prefix="relog-secret-")) / "secret.txt"
    outside.write_text("secret contents")
    link = allowed_log_dir / "innocent.log"
    link.symlink_to(outside)
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": str(link), "tail_lines": 100},
    )
    assert resp.status_code == 403


def test_analyze_accepts_file_inside_allowed_dir(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    log = allowed_log_dir / "app.log"
    log.write_text("2025-09-05 15:30:02 ERROR Database connection refused\n")
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": str(log), "tail_lines": 100},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["errors_found"] >= 1
    assert payload["source"] == "app.log"


def test_analyze_cannot_be_called_by_numeric_traversal(client, auth_headers, allowed_log_dir, monkeypatch):
    """Only path-resolution/allowlist logic is reachable, no raw open()."""
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": f"{allowed_log_dir}/../../../etc/passwd", "tail_lines": 100},
    )
    assert resp.status_code == 403


def test_analyze_requires_authentication(client, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    resp = client.post(
        "/api/v1/logs/analyze",
        json={"path": str(allowed_log_dir / "app.log"), "tail_lines": 100},
    )
    assert resp.status_code == 401


def test_analyze_accepts_symlink_that_resolves_inside_allowed_dir(client, auth_headers, allowed_log_dir, monkeypatch):
    """A symlink whose *target* stays inside the allowed dir is permitted."""
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    real = allowed_log_dir / "real.log"
    real.write_text("2025-09-05 15:30:02 ERROR boom\n")
    alias = allowed_log_dir / "alias.log"
    alias.symlink_to(real.name)
    resp = client.post(
        "/api/v1/logs/analyze",
        headers=auth_headers,
        json={"path": str(alias), "tail_lines": 100},
    )
    assert resp.status_code == 200