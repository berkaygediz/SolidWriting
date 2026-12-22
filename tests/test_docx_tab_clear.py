# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tab-stop clearing on import, model state, and export."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, Paragraph, TabStop

# A paragraph style that defines a tab stop at 1440 twips (1"), so a paragraph
# can inherit it - or explicitly clear it.
STYLES = styles_part_xml(
    """<w:style w:type="paragraph" w:default="1" w:styleId="Normal">
   <w:name w:val="Normal"/></w:style>
   <w:style w:type="paragraph" w:styleId="Tabbed">
     <w:name w:val="Tabbed"/><w:basedOn w:val="Normal"/>
     <w:pPr><w:tabs><w:tab w:val="left" w:pos="1440"/></w:tabs></w:pPr>
   </w:style>"""
)


def import_styled(body: str):
    """Import a body that uses the styled definitions and return its document."""
    return run_import(styled_docx(body, STYLES)).doc


def para(b) -> Paragraph:
    assert b.kind == "paragraph"
    assert isinstance(b, Paragraph)
    return b


def stops_of(p: Paragraph) -> tuple[TabStop, ...]:
    return p.style.tab_stops or ()


def exported_xml(d: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_inherits_the_styles_tab_stop_when_the_paragraph_has_no_wtabs_sanity() -> None:
    r"""inherits the style's tab stop when the paragraph has no w:tabs (sanity)"""
    d = import_styled('<w:p><w:pPr><w:pStyle w:val="Tabbed"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>')
    stops = stops_of(para(d.blocks[0]))
    # 1440 twips = 96px
    assert any(not t.cleared and round(t.pos_px) == 96 for t in stops) is True


def test_records_a_cleared_stop_for_an_explicit_wtab_wvalclear_not_dropped() -> None:
    r"""records a cleared stop for an explicit w:tab w:val=clear (not dropped)"""
    d = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Tabbed"/><w:tabs>'
        '<w:tab w:val="clear" w:pos="1440"/></w:tabs></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    stops = stops_of(para(d.blocks[0]))
    cleared = next((t for t in stops if t.cleared), None)
    assert cleared is not None
    assert round(cleared.pos_px) == 96
    # No live (non-cleared) stop survives at that position - the tab is removed.
    assert any(not t.cleared and round(t.pos_px) == 96 for t in stops) is False


# ---------------------------------------------------------------------------


def test_reemits_wvalclear_for_a_cleared_tab_under_a_tabbed_style() -> None:
    r"""re-emits w:val=clear for a cleared tab under a tabbed style"""
    d = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Tabbed"/><w:tabs>'
        '<w:tab w:val="clear" w:pos="1440"/></w:tabs></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    assert '<w:tab w:val="clear" w:pos="1440"/>' in exported_xml(d)


def test_survives_import_export_import_the_clear_is_not_lost() -> None:
    r"""survives import → export → import (the clear is not lost)"""
    a = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Tabbed"/><w:tabs>'
        '<w:tab w:val="clear" w:pos="1440"/></w:tabs></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    b = run_import(write_docx(a).bytes).doc
    stops = stops_of(para(b.blocks[0]))
    assert any(t.cleared and round(t.pos_px) == 96 for t in stops) is True
    assert any(not t.cleared and round(t.pos_px) == 96 for t in stops) is False
