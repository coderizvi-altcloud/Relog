"""Unit tests for relog_agent.ingester and discovery."""

import os
import time
from pathlib import Path

from relog_agent.discovery import default_log_paths, discover_logs
from relog_agent.ingester import LogTailer, read_existing_lines


def _collect(gen, n: int, timeout: float = 3.0) -> list[str]:
    out: list[str] = []
    start = time.monotonic()
    it = iter(gen)
    while len(out) < n and time.monotonic() - start < timeout:
        try:
            line = next(it)
        except StopIteration:
            break
        out.append(line)
    return out


def test_tailer_reads_existing_lines(tmp_path: Path):
    f = tmp_path / "app.log"
    f.write_text("INFO boot\nERROR boom\n")
    tailer = LogTailer(f, start_offset=0)
    assert _collect(tailer.lines(), 2) == ["INFO boot", "ERROR boom"]


def test_tailer_sees_appended_lines(tmp_path: Path):
    f = tmp_path / "app.log"
    f.write_text("INFO boot\n")
    tailer = LogTailer(f)  # offset = current size -> skips existing content

    def writer():
        time.sleep(0.4)
        with open(f, "a") as h:
            h.write("ERROR late failure\n")

    import threading

    threading.Thread(target=writer).start()
    assert _collect(tailer.lines(), 1) == ["ERROR late failure"]


def test_tailer_handles_rotation(tmp_path: Path):
    f = tmp_path / "app.log"
    f.write_text("line1\n")
    tailer = LogTailer(f)

    def rotate():
        time.sleep(0.4)
        os.remove(f)
        f.write_text("fresh start\nERROR rotated\n")

    import threading

    threading.Thread(target=rotate).start()
    lines = _collect(tailer.lines(), 2, timeout=5.0)
    assert lines[0] == "fresh start"


def test_read_existing_lines(tmp_path: Path):
    f = tmp_path / "app.log"
    f.write_text("a\nb\n")
    assert read_existing_lines(f) == ["a", "b"]


def test_discover_finds_logs(tmp_path: Path):
    (tmp_path / "app.log").write_text("x")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "server.log").write_text("x")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "fake.log").write_text("x")

    found = discover_logs(tmp_path)
    names = {p.name for p in found}
    assert "app.log" in names
    assert "server.log" in names
    assert "fake.log" not in names


def test_default_log_paths_prefers_common_names(tmp_path: Path):
    (tmp_path / "error.log").write_text("x")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "server.log").write_text("x")
    paths = default_log_paths(tmp_path)
    assert paths[0].name == "error.log"
    assert any(p.name == "server.log" for p in paths)