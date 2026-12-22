# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Export navigation resolves bookmark positions within a split paragraph."""

import re
from dataclasses import replace

import pymupdf
import pytest
from unified_libs.unicode_text.utf16 import u16_index, u16_len

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pages import _bookmark_positions, resolve_page_refs
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.formats.pdf.units import PT
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import caret_rect
from solidwriting.layout.layout_tree import (
    PlacedBlock,
    PlacedTable,
    PlacedTableCell,
    PlacedTableRow,
)
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    FieldDef,
    FieldSpecPageRef,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition


def test_export_bookmark_offset_position_pageref_and_pdf_links() -> None:
    char = CharStyle(font_family="Calibri", font_size_px=16, bold=False, italic=False,
                     underline=False, strikethrough=False, color="#000000")
    style = ParaStyle(align="left", line_height=1.5, space_before_px=0,
                      space_after_px=0, indent_first_line_px=0, indent_left_px=0)
    prefix = "alpha words " * 350
    target = Paragraph(id="target", revision=0, style=style,
                       runs=(Run(text=prefix + "ZEND", style=char),))
    ref = Paragraph(id="refs", revision=0, style=style, runs=(
        Run(text="FIRST ", style=replace(char, link="#first")),
        Run(text="LAST ", style=replace(char, link="#last")),
        Run(text="0", style=replace(char, field_id="field")),
    ))
    start = DocPosition("target", 0)
    end = DocPosition("target", u16_len(prefix))
    doc = Document(
        section=SectionProps(page_width_px=400, page_height_px=400,
                             margin_px=PageMargins(top=30, bottom=30, left=30, right=30)),
        blocks=(ref, target),
        bookmarks={"first": BookmarkRange(start=start, end=start),
                   "last": BookmarkRange(start=end, end=end)},
        fields={"field": FieldDef(kind="builtin", id="field", instruction="PAGEREF last",
                                  name="PAGEREF", spec=FieldSpecPageRef(bookmark="last"))},
    )
    tree = create_layout_engine().layout(doc)
    refreshed = resolve_page_refs(doc, tree)
    assert refreshed is not None
    assert int(refreshed.blocks[0].runs[-1].text) == tree.pages[-1].number

    # The same split paragraph inside two nested cell layers keeps absolute page
    # coordinates and must use the displayed page number, not the page index.
    def wrap(block: PlacedBlock, name: str) -> PlacedBlock:
        cell = PlacedTableCell(x=70, y=90, width=400, height=400, origin_row=0,
                               origin_col=0, blocks=(block,))
        row = PlacedTableRow(y=90, height=400, cells=(cell,))
        table = PlacedTable(x=70, y=90, width=400, height=400, rows=(row,),
                            col_widths=(400,))
        return PlacedBlock(block_id=name, x=70, y=90, first_line_index=0,
                           lines=(), table=table)

    single = replace(tree, pages=tuple(
        replace(page, number=page.number + 20,
                blocks=tuple(wrap(block, "inner")
                             if block.block_id == "target" else block
                             for block in page.blocks))
        for page in tree.pages
    ))
    nested = replace(single, pages=tuple(
        replace(page, blocks=tuple(wrap(block, "outer")
                                   if block.block_id == "inner" else block
                                   for block in page.blocks))
        for page in single.pages
    ))
    positions = {start, end}
    original_hits = _bookmark_positions(tree, positions)
    single_hits = _bookmark_positions(single, positions)
    nested_hits = _bookmark_positions(nested, positions)
    for pos in positions:
        caret = caret_rect(single, pos)
        assert caret is not None
        assert single_hits[pos][0] == nested_hits[pos][0] == caret.page_index
        assert single_hits[pos][2] == nested_hits[pos][2] == pytest.approx(caret.y)
        assert nested_hits[pos][2] == pytest.approx(original_hits[pos][2])
    nested_refreshed = resolve_page_refs(doc, nested)
    assert nested_refreshed is not None
    assert int(nested_refreshed.blocks[0].runs[-1].text) == nested.pages[-1].number

    pdf = pymupdf.open(stream=run_pdf_export(doc).bytes, filetype="pdf")
    links = pdf[0].get_links()
    assert len(links) == 2
    assert links[0]["page"] == 0
    assert links[1]["page"] == pdf.page_count - 1
    assert pdf[-1].search_for("ZEND")


