"""Symmetric character n-gram BLEU and RapidFuzz sliding edit similarity."""

from __future__ import annotations

import math
from collections import Counter

from rapidfuzz.distance import Levenshtein

DEFAULT_BLEU_WEIGHTS: tuple[float, float, float, float] = (0.2, 0.2, 0.3, 0.3)
_SMOOTH_EPS = 0.1


def _ngrams_counter(text: str, n: int) -> Counter[str]:
    if len(text) < n:
        return Counter()
    return Counter(text[i : i + n] for i in range(len(text) - n + 1))


def symmetric_char_bleu(
    text_a: str,
    text_b: str,
    weights: tuple[float, float, float, float] = DEFAULT_BLEU_WEIGHTS,
) -> float:
    """Strictly symmetric character n-gram BLEU in [0.0, 1.0] (single-pass n-gram counts)."""
    len_a = len(text_a)
    len_b = len(text_b)
    if len_a == 0 or len_b == 0:
        return 0.0
    if text_a == text_b:
        return 1.0

    bp_ab = 1.0 if len_b >= len_a else math.exp(1.0 - (len_a / len_b))
    bp_ba = 1.0 if len_a >= len_b else math.exp(1.0 - (len_b / len_a))

    log_ab = 0.0
    log_ba = 0.0

    for n, weight in enumerate(weights, start=1):
        tot_a = len_a - n + 1
        tot_b = len_b - n + 1
        if tot_a <= 0 or tot_b <= 0:
            p_ab = _SMOOTH_EPS / max(1, len_b)
            p_ba = _SMOOTH_EPS / max(1, len_a)
        else:
            counts_a = _ngrams_counter(text_a, n)
            counts_b = _ngrams_counter(text_b, n)
            if len(counts_a) <= len(counts_b):
                overlap = sum(min(cnt, counts_b[g]) for g, cnt in counts_a.items())
            else:
                overlap = sum(min(cnt, counts_a[g]) for g, cnt in counts_b.items())
            num = overlap if overlap > 0 else _SMOOTH_EPS
            p_ab = num / tot_b
            p_ba = num / tot_a
        log_ab += weight * math.log(p_ab)
        log_ba += weight * math.log(p_ba)

    return 0.5 * (bp_ab * math.exp(log_ab) + bp_ba * math.exp(log_ba))


def symmetric_slide_edit_similarity(
    text_a: str,
    text_b: str,
    *,
    early_stop: float = 0.99,
    max_windows: int = 48,
) -> float:
    """Strictly symmetric sliding-window Levenshtein similarity via RapidFuzz."""
    if not text_a or not text_b:
        return 0.0
    if text_a == text_b:
        return 1.0

    # Canonical ordering guarantees strict symmetry even for equal-length strings
    if (len(text_a), text_a) <= (len(text_b), text_b):
        short, long = text_a, text_b
    else:
        short, long = text_b, text_a

    slen = len(short)
    llen = len(long)
    diff = llen - slen

    if diff == 0:
        dist = Levenshtein.distance(short, long)
        return max(0.0, 1.0 - dist / slen)

    base_step = 1 if diff <= 30 else 2
    step = max(base_step, math.ceil(diff / max(1, max_windows)))
    best = 0.0
    last_start = diff

    for start in range(0, last_start + 1, step):
        window = long[start : start + slen]
        cutoff = math.ceil((1.0 - best) * slen) if best > 0.0 else None
        dist = Levenshtein.distance(short, window, score_cutoff=cutoff)
        sim = 1.0 - dist / slen
        if sim > best:
            best = sim
            if best >= early_stop:
                return best

    if last_start % step != 0:
        window = long[last_start : last_start + slen]
        cutoff = math.ceil((1.0 - best) * slen) if best > 0.0 else None
        dist = Levenshtein.distance(short, window, score_cutoff=cutoff)
        sim = 1.0 - dist / slen
        if sim > best:
            best = sim

    return max(0.0, best)


def full_edit_similarity(text_a: str, text_b: str) -> float:
    """Normalized full-string Levenshtein similarity in [0.0, 1.0]."""
    if not text_a or not text_b:
        return 0.0
    if text_a == text_b:
        return 1.0
    max_len = max(len(text_a), len(text_b))
    return max(0.0, 1.0 - Levenshtein.distance(text_a, text_b) / max_len)
