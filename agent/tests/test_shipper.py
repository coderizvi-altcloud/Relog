"""Tests for the Shipper against a tiny local HTTP stub."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

from relog_agent.exceptions import AuthenticationError, ShippingError
from relog_agent.shipper import Shipper, ensure_secure_url

STREAM_PATH = "/api/v1/logs/stream"


class _Handler(BaseHTTPRequestHandler):
    backend_status = 200
    received: list = []
    headers_seen: dict = {}

    def do_POST(self):  # noqa: N802
        if self.path != STREAM_PATH:
            self.send_response(404)
            self.end_headers()
            return
        type(self).headers_seen = {k.lower(): v for k, v in self.headers.items()}
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).received.append(body)
        self.send_response(type(self).backend_status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        payload = {"source": body.get("source"), "total_lines": len(body.get("lines", [])),
                   "errors_found": 0, "reports": []}
        self.wfile.write(json.dumps(payload).encode())


class _Server:
    def __init__(self, status: int = 200) -> None:
        _Handler.backend_status = status
        _Handler.received = []
        _Handler.headers_seen = {}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()


def test_shipper_success():
    with _Server(status=200) as srv:
        shipper = Shipper(url=srv.url, api_key="relog_test", retry_max=1)
        resp = shipper.send("app.log", ["a", "b"])
        last = _Handler.received[-1]
        assert last["lines"] == ["a", "b"]
        assert resp["total_lines"] == 2
        shipper.close()


def test_shipper_missing_key_raises():
    with _Server(status=200) as srv:
        shipper = Shipper(url=srv.url, api_key="", retry_max=1)
        try:
            shipper.send("app.log", ["a"])
        except AuthenticationError:
            pass
        else:
            raise AssertionError("expected AuthenticationError")
        shipper.close()


def test_shipper_401_raises_authentication_error():
    with _Server(status=401) as srv:
        shipper = Shipper(url=srv.url, api_key="relog_bad", retry_max=1)
        try:
            shipper.send("app.log", ["a"])
        except AuthenticationError:
            pass
        else:
            raise AssertionError("expected AuthenticationError")
        shipper.close()


def test_shipper_500_after_retries_raises():
    with _Server(status=500) as srv:
        shipper = Shipper(url=srv.url, api_key="relog_test", retry_max=2, retry_base_seconds=0)
        try:
            shipper.send("app.log", ["a"])
        except ShippingError:
            pass
        else:
            raise AssertionError("expected ShippingError")
        shipper.close()


def test_shipper_sends_api_key_header_not_bearer():
    """The Relog key must go in X-API-Key (backend auth path), never the JWT bearer slot."""
    with _Server(status=200) as srv:
        shipper = Shipper(url=srv.url, api_key="relog_secret", retry_max=1)
        shipper.send("app.log", ["a"])
        assert _Handler.headers_seen.get("x-api-key") == "relog_secret"
        auth = _Handler.headers_seen.get("authorization")
        assert auth is None, "API key must not be sent via Authorization: Bearer"
        shipper.close()


def test_ensure_secure_url_blocks_plaintext_remote():
    try:
        ensure_secure_url("http://relog.example.com")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for plaintext remote URL")


def test_ensure_secure_url_allows_https_and_loopback():
    for url in ("https://relog.example.com", "http://localhost:8000", "http://127.0.0.1:8000"):
        assert ensure_secure_url(url) == url


def test_shipper_repr_redacts_api_key():
    shipper = Shipper(url="https://relog.example.com", api_key="relog_secret", retry_max=1)
    assert "relog_secret" not in repr(shipper)
    assert "redacted" in repr(shipper)
    shipper.close()