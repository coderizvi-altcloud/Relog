"""Manage long-lived API keys (for agents/other projects)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ....api.deps import get_current_user
from ....core.database import get_db
from ....crud import api_key as api_key_crud
from ....crud import log_report as log_report_crud
from ....schemas.keys import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    LogReportOut,
)

router = APIRouter(prefix="/keys", tags=["keys"])


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
def create_key(
    body: ApiKeyCreate,
    db: Session = Depends(get_db),
    user_id: str = Depends(get_current_user),
):
    """Issue a new API key. The raw key is returned exactly once."""
    row, raw = api_key_crud.create_api_key(db, user_id, body.name)
    return ApiKeyCreated(api_key=raw, key=ApiKeyOut.model_validate(row))


@router.get("", response_model=list[ApiKeyOut])
def list_keys(
    db: Session = Depends(get_db),
    user_id: str = Depends(get_current_user),
):
    return [ApiKeyOut.model_validate(k) for k in api_key_crud.list_api_keys(db, user_id)]


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_key(
    key_id: int,
    db: Session = Depends(get_db),
    user_id: str = Depends(get_current_user),
):
    row = api_key_crud.revoke_api_key(db, user_id, key_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Key not found")


@router.get("/reports", response_model=list[LogReportOut])
def list_reports(
    limit: int = 50,
    db: Session = Depends(get_db),
    user_id: str = Depends(get_current_user),
):
    """Return the persisted analysis history for the current user."""
    return [LogReportOut.model_validate(r) for r in log_report_crud.list_log_reports(db, user_id, limit)]