"""Streaming parsers (CSV / JSONL / Excel) and auto column-mapping suggestions."""

from __future__ import annotations

import csv
import json
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


def _ensure_csv_field_limit() -> None:
    limit = sys.maxsize
    while True:
        try:
            csv.field_size_limit(limit)
            break
        except OverflowError:
            limit = int(limit / 10)


@dataclass(slots=True)
class ParsedBatchRow:
    row_index: int
    raw_text: str
    external_id: str | None = None
    source: str | None = None
    answer: str | None = None
    analysis: str | None = None
    question_type: str | None = None
    difficulty: str | None = None
    grade: str | None = None
    tags: list[str] | None = None


_COLUMN_CANDIDATES: dict[str, tuple[str, ...]] = {
    "raw_text": ("item_content", "raw_text", "stem", "content", "question", "题干", "题目"),
    "external_id": ("item_id", "external_id", "id", "qid", "题目id", "外部id"),
    "source": ("name", "source", "book", "paper", "来源", "书名", "试卷"),
    "answer": ("answer", "ans", "答案"),
    "analysis": ("hint", "analysis", "remark", "explanation", "解析", "提示"),
    "question_type": ("teach_item_type", "question_type", "type", "题型"),
    "difficulty": ("difficulty", "diff", "难度"),
    "grade": ("grade", "学段", "年级"),
}

_TAG_CANDIDATES = ("p2_name", "p3_name", "p4_name", "tags", "tag", "知识点")


def suggest_column_mapping(headers: list[str]) -> dict[str, Any]:
    """Auto-detect common column mappings, including Chinese column names."""
    lower_map = {h.strip().lower(): h for h in headers if h}
    mapping: dict[str, Any] = {}
    for field, candidates in _COLUMN_CANDIDATES.items():
        for cand in candidates:
            if cand in lower_map:
                mapping[field] = lower_map[cand]
                break
    tag_cols = [lower_map[c] for c in _TAG_CANDIDATES if c in lower_map]
    if tag_cols:
        mapping["tags_columns"] = tag_cols
    return mapping


def _iter_raw_dicts(path: Path) -> Iterator[dict[str, Any]]:
    _ensure_csv_field_limit()
    suffix = path.suffix.lower()

    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                yield {k: (v if v is not None else "") for k, v in row.items() if k is not None}
    elif suffix in (".jsonl", ".ndjson"):
        with path.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if isinstance(obj, dict):
                    yield obj
    elif suffix in (".xlsx", ".xlsm"):
        wb = load_workbook(filename=path, read_only=True, data_only=True)
        try:
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            header_row = next(rows_iter, None)
            if not header_row:
                return
            headers = [
                str(h).strip() if h is not None else f"col_{i}" for i, h in enumerate(header_row)
            ]
            for vals in rows_iter:
                yield {
                    headers[i]: ("" if vals[i] is None else str(vals[i]))
                    for i in range(min(len(headers), len(vals)))
                }
        finally:
            wb.close()
    else:
        raise ValueError(f"Unsupported file format: {suffix}. Expected .csv, .jsonl, or .xlsx")


def preview_file(path: Path, max_samples: int = 5) -> dict[str, Any]:
    headers: list[str] = []
    samples: list[dict[str, str]] = []
    for idx, row in enumerate(_iter_raw_dicts(path)):
        if idx == 0:
            headers = list(row.keys())
        if idx < max_samples:
            samples.append({k: str(v)[:200] for k, v in row.items()})
        else:
            break
    return {
        "headers": headers,
        "suggested_mapping": suggest_column_mapping(headers),
        "sample_rows": samples,
    }


def _clean_str(val: Any, max_len: int | None = None) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    return s[:max_len] if max_len else s


def iter_parsed_rows(path: Path, mapping: dict[str, Any]) -> Iterator[ParsedBatchRow]:
    """Stream-parse rows according to column mapping."""
    resolved_mapping = dict(mapping)
    for row_index, raw in enumerate(_iter_raw_dicts(path), start=1):
        if row_index == 1 and not resolved_mapping.get("raw_text"):
            resolved_mapping = {**suggest_column_mapping(list(raw.keys())), **resolved_mapping}

        text_col = resolved_mapping.get("raw_text")
        if not text_col or text_col not in raw:
            continue
        raw_text = str(raw.get(text_col) or "").strip()
        if not raw_text:
            continue

        tags: list[str] = []
        for tcol in resolved_mapping.get("tags_columns") or []:
            val = _clean_str(raw.get(tcol))
            if val:
                tags.append(val)

        yield ParsedBatchRow(
            row_index=row_index,
            raw_text=raw_text,
            external_id=_clean_str(raw.get(resolved_mapping.get("external_id", "")), 128),
            source=_clean_str(raw.get(resolved_mapping.get("source", "")), 255),
            answer=_clean_str(raw.get(resolved_mapping.get("answer", ""))),
            analysis=_clean_str(raw.get(resolved_mapping.get("analysis", ""))),
            question_type=_clean_str(raw.get(resolved_mapping.get("question_type", "")), 64),
            difficulty=_clean_str(raw.get(resolved_mapping.get("difficulty", "")), 64),
            grade=_clean_str(raw.get(resolved_mapping.get("grade", "")), 64),
            tags=tags,
        )
