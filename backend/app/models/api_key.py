from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String

from ..core.database import Base


class ApiKey(Base):
    """A long-lived API key a user issues so agents/other projects can upload."""

    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String, index=True)
    key_hash = Column(String, unique=True, index=True)  # sha256 hex of the key
    prefix = Column(String)  # e.g. "relog_ab12..." visible shorthand
    name = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    revoked_at = Column(DateTime, nullable=True)