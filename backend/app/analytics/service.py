"""Analytics queries for namespace health overview, and top duplicates."""

from __future__ import annotations

from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Namespace, Question, QuestionGroup, SuspectedReviewTask


async def get_namespace_overview(session: AsyncSession, ns: Namespace) -> dict[str, Any]:
    # 1. Core counts
    q_counts = (
        await session.execute(
            select(
                func.count(Question.id).label("total"),
                func.sum(case((Question.retention_status == "kept", 1), else_=0)).label("kept"),
                func.sum(case((Question.retention_status == "pending", 1), else_=0)).label(
                    "pending"
                ),
                func.sum(case((Question.retention_status == "discarded", 1), else_=0)).label(
                    "discarded"
                ),
            ).where(Question.namespace_id == ns.id)
        )
    ).one()

    total_questions = int(q_counts.total or 0)
    kept_questions = int(q_counts.kept or 0)
    pending_questions = int(q_counts.pending or 0)
    discarded_questions = int(q_counts.discarded or 0)

    g_counts = (
        await session.execute(
            select(
                func.count(QuestionGroup.id).label("unique_groups"),
                func.sum(case((QuestionGroup.pending_count > 0, 1), else_=0)).label(
                    "pending_groups"
                ),
                func.sum(case((QuestionGroup.member_count >= 2, 1), else_=0)).label("multi_groups"),
            ).where(QuestionGroup.namespace_id == ns.id)
        )
    ).one()

    unique_groups = int(g_counts.unique_groups or 0)
    pending_groups = int(g_counts.pending_groups or 0)
    multi_groups = int(g_counts.multi_groups or 0)

    open_reviews = int(
        (
            await session.scalar(
                select(func.count(SuspectedReviewTask.id)).where(
                    SuspectedReviewTask.namespace_id == ns.id,
                    SuspectedReviewTask.status == "open",
                )
            )
        )
        or 0
    )

    duplicate_rate = (
        round((total_questions - unique_groups) / total_questions, 4)
        if total_questions > 0
        else 0.0
    )

    # 2. Top high-frequency duplicate groups (member_count >= 2)
    top_groups = list(
        (
            await session.scalars(
                select(QuestionGroup)
                .where(
                    QuestionGroup.namespace_id == ns.id,
                    QuestionGroup.member_count >= 2,
                )
                .order_by(QuestionGroup.member_count.desc(), QuestionGroup.updated_at.desc())
                .limit(10)
            )
        ).all()
    )

    anchor_ids = [g.anchor_question_id for g in top_groups if g.anchor_question_id is not None]
    anchors: dict[int, Question] = {}
    if anchor_ids:
        a_rows = (await session.scalars(select(Question).where(Question.id.in_(anchor_ids)))).all()
        anchors = {q.id: q for q in a_rows}

    top_group_ids = [g.id for g in top_groups]
    src_cnt_map: dict[int, int] = {}
    if top_group_ids:
        sc_rows = (
            await session.execute(
                select(
                    Question.group_id,
                    func.count(func.distinct(Question.source)).label("distinct_sources"),
                )
                .where(Question.group_id.in_(top_group_ids))
                .group_by(Question.group_id)
            )
        ).all()
        src_cnt_map = {int(r.group_id): int(r.distinct_sources or 0) for r in sc_rows}

    top_duplicate_groups = []
    for g in top_groups:
        anchor = anchors.get(g.anchor_question_id or -1)
        top_duplicate_groups.append(
            {
                "group_id": g.id,
                "member_count": g.member_count,
                "kept_count": g.kept_count,
                "pending_count": g.pending_count,
                "distinct_sources": src_cnt_map.get(g.id, 0),
                "anchor_raw_text": anchor.raw_text if anchor else "",
                "anchor_scoring_text": anchor.scoring_text if anchor else "",
                "anchor_source": anchor.source if anchor else None,
            }
        )

    return {
        "namespace": ns.code,
        "summary": {
            "total_questions": total_questions,
            "unique_groups": unique_groups,
            "kept_questions": kept_questions,
            "pending_questions": pending_questions,
            "discarded_questions": discarded_questions,
            "duplicate_rate": duplicate_rate,
            "pending_groups_count": pending_groups,
            "multi_member_groups_count": multi_groups,
            "open_review_tasks_count": open_reviews,
        },
        "top_duplicate_groups": top_duplicate_groups,
    }
