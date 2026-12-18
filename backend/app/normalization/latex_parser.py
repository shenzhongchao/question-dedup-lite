"""Brace-depth LaTeX structure expander for nested fractions, roots, and scripts."""

from __future__ import annotations


def _skip_ws(text: str, idx: int) -> int:
    n = len(text)
    while idx < n and text[idx].isspace():
        idx += 1
    return idx


def _read_braced(text: str, idx: int) -> tuple[str, int] | None:
    """Read a balanced {...} group starting at idx; returns (inner, next_idx) or None."""
    n = len(text)
    idx = _skip_ws(text, idx)
    if idx >= n or text[idx] != "{":
        return None
    depth = 0
    start = idx + 1
    i = idx
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    # Unclosed brace: return remainder gracefully
    return text[start:], n


def _read_bracketed(text: str, idx: int) -> tuple[str, int] | None:
    """Read an optional [...] group starting at idx; returns (inner, next_idx) or None."""
    n = len(text)
    idx = _skip_ws(text, idx)
    if idx >= n or text[idx] != "[":
        return None
    depth = 0
    start = idx + 1
    i = idx
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[start:i], i + 1
        i += 1
    return None


def _needs_parens(expr: str) -> bool:
    """Whether a sub-expression should be wrapped in parentheses for clarity."""
    s = expr.strip()
    if len(s) <= 1:
        return False
    if s.startswith("(") and s.endswith(")"):
        return False
    if s.startswith("|") and s.endswith("|") and s.count("|") == 2:
        return False
    return any(op in s for op in ("+", "-", "/", " "))


def _match_command(text: str, idx: int, commands: tuple[str, ...]) -> tuple[str, int] | None:
    for cmd in commands:
        end = idx + len(cmd)
        if text.startswith(cmd, idx):
            if end < len(text) and text[end].isalpha():
                continue
            return cmd, end
    return None


_FRAC_COMMANDS = (r"\dfrac", r"\tfrac", r"\cfrac", r"\frac")
_SQRT_COMMANDS = (r"\sqrt", r"\surd")
_UNWRAP_COMMANDS = (
    r"\operatorname",
    r"\mathbf",
    r"\mathrm",
    r"\mathit",
    r"\mathcal",
    r"\mathbb",
    r"\mathsf",
    r"\textbf",
    r"\textit",
    r"\textrm",
    r"\text",
    r"\mbox",
    r"\hbox",
    r"\boxed",
)


def expand_latex_structures(text: str) -> str:
    """Recursively expand nested \\frac, \\sqrt, ^{...}, _{...}, and text wrappers."""
    out: list[str] = []
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]

        # Superscript / subscript with braces: a^{2} -> a^2, x_{1} -> x_1
        if ch in ("^", "_"):
            braced = _read_braced(text, i + 1)
            if braced is not None:
                inner, next_i = braced
                expanded = expand_latex_structures(inner).strip()
                out.append(f"{ch}{expanded}")
                i = next_i
                continue
            out.append(ch)
            i += 1
            continue

        if ch == "\\":
            # \frac{num}{den} / \dfrac{num}{den}
            m_frac = _match_command(text, i, _FRAC_COMMANDS)
            if m_frac is not None:
                _, after_cmd = m_frac
                first = _read_braced(text, after_cmd)
                if first is not None:
                    num_raw, after_first = first
                    second = _read_braced(text, after_first)
                    if second is not None:
                        den_raw, after_second = second
                        num = expand_latex_structures(num_raw).strip()
                        den = expand_latex_structures(den_raw).strip()
                        if _needs_parens(num):
                            num = f"({num})"
                        if _needs_parens(den):
                            den = f"({den})"
                        out.append(f"{num}/{den}")
                        i = after_second
                        continue

            # \sqrt[n]{expr} or \sqrt{expr}
            m_sqrt = _match_command(text, i, _SQRT_COMMANDS)
            if m_sqrt is not None:
                _, after_cmd = m_sqrt
                opt = _read_bracketed(text, after_cmd)
                degree = ""
                cursor = after_cmd
                if opt is not None:
                    degree = expand_latex_structures(opt[0]).strip()
                    cursor = opt[1]
                body = _read_braced(text, cursor)
                if body is not None:
                    inner, next_i = body
                    expanded = expand_latex_structures(inner).strip()
                    if _needs_parens(expanded):
                        expanded = f"({expanded})"
                    prefix = f"{degree}√" if degree else "√"
                    out.append(f"{prefix}{expanded}")
                    i = next_i
                    continue
                out.append(f"{degree}√" if degree else "√")
                i = cursor
                continue

            # \overrightarrow{AB} -> →AB, \overline{AB} -> ¯AB, \underline{x} -> _x
            m_vec = _match_command(text, i, (r"\overrightarrow", r"\vec"))
            if m_vec is not None:
                _, after_cmd = m_vec
                body = _read_braced(text, after_cmd)
                if body is not None:
                    inner, next_i = body
                    out.append(f"→{expand_latex_structures(inner).strip()}")
                    i = next_i
                    continue

            # Wrapper commands that just unwrap their braced content
            m_unwrap = _match_command(text, i, _UNWRAP_COMMANDS)
            if m_unwrap is not None:
                _, after_cmd = m_unwrap
                body = _read_braced(text, after_cmd)
                if body is not None:
                    inner, next_i = body
                    out.append(expand_latex_structures(inner))
                    i = next_i
                    continue

        out.append(ch)
        i += 1

    return "".join(out)
