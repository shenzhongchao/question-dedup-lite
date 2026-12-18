"""Unit tests for symmetric reranking, variant guardrails, and character diff."""

import time

from app.scoring import DedupVerdict, ScoringConfig, diff_texts, score_pair


def test_scoring_is_strictly_symmetric() -> None:
    pairs = [
        (
            "已知函数f(x)=x^2-2x+3在区间[0,3]上的最大值是多少？",
            "已知函数f(x)=x^2-2x+3在区间[0,3]上的最大值为多少",
        ),
        (
            "在直角坐标系中，圆C的方程为x^2+y^2-4x=0",
            "在平面直角坐标系xOy中，圆C的直角坐标方程为x^2+y^2-4x=0，求圆心坐标与半径。",
        ),
        (
            "解方程2x+1=5",
            "解一元一次方程2x+1=5并检验",
        ),
    ]
    cfg = ScoringConfig()
    for a, b in pairs:
        r1 = score_pair(a, b, cfg)
        r2 = score_pair(b, a, cfg)
        assert r1.final_score == r2.final_score
        assert r1.raw_score == r2.raw_score
        assert r1.bleu_score == r2.bleu_score
        assert r1.slide_edit_score == r2.slide_edit_score
        assert r1.verdict == r2.verdict
        assert r1.is_variant == r2.is_variant


def test_html_latex_vs_plain_text_same_question_is_confirmed_duplicate() -> None:
    html_q = (
        '<section class="stem"><p>已知圆<span class="latex">\\(C\\)</span>:'
        '<span class="latex">\\(x^{2}+(y-1)^{2}=5\\)</span>,直线'
        '<span class="latex">\\(l\\)</span>:<span class="latex">\\(mx-y+1-m=0\\)</span>.'
        '求证:对任意的<span class="latex">\\(m\\in R\\)</span>,直线'
        '<span class="latex">\\(l\\)</span>与圆<span class="latex">\\(C\\)</span>恒有两个交点.</p></section>'
    )
    plain_q = "已知圆C:x^2+(y-1)^2=5，直线l:mx-y+1-m=0。求证：对任意的m∈R，直线l与圆C恒有两个交点。"
    res = score_pair(html_q, plain_q)
    assert res.verdict == DedupVerdict.CONFIRMED_DUPLICATE
    assert res.final_score >= 0.92
    assert res.is_variant is False
    assert res.guardrails == []


def test_minor_non_numeric_ocr_noise_is_still_confirmed_duplicate() -> None:
    a = "旅行社为某旅游团包飞机旅游，其中旅行社的包机费为15000元，每张机票价格为900元，求最大利润。"
    b = "旅行社为某旅游团包飞机旅游，其中旅行社的包机费为15000元，每张机票的价格为900元，求最大利润"
    res = score_pair(a, b)
    assert res.verdict == DedupVerdict.CONFIRMED_DUPLICATE
    assert res.is_variant is False


def test_numeric_variant_triggers_guardrail_and_marks_variant() -> None:
    a = "已知关于x的一元二次方程4x^2-mx-1=0有两个不相等的实数根，求实数m的取值范围。"
    b = "已知关于x的一元二次方程4x^2-mx-2=0有两个不相等的实数根，求实数m的取值范围。"
    stem_res = score_pair(a, b, ScoringConfig(enable_numeric_guardrail=True))
    assert stem_res.verdict == DedupVerdict.SUSPECTED_DUPLICATE
    assert stem_res.is_variant is True
    assert any(g.rule == "numeric_mismatch" for g in stem_res.guardrails)

    # Humanities preset disables numeric guardrail
    humanities_res = score_pair(a, b, ScoringConfig(enable_numeric_guardrail=False))
    assert humanities_res.verdict == DedupVerdict.CONFIRMED_DUPLICATE
    assert not any(g.rule == "numeric_mismatch" for g in humanities_res.guardrails)


def test_antonym_and_operator_flips_trigger_guardrail_and_mark_variant() -> None:
    variant_pairs = [
        (
            "已知直线l上存在一点P使得∠APB=90°，求实数m的最大值。",
            "已知直线l上存在一点P使得∠APB=90°，求实数m的最小值。",
        ),
        (
            "已知函数f(x)=x^3-ax在区间(1,+∞)上单调递增，求实数a的取值范围。",
            "已知函数f(x)=x^3-ax在区间(1,+∞)上单调递减，求实数a的取值范围。",
        ),
        (
            "关于等差数列的前n项和，下列说法正确的是",
            "关于等差数列的前n项和，下列说法错误的是",
        ),
        (
            "已知函数f(x)=ax^2+2x+1，当x>0时f(x)≥0恒成立，求a的范围。",
            "已知函数f(x)=ax^2+2x+1，当x<0时f(x)≤0恒成立，求a的范围。",
        ),
    ]
    for a, b in variant_pairs:
        res = score_pair(a, b)
        assert res.verdict != DedupVerdict.CONFIRMED_DUPLICATE, (
            f"False confirmed on: {a} vs {b}"
        )
        assert res.is_variant is True
        assert any(g.rule == "antonym_conflict" for g in res.guardrails)


