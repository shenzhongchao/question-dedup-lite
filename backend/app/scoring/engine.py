"""Pairwise reranking engine combining symmetric BLEU, RapidFuzz, and variant guardrails."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.normalization import normalize_question
from app.scoring.guardrails import (
    GuardrailTrigger,
    check_antonym_guardrail,
    check_numeric_guardrail,
)
from app.scoring.metrics import (
    full_edit_similarity,
    symmetric_char_bleu,
    symmetric_slide_edit_similarity,
)


class DedupVerdict(StrEnum):
    CONFIRMED_DUPLICATE = "confirmed_duplicate"
    SUSPECTED_DUPLICATE = "suspected_duplicate"
    UNIQUE = "unique"


@dataclass(frozen=True, slots=True)
class ScoringConfig:
    confirmed_threshold: float = 0.88
    suspected_threshold: float = 0.68
    enable_numeric_guardrail: bool = True
    enable_antonym_guardrail: bool = True
    length_ratio_penalty_weight: float = 1.0
    max_scoring_chars: int = 1500


@dataclass(frozen=True, slots=True)
class PairScoreResult:
    final_score: float
    raw_score: float
    bleu_score: float
    slide_edit_score: float
    length_ratio: float
    verdict: DedupVerdict
    is_variant: bool
    guardrails: list[GuardrailTrigger]


def _compact_for_metric(scoring_text: str) -> str:
    return scoring_text.replace(" ", "")


def score_pair(
    text_a: str,
    text_b: str,
    config: ScoringConfig | None = None,
    *,
    already_normalized: bool = False,
) -> PairScoreResult:
    """Score two questions symmetrically and classify into a 3-tier DedupVerdict."""
    cfg = config or ScoringConfig()

    if already_normalized:
        scoring_a = text_a.strip()
        scoring_b = text_b.strip()
    else:
        scoring_a = normalize_question(text_a).scoring_text
        scoring_b = normalize_question(text_b).scoring_text

    compact_a = _compact_for_metric(scoring_a)
    compact_b = _compact_for_metric(scoring_b)

    if not compact_a or not compact_b:
        return PairScoreResult(
            final_score=0.0,
            raw_score=0.0,
            bleu_score=0.0,
            slide_edit_score=0.0,
            length_ratio=0.0,
            verdict=DedupVerdict.UNIQUE,
            is_variant=False,
            guardrails=[],
        )

    short_len = min(len(compact_a), len(compact_b))
    long_len = max(len(compact_a), len(compact_b))
    length_ratio = short_len / long_len

    # Bound metric inputs on ultra-long stems while preserving true length_ratio
    if cfg.max_scoring_chars > 0:
        metric_a = compact_a[: cfg.max_scoring_chars]
        metric_b = compact_b[: cfg.max_scoring_chars]
    else:
        metric_a = compact_a
        metric_b = compact_b

    metric_short_len = min(len(metric_a), len(metric_b))
    slide_sim = symmetric_slide_edit_similarity(metric_a, metric_b)

    # Fast-path C++ pre-filter: if RapidFuzz sliding similarity is very low, skip Python n-gram BLEU
    if metric_short_len >= 15 and slide_sim < 0.35:
        bleu_sim = slide_sim
        raw_score = slide_sim
    elif metric_short_len < 15:
        bleu_sim = symmetric_char_bleu(metric_a, metric_b)
        full_sim = full_edit_similarity(metric_a, metric_b)
        raw_score = 0.65 * full_sim + 0.35 * bleu_sim
    else:
        bleu_sim = symmetric_char_bleu(metric_a, metric_b)
        raw_score = bleu_sim if bleu_sim > slide_sim else 0.5 * (bleu_sim + slide_sim)

    # Smooth length-ratio penalty to prevent a 1-part question from matching a 3-part question
    if length_ratio < 0.85 and cfg.length_ratio_penalty_weight > 0:
        penalty = max(0.5, 1.0 - (1.0 - length_ratio) * 0.55 * cfg.length_ratio_penalty_weight)
        final_score = raw_score * penalty
    else:
        final_score = raw_score

    final_score = round(min(1.0, max(0.0, final_score)), 4)
    raw_score = round(min(1.0, max(0.0, raw_score)), 4)
    bleu_sim = round(bleu_sim, 4)
    slide_sim = round(slide_sim, 4)
    length_ratio = round(length_ratio, 4)

    # Evaluate variant guardrails only when texts are actually close enough to be candidates
    guardrails: list[GuardrailTrigger] = []
    if final_score >= cfg.suspected_threshold:
        if cfg.enable_numeric_guardrail:
            num_trigger = check_numeric_guardrail(scoring_a, scoring_b)
            if num_trigger is not None:
                guardrails.append(num_trigger)
        if cfg.enable_antonym_guardrail:
            ant_trigger = check_antonym_guardrail(scoring_a, scoring_b)
            if ant_trigger is not None:
                guardrails.append(ant_trigger)

    if final_score >= cfg.confirmed_threshold:
        if guardrails:
            verdict = DedupVerdict.SUSPECTED_DUPLICATE
            is_variant = True
        else:
            verdict = DedupVerdict.CONFIRMED_DUPLICATE
            is_variant = False
    elif final_score >= cfg.suspected_threshold:
        verdict = DedupVerdict.SUSPECTED_DUPLICATE
        is_variant = bool(guardrails)
    else:
        verdict = DedupVerdict.UNIQUE
        is_variant = False

    return PairScoreResult(
        final_score=final_score,
        raw_score=raw_score,
        bleu_score=bleu_sim,
        slide_edit_score=slide_sim,
        length_ratio=length_ratio,
        verdict=verdict,
        is_variant=is_variant,
        guardrails=guardrails,
    )
