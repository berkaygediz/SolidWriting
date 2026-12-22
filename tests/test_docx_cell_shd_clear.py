# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for cell shading clears."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
    simple_docx,
    styles_part_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, TableBlock

CLEAR = '<w:tcPr><w:shd w:val="clear" w:color="auto" w:fill="auto"/></w:tcPr>'
NIL = "<w:tcPr><w:shd w:val=\"nil\"/></w:tcPr>"


def table(d) -> TableBlock:
    t = next((b for b in d.blocks if b.kind == "table"), None)
    assert t is not None
    assert isinstance(t, TableBlock)
    return t


def cell(t: TableBlock, row: int, col: int):
    return t.rows[row].cells[col]


def C(text: str, tc_pr: str = "") -> str:
    return f"<w:tc>{tc_pr}<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


# A table whose w:tblPr/w:shd carries a fill; first cell clears it, second inherits.
def table_level_doc(clear_tc_pr: str):
    return run_import(
        simple_docx(
            '<w:tbl><w:tblPr><w:shd w:val="clear" w:color="auto" w:fill="EEEEEE"/></w:tblPr>'
            f"<w:tr>{C('cleared', clear_tc_pr)}{C('inherits')}</w:tr></w:tbl>"
        )
    ).doc


# A table referencing a table style whose wholeTable shading carries a fill.
STYLES = styles_part_xml(
    """<w:style w:type="table" w:styleId="TblGreen">
     <w:name w:val="Table Green"/>
     <w:tblPr><w:shd w:val="clear" w:color="auto" w:fill="D9EAD3"/></w:tblPr>
   </w:style>"""
)


def style_level_doc(clear_tc_pr: str):
    return run_import(
        make_docx(
            {
                "[Content_Types].xml": CONTENT_TYPES_XML,
                "word/document.xml": document_xml(
                    '<w:tbl><w:tblPr><w:tblStyle w:val="TblGreen"/></w:tblPr>'
                    f"<w:tr>{C('cleared', clear_tc_pr)}{C('inherits')}</w:tr></w:tbl>"
                ),
                "word/_rels/document.xml.rels": rels_xml(
                    [RelSpec(id="rS", type=REL_TYPES.styles, target="styles.xml")]
                ),
                "word/styles.xml": STYLES,
            }
        )
    ).doc


def exported_xml(d: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_inherits_the_tablelevel_wshd_fill_when_the_cell_has_no_wshd_sanity() -> None:
    r"""
    "inherits the table-level w:shd fill when the cell has no w:shd (sanity)"
    """
    t = table(table_level_doc(""))
    assert cell(t, 0, 0).shading == "#eeeeee"
    assert cell(t, 0, 1).shading == "#eeeeee"


def test_clears_the_tablelevel_fill_on_an_explicit_no_color_fillauto() -> None:
    r"""
    'clears the table-level fill on an explicit "No Color" (fill="auto")'
    """
    t = table(table_level_doc(CLEAR))
    assert cell(t, 0, 0).shading is None
    assert cell(t, 0, 0).shading_cleared is True
    assert cell(t, 0, 1).shading == "#eeeeee"  # sibling still inherits


def test_clears_the_tablelevel_fill_on_a_nil_wshd() -> None:
    r"""
    "clears the table-level fill on a nil w:shd"
    """
    t = table(table_level_doc(NIL))
    assert cell(t, 0, 0).shading is None
    assert cell(t, 0, 0).shading_cleared is True


def test_inherits_the_table_styles_wholetable_fill_when_the_cell_has_no_wshd_sanity() -> None:
    r"""
    "inherits the table STYLE's wholeTable fill when the cell has no w:shd (sanity)"
    """
    t = table(style_level_doc(""))
    assert cell(t, 0, 0).shading == "#d9ead3"
    assert cell(t, 0, 1).shading == "#d9ead3"


def test_clears_the_table_styles_fill_on_an_explicit_no_color() -> None:
    r"""
    "clears the table STYLE's fill on an explicit No Color"
    """
    t = table(style_level_doc(CLEAR))
    assert cell(t, 0, 0).shading is None
    assert cell(t, 0, 0).shading_cleared is True
    assert cell(t, 0, 1).shading == "#d9ead3"  # sibling still inherits


# ---------------------------------------------------------------------------


def test_reemits_an_empty_wshd_for_a_cleared_cell_under_a_shaded_table() -> None:
    r"""
    "re-emits an empty w:shd for a cleared cell under a shaded table"
    """
    xml = exported_xml(table_level_doc(CLEAR))
    assert '<w:shd w:val="clear" w:color="auto" w:fill="auto"/>' in xml


def test_survives_import_export_import_the_clear_is_not_lost() -> None:
    r"""
    "survives import → export → import (the clear is not lost)"
    """
    back = run_import(write_docx(table_level_doc(CLEAR)).bytes).doc
    t = table(back)
    assert cell(t, 0, 0).shading is None
    assert cell(t, 0, 0).shading_cleared is True
    assert cell(t, 0, 1).shading == "#eeeeee"  # sibling still inherits
