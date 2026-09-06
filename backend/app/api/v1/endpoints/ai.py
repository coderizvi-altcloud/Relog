"""Groq key onboarding helpers for the dashboard and the agent.

The user pastes a Groq API key (from console.groq.com/keys) into the dashboard
settings or the agent; the dashboard calls this endpoint to confirm the key
works before it is used to explain errors.
"""

from __future__ import annotations

from fastapi import APIRouter

from ....schemas.ai import AiKeyCheckIn, AiKeyCheckOut
from ....services.explainer import check_groq_key

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/check-key", response_model=AiKeyCheckOut)
def check_key(body: AiKeyCheckIn) -> AiKeyCheckOut:
    """Verify a user-supplied Groq API key with a tiny chat call."""
    error = check_groq_key(body.api_key, model=body.model)
    if error is None:
        return AiKeyCheckOut(valid=True, message="Key works — analysis will use your Groq quota.")
    return AiKeyCheckOut(valid=False, message=error)