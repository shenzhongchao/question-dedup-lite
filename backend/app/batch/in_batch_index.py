"""Streaming pure-CPU in-batch exact + near-duplicate clustering index."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from app.normalization import NormalizedQuestion
from app.scoring import DedupVerdict, ScoringConfig, score_pair

MAX_SHINGLES_PER_DOC = 20
MAX_POSTING_LIST = 200
MAX_CANDIDATES = 5


@dataclass(frozen=True, slots=True)
class InBatchMatch:
    cluster_id: int
    is_duplicate: bool
    match_type: str  # "new" | "exact" | "near"
    score: float
    first_row_index: int


@dataclass(frozen=True, slots=True)
class _ClusterRep:
    cluster_id: int
    row_index: int
    scoring_text: str


def _extract_shingles(scoring_text: str) -> list[str]:
    compact = scoring_text.replace(" ", "")[:1500]
    n_chars = len(compact)
    if n_chars == 0:
        return []
    k = 4 if n_chars >= 12 else (3 if n_chars >= 6 else 2)
    if n_chars <= k:
        return [compact]
    total_windows = n_chars - k + 1
    if total_windows <= MAX_SHINGLES_PER_DOC:
        return list(dict.fromkeys(compact[i : i + k] for i in range(total_windows)))

    step = (total_windows - 1) / (MAX_SHINGLES_PER_DOC - 1)
    shingles: list[str] = []
    seen: set[str] = set()
    for idx in range(MAX_SHINGLES_PER_DOC):
        pos = int(round(idx * step))
        s = compact[pos : pos + k]
        if s not in seen:
            seen.add(s)
            shingles.append(s)
    return shingles


class InBatchNearDupIndex:
    """Bounded-memory streaming index detecting exact and near duplicates within one batch."""

    def __init__(self) -> None:
        self._next_cluster_id = 1
        self._hash_to_cluster: dict[str, int] = {}
        self._clusters: dict[int, _ClusterRep] = {}
        self._shingle_index: dict[str, list[int]] = {}

    def add_or_match(
        self,
        norm: NormalizedQuestion,
        row_index: int,
        scoring_cfg: ScoringConfig,
    ) -> InBatchMatch:
        if not norm.recall_text:
            cid = self._next_cluster_id
            self._next_cluster_id += 1
            return InBatchMatch(
                cluster_id=cid,
                is_duplicate=False,
                match_type="new",
                score=0.0,
                first_row_index=row_index,
            )

        # 1. Exact recall_hash hit (O(1))
        existing_cid = self._hash_to_cluster.get(norm.recall_hash)
        if existing_cid is not None:
            rep = self._clusters[existing_cid]
            return InBatchMatch(
                cluster_id=existing_cid,
                is_duplicate=True,
                match_type="exact",
                score=1.0,
                first_row_index=rep.row_index,
            )

        # 2. Near-duplicate shingle recall + full score_pair (respects variant guardrails)
        shingles = _extract_shingles(norm.scoring_text)
        cand_hits: Counter[int] = Counter()
        for sh in shingles:
            postings = self._shingle_index.get(sh)
            if postings and len(postings) <= MAX_POSTING_LIST:
                for cid in postings:
                    cand_hits[cid] += 1

        min_hits = 1 if len(shingles) <= 3 else 2
        top_cids = [
            cid for cid, cnt in cand_hits.most_common(MAX_CANDIDATES) if cnt >= min_hits
        ]

        best_cid: int | None = None
        best_score = 0.0
        for cid in top_cids:
            rep = self._clusters[cid]
            sr = score_pair(
                norm.scoring_text,
                rep.scoring_text,
                scoring_cfg,
                already_normalized=True,
            )
            if sr.verdict == DedupVerdict.CONFIRMED_DUPLICATE and sr.final_score > best_score:
                best_cid = cid
                best_score = sr.final_score

        if best_cid is not None:
            rep = self._clusters[best_cid]
            self._hash_to_cluster[norm.recall_hash] = best_cid
            return InBatchMatch(
                cluster_id=best_cid,
                is_duplicate=True,
                match_type="near",
                score=best_score,
                first_row_index=rep.row_index,
            )

        # 3. Register new unique cluster in this batch
        cid = self._next_cluster_id
        self._next_cluster_id += 1
        self._hash_to_cluster[norm.recall_hash] = cid
        self._clusters[cid] = _ClusterRep(
            cluster_id=cid,
            row_index=row_index,
            scoring_text=norm.scoring_text,
        )
        for sh in shingles:
            postings = self._shingle_index.get(sh)
            if postings is None:
                self._shingle_index[sh] = [cid]
            elif len(postings) <= MAX_POSTING_LIST:
                postings.append(cid)

        return InBatchMatch(
            cluster_id=cid,
            is_duplicate=False,
            match_type="new",
            score=0.0,
            first_row_index=row_index,
        )
