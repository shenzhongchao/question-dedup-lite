"""Effective dedup configuration resolver (namespace override -> global -> preset)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import DedupConfig, Namespace
from app.db.presets import SUBJECT_PRESETS
from app.scoring import ScoringConfig


@dataclass(frozen=True, slots=True)
class EffectiveDedupConfig:
    confirmed_threshold: float
    suspected_threshold: float
    recall_top_k: int
    representative_limit: int
    enable_numeric_guardrail: bool
    enable_antonym_guardrail: bool
    length_ratio_penalty_weight: float

    def to_scoring_config(self) -> ScoringConfig:
        return ScoringConfig(
            confirmed_threshold=self.confirmed_threshold,
            suspected_threshold=self.suspected_threshold,
            enable_numeric_guardrail=self.enable_numeric_guardrail,
            enable_antonym_guardrail=self.enable_antonym_guardrail,
            length_ratio_penalty_weight=self.length_ratio_penalty_weight,
            max_scoring_chars=get_settings().max_scoring_chars,
        )


async def get_namespace_by_code(session: AsyncSession, code: str) -> Namespace | None:
    return await session.scalar(select(Namespace).where(Namespace.code == code))


async def resolve_effective_config(
    session: AsyncSession, namespace_id: int | None
) -> EffectiveDedupConfig:
    cfg: DedupConfig | None = None
    if namespace_id is not None:
        cfg = await session.scalar(
            select(DedupConfig).where(DedupConfig.namespace_id == namespace_id)
        )
    if cfg is None:
        cfg = await session.scalar(select(DedupConfig).where(DedupConfig.namespace_id.is_(None)))
    if cfg is None:
        p = SUBJECT_PRESETS["stem"]
        return EffectiveDedupConfig(
            confirmed_threshold=p.confirmed_threshold,
            suspected_threshold=p.suspected_threshold,
            recall_top_k=p.recall_top_k,
            representative_limit=p.representative_limit,
            enable_numeric_guardrail=p.enable_numeric_guardrail,
            enable_antonym_guardrail=p.enable_antonym_guardrail,
            length_ratio_penalty_weight=p.length_ratio_penalty_weight,
        )
    return EffectiveDedupConfig(
        confirmed_threshold=cfg.confirmed_threshold,
        suspected_threshold=cfg.suspected_threshold,
        recall_top_k=cfg.recall_top_k,
        representative_limit=cfg.representative_limit,
        enable_numeric_guardrail=cfg.enable_numeric_guardrail,
        enable_antonym_guardrail=cfg.enable_antonym_guardrail,
        length_ratio_penalty_weight=cfg.length_ratio_penalty_weight,
    )
