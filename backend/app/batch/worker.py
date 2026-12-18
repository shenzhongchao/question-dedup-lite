"""In-process async batch worker implementing streaming two-stage cluster -> merge."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.in_batch_index import InBatchNearDupIndex
from app.batch.parser import ParsedBatchRow, iter_parsed_rows
from app.db.config_resolver import EffectiveDedupConfig, resolve_effective_config
from app.db.models import (
    BatchJob,
    BatchJobItem,
    Namespace,
    Question,
    QuestionGroup,
    SuspectedReviewTask,
)
from app.db.session import get_session_factory
from app.dedup.service import serialize_guardrails
from app.indexing.local_index import get_local_index
from app.indexing.representatives import build_question_doc, sync_group_representatives
from app.normalization import NormalizedQuestion, normalize_question
from app.scoring import DedupVerdict, score_pair

logger = logging.getLogger(__name__)

CHUNK_SIZE = 200
_active_tasks: dict[int, asyncio.Task[None]] = {}


async def mark_interrupted_jobs() -> int:
    """Mark stale running jobs from a previous process crash/restart as interrupted."""
    factory = get_session_factory()
    async with factory() as session:
        res = await session.execute(
            update(BatchJob)
            .where(BatchJob.status == "running")
            .values(
                status="interrupted",
                error_message="Service restarted while batch job was running",
                finished_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return int(res.rowcount or 0)


def enqueue_batch_job(job_id: int) -> None:
    """Schedule a batch job on the FastAPI event loop."""
    task = asyncio.create_task(_run_batch_job_safe(job_id), name=f"batch-job-{job_id}")
    _active_tasks[job_id] = task
    task.add_done_callback(lambda _t: _active_tasks.pop(job_id, None))


async def _run_batch_job_safe(job_id: int) -> None:
    try:
        await _run_batch_job(job_id)
    except Exception as exc:
        logger.exception("Batch job %s failed: %s", job_id, exc)
        factory = get_session_factory()
        async with factory() as session:
            job = await session.get(BatchJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = str(exc)[:2000]
                job.finished_at = datetime.now(UTC)
                await session.commit()


async def _search_chunk(
    namespace_code: str,
    norms: list[NormalizedQuestion],
    top_k: int,
) -> list[dict[int, float]]:
    """Run batched recall for all rows in the chunk (local index)."""
    recall_size = max(top_k * 2, 30)
    local_idx = get_local_index()
    return [
        local_idx.search(namespace_code, norm.recall_text, size=recall_size)
        if norm.recall_text
        else {}
        for norm in norms
    ]


async def _process_chunk(
    session: AsyncSession,
    job: BatchJob,
    ns: Namespace,
    eff_cfg: EffectiveDedupConfig,
    chunk: list[ParsedBatchRow],
    in_batch_index: InBatchNearDupIndex,
    cluster_to_group_id: dict[int, int],
    counters: dict[str, Any],
) -> None:
    scoring_cfg = eff_cfg.to_scoring_config()
    norms = [normalize_question(row.raw_text) for row in chunk]

    # Stage 1: In-batch exact + near-duplicate clustering (respects variant guardrails)
    in_batch_matches = [
        in_batch_index.add_or_match(norm, row.row_index, scoring_cfg)
        for row, norm in zip(chunk, norms, strict=True)
    ]

    # Stage 2: Cross-bank local search + SQLite exact recall_hash batch lookup
    search_hits = await _search_chunk(ns.code, norms, eff_cfg.recall_top_k)

    chunk_hashes = list({n.recall_hash for n in norms if n.recall_text})
    exact_by_hash: dict[str, Question] = {}
    if chunk_hashes:
        exact_rows = (
            await session.scalars(
                select(Question).where(
                    Question.namespace_id == ns.id,
                    Question.recall_hash.in_(chunk_hashes),
                    Question.retention_status != "discarded",
                )
            )
        ).all()
        for q in exact_rows:
            exact_by_hash.setdefault(q.recall_hash, q)

    all_recalled_ids: set[int] = set()
    for d in search_hits:
        all_recalled_ids.update(d.keys())

    candidates_by_id: dict[int, Question] = {}
    if all_recalled_ids:
        cand_rows = (
            await session.scalars(
                select(Question).where(
                    Question.id.in_(all_recalled_ids),
                    Question.namespace_id == ns.id,
                    Question.retention_status != "discarded",
                )
            )
        ).all()
        candidates_by_id = {q.id: q for q in cand_rows}

    # Evaluate every row in the chunk
    touched_existing_groups: set[int] = set()
    new_questions_to_index: list[Question] = []
    job_items: list[BatchJobItem] = []

    for row, norm, match, hit_map in zip(chunk, norms, in_batch_matches, search_hits, strict=True):
        cid = match.cluster_id
        in_batch_dup = match.is_duplicate
        if in_batch_dup:
            counters["in_batch_duplicate_count"] += 1

        # Build candidate set from local hits + SQLite exact match
        cand_list: list[Question] = []
        seen_qids: set[int] = set()
        if norm.recall_hash in exact_by_hash:
            eq = exact_by_hash[norm.recall_hash]
            cand_list.append(eq)
            seen_qids.add(eq.id)
        for qid in hit_map:
            if qid not in seen_qids and qid in candidates_by_id:
                cand_list.append(candidates_by_id[qid])
                seen_qids.add(qid)

        best_q: Question | None = None
        best_sr = None
        for cand in cand_list:
            sr = score_pair(
                norm.scoring_text, cand.scoring_text, scoring_cfg, already_normalized=True
            )
            if best_sr is None or (sr.final_score, sr.raw_score) > (
                best_sr.final_score,
                best_sr.raw_score,
            ):
                best_q = cand
                best_sr = sr

        if best_sr is not None and best_q is not None:
            verdict = best_sr.verdict
            score = best_sr.final_score
            is_variant = best_sr.is_variant
            guardrails_json = serialize_guardrails(best_sr.guardrails)
        else:
            verdict = DedupVerdict.UNIQUE
            score = 0.0
            is_variant = False
            guardrails_json = []

        # If not confirmed against existing bank, promote confirmed in-batch duplicates
        if in_batch_dup and verdict != DedupVerdict.CONFIRMED_DUPLICATE:
            verdict = DedupVerdict.CONFIRMED_DUPLICATE
            score = max(score, match.score)
            is_variant = False
            guardrails_json = []

        # Track summary counters
        if verdict == DedupVerdict.CONFIRMED_DUPLICATE:
            counters["confirmed_duplicate_count"] += 1
        elif verdict == DedupVerdict.SUSPECTED_DUPLICATE:
            counters["suspected_duplicate_count"] += 1
            if is_variant:
                counters["variant_count"] += 1
        else:
            counters["unique_count"] += 1

        ingested_qid: int | None = None
        if job.mode == "check_and_ingest" and norm.recall_text:
            # Handle exact or near duplicate already grouped earlier in this batch
            if cid in cluster_to_group_id:
                target_grp = await session.get(QuestionGroup, cluster_to_group_id[cid])
                if target_grp is not None:
                    new_q = Question(
                        namespace_id=ns.id,
                        group_id=target_grp.id,
                        external_id=row.external_id,
                        raw_text=row.raw_text,
                        recall_text=norm.recall_text,
                        scoring_text=norm.scoring_text,
                        recall_hash=norm.recall_hash,
                        norm_version=norm.norm_version,
                        retention_status="pending",
                        is_representative=False,
                        question_type=row.question_type,
                        difficulty=row.difficulty,
                        grade=row.grade,
                        tags=row.tags or [],
                        answer=row.answer,
                        analysis=row.analysis,
                        source=row.source,
                        batch_id=job.id,
                        index_status="synced",
                    )
                    session.add(new_q)
                    target_grp.member_count += 1
                    target_grp.pending_count += 1
                    await session.flush()
                    ingested_qid = new_q.id
                    touched_existing_groups.add(target_grp.id)
            elif verdict == DedupVerdict.CONFIRMED_DUPLICATE and best_q is not None:
                target_grp = await session.get(QuestionGroup, best_q.group_id)
                if target_grp is not None:
                    new_q = Question(
                        namespace_id=ns.id,
                        group_id=target_grp.id,
                        external_id=row.external_id,
                        raw_text=row.raw_text,
                        recall_text=norm.recall_text,
                        scoring_text=norm.scoring_text,
                        recall_hash=norm.recall_hash,
                        norm_version=norm.norm_version,
                        retention_status="pending",
                        is_representative=False,
                        question_type=row.question_type,
                        difficulty=row.difficulty,
                        grade=row.grade,
                        tags=row.tags or [],
                        answer=row.answer,
                        analysis=row.analysis,
                        source=row.source,
                        batch_id=job.id,
                        index_status="synced",
                    )
                    session.add(new_q)
                    target_grp.member_count += 1
                    target_grp.pending_count += 1
                    await session.flush()
                    ingested_qid = new_q.id
                    cluster_to_group_id[cid] = target_grp.id
                    touched_existing_groups.add(target_grp.id)
            else:
                is_suspected = verdict == DedupVerdict.SUSPECTED_DUPLICATE and best_q is not None
                new_grp = QuestionGroup(
                    namespace_id=ns.id,
                    member_count=1,
                    kept_count=0 if is_suspected else 1,
                    pending_count=1 if is_suspected else 0,
                )
                session.add(new_grp)
                await session.flush()
                new_q = Question(
                    namespace_id=ns.id,
                    group_id=new_grp.id,
                    external_id=row.external_id,
                    raw_text=row.raw_text,
                    recall_text=norm.recall_text,
                    scoring_text=norm.scoring_text,
                    recall_hash=norm.recall_hash,
                    norm_version=norm.norm_version,
                    retention_status="pending" if is_suspected else "kept",
                    is_representative=True,
                    question_type=row.question_type,
                    difficulty=row.difficulty,
                    grade=row.grade,
                    tags=row.tags or [],
                    answer=row.answer,
                    analysis=row.analysis,
                    source=row.source,
                    batch_id=job.id,
                    index_status="synced",
                )
                session.add(new_q)
                await session.flush()
                new_grp.anchor_question_id = new_q.id
                ingested_qid = new_q.id
                cluster_to_group_id[cid] = new_grp.id
                new_questions_to_index.append(new_q)

                if is_suspected and best_q is not None:
                    session.add(
                        SuspectedReviewTask(
                            namespace_id=ns.id,
                            task_type="suspected_duplicate",
                            source_question_id=new_q.id,
                            source_group_id=new_grp.id,
                            target_group_id=best_q.group_id,
                            target_question_id=best_q.id,
                            score=score,
                            guardrail_reasons=guardrails_json,
                            status="open",
                        )
                    )

        has_match = best_q is not None and verdict != DedupVerdict.UNIQUE
        job_items.append(
            BatchJobItem(
                job_id=job.id,
                row_index=row.row_index,
                external_id=row.external_id,
                source=row.source,
                raw_text=row.raw_text,
                verdict=verdict.value,
                score=score,
                matched_question_id=best_q.id if has_match and best_q else None,
                matched_group_id=best_q.group_id if has_match and best_q else None,
                matched_source=best_q.source if has_match and best_q else None,
                in_batch_cluster_id=cid,
                guardrail_reasons=guardrails_json,
                ingested_question_id=ingested_qid,
                extra={"is_variant": is_variant, "in_batch_duplicate": in_batch_dup},
            )
        )

    session.add_all(job_items)
    await session.flush()

    # Bulk-index newly created standalone groups into search index
    if job.mode == "check_and_ingest":
        if new_questions_to_index:
            local_idx = get_local_index()
            for q in new_questions_to_index:
                local_idx.upsert_doc(build_question_doc(q, ns.code))
                q.index_status = "synced"

        # Re-sync representative pools (<= 10) for existing groups that gained duplicates
        for gid in touched_existing_groups:
            await sync_group_representatives(
                session,
                gid,
                ns.code,
                limit=eff_cfg.representative_limit,
            )
    counters["processed_count"] += len(chunk)
    job.processed_count = counters["processed_count"]
    await session.commit()


async def _run_batch_job(job_id: int) -> None:
    factory = get_session_factory()
    async with factory() as session:
        job = await session.get(BatchJob, job_id)
        if job is None:
            return
        ns = await session.get(Namespace, job.namespace_id)
        if ns is None or not job.file_path:
            job.status = "failed"
            job.error_message = "Missing namespace or file path"
            await session.commit()
            return

        file_path = Path(job.file_path)
        if not file_path.is_file():
            job.status = "failed"
            job.error_message = f"Uploaded file not found: {file_path}"
            await session.commit()
            return

        job.status = "running"
        job.started_at = datetime.now(UTC)
        await session.commit()

        eff_cfg = await resolve_effective_config(session, ns.id)
        in_batch_index = InBatchNearDupIndex()
        cluster_to_group_id: dict[int, int] = {}
        counters: dict[str, Any] = {
            "processed_count": 0,
            "confirmed_duplicate_count": 0,
            "suspected_duplicate_count": 0,
            "variant_count": 0,
            "in_batch_duplicate_count": 0,
            "unique_count": 0,
        }

        chunk: list[ParsedBatchRow] = []
        for parsed_row in iter_parsed_rows(file_path, job.column_mapping or {}):
            chunk.append(parsed_row)
            if len(chunk) >= CHUNK_SIZE:
                await _process_chunk(
                    session,
                    job,
                    ns,
                    eff_cfg,
                    chunk,
                    in_batch_index,
                    cluster_to_group_id,
                    counters,
                )
                chunk.clear()
                await asyncio.sleep(0)  # yield to event loop for online requests

        if chunk:
            await _process_chunk(
                session,
                job,
                ns,
                eff_cfg,
                chunk,
                in_batch_index,
                cluster_to_group_id,
                counters,
            )
            chunk.clear()

        total = counters["processed_count"]
        confirmed = counters["confirmed_duplicate_count"]
        suspected = counters["suspected_duplicate_count"]
        variants = counters["variant_count"]
        in_batch_dup = counters["in_batch_duplicate_count"]

        job.total_count = total
        job.processed_count = total
        job.status = "completed"
        job.finished_at = datetime.now(UTC)
        job.summary = {
            "total_count": total,
            "confirmed_duplicate_count": confirmed,
            "suspected_duplicate_count": suspected,
            "variant_count": variants,
            "in_batch_duplicate_count": in_batch_dup,
            "unique_count": counters["unique_count"],
            "duplicate_rate": round(confirmed / total, 4) if total > 0 else 0.0,
            "variant_rate": round(variants / total, 4) if total > 0 else 0.0,
        }
        await session.commit()
        logger.info("Batch job %s completed: total=%s summary=%s", job.id, total, job.summary)
