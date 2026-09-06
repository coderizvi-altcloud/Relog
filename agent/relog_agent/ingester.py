"""Continuous file reader that behaves like ``tail -f``.

Self-contained copy kept deliberately dependency-free so the agent package
stays lightweight when installed into other people's projects.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path


class LogTailer:
    """Yield new lines appended to a file, sleeping while the file is idle.

    ``start_offset`` lets the caller decide whether to skip existing content
    (pass the current file size) or replay the whole file (pass 0).
    """

    def __init__(self, path: str | Path, *, start_offset: int | None = None) -> None:
        self.path = str(path)
        self._offset = start_offset if start_offset is not None else self._current_size()

    def _current_size(self) -> int:
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def lines(
        self, *, poll_seconds: float = 0.2, yield_idle: bool = False
    ) -> Iterator[str | None]:
        """Yield new lines appended to a file, sleeping while the file is idle.

        With ``yield_idle=True`` a ``None`` is yielded on every empty poll so
        callers can notice quiescence and flush time-based work; ``None`` is
        never produced otherwise (lines are stripped, non-empty strings).
        """
        handle = open(self.path, encoding="utf-8", errors="replace")
        handle.seek(self._offset)
        stat = os.fstat(handle.fileno())
        dev, ino = stat.st_dev, stat.st_ino
        try:
            while True:
                line = handle.readline()
                if line:
                    self._offset = handle.tell()
                    yield line.rstrip("\n")
                    continue
                # Nothing new. Detect rotation (file replaced) and truncation.
                try:
                    st = os.stat(self.path)
                except OSError:
                    st = None
                if st is not None:
                    if (st.st_dev, st.st_ino) != (dev, ino):
                        # File replaced (logrotate rename/create): reopen it.
                        handle.close()
                        handle = open(self.path, encoding="utf-8", errors="replace")
                        handle.seek(0)
                        self._offset = 0
                        dev, ino = st.st_dev, st.st_ino
                    elif handle.tell() > st.st_size:
                        # Truncated in place: rewind within the same file.
                        handle.seek(0)
                        self._offset = 0
                time.sleep(poll_seconds)
                if yield_idle:
                    yield None
        finally:
            handle.close()


def read_existing_lines(path: str | Path) -> list[str]:
    """Read all current lines of a file (used by ``--once`` / failfast modes)."""
    return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()