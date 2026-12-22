# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Default values for document and style records."""


from __future__ import annotations

from dataclasses import dataclass

from solidwriting.model.document import CharStyle, ParaStyle

__all__ = [
    "EditorTypography",
    "make_default_char_style",
    "make_default_para_style",
    "DEFAULT_CHAR_STYLE",
    "DEFAULT_PARA_STYLE",
]


@dataclass(frozen=True, slots=True)
class EditorTypography:

    # Body (Normal) font family, e.g. "Times New Roman, serif".
    font_family: str | None = None
    # Body font size in px (96 dpi).
    font_size_px: float | None = None
    color: str | None = None
    # Default paragraph line height (multiplier).
    line_height: float | None = None
    # Heading font family (Title/Heading1/Heading2). None = keep the built-in.
    heading_font_family: str | None = None


def make_default_char_style(t: EditorTypography | None = None) -> CharStyle:
    typography = t if t is not None else EditorTypography()
    return CharStyle(
        font_family=(
            "Georgia, serif" if typography.font_family is None else typography.font_family
        ),
        font_size_px=16.0 if typography.font_size_px is None else typography.font_size_px,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#202124" if typography.color is None else typography.color,
    )


def make_default_para_style(t: EditorTypography | None = None) -> ParaStyle:
    typography = t if t is not None else EditorTypography()
    return ParaStyle(
        align="left",
        line_height=1.5 if typography.line_height is None else typography.line_height,
        space_before_px=0.0,
        space_after_px=12.0,
        indent_first_line_px=0.0,
        indent_left_px=0.0,
    )


DEFAULT_CHAR_STYLE: CharStyle = make_default_char_style()

DEFAULT_PARA_STYLE: ParaStyle = make_default_para_style()
