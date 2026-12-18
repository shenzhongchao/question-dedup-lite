"""Service functions for group curation, micro-editing, split/merge, and review resolution."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.config_resolver import resolve_effective_config
from app.db.models import Namespace, Question, QuestionGroup, SuspectedReviewTask
from app.indexing.representatives import sync_group_representatives
from app.normalization import normalize_question


async def recompute_group_stats(session: AsyncSession, group: QuestionGroup) -> None:
    """Recalculate member_count, kept_count, pending_count, and ensure valid anchor."""
    members = list(
        (
            await session.scalars(
                select(Question).where(Question.group_id == group.id).order_by(Question.id.asc())
            )
        ).all()
    )
    group.member_count = len(members)
    group.kept_count = sum(1 for m in members if m.retention_status == "kept")
    group.pending_count = sum(1 for m in members if m.retention_status == "pending")

    member_ids = {m.id for m in members}
    if not members:
        group.anchor_question_id = None
    elif group.anchor_question_id not in member_ids:
        kept_first = next((m.id for m in members if m.retention_status == "kept"), None)
        pending_first = next((m.id for m in members if m.retention_status == "pending"), None)
        group.anchor_question_id = kept_first or pending_first or members[0].id
    await session.flush()


async def update_question_retention(
    session: AsyncSession,
    question: Question,
    namespace: Namespace,
    retention_status: str,
) -> Question:
    question.retention_status = retention_status
    group = await session.get(QuestionGroup, question.group_id)
    if group is not None:
        await recompute_group_stats(session, group)
        eff = await resolve_effective_config(session, namespace.id)
        await sync_group_representatives(
            session,
            group.id,
            namespace.code,
            limit=eff.representative_limit,
            force_upsert_ids={question.id} if retention_status != "discarded" else None,
        )
    await session.commit()
    await session.refresh(question)
    return question


async def micro_edit_question(
    session: AsyncSession,
    question: Question,
    namespace: Namespace,
    updates: dict[str, Any],
) -> Question:
    """Edit a question, updating the local index if the stem changed."""
    text_changed = False
    if "raw_text" in updates and updates["raw_text"] is not None:
        new_raw = updates["raw_text"].strip()
        if not new_raw:
            raise ValueError("raw_text cannot be empty")
        if new_raw != question.raw_text:
            norm = normalize_question(new_raw)
            if not norm.recall_text:
                raise ValueError("Normalized text cannot be empty")
            question.raw_text = new_raw
            question.recall_text = norm.recall_text
            question.scoring_text = norm.scoring_text
            question.recall_hash = norm.recall_hash
            question.norm_version = norm.norm_version
            text_changed = True

    for field in (
        "answer",
        "analysis",
        "question_type",
        "difficulty",
        "grade",
        "source",
        "tags",
        "extra",
    ):
        if field in updates and updates[field] is not None:
            setattr(question, field, updates[field])

    await session.flush()

    if text_changed or "question_type" in updates or "source" in updates:
        eff = await resolve_effective_config(session, namespace.id)
        await sync_group_representatives(
            session,
            question.group_id,
            namespace.code,
            limit=eff.representative_limit,
            force_upsert_ids={question.id},
        )

    await session.commit()
    await session.refresh(question)
    return question


async def set_group_anchor(
    session: AsyncSession,
    group: QuestionGroup,
    namespace: Namespace,
    anchor_question_id: int,
) -> QuestionGroup:
    member = await session.scalar(
        select(Question).where(
            Question.id == anchor_question_id,
            Question.group_id == group.id,
        )
    )
    if member is None:
        raise ValueError("Anchor question does not belong to this group")
    group.anchor_question_id = anchor_question_id
    await session.flush()
    eff = await resolve_effective_config(session, namespace.id)
    await sync_group_representatives(
        session, group.id, namespace.code, limit=eff.representative_limit
    )
    await session.commit()
    await session.refresh(group)
    return group


async def split_group_members(
    session: AsyncSession,
    group: QuestionGroup,
    namespace: Namespace,
    question_ids: list[int],
) -> tuple[QuestionGroup, QuestionGroup]:
    """Split selected members out of `group` into a new independent QuestionGroup."""
    members = list(
        (
            await session.scalars(
                select(Question).where(Question.group_id == group.id).order_by(Question.id.asc())
            )
        ).all()
    )
    to_move = [m for m in members if m.id in set(question_ids)]
    remaining = [m for m in members if m.id not in set(question_ids)]
    if not to_move or not remaining:
        raise ValueError("Split must move at least one member and leave at least one member")

    new_group = QuestionGroup(
        namespace_id=namespace.id,
        member_count=len(to_move),
        kept_count=0,
        pending_count=0,
    )
    session.add(new_group)
    await session.flush()

    for m in to_move:
        m.group_id = new_group.id
        if m.retention_status == "pending":
            m.retention_status = "kept"

    await recompute_group_stats(session, group)
    await recompute_group_stats(session, new_group)

    eff = await resolve_effective_config(session, namespace.id)
    moved_ids = {m.id for m in to_move}
    await sync_group_representatives(
        session, group.id, namespace.code, limit=eff.representative_limit
    )
    await sync_group_representatives(
        session,
        new_group.id,
        namespace.code,
        limit=eff.representative_limit,
        force_upsert_ids=moved_ids,
    )
    await session.commit()
    await session.refresh(group)
    await session.refresh(new_group)
    return group, new_group


async def merge_groups(
    session: AsyncSession,
    source_group: QuestionGroup,
    target_group: QuestionGroup,
    namespace: Namespace,
) -> QuestionGroup:
    """Merge all members from source_group into target_group and remove source_group."""
    if source_group.id == target_group.id:
        raise ValueError("Cannot merge a group into itself")
    if source_group.namespace_id != target_group.namespace_id:
        raise ValueError("Cannot merge groups from different namespaces")

    src_members = list(
        (await session.scalars(select(Question).where(Question.group_id == source_group.id))).all()
    )
    moved_ids: set[int] = set()
    for m in src_members:
        m.group_id = target_group.id
        moved_ids.add(m.id)

    # Redirect any other open review tasks referencing source_group to target_group
    await session.execute(
        update(SuspectedReviewTask)
        .where(SuspectedReviewTask.source_group_id == source_group.id)
        .values(source_group_id=target_group.id)
    )
    await session.execute(
        update(SuspectedReviewTask)
        .where(SuspectedReviewTask.target_group_id == source_group.id)
        .values(target_group_id=target_group.id)
    )

    await session.flush()
    await session.delete(source_group)
    await recompute_group_stats(session, target_group)

    eff = await resolve_effective_config(session, namespace.id)
    await sync_group_representatives(
        session,
        target_group.id,
        namespace.code,
        limit=eff.representative_limit,
        force_upsert_ids=moved_ids,
    )
    await session.commit()
    await session.refresh(target_group)
    return target_group


async def resolve_review_task(
    session: AsyncSession,
    task: SuspectedReviewTask,
    namespace: Namespace,
    action: str,
) -> SuspectedReviewTask:
    """Resolve an open review task by merging groups or dismissing as distinct."""
    if task.status != "open":
        raise ValueError(f"Review task {task.id} is already {task.status}")

    src_q = await session.get(Question, task.source_question_id)

    if action == "merge":
        src_group = await session.get(QuestionGroup, task.source_group_id)
        tgt_group = await session.get(QuestionGroup, task.target_group_id)
        task.status = "merged"
        task.resolved_at = datetime.now(UTC)

        if src_group is not None and tgt_group is not None and src_group.id != tgt_group.id:
            await merge_groups(
                session,
                src_group,
                tgt_group,
                namespace,
            )
        else:
            await session.commit()
    elif action == "dismiss":
        task.status = "dismissed"
        task.resolved_at = datetime.now(UTC)
        # Promote suspected source question from pending -> kept if it was waiting in its own group
        if src_q is not None and src_q.retention_status == "pending":
            src_q.retention_status = "kept"
            src_group = await session.get(QuestionGroup, src_q.group_id)
            if src_group is not None:
                await recompute_group_stats(session, src_group)
                eff = await resolve_effective_config(session, namespace.id)
                await sync_group_representatives(
                    session,
                    src_group.id,
                    namespace.code,
                    limit=eff.representative_limit,
                    force_upsert_ids={src_q.id},
                )
        await session.commit()
    else:
        raise ValueError(f"Unsupported review action: {action}")

    await session.refresh(task)
    return task


async def count_groups(session: AsyncSession, stmt: Any) -> int:
    subq = stmt.subquery()
    val = await session.scalar(select(func.count()).select_from(subq))
    return int(val or 0)
