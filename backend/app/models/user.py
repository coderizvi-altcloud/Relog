from datetime import datetime

from sqlalchemy import Column, DateTime, String

from ..core.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    name = Column(String, nullable=True)
    avatar_url = Column(String, nullable=True)
    # Password is only set for locally-registered accounts; OAuth (Google /
    # GitHub) users have it NULL and authenticate through their provider.
    hashed_password = Column(String, nullable=True)
    provider = Column(String, default="local")  # "local", "google" or "github"
    provider_user_id = Column(String, nullable=True, index=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    last_login_at = Column(DateTime, default=datetime.utcnow)
