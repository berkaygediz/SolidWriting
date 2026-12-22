# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""End-to-end note-number format tests: a document whose ``w:footnotePr`` / ``w:endnotePr``
declares ``w:numFmt`` must paint its note markers with the format, not with decimal - in the
imported body ref runs, in the note-body markers the layout engine paints, and in the editor's
renumbering commands.

The marker text origin today: the ref run's TEXT is minted by the DOCX importer (and by the
editor commands) as the marker glyph; the layout engine paints that same text hanging in the
note indent. The engine also re-derives the marker from the note's document-order ordinal, so
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Literal

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)
from e2e_helpers import CHAR, PARA, SECTION

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportResult
from solidwriting.formats.pdf.paint_block import PaintCtx
from solidwriting.formats.pdf.paint_block import paint_block as paint_pdf_block
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import BlockMarker, LayoutTree, LineBox, PlacedBlock
from solidwriting.layout.paint_style import SUB_SUPER_SCALE, run_vertical_shift
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import (
    Block,
    Document,
    Paragraph,
    Run,
    TableBlock,
)
from solidwriting.ui.record_ctx import RecordingPaintSurface
from solidwriting.ui.renderer import PaintInputs
from solidwriting.ui.renderer import paint_block as paint_canvas_block


def _note_part_xml(kind: Literal["footnotes", "endnotes"], notes: str) -> str:
    note = "footnote" if kind == "footnotes" else "endnote"
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:{kind} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:{note} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{note}>
  {notes}
</w:{kind}>"""


def _notes(kind: Literal["footnotes", "endnotes"]) -> str:
    note = "footnote" if kind == "footnotes" else "endnote"
    ref = "footnoteRef" if kind == "footnotes" else "endnoteRef"
    return "".join(
        f'<w:{note} w:id="{doc_id}"><w:p><w:r><w:{ref}/></w:r>'
        f'<w:r><w:t xml:space="preserve"> note {doc_id}</w:t></w:r></w:p></w:{note}>'
        for doc_id in ("2", "3", "4")
    )


def _ref(kind: Literal["footnotes", "endnotes"], doc_id: str) -> str:
    ref = "footnoteReference" if kind == "footnotes" else "endnoteReference"
    return (
        '<w:r><w:rPr><w:rStyle w:val="NoteReference"/></w:rPr>'
        f'<w:{ref} w:id="{doc_id}"/></w:r>'
    )


def _docx_with_notes(kind: Literal["footnotes", "endnotes"], note_pr_xml: str) -> bytes:
    body = (
        "<w:p><w:r><w:t>see</w:t></w:r>"
        + _ref(kind, "2")
        + "<w:r><w:t> and </w:t></w:r>"
        + _ref(kind, "3")
        + "<w:r><w:t> and </w:t></w:r>"
        + _ref(kind, "4")
        + "</w:p>"
        + "<w:sectPr>"
        + note_pr_xml
        + '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
    )
    if kind == "footnotes":
        rel = RelSpec(id="rF", type=REL_TYPES.footnotes, target="footnotes.xml")
        part = "word/footnotes.xml"
    else:
        rel = RelSpec(id="rE", type=REL_TYPES.endnotes, target="endnotes.xml")
        part = "word/endnotes.xml"
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml([rel]),
            part: _note_part_xml(kind, _notes(kind)),
        }
    )


def _imp(kind: Literal["footnotes", "endnotes"], note_pr_xml: str) -> ImportResult:
    return run_import(_docx_with_notes(kind, note_pr_xml))


def _ref_texts(doc: Document, ref_key: Literal["footnote_ref", "endnote_ref"]) -> list[str]:
    out: list[str] = []

    def walk(blocks: tuple[Block, ...]) -> None:
        for block in blocks:
            if isinstance(block, Paragraph):
                out.extend(r.text for r in block.runs if getattr(r.style, ref_key))
            elif isinstance(block, TableBlock):
                for row in block.rows:
                    for cell in row.cells:
                        walk(cell.blocks)

    walk(doc.blocks)
    return out


def _markers_by_note(
    tree: LayoutTree, doc: Document, ref_key: Literal["footnote_ref", "endnote_ref"]
) -> dict[str, str]:
    """Note key (e.g. ``fn2``) -> the marker text on the note's first paragraph."""
    registry = doc.footnotes if ref_key == "footnote_ref" else doc.endnotes
    assert registry is not None
    placed: dict[str, PlacedBlock] = {}
    for page in tree.pages:
        for pb in page.blocks:
            placed[pb.block_id] = pb
    out: dict[str, str] = {}
    for key, paras in registry.items():
        first = next((p for p in paras if isinstance(p, Paragraph)), None)
        assert first is not None
        pb = placed[first.id]
        assert pb.marker is not None
        out[key] = pb.marker.text
    return out


