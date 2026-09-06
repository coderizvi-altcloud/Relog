"""Tests for the continuous, live-monitoring path.

Covers the SSE feed, the shared analyze+persist+publish path, the background
tail watcher, and the allow-list boundary on ``/logs/watch``.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time

from app.core import config
from app.services.event_bus import bus


class FakeExplainer:
    """Deterministic stand-in for GroqErrorExplainer (no network)."""

    def explain(self, error_line: str, context: list[str] | None = None) -> str:
        return "Meaning: fake explanation\nLikely cause: fake\nNext step: fake"


def test_events_requires_authentication(client):
    resp = client.get("/api/v1/logs/events")
    assert resp.status_code == 401


def test_event_stream_frames_reports():
    """The SSE generator emits reports published for the same user in real time.

    Subscribes inside a running loop (as a real SSE client does) and publishes
    from a background thread — the same shape as an agent/watcher shipping
    reports while the dashboard listens.
    """
    from app.api.v1.endpoints.logs import _sse_stream

    user_id = "user_security_test"
    bus.start()  # pub/sub loop runs on its own daemon thread

    def publish_later():
        time.sleep(0.4)
        bus.publish(
            user_id,
            {
                "type": "report",
                "source": "app.log",
                "line_no": 3,
                "level": "error",
                "error": "boom",
                "summary": "explained live",
                "ts": "now",
            },
        )

    async def drive() -> str:
        gen = _sse_stream(user_id)
        first = await anext(gen)
        assert ": connected" in first
        threading.Thread(target=publish_later, daemon=True).start()
        try:
            return await asyncio.wait_for(anext(gen), timeout=8)
        finally:
            await gen.aclose()

    frame = asyncio.run(drive())
    payload = frame.split("data: ", 1)[1]
    evt = json.loads(payload)
    assert evt["type"] == "report"
    assert evt["error"] == "boom"
    assert evt["summary"] == "explained live"


def test_analyze_and_persist_persists_and_publishes(client, monkeypatch):
    """The shared analyzer persists each report and emits a live-feed event."""
    from app.core.database import SessionLocal
    from app.models.log_report import LogReport
    from app.services.analyzer import analyze_and_persist

    user_id = "user_security_test"
    published: list[dict] = []
    monkeypatch.setattr(bus, "publish", lambda uid, event: published.append(event))

    with SessionLocal() as db:
        reports = analyze_and_persist(
            db,
            user_id=user_id,
            source="unit.log",
            lines=[
                "2025-09-05 15:40:02 ERROR boom during one-shot",
                "2025-09-05 15:40:03 WARNING retrying in 3s",
            ],
            explainer=FakeExplainer(),
        )
        stored = (
            db.query(LogReport)
            .filter(LogReport.user_id == user_id, LogReport.source == "unit.log")
            .all()
        )

    assert len(reports) >= 1
    assert len(stored) == len(reports), "persisted reports must match the analysis"
    assert len(published) == len(reports), "analyzed reports must reach the live feed"
    for event in published:
        assert event["type"] == "report"
        assert event["source"] == "unit.log"
        assert event["error"]
        assert event["summary"]


def test_watch_source_tails_and_persists(client, allowed_log_dir, monkeypatch):
    """A started watcher tail-follows the file and persists new errors."""
    from app.core.database import SessionLocal
    from app.models.log_report import LogReport
    from app.services.watcher import watch_registry

    monkeypatch.setattr(bus, "publish", lambda uid, event: None)

    log = allowed_log_dir / "live.log"
    log.write_text("# head\n")
    user_id = "user_security_test"
    watch_registry.start(user_id, log, None, explainer=FakeExplainer())
    try:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write("2025-09-05 16:00:01 ERROR boom during continuous tail\n")

        deadline = time.time() + 12
        persisted = None
        while time.time() < deadline:
            with SessionLocal() as db:
                persisted = (
                    db.query(LogReport)
                    .filter(LogReport.user_id == user_id, LogReport.source == "live.log")
                    .first()
                )
            if persisted is not None:
                break
            time.sleep(0.3)
        assert persisted is not None, "continuous watcher never persisted a report"
        assert "boom" in persisted.error_line
    finally:
        watch_registry.stop(user_id, str(log))


def test_watch_endpoint_start_list_and_stop(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    from app.services.watcher import watch_registry

    # Keep the background tail worker offline (no real Groq calls in tests).
    monkeypatch.setattr(watch_registry, "_explainer", FakeExplainer())

    log = allowed_log_dir / "app.log"
    log.write_text("2025-09-05 15:00:01 ERROR seeded error\n")
    try:
        resp = client.post("/api/v1/logs/watch", headers=auth_headers, json={"path": str(log)})
        assert resp.status_code == 200
        assert resp.json()["source"] == "app.log"

        watches = client.get("/api/v1/logs/watchers", headers=auth_headers).json()
        assert any(w["path"] == str(log) for w in watches)

        stop = client.post("/api/v1/logs/watch/stop", headers=auth_headers, json={"path": str(log)})
        assert stop.json()["stopped"] is True
        stop_again = client.post(
            "/api/v1/logs/watch/stop", headers=auth_headers, json={"path": str(log)}
        )
        assert stop_again.json()["stopped"] is False
    finally:
        watch_registry.stop("user_security_test", str(log))


def test_watch_rejects_path_outside_allowed_dir(client, auth_headers, allowed_log_dir, monkeypatch):
    monkeypatch.setattr(config.settings, "allowed_log_dirs", [str(allowed_log_dir)])
    resp = client.post("/api/v1/logs/watch", headers=auth_headers, json={"path": "/etc/passwd"})
    assert resp.status_code == 403