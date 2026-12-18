"""Unit tests for the v1 dual-tier normalization engine (Seam: app.normalization)."""

from app.normalization import NORM_VERSION, normalize_question


def test_empty_and_whitespace_inputs_return_empty_result() -> None:
    for raw in ("", "   ", "\n\t  \r\n"):
        res = normalize_question(raw)
        assert res.recall_text == ""
        assert res.scoring_text == ""
        assert res.norm_version == NORM_VERSION
        assert len(res.recall_hash) == 64


def test_fixes_legacy_unescaped_caret_superscript_and_subscript_braces() -> None:
    raw = r'<section class="stem"><p>已知<span class="latex">\(a^{2}+b^{2}+c^{2}=14\)</span>，且<span class="latex">\(x_{1}+x_{2}=3\)</span></p></section>'
    res = normalize_question(raw)
    assert "a^2+b^2+c^2=14" in res.scoring_text
    assert "x_1+x_2=3" in res.scoring_text
    assert "{" not in res.scoring_text
    assert "}" not in res.scoring_text


def test_preserves_unescaped_math_less_than_inside_html_stem() -> None:
    """Handle unescaped '< x<' inside <span class='latex'>."""
    raw = (
        '<section class="stem"><p>已知函数'
        '<span class="latex">\\(p(x)=\\cos 2x(0< x<\\pi )\\)</span>'
        "的导函数的零点依次为"
        '<span class="latex">\\(x_{1}\\)</span></p></section>'
    )
    res = normalize_question(raw)
    assert "0<x<π" in res.scoring_text or "0 < x < π" in res.scoring_text
    assert "导函数的零点依次为" in res.scoring_text
    assert "x_1" in res.scoring_text


def test_nested_frac_and_sqrt_parsed_by_brace_depth() -> None:
    raw = r"\dfrac{|-1-\dfrac{c}{2}|}{\sqrt{3^{2}+(-2)^{2}}}"
    res = normalize_question(raw)
    assert "frac" not in res.scoring_text
    assert "sqrt" not in res.scoring_text
    assert "|-1-c/2|" in res.scoring_text
    assert "√(3^2+(-2)^2)" in res.scoring_text or "√3^2+(-2)^2" in res.scoring_text


def test_math_operator_spacing_does_not_corrupt_english_words() -> None:
    raw = "A single student paid the cost to stand near the dialog and login."
    res = normalize_question(raw)
    assert "single" in res.scoring_text
    assert "cost" in res.scoring_text
    assert "stand" in res.scoring_text
    assert "dialog" in res.scoring_text
    assert "login" in res.scoring_text


def test_two_tier_fidelity_vs_recall_folding() -> None:
    raw = r"若 \(a \approx 3.14\)，\(b \times c \leqslant 10\)，\(m \not = 0\)，\(\rho = 4\cos\theta\)"
    res = normalize_question(raw)
    # scoring_text preserves key math semantics
    assert "≈" in res.scoring_text
    assert "×" in res.scoring_text
    assert "≤" in res.scoring_text
    assert "≠" in res.scoring_text
    assert "ρ" in res.scoring_text
    # recall_text folds confusables for OCR-tolerant recall
    assert "≈" not in res.recall_text
    assert "×" not in res.recall_text
    assert "p=4cosθ" in res.recall_text.replace(" ", "")


def test_option_labels_cleaned_in_recall_text_while_keeping_option_values() -> None:
    raw = (
        '<section class="stem"><p>小于<span class="latex">\\(100\\)</span>的个数为（   ）</p>'
        '<ul class="options">'
        '<li><label class="option">A:</label><span class="latex">\\(9\\)</span></li>'
        '<li><label class="option">B:</label><span class="latex">\\(10\\)</span></li>'
        '<li><label class="option">C:</label><span class="latex">\\(11\\)</span></li>'
        '<li><label class="option">D:</label><span class="latex">\\(12\\)</span></li>'
        "</ul></section>"
    )
    res = normalize_question(raw)
    assert (
        "9" in res.recall_text and "10" in res.recall_text and "12" in res.recall_text
    )
    assert "A:" not in res.recall_text
    assert "B:" not in res.recall_text


def test_escaped_set_and_sequence_braces_are_preserved_and_idempotent() -> None:
    raw = r"在等比数列\(\{a_{n}\}\)中，集合\(P=\{x \mid x^{2}-2x \ge 0\}\)，间隔\(a\,b\;c\)."
    first = normalize_question(raw)
    assert "{a_n}" in first.scoring_text
    assert "{x|x^2-2x≥0}" in first.scoring_text
    assert "\\" not in first.scoring_text
    second = normalize_question(first.scoring_text)
    assert second.scoring_text == first.scoring_text


def test_normalization_is_idempotent() -> None:
    samples = [
        r'<section class="stem"><p>函数<span class="latex">\(f(x+2)=\dfrac{1}{f(x)}\)</span>,若<span class="latex">\(f(1)=-5\)</span>,则<span class="latex">\(f[f(5)]=\)</span>___.</p></section>',
        r"设 \(a = \log \nolimits _{3} 6\)，\(b = \log \nolimits _{5} 10\)，求 \(a - b\) 的值。",
        "若x是方程4x2-mx-1=0的实数根，满足3.１３且比例为1:２。",
    ]
    for raw in samples:
        first = normalize_question(raw)
        second_from_scoring = normalize_question(first.scoring_text)
        second_from_recall = normalize_question(first.recall_text)
        assert second_from_scoring.scoring_text == first.scoring_text
        assert second_from_recall.recall_text == first.recall_text
