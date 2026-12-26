# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Evaluate field instructions against document state."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite
from typing import Any, Final, Literal, cast

from unified_libs.table_formula import (
    FormulaTable,
    formula_instr,
)
from unified_libs.table_formula import (
    evaluate_field as evaluate_formula_field,
)

from solidwriting.model.document import (
    CharStyle,
    FieldSpec,
    FieldSpecDate,
    FieldSpecFormula,
    FieldSpecIf,
    FieldSpecNumPages,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    FieldSpecTime,
    IfOp,
    PageNumFmt,
    Run,
)
from solidwriting.model.fields import ParsedFieldInstruction, parse_field_instruction
from solidwriting.model.text import text_of_runs

__all__ = [
    "FieldEvalCtx",
    "FieldEvalRuns",
    "FieldEvalToken",
    "FieldEvalResult",
    "FormulaAnchor",
    "format_field_date",
    "evaluate_if",
    "evaluate_field",
    "parse_field_spec",
    "build_instruction",
    "field_name",
    "parse_field_instruction",
]


@dataclass(frozen=True, slots=True)
class FormulaAnchor:

    # The table view a FORMULA field reads, and the cell (array row/column) it
    # sits in - resolved by the editor from the caret or the field's own range.
    # Without one a formula has nothing to read, so it keeps its cached result.
    table: FormulaTable
    row: int
    col: int
    # Grid column of that cell - ABOVE/BELOW read down it; LEFT/RIGHT read the
    # row's cells in ARRAY order from ``col``.
    grid_col: int


@dataclass(frozen=True, slots=True)
class FieldEvalCtx:

    # "Now" for DATE/TIME - passed in so evaluation stays pure/deterministic.
    now: datetime
    # Resolve a REF cross-reference's bookmark to its current display text. Falls
    # back to the bookmark name when absent/unresolved.
    ref_text: Callable[[str], str | None] | None = None
    # Resolve a PAGEREF bookmark to its page number (needs layout). Absent → "?"
    # placeholder (refreshed with Update Field once layout is available).
    page_ref: Callable[[str], int | None] | None = None
    # Where a FORMULA field reads from - absent, it keeps its cached result.
    formula: Callable[[], FormulaAnchor | None] | None = None


@dataclass(frozen=True, slots=True)
class FieldEvalRuns:

    runs: tuple[Run, ...]
    kind: Literal["runs"] = "runs"


@dataclass(frozen=True, slots=True)
class FieldEvalToken:

    token: str
    kind: Literal["token"] = "token"


FieldEvalResult = FieldEvalRuns | FieldEvalToken

_MONTHS: Final[tuple[str, ...]] = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_DAYS: Final[tuple[str, ...]] = (
    "Sunday",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
)

_IF_OPS: Final[frozenset[str]] = frozenset({"=", "<>", "<", ">", "<=", ">="})


def format_field_date(d: datetime, fmt: str) -> str:
    """Format a date with a OOXML date picture.

    Supported tokens are ``yyyy``/``yy``, ``MMMM``/``MMM``/``MM``/``M``,
    ``dddd``/``ddd``/``dd``/``d``, ``HH``/``H``, ``hh``/``h``, ``mm``/``m``,
    ``ss``/``s`` and ``AM/PM``/``am/pm``; a quoted ``'literal'`` passes through.
    """

    def pad(n: int, w: int = 2) -> str:
        return str(n).zfill(w)

    h12 = ((d.hour + 11) % 12) + 1
    out: list[str] = []
    i = 0
    while i < len(fmt):
        if fmt[i] == "'":
            end = fmt.find("'", i + 1)
            if end < 0:
                out.append(fmt[i + 1 :])
                break
            out.append(fmt[i + 1 : end])
            i = end + 1
            continue
        rest = fmt[i:]
        if rest.startswith("yyyy"):
            out.append(pad(d.year, 4))
            i += 4
        elif rest.startswith("yy"):
            out.append(pad(d.year % 100))
            i += 2
        elif rest.startswith("MMMM"):
            out.append(_MONTHS[d.month - 1])
            i += 4
        elif rest.startswith("MMM"):
            out.append(_MONTHS[d.month - 1][:3])
            i += 3
        elif rest.startswith("MM"):
            out.append(pad(d.month))
            i += 2
        elif rest.startswith("M"):
            out.append(str(d.month))
            i += 1
        elif rest.startswith("dddd"):
            out.append(_DAYS[(d.weekday() + 1) % 7])  # getDay: Sunday = 0
            i += 4
        elif rest.startswith("ddd"):
            out.append(_DAYS[(d.weekday() + 1) % 7][:3])
            i += 3
        elif rest.startswith("dd"):
            out.append(pad(d.day))
            i += 2
        elif rest.startswith("d"):
            out.append(str(d.day))
            i += 1
        elif rest.startswith("HH"):
            out.append(pad(d.hour))
            i += 2
        elif rest.startswith("H"):
            out.append(str(d.hour))
            i += 1
        elif rest.startswith("hh"):
            out.append(pad(h12))
            i += 2
        elif rest.startswith("h"):
            out.append(str(h12))
            i += 1
        elif rest.startswith("mm"):
            out.append(pad(d.minute))
            i += 2
        elif rest.startswith("m"):
            out.append(str(d.minute))
            i += 1
        elif rest.startswith("ss"):
            out.append(pad(d.second))
            i += 2
        elif rest.startswith("s"):
            out.append(str(d.second))
            i += 1
        elif rest.startswith("AM/PM"):
            out.append("AM" if d.hour < 12 else "PM")
            i += 5
        elif rest.startswith("am/pm"):
            out.append("am" if d.hour < 12 else "pm")
            i += 5
        else:
            out.append(fmt[i])
            i += 1
    return "".join(out)


