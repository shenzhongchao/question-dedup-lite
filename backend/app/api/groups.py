"""REST endpoints for question groups, micro-editing, review queue, and browse/export."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import require_auth
from app.db.config_resolver import get_namespace_by_code
from app.db.models import Namespace, Question, QuestionGroup, SuspectedReviewTask
from app.db.session import get_db_session
from app.groups.service import (
    count_groups,
    merge_groups,
    micro_edit_question,
    resolve_review_task,
    set_group_anchor,
    split_group_members,
    update_question_retention,
)
from app.scoring import diff_texts

router = APIRouter(prefix="/api/v1", tags=["groups-reviews-questions"])


class RetentionUpdateRequest(BaseModel):
    retention_status: str = Field(pattern="^(kept|pending|discarded)$")


class QuestionMicroEditRequest(BaseModel):
    raw_text: str | None = None
    answer: str | None = None
    analysis: str | None = None
    question_type: str | None = None
    difficulty: str | None = None
    grade: str | None = None
    source: str | None = None
    tags: list[Any] | None = None


class AnchorUpdateRequest(BaseModel):
    anchor_question_id: int


class GroupSplitRequest(BaseModel):
    question_ids: list[int] = Field(min_length=1)


class GroupMergeRequest(BaseModel):
    source_group_id: int
    target_group_id: int


class ReviewResolveRequest(BaseModel):
    action: str = Field(pattern="^(merge|dismiss)$")


def _serialize_question(q: Question) -> dict[str, Any]:
    return {
        "id": q.id,
        "namespace_id": q.namespace_id,
        "group_id": q.group_id,
        "external_id": q.external_id,
        "raw_text": q.raw_text,
        "recall_text": q.recall_text,
        "scoring_text": q.scoring_text,
        "norm_version": q.norm_version,
        "retention_status": q.retention_status,
        "is_representative": q.is_representative,
        "question_type": q.question_type,
        "difficulty": q.difficulty,
        "grade": q.grade,
        "tags": q.tags,
        "answer": q.answer,
        "analysis": q.analysis,
        "source": q.source,
        "batch_id": q.batch_id,
        "index_status": q.index_status,
        "created_at": q.created_at.isoformat() if q.created_at else None,
        "updated_at": q.updated_at.isoformat() if q.updated_at else None,
    }


@router.get("/groups")
async def list_groups(
    namespace: str = Query(default="math"),
    filter_mode: str = Query(default="needs_review", pattern="^(needs_review|multi|all)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")

    stmt = select(QuestionGroup).where(QuestionGroup.namespace_id == ns.id)
    if filter_mode == "needs_review":
        stmt = stmt.where(or_(QuestionGroup.member_count >= 2, QuestionGroup.pending_count > 0))
    elif filter_mode == "multi":
        stmt = stmt.where(QuestionGroup.member_count >= 2)

    total = await count_groups(session, stmt)
    groups = list(
        (
            await session.scalars(
                stmt.order_by(
                    QuestionGroup.pending_count.desc(),
                    QuestionGroup.member_count.desc(),
                    QuestionGroup.updated_at.desc(),
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )

    anchor_ids = [g.anchor_question_id for g in groups if g.anchor_question_id is not None]
    anchors_map: dict[int, Question] = {}
    if anchor_ids:
        anchor_rows = (
            await session.scalars(select(Question).where(Question.id.in_(anchor_ids)))
        ).all()
        anchors_map = {q.id: q for q in anchor_rows}

    items = []
    for g in groups:
        anchor = anchors_map.get(g.anchor_question_id or -1)
        items.append(
            {
                "id": g.id,
                "namespace": ns.code,
                "anchor_question_id": g.anchor_question_id,
                "anchor_raw_text": anchor.raw_text if anchor else "",
                "anchor_scoring_text": anchor.scoring_text if anchor else "",
                "anchor_source": anchor.source if anchor else None,
                "member_count": g.member_count,
                "kept_count": g.kept_count,
                "pending_count": g.pending_count,
                "created_at": g.created_at.isoformat() if g.created_at else None,
                "updated_at": g.updated_at.isoformat() if g.updated_at else None,
            }
        )

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/groups/{group_id}")
async def get_group_detail(
    group_id: int,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    group = await session.get(QuestionGroup, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    ns = await session.get(Namespace, group.namespace_id)

    members = list(
        (
            await session.scalars(
                select(Question)
                .where(Question.group_id == group.id)
                .order_by(Question.created_at.asc(), Question.id.asc())
            )
        ).all()
    )

    anchor = next((m for m in members if m.id == group.anchor_question_id), None)
    if anchor is None and members:
        anchor = members[0]

    serialized_members = []
    timeline = []
    for m in members:
        data = _serialize_question(m)
        if anchor is not None and m.id != anchor.id:
            data["diff_vs_anchor"] = [
                {"op": s.op, "text": s.text}
                for s in diff_texts(anchor.scoring_text, m.scoring_text)
            ]
        else:
            data["diff_vs_anchor"] = []
        serialized_members.append(data)
        timeline.append(
            {
                "question_id": m.id,
                "external_id": m.external_id,
                "source": m.source,
                "batch_id": m.batch_id,
                "retention_status": m.retention_status,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
        )

    return {
        "id": group.id,
        "namespace": ns.code if ns else "",
        "anchor_question_id": group.anchor_question_id,
        "member_count": group.member_count,
        "kept_count": group.kept_count,
        "pending_count": group.pending_count,
        "created_at": group.created_at.isoformat() if group.created_at else None,
        "updated_at": group.updated_at.isoformat() if group.updated_at else None,
        "members": serialized_members,
        "provenance_timeline": timeline,
    }


@router.patch("/questions/{question_id}/retention")
async def patch_question_retention(
    question_id: int,
    payload: RetentionUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    q = await session.get(Question, question_id)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    ns = await session.get(Namespace, q.namespace_id)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    updated = await update_question_retention(session, q, ns, payload.retention_status)
    return _serialize_question(updated)


@router.patch("/questions/{question_id}")
async def patch_question_content(
    question_id: int,
    payload: QuestionMicroEditRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    q = await session.get(Question, question_id)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    ns = await session.get(Namespace, q.namespace_id)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    try:
        updated = await micro_edit_question(session, q, ns, payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _serialize_question(updated)


@router.post("/groups/{group_id}/anchor")
async def post_group_anchor(
    group_id: int,
    payload: AnchorUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    group = await session.get(QuestionGroup, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    ns = await session.get(Namespace, group.namespace_id)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    try:
        updated = await set_group_anchor(session, group, ns, payload.anchor_question_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return {"id": updated.id, "anchor_question_id": updated.anchor_question_id}


@router.post("/groups/{group_id}/split")
async def post_group_split(
    group_id: int,
    payload: GroupSplitRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    group = await session.get(QuestionGroup, group_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    ns = await session.get(Namespace, group.namespace_id)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    try:
        orig, created = await split_group_members(
            session,
            group,
            ns,
            payload.question_ids,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return {
        "original_group_id": orig.id,
        "original_member_count": orig.member_count,
        "new_group_id": created.id,
        "new_member_count": created.member_count,
    }


@router.post("/groups/merge")
async def post_groups_merge(
    payload: GroupMergeRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    src = await session.get(QuestionGroup, payload.source_group_id)
    tgt = await session.get(QuestionGroup, payload.target_group_id)
    if src is None or tgt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group not found")
    ns = await session.get(Namespace, tgt.namespace_id)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    try:
        merged = await merge_groups(session, src, tgt, ns)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return {
        "target_group_id": merged.id,
        "member_count": merged.member_count,
        "kept_count": merged.kept_count,
        "pending_count": merged.pending_count,
    }


@router.get("/reviews")
async def list_reviews(
    namespace: str = Query(default="math"),
    review_status: str = Query(
        default="open", alias="status", pattern="^(open|merged|dismissed|all)$"
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")

    stmt = select(SuspectedReviewTask).where(SuspectedReviewTask.namespace_id == ns.id)
    if review_status != "all":
        stmt = stmt.where(SuspectedReviewTask.status == review_status)

    total = await count_groups(session, stmt)
    tasks = list(
        (
            await session.scalars(
                stmt.order_by(SuspectedReviewTask.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )

    q_ids = {t.source_question_id for t in tasks} | {t.target_question_id for t in tasks}
    q_map: dict[int, Question] = {}
    if q_ids:
        q_rows = (await session.scalars(select(Question).where(Question.id.in_(q_ids)))).all()
        q_map = {q.id: q for q in q_rows}

    items = []
    for t in tasks:
        sq = q_map.get(t.source_question_id)
        tq = q_map.get(t.target_question_id)
        diff = (
            [{"op": s.op, "text": s.text} for s in diff_texts(sq.scoring_text, tq.scoring_text)]
            if sq and tq
            else []
        )
        items.append(
            {
                "id": t.id,
                "namespace": ns.code,
                "task_type": t.task_type,
                "status": t.status,
                "score": t.score,
                "guardrail_reasons": t.guardrail_reasons,
                "source_group_id": t.source_group_id,
                "target_group_id": t.target_group_id,
                "source_question": _serialize_question(sq) if sq else None,
                "target_question": _serialize_question(tq) if tq else None,
                "diff": diff,
                "created_at": t.created_at.isoformat() if t.created_at else None,
                "resolved_at": t.resolved_at.isoformat() if t.resolved_at else None,
            }
        )

    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.post("/reviews/{task_id}/resolve")
async def post_resolve_review(
    task_id: int,
    payload: ReviewResolveRequest,
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    task = await session.get(SuspectedReviewTask, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review task not found")
    ns = await session.get(Namespace, task.namespace_id)
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")
    try:
        resolved = await resolve_review_task(session, task, ns, payload.action)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return {
        "id": resolved.id,
        "status": resolved.status,
        "resolved_at": resolved.resolved_at.isoformat() if resolved.resolved_at else None,
    }


@router.get("/questions")
async def browse_questions(
    namespace: str = Query(default="math"),
    retention_status: str | None = Query(default=None),
    question_type: str | None = Query(default=None),
    source: str | None = Query(default=None),
    batch_id: int | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> dict[str, Any]:
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")

    stmt = select(Question).where(Question.namespace_id == ns.id)
    if retention_status and retention_status != "all":
        stmt = stmt.where(Question.retention_status == retention_status)
    if question_type:
        stmt = stmt.where(Question.question_type == question_type)
    if source:
        stmt = stmt.where(Question.source.ilike(f"%{source}%"))
    if batch_id is not None:
        stmt = stmt.where(Question.batch_id == batch_id)
    if q:
        stmt = stmt.where(Question.scoring_text.ilike(f"%{q}%"))

    total = await count_groups(session, stmt)
    rows = list(
        (
            await session.scalars(
                stmt.order_by(Question.id.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).all()
    )
    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [_serialize_question(r) for r in rows],
    }


@router.get("/questions/export")
async def export_questions(
    namespace: str = Query(default="math"),
    scope: str = Query(default="kept", pattern="^(kept|all)$"),
    fmt: str = Query(default="csv", alias="format", pattern="^(csv|jsonl)$"),
    session: AsyncSession = Depends(get_db_session),
    _principal: str = Depends(require_auth),
) -> StreamingResponse:
    ns = await get_namespace_by_code(session, namespace.strip().lower())
    if ns is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Namespace not found")

    stmt = select(Question).where(Question.namespace_id == ns.id).order_by(Question.id.asc())
    if scope == "kept":
        stmt = stmt.where(Question.retention_status == "kept")

    columns = [
        "id",
        "group_id",
        "external_id",
        "retention_status",
        "question_type",
        "difficulty",
        "source",
        "raw_text",
        "scoring_text",
        "answer",
        "analysis",
        "tags",
    ]

    async def _stream_rows() -> AsyncGenerator[str, None]:
        result = await session.stream_scalars(stmt.execution_options(yield_per=500))
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(columns)
            yield "\ufeff" + buf.getvalue()
            async for row in result:
                buf.seek(0)
                buf.truncate(0)
                writer.writerow(
                    [
                        row.id,
                        row.group_id,
                        row.external_id or "",
                        row.retention_status,
                        row.question_type or "",
                        row.difficulty or "",
                        row.source or "",
                        row.raw_text,
                        row.scoring_text,
                        row.answer or "",
                        row.analysis or "",
                        json.dumps(row.tags, ensure_ascii=False),
                    ]
                )
                yield buf.getvalue()
        else:
            async for row in result:
                yield json.dumps(_serialize_question(row), ensure_ascii=False) + "\n"

    media = "text/csv; charset=utf-8" if fmt == "csv" else "application/x-ndjson; charset=utf-8"
    filename = f"questions_{ns.code}_{scope}.{fmt}"
    return StreamingResponse(
        _stream_rows(),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
