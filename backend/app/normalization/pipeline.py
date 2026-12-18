"""Dual-tier normalization pipeline: scoring_text (fidelity) and recall_text (OCR-tolerant)."""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass

from app.normalization.latex_parser import expand_latex_structures

NORM_VERSION = "v1"


@dataclass(frozen=True, slots=True)
class NormalizedQuestion:
    recall_text: str
    scoring_text: str
    recall_hash: str
    norm_version: str = NORM_VERSION


# Pre-compiled HTML patterns that NEVER eat unescaped math like "(0< x<\pi)"
_RE_SCRIPT_STYLE = re.compile(r"<(script|style)\b[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_RE_HTML_COMMENT = re.compile(r"<!--[\s\S]*?-->")
_RE_SUB_OPEN = re.compile(r"<sub\b[^>]*>", re.IGNORECASE)
_RE_SUB_CLOSE = re.compile(r"</sub>", re.IGNORECASE)
_RE_SUP_OPEN = re.compile(r"<sup\b[^>]*>", re.IGNORECASE)
_RE_SUP_CLOSE = re.compile(r"</sup>", re.IGNORECASE)
_RE_BLOCK_BREAK = re.compile(
    r"</(?:p|div|li|tr|h[1-6]|section|article|blockquote|ul|ol|table)>|<br\s*/?>|</t[dh]>",
    re.IGNORECASE,
)
# Only match valid HTML tags starting with </?[A-Za-z] (not math "< x <")
_RE_HTML_TAG = re.compile(r"</?[a-zA-Z][a-zA-Z0-9:-]*(?:\s+[^<>]*)?/?>")

# LaTeX environment and formatting cleanup
_RE_LATEX_ENV = re.compile(
    r"\\begin\{[a-zA-Z*]+\}|\\end\{[a-zA-Z*]+\}|\\left(?![a-zA-Z])|\\right(?![a-zA-Z])"
)
_RE_NOT_EQ = re.compile(r"\\not\s*=")
_RE_NOT_IN = re.compile(r"\\not\s*\\in(?![a-zA-Z])")
_RE_MATRIX_SPACE = re.compile(r"(?<=\d)\\ (?=-?\d)")
_RE_UNKNOWN_CMD = re.compile(r"\\[a-zA-Z]+")
_RE_DASH_RUN = re.compile(r"-{3,}")
_RE_MULTI_WS = re.compile(r"\s+")
_RE_MULTI_UNDERSCORE = re.compile(r"_+")
# Compact whitespace around pure math operators when adjacent to ASCII/formula chars
_RE_MATH_OP_SPACE = re.compile(r"\s*([=<>≤≥≠≈+\-*/^_(),\[\]|])\s*")
# Option prefix removal in recall_text (e.g. "A:9", "B. 10", "C．11", "D、12")
_RE_OPTION_PREFIX = re.compile(r"(?:^|(?<=\s))[A-F]\s*[:：\.．、]\s*")

# LaTeX command -> canonical Unicode symbol (sorted longest-first at module load)
_LATEX_SYMBOLS_RAW: dict[str, str] = {
    # Multi-word / long commands first
    r"\degreecelsius": "℃",
    r"\leftrightharpoons": "⇋",
    r"\rightleftharpoons": "⇄",
    r"\leftrightarrows": "⇆",
    r"\Longleftrightarrow": "⟺",
    r"\longrightarrow": "⟶",
    r"\longleftarrow": "⟵",
    r"\leftrightarrow": "↔",
    r"\Leftrightarrow": "⇔",
    r"\parallelogram": "▱",
    r"\blacktriangle": "▴",
    r"\divideontimes": "⋇",
    r"\blacksquare": "◼",
    r"\rightarrow": "→",
    r"\Rightarrow": "⇒",
    r"\leftarrow": "←",
    r"\Leftarrow": "⇐",
    r"\varepsilon": "ε",
    r"\complement": "∁",
    r"\subseteq": "⊆",
    r"\subsetneq": "⊊",
    r"\supseteq": "⊇",
    r"\supsetneq": "⊋",
    r"\leqslant": "≤",
    r"\geqslant": "≥",
    r"\triangle": "△",
    r"\parallel": "∥",
    r"\because": "∵",
    r"\therefore": "∴",
    r"\implies": "⇒",
    r"\nolimits": "",
    r"\backslash": "∖",
    r"\varnothing": "∅",
    r"\emptyset": "∅",
    r"\vartheta": "θ",
    r"\overline": "¯",
    r"\underline": "_",
    r"\overbrace": "",
    r"\underbrace": "",
    r"\overparen": "",
    r"\nearrow": "↗",
    r"\searrow": "↘",
    r"\nwarrow": "↖",
    r"\swarrow": "↙",
    r"\uparrow": "↑",
    r"\downarrow": "↓",
    r"\backsim": "∽",
    r"\Upsilon": "υ",
    r"\upsilon": "υ",
    r"\epsilon": "ε",
    r"\widehat": "^",
    r"\lesssim": "≲",
    r"\gtrsim": "≳",
    r"\approx": "≈",
    r"\propto": "∝",
    r"\subset": "⊂",
    r"\supset": "⊃",
    r"\exists": "∃",
    r"\forall": "∀",
    r"\limits": "",
    r"\rbrace": "__RBRACE__",
    r"\lbrace": "__LBRACE__",
    r"\rbrack": "]",
    r"\lbrack": "[",
    r"\rangle": "⟩",
    r"\langle": "⟨",
    r"\rfloor": "⌋",
    r"\lfloor": "⌊",
    r"\rceil": "⌉",
    r"\lceil": "⌈",
    r"\rvert": "|",
    r"\lvert": "|",
    r"\cdots": "…",
    r"\ldots": "…",
    r"\ddots": "…",
    r"\vdots": "…",
    r"\dots": "…",
    r"\notin": "∉",
    r"\times": "×",
    r"\equiv": "≡",
    r"\infty": "∞",
    r"\angle": "∠",
    r"\oplus": "⊕",
    r"\ominus": "⊖",
    r"\otimes": "⊗",
    r"\odot": "⊙",
    r"\bigcap": "∩",
    r"\bigcup": "∪",
    r"\alpha": "α",
    r"\gamma": "γ",
    r"\delta": "Δ",
    r"\Delta": "Δ",
    r"\theta": "θ",
    r"\Theta": "θ",
    r"\sigma": "σ",
    r"\Sigma": "Σ",
    r"\omega": "ω",
    r"\Omega": "ω",
    r"\varphi": "φ",
    r"\bullet": "·",
    r"\square": "□",
    r"\prime": "'",
    r"\qquad": " ",
    r"\quad": " ",
    r"\space": " ",
    r"\arcsin": "arcsin",
    r"\arccos": "arccos",
    r"\arctan": "arctan",
    r"\arccot": "arccot",
    r"\cong": "≅",
    r"\cdot": "·",
    r"\circ": "°",
    r"\perp": "⊥",
    r"\beta": "β",
    r"\prod": "∏",
    r"\iint": "∫∫",
    r"\vert": "|",
    r"\lnot": "¬",
    r"\land": "∧",
    r"\lor": "∨",
    r"\gets": "←",
    r"\cap": "∩",
    r"\cup": "∪",
    r"\div": "÷",
    r"\sim": "∼",
    r"\vee": "∨",
    r"\wedge": "∧",
    r"\iff": "⇔",
    r"\bot": "⊥",
    r"\neg": "¬",
    r"\sum": "∑",
    r"\int": "∫",
    r"\phi": "φ",
    r"\Phi": "φ",
    r"\psi": "ψ",
    r"\Psi": "ψ",
    r"\rho": "ρ",
    r"\tau": "τ",
    r"\mid": "|",
    r"\leq": "≤",
    r"\geq": "≥",
    r"\neq": "≠",
    r"\sin": "sin",
    r"\cos": "cos",
    r"\tan": "tan",
    r"\cot": "cot",
    r"\sec": "sec",
    r"\csc": "csc",
    r"\log": "log",
    r"\lim": "lim",
    r"\max": "max",
    r"\min": "min",
    r"\bar": "¯",
    r"\hat": "^",
    r"\dot": "˙",
    r"\pm": "±",
    r"\mp": "∓",
    r"\to": "→",
    r"\pi": "π",
    r"\Pi": "π",
    r"\mu": "μ",
    r"\xi": "ξ",
    r"\ge": "≥",
    r"\le": "≤",
    r"\gt": ">",
    r"\lt": "<",
    r"\gg": "≫",
    r"\ll": "≪",
    r"\in": "∈",
    r"\ne": "≠",
    r"\ln": "ln",
    r"\lg": "lg",
    r"\tg": "tg",
    r"\cr": " ",
}

# Build a single compiled regex matching any known LaTeX command with letter-boundary guard
_SORTED_LATEX_CMDS = sorted(_LATEX_SYMBOLS_RAW.keys(), key=len, reverse=True)
_RE_LATEX_SYMBOLS = re.compile(
    "(?:" + "|".join(re.escape(cmd) for cmd in _SORTED_LATEX_CMDS) + r")(?![a-zA-Z])"
)

# Full-width ASCII digits/letters/punctuation -> half-width (safe for scoring_text)
_FULLWIDTH_MAP = str.maketrans(
    {
        "０": "0",
        "１": "1",
        "２": "2",
        "３": "3",
        "４": "4",
        "５": "5",
        "６": "6",
        "７": "7",
        "８": "8",
        "９": "9",
        "Ａ": "A",
        "Ｂ": "B",
        "Ｃ": "C",
        "Ｄ": "D",
        "Ｅ": "E",
        "Ｆ": "F",
        "ａ": "a",
        "ｂ": "b",
        "ｃ": "c",
        "ｄ": "d",
        "ｅ": "e",
        "ｆ": "f",
        "ｘ": "x",
        "ｙ": "y",
        "ｚ": "z",
        "ｖ": "v",
        "＋": "+",
        "－": "-",
        "−": "-",
        "—": "-",
        "–": "-",
        "＝": "=",
        "＜": "<",
        "＞": ">",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
        "〖": "[",
        "〗": "]",
        "［": "[",
        "］": "]",
        "｛": "{",
        "｝": "}",
        "，": ",",
        "．": ".",
        "：": ":",
        "；": ";",
        "！": "!",
        "？": "?",
        "％": "%",
        "﹪": "%",
        "＊": "*",
        "／": "/",
        "＼": "\\",
        "｜": "|",
        "～": "~",
        "＾": "^",
        "＃": "#",
        "＄": "$",
        "＆": "&",
        "＠": "@",
        "＂": '"',
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "ˊ": "'",
        "⩽": "≤",
        "⩾": "≥",
        "∘": "°",
        "º": "°",
        "⋅": "·",
        "•": "·",
        "△": "Δ",
        "∑": "Σ",
        # Pinyin accents
        "ā": "a",
        "á": "a",
        "ǎ": "a",
        "à": "a",
        "ē": "e",
        "é": "e",
        "ě": "e",
        "è": "e",
        "ō": "o",
        "ó": "o",
        "ǒ": "o",
        "ò": "o",
        "ī": "i",
        "í": "i",
        "ǐ": "i",
        "ì": "i",
        "ū": "u",
        "ú": "u",
        "ǔ": "u",
        "ù": "u",
        "ü": "v",
        "ǘ": "v",
        "ǚ": "v",
        "ǜ": "v",
        "ń": "n",
        "ň": "n",
    }
)

# Strong OCR/confusable folding ONLY for recall_text
_RECALL_FOLD_MAP = str.maketrans(
    {
        "≈": "=",
        "×": "x",
        "·": "*",
        "²": "2",
        "³": "3",
        "ι": "i",
        "κ": "k",
        "Κ": "k",
        "μ": "u",
        "ν": "v",
        "ρ": "p",
        "Ρ": "p",
        "τ": "t",
        "χ": "x",
        "Χ": "x",
        "ω": "w",
        "Θ": "θ",
        "Π": "π",
    }
)


def _strip_html_safely(raw: str) -> str:
    text = _RE_SCRIPT_STYLE.sub(" ", raw)
    text = _RE_HTML_COMMENT.sub(" ", text)
    text = _RE_SUB_OPEN.sub("_", text)
    text = _RE_SUB_CLOSE.sub("", text)
    text = _RE_SUP_OPEN.sub("^", text)
    text = _RE_SUP_CLOSE.sub("", text)
    text = _RE_BLOCK_BREAK.sub(" ", text)
    text = _RE_HTML_TAG.sub("", text)
    text = html.unescape(text)
    # Handle malformed entities missing trailing semicolon from legacy OCR data
    text = (
        text.replace("&nbsp", " ")
        .replace("&lt", "<")
        .replace("&gt", ">")
        .replace("&ge", "≥")
        .replace("&le", "≤")
    )
    return text


def _normalize_latex_to_scoring(text: str) -> str:
    has_latex = "\\" in text
    # Collapse double backslashes from JSON/CSV escaped LaTeX (e.g. \\( ... \\))
    text = text.replace(r"\\", "\\")
    # Strip inline/display math delimiters
    text = text.replace(r"\(", "").replace(r"\)", "")
    text = text.replace(r"\[", "").replace(r"\]", "")
    text = text.replace("$$", "").replace("$", "")

    # Strip \begin{...} / \end{...} / \left / \right and matrix alignment '&'
    text = _RE_LATEX_ENV.sub(" ", text)
    text = text.replace(r"\&", " ").replace("&", " ")
    text = text.replace(r"\{", "__LBRACE__").replace(r"\}", "__RBRACE__")
    text = text.replace(r"\%", "%").replace(r"\#", "#").replace(r"\_", "_")
    text = _RE_NOT_EQ.sub("≠", text)
    text = _RE_NOT_IN.sub("∉", text)

    # Recursively expand nested \frac, \sqrt, ^{...}, _{...}, \mathbf{...}
    text = expand_latex_structures(text)

    # Replace known LaTeX symbols longest-first
    text = _RE_LATEX_SYMBOLS.sub(lambda m: _LATEX_SYMBOLS_RAW[m.group(0)], text)

    # LaTeX spacing commands (\, \; \: \! \ ) and matrix element spacing
    text = _RE_MATRIX_SPACE.sub("#", text)
    text = re.sub(r"\\[,;:! ]", " ", text)
    text = _RE_UNKNOWN_CMD.sub("", text)
    text = text.replace("\\", "")
    if has_latex:
        text = text.replace("{", "").replace("}", "")
    text = text.replace("__LBRACE__", "{").replace("__RBRACE__", "}")

    # Full-width normalization & dashes/blanks
    text = text.translate(_FULLWIDTH_MAP)
    text = _RE_DASH_RUN.sub(" ", text)
    text = _RE_MULTI_UNDERSCORE.sub("_", text)

    # Tighten spaces around math operators so "0< x<\pi" and "0 < x < π" match cleanly
    text = _RE_MATH_OP_SPACE.sub(r"\1", text)
    text = _RE_MULTI_WS.sub(" ", text).strip()
    return text


def _build_recall_text(scoring_text: str) -> str:
    text = scoring_text
    text = _RE_OPTION_PREFIX.sub(" ", text)
    text = text.translate(_RECALL_FOLD_MAP)
    text = text.replace("≤", "<=").replace("≥", ">=").replace("≠", "!=")
    text = text.lower()
    text = _RE_MULTI_WS.sub(" ", text).strip()
    return text


def normalize_question(raw_text: str) -> NormalizedQuestion:
    """Produce versioned dual-tier normalized texts and recall_hash."""
    if not raw_text or not raw_text.strip():
        empty_hash = hashlib.sha256(b"").hexdigest()
        return NormalizedQuestion(
            recall_text="",
            scoring_text="",
            recall_hash=empty_hash,
            norm_version=NORM_VERSION,
        )

    plain = _strip_html_safely(raw_text)
    scoring_text = _normalize_latex_to_scoring(plain)
    recall_text = _build_recall_text(scoring_text)
    recall_hash = hashlib.sha256(recall_text.encode("utf-8")).hexdigest()
    return NormalizedQuestion(
        recall_text=recall_text,
        scoring_text=scoring_text,
        recall_hash=recall_hash,
        norm_version=NORM_VERSION,
    )
