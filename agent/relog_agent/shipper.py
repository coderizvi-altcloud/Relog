"""Delivery of log batches to the Relog API with retry and backoff."""

from __future__ import annotations

import random
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from .exceptions import AuthenticationError, ShippingError

_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")


def ensure_secure_url(url: str) -> str:
    """Refuse to send keys/logs over plaintext ``http`` to remote hosts.

    Plaintext is allowed only for loopback addresses (local development).
    """
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme == "https":
        return url
    if scheme == "http" and (host in _LOOPBACK_HOSTS or host.startswith("127.")):
        return url
    raise ValueError(
        f"Refusing to send Relog API keys and log lines over plaintext "
        f"'{scheme}' to '{host}'. Use an https:// URL (or a loopback address "
        f"for local development)."
    )


class Shipper:
    """POST batches of raw log lines to ``POST <url>/api/v1/logs/stream``."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        retry_max: int = 5,
        retry_base_seconds: float = 1.0,
        timeout: float = 20.0,
    ) -> None:
        ensure_secure_url(url)
        self.endpoint = f"{url.rstrip('/')}/api/v1/logs/stream"
        self.api_key = api_key
        self.retry_max = retry_max
        self.retry_base_seconds = retry_base_seconds
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout)

    def __repr__(self) -> str:
        return f"Shipper(endpoint={self.endpoint!r}, api_key=<redacted>)"

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key}

    def send(self, source: str, lines: list[str]) -> dict[str, Any]:
        """Send one batch. Returns the parsed response on success.

        Raises :class:`AuthenticationError` when the backend rejects the key,
        and :class:`ShippingError` when delivery fails after retries.
        """
        if not self.api_key:
            raise AuthenticationError("No API key configured")
        payload = {"source": source, "lines": lines}

        for attempt in range(self.retry_max):
            try:
                resp = self._client.post(
                    self.endpoint,
                    json=payload,
                    headers=self._headers(),
                )
            except httpx.RequestError as exc:
                if attempt == self.retry_max - 1:
                    raise ShippingError(f"network failure: {exc}") from exc
            else:
                if resp.status_code in (401, 403):
                    raise AuthenticationError(
                        f"backend rejected API key ({resp.status_code}): {resp.text}"
                    )
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code >= 500:
                    if attempt == self.retry_max - 1:
                        raise ShippingError(
                            f"backend error {resp.status_code}: {resp.text}"
                        )
                else:
                    raise ShippingError(f"unexpected status {resp.status_code}: {resp.text}")

            delay = self.retry_base_seconds * (2**attempt) + random.uniform(0, 0.25)
            time.sleep(delay)

        raise ShippingError("delivery failed after retries")  # unreachable fallback

    def close(self) -> None:
        self._client.close()