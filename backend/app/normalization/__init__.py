"""Versioned dual-tier question text normalization engine (v1)."""

from app.normalization.pipeline import (
    NORM_VERSION,
    NormalizedQuestion,
    normalize_question,
)

__all__ = [
    "NORM_VERSION",
    "NormalizedQuestion",
    "normalize_question",
]
