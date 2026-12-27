# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The live character/paragraph format snapshot at the caret or selection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from solidwriting.model.document import EmphasisMark, UnderlineStyle

__all__ = ["CurrentFormat"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrentFormat:
    """
    The character toggles (incl. the pending style) drive the ribbon's
    pressed-button state; the context flags (image/shape/table/SDT) drive
    which ribbon buttons and contextual tabs are enabled.
    """

    style_id: str | None
    font_family: str | None
    font_size_px: float | None
    line_height: float | None
    #: Character toggles at the caret (incl. the pending style) - drive the
    #: ribbon's pressed-button state.
    bold: bool
    italic: bool
    underline: bool
    strikethrough: bool
    highlight: bool
    superscript: bool
    subscript: bool
    #: Run-level Font-dialog state at the caret (incl. the pending style): the
    #: caps / small-caps / double-strike quick-toggle pressed state, plus the
    #: initial values the Font dialog reads back. Booleans default false; the
    #: rest are null when unset (inherit/OOXML-default).
    caps: bool
    small_caps: bool
    double_strikethrough: bool
    underline_style: UnderlineStyle | None
    underline_color: str | None
    position_px: float | None
    width_scale_pct: float | None
    letter_spacing_px: float | None
    kerning_min_px: float | None
    emphasis_mark: EmphasisMark | None
    outline: bool
    shadow: bool
    emboss: bool
    imprint: bool
    fit_text_px: float | None
    #: Paragraph alignment, and which list
    #: (if any) the caret paragraph is in.
    align: Literal["left", "center", "right", "justify"] | None
    #: Caret paragraph's base writing direction (RTL when w:bidi). None = mixed
    #:.
    direction: Literal["ltr", "rtl"] | None
    list_kind: Literal["bullet", "number"] | None
    #: Caret/selection context - drives which ribbon buttons are enabled.
    image_selected: bool
    #: A drawing shape is object-selected (gates the contextual Shape ribbon group).
    shape_selected: bool
    #: Two or more drawing shapes are selected (F5); the "Group" action is enabled.
    multiple_shapes_selected: bool
    #: The selected shape is a group container (F5); the "Ungroup" action is enabled.
    group_selected: bool
    in_table: bool
    in_content_control: bool
    #: Line-and-Page-Breaks flags on the covered paragraphs (
    #: ``para.keepNext`` / ``para.keepLines`` / ``para.page_break_before`` /
    #: ``para.widowControl``). Already resolved against each flag's absent
    #: rule, so they are plain "is it in force?" bits for the ribbon's
    #: pressed state. Defaulted so every construction site stays legal.
    keep_with_next: bool = False
    keep_lines_together: bool = False
    page_break_before: bool = False
    widow_control: bool = False
    in_equation: bool = False
    in_chart: bool = False
    in_diagram: bool = False
