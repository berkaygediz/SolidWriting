# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the default typography factories."""

from __future__ import annotations

from solidwriting.model.defaults import (
    DEFAULT_CHAR_STYLE,
    DEFAULT_PARA_STYLE,
    EditorTypography,
    make_default_char_style,
    make_default_para_style,
)
from solidwriting.model.stylesheet import default_stylesheet, make_default_stylesheet, style_by_id


class TestDefaultTypographyFactories:
    def test_zero_arg_factories_equal_exported_constants(self) -> None:
        assert make_default_char_style() == DEFAULT_CHAR_STYLE
        assert make_default_para_style() == DEFAULT_PARA_STYLE

    def test_applies_char_overrides_without_touching_other_fields(self) -> None:
        c = make_default_char_style(
            EditorTypography(
                font_family="Times New Roman, serif",
                font_size_px=14.0,
                color="#111111",
            )
        )
        assert c.font_family == "Times New Roman, serif"
        assert c.font_size_px == 14.0
        assert c.color == "#111111"
        # Untouched flags stay at the built-in defaults.
        assert c.bold is False
        assert c.underline is False

    def test_applies_paragraph_line_height_override(self) -> None:
        assert make_default_para_style(EditorTypography(line_height=2.0)).line_height == 2.0
        assert make_default_para_style().line_height == 1.5


class TestMakeDefaultStylesheet:
    def test_zero_arg_reproduces_default_stylesheet(self) -> None:
        assert make_default_stylesheet() == default_stylesheet()

    def test_overrides_normal_body_font_size_color(self) -> None:
        sheet = make_default_stylesheet(
            EditorTypography(
                font_family="Times New Roman, serif",
                font_size_px=14.0,
                color="#101010",
            )
        )
        normal = style_by_id(sheet, "Normal")
        assert normal is not None
        assert normal.char["font_family"] == "Times New Roman, serif"
        assert normal.char["font_size_px"] == 14.0
        assert normal.char["color"] == "#101010"

    def test_retargets_heading_font_family_but_keeps_heading_sizes(self) -> None:
        sheet = make_default_stylesheet(EditorTypography(heading_font_family="Calibri, sans-serif"))
        title = style_by_id(sheet, "Title")
        heading1 = style_by_id(sheet, "Heading1")
        normal = style_by_id(sheet, "Normal")
        assert title is not None and heading1 is not None and normal is not None
        assert title.char["font_family"] == "Calibri, sans-serif"
        assert heading1.char["font_family"] == "Calibri, sans-serif"
        assert heading1.char["font_size_px"] == 24.0
        # Body font is independent of the heading font.
        assert normal.char["font_family"] == "Georgia, serif"
