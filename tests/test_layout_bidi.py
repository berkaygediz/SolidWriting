# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the pure-unit bidi helpers: visual order, levels, and alignment."""

from __future__ import annotations

from solidwriting.layout.bidi import (
    base_level_for,
    effective_align,
    has_rtl_chars,
    levels_for,
    visual_order,
)


class TestVisualOrder:

    def test_leaves_all_ltr_line_in_logical_order(self) -> None:
        assert list(visual_order([0, 0, 0])) == [0, 1, 2]

    def test_reverses_pure_rtl_run(self) -> None:
        assert list(visual_order([1, 1, 1])) == [2, 1, 0]

    def test_keeps_ltr_island_upright_inside_rtl(self) -> None:
        # [1,1,2]: level2 run {2} reversed (single), then level>=1 run
        # {0,1,2} reversed.
        assert list(visual_order([1, 1, 2])) == [2, 1, 0]

    def test_flips_two_rtl_words_keeps_embedded_ltr_readable(self) -> None:
        # "heb1 LTR heb2" as single-char items at levels [1,2,1] → [2,1,0]
        assert list(visual_order([1, 2, 1])) == [2, 1, 0]


class TestLevelsForBaseDirection:

    def test_returns_none_for_all_ltr_text_under_ltr_base(self) -> None:
        assert levels_for("hello world", 0) is None

    def test_marks_hebrew_runs_rtl_under_ltr_base(self) -> None:
        lv = levels_for("ab אב", 0)
        assert lv is not None
        assert lv[0] == 0  # 'a' LTR
        assert lv[3] & 1 == 1  # aleph RTL

    def test_honours_explicit_rtl_base_with_latin_first(self) -> None:
        # Explicit base-level override: 'A' first, but the base is forced RTL.
        lv = levels_for("Aא", 1)
        assert lv is not None
        assert lv[1] & 1 == 1  # aleph stays RTL

    def test_base_level_for_maps_direction(self) -> None:
        assert base_level_for("rtl") == 1
        assert base_level_for("ltr") == 0
        assert base_level_for(None) == 0

    def test_has_rtl_chars_detects_hebrew_arabic_only(self) -> None:
        assert has_rtl_chars("hello") is False
        assert has_rtl_chars("שלום") is True
        assert has_rtl_chars("مرحبا") is True


class TestEffectiveAlign:

    def test_swaps_left_right_under_rtl(self) -> None:
        assert effective_align("left", "rtl") == "right"
        assert effective_align("right", "rtl") == "left"
        assert effective_align("center", "rtl") == "center"
        assert effective_align("justify", "rtl") == "justify"

    def test_noop_under_ltr(self) -> None:
        assert effective_align("left", "ltr") == "left"
        assert effective_align("left", None) == "left"
