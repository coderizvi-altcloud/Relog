from __future__ import annotations

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models.user import User

GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"

GITHUB_USERINFO_URL = "https://api.github.com/user"
GITHUB_EMAIL_URL = "https://api.github.com/user/emails"


def get_or_create_user(db: Session, provider: str, provider_user_id: str, **info) -> User:
    user = (
        db.query(User)
        .filter(User.provider == provider, User.provider_user_id == provider_user_id)
        .first()
    )

    if user is None:
        user = User(
            id=f"{provider}_{provider_user_id}",
            provider=provider,
            provider_user_id=provider_user_id,
            **info,
        )
        db.add(user)
    else:
        for key, value in info.items():
            setattr(user, key, value)

    db.commit()
    db.refresh(user)
    return user


def authenticate_google(db: Session, access_token: str) -> User:
    async_headers = {"Authorization": f"Bearer {access_token}"}
    with httpx.Client(timeout=10) as client:
        resp = client.get(GOOGLE_USERINFO_URL, headers=async_headers)

    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid Google token")

    info = resp.json()
    provider_user_id = str(info.get("id"))
    if not provider_user_id:
        raise HTTPException(status_code=401, detail="Google token missing user id")

    return get_or_create_user(
        db,
        provider="google",
        provider_user_id=provider_user_id,
        email=info.get("email"),
        name=info.get("name"),
        avatar_url=info.get("picture"),
    )


def authenticate_github(db: Session, access_token: str) -> User:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    with httpx.Client(timeout=10) as client:
        resp = client.get(GITHUB_USERINFO_URL, headers=headers)
        if resp.status_code != 200:
            raise HTTPException(status_code=401, detail="Invalid GitHub token")
        info = resp.json()

        email = info.get("email")
        if not email:
            emails = client.get(GITHUB_EMAIL_URL, headers=headers).json()
            primary = next((e for e in emails if e.get("primary")), None)
            email = primary.get("email") if primary else None

    provider_user_id = str(info.get("id"))
    if not provider_user_id:
        raise HTTPException(status_code=401, detail="GitHub token missing user id")

    return get_or_create_user(
        db,
        provider="github",
        provider_user_id=provider_user_id,
        email=email,
        name=info.get("name") or info.get("login"),
        avatar_url=info.get("avatar_url"),
    )
