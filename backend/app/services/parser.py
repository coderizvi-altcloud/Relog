"""Parse raw log lines into structured records and flag error-worthy lines."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Common levels some applications spell differently. The level is taken from
# the textual token, multi-word levels included ("error", "fatal", "critical").
_LEVEL_PATTERN = re.compile(
    r"(?i)\b(trace|debug|info|notice|warn(?:ing)?|error|fatal|critical|severe|exception)\b"
)

_TERSE_LEVELS = {"debug", "info", "notice", "trace", "verbose"}

# Robust-ish ISO8601 timestamps (fall back to line ordinal if absent).
_TS_PATTERN = re.compile(
    r"(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)


@dataclass
class LogRecord:
    """A single normalised log line."""

    raw: str
    level: str = "info"
    timestamp: str | None = None
    lineno: int = 0
    is_error: bool = False
    reason: str = ""
    extras: dict[str, int] = field(default_factory=dict)


def _word_freq(text: str) -> dict[str, int]:
    freq: dict[str, int] = {}
    for word in re.findall(r"[A-Za-z0-9_]+", text.lower()):
        freq[word] = freq.get(word, 0) + 1
    return freq


def is_error_line(text: str) -> tuple[bool, str]:
    """Heuristic error detection on a raw line.

    Returns ``(is_error, reason)``. Kept deterministic and cheap so we can
    gate expensive LLM calls.
    """
    low = text.lower()
    # findall captures the matched text with its original case; normalise it so
    # an uppercase "ERROR" token is recognised as an error level.
    tokens = [t.lower() for t in _LEVEL_PATTERN.findall(text)]

    has_error_token = any(t in tokens for t in
                          ("error", "fatal", "critical", "severe", "exception", "warn", "warning"))

    markers = (
        "traceback", "exception", "failed", "failure", "timeout", "timed out",
        "nullpointer", "connection refused", "connection reset", "denied",
        "stacktrace", "unhandled",
    )
    marker_hit = next((m for m in markers if m in low), None)

    exception_hit = re.search(r"\b[A-Z][A-Za-z]+(Error|Exception)\b", text)

    if has_error_token:
        return True, f"found error-level token: {tokens}"
    if marker_hit:
        return True, f"contains error marker: {marker_hit}"
    if exception_hit:
        return True, f"uncaught exception type: {exception_hit.group()}"
    if "stack" in low and "at " in low:
        return True, "looks like a stack trace"
    return False, ""


def parse_line(raw: str, lineno: int) -> LogRecord:
    """Convert a raw line to a structured record."""
    is_err, reason = is_error_line(raw)

    level = "info"
    if is_err:
        # Choose the most severe level present; default to "error" for
        # heuristic-flagged lines that carry no explicit level token.
        flagged = False
        for token in _LEVEL_PATTERN.findall(raw):
            lt = token.lower()
            if lt in ("fatal", "critical", "severe"):
                level = lt
                flagged = True
                break
            if lt in ("error", "exception"):
                level = "error"
                flagged = True
            elif lt in ("warn", "warning"):
                level = "warning"
                flagged = True
        if not flagged:
            level = "error"
    else:
        m = _LEVEL_PATTERN.search(raw)
        if m and m.group(1).lower() not in _TERSE_LEVELS:
            level = m.group(1).lower()

    ts = _TS_PATTERN.search(raw)
    return LogRecord(
        raw=raw,
        level=level,
        timestamp=ts.group("ts") if ts else None,
        lineno=lineno,
        is_error=is_err,
        reason=reason,
        extras=_word_freq(raw),
    )
