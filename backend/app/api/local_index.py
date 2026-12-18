"""Authenticated controls for the single-process index."""

from typing import Any

from fastapi import APIRouter, Depends

from app.auth import require_auth
from app.indexing.client import ensure_local_index, index_status

router = APIRouter(prefix="/api/v1/ops", tags=["local-index"], dependencies=[Depends(require_auth)])


@router.get("/index-status")
async def status() -> dict[str, Any]:
    return index_status()


@router.post("/reindex")
async def rebuild() -> dict[str, Any]:
    result = await ensure_local_index()
    return {"status": "completed", **result}
