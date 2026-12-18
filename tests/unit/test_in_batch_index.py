"""Unit tests for streaming in-batch exact + near-duplicate clustering."""

from __future__ import annotations

from app.batch.in_batch_index import InBatchNearDupIndex
from app.normalization import normalize_question
from app.scoring import ScoringConfig


def test_in_batch_index_merges_near_duplicate_and_preserves_numeric_variant() -> None:
    idx = InBatchNearDupIndex()
    cfg = ScoringConfig()

    q1 = "6.设球体占有闭区域Ω={(x,y,z)|x^2+y^2+z^2≤2Rz}，它在内部各点处的密度等于到原点距离的平方，试求该球体的质心。"
    q2_near = "35.设球体占有闭区域Ω={(x,y,z)|x^2+y^2+z^2≤2Rz}，它在内部各点处的密度的大小等于到原点距离的平方，试求该球体的质心。"
    q3_variant = "6.设球体占有闭区域Ω={(x,y,z)|x^2+y^2+z^2≤4Rz}，它在内部各点处的密度等于到原点距离的平方，试求该球体的质心。"

    m1 = idx.add_or_match(normalize_question(q1), 1, cfg)
    m2 = idx.add_or_match(normalize_question(q2_near), 2, cfg)
    m3 = idx.add_or_match(normalize_question(q3_variant), 3, cfg)

    assert m1.is_duplicate is False
    assert m1.match_type == "new"

    assert m2.is_duplicate is True
    assert m2.match_type == "near"
    assert m2.cluster_id == m1.cluster_id
    assert m2.score >= 0.88

    # Numeric variant (2Rz vs 4Rz) must NOT be merged in-batch
    assert m3.is_duplicate is False
    assert m3.cluster_id != m1.cluster_id
