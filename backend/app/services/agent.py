"""Agent CLI: run on the user's machine to continuously ship log lines.

Tails a local log file (like ``tail -f``) and POSTs batches every
``--flush-seconds`` (or when ``--batch-size`` is reached) to the Relog
backend, which analyzes them and returns JSON error reports.

Usage:
    python -m app.services.agent
        --log /var/log/app.log
        --url http://localhost:8000
        --token <user-jwt>
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from .ingester import LogIngester  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Ship user logs to the Relog backend.")
    parser.add_argument("--log", required=True, help="path to the log file to tail")
    parser.add_argument("--url", default=os.getenv("RELOG_URL", "http://localhost:8000"))
    parser.add_argument("--token", default=os.getenv("RELOG_TOKEN"))
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--flush-seconds", type=float, default=5.0)
    parser.add_argument("--source", default=None, help="name for the log source")
    args = parser.parse_args()

    if not args.token:
        parser.error("--token is required (the user's JWT)")


    ingester = LogIngester(args.log)
    ingester.start()
    source = args.source or Path(args.log).name

    endpoint = f"{args.url.rstrip('/')}/api/v1/logs/stream"
    headers = {"Authorization": f"Bearer {args.token}"}

    print(f"[agent] tailing {args.log} -> {endpoint}")
    buffer: list[str] = []
    last_flush = time.monotonic()

    def flush() -> None:
        nonlocal last_flush
        if not buffer:
            return
        payload = {"source": source, "lines": buffer[:]}
        buffer.clear()
        last_flush = time.monotonic()
        try:
            resp = httpx.post(endpoint, json=payload, headers=headers, timeout=20)
            resp.raise_for_status()
            data = resp.json()
            if data["errors_found"]:
                for r in data["reports"]:
                    print(f"\n--- error @ line {r['line_no']} [{r['level']}] ---")
                    print(r["error"])
                    print(r["summary"])
        except httpx.HTTPStatusError as exc:
            print(f"[agent] backend rejected batch: {exc.response.status_code} "
                  f"{exc.response.text}", file=sys.stderr)
        except httpx.RequestError as exc:
            print(f"[agent] cannot reach backend: {exc}", file=sys.stderr)

    try:
        for line in ingester.lines():
            buffer.append(line)
            if len(buffer) >= args.batch_size or time.monotonic() - last_flush >= args.flush_seconds:
                flush()
    except KeyboardInterrupt:
        flush()
        print("\n[agent] stopped")


if __name__ == "__main__":
    main()