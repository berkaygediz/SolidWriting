# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""``w:docGrid`` - the section document (character) grid.

``w:docGrid`` (CT_DocGrid in ECMA-376) carries ``w:type`` (ST_DocGrid):
``default`` (an element that states no grid), ``lines`` (a line pitch),
``linesAndChars`` (a line pitch plus inter-character spacing) and
``snapToGrid`` (East-Asian snap-to-grid document). The model keeps the typed
element as ``SectionProps.doc_grid`` / ``SectionPatch.doc_grid`` (twips,
verbatim); paragraphs may carry ``<w:pPr><w:snapToGrid w:val="0"/></w:pPr>``
to opt out of the snap (that flag already round-trips).

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import math
import zipfile
from dataclasses import replace

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.units import twips_to_px
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    DocGrid,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionPatch,
    SectionProps,
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_PG = (
    '<w:pgSz w:w="12240" w:h="15840"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)
_PG_ALT = (
    '<w:pgSz w:w="12240" w:h="7920"/>'
    '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/>'
)

_n = 0


def para(text: str, style: dict[str, object] | None = None) -> Paragraph:
    global _n
    _n += 1
    return Paragraph(
        id=f"dg{_n}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(PARA, **(style or {})),
    )


def doc_of(*blocks: Paragraph, grid: DocGrid | None = None) -> Document:
    section = replace(SECTION, doc_grid=grid) if grid is not None else SECTION
    return Document(section=section, blocks=tuple(blocks))


def line_heights_of(doc: Document) -> tuple[float, ...]:
    tree = create_layout_engine().layout(doc)
    target = doc.blocks[0]
    for page in tree.pages:
        for pb in page.blocks:
            if pb.block_id == target.id:
                return tuple(line.height for line in pb.lines)
    raise AssertionError("block was not placed")


def body_source(sect_inner: str) -> str:
    """One paragraph plus a body-level ``w:sectPr`` (the LAST child)."""
    return f'<w:p><w:r><w:t>hello</w:t></w:r></w:p><w:sectPr>{_PG}{sect_inner}</w:sectPr>'


def break_source(sect_inner: str) -> str:
    """A mid-document paragraph-level ``w:sectPr`` (continuous break)."""
    return (
        '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
        f'<w:p><w:pPr><w:sectPr>{_PG_ALT}{sect_inner}<w:type w:val="continuous"/>'
        "</w:sectPr></w:pPr><w:r><w:t>two</w:t></w:r></w:p>"
        f"<w:sectPr>{_PG}</w:sectPr>"
    )


def rt(source: str) -> tuple[str, Document]:
    """Import a hand-written body and export it again: (xml, imported doc)."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(source)}
    result = run_import(make_docx(parts))
    assert result.doc is not None
    out = write_docx(result.doc).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return xml, result.doc


def break_patch(document: Document) -> SectionPatch:
    breaks = [b for b in document.blocks if getattr(b.style, "section_break", None) is not None]
    assert len(breaks) == 1
    br = breaks[0].style.section_break
    assert br is not None
    return br.props


# ---------------------------------------------------------------------------
# The docx import / export path
# ---------------------------------------------------------------------------


def test_doc_grid_typed_import_from_a_paragraph_level_section_break() -> None:
    """a paragraph-level sectPr's w:docGrid decodes into the patch model"""
    assert twips_to_px(360) == 24.0
    _, document = rt(break_source('<w:docGrid w:type="lines" w:linePitch="360"/>'))
    patch = break_patch(document)
    assert patch.doc_grid == DocGrid(type="lines", line_pitch_twips=360.0)
    # The modeled element is not ALSO kept as a verbatim extra child.
    assert patch.extra_children == ()


def test_doc_grid_typed_import_from_the_body_sectpr() -> None:
    """the final body sectPr's w:docGrid decodes into SectionProps"""
    _, document = rt(body_source('<w:docGrid w:type="lines" w:linePitch="360"/>'))
    assert document.section.doc_grid == DocGrid(type="lines", line_pitch_twips=360.0)
    assert document.section.extra_children == ()


def test_doc_grid_round_trip_writes_the_element_once_and_reimports_equal() -> None:
    """import -> export writes one w:docGrid; re-import keeps the value"""
    xml, document = rt(body_source('<w:docGrid w:type="lines" w:linePitch="360"/>'))
    assert xml.count("<w:docGrid") == 1
    assert 'w:type="lines"' in xml
    assert 'w:linePitch="360"' in xml
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": xml}
    second = run_import(make_docx(parts))
    assert second.doc is not None
    assert second.doc.section.doc_grid == document.section.doc_grid


def test_doc_grid_modeled_element_is_never_reemitted_from_extra_children() -> None:
    """the modeled grid does not ride back out via the verbatim capture"""
    xml, document = rt(body_source('<w:docGrid w:type="lines" w:linePitch="360"/>'))
    assert document.section.extra_children == ()
    assert xml.count("<w:docGrid") == 1
    xml_break, document_break = rt(
        break_source('<w:docGrid w:type="lines" w:linePitch="360"/>')
    )
    assert break_patch(document_break).extra_children == ()
    assert xml_break.count("<w:docGrid") == 1


def test_doc_grid_page_break_with_identical_geometry_is_kept() -> None:
    """a docGrid-only same-geometry page sectPr is not folded away"""
    source = (
        '<w:p><w:r><w:t>one</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:sectPr>'
        '<w:docGrid w:type="lines" w:linePitch="360"/>'
        "</w:sectPr></w:pPr><w:r><w:t>two</w:t></w:r></w:p>"
        f"<w:sectPr>{_PG}</w:sectPr>"
    )
    _, document = rt(source)
    patch = break_patch(document)
    assert patch.doc_grid == DocGrid(type="lines", line_pitch_twips=360.0)


def test_doc_grid_default_type_states_nothing_and_round_trips() -> None:
    """a bare <w:docGrid/> keeps its existence but states no grid"""
    xml, document = rt(body_source("<w:docGrid/>"))
    assert document.section.doc_grid == DocGrid(type="default")
    assert xml.count("<w:docGrid") == 1
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": xml}
    second = run_import(make_docx(parts))
    assert second.doc is not None
    assert second.doc.section.doc_grid == document.section.doc_grid


def test_doc_grid_lines_and_chars_keeps_char_space_twips() -> None:
    """linesAndChars carries both w:linePitch and w:charSpace"""
    xml, document = rt(
        body_source('<w:docGrid w:type="linesAndChars" w:linePitch="360" w:charSpace="240"/>')
    )
    assert document.section.doc_grid == DocGrid(
        type="linesAndChars", line_pitch_twips=360.0, char_space_twips=240.0
    )
    assert 'w:charSpace="240"' in xml


def test_doc_grid_unknown_type_falls_back_to_verbatim_capture() -> None:
    """an out-of-enumeration w:type survives verbatim instead of being dropped"""
    xml, document = rt(body_source('<w:docGrid w:type="waterfall" w:linePitch="360"/>'))
    assert document.section.doc_grid is None
    assert any("<w:docGrid" in child for child in document.section.extra_children)
    assert xml.count("<w:docGrid") == 1


# ---------------------------------------------------------------------------
# Layout: the line-pitch snap
# ---------------------------------------------------------------------------

_GRID_PITCH_TWIPS = 360.0  # 24 px at 96 dpi - larger than a 16px Georgia line
_GRID_PITCH_PX = twips_to_px(_GRID_PITCH_TWIPS)
_GRID = DocGrid(type="lines", line_pitch_twips=_GRID_PITCH_TWIPS)


def _snap_up(height: float, pitch: float) -> float:
    return pitch * math.ceil(height / pitch)


def test_doc_grid_lines_snap_single_spaced_lines_to_the_pitch() -> None:
    """a single-spaced line's height rounds up to the grid pitch"""
    natural = line_heights_of(doc_of(para("hello world")))[0]
    snapped = line_heights_of(doc_of(para("hello world"), grid=_GRID))
    assert snapped[0] == _snap_up(natural, _GRID_PITCH_PX)
    assert snapped[0] % _GRID_PITCH_PX == 0.0
    assert snapped[0] >= natural


def test_doc_grid_default_type_leaves_line_height_alone() -> None:
    """ST_DocGrid "default" states no grid: the natural height stands"""
    grid = DocGrid(type="default", line_pitch_twips=_GRID_PITCH_TWIPS)
    natural = line_heights_of(doc_of(para("hello world")))
    unsnapped = line_heights_of(doc_of(para("hello world"), grid=grid))
    assert unsnapped == natural


def test_doc_grid_non_single_spacing_is_not_snapped() -> None:
    """a 1.15 line multiple keeps natural * 1.15; only single spacing snaps"""
    multiple = para("hello world", {"line_height": 1.15})
    plain = line_heights_of(doc_of(multiple))
    with_grid = line_heights_of(
        doc_of(para("hello world", {"line_height": 1.15}), grid=_GRID)
    )
    assert with_grid == plain


def test_doc_grid_paragraph_snap_to_grid_false_opts_out_of_the_snap() -> None:
    """w:snapToGrid="0" on the paragraph keeps the natural height"""
    opted_out = para("hello world", {"snap_to_grid": False})
    natural = line_heights_of(doc_of(para("hello world")))
    unsnapped = line_heights_of(doc_of(opted_out, grid=_GRID))
    assert unsnapped == natural


def test_doc_grid_snap_to_grid_type_snaps_lines_too() -> None:
    """ST_DocGrid "snapToGrid" applies the same line-pitch snap"""
    grid = DocGrid(type="snapToGrid", line_pitch_twips=_GRID_PITCH_TWIPS)
    natural = line_heights_of(doc_of(para("hello world")))[0]
    snapped = line_heights_of(doc_of(para("hello world"), grid=grid))
    assert snapped[0] == _snap_up(natural, _GRID_PITCH_PX)
