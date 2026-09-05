"""Local analysis mode for the agent.

Used when the user provides their **own Groq API key** instead of a Relog
key: the agent detects error lines and explains them itself, returning the
exact same report shape the Relog backend would. No backend needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_LEVEL_RE = re.compile(r"(?i)\b(error|fatal|critical|severe|warn(?:ing)?)\b")
_EXCEPTION_RE = re.compile(r"\b[A-Z][A-Za-z]+(Error|Exception)\b")
_MARKERS = (
    "traceback",
    "exception",
    "failed",
    "failure",
    "timeout",
    "timed out",
    "nullpointer",
    "connection refused",
    "connection reset",
    "denied",
    "stacktrace",
    "unhandled",
)

SYSTEM_PROMPT = (
    "You are Relog, a senior DevOps troubleshooting assistant. Given one log "
    "error line plus its surrounding context, explain the error clearly. Reply "
    "as plain text, under 120 words, as:\n"
    "Meaning: ...\n"
    "Likely cause: ...\n"
    "Next step: ..."
)


@dataclass
class LocalReport:
    error: str
    summary: str
    level: str = "error"
    line_no: int = 0

    def as_dict(self) -> dict:
        return {"error": self.error, "summary": self.summary,
                "level": self.level, "line_no": self.line_no}


def _detect(line: str) -> tuple[bool, str]:
    """Return ``(is_error, reason)``."""
    low = line.lower()
    if _LEVEL_RE.search(line):
        return True, "contains an error-level token"
    for marker in _MARKERS:
        if marker in low:
            return True, f"contains error marker: {marker}"
    if _EXCEPTION_RE.search(line):
        return True, "uncaught exception type"
    return False, ""


class GroqLocalClient:
    """Lazily builds a Groq chat client when needed (``groq`` is optional)."""

    def __init__(self, api_key: str, model: str) -> None:
        try:
            from groq import Groq
        except ImportError as exc:
            raise RuntimeError(
                'Local mode needs the groq package: `pip install "relog-agent[local]"`.'
            ) from exc
        self.client = Groq(api_key=api_key)
        self.model = model

    def explain(self, error_line: str, context: list[str]) -> str:
        ctx = "\n".join(context[-5:]) if context else "(no surrounding context)"
        try:
            completion = self.client.chat.completions.create(
                model=self.model,
                temperature=0.2,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Surrounding log context:\n{ctx}\n\nError line:\n{error_line}"
                        ),
                    },
                ],
            )
            return completion.choices[0].message.content or "(no explanation)"
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            return f"(Groq explanation unavailable: {type(exc).__name__})"


class LocalAnalyzer:
    """Detect errors in log lines and explain them using the user's Groq key."""

    def __init__(self, groq_api_key: str, model: str) -> None:
        self._groq = GroqLocalClient(groq_api_key, model) if groq_api_key else None

    def analyze(self, lines: list[str]) -> list[dict]:
        """Analyze a batch and return reports in the backend response shape."""
        reports: list[LocalReport] = []
        for i, line in enumerate(lines):
            is_err, reason = _detect(line)
            if not is_err:
                continue
            context = lines[max(0, i - 5) : i]
            if self._groq:
                summary = self._groq.explain(line, context)
            else:
                summary = f"Flagged because: {reason}"
            reports.append(LocalReport(error=line, summary=summary, line_no=i))
        return [r.as_dict() for r in reports]