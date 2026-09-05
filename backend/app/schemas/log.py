from pydantic import BaseModel, Field


class LogBatchIn(BaseModel):
    """One batch of raw log lines shipped by the user's agent."""

    source: str = Field(default="unknown", description="Name of the log file/source")
    lines: list[str] = Field(min_length=1, description="Raw log lines to analyze")
    groq_api_key: str | None = Field(
        default=None,
        description=(
            "Optional: the user's own Groq key, used instead of the server's "
            "key for explanations. Lets users bring their own AI quota."
        ),
    )
    groq_model: str | None = Field(default=None, description="Groq model override")


class LogReportOut(BaseModel):
    """Per-error analysis result in the requested shape."""

    error: str = Field(description="The offending error line from the log")
    summary: str = Field(description="Human explanation (meaning / cause / next step)")
    level: str = Field(default="error")
    line_no: int = Field(default=0)


class LogStreamOut(BaseModel):
    """Response to one ingested batch."""

    source: str
    total_lines: int
    errors_found: int
    reports: list[LogReportOut]


class AnalyzeRequest(BaseModel):
    """Frontend-driven analysis: tail a log file on the backend and explain errors."""

    path: str = Field(description="Path to the log file to analyze (backend-local)")
    source: str | None = Field(default=None, description="Name for the log source")
    tail_lines: int = Field(default=200, ge=1, le=5000, description="Lines to read from the end")
    groq_api_key: str | None = Field(default=None)
    groq_model: str | None = Field(default=None)


class AnalyzeResponse(BaseModel):
    """Result of a connected agent run."""

    source: str
    total_lines: int
    errors_found: int
    reports: list[LogReportOut]