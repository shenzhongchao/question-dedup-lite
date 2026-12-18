"""Namespace CRUD and dynamic dedup configuration routes."""

from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_auth
from app.db.config_resolver import get_namespace_by_code, resolve_effective_config
from app.db.models import DedupConfig, Namespace
from app.db.presets import SUBJECT_PRESETS
from app.db.session import get_db_session
from app.indexing.local_index import get_local_index

router = APIRouter(prefix="/api/v1", tags=["namespaces-and-configs"])

_RE_NS_CODE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")


class DedupConfigSchema(BaseModel):
    confirmed_threshold: float = Field(ge=0.5, le=1.0)
    suspected_threshold: float = Field(ge=0.3, le=0.99)
    recall_top_k: int = Field(ge=1, le=200)
    representative_limit: int = Field(ge=1, le=50)
    enable_numeric_guardrail: bool
    enable_antonym_guardrail: bool
    length_ratio_penalty_weight: float = Field(ge=0.0, le=2.0)

    @model_validator(mode="after")
    def validate_thresholds(self) -> DedupConfigSchema:
        if self.suspected_threshold > self.confirmed_threshold:
            raise ValueError("suspected_threshold must be <= confirmed_threshold")
        return self


class NamespaceCreateRequest(BaseModel):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    preset_type: str = Field(default="stem", pattern="^(stem|humanities|english|custom)$")
    description: str | None = None


class NamespaceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None


class NamespaceResponse(BaseModel):
    id: int
    code: str
    name: str
    preset_type: str
    description: str | None
    created_at: datetime
    config: DedupConfigSchema


def _config_to_schema(cfg: DedupConfig | object) -> DedupConfigSchema:
    return DedupConfigSchema(
        confirmed_threshold=cfg.confirmed_threshold,
        suspected_threshold=cfg.suspected_threshold,
        recall_top_k=cfg.recall_top_k,
        representative_limit=cfg.representative_limit,
        enable_numeric_guardrail=cfg.enable_numeric_guardrail,
        enable_antonym_guardrail=cfg.enable_antonym_guardrail,
        length_ratio_penalty_weight=cfg.length_ratio_penalty_weight,
    )


@router.get("/namespaces", response_model=list[NamespaceResponse])
async def list_namespaces(
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> list[NamespaceResponse]:
    namespaces = (await session.scalars(select(Namespace).order_by(Namespace.id.asc()))).all()
    results: list[NamespaceResponse] = []
    for ns in namespaces:
        eff = await resolve_effective_config(session, ns.id)
        results.append(
            NamespaceResponse(
                id=ns.id,
                code=ns.code,
                name=ns.name,
                preset_type=ns.preset_type,
                description=ns.description,
                created_at=ns.created_at,
                config=_config_to_schema(eff),
            )
        )
    return results


@router.post("/namespaces", response_model=NamespaceResponse, status_code=status.HTTP_201_CREATED)
async def create_namespace(
    payload: NamespaceCreateRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> NamespaceResponse:
    code = payload.code.strip().lower()
    if not _RE_NS_CODE.match(code):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Namespace code must match ^[a-z][a-z0-9_-]{1,63}$",
        )
    existing = await get_namespace_by_code(session, code)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Namespace '{code}' already exists",
        )

    ns = Namespace(
        code=code,
        name=payload.name.strip(),
        preset_type=payload.preset_type,
        description=payload.description,
    )
    session.add(ns)
    await session.flush()

    preset = SUBJECT_PRESETS.get(payload.preset_type, SUBJECT_PRESETS["stem"])
    cfg = DedupConfig(
        namespace_id=ns.id,
        confirmed_threshold=preset.confirmed_threshold,
        suspected_threshold=preset.suspected_threshold,
        recall_top_k=preset.recall_top_k,
        representative_limit=preset.representative_limit,
        enable_numeric_guardrail=preset.enable_numeric_guardrail,
        enable_antonym_guardrail=preset.enable_antonym_guardrail,
        length_ratio_penalty_weight=preset.length_ratio_penalty_weight,
    )
    session.add(cfg)
    await session.commit()
    await session.refresh(ns)
    await session.refresh(cfg)

    return NamespaceResponse(
        id=ns.id,
        code=ns.code,
        name=ns.name,
        preset_type=ns.preset_type,
        description=ns.description,
        created_at=ns.created_at,
        config=_config_to_schema(cfg),
    )


@router.patch("/namespaces/{code}", response_model=NamespaceResponse)
async def update_namespace(
    code: str,
    payload: NamespaceUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> NamespaceResponse:
    ns = await get_namespace_by_code(session, code)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    if payload.name is not None:
        ns.name = payload.name.strip()
    if payload.description is not None:
        ns.description = payload.description
    await session.commit()
    await session.refresh(ns)
    eff = await resolve_effective_config(session, ns.id)
    return NamespaceResponse(
        id=ns.id,
        code=ns.code,
        name=ns.name,
        preset_type=ns.preset_type,
        description=ns.description,
        created_at=ns.created_at,
        config=_config_to_schema(eff),
    )


@router.delete("/namespaces/{code}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_namespace(
    code: str,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> None:
    ns = await get_namespace_by_code(session, code)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    await session.delete(ns)
    await session.commit()
    get_local_index().delete_namespace(code)


@router.get("/configs/global", response_model=DedupConfigSchema)
async def get_global_config(
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> DedupConfigSchema:
    eff = await resolve_effective_config(session, None)
    return _config_to_schema(eff)


@router.put("/configs/global", response_model=DedupConfigSchema)
async def update_global_config(
    payload: DedupConfigSchema,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> DedupConfigSchema:
    cfg = await session.scalar(select(DedupConfig).where(DedupConfig.namespace_id.is_(None)))
    if cfg is None:
        cfg = DedupConfig(namespace_id=None)
        session.add(cfg)
    for field, value in payload.model_dump().items():
        setattr(cfg, field, value)
    await session.commit()
    await session.refresh(cfg)
    return _config_to_schema(cfg)


@router.put("/configs/namespaces/{code}", response_model=DedupConfigSchema)
async def update_namespace_config(
    code: str,
    payload: DedupConfigSchema,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> DedupConfigSchema:
    ns = await get_namespace_by_code(session, code)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    cfg = await session.scalar(select(DedupConfig).where(DedupConfig.namespace_id == ns.id))
    if cfg is None:
        cfg = DedupConfig(namespace_id=ns.id)
        session.add(cfg)
    for field, value in payload.model_dump().items():
        setattr(cfg, field, value)
    await session.commit()
    await session.refresh(cfg)
    return _config_to_schema(cfg)
