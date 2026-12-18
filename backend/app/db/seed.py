"""Idempotent bootstrap seeding for default namespaces and dedup configs."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DedupConfig, Namespace
from app.db.presets import DEFAULT_NAMESPACES, SUBJECT_PRESETS


async def seed_defaults(session: AsyncSession) -> None:
    """Ensure global default config and built-in subject namespaces exist."""
    # 1. Global default config (namespace_id IS NULL)
    global_cfg = await session.scalar(select(DedupConfig).where(DedupConfig.namespace_id.is_(None)))
    if global_cfg is None:
        stem = SUBJECT_PRESETS["stem"]
        session.add(
            DedupConfig(
                namespace_id=None,
                confirmed_threshold=stem.confirmed_threshold,
                suspected_threshold=stem.suspected_threshold,
                recall_top_k=stem.recall_top_k,
                representative_limit=stem.representative_limit,
                enable_numeric_guardrail=stem.enable_numeric_guardrail,
                enable_antonym_guardrail=stem.enable_antonym_guardrail,
                length_ratio_penalty_weight=stem.length_ratio_penalty_weight,
            )
        )

    # 2. Default namespaces (only seed if namespaces table is completely empty,
    #    so users can freely delete/rename namespaces later without them resurrecting).
    existing_ns_count = await session.scalar(select(Namespace.id).limit(1))
    if existing_ns_count is None:
        for spec in DEFAULT_NAMESPACES:
            ns = Namespace(
                code=spec["code"],
                name=spec["name"],
                preset_type=spec["preset_type"],
                description=spec["description"],
            )
            session.add(ns)
            await session.flush()

            preset = SUBJECT_PRESETS[spec["preset_type"]]
            session.add(
                DedupConfig(
                    namespace_id=ns.id,
                    confirmed_threshold=preset.confirmed_threshold,
                    suspected_threshold=preset.suspected_threshold,
                    recall_top_k=preset.recall_top_k,
                    representative_limit=preset.representative_limit,
                    enable_numeric_guardrail=preset.enable_numeric_guardrail,
                    enable_antonym_guardrail=preset.enable_antonym_guardrail,
                    length_ratio_penalty_weight=preset.length_ratio_penalty_weight,
                )
            )

    await session.commit()
