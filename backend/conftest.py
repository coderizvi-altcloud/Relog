"""Ensure ``app`` is importable and tests never touch the real ``relog.db``.

``DATABASE_URL`` is pointed at a throwaway SQLite file *before* the app package
is imported anywhere, so the app's database engines and the ``settings``
singleton (both built at import time) are bound to the test database.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

_TEST_DB_DIR = tempfile.mkdtemp(prefix="relog-test-db-")
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{_TEST_DB_DIR}/test.db")