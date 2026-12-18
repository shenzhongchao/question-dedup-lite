"""Local stdio MCP Server for Question Dedup Lite."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy import func, select

from app.config import get_settings
from app.db.config_resolver import get_namespace_by_code
from app.db.models import Namespace, Question
from app.db.seed import seed_defaults
from app.db.session import ensure_sqlite_schema, get_session_factory
from app.dedup.ingest import QuestionIngestInput
from app.dedup.ingest import ingest_question as run_ingest_question
from app.dedup.service import check_question_dedup
from app.indexing.client import ensure_local_index
from app.obsidian.vault import scan_obsidian_vault

logger = logging.getLogger(__name__)

mcp = FastMCP(
    name="question-dedup",
    instructions=(
        "Local question deduplication MCP server (Lite mode). "
        "Provides real-time duplicate checking, idempotent ingestion, namespace listing, "
        "and local Markdown/Obsidian folder deduplication."
    ),
)

_bootstrapped = False
_bootstrap_lock = asyncio.Lock()


def reset_mcp_bootstrap_state() -> None:
    """Reset lazy bootstrap flag (used by tests switching temp SQLite paths)."""
    global _bootstrapped
    _bootstrapped = False


async def _ensure_lite_ready() -> None:
    global _bootstrapped
    if _bootstrapped:
        return
    async with _bootstrap_lock:
        if _bootstrapped:
            return
        await ensure_sqlite_schema()
        factory = get_session_factory()
        async with factory() as session:
            await seed_defaults(session)
        await ensure_local_index()
        _bootstrapped = True


@mcp.tool()
async def check_question(
    raw_text: str,
    namespace: str = "math",
    include_variants: bool = True,
) -> dict[str, Any]:
    """Check whether a question duplicates existing questions in a namespace.

    Args:
        raw_text: Question stem text (plain text, Markdown, HTML, or LaTeX).
        namespace: Namespace code (built-ins: math, chinese, english).
        include_variants: Include guardrail-flagged near-similar candidates (default True).
    """
    await _ensure_lite_ready()
    factory = get_session_factory()
    async with factory() as session:
        ns = await get_namespace_by_code(session, namespace)
        if ns is None:
            return {"error": f"Namespace '{namespace}' not found"}

        res = await check_question_dedup(
            session,
            ns,
            raw_text,
            include_diff=False,
            include_tokens=False,
        )

    matches = [
        {
            "question_id": c.question_id,
            "group_id": c.group_id,
            "external_id": c.external_id,
            "source": c.source,
            "score": round(c.score_result.final_score, 4),
            "verdict": c.score_result.verdict.value,
            "raw_text_preview": c.raw_text[:200],
        }
        for c in res.candidates[:5]
    ]
    variants = (
        [
            {
                "question_id": v.question_id,
                "group_id": v.group_id,
                "external_id": v.external_id,
                "source": v.source,
                "raw_score": round(v.score_result.raw_score, 4),
                "guardrail_reasons": [g.detail for g in v.score_result.guardrails],
                "raw_text_preview": v.raw_text[:200],
            }
            for v in res.variants[:5]
        ]
        if include_variants
        else []
    )

    return {
        "namespace": namespace,
        "verdict": res.verdict.value,
        "max_score": round(res.max_score, 4),
        "matches": matches,
        "variants": variants,
        "latency_ms": res.latency_ms,
    }


@mcp.tool()
async def ingest_question(
    raw_text: str,
    namespace: str = "math",
    external_id: str | None = None,
    source: str | None = None,
    tags: list[str] | None = None,
    answer: str | None = None,
    analysis: str | None = None,
    on_duplicate: str = "attach",
) -> dict[str, Any]:
    """Ingest a question into the local dedup store and update the recall index.

    Args:
        raw_text: Question stem text (LaTeX / Markdown / HTML supported).
        namespace: Namespace code (e.g. math, chinese, english).
        external_id: Optional external unique ID for idempotent ingestion.
        source: Optional source label.
        tags: Optional list of tags.
        answer: Optional answer text.
        analysis: Optional analysis text.
        on_duplicate: Duplicate handling policy: 'attach' (default) or 'reject'.
    """
    await _ensure_lite_ready()
    factory = get_session_factory()
    async with factory() as session:
        ns = await get_namespace_by_code(session, namespace)
        if ns is None:
            return {"error": f"Namespace '{namespace}' not found"}

        res = await run_ingest_question(
            session,
            ns,
            QuestionIngestInput(
                raw_text=raw_text,
                external_id=external_id,
                source=source,
                tags=tags or [],
                answer=answer,
                analysis=analysis,
                on_duplicate=on_duplicate,
            ),
        )

    return {
        "action": res.action,
        "verdict": res.verdict.value,
        "max_score": round(res.max_score, 4),
        "question_id": res.question_id,
        "group_id": res.group_id,
        "matched_group_id": res.matched_group_id,
        "matched_question_id": res.matched_question_id,
        "latency_ms": res.latency_ms,
    }


@mcp.tool()
async def list_namespaces() -> dict[str, Any]:
    """List available namespaces and their active question counts."""
    await _ensure_lite_ready()
    factory = get_session_factory()
    async with factory() as session:
        rows = (await session.scalars(select(Namespace).order_by(Namespace.id.asc()))).all()
        counts_rows = (
            await session.execute(
                select(Question.namespace_id, func.count(Question.id))
                .where(Question.retention_status != "discarded")
                .group_by(Question.namespace_id)
            )
        ).all()
        count_map = {int(ns_id): int(cnt) for ns_id, cnt in counts_rows}

    return {
        "storage_mode": get_settings().storage_mode,
        "namespaces": [
            {
                "code": n.code,
                "name": n.name,
                "preset_type": n.preset_type,
                "question_count": count_map.get(n.id, 0),
            }
            for n in rows
        ],
    }


@mcp.tool()
async def scan_vault(
    vault_dir: str,
    namespace: str = "math",
    write_report: bool = True,
    write_frontmatter: bool = False,
) -> dict[str, Any]:
    """Scan a local Obsidian / Markdown question folder for duplicates and guardrail-flagged pairs.

    Args:
        vault_dir: Absolute path to the local Markdown / Obsidian directory.
        namespace: Namespace code (default: math).
        write_report: Generate a Markdown dedup report in the directory (default: True).
        write_frontmatter: Write dedup_group / duplicate_of / variants into YAML (default: False).
    """
    await _ensure_lite_ready()
    factory = get_session_factory()
    async with factory() as session:
        res = await scan_obsidian_vault(
            session,
            vault_dir,
            namespace_code=namespace,
            write_report=write_report,
            write_frontmatter=write_frontmatter,
        )
    return res.to_dict()


def run_mcp_stdio(*, data_dir: str | None = None) -> None:
    """Start the local MCP server over stdio (logging strictly to stderr)."""
    os.environ.setdefault("STORAGE_MODE", "lite")
    if data_dir:
        os.environ["DATA_DIR"] = str(Path(data_dir).expanduser().resolve())

    # MCP stdio requires stdout to remain pure JSON-RPC
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        force=True,
    )
    get_settings.cache_clear()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    run_mcp_stdio()
