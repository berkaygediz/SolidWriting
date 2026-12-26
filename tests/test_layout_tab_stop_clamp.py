# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A right/center/decimal tab stop past the content edge clamps to it.

OOXML clamps a right tab stop that lands beyond the right content edge back to
that edge, so a footer's 624px right tab in a narrower body still ends at the
edge instead of wrapping into narrow slices ("Page 1 of" / "797").

schema sample (a reference schema document) ships exactly this: the
footer paragraph carries a 624px right tab while the body is only 576.4px
wide, and the page-number piece wrapped onto a second line."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TabStop,
)

# schema sample's real geometry: 816x1056 page, 119.8px side margins -> 576.4px body.
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=119.8, bottom=96, left=119.8),
)
CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
BODY_WIDTH = 576.4


def _doc(*blocks: Block) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def _para(text: str, tab_stops: tuple[TabStop, ...]) -> Paragraph:
    return Paragraph(
        id="footer-1",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(PARA, tab_stops=tab_stops),
    )


def _lines(doc: Document):
    tree = create_layout_engine().layout(doc)
    return [ln for pg in tree.pages for pb in pg.blocks for ln in pb.lines]


def test_right_tab_stop_past_the_content_edge_clamps_to_the_edge():
    """A right tab stop past the content edge clamps to the edge (no wrap)."""
    # 624px right tab (schema sample's footer stop) inside a 576.4px body.
    lines = _lines(
        _doc(
            _para(
                "Standards Track\tPage 1 of 797",
                (TabStop(pos_px=624, align="right"),),
            )
        )
    )
    assert len(lines) == 1, f"expected one line, got {len(lines)}"

    frags = lines[0].fragments
    assert [f.text for f in frags] == ["Standards Track", "Page 1 of 797"]

    # the right-aligned piece ends at the CONTENT EDGE, not at the 624px stop.
    last = frags[-1]
    assert last.x + last.width == pytest.approx(BODY_WIDTH, abs=0.5)
    # …and the tab arrow runs from the pre-tab text to the clamped stop.
    assert lines[0].tab_arrows is not None
    assert lines[0].tab_arrows[0].x2 == pytest.approx(last.x, abs=0.5)


def test_left_tab_stop_past_the_content_edge_is_not_clamped():
    """A LEFT tab stop past the content edge keeps its position (no clamp)."""
    # OOXML does not clamp a left tab; the piece simply starts at the stop and
    # wraps normally, so this locks the clamp to right/center/decimal only.
    lines = _lines(_doc(_para("Left\tRight", (TabStop(pos_px=700, align="left"),))))
    # the left stop is honoured as-is, so the piece wraps to a second line.
    assert len(lines) == 2, f"expected two lines, got {len(lines)}"
    assert lines[0].fragments[-1].x == pytest.approx(700, abs=0.5)
