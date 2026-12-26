# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shading clear: import, explicit clears, and export."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, Paragraph

# A paragraph style carrying shading (green fill), like a "Callout" style.
STYLES = styles_part_xml(
    """<w:style w:type="paragraph" w:default="1" w:styleId="Normal">
     <w:name w:val="Normal"/>
   </w:style>
   <w:style w:type="paragraph" w:styleId="Callout">
     <w:basedOn w:val="Normal"/>
     <w:pPr><w:shd w:val="clear" w:color="auto" w:fill="D9EAD3"/></w:pPr>
   </w:style>"""
)



def import_styled(body: str):
    """Import a body that uses the styled definitions and return its document."""
    return run_import(styled_docx(body, STYLES))


def para(b) -> Paragraph:
    assert b.kind == "paragraph"  # paragraph block
    assert isinstance(b, Paragraph)
    return b


def exported_document_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_inherits_the_styles_shading_when_the_paragraph_has_no_wshd_sanity() -> None:
    r"""
    "inherits the style's shading when the paragraph has no w:shd (sanity)"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Callout"/></w:pPr><w:r><w:t>shaded</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).style.shading == "#d9ead3"


def test_uses_the_paragraphs_own_fill_when_it_carries_a_direct_wshd_sanity() -> None:
    r"""
    "uses the paragraph's own fill when it carries a direct w:shd (sanity)"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Callout"/><w:shd w:val="clear" w:color="auto" '
        'w:fill="FFF2CC"/></w:pPr><w:r><w:t>override</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).style.shading == "#fff2cc"


def test_clears_inherited_shading_on_an_explicit_no_color() -> None:
    r'''
    'clears inherited shading on an explicit "No Color" (<w:shd w:val="clear" w:fill="auto"/>)'
    '''
    # OOXML writes this exact element when the user picks Shading → No Color on
    # a paragraph whose STYLE carries a fill: present-but-empty = "no shading
    # here, overriding the style".
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Callout"/><w:shd w:val="clear" w:color="auto" '
        'w:fill="auto"/></w:pPr><w:r><w:t>cleared</w:t></w:r></w:p>'
    )
    p = para(r.doc.blocks[0])
    assert p.style.shading is None
    assert p.style.shading_cleared is True  # the explicit-clear marker


def test_clears_inherited_shading_on_a_nil_wshd() -> None:
    r'''
    'clears inherited shading on a nil w:shd (<w:shd w:val="nil"/>)'
    '''
    # The other spelling of "explicitly none" some producers emit.
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Callout"/><w:shd w:val="nil"/></w:pPr>'
        '<w:r><w:t>cleared</w:t></w:r></w:p>'
    )
    p = para(r.doc.blocks[0])
    assert p.style.shading is None
    assert p.style.shading_cleared is True


# ---------------------------------------------------------------------------


def test_reemits_an_empty_wshd_for_a_cleared_paragraph_under_a_shaded_style() -> None:
    r"""
    "re-emits an empty w:shd for a cleared paragraph under a shaded style"
    """
    cleared = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Callout"/><w:shd w:val="clear" w:color="auto" '
        'w:fill="auto"/></w:pPr><w:r><w:t>cleared</w:t></w:r></w:p>'
    ).doc
    xml = exported_document_xml(cleared)
    # The paragraph's own w:shd is the empty "No Color" form, not the style fill.
    assert '<w:shd w:val="clear" w:color="auto" w:fill="auto"/>' in xml
    assert "D9EAD3" not in xml
    assert "d9ead3" not in xml


def test_survives_import_export_import_the_clear_is_not_lost() -> None:
    r"""
    "survives import → export → import (the clear is not lost)"
    """
    a = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Callout"/><w:shd w:val="clear" w:color="auto" '
        'w:fill="auto"/></w:pPr><w:r><w:t>cleared</w:t></w:r></w:p>'
    ).doc
    b = run_import(write_docx(a).bytes).doc
    p = para(b.blocks[0])
    assert p.style.shading is None
    assert p.style.shading_cleared is True


def test_a_plain_unshaded_paragraph_emits_no_wshd_no_false_clear() -> None:
    r"""
    "a plain unshaded paragraph emits no w:shd (no false clear)"
    """
    doc = import_styled('<w:p><w:r><w:t>plain</w:t></w:r></w:p>').doc
    assert "<w:shd" not in exported_document_xml(doc)
