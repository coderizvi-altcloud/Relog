"""Auto-discover log files inside a project directory."""

from __future__ import annotations

import os
from pathlib import Path

# Directories that are never worth scanning for user log files.
_EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vscode",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
}

_COMMON_NAMES = {
    "app.log",
    "application.log",
    "error.log",
    "errors.log",
    "server.log",
    "access.log",
    "output.log",
    "nohup.out",
    "debug.log",
    "info.log",
    "console.log",
}

_LOG_EXTENSIONS = {".log", ".out"}


def _is_excluded(part: str) -> bool:
    return part.startswith(".") and part not in {".log",} or part in _EXCLUDED_DIRS


def discover_logs(
    directory: str | Path,
    *,
    max_depth: int = 3,
    limit: int = 20,
    extensions: set[str] | None = None,
) -> list[Path]:
    """Return up to ``limit`` log files found under ``directory``.

    Uses a depth-limited walk: common log *directories* (``logs/``, ``log/``,
    ``var/log/``, ``backend/``) are explored more eagerly; everything else is
    capped at shallow depth. Dot-directories and dependency trees are skipped.
    """
    base = Path(directory).resolve()
    extensions = extensions or _LOG_EXTENSIONS
    if not base.is_dir():
        return []

    candidates: list[Path] = []

    def walk(root: Path, depth: int) -> None:
        if depth > max_depth or len(candidates) >= limit:
            return
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name)
        except OSError:
            return
        for entry in entries:
            name = entry.name
            if entry.is_dir():
                if name in _EXCLUDED_DIRS or entry.name.startswith("."):
                    continue
                # Eager directories get an extra hop; otherwise +1.
                extra = 1 if name in {"logs", "log", "var", "backend", "src"} else 0
                walk(entry, depth + extra)
            elif entry.is_file():
                is_log = entry.suffix.lower() in extensions or name in _COMMON_NAMES
                if is_log:
                    candidates.append(entry)
                    if len(candidates) >= limit:
                        return

    walk(base, 0)
    return candidates


def default_log_paths(directory: str | Path, limit: int = 5) -> list[Path]:
    """Best-effort default: common names anywhere + everything in logs/ dirs."""
    base = Path(directory).resolve()
    paths: list[Path] = []

    for name in _COMMON_NAMES:
        p = base / name
        if p.is_file() and p not in paths:
            paths.append(p)

    for sub in ("logs", "log", "var/log"):
        d = base / sub
        if d.is_dir():
            for p in sorted(d.glob("*")):
                if p.is_file() and p.suffix.lower() in _LOG_EXTENSIONS and p not in paths:
                    paths.append(p)
                    if len(paths) >= limit:
                        break
    return paths