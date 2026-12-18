"""Pure-CPU symmetric reranking, variant guardrails, and character diff engine."""

from app.scoring.diff import DiffSegment, diff_texts
from app.scoring.engine import (
    DedupVerdict,
    PairScoreResult,
    ScoringConfig,
    score_pair,
)
from app.scoring.guardrails import GuardrailTrigger

__all__ = [
    "DedupVerdict",
    "DiffSegment",
    "GuardrailTrigger",
    "PairScoreResult",
    "ScoringConfig",
    "diff_texts",
    "score_pair",
]