def test_pdf_bookmark_utf16_page_boundary_geometry() -> None:
    char = CharStyle(font_family="Calibri", font_size_px=16, bold=False, italic=False,
                     underline=False, strikethrough=False, color="#000000")
    style = ParaStyle(align="left", line_height=1.5, space_before_px=0,
                      space_after_px=0, indent_first_line_px=0, indent_left_px=0)
    text = "😀 alpha beta gamma delta " * 140
    assert u16_len(text) > len(text)
    names = ("before_page", "at_page", "before_line", "at_line")
    refs = tuple(
        run
        for name in names
        for run in (
            Run(text=name + " ", style=replace(char, link="#" + name)),
            Run(text="0 ", style=replace(char, field_id=name)),
        )
    )
    doc = Document(
        section=SectionProps(page_width_px=420, page_height_px=400,
                             margin_px=PageMargins(top=30, bottom=30, left=30, right=30)),
        blocks=(Paragraph(id="refs", revision=0, style=style, runs=refs),
                Paragraph(id="target", revision=0, style=style,
                          runs=(Run(text=text, style=char),))),
        fields={name: FieldDef(kind="builtin", id=name, instruction="PAGEREF " + name,
                               name="PAGEREF", spec=FieldSpecPageRef(bookmark=name))
                for name in names},
    )
    install_measure_host()
    previous = swap_measure_context(PdfMeasureContext())
    try:
        engine = create_layout_engine()
        tree = engine.layout(doc)
        target_page = next(page for page in tree.pages[1:]
                           if any(block.block_id == "target" for block in page.blocks))
        chunk = next(block for block in target_page.blocks if block.block_id == "target")
        assert len(chunk.lines) >= 2
        page_offset = min(fragment.start_offset for fragment in chunk.lines[0].fragments)
        line_offset = min(fragment.start_offset for fragment in chunk.lines[1].fragments)
        assert page_offset > 0 and line_offset > page_offset
        positions = tuple(DocPosition("target", offset) for offset in (
            page_offset - 1, page_offset, line_offset - 1, line_offset,
        ))
        # The prefix contains surrogate pairs, so the boundary is explicitly in
        # UTF-16 units rather than Python code-point indices.
        assert page_offset > u16_index(text, page_offset)
        doc = replace(doc, bookmarks={name: BookmarkRange(start=pos, end=pos)
                                      for name, pos in zip(names, positions, strict=True)})
        refreshed = resolve_page_refs(doc, tree)
        assert refreshed is not None
        final_tree = engine.layout(refreshed)
        hits = _bookmark_positions(final_tree, set(positions))
        carets = [caret_rect(final_tree, pos) for pos in positions]
        assert all(caret is not None for caret in carets)
        for pos, caret in zip(positions, carets, strict=True):
            assert caret is not None
            hit = hits[pos]
            assert hit[0] == caret.page_index
            assert hit[2] == pytest.approx(caret.y)
        assert carets[0].page_index + 1 == carets[1].page_index  # type: ignore[union-attr]
        assert carets[2].page_index == carets[3].page_index  # type: ignore[union-attr]
        assert carets[2].y < carets[3].y  # type: ignore[union-attr]
        for i, pos in enumerate(positions):
            assert int(refreshed.blocks[0].runs[i * 2 + 1].text) == hits[pos][1]
    finally:
        swap_measure_context(previous)

    pdf = pymupdf.open(stream=run_pdf_export(doc).bytes, filetype="pdf")
    links = [link for page in pdf for link in page.get_links()]
    assert len(links) == len(positions)
    assert [link["page"] for link in links] == [hits[pos][0] for pos in positions]
    # PyMuPDF exposes named-destination XYZ coordinates in PDF's y-up space.
    for link, pos in zip(links, positions, strict=True):
        page_height = final_tree.pages[hits[pos][0]].height_px
        assert link["to"].y == pytest.approx((page_height - hits[pos][2]) * PT, abs=0.01)
    pdf_text = "\n".join(page.get_text() for page in pdf)
    for name, pos in zip(names, positions, strict=True):
        assert re.search(rf"{name}\s+{hits[pos][1]}(?!\d)", pdf_text)
