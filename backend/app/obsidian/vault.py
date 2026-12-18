"""Obsidian Vault scanner: dedup + variant discovery + wikilink report + frontmatter sync."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.config_resolver import get_namespace_by_code
from app.db.models import Question
from app.dedup.ingest import QuestionIngestInput, ingest_question
from app.dedup.service import check_question_dedup
from app.obsidian.markdown import ParsedMarkdownNote, parse_markdown_note, update_note_frontmatter
from app.scoring import DedupVerdict

DEFAULT_EXCLUDE_DIRS = {
    ".obsidian",
    ".trash",
    ".git",
    ".qdedup",
    "node_modules",
    "templates",
    "Templates",
}

DEFAULT_REPORT_FILENAME = "题库查重报告.md"


@dataclass(slots=True)
class VaultDuplicateHit:
    note_title: str
    relative_path: str
    matched_title: str
    matched_path: str | None
    score: float
    group_id: int
    verdict: str


@dataclass(slots=True)
class VaultVariantHit:
    note_title: str
    relative_path: str
    variant_title: str
    variant_path: str | None
    score: float
    group_id: int
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class VaultScanResult:
    vault_dir: str
    namespace: str
    scanned_files: int
    skipped_files: int
    unique_count: int
    duplicate_count: int
    suspected_count: int
    variant_pairs_count: int
    idempotent_count: int
    duplicates: list[VaultDuplicateHit] = field(default_factory=list)
    variants: list[VaultVariantHit] = field(default_factory=list)
    report_path: str | None = None
    frontmatter_updated_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "vault_dir": self.vault_dir,
            "namespace": self.namespace,
            "scanned_files": self.scanned_files,
            "skipped_files": self.skipped_files,
            "unique_count": self.unique_count,
            "duplicate_count": self.duplicate_count,
            "suspected_count": self.suspected_count,
            "variant_pairs_count": self.variant_pairs_count,
            "idempotent_count": self.idempotent_count,
            "report_path": self.report_path,
            "frontmatter_updated_count": self.frontmatter_updated_count,
            "duplicates": [
                {
                    "note": d.note_title,
                    "path": d.relative_path,
                    "matched_note": d.matched_title,
                    "matched_path": d.matched_path,
                    "score": d.score,
                    "group_id": d.group_id,
                    "verdict": d.verdict,
                }
                for d in self.duplicates
            ],
            "variants": [
                {
                    "note": v.note_title,
                    "path": v.relative_path,
                    "variant_note": v.variant_title,
                    "variant_path": v.variant_path,
                    "score": v.score,
                    "group_id": v.group_id,
                    "reasons": v.reasons,
                }
                for v in self.variants
            ],
        }


def _collect_markdown_files(
    vault_root: Path,
    *,
    report_filename: str,
    exclude_dirs: set[str],
) -> list[Path]:
    files: list[Path] = []
    for path in sorted(vault_root.rglob("*.md")):
        if not path.is_file():
            continue
        if path.name == report_filename:
            continue
        rel_parts = path.relative_to(vault_root).parts
        if any(part in exclude_dirs or part.startswith(".") for part in rel_parts[:-1]):
            continue
        files.append(path)
    return files


def _title_from_external_id(external_id: str | None, fallback_id: int) -> str:
    if not external_id:
        return f"题目#{fallback_id}"
    return Path(external_id).stem


def _render_obsidian_report(result: VaultScanResult) -> str:
    now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = [
        "---",
        "generated_by: question-dedup-lite",
        f"namespace: {result.namespace}",
        f"scanned_at: {now_str}",
        f"scanned_files: {result.scanned_files}",
        f"duplicate_count: {result.duplicate_count}",
        f"variant_pairs_count: {result.variant_pairs_count}",
        "---",
        "",
        "# 题库查重报告",
        "",
        f"> 扫描目录：`{result.vault_dir}` | 学科组：`{result.namespace}` | 扫描时间：{now_str}",
        "",
        "## 概览",
        "",
        (
            f"- 有效扫描笔记：**{result.scanned_files}** 篇"
            f"（跳过空笔记/非题干：**{result.skipped_files}** 篇）"
        ),
        (
            f"- 独立新题：**{result.unique_count}** 篇"
            f"（已入库幂等跳过：**{result.idempotent_count}** 篇）"
        ),
        f"- 发现重复/疑似重复：**{result.duplicate_count + result.suspected_count}** 篇",
        f"- 护栏拦截相似变式：**{result.variant_pairs_count}** 组",
        "",
    ]

    lines.append("## 重复与疑似重复题")
    lines.append("")
    if not result.duplicates:
        lines.append("未发现重复题目。")
    else:
        lines.append("| 当前笔记 | 命中原题 | 相似度 | 判定 | 题组 |")
        lines.append("| :--- | :--- | :---: | :---: | :---: |")
        for d in result.duplicates:
            is_confirmed = d.verdict == DedupVerdict.CONFIRMED_DUPLICATE.value
            label = "确认重复" if is_confirmed else "疑似重复"
            lines.append(
                f"| [[{d.note_title}]] | [[{d.matched_title}]] | "
                f"{d.score * 100:.1f}% | {label} | `G-{d.group_id}` |"
            )
    lines.append("")

    lines.append("## 护栏拦截的相似变式")
    lines.append("")
    if not result.variants:
        lines.append("未发现变式题关联。")
    else:
        lines.append("| 当前笔记 | 关联变式题 | 文本相似度 | 护栏识别差异 |")
        lines.append("| :--- | :--- | :---: | :--- |")
        for v in result.variants:
            reason_str = "、".join(v.reasons) if v.reasons else "相似变式"
            lines.append(
                f"| [[{v.note_title}]] | [[{v.variant_title}]] | "
                f"{v.score * 100:.1f}% | {reason_str} |"
            )
    lines.append("")
    return "\n".join(lines)


async def scan_obsidian_vault(
    session: AsyncSession,
    vault_dir: str | Path,
    *,
    namespace_code: str = "math",
    write_report: bool = True,
    report_filename: str = DEFAULT_REPORT_FILENAME,
    write_frontmatter: bool = False,
    exclude_dirs: set[str] | None = None,
) -> VaultScanResult:
    """Scan an Obsidian vault folder, dedup & discover variants, and optionally write reports."""
    vault_root = Path(vault_dir).expanduser().resolve()
    if not vault_root.is_dir():
        raise FileNotFoundError(f"Obsidian vault directory not found: {vault_root}")

    ns = await get_namespace_by_code(session, namespace_code)
    if ns is None:
        raise ValueError(f"Namespace '{namespace_code}' does not exist")

    effective_excludes = set(DEFAULT_EXCLUDE_DIRS)
    if exclude_dirs:
        effective_excludes.update(exclude_dirs)

    md_files = _collect_markdown_files(
        vault_root,
        report_filename=report_filename,
        exclude_dirs=effective_excludes,
    )

    result = VaultScanResult(
        vault_dir=str(vault_root),
        namespace=namespace_code,
        scanned_files=0,
        skipped_files=0,
        unique_count=0,
        duplicate_count=0,
        suspected_count=0,
        variant_pairs_count=0,
        idempotent_count=0,
    )

    parsed_notes: list[ParsedMarkdownNote] = []
    for file_path in md_files:
        note = parse_markdown_note(file_path, vault_root)
        if not note.question_text or len(note.question_text.strip()) < 4:
            result.skipped_files += 1
            continue
        parsed_notes.append(note)

    # Track per-note frontmatter updates if write_frontmatter=True
    fm_updates: dict[Path, dict[str, Any]] = {}

    for note in parsed_notes:
        result.scanned_files += 1
        # Check variants before ingesting so we capture guardrail-triggered variant links
        pre_check = await check_question_dedup(
            session,
            ns,
            note.question_text,
            include_diff=False,
            include_tokens=False,
        )

        ingest_res = await ingest_question(
            session,
            ns,
            QuestionIngestInput(
                raw_text=note.question_text,
                external_id=note.relative_path,
                question_type=note.question_type,
                difficulty=note.difficulty,
                grade=note.grade,
                tags=note.tags,
                answer=note.answer,
                source=note.source,
                extra={"obsidian_title": note.note_title, "obsidian_path": note.relative_path},
                on_duplicate="attach",
            ),
        )

        note_fm: dict[str, Any] = {"dedup_group": f"G-{ingest_res.group_id}"}

        if ingest_res.action == "idempotent_hit":
            result.idempotent_count += 1
            # Still report variants against other notes
            note_fm["dedup_status"] = "indexed"
        elif ingest_res.action == "attached_to_group":
            result.duplicate_count += 1
            matched_q = (
                await session.get(Question, ingest_res.matched_question_id)
                if ingest_res.matched_question_id
                else None
            )
            matched_ext = matched_q.external_id if matched_q else None
            matched_title = _title_from_external_id(
                matched_ext, ingest_res.matched_question_id or 0
            )
            result.duplicates.append(
                VaultDuplicateHit(
                    note_title=note.note_title,
                    relative_path=note.relative_path,
                    matched_title=matched_title,
                    matched_path=matched_ext,
                    score=round(ingest_res.max_score, 4),
                    group_id=ingest_res.group_id,
                    verdict=DedupVerdict.CONFIRMED_DUPLICATE.value,
                )
            )
            note_fm["dedup_status"] = "duplicate"
            note_fm["duplicate_of"] = f"[[{matched_title}]]"
        elif ingest_res.action == "created_suspected_group":
            result.suspected_count += 1
            matched_q = (
                await session.get(Question, ingest_res.matched_question_id)
                if ingest_res.matched_question_id
                else None
            )
            matched_ext = matched_q.external_id if matched_q else None
            matched_title = _title_from_external_id(
                matched_ext, ingest_res.matched_question_id or 0
            )
            result.duplicates.append(
                VaultDuplicateHit(
                    note_title=note.note_title,
                    relative_path=note.relative_path,
                    matched_title=matched_title,
                    matched_path=matched_ext,
                    score=round(ingest_res.max_score, 4),
                    group_id=ingest_res.matched_group_id or ingest_res.group_id,
                    verdict=DedupVerdict.SUSPECTED_DUPLICATE.value,
                )
            )
            note_fm["dedup_status"] = "suspected_duplicate"
            note_fm["duplicate_of"] = f"[[{matched_title}]]"
        else:
            result.unique_count += 1
            note_fm["dedup_status"] = "unique"

        # Collect variant links (skip self if idempotent re-scan)
        variant_wikilinks: list[str] = []
        for v in pre_check.variants:
            if v.external_id == note.relative_path:
                continue
            v_title = _title_from_external_id(v.external_id, v.question_id)
            reasons = [g.detail for g in v.score_result.guardrails]
            result.variants.append(
                VaultVariantHit(
                    note_title=note.note_title,
                    relative_path=note.relative_path,
                    variant_title=v_title,
                    variant_path=v.external_id,
                    score=round(v.score_result.raw_score, 4),
                    group_id=v.group_id,
                    reasons=reasons,
                )
            )
            link = f"[[{v_title}]]"
            if link not in variant_wikilinks:
                variant_wikilinks.append(link)

        if variant_wikilinks:
            note_fm["variants"] = variant_wikilinks

        if write_frontmatter:
            fm_updates[note.file_path] = note_fm

    result.variant_pairs_count = len(result.variants)

    if write_frontmatter:
        for file_path, updates in fm_updates.items():
            update_note_frontmatter(file_path, updates)
            result.frontmatter_updated_count += 1

    if write_report:
        report_file = vault_root / report_filename
        report_file.write_text(_render_obsidian_report(result), encoding="utf-8")
        result.report_path = str(report_file)

    # Refresh counts for deterministic output
    _ = select(Question.id)  # keep import clean if needed later
    return result
