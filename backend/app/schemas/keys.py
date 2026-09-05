from datetime import datetime

from pydantic import BaseModel, Field


class ApiKeyCreate(BaseModel):
    name: str | None = Field(default=None, description="Human label for the key")


class ApiKeyOut(BaseModel):
    id: int
    prefix: str
    name: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ApiKeyCreated(BaseModel):
    api_key: str = Field(description="Full key — shown only once")
    key: ApiKeyOut


class LogReportOut(BaseModel):
    """A persisted analyzed error."""

    id: int
    source: str
    line_no: int
    level: str
    error_line: str
    summary: str
    created_at: datetime

    model_config = {"from_attributes": True}