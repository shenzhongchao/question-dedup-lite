"""Database ORM models (SQLite authority store)."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

BigIntType = Integer
JsonType = JSON


class Namespace(Base):
    __tablename__ = "namespaces"

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    preset_type: Mapped[str] = mapped_column(String(32), nullable=False, default="stem")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class QuestionGroup(Base):
    __tablename__ = "question_groups"
    __table_args__ = (
        Index("ix_question_groups_ns_members", "namespace_id", "member_count"),
        Index("ix_question_groups_ns_pending", "namespace_id", "pending_count"),
        Index("ix_question_groups_ns_updated", "namespace_id", "updated_at"),
    )

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    namespace_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    anchor_question_id: Mapped[int | None] = mapped_column(BigIntType, nullable=True)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kept_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BatchJob(Base):
    __tablename__ = "batch_jobs"
    __table_args__ = (Index("ix_batch_jobs_ns_created", "namespace_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    namespace_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    column_mapping: Mapped[dict[str, Any]] = mapped_column(
        JsonType, nullable=False, default=dict, server_default=text("'{}'")
    )
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[dict[str, Any]] = mapped_column(
        JsonType, nullable=False, default=dict, server_default=text("'{}'")
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        Index("ix_questions_ns_recall_hash", "namespace_id", "recall_hash"),
        Index("ix_questions_ns_external_id", "namespace_id", "external_id"),
        Index("ix_questions_ns_source", "namespace_id", "source"),
        Index("ix_questions_ns_retention", "namespace_id", "retention_status"),
        Index("ix_questions_group_rep", "group_id", "is_es_representative"),
        Index("ix_questions_batch_id", "batch_id"),
    )

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    namespace_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    group_id: Mapped[int] = mapped_column(
        BigIntType,
        ForeignKey("question_groups.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    recall_text: Mapped[str] = mapped_column(Text, nullable=False)
    scoring_text: Mapped[str] = mapped_column(Text, nullable=False)
    recall_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    norm_version: Mapped[str] = mapped_column(String(32), nullable=False, default="v1")
    retention_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # Preserve the on-disk column names of pre-split SQLite databases.
    is_representative: Mapped[bool] = mapped_column(
        "is_es_representative", Boolean, nullable=False, default=False
    )
    question_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    difficulty: Mapped[str | None] = mapped_column(String(64), nullable=True)
    grade: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tags: Mapped[list[Any]] = mapped_column(
        JsonType, nullable=False, default=list, server_default=text("'[]'")
    )
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    extra: Mapped[dict[str, Any]] = mapped_column(
        JsonType, nullable=False, default=dict, server_default=text("'{}'")
    )
    batch_id: Mapped[int | None] = mapped_column(
        BigIntType, ForeignKey("batch_jobs.id", ondelete="SET NULL"), nullable=True
    )
    index_status: Mapped[str] = mapped_column(
        "es_sync_status", String(16), nullable=False, default="synced"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SuspectedReviewTask(Base):
    __tablename__ = "suspected_review_tasks"
    __table_args__ = (
        Index("ix_suspected_review_ns_status", "namespace_id", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    namespace_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_question_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    source_group_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("question_groups.id", ondelete="CASCADE"), nullable=False
    )
    target_group_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("question_groups.id", ondelete="CASCADE"), nullable=False
    )
    target_question_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    score: Mapped[float] = mapped_column(Float, nullable=False)
    guardrail_reasons: Mapped[list[Any]] = mapped_column(
        JsonType, nullable=False, default=list, server_default=text("'[]'")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BatchJobItem(Base):
    __tablename__ = "batch_job_items"
    __table_args__ = (
        Index("ix_batch_job_items_job_row", "job_id", "row_index"),
        Index("ix_batch_job_items_job_verdict", "job_id", "verdict"),
    )

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(
        BigIntType, ForeignKey("batch_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    row_index: Mapped[int] = mapped_column(Integer, nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    matched_question_id: Mapped[int | None] = mapped_column(BigIntType, nullable=True)
    matched_group_id: Mapped[int | None] = mapped_column(BigIntType, nullable=True)
    matched_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    in_batch_cluster_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    guardrail_reasons: Mapped[list[Any]] = mapped_column(
        JsonType, nullable=False, default=list, server_default=text("'[]'")
    )
    ingested_question_id: Mapped[int | None] = mapped_column(BigIntType, nullable=True)
    extra: Mapped[dict[str, Any]] = mapped_column(
        JsonType, nullable=False, default=dict, server_default=text("'{}'")
    )


class DedupConfig(Base):
    __tablename__ = "dedup_configs"

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    namespace_id: Mapped[int | None] = mapped_column(
        BigIntType, ForeignKey("namespaces.id", ondelete="CASCADE"), nullable=True, unique=True
    )
    confirmed_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.88)
    suspected_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.68)
    recall_top_k: Mapped[int] = mapped_column("es_top_k", Integer, nullable=False, default=20)
    representative_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    enable_numeric_guardrail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enable_antonym_guardrail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    length_ratio_penalty_weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(BigIntType, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
