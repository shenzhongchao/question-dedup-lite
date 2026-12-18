"""REST endpoints for real-time dedup check and single-hop question ingestion."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_auth
from app.db.config_resolver import get_namespace_by_code
from app.db.session import get_db_session
from app.dedup.ingest import QuestionIngestInput, ingest_question
from app.dedup.service import (
    CandidateGroupHit,
    DedupConfigOverrides,
    check_question_dedup,
    serialize_guardrails,
)

router = APIRouter(prefix="/api/v1", tags=["dedup"])


class DedupCheckRequest(BaseModel):
    namespace: str = Field(default="math", min_length=1, max_length=64)
    raw_text: str = Field(min_length=1)
    question_type: str | None = None
    source: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=100)
    confirmed_threshold: float | None = Field(default=None, ge=0.5, le=1.0)
    suspected_threshold: float | None = Field(default=None, ge=0.3, le=0.99)
    enable_numeric_guardrail: bool | None = None
    enable_antonym_guardrail: bool | None = None
    include_tokens: bool = False
    include_diff: bool = True


class QuestionIngestRequest(BaseModel):
    namespace: str = Field(default="math", min_length=1, max_length=64)
    raw_text: str = Field(min_length=1)
    external_id: str | None = Field(default=None, max_length=128)
    question_type: str | None = Field(default=None, max_length=64)
    difficulty: str | None = Field(default=None, max_length=64)
    grade: str | None = Field(default=None, max_length=64)
    tags: list[Any] = Field(default_factory=list)
    answer: str | None = None
    analysis: str | None = None
    source: str | None = Field(default=None, max_length=255)
    extra: dict[str, Any] = Field(default_factory=dict)
    on_duplicate: str = Field(default="attach", pattern="^(attach|reject)$")


def _serialize_candidate(hit: CandidateGroupHit) -> dict[str, Any]:
    sr = hit.score_result
    return {
        "group_id": hit.group_id,
        "question_id": hit.question_id,
        "external_id": hit.external_id,
        "raw_text": hit.raw_text,
        "scoring_text": hit.scoring_text,
        "source": hit.source,
        "question_type": hit.question_type,
        "retention_status": hit.retention_status,
        "hit_rep_count": hit.hit_rep_count,
        "recall_score": hit.recall_score,
        "final_score": sr.final_score,
        "raw_score": sr.raw_score,
        "bleu_score": sr.bleu_score,
        "slide_edit_score": sr.slide_edit_score,
        "length_ratio": sr.length_ratio,
        "verdict": sr.verdict.value,
        "is_variant": sr.is_variant,
        "guardrails": serialize_guardrails(sr.guardrails),
        "diff": [{"op": s.op, "text": s.text} for s in hit.diff],
    }


@router.post("/dedup/check")
async def dedup_check(
    payload: DedupCheckRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    ns = await get_namespace_by_code(session, payload.namespace.strip().lower())
    if ns is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Namespace '{payload.namespace}' not found",
        )

    overrides = DedupConfigOverrides(
        confirmed_threshold=payload.confirmed_threshold,
        suspected_threshold=payload.suspected_threshold,
        recall_top_k=payload.top_k,
        enable_numeric_guardrail=payload.enable_numeric_guardrail,
        enable_antonym_guardrail=payload.enable_antonym_guardrail,
    )

    result = await check_question_dedup(
        session,
        ns,
        payload.raw_text,
        question_type=payload.question_type,
        source=payload.source,
        overrides=overrides,
        include_tokens=payload.include_tokens,
        include_diff=payload.include_diff,
    )

    return {
        "namespace": result.namespace,
        "verdict": result.verdict.value,
        "max_score": result.max_score,
        "normalized": {
            "recall_text": result.normalized.recall_text,
            "scoring_text": result.normalized.scoring_text,
            "recall_hash": result.normalized.recall_hash,
            "norm_version": result.normalized.norm_version,
        },
        "candidates": [_serialize_candidate(c) for c in result.candidates],
        "variants": [_serialize_candidate(v) for v in result.variants],
        "tokens": result.tokens,
        "latency_ms": result.latency_ms,
    }


@router.post("/questions/ingest", status_code=status.HTTP_201_CREATED)
async def questions_ingest(
    payload: QuestionIngestRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    ns = await get_namespace_by_code(session, payload.namespace.strip().lower())
    if ns is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Namespace '{payload.namespace}' not found",
        )

    try:
        res = await ingest_question(
            session,
            ns,
            QuestionIngestInput(
                raw_text=payload.raw_text,
                external_id=payload.external_id,
                question_type=payload.question_type,
                difficulty=payload.difficulty,
                grade=payload.grade,
                tags=payload.tags,
                answer=payload.answer,
                analysis=payload.analysis,
                source=payload.source,
                extra=payload.extra,
                on_duplicate=payload.on_duplicate,
            ),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return {
        "action": res.action,
        "verdict": res.verdict.value,
        "max_score": res.max_score,
        "question_id": res.question_id,
        "group_id": res.group_id,
        "matched_group_id": res.matched_group_id,
        "matched_question_id": res.matched_question_id,
        "review_task_id": res.review_task_id,
        "cross_group_conflict_task_id": res.cross_group_conflict_task_id,
        "representative_count": res.representative_count,
        "latency_ms": res.latency_ms,
    }
