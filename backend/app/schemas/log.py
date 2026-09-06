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
    """Frontend-driven analysis: tail a log file on the backend and explain errors.

    ``path`` must be an absolute path whose resolved location is inside one of
    the server-configured ``ALLOWED_LOG_DIRS`` base directories; anything else
    is rejected.
    """

    path: str = Field(
        description="Absolute path to a log file inside an allowed log directory (backend-local)"
    )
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


class WatchRequest(BaseModel):
    """Start a continuous tail on a backend log file.

    ``path`` must resolve inside one of the server-configured
    ``ALLOWED_LOG_DIRS`` base directories — the same security boundary as
    :class:`AnalyzeRequest`. New lines are analysed periodically and the
    reports stream to the dashboard's live feed over SSE.
    """

    path: str = Field(
        description="Absolute path to a log file inside an allowed log directory (backend-local)"
    )
    source: str | None = Field(default=None, description="Name for the log source")


class WatchStopRequest(BaseModel):
    """Stop a running watcher."""

    path: str = Field(description="Path of the watcher to stop")


class WatchInfo(BaseModel):
    """A running log source watcher."""

    path: str
    source: str


class WatchStopStatus(BaseModel):
    """Result of a stop request."""

    stopped: bool