# Numeric literal forms a field operand can carry (None = not a number).
_DECIMAL_RE: Final = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_RADIX_RE: Final = re.compile(
    r"[+-]?0[xX][0-9a-fA-F]+|[+-]?0[bB][01]+|[+-]?0[oO][0-7]+"
)


def _parse_number(s: str) -> float | None:
    """Parse decimal, hexadecimal, binary or octal literals; None when invalid."""
    t = s.strip()
    if _DECIMAL_RE.fullmatch(t):
        return float(t)  # a huge exponent becomes infinity; the caller checks
    if _RADIX_RE.fullmatch(t):
        return float(int(t, 0))
    return None


def _compare_pair(x: Any, y: Any, op: IfOp) -> bool:
    if op == "=":
        return bool(x == y)
    if op == "<>":
        return bool(x != y)
    if op == "<":
        return bool(x < y)
    if op == ">":
        return bool(x > y)
    if op == "<=":
        return bool(x <= y)
    return bool(x >= y)


def _compare(a: str, op: IfOp, b: str) -> bool:
    na = _parse_number(a)
    nb = _parse_number(b)
    if (
        a.strip() != ""
        and b.strip() != ""
        and na is not None
        and nb is not None
        and isfinite(na)
        and isfinite(nb)
    ):
        return _compare_pair(na, nb, op)
    return _compare_pair(a, b, op)


def evaluate_if(spec: FieldSpecIf) -> tuple[Run, ...]:
    runs = (
        spec.true_runs
        if _compare(spec.operand_a, spec.op, spec.operand_b)
        else spec.false_runs
    )
    return tuple(Run(text=r.text, style=r.style) for r in runs)


def _num_fmt_token(f: PageNumFmt | None) -> str:
    return f":{f}" if f is not None and f != "arabic" else ""


def _num_fmt_switch(f: PageNumFmt | None) -> str:
    if f == "roman":
        return " \\* roman"
    if f == "Roman":
        return " \\* ROMAN"
    if f == "alpha":
        return " \\* alphabetic"
    if f == "Alpha":
        return " \\* ALPHABETIC"
    return ""


def evaluate_field(spec: FieldSpec, base_style: CharStyle, ctx: FieldEvalCtx) -> FieldEvalResult:
    """
    ``base_style`` styles DATE/TIME/REF text.
    """
    match spec.type:
        case "PAGE":
            return FieldEvalToken(token=f"{{page{_num_fmt_token(spec.num_fmt)}}}")
        case "NUMPAGES":
            return FieldEvalToken(token="{pages}")
        case "DATE" | "TIME":
            text = format_field_date(ctx.now, spec.format)
            return FieldEvalRuns(runs=(Run(text=text, style=replace(base_style)),))
        case "IF":
            return FieldEvalRuns(runs=evaluate_if(spec))
        case "REF":
            resolved = ctx.ref_text(spec.bookmark) if ctx.ref_text is not None else None
            text = spec.bookmark if resolved is None else resolved
            return FieldEvalRuns(runs=(Run(text=text, style=replace(base_style)),))
        case "PAGEREF":
            page = ctx.page_ref(spec.bookmark) if ctx.page_ref is not None else None
            text = "?" if page is None else str(page)
            return FieldEvalRuns(runs=(Run(text=text, style=replace(base_style)),))
        case "FORMULA":
            anchor = ctx.formula() if ctx.formula is not None else None
            if anchor is None:
                # No table to read (a field moved out of one, or one built
                # outside the editor): show what OOXML cached, as OOXML does when
                # it does not refresh a field on open.
                return FieldEvalRuns(
                    runs=(Run(text=spec.result, style=replace(base_style)),)
                )
            text = evaluate_formula_field(
                anchor.table, anchor.row, anchor.col, spec.formula
            )
            return FieldEvalRuns(runs=(Run(text=text, style=replace(base_style)),))
    raise AssertionError(f"unhandled field spec: {spec!r}")


