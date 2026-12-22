# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    FieldDef,
    FieldSpecNumPages,
    ImageAnchor,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

CHAR = CharStyle(
    font_family="Georgia", font_size_px=14, bold=False, italic=False,
    underline=False, strikethrough=False, color="#000000",
)
STYLE = ParaStyle(
    align="left", line_height=1.4, space_before_px=0, space_after_px=4,
    indent_first_line_px=0, indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816, page_height_px=840,
    margin_px=PageMargins(top=48, right=48, bottom=48, left=48),
)


def paragraph(block_id: str, text: str = "text", **style: object) -> Paragraph:
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text=text, style=CHAR),),
        style=replace(STYLE, **style),
    )


def assert_repeated_matches_scratch(prior: Document, updated: Document) -> None:
    engine = create_layout_engine()
    for document in (prior, updated, prior, updated):
        assert engine.layout(document) == create_layout_engine().layout(document)


@pytest.mark.parametrize("behind", [False, True])
def test_flow_reuse_anchor_order(behind: bool) -> None:
    anchor = ImageBlock(
        id="front", revision=0, src="synthetic", width_px=80, height_px=80,
        align="left",
        anchor=ImageAnchor(
            behind=behind, offset_x_px=0, offset_y_px=0, rel_from_h="page", rel_from_v="page",
        ),
    )
    target = paragraph("target", "a")
    prior = Document(section=SECTION, blocks=(anchor, target))
    updated = replace(prior, blocks=(anchor, replace(
        target, revision=1, runs=(replace(target.runs[0], text="b"),),
    )))
    assert_repeated_matches_scratch(prior, updated)


def test_flow_reuse_numpages_recount() -> None:
    field = replace(
        paragraph("total"), runs=(Run(text="{pages}", style=replace(CHAR, field_id="np")),),
    )
    definition = FieldDef(
        kind="builtin", id="np", instruction="NUMPAGES", name="NUMPAGES", spec=FieldSpecNumPages(),
    )
    prior = Document(section=SECTION, blocks=(field,), fields={"np": definition})
    updated = replace(prior, blocks=(field, paragraph("new-page", page_break_before=True)))
    assert_repeated_matches_scratch(prior, updated)


@pytest.mark.parametrize("insert", [False, True])
def test_flow_reuse_keep_predecessor(insert: bool) -> None:
    kept = paragraph("kept", keep_with_next=True)
    target = paragraph("target", "short", keep_lines_together=True)
    prior = Document(
        section=replace(SECTION, page_height_px=188),
        blocks=(paragraph("lead"), kept, target),
    )
    grown = replace(target, revision=1, runs=(replace(target.runs[0], text="long " * 32),))
    blocks = (prior.blocks[0], kept, grown)
    if insert:
        blocks = (*blocks, paragraph("tail"))
    updated = replace(prior, blocks=blocks)
    assert_repeated_matches_scratch(prior, updated)
