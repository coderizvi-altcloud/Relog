from pydantic import BaseModel, Field


class AiKeyCheckIn(BaseModel):
    """A Groq API key the user pasted from the Groq console, to verify."""

    api_key: str = Field(min_length=8, description="The user's Groq key (gsk_...)")
    model: str | None = Field(default=None, description="Optional Groq model override")


class AiKeyCheckOut(BaseModel):
    """Result of verifying a Groq API key with a tiny chat call."""

    valid: bool
    message: str