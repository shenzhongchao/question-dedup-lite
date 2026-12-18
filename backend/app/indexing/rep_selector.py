"""Pure representative-pool selection algorithm."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from rapidfuzz.distance import Levenshtein


@dataclass(frozen=True, slots=True)
class RepCandidate:
    id: int
    retention_status: str
    recall_text: str


def _pick_diverse(
    pool: list[RepCandidate],
    already_selected: list[RepCandidate],
    slots: int,
) -> list[RepCandidate]:
    """Greedy furthest-first selection maximizing recall_text diversity."""
    if slots <= 0 or not pool:
        return []
    if len(pool) <= slots:
        return list(pool)

    chosen: list[RepCandidate] = []
    remaining = list(pool)
    reference = list(already_selected)

    if not reference:
        first = remaining.pop(0)
        chosen.append(first)
        reference.append(first)
        slots -= 1

    min_dists = [
        min(
            Levenshtein.normalized_distance(cand.recall_text, ref.recall_text)
            for ref in reference
        )
        for cand in remaining
    ]

    while slots > 0 and remaining:
        best_idx = max(range(len(remaining)), key=lambda idx: (min_dists[idx], -remaining[idx].id))
        picked = remaining.pop(best_idx)
        min_dists.pop(best_idx)
        chosen.append(picked)
        slots -= 1

        if slots > 0 and remaining:
            for i, cand in enumerate(remaining):
                d = Levenshtein.normalized_distance(cand.recall_text, picked.recall_text)
                if d < min_dists[i]:
                    min_dists[i] = d

    return chosen


def select_representatives(
    members: Sequence[RepCandidate],
    anchor_question_id: int | None,
    limit: int = 10,
) -> list[int]:
    """Select up to `limit` representative question IDs for a group."""
    if limit <= 0:
        return []

    eligible = [m for m in members if m.retention_status != "discarded"]
    if not eligible:
        return []

    kept = sorted((m for m in eligible if m.retention_status == "kept"), key=lambda m: m.id)
    pending = sorted((m for m in eligible if m.retention_status == "pending"), key=lambda m: m.id)

    selected: list[RepCandidate] = []

    def _pop_anchor(bucket: list[RepCandidate]) -> RepCandidate | None:
        if anchor_question_id is None:
            return None
        for idx, m in enumerate(bucket):
            if m.id == anchor_question_id:
                return bucket.pop(idx)
        return None

    anchor_kept = _pop_anchor(kept)
    if anchor_kept is not None:
        selected.append(anchor_kept)

    if len(selected) < limit and kept:
        selected.extend(_pick_diverse(kept, selected, limit - len(selected)))

    if len(selected) < limit:
        anchor_pending = _pop_anchor(pending)
        if anchor_pending is not None:
            selected.append(anchor_pending)

    if len(selected) < limit and pending:
        selected.extend(_pick_diverse(pending, selected, limit - len(selected)))

    return [m.id for m in selected[:limit]]