def test_lowerletter_footnote_pr_lays_out_letter_markers() -> None:
    result = _imp("footnotes", '<w:footnotePr><w:numFmt w:val="lowerLetter"/></w:footnotePr>')
    doc = result.doc
    assert _ref_texts(doc, "footnote_ref") == ["a", "b", "c"]
    tree = create_layout_engine().layout(doc)
    assert _markers_by_note(tree, doc, "footnote_ref") == {
        "fn2": "a",
        "fn3": "b",
        "fn4": "c",
    }


def test_num_start_offsets_the_letter_markers() -> None:
    result = _imp(
        "footnotes",
        '<w:footnotePr><w:numFmt w:val="lowerLetter"/><w:numStart w:val="5"/></w:footnotePr>',
    )
    doc = result.doc
    assert _ref_texts(doc, "footnote_ref") == ["e", "f", "g"]
    tree = create_layout_engine().layout(doc)
    assert _markers_by_note(tree, doc, "footnote_ref") == {
        "fn2": "e",
        "fn3": "f",
        "fn4": "g",
    }


def test_upper_roman_endnote_pr_lays_out_roman_markers() -> None:
    result = _imp("endnotes", '<w:endnotePr><w:numFmt w:val="upperRoman"/></w:endnotePr>')
    doc = result.doc
    assert _ref_texts(doc, "endnote_ref") == ["I", "II", "III"]
    tree = create_layout_engine().layout(doc)
    assert _markers_by_note(tree, doc, "endnote_ref") == {
        "en2": "I",
        "en3": "II",
        "en4": "III",
    }


def test_no_note_pr_keeps_decimal_markers() -> None:
    result = _imp("footnotes", "")
    doc = result.doc
    assert _ref_texts(doc, "footnote_ref") == ["1", "2", "3"]
    tree = create_layout_engine().layout(doc)
    assert _markers_by_note(tree, doc, "footnote_ref") == {
        "fn2": "1",
        "fn3": "2",
        "fn4": "3",
    }


def test_unknown_num_fmt_warns_once_and_falls_back_to_decimal() -> None:
    result = _imp("footnotes", '<w:footnotePr><w:numFmt w:val="klingon"/></w:footnotePr>')
    doc = result.doc
    assert _ref_texts(doc, "footnote_ref") == ["1", "2", "3"]
    unknown = [w for w in result.warnings if w.code == "notes-numfmt-unknown"]
    assert len(unknown) == 1
    assert "klingon" in unknown[0].message
    tree = create_layout_engine().layout(doc)
    assert _markers_by_note(tree, doc, "footnote_ref") == {
        "fn2": "1",
        "fn3": "2",
        "fn4": "3",
    }


def test_corrupt_note_pr_falls_back_to_decimal_silently() -> None:
    note = Paragraph(
        id="n1",
        revision=0,
        runs=(Run(text="the note body", style=CHAR),),
        style=PARA,
    )
    ref_para = Paragraph(
        id="p1",
        revision=0,
        runs=(
            Run(text="see", style=CHAR),
            Run(text="1", style=replace(CHAR, vertical_align="super", footnote_ref="fn1")),
        ),
        style=PARA,
    )
    doc = Document(
        section=replace(SECTION, footnote_pr_xml="<w:footnotePr><w:numFmt"),
        blocks=(ref_para,),
        footnotes={"fn1": (note,)},
    )
    tree = create_layout_engine().layout(doc)
    assert _markers_by_note(tree, doc, "footnote_ref") == {"fn1": "1"}


