from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from ..core.database import Base


class LogReport(Base):
    """One analyzed error, persisted so a user can query history."""

    __tablename__ = "log_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True)
    source = Column(String, index=True)
    line_no = Column(Integer)
    level = Column(String, default="error")
    error_line = Column(Text)
    summary = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)