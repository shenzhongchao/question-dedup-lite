"""Safe Obsidian Markdown + YAML frontmatter parser and updater."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_CALLOUT_OR_SECTION_ANSWER_RE = re.compile(
    r"^\s*#{1,6}\s*(?:答案|参考答案|解析|错因|错因分析|笔记|反思|解答|思路|Answer|Solution)\b.*$",
    re.IGNORECASE,
)
_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*)$")
_MD_IMAGE_RE = re.compile(r"!?\[\[[^\]]+\]\]|!\[[^\]]*\]\([^)]+\)")


@dataclass(slots=True)
class ParsedMarkdownNote:
    file_path: Path
    relative_path: str
    note_title: str
    frontmatter: dict[str, Any] = field(default_factory=dict)
    raw_body: str = ""
    question_text: str = ""
    namespace: str | None = None
    tags: list[str] = field(default_factory=list)
    source: str | None = None
    question_type: str | None = None
    difficulty: str | None = None
    grade: str | None = None
    answer: str | None = None


def split_frontmatter(content: str) -> tuple[dict[str, Any], str]:
    """Split YAML frontmatter from Markdown body without losing body formatting."""
    if not content:
        return {}, ""
    match = _FRONTMATTER_RE.match(content)
    if not match:
        return {}, content
    raw_yaml = match.group(1)
    body = content[match.end() :]
    try:
        parsed = yaml.safe_load(raw_yaml)
        if not isinstance(parsed, dict):
            parsed = {}
    except yaml.YAMLError:
        parsed = {}
    return parsed, body


def _extract_question_stem(body: str) -> tuple[str, str | None]:
    """Extract the question stem before answer/analysis sections while preserving LaTeX."""
    lines = body.splitlines()
    stem_lines: list[str] = []
    answer_lines: list[str] = []
    in_answer = False

    for line in lines:
        if _CALLOUT_OR_SECTION_ANSWER_RE.match(line):
            in_answer = True
            continue
        if in_answer:
            answer_lines.append(line)
            continue
        # Skip standalone top-level title headings like "# 2026-03-12 数学错题"
        heading = _MD_HEADING_RE.match(line)
        if heading:
            heading_text = heading.group(1).strip()
            if heading_text in {"题目", "题干", "原题", "Question", "Problem"}:
                continue
            if not stem_lines:
                # Ignore first H1 note title if there is body content after it
                continue
        stem_lines.append(line)

    stem = "\n".join(stem_lines).strip()
    if not stem:
        # Fallback to full body if everything was under headings
        stem = body.strip()

    # Strip Obsidian embeds like ![[image.png]] so image filenames don't pollute similarity
    stem = _MD_IMAGE_RE.sub("", stem).strip()
    answer = "\n".join(answer_lines).strip() or None
    return stem, answer


def _normalize_tags(raw_tags: Any) -> list[str]:
    if raw_tags is None:
        return []
    if isinstance(raw_tags, str):
        return [t.strip().lstrip("#") for t in re.split(r"[,，\s]+", raw_tags) if t.strip()]
    if isinstance(raw_tags, list):
        return [str(t).strip().lstrip("#") for t in raw_tags if str(t).strip()]
    return []


def parse_markdown_note(file_path: Path, vault_root: Path) -> ParsedMarkdownNote:
    """Parse an Obsidian Markdown note into question stem and metadata."""
    content = file_path.read_text(encoding="utf-8-sig")
    fm, body = split_frontmatter(content)
    rel_path = file_path.relative_to(vault_root).as_posix()
    note_title = file_path.stem

    stem, answer_from_body = _extract_question_stem(body)

    ns = fm.get("namespace") or fm.get("subject") or fm.get("学科")
    namespace = str(ns).strip() if ns else None

    source = fm.get("source") or fm.get("来源")
    question_type = fm.get("question_type") or fm.get("type") or fm.get("题型")
    difficulty = fm.get("difficulty") or fm.get("难度")
    grade = fm.get("grade") or fm.get("年级")
    answer = fm.get("answer") or fm.get("答案") or answer_from_body

    return ParsedMarkdownNote(
        file_path=file_path,
        relative_path=rel_path,
        note_title=note_title,
        frontmatter=fm,
        raw_body=body,
        question_text=stem,
        namespace=namespace,
        tags=_normalize_tags(fm.get("tags")),
        source=str(source).strip() if source else f"obsidian:{rel_path}",
        question_type=str(question_type).strip() if question_type else None,
        difficulty=str(difficulty).strip() if difficulty else None,
        grade=str(grade).strip() if grade else None,
        answer=str(answer).strip() if answer else None,
    )


def update_note_frontmatter(file_path: Path, updates: dict[str, Any]) -> None:
    """Safely merge fields into a Markdown note's YAML frontmatter without altering its body."""
    content = file_path.read_text(encoding="utf-8-sig")
    fm, body = split_frontmatter(content)
    merged = dict(fm)
    for key, value in updates.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value

    yaml_text = yaml.safe_dump(
        merged,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()

    clean_body = body.lstrip("\r\n")
    new_content = f"---\n{yaml_text}\n---\n\n{clean_body}"
    file_path.write_text(new_content, encoding="utf-8")
