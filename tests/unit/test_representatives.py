"""Unit tests for representative pool selection (<= 10 invariant)."""

from app.indexing.rep_selector import RepCandidate, select_representatives


def test_never_exceeds_limit_and_excludes_discarded() -> None:
    members = [
        RepCandidate(
            id=i, retention_status="pending", recall_text=f"已知方程4x^2-mx-{i}=0"
        )
        for i in range(1, 16)
    ] + [
        RepCandidate(
            id=100, retention_status="discarded", recall_text="被舍弃的题目文本"
        ),
        RepCandidate(id=101, retention_status="kept", recall_text="主保留题干文本"),
    ]
    elected = select_representatives(members, anchor_question_id=101, limit=10)
    assert len(elected) == 10
    assert 101 in elected
    assert 100 not in elected


def test_prioritizes_kept_members_before_pending() -> None:
    members = [
        RepCandidate(id=i, retention_status="kept", recall_text=f"保留版本{i}")
        for i in range(1, 7)
    ] + [
        RepCandidate(id=i, retention_status="pending", recall_text=f"待审版本{i}")
        for i in range(10, 20)
    ]
    elected = select_representatives(members, anchor_question_id=3, limit=10)
    assert len(elected) == 10
    assert elected[0] == 3
    for kept_id in range(1, 7):
        assert kept_id in elected