def test_hand_built_doc_with_lower_letter_pr_honors_it_without_import() -> None:
    def ref_para(pid: str, fid: str, text: str) -> Paragraph:
        return Paragraph(
            id=pid,
            revision=0,
            runs=(
                Run(text=text, style=CHAR),
                Run(
                    text="1",  # hand-built docs mint decimal ref text...
                    style=replace(CHAR, vertical_align="super", footnote_ref=fid),
                ),
            ),
            style=PARA,
        )

    note_a = Paragraph(id="na", revision=0, runs=(Run(text="note a", style=CHAR),), style=PARA)
    note_b = Paragraph(id="nb", revision=0, runs=(Run(text="note b", style=CHAR),), style=PARA)
    doc = Document(
        section=replace(
            SECTION,
            footnote_pr_xml='<w:footnotePr><w:numFmt w:val="lowerLetter"/></w:footnotePr>',
        ),
        blocks=(ref_para("p1", "fn1", "one"), ref_para("p2", "fn2", "two")),
        footnotes={"fn1": (note_a,), "fn2": (note_b,)},
    )
    tree = create_layout_engine().layout(doc)
    # ...but the layout engine re-derives the marker from the effective config.
    assert _markers_by_note(tree, doc, "footnote_ref") == {"fn1": "a", "fn2": "b"}


def test_note_body_markers_have_superscript_style() -> None:
    for kind in ("footnotes", "endnotes"):
        doc = _imp(kind, "").doc
        tree = create_layout_engine().layout(doc)
        notes = doc.footnotes if kind == "footnotes" else doc.endnotes
        assert notes is not None
        note_blocks = {
            paragraph.id
            for paragraphs in notes.values()
            for paragraph in paragraphs
            if isinstance(paragraph, Paragraph)
        }
        placed = {
            block.block_id: block
            for page in tree.pages
            for block in page.blocks
            if block.block_id in note_blocks
        }
        assert placed
        for block in placed.values():
            assert block.marker is not None
            assert block.marker.text.isalnum()
            assert block.marker.style.vertical_align == "super"


class _RecordingPdfDoc:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    def __getattr__(self, name: str):
        def record(*args: object, **kwargs: object) -> _RecordingPdfDoc:
            self.calls.append((name, args, kwargs))
            return self

        return record


def _superscript_marker_block() -> PlacedBlock:
    style = replace(DEFAULT_CHAR_STYLE, vertical_align="super")
    return PlacedBlock(
        block_id="note",
        x=20,
        y=10,
        first_line_index=0,
        lines=(LineBox(y=2, height=20, ascent=16, fragments=()),),
        marker=BlockMarker(text="1", style=style, x=4),
    )


def test_canvas_note_marker_uses_superscript_size_and_baseline() -> None:
    block = _superscript_marker_block()
    assert block.marker is not None
    surface = RecordingPaintSurface()
    paint_canvas_block(surface, block, 0, PaintInputs())

    baseline = (
        block.y
        + block.lines[0].y
        + block.lines[0].ascent
        + run_vertical_shift(block.marker.style)
    )
    text_ops = [
        op
        for op in surface.ops
        if op[0] == "call" and op[1] == "fill_text" and op[2] == "1"
    ]
    assert text_ops == [["call", "fill_text", "1", 4, baseline]]
    marker_font = next(
        op[2] for op in surface.ops if op[0] == "set" and op[1] == "font"
    )
    assert f"{math.floor(block.marker.style.font_size_px * SUB_SUPER_SCALE + 0.5)}px" in marker_font


def test_pdf_note_marker_uses_superscript_size_and_baseline() -> None:
    block = _superscript_marker_block()
    assert block.marker is not None
    doc = _RecordingPdfDoc()
    ctx = PaintCtx(
        doc=doc,
        font=lambda _family, _bold, _italic: "note-font",
        image=lambda _src: None,
        warn=lambda _code, _detail=None: None,
    )
    paint_pdf_block(ctx, block)

    baseline = (
        block.y
        + block.lines[0].y
        + block.lines[0].ascent
        + run_vertical_shift(block.marker.style)
    )
    expected_size = math.floor(
        block.marker.style.font_size_px * SUB_SUPER_SCALE + 0.5
    )
    assert ("font_size", (expected_size,), {}) in doc.calls
    assert (
        "text",
        ("1", 4, baseline),
        {"line_break": False, "baseline": "alphabetic"},
    ) in doc.calls
