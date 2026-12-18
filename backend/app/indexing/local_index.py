"""Pure-Python in-memory inverted recall index for SQLite."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.db.models import Namespace, Question

logger = logging.getLogger(__name__)

_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_ASCII_EXPR_RE = re.compile(r"[a-z0-9=+\-*/<>^_.]+")
_ASCII_ATOM_RE = re.compile(r"[a-z]+|[0-9]+|=[0-9a-z]+")
_MAX_QUERY_TOKENS = 128
_MAX_DOC_TOKENS = 256


def tokenize_local(text: str, *, mode: str = "max") -> list[str]:
    """Tokenize normalized recall_text for CJK + math formula recall.

    mode="max": emits overlapping CJK bigrams/trigrams + math expressions and atoms.
    mode="smart": emits coarser CJK bigrams + full ASCII/math expressions.
    """
    cleaned = text.strip().lower()
    if not cleaned:
        return []

    max_chars = get_settings().max_recall_chars
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]

    tokens: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        if tok and tok not in seen:
            seen.add(tok)
            tokens.append(tok)

    # 1. CJK runs -> overlapping 2-grams (and 3-grams in max mode)
    for match in _CJK_RUN_RE.finditer(cleaned):
        run = match.group(0)
        n = len(run)
        if n == 1:
            _add(run)
            continue
        for i in range(n - 1):
            _add(run[i : i + 2])
        if mode == "max" and n >= 3:
            for i in range(n - 2):
                _add(run[i : i + 3])

    # 2. ASCII / math formula runs -> full expression + sub-atoms (e.g. "4x2-mx-1=0" -> "4x", "=0")
    for match in _ASCII_EXPR_RE.finditer(cleaned):
        expr = match.group(0).strip(".")
        if not expr:
            continue
        _add(expr)
        if mode == "max" and len(expr) > 2:
            for atom in _ASCII_ATOM_RE.findall(expr):
                _add(atom)
            # Also add compact 2-char/3-char prefixes for coefficient+var pairs like "4x"
            for m in re.finditer(r"[0-9]+[a-z]+|[a-z]+[0-9]+", expr):
                _add(m.group(0))

    limit = _MAX_DOC_TOKENS if mode == "max" else _MAX_QUERY_TOKENS
    return tokens[:limit]


@dataclass(slots=True)
class _IndexedDoc:
    question_id: int
    group_id: int
    namespace: str
    question_type: str | None
    source: str | None
    tokens: tuple[str, ...]


class LocalRecallIndex:
    """Thread/async-safe single-process inverted index for representative questions."""

    def __init__(self) -> None:
        self._docs: dict[int, _IndexedDoc] = {}
        self._ns_postings: dict[str, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
        self._ns_doc_counts: Counter[str] = Counter()

    def upsert_doc(self, doc: dict[str, Any]) -> None:
        qid = int(doc["question_id"])
        self.delete_doc(qid)

        namespace = str(doc["namespace"])
        recall_text = str(doc.get("recall_text") or "")
        tokens = tuple(tokenize_local(recall_text, mode="max"))
        indexed = _IndexedDoc(
            question_id=qid,
            group_id=int(doc["group_id"]),
            namespace=namespace,
            question_type=doc.get("question_type"),
            source=doc.get("source"),
            tokens=tokens,
        )
        self._docs[qid] = indexed
        self._ns_doc_counts[namespace] += 1
        postings = self._ns_postings[namespace]
        for tok in tokens:
            postings[tok].add(qid)

    def delete_doc(self, question_id: int) -> None:
        existing = self._docs.pop(question_id, None)
        if existing is None:
            return
        self._ns_doc_counts[existing.namespace] = max(
            0, self._ns_doc_counts[existing.namespace] - 1
        )
        postings = self._ns_postings.get(existing.namespace)
        if postings is not None:
            for tok in existing.tokens:
                bucket = postings.get(tok)
                if bucket is not None:
                    bucket.discard(question_id)
                    if not bucket:
                        del postings[tok]

    def delete_namespace(self, namespace_code: str) -> None:
        to_remove = [qid for qid, d in self._docs.items() if d.namespace == namespace_code]
        for qid in to_remove:
            self._docs.pop(qid, None)
        self._ns_postings.pop(namespace_code, None)
        self._ns_doc_counts.pop(namespace_code, None)

    def clear(self) -> None:
        self._docs.clear()
        self._ns_postings.clear()
        self._ns_doc_counts.clear()

    def search(
        self,
        namespace_code: str,
        recall_text: str,
        *,
        size: int = 40,
        question_type: str | None = None,
        source: str | None = None,
    ) -> dict[int, float]:
        if not recall_text:
            return {}
        postings = self._ns_postings.get(namespace_code)
        total_docs = self._ns_doc_counts.get(namespace_code, 0)
        if not postings or total_docs == 0:
            return {}

        query_tokens = tokenize_local(recall_text, mode="max")[:_MAX_QUERY_TOKENS]
        if not query_tokens:
            return {}

        scores: dict[int, float] = defaultdict(float)
        matched_counts: Counter[int] = Counter()

        for tok in query_tokens:
            bucket = postings.get(tok)
            if not bucket:
                continue
            df = len(bucket)
            # Skip extreme high-frequency boilerplate tokens on large vaults
            if df > 2000 and df > total_docs * 0.6:
                continue
            idf = math.log((total_docs + 1.0) / (df + 1.0)) + 1.0
            for qid in bucket:
                scores[qid] += idf
                matched_counts[qid] += 1

        if not scores:
            return {}

        min_matches = max(1, int(math.floor(len(query_tokens) * 0.25)))
        ranked: list[tuple[int, float]] = []
        for qid, raw_score in scores.items():
            if matched_counts[qid] < min_matches:
                continue
            doc = self._docs.get(qid)
            if doc is None:
                continue
            if question_type and doc.question_type != question_type:
                continue
            if source and doc.source != source:
                continue
            # Light length normalization so overly long docs don't dominate
            norm_denom = math.sqrt(max(1, len(doc.tokens)))
            ranked.append((qid, round(raw_score / norm_denom * 4.0, 4)))

        ranked.sort(key=lambda pair: pair[1], reverse=True)
        return dict(ranked[:size])

    def stats(self) -> dict[str, Any]:
        return {
            "backend": "local_memory",
            "total_docs": len(self._docs),
            "namespaces": dict(self._ns_doc_counts),
            "unique_tokens": sum(len(p) for p in self._ns_postings.values()),
        }


_local_index: LocalRecallIndex = LocalRecallIndex()


def get_local_index() -> LocalRecallIndex:
    return _local_index


def reset_local_index() -> None:
    _local_index.clear()


async def bootstrap_local_index(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, Any]:
    """Load all active representative questions from SQLite into the in-memory index."""
    new_index = LocalRecallIndex()
    max_chars = get_settings().max_recall_chars
    loaded = 0

    async with session_factory() as session:
        ns_rows = (await session.scalars(select(Namespace))).all()
        ns_code_map = {n.id: n.code for n in ns_rows}

        last_id = 0
        chunk_size = 1000
        while True:
            rows = list(
                (
                    await session.scalars(
                        select(Question)
                        .where(
                            Question.id > last_id,
                            Question.is_representative.is_(True),
                            Question.retention_status != "discarded",
                        )
                        .order_by(Question.id.asc())
                        .limit(chunk_size)
                    )
                ).all()
            )
            if not rows:
                break
            for q in rows:
                ns_code = ns_code_map.get(q.namespace_id)
                if not ns_code:
                    continue
                recall_text = (
                    q.recall_text[:max_chars]
                    if max_chars > 0 and len(q.recall_text) > max_chars
                    else q.recall_text
                )
                new_index.upsert_doc(
                    {
                        "question_id": q.id,
                        "group_id": q.group_id,
                        "namespace": ns_code,
                        "recall_text": recall_text,
                        "question_type": q.question_type,
                        "source": q.source,
                    }
                )
                loaded += 1
            last_id = rows[-1].id

    global _local_index
    _local_index = new_index
    logger.info("Local recall index bootstrapped with %d representative docs.", loaded)
    return {"backend": "local_memory", "indexed_docs": loaded}
