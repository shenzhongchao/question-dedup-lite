"""Auth and API key management routes."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SECONDS,
    create_session_token,
    generate_api_key,
    require_auth,
    verify_admin_password,
)
from app.db.models import ApiKey
from app.db.session import get_db_session

router = APIRouter(prefix="/api/v1", tags=["auth"])


class LoginRequest(BaseModel):
    password: str = Field(min_length=1)


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class ApiKeyInfo(BaseModel):
    id: int
    name: str
    key_prefix: str
    is_active: bool
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreateResponse(ApiKeyInfo):
    plaintext_key: str


@router.post("/auth/login")
async def login(payload: LoginRequest, response: Response) -> dict[str, str]:
    if not verify_admin_password(payload.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password")
    token = create_session_token("admin")
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return {"status": "ok", "user": "admin"}


@router.post("/auth/logout")
async def logout(response: Response) -> dict[str, str]:
    response.delete_cookie(key=SESSION_COOKIE_NAME)
    return {"status": "ok"}


@router.get("/auth/me")
async def me(principal: str = Depends(require_auth)) -> dict[str, str]:
    return {"principal": principal}


@router.get("/api-keys", response_model=list[ApiKeyInfo])
async def list_api_keys(
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> list[ApiKeyInfo]:
    rows = (await session.scalars(select(ApiKey).order_by(ApiKey.id.desc()))).all()
    return [
        ApiKeyInfo(
            id=r.id,
            name=r.name,
            key_prefix=r.key_prefix,
            is_active=r.is_active,
            last_used_at=r.last_used_at,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post("/api-keys", response_model=ApiKeyCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: ApiKeyCreateRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> ApiKeyCreateResponse:
    plaintext, prefix, key_hash = generate_api_key()
    row = ApiKey(name=payload.name.strip(), key_prefix=prefix, key_hash=key_hash, is_active=True)
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return ApiKeyCreateResponse(
        id=row.id,
        name=row.name,
        key_prefix=row.key_prefix,
        is_active=row.is_active,
        last_used_at=row.last_used_at,
        created_at=row.created_at,
        plaintext_key=plaintext,
    )


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: int,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> None:
    row = await session.get(ApiKey, key_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API key not found")
    await session.delete(row)
    await session.commit()
