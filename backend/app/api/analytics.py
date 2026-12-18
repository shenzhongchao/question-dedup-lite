"""REST endpoints for namespace health overview."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.service import get_namespace_overview
from app.auth import require_auth
from app.db.config_resolver import get_namespace_by_code
from app.db.session import get_db_session

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


@router.get("/overview")
async def analytics_overview(
    namespace: str = Query(default="math"),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    return await get_namespace_overview(session, ns)
