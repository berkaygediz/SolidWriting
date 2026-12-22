# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for field evaluation."""

from __future__ import annotations

from datetime import datetime

import pytest

from solidwriting.model.document import (
    CharStyle,
    FieldSpec,
    FieldSpecDate,
    FieldSpecIf,
    FieldSpecNumPages,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    IfOp,
    Run,
)
from solidwriting.model.field_eval import (
    FieldEvalCtx,
    FieldEvalRuns,
    FieldEvalToken,
    build_instruction,
    evaluate_field,
    evaluate_if,
    format_field_date,
    parse_field_spec,
)
from solidwriting.model.fields import parse_field_instruction

CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
NOW = datetime(2026, 6, 16, 14, 9, 7)
CTX = FieldEvalCtx(now=NOW)


def if_spec(operand_a: str, op: IfOp, operand_b: str) -> FieldSpecIf:
    return FieldSpecIf(
        operand_a=operand_a,
        op=op,
        operand_b=operand_b,
        true_runs=(Run(text="YES", style=CHAR),),
        false_runs=(Run(text="no", style=CHAR),),
    )


def round_trip(spec: FieldSpec) -> FieldSpec | None:
    return parse_field_spec(parse_field_instruction(build_instruction(spec)), CHAR)


# ---------------------------------------------------------------------------


def test_formats_a_word_at_picture() -> None:
    assert format_field_date(NOW, "M/d/yyyy") == "6/16/2026"
    assert format_field_date(NOW, "MM/dd/yy") == "06/16/26"
    assert format_field_date(NOW, "dddd, MMMM d, yyyy") == "Tuesday, June 16, 2026"
    assert format_field_date(NOW, "h:mm AM/PM") == "2:09 PM"
    assert format_field_date(NOW, "HH:mm:ss") == "14:09:07"
    assert format_field_date(NOW, "'Year' yyyy") == "Year 2026"


# ---------------------------------------------------------------------------


def test_page_numpages_yield_tokens_with_format_suffix() -> None:
    assert evaluate_field(FieldSpecPage(), CHAR, CTX) == FieldEvalToken(token="{page}")
    assert evaluate_field(FieldSpecPage(num_fmt="roman"), CHAR, CTX) == FieldEvalToken(
        token="{page:roman}"
    )
    assert evaluate_field(FieldSpecNumPages(), CHAR, CTX) == FieldEvalToken(token="{pages}")


def test_date_materializes_a_run() -> None:
    r = evaluate_field(FieldSpecDate(format="M/d/yyyy"), CHAR, CTX)
    assert r == FieldEvalRuns(runs=(Run(text="6/16/2026", style=CHAR),))


def test_ref_resolves_bookmarked_text_else_the_bookmark_name() -> None:
    resolving = FieldEvalCtx(now=NOW, ref_text=lambda bookmark: "the intro")
    assert evaluate_field(FieldSpecRef(bookmark="intro"), CHAR, resolving) == FieldEvalRuns(
        runs=(Run(text="the intro", style=CHAR),)
    )
    assert evaluate_field(FieldSpecRef(bookmark="intro"), CHAR, CTX) == FieldEvalRuns(
        runs=(Run(text="intro", style=CHAR),)
    )

    falling = FieldEvalCtx(now=NOW, ref_text=lambda bookmark: None)
    assert evaluate_field(FieldSpecRef(bookmark="intro"), CHAR, falling) == FieldEvalRuns(
        runs=(Run(text="intro", style=CHAR),)
    )


def test_pageref_resolves_page_else_question_placeholder() -> None:
    resolving = FieldEvalCtx(now=NOW, page_ref=lambda bookmark: 4)
    assert evaluate_field(FieldSpecPageRef(bookmark="intro"), CHAR, resolving) == (
        FieldEvalRuns(runs=(Run(text="4", style=CHAR),))
    )
    assert evaluate_field(FieldSpecPageRef(bookmark="intro"), CHAR, CTX) == (
        FieldEvalRuns(runs=(Run(text="?", style=CHAR),))
    )


# ---------------------------------------------------------------------------


def test_numeric_comparison() -> None:
    assert evaluate_if(if_spec("2", ">", "1"))[0].text == "YES"
    assert evaluate_if(if_spec("2", "<", "1"))[0].text == "no"
    assert evaluate_if(if_spec("3", "=", "3"))[0].text == "YES"
    assert evaluate_if(if_spec("3", "<>", "3"))[0].text == "no"


def test_string_comparison_when_not_both_numeric() -> None:
    assert evaluate_if(if_spec("apple", "<", "banana"))[0].text == "YES"
    assert evaluate_if(if_spec("x", "=", "x"))[0].text == "YES"
    # The numeric parser trims whitespace: " 3 " parses numeric → equality, not string.
    assert evaluate_if(if_spec(" 3 ", "=", "3"))[0].text == "YES"
    assert evaluate_if(if_spec("10 apples", "<", "9 apples"))[0].text == "YES"


def test_returns_cloned_runs_no_spec_mutation() -> None:
    s = if_spec("1", "=", "1")
    out = evaluate_if(s)
    assert out[0] is not s.true_runs[0]  
    assert out[0].text == "YES"
    assert s.true_runs[0].text == "YES"  # the spec is untouched (frozen in Python)


# ---------------------------------------------------------------------------


def test_page_with_roman_format() -> None:
    assert round_trip(FieldSpecPage(num_fmt="roman")) == FieldSpecPage(num_fmt="roman")


@pytest.mark.parametrize("fmt", ["roman", "Roman", "alpha", "Alpha"])
def test_page_num_fmt_switch_round_trips(fmt: str) -> None:
    assert round_trip(FieldSpecPage(num_fmt=fmt)) == FieldSpecPage(num_fmt=fmt)


def test_date_format() -> None:
    assert round_trip(FieldSpecDate(format="MMMM d, yyyy")) == FieldSpecDate(
        format="MMMM d, yyyy"
    )


def test_if_operands_op_and_text_branches() -> None:
    spec: FieldSpec = FieldSpecIf(
        operand_a="5",
        op=">=",
        operand_b="3",
        true_runs=(Run(text="big", style=CHAR),),
        false_runs=(Run(text="small", style=CHAR),),
    )
    r = round_trip(spec)
    assert isinstance(r, FieldSpecIf)
    assert [r.operand_a, r.op, r.operand_b] == ["5", ">=", "3"]
    assert r.true_runs[0].text == "big"
    assert r.false_runs[0].text == "small"


def test_ref_pageref_cross_reference_to_a_bookmark() -> None:
    assert round_trip(FieldSpecRef(bookmark="intro")) == FieldSpecRef(bookmark="intro")
    assert round_trip(FieldSpecPageRef(bookmark="Chapter1")) == FieldSpecPageRef(
        bookmark="Chapter1"
    )
    # The bookmark is read past the \h switch either order.
    assert parse_field_spec(parse_field_instruction(" REF intro \\h "), CHAR) == (
        FieldSpecRef(bookmark="intro")
    )


def test_custom_field_yields_no_spec() -> None:
    assert parse_field_spec(parse_field_instruction(' MYCHART "x" '), CHAR) is None
