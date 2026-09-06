"""Groq-backed LLM that explains a log error line in plain language."""

from __future__ import annotations

import os

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from ..core import config

SYSTEM_PROMPT = """You are Relog, a senior DevOps/backend troubleshooting assistant.
Given one log error line plus its surrounding context (previous lines), explain
the error clearly for a developer. Reply as plain text (no markdown tables).
Keep it under 120 words. Structure it as:

Meaning: what the error means in one sentence.
Likely cause: the most probable root cause.
Next step: one concrete action to fix or investigate."""


def _resolve_key() -> str | None:
    return config.settings.groq_key or os.getenv("GROQ_API_KEY") or os.getenv("GROK_API_KEY")


class GroqErrorExplainer:
    """Translate a single log error line into a human explanation."""

    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        max_tokens: int | None = None,
    ) -> None:
        api_key = api_key or _resolve_key()
        if not api_key:
            raise RuntimeError("No Groq API key provided or set in the environment")
        self.llm = ChatGroq(
            model=model or config.settings.groq_model,
            temperature=0.2,
            api_key=api_key,
            max_tokens=max_tokens or config.settings.groq_max_tokens,
        )

    def explain(self, error_line: str, context: list[str] | None = None) -> str:
        ctx = "\n".join(context[-5:]) if context else "(no surrounding context available)"
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"Surrounding log context (most recent first):\n{ctx}\n\n"
                    f"Error line:\n{error_line}"
                )
            ),
        ]
        response = self.llm.invoke(messages)
        return response.content if isinstance(response.content, str) else str(response.content)


def check_groq_key(api_key: str, model: str | None = None) -> str | None:
    """Verify a Groq key with a one-token chat call.

    Returns ``None`` when the key works, otherwise the provider's error text
    (bad key, invalid org, rate limit, …). This is what the dashboard's
    "Test key" button and the agent's key checks call to confirm the user's
    pasted Groq key before it is used for analysis.
    """
    try:
        llm = ChatGroq(
            model=model or config.settings.groq_model,
            temperature=0.2,
            api_key=api_key,
        )
        llm.invoke([HumanMessage(content="ping")], max_tokens=1)
    except Exception as exc:  # noqa: BLE001 — surface the provider's message
        message = str(exc).strip() or exc.__class__.__name__
        return message
    return None


def build_explainer(model: str = "qwen/qwen3.8-27b", api_key: str | None = None) -> GroqErrorExplainer | None:
    """Return an explainer if a Groq API key is available, else ``None``."""
    if not (api_key or os.getenv("GROQ_API_KEY") or os.getenv("GROK_API_KEY")):
        return None
    return GroqErrorExplainer(model=model, api_key=api_key)
