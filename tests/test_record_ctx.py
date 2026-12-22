# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.record_ctx`` - the op-stream normalization contract."""

from __future__ import annotations

from solidwriting.ui.record_ctx import (
    IMAGE_MARKER,
    RecordingPaintSurface,
    norm_number,
    norm_string,
    norm_value,
)

# --- norm_number (half-up rounding at 1e-4) ------------------------------------


def test_rounds_to_four_decimals_half_toward_plus_infinity() -> None:
    assert norm_number(1.23456) == 1.2346
    assert norm_number(1.23444) == 1.2344
    # Exact .5 on the 1e-4 grid rounds UP (half-up rounding), never banker's rounding.
    assert norm_number(0.00005) == 0.0001
    assert norm_number(0.00025) == 0.0003  # banker's would give 0.0002


def test_collapses_negative_zero() -> None:
    """Collapses negative zero."""
    assert norm_number(-0.0) == 0.0
    assert norm_number(-0.000009) == 0.0


def test_leaves_integers_and_clean_values_alone() -> None:
    assert norm_number(0.0) == 0.0
    assert norm_number(816.0) == 816.0
    assert norm_number(1.5) == 1.5


# --- norm_string (px-token canonicalization) --------------------------------


def test_canonicalizes_px_tokens_for_the_recorded_stream() -> None:
    assert norm_string("16.0px Georgia") == "16px Georgia"
    assert norm_string("0.0px") == "0px"
    assert norm_string("10.55556px") == "10.5556px"
    assert norm_string("9px 'Segoe UI', sans-serif") == "9px 'Segoe UI', sans-serif"


def test_only_touches_px_tokens_inside_strings() -> None:
    assert norm_string("bold 12.5px/1.4 serif") == "bold 12.5px/1.4 serif"
    assert norm_string("#fff") == "#fff"
    assert norm_string("1.4") == "1.4"


# --- norm_value -------------------------------------------------------------


def test_bools_none_and_ints_pass_through_exactly() -> None:
    assert norm_value(True) is True
    assert norm_value(False) is False
    assert norm_value(None) is None
    assert norm_value(7) == 7


def test_floats_and_strings_normalize_and_become_json_lists() -> None:
    assert norm_value(1.23456) == 1.2346
    assert norm_value("16.0px x") == "16px x"
    assert norm_value((4.0, 3.0)) == [4, 3]  # tuples record as JSON arrays


def test_any_other_object_records_as_the_image_marker() -> None:
    """The draw_image handle (a live bitmap) can't cross the JSON seam."""
    assert norm_value(object()) == IMAGE_MARKER == "<image>"
    assert norm_value(IMAGE_MARKER) == IMAGE_MARKER  # already normalized


# --- RecordingPaintSurface ------------------------------------------------------


def test_property_writes_record_and_read_back() -> None:
    ctx = RecordingPaintSurface()
    ctx.fill_style = "#fff"
    ctx.font = "16.0px Georgia"  # raw state kept, canonical form recorded
    assert ctx.ops == [
        ["set", "fill_style", "#fff"],
        ["set", "font", "16px Georgia"],
    ]
    assert ctx.fill_style == "#fff"
    assert ctx.font == "16.0px Georgia"


def test_method_calls_record_kind_name_and_normalized_args() -> None:
    ctx = RecordingPaintSurface()
    ctx.save()
    ctx.fill_rect(0, 0, 10.000009, 20)
    ctx.set_line_dash((4, 3))
    ctx.restore()
    assert ctx.ops == [
        ["call", "save"],
        ["call", "fill_rect", 0, 0, 10, 20],
        ["call", "set_line_dash", [4, 3]],
        ["call", "restore"],
    ]


def test_filltext_records_only_the_arguments_passed() -> None:
    """Arity: fill_text(t, x, y) vs fill_text(t, x, y, max_width)."""
    ctx = RecordingPaintSurface()
    ctx.fill_text("hi", 1, 2)
    ctx.fill_text("hi", 1, 2, 30)
    assert ctx.ops == [
        ["call", "fill_text", "hi", 1, 2],
        ["call", "fill_text", "hi", 1, 2, 30],
    ]


def test_measuretext_records_the_call_and_answers_from_the_current_font() -> None:
    ctx = RecordingPaintSurface()
    ctx.font = "16.0px Georgia"
    m = ctx.measure_text("abc")
    assert ctx.ops == [
        ["set", "font", "16px Georgia"],
        ["call", "measure_text", "abc"],
    ]
    assert m.width == 3 * 16 * 0.5  # u16_len x size x 0.5
    assert m.font_bounding_box_ascent == 16 * 0.8
    assert m.font_bounding_box_descent == 16 * 0.2


def test_measuretext_counts_emoji_as_two_utf16_units() -> None:
    """Strings are UTF-16 units: U+1F600 measures as 2 (layout contract)."""
    ctx = RecordingPaintSurface()
    ctx.font = "20px x"
    assert ctx.measure_text("\U0001f600").width == 2 * 20 * 0.5
    assert ctx.measure_text("ab").width == 2 * 20 * 0.5


def test_measuretext_defaults_to_16px_before_any_font_set() -> None:
    ctx = RecordingPaintSurface()
    assert ctx.measure_text("x").width == 16 * 0.5
