from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from ..core.config import settings


class UserCreate(BaseModel):
    """Payload for local (email/password) registration."""

    email: EmailStr
    password: str = Field(min_length=settings.password_min_length)
    name: str | None = Field(default=None, max_length=100)

    @field_validator("password")
    @classmethod
    def _password_not_spaces(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("Password must not contain leading/trailing spaces")
        return value

    @field_validator("password")
    @classmethod
    def _password_within_bcrypt_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 bytes (UTF-8)")
        return value


class UserLogin(BaseModel):
    """Payload for local (email/password) login."""

    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: str
    email: EmailStr
    name: str | None = None
    avatar_url: str | None = None
    provider: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


class RefreshTokenIn(BaseModel):
    refresh_token: str


class OAuthTokenIn(BaseModel):
    """Client-side OAuth token (Google Identity Services id_token / GitHub token).

    The frontend obtains this from the provider and hands it to the backend,
    which verifies it (audience/issuer for Google) and logs the user in.
    """

    access_token: str


class AuthTokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