def test_substring_of_much_longer_multi_part_question_is_not_confirmed_duplicate() -> (
    None
):
    short_q = "已知圆C的极坐标方程为ρ=4cosθ，求圆C的直角坐标方程。"
    long_q = (
        "在直角坐标系xOy中，以坐标原点为极点，x轴的非负半轴为极轴建立极坐标系，"
        "已知圆C的极坐标方程为ρ=4cosθ，求圆C的直角坐标方程。"
        "(2)已知圆C与x轴相交于A,B两点，直线l:y=2x关于点M(0,m)对称的直线为l'，"
        "若直线l'上存在一点P使得∠APB=90°，求实数m的最大值。"
    )
    res = score_pair(short_q, long_q)
    assert res.verdict != DedupVerdict.CONFIRMED_DUPLICATE


def test_unrelated_questions_are_unique() -> None:
    a = "已知数列8,a,2,b,c是等差数列，则a,b,c的值分别是多少？"
    b = "设a=log_3 6，b=log_5 10，c=log_7 14，比较a,b,c的大小关系。"
    res = score_pair(a, b)
    assert res.verdict == DedupVerdict.UNIQUE
    assert res.is_variant is False


def test_diff_texts_reconstructs_both_inputs() -> None:
    a = "已知方程4x^2-mx-1=0的最大值"
    b = "已知方程4x^2-mx-2=0的最小值"
    segments = diff_texts(a, b)
    reconstructed_a = "".join(s.text for s in segments if s.op in ("equal", "delete"))
    reconstructed_b = "".join(s.text for s in segments if s.op in ("equal", "insert"))
    assert reconstructed_a == a
    assert reconstructed_b == b
    assert any(s.op == "delete" and "1" in s.text for s in segments)
    assert any(s.op == "insert" and "2" in s.text for s in segments)


def test_top20_rerank_latency_under_20ms() -> None:
    query = (
        "在直角坐标系xOy中，以坐标原点为极点，x轴的非负半轴为极轴建立极坐标系，"
        "圆C的极坐标方程为ρ=4cosθ。(1)求出圆C的直角坐标方程；"
        "(2)若直线l上存在一点P使得∠APB=90°，求实数m的最大值。"
    )
    candidates = [
        f"在直角坐标系xOy中，圆C的极坐标方程为ρ={i}cosθ。(1)求圆C的直角坐标方程；(2)求实数m的最大值。"
        for i in range(1, 21)
    ]
    start = time.perf_counter()
    for cand in candidates:
        score_pair(query, cand)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 20.0, f"Top-20 rerank took {elapsed_ms:.2f}ms (budget < 20ms)"


def test_ultra_long_question_scoring_is_bounded_and_symmetric() -> None:
    base = "已知函数f(x)=x^2-2x+3在区间[0,3]上的最大值是多少？"
    long_a = (base + "附加条件分析过程") * 200  # > 5000 chars
    short_b = base * 15  # ~420 chars
    long_c = long_a[:-5] + "不同的结尾"

    t0 = time.perf_counter()
    r1 = score_pair(long_a, short_b, already_normalized=True)
    r2 = score_pair(short_b, long_a, already_normalized=True)
    r3 = score_pair(long_a, long_c, already_normalized=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert r1.final_score == r2.final_score
    assert r1.slide_edit_score == r2.slide_edit_score
    assert r1.length_ratio < 0.2
    assert r3.final_score > 0.95
    assert elapsed_ms < 50.0, (
        f"Ultra-long scoring took {elapsed_ms:.2f}ms (budget < 50ms)"
    )


def test_diff_texts_truncates_ultra_long_inputs() -> None:
    long_a = "已知方程4x^2-mx-1=0，" * 300 + "X"
    long_b = "已知方程4x^2-mx-2=0，" * 300 + "Y"
    t0 = time.perf_counter()
    segments = diff_texts(long_a, long_b, max_chars=1500)
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert elapsed_ms < 50.0, f"Truncated diff took {elapsed_ms:.2f}ms"
    assert segments[-1].text.endswith("已截断)")


def test_leading_question_numbers_do_not_trigger_numeric_guardrail() -> None:
    a = "6.设球体占有闭区域Ω={(x,y,z)|x^2+y^2+z^2≤2Rz}，试求该球体的质心。"
    b = "35.设球体占有闭区域Ω={(x,y,z)|x^2+y^2+z^2≤2Rz}，试求该球体的质心。"
    res = score_pair(a, b)
    assert res.verdict == DedupVerdict.CONFIRMED_DUPLICATE
    assert res.guardrails == []

    # Leading math numbers/decimals must NOT be stripped
    c = "1.5x+2y=6，求x+y的最小值。"
    d = "2.5x+2y=6，求x+y的最小值。"
    res_cd = score_pair(c, d)
    assert res_cd.verdict == DedupVerdict.SUSPECTED_DUPLICATE
    assert any(g.rule == "numeric_mismatch" for g in res_cd.guardrails)
