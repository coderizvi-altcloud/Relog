"""Continuous log source ingester.

Reads lines from a log source (currently a file tailed like ``tail -f``)
and yields them one at a time. Keeps the tail position so it can resume
without re-reading already seen lines.
"""

from __future__ import annotations

import os
from collections.abc import Iterator


class LogIngester:
    """Continuously read lines appended to a log file.

    Tracks the byte offset so a restart resumes where it left off instead
    of replaying the whole file.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._offset = 0

    def _locate_offset(self) -> int:
        """Return file size to start tailing from (ignore existing history)."""
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def start(self) -> None:
        self._offset = self._locate_offset()

    def lines(self) -> Iterator[str]:
        """Yield new lines continuously, blocking while the file is idle."""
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
                        # File replaced (logrotate): reopen and start fresh.
                        handle.close()
                        handle = open(self.path, encoding="utf-8", errors="replace")
                        handle.seek(0)
                        self._offset = 0
                        dev, ino = st.st_dev, st.st_ino
                    elif handle.tell() > st.st_size:
                        handle.seek(0)
                        self._offset = 0
                yield from self._wait_for_data(handle)
        finally:
            handle.close()

    @staticmethod
    def _wait_for_data(handle) -> Iterator[str]:
        import time

        while True:
            time.sleep(0.2)
            line = handle.readline()
            if line:
                yield line.rstrip("\n")
                return