# --- spec ⇄ instruction --------------------------------------------------------


def _num_fmt_from_instr(raw: str) -> PageNumFmt | None:
    if re.search(r"\\\*\s*ROMAN\b", raw):
        return "Roman"
    if re.search(r"\\\*\s*roman\b", raw):
        return "roman"
    if re.search(r"\\\*\s*ALPHABETIC\b", raw):
        return "Alpha"
    if re.search(r"\\\*\s*alphabetic\b", raw):
        return "alpha"
    return None


def _at_format(raw: str) -> str | None:
    m = re.search(r'\\@\s*"([^"]*)"', raw)
    if m is not None:
        return m.group(1)
    m = re.search(r"\\@\s*(\S+)", raw)
    return m.group(1) if m is not None else None


def parse_field_spec(parsed: ParsedFieldInstruction, base_style: CharStyle) -> FieldSpec | None:
    """
    Parse a built-in field instruction into a typed spec, or ``None`` (custom /
    unsupported / unparseable). IF result runs use ``base_style`` (plain text).
    """
    name = parsed.name
    if name == "PAGE":
        return FieldSpecPage(num_fmt=_num_fmt_from_instr(parsed.raw))
    if name == "NUMPAGES":
        return FieldSpecNumPages(num_fmt=_num_fmt_from_instr(parsed.raw))
    if name == "DATE":
        fmt = _at_format(parsed.raw)
        return FieldSpecDate(format="M/d/yyyy" if fmt is None else fmt)
    if name == "TIME":
        fmt = _at_format(parsed.raw)
        return FieldSpecTime(format="h:mm AM/PM" if fmt is None else fmt)
    if name == "IF":
        args = parsed.args

        def arg(i: int) -> str | None:
            return args[i] if i < len(args) else None

        operand_a, op, operand_b = arg(0), arg(1), arg(2)
        true_text, false_text = arg(3), arg(4)
        if operand_a is None or op is None or operand_b is None or op not in _IF_OPS:
            return None
        return FieldSpecIf(
            operand_a=operand_a,
            op=cast(IfOp, op),
            operand_b=operand_b,
            true_runs=(Run(text=true_text or "", style=replace(base_style)),),
            false_runs=(Run(text=false_text or "", style=replace(base_style)),),
        )
    if name in ("REF", "PAGEREF"):
        # First non-switch argument is the target bookmark (` REF intro \h `).
        bookmark = next((a for a in parsed.args if not a.startswith("\\")), None)
        if not bookmark:
            return None
        if name == "REF":
            return FieldSpecRef(bookmark=bookmark)
        return FieldSpecPageRef(bookmark=bookmark)
    if name.startswith("="):
        # A table formula: OOXML's "keyword" IS the formula, so the first
        # instruction token already starts with `=` and the rest of the raw
        # instruction (a `\#` numeric picture) rides along verbatim.
        return FieldSpecFormula(formula=formula_instr(parsed.raw))
    return None


def build_instruction(spec: FieldSpec) -> str:
    """Build the field instruction string for a parsed field spec."""
    match spec.type:
        case "PAGE":
            return f" PAGE{_num_fmt_switch(spec.num_fmt)} \\* MERGEFORMAT "
        case "NUMPAGES":
            return " NUMPAGES \\* MERGEFORMAT "
        case "DATE":
            return f' DATE \\@ "{spec.format}" '
        case "TIME":
            return f' TIME \\@ "{spec.format}" '
        case "IF":
            return (
                f" IF {spec.operand_a} {spec.op} {spec.operand_b} "
                f'"{text_of_runs(spec.true_runs)}" "{text_of_runs(spec.false_runs)}" '
            )
        case "REF":
            return f" REF {spec.bookmark} \\h "
        case "PAGEREF":
            return f" PAGEREF {spec.bookmark} \\h "
        case "FORMULA":
            # The formula IS the instruction; formula_instr keeps it canonical
            # and carries its \# numeric picture through unchanged.
            return formula_instr(spec.formula)
    raise AssertionError(f"unhandled field spec: {spec!r}")


def field_name(spec: FieldSpec) -> str:
    """
    The field keyword OOXML would put on the first instruction token. Every spec
    but FORMULA names itself with its ``type``; a formula's keyword is the
    formula, which is what ``parse_field_instruction`` computes for it.
    """
    if spec.type == "FORMULA":
        return parse_field_instruction(spec.formula).name
    return spec.type
