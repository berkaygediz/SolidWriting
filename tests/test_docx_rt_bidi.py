# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for RTL/bidi round-trip.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.style_props import para_core_xml, partial_p_pr_xml
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, Paragraph, ParaStyle

BASE_PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_document_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def paras(d: Document) -> list[Paragraph]:
    return [b for b in d.blocks if isinstance(b, Paragraph)]


# ---------------------------------------------------------------------------


def test_exports_w_bidi_for_direction_rtl_and_re_imports_as_direction_rtl() -> None:
    r"""
    "exports <w:bidi/> for direction:'rtl' and re-imports as direction:'rtl'"
    """
    # Build a document with one RTL paragraph via import from XML.
    imported = run_import(
        simple_docx(
            '<w:p><w:pPr><w:bidi/><w:jc w:val="right"/></w:pPr>'
            + "<w:r><w:t>مرحبا</w:t></w:r></w:p>"
        )
    ).doc
    p = paras(imported)[0]
    # Import should set direction to rtl.
    assert p.style.direction == "rtl"

    # Export should contain <w:bidi/> in the paragraph properties.
    xml = exported_document_xml(imported)
    assert "<w:bidi/>" in xml

    # Re-import should preserve direction.
    round_tripped = round_trip(imported)
    assert paras(round_tripped)[0].style.direction == "rtl"


def test_exports_w_rtl_for_run_rtl_true_and_re_imports_as_rtl_true() -> None:
    r"""
    "exports <w:rtl/> for run rtl:true and re-imports as rtl:true"
    """
    # Build a document with one RTL-flagged run via import from XML.
    imported = run_import(
        simple_docx('<w:p><w:r><w:rPr><w:rtl/></w:rPr><w:t>hello</w:t></w:r></w:p>')
    ).doc
    run = paras(imported)[0].runs[0]
    assert run.style.rtl is True

    # Export should contain <w:rtl/>.
    xml = exported_document_xml(imported)
    assert "<w:rtl/>" in xml

    # Re-import should preserve rtl:true.
    round_tripped = round_trip(imported)
    assert paras(round_tripped)[0].runs[0].style.rtl is True


def test_imports_w_bidi_in_ppr_as_direction_rtl_snippet_test() -> None:
    r"""
    "imports <w:bidi/> in pPr as direction:'rtl' (snippet test)"
    """
    doc = run_import(
        simple_docx(
            '<w:p><w:pPr><w:bidi/><w:jc w:val="right"/></w:pPr>' + "<w:r><w:t>x</w:t></w:r></w:p>"
        )
    ).doc
    assert paras(doc)[0].style.direction == "rtl"
    # alignment is preserved alongside direction
    assert paras(doc)[0].style.align == "right"


def test_does_not_emit_w_bidi_for_default_ltr_paragraphs() -> None:
    r"""
    "does not emit <w:bidi/> for default ltr paragraphs"
    """
    doc = run_import(simple_docx("<w:p><w:r><w:t>hello</w:t></w:r></w:p>")).doc
    xml = exported_document_xml(doc)
    assert "<w:bidi/>" not in xml


def test_does_not_emit_w_rtl_for_runs_without_rtl_true() -> None:
    r"""
    "does not emit <w:rtl/> for runs without rtl:true"
    """
    doc = run_import(simple_docx("<w:p><w:r><w:t>hello</w:t></w:r></w:p>")).doc
    xml = exported_document_xml(doc)
    assert "<w:rtl/>" not in xml


def test_preserves_an_explicit_w_bidi_0_w_rtl_0_as_a_direction_rtl_override_not_absent() -> None:
    r"""
    "preserves an explicit w:bidi=\"0\" / w:rtl=\"0\" as a direction/rtl override (not absent)"
    """
    # An explicit OFF must clear inherited RTL, so it must NOT be dropped on import.
    doc = run_import(
        simple_docx(
            '<w:p><w:pPr><w:bidi w:val="0"/></w:pPr>'
            + '<w:r><w:rPr><w:rtl w:val="0"/></w:rPr><w:t>hello</w:t></w:r></w:p>'
        )
    ).doc
    p = paras(doc)[0]
    assert p.style.direction == "ltr"  # explicit off, not None
    assert p.runs[0].style.rtl is False

    # Export must emit the OFF state (w:val="0") so it survives a round-trip.
    xml = exported_document_xml(doc)
    assert '<w:bidi w:val="0"/>' in xml
    assert '<w:rtl w:val="0"/>' in xml
    rt = paras(round_trip(doc))[0]
    assert rt.style.direction == "ltr"
    assert rt.runs[0].style.rtl is False


def test_emits_w_bidi_for_an_rtl_named_paragraph_style_helpers() -> None:
    r"""
    "emits <w:bidi/> for an RTL named paragraph style (style property helpers)"
    """
    # Named-style export goes through style_props, not document_xml paragraph properties.
    assert "<w:bidi/>" in partial_p_pr_xml({"direction": "rtl"})
    assert "<w:bidi/>" not in partial_p_pr_xml({})
    assert "<w:bidi/>" in para_core_xml(replace(BASE_PARA, direction="rtl"))
    assert "<w:bidi/>" not in para_core_xml(BASE_PARA)


def test_w_bidi_ordering_w_bidi_appears_before_w_spacing_in_exported_ppr() -> None:
    r"""
    "w:bidi ordering: <w:bidi/> appears before <w:spacing/> in exported pPr"
    """
    doc = run_import(simple_docx("<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>")).doc
    xml = exported_document_xml(doc)
    bidi_pos = xml.find("<w:bidi/>")
    spacing_pos = xml.find("<w:spacing ")
    assert bidi_pos > -1
    assert spacing_pos > -1
    assert bidi_pos < spacing_pos
