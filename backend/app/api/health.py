"""Public liveness and SQLite readiness check."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Namespace
from app.db.session import get_db_session

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health")
async def health_check(session: AsyncSession = Depends(get_db_session)) -> JSONResponse:
    try:
        count = await session.scalar(select(func.count(Namespace.id)))
    except SQLAlchemyError:
        return JSONResponse(status_code=503, content={"status": "degraded", "storage_mode": "lite"})
    return JSONResponse(
        content={
            "status": "ok",
            "storage_mode": "lite",
            "norm_version": get_settings().norm_version,
            "sqlite": {"ok": True, "namespaces_count": int(count or 0)},
            "index": {"backend": "local_memory"},
        }
    )
