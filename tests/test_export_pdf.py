# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for real renderPdf integration.

No Qt. I/O: reads the bundled TTF faces (through ``solidwriting.formats.pdf.font_resolver``)
and renders PDF bytes in memory."""

from __future__ import annotations

import base64
import re
from dataclasses import replace

from solidwriting.formats.export_types import ExportWarning
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    ColumnsSpec,
    Document,
    ImageAnchor,
    ImageBlock,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
    TocEntry,
)
from solidwriting.model.lists import default_list_definition
from solidwriting.model.position import DocPosition
from solidwriting.model.sample_doc import sample_doc

CHAR = CharStyle(
    font_family="Calibri, sans-serif",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0.0,
    space_after_px=8.0,
    indent_first_line_px=0.0,
    indent_left_px=0.0,
)
SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)

_pid = [0]


def para(
    text: str,
    char: dict[str, object] | None = None,
    p: dict[str, object] | None = None,
) -> Paragraph:
    _pid[0] += 1
    return Paragraph(
        id=f"p{_pid[0]}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, **(char or {}))),),
        style=replace(PARA, **(p or {})),
    )


def doc_of(*blocks: object) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))  # type: ignore[arg-type]


def is_pdf(data: bytes) -> bool:
    return data[:4] == b"%PDF"


def latin1(data: bytes) -> str:
    return data.decode("latin1")


def _warning(warnings: tuple[ExportWarning, ...], code: str) -> ExportWarning | None:
    return next((w for w in warnings if w.code == code), None)


def _page_count(data: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s])", data))


# PDF export - happy path


def test_emits_a_valid_single_page_pdf_for_one_paragraph() -> None:
    """
    "emits a valid single-page PDF for one paragraph"
    """
    result = run_pdf_export(doc_of(para("Hello, world.")))
    assert is_pdf(result.bytes)
    assert len(result.bytes) > 500
    assert _warning(result.warnings, "font-substituted") is None


def test_renders_page_color_borders_and_column_separators_without_drift() -> None:
    """
    "renders page color, borders and column separators without drift"
    """
    # The PDF painter shares the engine's Page paint data + pageBorderSegments with
    # the canvas renderer, so this just confirms the new draw calls run cleanly.
    section = replace(
        SECTION,
        page_color_hex="#ffeecc",
        columns=ColumnsSpec(count=2, gap_px=24.0, sep=True),
        page_borders=PageBorders(
            offset_from="page",
            top=PageBorderEdge(style="double", width_px=2.0, color="#1a73e8"),
            right=PageBorderEdge(style="double", width_px=2.0, color="#1a73e8"),
            bottom=PageBorderEdge(style="double", width_px=2.0, color="#1a73e8"),
            left=PageBorderEdge(style="double", width_px=2.0, color="#1a73e8"),
        ),
    )
    blocks = tuple(para(f"c{i}") for i in range(40))
    result = run_pdf_export(Document(section=section, blocks=blocks))
    assert is_pdf(result.bytes)
    assert len(result.bytes) > 500


def test_produces_one_pdf_page_per_laid_out_page() -> None:
    """
    "produces one PDF page per laid-out page"
    """
    doc = sample_doc()
    previous_context = swap_measure_context(PdfMeasureContext())
    try:
        tree = create_layout_engine().layout(doc)
    finally:
        swap_measure_context(previous_context)
    result = run_pdf_export(doc)
    assert is_pdf(result.bytes)
    # Count "/Type /Page" (not /Pages) occurrences in the uncompressed-ish stream.
    # The PDF writer compresses content streams, but page dictionaries are
    # plain - match "/Type /Page" with a trailing non-'s'.
    assert _page_count(result.bytes) == len(tree.pages)
    assert len(tree.pages) > 1


def test_renders_decorations_tables_and_images_without_throwing() -> None:
    """
    "renders decorations, tables and images without throwing"
    """
    # Mixed inline styles exercise sub/super, underline, strike, highlight, links.
    styled = doc_of(
        para("bold", {"bold": True}),
        para("under", {"underline": True}),
        para("strike", {"strikethrough": True}),
        para("hl", {"highlight_color": "#fff2cc"}),
        para("link", {"link": "https://example.com", "color": "#0563c1", "underline": True}),
        para("super", {"vertical_align": "super"}),
    )
    result = run_pdf_export(styled)
    assert is_pdf(result.bytes)


def test_renders_every_underline_style_incl_coloured_and_wave_without_throwing() -> None:
    """
    "renders every underline style (incl. coloured + wave) without throwing"
    """
    # Exercises the PDF painter's stroke/dash/double/wave underline paths.
    styled = doc_of(
        para("double", {"underline": True, "underline_style": "double"}),
        para("dotted", {"underline": True, "underline_style": "dotted"}),
        para("dashed", {"underline": True, "underline_style": "dash"}),
        para("dotDash", {"underline": True, "underline_style": "dotDash"}),
        para("dotDotDash", {"underline": True, "underline_style": "dotDotDash"}),
        para("thick", {"underline": True, "underline_style": "thick"}),
        para(
            "red wave",
            {"underline": True, "underline_style": "wave", "underline_color": "#d93025"},
        ),
        para(
            "blue double",
            {"underline": True, "underline_style": "double", "underline_color": "#1a73e8"},
        ),
    )
    result = run_pdf_export(styled)
    assert is_pdf(result.bytes)


def test_renders_a_numbered_list_inside_a_table_cell_cell_marker_paint_path() -> None:
    """
    "renders a numbered list INSIDE a table cell (cell marker paint path)"
    """
    # A cell paragraph carrying a list ref - the engine hangs its marker in the
    # cell and the PDF painter draws it via the same recursive paintBlock as a
    # body marker. Proves the in-cell list path runs through the real writer.
    item = para("cell item", p={"list": ParaListRef(list_id="numbers", level=0)})
    table = TableBlock(
        id="t",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c", blocks=(item,)),)),),
    )
    doc = Document(
        section=SECTION,
        blocks=(table,),
        lists={"numbers": default_list_definition("decimal")},
    )
    result = run_pdf_export(doc)
    assert is_pdf(result.bytes)
    assert _warning(result.warnings, "font-substituted") is None


def test_substitutes_unknown_families_and_warns_once() -> None:
    """
    "substitutes unknown families and warns once"
    """
    result = run_pdf_export(doc_of(para("x", {"font_family": "Wingdings, fantasy"})))
    hit = _warning(result.warnings, "font-substituted")
    assert hit is not None
    assert hit.detail == "Wingdings"


# PDF export - internal navigation


def test_emits_goto_links_named_destinations_and_an_outline_for_a_toc() -> None:
    """
    "emits GoTo links, named destinations and an outline for a TOC"
    """
    heading = Paragraph(
        id="h1",
        revision=0,
        runs=(Run(text="Chapter One", style=CHAR),),
        style=replace(PARA, named_style="heading1"),
    )
    entry = Paragraph(
        id="toc1",
        revision=0,
        runs=(Run(text="Chapter One", style=CHAR),),
        style=replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
    )
    result = run_pdf_export(doc_of(entry, heading, para("Body.")))
    text = latin1(result.bytes)
    assert is_pdf(result.bytes)
    assert "/GoTo" in text  # TOC entry → heading link
    assert "b_h1" in text  # named destination for the heading
    assert "/Dests" in text  # names tree carrying the destination
    assert "/Outlines" in text  # bookmarks panel built from headings


def test_emits_a_goto_for_an_in_document_anchor_link() -> None:
    """
    "emits a GoTo for an in-document #anchor link"
    """
    target = Paragraph(
        id="sec",
        revision=0,
        runs=(Run(text="Target heading", style=CHAR),),
        style=replace(PARA, named_style="heading1"),
    )
    ref = Paragraph(
        id=para("see ").id,
        revision=0,
        runs=(
            Run(text="see ", style=CHAR),
            Run(text="this section", style=replace(CHAR, link="#mark")),
        ),
        style=PARA,
    )
    doc = Document(
        section=SECTION,
        blocks=(ref, target),
        bookmarks={
            "mark": BookmarkRange(
                start=DocPosition(block_id="sec", offset=0),
                end=DocPosition(block_id="sec", offset=0),
            )
        },
    )
    text = latin1(run_pdf_export(doc).bytes)
    assert "/GoTo" in text
    assert "b_sec" in text


def test_ignores_an_unresolved_anchor_no_goto_annotation() -> None:
    """
    "ignores an unresolved #anchor (no GoTo annotation)"
    """
    # The writer always emits an empty /Dests name tree, so the signal is a
    # dangling anchor emitted nothing is the absence of a GoTo action.
    text = latin1(run_pdf_export(doc_of(para("x", {"link": "#nope"}))).bytes)
    assert "/GoTo" not in text


def test_still_emits_a_uri_annotation_for_external_links() -> None:
    """
    "still emits a URI annotation for external links"
    """
    p = para("link", {"link": "https://example.com", "color": "#0563c1", "underline": True})
    text = latin1(run_pdf_export(doc_of(p)).bytes)
    assert "/URI" in text


# PDF export - anchored images


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADUlEQVR42mP8z8BQDwAEhQGAhKm"
    "MIQAAAABJRU5ErkJggg=="
)
PNG_ALPHA = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAAEUlEQVR4nGNgYGBg+M/A8B8ABQQB/8twlDcAAAAASUVORK5CYII="
)

_iid = [0]


def anchored_image(behind: bool) -> ImageBlock:
    _iid[0] += 1
    return ImageBlock(
        id=f"img{_iid[0]}",
        revision=0,
        src="sw-image:behind",
        width_px=100.0,
        height_px=100.0,
        align="left",
        anchor=ImageAnchor(
            behind=behind,
            offset_x_px=10.0,
            offset_y_px=10.0,
            rel_from_h="page",
            rel_from_v="page",
        ),
    )


def test_emits_the_behind_text_image_xobject_for_a_body_level_anchored_image() -> None:
    """
    "emits the behind-text image XObject for a BODY-level anchored image"
    """
    img = anchored_image(True)
    doc = Document(section=SECTION, blocks=(img, para("Body text over the image.")))
    result = run_pdf_export(doc, images={"sw-image:behind": PNG_1X1})
    assert is_pdf(result.bytes)
    assert _warning(result.warnings, "image-format-unsupported") is None
    # A successfully placed image becomes an /Image XObject in the PDF.
    assert "/Subtype /Image" in latin1(result.bytes)


def test_emits_an_smask_for_a_transparent_png_image() -> None:
    """
    "emits an SMask for a transparent PNG image"
    """
    img = anchored_image(True)
    doc = Document(section=SECTION, blocks=(img,))
    result = run_pdf_export(doc, images={"sw-image:behind": PNG_ALPHA})
    assert is_pdf(result.bytes)
    assert "/Subtype /Image" in latin1(result.bytes)
    assert "/SMask" in latin1(result.bytes)


def test_places_the_body_behind_image_in_the_behind_layer_before_text_in_paint_order() -> None:
    """
    "places the BODY behind image in the behind layer (before text in paint order)"
    """
    img = anchored_image(True)
    tree = create_layout_engine().layout(
        Document(section=SECTION, blocks=(img, para("Body text.")))
    )
    blocks = tree.pages[0].blocks
    img_idx = next((i for i, b in enumerate(blocks) if b.image is not None and b.image.behind), -1)
    text_idx = next((i for i, b in enumerate(blocks) if b.lines), -1)
    assert img_idx >= 0
    assert blocks[img_idx].image is not None and blocks[img_idx].image.behind is True
    # Behind layer paints first → must precede the text block in array order.
    assert img_idx < text_idx


def test_emits_the_behind_text_image_xobject_for_a_cell_anchored_image() -> None:
    """
    "emits the behind-text image XObject for a CELL anchored image"
    """
    img = anchored_image(True)
    table = TableBlock(
        id="t",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c", blocks=(img, para("Cell text over image."))),)),),
    )
    doc = Document(section=SECTION, blocks=(table,))
    result = run_pdf_export(doc, images={"sw-image:behind": PNG_1X1})
    assert is_pdf(result.bytes)
    assert _warning(result.warnings, "image-format-unsupported") is None
    assert "/Subtype /Image" in latin1(result.bytes)


def test_places_a_cell_behind_image_in_the_cells_behind_layer_before_text() -> None:
    """
    "places a CELL behind image in the cell's behind layer (before text)"
    """
    img = anchored_image(True)
    table = TableBlock(
        id="t",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c", blocks=(img, para("Cell text."))),)),),
    )
    tree = create_layout_engine().layout(Document(section=SECTION, blocks=(table,)))
    cell_blocks = tree.pages[0].blocks[0].table.rows[0].cells[0].blocks
    img_idx = next(
        (i for i, b in enumerate(cell_blocks) if b.image is not None and b.image.behind), -1
    )
    text_idx = next((i for i, b in enumerate(cell_blocks) if b.lines), -1)
    assert img_idx >= 0, "cell image should carry the behind flag"
    assert cell_blocks[img_idx].image is not None and cell_blocks[img_idx].image.behind is True
    assert img_idx < text_idx
