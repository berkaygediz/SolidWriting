# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for paragraph border clears."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, Paragraph

# A paragraph style carrying a full border box, like a "Boxed" callout style.
STYLES = styles_part_xml(
    """<w:style w:type="paragraph" w:default="1" w:styleId="Normal">
   <w:name w:val="Normal"/></w:style>
   <w:style w:type="paragraph" w:styleId="Boxed">
     <w:name w:val="Boxed"/><w:basedOn w:val="Normal"/>
     <w:pPr><w:pBdr>
       <w:top w:val="single" w:sz="12" w:color="1A73E8"/>
       <w:left w:val="single" w:sz="12" w:color="1A73E8"/>
       <w:bottom w:val="single" w:sz="12" w:color="1A73E8"/>
       <w:right w:val="single" w:sz="12" w:color="1A73E8"/>
     </w:pBdr></w:pPr>
   </w:style>"""
)


def import_styled(body: str):
    """Import a body that uses the styled definitions and return its document."""
    return run_import(styled_docx(body, STYLES)).doc


def para(b) -> Paragraph:
    assert b.kind == "paragraph"
    assert isinstance(b, Paragraph)
    return b


def exported_xml(d: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_inherits_the_styles_border_box_when_the_paragraph_has_no_wpbdr_sanity() -> None:
    r"""
    "inherits the style's border box when the paragraph has no w:pBdr (sanity)"
    """
    d = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Boxed"/></w:pPr><w:r><w:t>boxed</w:t></w:r></w:p>'
    )
    assert para(d.blocks[0]).style.borders is not None
    assert para(d.blocks[0]).style.borders_cleared is None


def test_clears_the_inherited_box_on_an_explicit_empty_wpbdr() -> None:
    r"""
    "clears the inherited box on an explicit empty w:pBdr"
    """
    d = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Boxed"/><w:pBdr/></w:pPr>'
        "<w:r><w:t>no box</w:t></w:r></w:p>"
    )
    p = para(d.blocks[0])
    assert p.style.borders is None
    assert p.style.borders_cleared is True


def test_clears_the_inherited_box_on_all_nil_wpbdr_edges() -> None:
    r"""
    "clears the inherited box on all-nil w:pBdr edges"
    """
    d = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Boxed"/><w:pBdr><w:top w:val="nil"/></w:pBdr></w:pPr>'
        '<w:r><w:t>no box</w:t></w:r></w:p>'
    )
    p = para(d.blocks[0])
    assert p.style.borders is None
    assert p.style.borders_cleared is True


# ---------------------------------------------------------------------------


def test_reemits_an_empty_wpbdr_for_a_cleared_paragraph_under_a_boxed_style() -> None:
    r"""
    "re-emits an empty w:pBdr for a cleared paragraph under a boxed style"
    """
    d = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Boxed"/><w:pBdr/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    xml = exported_xml(d)
    assert "<w:pBdr/>" in xml
    assert "1A73E8" not in xml  # the style box did NOT bake back in
    assert "1a73e8" not in xml


def test_survives_import_export_import_the_clear_is_not_lost() -> None:
    r"""
    "survives import → export → import (the clear is not lost)"
    """
    a = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Boxed"/><w:pBdr/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    b = run_import(write_docx(a).bytes).doc
    p = para(b.blocks[0])
    assert p.style.borders is None
    assert p.style.borders_cleared is True
