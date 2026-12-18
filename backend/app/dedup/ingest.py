"""Concurrent-safe single-hop real-time question ingestion (ADR-0003)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Namespace, Question, QuestionGroup, SuspectedReviewTask
from app.dedup.service import check_question_dedup, serialize_guardrails
from app.indexing.representatives import sync_group_representatives
from app.normalization import normalize_question
from app.scoring import DedupVerdict

_LOCAL_INGEST_LOCKS: dict[str, asyncio.Lock] = {}


@asynccontextmanager
async def _ingest_lock(session: AsyncSession, key: str) -> AsyncGenerator[None, None]:
    """Acquire an in-process lock on SQLite."""
    lock = _LOCAL_INGEST_LOCKS.get(key)
    if lock is None:
        if len(_LOCAL_INGEST_LOCKS) > 4096:
            for stale_key, stale_lock in list(_LOCAL_INGEST_LOCKS.items()):
                if not stale_lock.locked():
                    _LOCAL_INGEST_LOCKS.pop(stale_key, None)
        lock = asyncio.Lock()
        _LOCAL_INGEST_LOCKS[key] = lock
    async with lock:
        yield


@dataclass(slots=True)
class QuestionIngestInput:
    raw_text: str
    external_id: str | None = None
    question_type: str | None = None
    difficulty: str | None = None
    grade: str | None = None
    tags: list[Any] | None = None
    answer: str | None = None
    analysis: str | None = None
    source: str | None = None
    extra: dict[str, Any] | None = None
    batch_id: int | None = None
    on_duplicate: str = "attach"  # "attach" | "reject"


@dataclass(slots=True)
class QuestionIngestResult:
    action: str  # "created_group" | "attached_to_group" | "created_suspected_group" | "rejected"
    verdict: DedupVerdict
    max_score: float
    question_id: int | None
    group_id: int
    matched_group_id: int | None
    matched_question_id: int | None
    review_task_id: int | None
    cross_group_conflict_task_id: int | None
    representative_count: int
    latency_ms: float


async def ingest_question(
    session: AsyncSession,
    namespace: Namespace,
    payload: QuestionIngestInput,
) -> QuestionIngestResult:
    """Ingest a question with external_id idempotency, local lock, and rep sync."""
    async with AsyncExitStack() as lock_stack:
        return await _ingest_question_impl(
            session,
            namespace,
            payload,
            lock_stack=lock_stack,
        )


async def _ingest_question_impl(
    session: AsyncSession,
    namespace: Namespace,
    payload: QuestionIngestInput,
    *,
    lock_stack: AsyncExitStack,
) -> QuestionIngestResult:
    t0 = time.perf_counter()
    clean_external_id = (
        payload.external_id.strip() if payload.external_id and payload.external_id.strip() else None
    )
    payload.external_id = clean_external_id

    norm = normalize_question(payload.raw_text)
    if not norm.recall_text:
        raise ValueError("Question text is empty after normalization")

    # Idempotency check on (namespace, external_id) with lock
    if clean_external_id is not None:
        ext_lock_key = f"ext:{namespace.code}:{clean_external_id}"
        await lock_stack.enter_async_context(_ingest_lock(session, ext_lock_key))
        existing = await session.scalar(
            select(Question)
            .where(
                Question.namespace_id == namespace.id,
                Question.external_id == clean_external_id,
                Question.retention_status != "discarded",
            )
            .order_by(Question.id.desc())
            .limit(1)
        )
        if existing is not None:
            rep_count = len(
                (
                    await session.scalars(
                        select(Question.id).where(
                            Question.group_id == existing.group_id,
                            Question.is_representative.is_(True),
                        )
                    )
                ).all()
            )
            return QuestionIngestResult(
                action="idempotent_hit",
                verdict=DedupVerdict.CONFIRMED_DUPLICATE,
                max_score=1.0,
                question_id=existing.id,
                group_id=existing.group_id,
                matched_group_id=existing.group_id,
                matched_question_id=existing.id,
                review_task_id=None,
                cross_group_conflict_task_id=None,
                representative_count=rep_count,
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            )

    # Lock on (namespace_code, recall_hash) prevents concurrent identical writes
    # from creating duplicate groups.
    lock_key = f"{namespace.code}:{norm.recall_hash}"
    await lock_stack.enter_async_context(_ingest_lock(session, lock_key))

    check = await check_question_dedup(
        session,
        namespace,
        payload.raw_text,
        include_diff=False,
        include_tokens=False,
        normalized=norm,
    )

    confirmed_hits = [
        c for c in check.candidates if c.score_result.verdict == DedupVerdict.CONFIRMED_DUPLICATE
    ]

    # Case A: Confirmed Duplicate
    if confirmed_hits:
        best = confirmed_hits[0]
        if payload.on_duplicate == "reject":
            return QuestionIngestResult(
                action="rejected",
                verdict=DedupVerdict.CONFIRMED_DUPLICATE,
                max_score=best.score_result.final_score,
                question_id=None,
                group_id=best.group_id,
                matched_group_id=best.group_id,
                matched_question_id=best.question_id,
                review_task_id=None,
                cross_group_conflict_task_id=None,
                representative_count=0,
                latency_ms=check.latency_ms,
            )

        target_group = await session.get(QuestionGroup, best.group_id)
        if target_group is None:
            raise RuntimeError(f"Target group {best.group_id} vanished during ingest")

        new_q = Question(
            namespace_id=namespace.id,
            group_id=target_group.id,
            external_id=payload.external_id,
            raw_text=payload.raw_text,
            recall_text=norm.recall_text,
            scoring_text=norm.scoring_text,
            recall_hash=norm.recall_hash,
            norm_version=norm.norm_version,
            retention_status="pending",
            is_representative=False,
            question_type=payload.question_type,
            difficulty=payload.difficulty,
            grade=payload.grade,
            tags=payload.tags or [],
            answer=payload.answer,
            analysis=payload.analysis,
            source=payload.source,
            extra=payload.extra or {},
            batch_id=payload.batch_id,
            index_status="synced",
        )
        session.add(new_q)
        target_group.member_count += 1
        target_group.pending_count += 1
        await session.flush()

        # Single-hop rule: if a 2nd distinct group also confirmed-matches,
        # create a conflict task for human merge.
        conflict_task_id: int | None = None
        if len(confirmed_hits) >= 2:
            second = confirmed_hits[1]
            conflict = SuspectedReviewTask(
                namespace_id=namespace.id,
                task_type="cross_group_conflict",
                source_question_id=new_q.id,
                source_group_id=target_group.id,
                target_group_id=second.group_id,
                target_question_id=second.question_id,
                score=second.score_result.final_score,
                guardrail_reasons=serialize_guardrails(second.score_result.guardrails),
                status="open",
            )
            session.add(conflict)
            await session.flush()
            conflict_task_id = conflict.id

        rep_stats = await sync_group_representatives(
            session,
            target_group.id,
            namespace.code,
            limit=check.effective_config.representative_limit,
        )
        await session.commit()

        return QuestionIngestResult(
            action="attached_to_group",
            verdict=DedupVerdict.CONFIRMED_DUPLICATE,
            max_score=best.score_result.final_score,
            question_id=new_q.id,
            group_id=target_group.id,
            matched_group_id=best.group_id,
            matched_question_id=best.question_id,
            review_task_id=None,
            cross_group_conflict_task_id=conflict_task_id,
            representative_count=rep_stats["elected"],
            latency_ms=check.latency_ms,
        )

    # Case B: Suspected Duplicate (including variant guardrails) -> new group + review task
    if check.verdict == DedupVerdict.SUSPECTED_DUPLICATE and check.candidates:
        top = check.candidates[0]
        new_group = QuestionGroup(
            namespace_id=namespace.id,
            member_count=1,
            kept_count=0,
            pending_count=1,
        )
        session.add(new_group)
        await session.flush()

        new_q = Question(
            namespace_id=namespace.id,
            group_id=new_group.id,
            external_id=payload.external_id,
            raw_text=payload.raw_text,
            recall_text=norm.recall_text,
            scoring_text=norm.scoring_text,
            recall_hash=norm.recall_hash,
            norm_version=norm.norm_version,
            retention_status="pending",
            is_representative=False,
            question_type=payload.question_type,
            difficulty=payload.difficulty,
            grade=payload.grade,
            tags=payload.tags or [],
            answer=payload.answer,
            analysis=payload.analysis,
            source=payload.source,
            extra=payload.extra or {},
            batch_id=payload.batch_id,
            index_status="synced",
        )
        session.add(new_q)
        await session.flush()
        new_group.anchor_question_id = new_q.id

        review_task = SuspectedReviewTask(
            namespace_id=namespace.id,
            task_type="suspected_duplicate",
            source_question_id=new_q.id,
            source_group_id=new_group.id,
            target_group_id=top.group_id,
            target_question_id=top.question_id,
            score=top.score_result.final_score,
            guardrail_reasons=serialize_guardrails(top.score_result.guardrails),
            status="open",
        )
        session.add(review_task)
        await session.flush()

        rep_stats = await sync_group_representatives(
            session,
            new_group.id,
            namespace.code,
            limit=check.effective_config.representative_limit,
        )
        await session.commit()

        return QuestionIngestResult(
            action="created_suspected_group",
            verdict=DedupVerdict.SUSPECTED_DUPLICATE,
            max_score=top.score_result.final_score,
            question_id=new_q.id,
            group_id=new_group.id,
            matched_group_id=top.group_id,
            matched_question_id=top.question_id,
            review_task_id=review_task.id,
            cross_group_conflict_task_id=None,
            representative_count=rep_stats["elected"],
            latency_ms=check.latency_ms,
        )

    # Case C: Unique -> new group with retention_status="kept"
    new_group = QuestionGroup(
        namespace_id=namespace.id,
        member_count=1,
        kept_count=1,
        pending_count=0,
    )
    session.add(new_group)
    await session.flush()

    new_q = Question(
        namespace_id=namespace.id,
        group_id=new_group.id,
        external_id=payload.external_id,
        raw_text=payload.raw_text,
        recall_text=norm.recall_text,
        scoring_text=norm.scoring_text,
        recall_hash=norm.recall_hash,
        norm_version=norm.norm_version,
        retention_status="kept",
        is_representative=False,
        question_type=payload.question_type,
        difficulty=payload.difficulty,
        grade=payload.grade,
        tags=payload.tags or [],
        answer=payload.answer,
        analysis=payload.analysis,
        source=payload.source,
        extra=payload.extra or {},
        batch_id=payload.batch_id,
        index_status="synced",
    )
    session.add(new_q)
    await session.flush()
    new_group.anchor_question_id = new_q.id

    rep_stats = await sync_group_representatives(
        session,
        new_group.id,
        namespace.code,
        limit=check.effective_config.representative_limit,
    )
    await session.commit()

    return QuestionIngestResult(
        action="created_group",
        verdict=DedupVerdict.UNIQUE,
        max_score=check.max_score,
        question_id=new_q.id,
        group_id=new_group.id,
        matched_group_id=None,
        matched_question_id=None,
        review_task_id=None,
        cross_group_conflict_task_id=None,
        representative_count=rep_stats["elected"],
        latency_ms=check.latency_ms,
    )
