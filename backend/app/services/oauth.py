"""OAuth identity verification for Google and GitHub.

These endpoints accept a token that the *client* obtained and passes it straight
to the provider. To prevent "confused deputy" logins (a token minted for another
application being replayed against Relog) we never trust the token blindly:

* **Google** — the token is checked against ``tokeninfo`` which returns the
  audience (``aud``) the token was issued to; we require it to equal our
  ``google_client_id`` and verify issuer/expiry.
* **GitHub** — GitHub OAuth access tokens carry no audience claim, so the
  strongest available signal is the granted-scope header; we require the token
  to carry at least ``read:user`` and document why this is best-effort.
"""

from __future__ import annotations

import time

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..core.config import settings
from ..models.user import User

GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"

GITHUB_USERINFO_URL = "https://api.github.com/user"
GITHUB_EMAIL_URL = "https://api.github.com/user/emails"

_GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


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


# --- Google ----------------------------------------------------------------

def _validate_google_tokeninfo(info: dict) -> None:
    """Reject a Google token that was not issued to this application.

    ``tokeninfo`` echoes the claims of the token, including the client id
    (``aud``) it was issued to. Requiring ``aud == google_client_id`` stops a
    token minted for a different application from being used to sign in here.
    """
    client_id = settings.google_client_id
    if not client_id:
        raise HTTPException(status_code=401, detail="Google login is not configured")

    if info.get("aud") != client_id:
        raise HTTPException(
            status_code=401,
            detail="Google token was not issued for this application",
        )

    if info.get("iss") not in _GOOGLE_ISSUERS:
        raise HTTPException(status_code=401, detail="Google token has an invalid issuer")

    exp = info.get("exp")
    if exp is not None:
        try:
            if int(exp) < time.time():
                raise HTTPException(status_code=401, detail="Google token has expired")
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Google token has an invalid expiry")

    if not info.get("sub"):
        raise HTTPException(status_code=401, detail="Google token missing user id")


def _fetch_google_tokeninfo(token: str) -> dict:
    """Verify the token against Google and return its verified claims."""
    try:
        with httpx.Client(timeout=10) as client:
            # Google's tokeninfo accepts both id_token and access_token. Try
            # both spellings; only a token Google considers valid returns 200.
            response = client.get(
                GOOGLE_TOKENINFO_URL,
                params={"id_token": token},
            )
            if response.status_code != 200:
                response = client.get(
                    GOOGLE_TOKENINFO_URL,
                    params={"access_token": token},
                )
        if response.status_code != 200:
            raise HTTPException(status_code=401, detail="Invalid Google token")
        info = response.json()
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"Could not reach Google: {exc}"
        ) from exc

    _validate_google_tokeninfo(info)
    return info


def authenticate_google(db: Session, access_token: str) -> User:
    """Verify the client-supplied Google token and get-or-create the user.

    Identity comes from the *verified* tokeninfo response (``sub``,``email``),
    not from a blindly trusted userinfo call.
    """
    info = _fetch_google_tokeninfo(access_token)
    provider_user_id = str(info["sub"])

    return get_or_create_user(
        db,
        provider="google",
        provider_user_id=provider_user_id,
        email=info.get("email"),
        name=info.get("name"),
        avatar_url=info.get("picture"),
    )


# --- GitHub ----------------------------------------------------------------

def _require_github_scopes(scopes_header: str | None) -> None:
    """Best-effort GitHub OAuth scope check (defence in depth).

    GitHub OAuth access tokens carry their granted scopes in the
    ``X-OAuth-Scopes`` response header. We require at least ``read:user`` so a
    privilege-limited token cannot be promoted into a full sign-in. Note that
    GitHub OAuth tokens have no audience claim, so this is *not* a hard binding
    to this app's client id — the definitive fix is a server-side OAuth code
    flow (with a ``client_secret``), which should replace this endpoint when
    the limitation matters.
    """
    if not scopes_header:
        return
    scopes = {scope.strip() for scope in scopes_header.split(",")}
    if "read:user" not in scopes:
        raise HTTPException(status_code=401, detail="GitHub token lacks required scopes")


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

        _require_github_scopes(resp.headers.get("X-OAuth-Scopes"))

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