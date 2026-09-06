"""Test-suite isolation.

Runs before any ``app.*`` module is imported: the real backend ``.env``
(Neon Postgres, live Upstash Redis) is deliberately *not* used by unit tests.
DATABASE_URL points at an on-disk SQLite file and REDIS_URL is cleared so the
in-memory stores kick in — hermetic, fast, no network.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="relog-tests-")) / "relog_test.db"

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP}"
os.environ["REDIS_URL"] = ""
os.environ["ENVIRONMENT"] = "dev"