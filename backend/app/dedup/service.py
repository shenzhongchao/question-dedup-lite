"""Real-time dedup check and variant discovery service."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.config_resolver import EffectiveDedupConfig, resolve_effective_config
from app.db.models import Namespace, Question
from app.indexing.client import analyze_tokens
from app.indexing.local_index import get_local_index
from app.normalization import NormalizedQuestion, normalize_question
from app.scoring import (
    DedupVerdict,
    DiffSegment,
    GuardrailTrigger,
    PairScoreResult,
    ScoringConfig,
    diff_texts,
    score_pair,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class DedupConfigOverrides:
    confirmed_threshold: float | None = None
    suspected_threshold: float | None = None
    recall_top_k: int | None = None
    enable_numeric_guardrail: bool | None = None
    enable_antonym_guardrail: bool | None = None
    length_ratio_penalty_weight: float | None = None


@dataclass(slots=True)
class CandidateGroupHit:
    group_id: int
    question_id: int
    external_id: str | None
    raw_text: str
    scoring_text: str
    source: str | None
    question_type: str | None
    retention_status: str
    hit_rep_count: int
    recall_score: float
    score_result: PairScoreResult
    diff: list[DiffSegment] = field(default_factory=list)


@dataclass(slots=True)
class DedupCheckResult:
    namespace: str
    verdict: DedupVerdict
    max_score: float
    normalized: NormalizedQuestion
    effective_config: EffectiveDedupConfig
    candidates: list[CandidateGroupHit]
    variants: list[CandidateGroupHit]
    tokens: dict[str, list[str]] | None
    latency_ms: float


def _apply_overrides(
    base: EffectiveDedupConfig, overrides: DedupConfigOverrides | None
) -> EffectiveDedupConfig:
    if overrides is None:
        return base
    return EffectiveDedupConfig(
        confirmed_threshold=(
            overrides.confirmed_threshold
            if overrides.confirmed_threshold is not None
            else base.confirmed_threshold
        ),
        suspected_threshold=(
            overrides.suspected_threshold
            if overrides.suspected_threshold is not None
            else base.suspected_threshold
        ),
        recall_top_k=overrides.recall_top_k
        if overrides.recall_top_k is not None
        else base.recall_top_k,
        representative_limit=base.representative_limit,
        enable_numeric_guardrail=(
            overrides.enable_numeric_guardrail
            if overrides.enable_numeric_guardrail is not None
            else base.enable_numeric_guardrail
        ),
        enable_antonym_guardrail=(
            overrides.enable_antonym_guardrail
            if overrides.enable_antonym_guardrail is not None
            else base.enable_antonym_guardrail
        ),
        length_ratio_penalty_weight=(
            overrides.length_ratio_penalty_weight
            if overrides.length_ratio_penalty_weight is not None
            else base.length_ratio_penalty_weight
        ),
    )


async def _recall_candidates(
    namespace_code: str,
    recall_text: str,
    *,
    size: int,
    question_type: str | None = None,
    source: str | None = None,
) -> dict[int, float]:
    """Search within one namespace, returning a score per question."""
    if not recall_text:
        return {}

    return get_local_index().search(
        namespace_code,
        recall_text,
        size=size,
        question_type=question_type,
        source=source,
    )


async def check_question_dedup(
    session: AsyncSession,
    namespace: Namespace,
    raw_text: str,
    *,
    question_type: str | None = None,
    source: str | None = None,
    overrides: DedupConfigOverrides | None = None,
    include_tokens: bool = False,
    include_diff: bool = True,
    exclude_group_id: int | None = None,
    normalized: NormalizedQuestion | None = None,
) -> DedupCheckResult:
    """Normalize, search the local index and SQLite, then rerank candidates."""
    t0 = time.perf_counter()
    norm = normalized or normalize_question(raw_text)

    base_cfg = await resolve_effective_config(session, namespace.id)
    eff_cfg = _apply_overrides(base_cfg, overrides)
    scoring_cfg: ScoringConfig = eff_cfg.to_scoring_config()

    tokens = analyze_tokens(norm.recall_text) if include_tokens else None

    if not norm.recall_text:
        return DedupCheckResult(
            namespace=namespace.code,
            verdict=DedupVerdict.UNIQUE,
            max_score=0.0,
            normalized=norm,
            effective_config=eff_cfg,
            candidates=[],
            variants=[],
            tokens=tokens,
            latency_ms=round((time.perf_counter() - t0) * 1000, 2),
        )

    # 1. local recall (mandatory namespace hard filter)
    recall_size = min(max(eff_cfg.recall_top_k * 2, 25), 40)
    recall_scores = await _recall_candidates(
        namespace.code,
        norm.recall_text,
        size=recall_size,
        question_type=question_type,
        source=source,
    )

    # 2. SQLite exact recall_hash fallback
    exact_stmt = select(Question.id).where(
        Question.namespace_id == namespace.id,
        Question.recall_hash == norm.recall_hash,
        Question.retention_status != "discarded",
    )
    if question_type:
        exact_stmt = exact_stmt.where(Question.question_type == question_type)
    if source:
        exact_stmt = exact_stmt.where(Question.source == source)
    exact_ids = list((await session.scalars(exact_stmt.limit(20))).all())
    for qid in exact_ids:
        recall_scores.setdefault(qid, 100.0)

    if not recall_scores:
        return DedupCheckResult(
            namespace=namespace.code,
            verdict=DedupVerdict.UNIQUE,
            max_score=0.0,
            normalized=norm,
            effective_config=eff_cfg,
            candidates=[],
            variants=[],
            tokens=tokens,
            latency_ms=round((time.perf_counter() - t0) * 1000, 2),
        )

    # 3. Fetch authoritative candidate Question rows from SQLite
    cand_questions = list(
        (
            await session.scalars(
                select(Question).where(
                    Question.id.in_(list(recall_scores.keys())),
                    Question.namespace_id == namespace.id,
                    Question.retention_status != "discarded",
                )
            )
        ).all()
    )

    # 4. Pure-CPU rerank and aggregate by group_id (offloaded off event loop)
    settings = get_settings()
    cand_payloads = [
        (
            q.id,
            q.group_id,
            q.external_id,
            q.raw_text,
            q.scoring_text,
            q.source,
            q.question_type,
            q.retention_status,
            recall_scores.get(q.id, 0.0),
        )
        for q in cand_questions
        if exclude_group_id is None or q.group_id != exclude_group_id
    ]
    ranked = await asyncio.to_thread(
        _rerank_candidates_sync,
        norm.scoring_text,
        cand_payloads,
        scoring_cfg,
        eff_cfg.recall_top_k,
        include_diff,
        settings.max_diff_chars,
    )

    variants = [item for item in ranked if item.score_result.is_variant]

    if ranked:
        top = ranked[0]
        verdict = top.score_result.verdict
        max_score = top.score_result.final_score
    else:
        verdict = DedupVerdict.UNIQUE
        max_score = 0.0

    return DedupCheckResult(
        namespace=namespace.code,
        verdict=verdict,
        max_score=max_score,
        normalized=norm,
        effective_config=eff_cfg,
        candidates=ranked,
        variants=variants,
        tokens=tokens,
        latency_ms=round((time.perf_counter() - t0) * 1000, 2),
    )


def _rerank_candidates_sync(
    query_scoring_text: str,
    cand_payloads: list[tuple[int, int, str | None, str, str, str | None, str | None, str, float]],
    scoring_cfg: ScoringConfig,
    top_k: int,
    include_diff: bool,
    max_diff_chars: int,
) -> list[CandidateGroupHit]:
    """Run CPU-bound pairwise reranking, group aggregation, and optional diff in a worker thread."""
    by_group: dict[int, CandidateGroupHit] = {}
    group_hit_counts: dict[int, int] = {}

    for (
        qid,
        group_id,
        external_id,
        raw_text,
        scoring_text,
        source,
        question_type,
        retention_status,
        recall_sc,
    ) in cand_payloads:
        group_hit_counts[group_id] = group_hit_counts.get(group_id, 0) + 1
        sr = score_pair(query_scoring_text, scoring_text, scoring_cfg, already_normalized=True)

        prev = by_group.get(group_id)
        # Retrieval order should not change the original note linked by a variant.
        # For equal text scores, prefer the kept copy, then the oldest question.
        if prev is None or (sr.final_score, sr.raw_score, retention_status == "kept", -qid) > (
            prev.score_result.final_score,
            prev.score_result.raw_score,
            prev.retention_status == "kept",
            -prev.question_id,
        ):
            by_group[group_id] = CandidateGroupHit(
                group_id=group_id,
                question_id=qid,
                external_id=external_id,
                raw_text=raw_text,
                scoring_text=scoring_text,
                source=source,
                question_type=question_type,
                retention_status=retention_status,
                hit_rep_count=1,
                recall_score=round(recall_sc, 4),
                score_result=sr,
            )

    ranked = sorted(
        by_group.values(),
        key=lambda item: (
            item.score_result.final_score,
            item.score_result.raw_score,
            group_hit_counts.get(item.group_id, 1),
            item.recall_score,
        ),
        reverse=True,
    )[:top_k]

    for item in ranked:
        item.hit_rep_count = group_hit_counts.get(item.group_id, 1)
        if include_diff:
            item.diff = diff_texts(query_scoring_text, item.scoring_text, max_chars=max_diff_chars)

    return ranked


def serialize_guardrails(guardrails: list[GuardrailTrigger]) -> list[dict[str, Any]]:
    return [
        {
            "rule": g.rule,
            "detail": g.detail,
            "diff_a": g.diff_a,
            "diff_b": g.diff_b,
        }
        for g in guardrails
    ]
