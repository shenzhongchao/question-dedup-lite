"""Character-level diff generator for side-by-side question comparison."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher


@dataclass(frozen=True, slots=True)
class DiffSegment:
    op: str  # "equal" | "delete" | "insert"
    text: str


def diff_texts(
    text_a: str,
    text_b: str,
    *,
    max_chars: int | None = 1500,
) -> list[DiffSegment]:
    """Compute minimal character-level diff segments reconstructing text_a and text_b."""
    truncated = False
    if max_chars is not None and max_chars > 0:
        if len(text_a) > max_chars or len(text_b) > max_chars:
            text_a = text_a[:max_chars]
            text_b = text_b[:max_chars]
            truncated = True

    if text_a == text_b:
        segments = [DiffSegment(op="equal", text=text_a)] if text_a else []
        if truncated:
            segments.append(DiffSegment(op="equal", text="…(超长文本已截断)"))
        return segments

    use_autojunk = len(text_a) > 200 or len(text_b) > 200
    matcher = SequenceMatcher(None, text_a, text_b, autojunk=use_autojunk)
    segments: list[DiffSegment] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            if i1 < i2:
                segments.append(DiffSegment(op="equal", text=text_a[i1:i2]))
        elif tag == "delete":
            if i1 < i2:
                segments.append(DiffSegment(op="delete", text=text_a[i1:i2]))
        elif tag == "insert":
            if j1 < j2:
                segments.append(DiffSegment(op="insert", text=text_b[j1:j2]))
        elif tag == "replace":
            if i1 < i2:
                segments.append(DiffSegment(op="delete", text=text_a[i1:i2]))
            if j1 < j2:
                segments.append(DiffSegment(op="insert", text=text_b[j1:j2]))

    if truncated:
        segments.append(DiffSegment(op="equal", text="…(超长文本已截断)"))

    return segments
