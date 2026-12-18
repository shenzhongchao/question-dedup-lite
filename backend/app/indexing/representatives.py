"""Local representative sample pool synchronizer (ADR-0003: <= limit per group)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Question, QuestionGroup
from app.indexing.local_index import get_local_index
from app.indexing.rep_selector import RepCandidate, select_representatives

__all__ = [
    "RepCandidate",
    "build_question_doc",
    "select_representatives",
    "sync_group_representatives",
]


def build_question_doc(question: Question, namespace_code: str) -> dict[str, Any]:
    max_chars = get_settings().max_recall_chars
    recall_text = (
        question.recall_text[:max_chars]
        if max_chars > 0 and len(question.recall_text) > max_chars
        else question.recall_text
    )
    return {
        "recall_text": recall_text,
        "question_id": question.id,
        "group_id": question.group_id,
        "namespace": namespace_code,
        "question_type": question.question_type,
        "source": question.source,
        "retention_status": question.retention_status,
        "updated_at": question.updated_at.isoformat() if question.updated_at else None,
    }


async def sync_group_representatives(
    session: AsyncSession,
    group_id: int,
    namespace_code: str,
    limit: int = 10,
    *,
    force_upsert_ids: set[int] | None = None,
) -> dict[str, int]:
    """Recompute representative pool for a group and sync diff to the local index."""
    group = await session.get(QuestionGroup, group_id)
    if group is None:
        return {"elected": 0, "upserted": 0, "deleted": 0}

    members = list(
        (
            await session.scalars(
                select(Question).where(Question.group_id == group_id).order_by(Question.id.asc())
            )
        ).all()
    )

    candidates = [
        RepCandidate(id=q.id, retention_status=q.retention_status, recall_text=q.recall_text)
        for q in members
    ]
    elected_ids = set(select_representatives(candidates, group.anchor_question_id, limit=limit))
    forced = force_upsert_ids or set()

    to_upsert: list[Question] = []
    to_delete: list[Question] = []

    for q in members:
        should_be_rep = q.id in elected_ids
        if should_be_rep:
            if not q.is_representative or q.index_status != "synced" or q.id in forced:
                to_upsert.append(q)
            q.is_representative = True
        else:
            if q.is_representative:
                to_delete.append(q)
            elif q.index_status != "synced":
                q.index_status = "synced"
            q.is_representative = False

    if not to_upsert and not to_delete:
        return {"elected": len(elected_ids), "upserted": 0, "deleted": 0}

    local_idx = get_local_index()
    for q in to_upsert:
        local_idx.upsert_doc(build_question_doc(q, namespace_code))
        q.index_status = "synced"
    for q in to_delete:
        local_idx.delete_doc(q.id)
        q.index_status = "synced"
    await session.flush()
    return {"elected": len(elected_ids), "upserted": len(to_upsert), "deleted": len(to_delete)}
