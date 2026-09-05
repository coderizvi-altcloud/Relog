"""LangGraph pipeline that turns raw log lines into explained errors.

Graph flow::

    START -> normalize -> gate -> explain -> END
                              \\-> END

* ``normalize`` : parse lines into records, split error vs benign.
* ``gate``      : if there are no error lines, or there is nothing to run
                  the LLM against, stop early. Otherwise continue.
* ``explain``   : batch-call the Groq explainer on the error lines.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from .explainer import GroqErrorExplainer
from .parser import LogRecord, parse_line


@dataclass
class PipelineState:
    raw_lines: list[str]
    lineno_offset: int = 0
    records: list[LogRecord] = field(default_factory=list)
    errors: list[LogRecord] = field(default_factory=list)
    explanations: dict[int, str] = field(default_factory=dict)
    batch_context: dict[int, list[str]] = field(default_factory=dict)


def _normalize(state: PipelineState) -> dict[str, Any]:
    records = [
        parse_line(line, i + state.lineno_offset)
        for i, line in enumerate(state.raw_lines)
    ]
    errors = [r for r in records if r.is_error]
    context: dict[int, list[str]] = {}
    for r in errors:
        batch_idx = r.lineno - state.lineno_offset
        upper = max(0, batch_idx - 5)
        context[r.lineno] = state.raw_lines[upper:batch_idx]
    return {"records": records, "errors": errors, "batch_context": context}


def _explain(state: PipelineState, explainer: GroqErrorExplainer) -> dict[str, Any]:
    out: dict[int, str] = {}
    for r in state.errors:
        out[r.lineno] = explainer.explain(r.raw, context=state.batch_context.get(r.lineno))
    return {"explanations": out}


@dataclass
class ErrorReport:
    """End-user facing result for one error line."""

    lineno: int
    line: str
    level: str
    reason: str
    meaning: str

    def __str__(self) -> str:
        head = f"[{self.level.upper()}] line {self.lineno}: {self.line}"
        if self.meaning:
            return head + "\n" + self.meaning
        return head + f"\n  (why flagged: {self.reason})"


def _make_graph(explainer: GroqErrorExplainer | None):
    """Build the compiled graph with the explainer bound via closure."""

    def gate(state: PipelineState) -> Literal["explain"] | str:
        if state.errors and explainer is not None:
            return "explain"
        return END

    def _explain_node(state: PipelineState) -> dict[str, Any]:
        assert explainer is not None
        out: dict[int, str] = {}
        for r in state.errors:
            out[r.lineno] = explainer.explain(
                r.raw, context=state.batch_context.get(r.lineno)
            )
        return {"explanations": out}

    builder = StateGraph(PipelineState)
    builder.add_node("normalize", _normalize)
    builder.add_node("explain", _explain_node)
    builder.add_edge(START, "normalize")
    builder.add_conditional_edges("normalize", gate)
    builder.add_edge("explain", END)
    return builder.compile()


class RelogPipeline:
    """Processes a batch of log lines and explains any errors found."""

    def __init__(self, explainer: GroqErrorExplainer | None = None) -> None:
        self.explainer = explainer
        self.graph = _make_graph(explainer)

    def process(self, lines: Iterable[str], start_at: int = 0) -> list[ErrorReport]:
        state = PipelineState(raw_lines=list(lines), lineno_offset=start_at)
        result = self.graph.invoke(state)
        reports: list[ErrorReport] = []
        for r in result["errors"]:
            meaning = result["explanations"].get(r.lineno, "")
            reports.append(
                ErrorReport(
                    lineno=r.lineno,
                    line=r.raw,
                    level=r.level,
                    reason=r.reason,
                    meaning=meaning,
                )
            )
        return reports
