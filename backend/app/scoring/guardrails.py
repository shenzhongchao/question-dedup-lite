"""Configurable variant guardrails: numeric constants and antonym/condition flips."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GuardrailTrigger:
    rule: str
    detail: str
    diff_a: list[str]
    diff_b: list[str]


# Strip leading question numbers (e.g. "6.", "35.", "9.1 ", "⋅7.", "12、")
# while never stripping real math decimals/expressions like "1.5x" or "2+3=5".
_RE_LEADING_QNUM = re.compile(
    r"^[·⋅•\s]*(?:\d{1,3}(?:\.\d{1,2})?)\s*[.、．:：\s](?=\s*[^\d=+\-*/^.,)])"
)
# Strip pure sub-question numbering like "(1)", "(2)" before numeric extraction
_RE_SUBQUESTION_INDEX = re.compile(r"(?:^|(?<=[\s,.;:?。；：？!！]))\(\s*\d{1,2}\s*\)")
_RE_NUMBER = re.compile(r"(?<![a-zA-Z0-9_])(?:\d+\.\d+|\d+)(?![0-9_])")

# Symmetric antonym / condition flip pairs
_ANTONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ("最大值", "最小值"),
    ("最大", "最小"),
    ("极大值", "极小值"),
    ("单调递增", "单调递减"),
    ("递增", "递减"),
    ("增函数", "减函数"),
    ("不正确", "正确"),
    ("错误", "正确"),
    ("不成立", "成立"),
    ("不存在", "存在"),
    ("不一定", "一定"),
    ("不能", "能"),
    ("充分不必要", "必要不充分"),
    ("充分条件", "必要条件"),
    ("平行", "垂直"),
    ("相交", "相离"),
    ("内切", "外切"),
    ("相切", "相离"),
    ("奇数", "偶数"),
    ("正数", "负数"),
    ("大于等于", "小于等于"),
    ("不大于", "不小于"),
    ("大于", "小于"),
    ("至少", "至多"),
    ("最多", "最少"),
    ("升高", "降低"),
    ("增加", "减少"),
    ("加速", "减速"),
    ("吸热", "放热"),
    ("氧化", "还原"),
    ("maximum", "minimum"),
    ("increase", "decrease"),
    ("incorrect", "correct"),
    ("true", "false"),
)

# Mathematical comparison operator flip pairs (evaluated on scoring_text)
_OPERATOR_PAIRS: tuple[tuple[str, str], ...] = (
    ("≤", "≥"),
    ("<", ">"),
    ("≠", "="),
)


def _canonical_number(token: str) -> str:
    if "." in token:
        stripped = token.rstrip("0").rstrip(".")
        return stripped or "0"
    return token.lstrip("0") or "0"


def _extract_numbers(scoring_text: str) -> Counter[str]:
    cleaned = _RE_LEADING_QNUM.sub(" ", scoring_text)
    cleaned = _RE_SUBQUESTION_INDEX.sub(" ", cleaned)
    tokens = [_canonical_number(m.group(0)) for m in _RE_NUMBER.finditer(cleaned)]
    return Counter(tokens)


def check_numeric_guardrail(scoring_a: str, scoring_b: str) -> GuardrailTrigger | None:
    """Detect mismatched numeric constants between two high-similarity questions."""
    nums_a = _extract_numbers(scoring_a)
    nums_b = _extract_numbers(scoring_b)
    if not nums_a and not nums_b:
        return None
    if nums_a == nums_b:
        return None

    only_a = sorted((nums_a - nums_b).elements())
    only_b = sorted((nums_b - nums_a).elements())
    return GuardrailTrigger(
        rule="numeric_mismatch",
        detail=f"数字常量不一致: A独有{only_a or '无'} vs B独有{only_b or '无'}",
        diff_a=only_a,
        diff_b=only_b,
    )


def _count_term(text: str, term: str) -> int:
    if term.isascii():
        return len(re.findall(rf"(?<![a-zA-Z]){re.escape(term)}(?![a-zA-Z])", text, re.IGNORECASE))
    return text.count(term)


def check_antonym_guardrail(scoring_a: str, scoring_b: str) -> GuardrailTrigger | None:
    """Detect antonym or mathematical comparison operator flips via count shifts."""
    diff_a: list[str] = []
    diff_b: list[str] = []

    for left, right in _ANTONYM_PAIRS:
        # Handle substring-overlapping pairs like ("不正确", "正确") cleanly
        a_left = _count_term(scoring_a, left)
        b_left = _count_term(scoring_b, left)
        a_right = _count_term(scoring_a, right)
        b_right = _count_term(scoring_b, right)
        if right in left:
            a_right = max(0, a_right - a_left)
            b_right = max(0, b_right - b_left)

        if a_left > b_left and b_right > a_right:
            diff_a.append(left)
            diff_b.append(right)
        elif b_left > a_left and a_right > b_right:
            diff_a.append(right)
            diff_b.append(left)

    for op_l, op_r in _OPERATOR_PAIRS:
        a_cnt_l, a_cnt_r = scoring_a.count(op_l), scoring_a.count(op_r)
        b_cnt_l, b_cnt_r = scoring_b.count(op_l), scoring_b.count(op_r)
        # Symmetric swap: e.g. A has '>' where B has '<' (or '≥' vs '≤')
        if (a_cnt_l > b_cnt_l and b_cnt_r > a_cnt_r) or (
            b_cnt_l > a_cnt_l and a_cnt_r > b_cnt_r
        ):
            if a_cnt_l > b_cnt_l:
                diff_a.append(op_l)
                diff_b.append(op_r)
            else:
                diff_a.append(op_r)
                diff_b.append(op_l)

    if not diff_a and not diff_b:
        return None

    return GuardrailTrigger(
        rule="antonym_conflict",
        detail=f"反义或条件符号冲突: {diff_a} vs {diff_b}",
        diff_a=diff_a,
        diff_b=diff_b,
    )
