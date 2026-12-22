# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shape outlines inherit the width selected by their DrawingML style reference."""

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    THEME_XML,
    RelSpec,
    document_xml,
    header_part_xml,
    make_docx,
    rels_xml,
    styled_docx,
)
from test_docx_rt_shapes import first_shape

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import ShapeBlock, ShapeStrokeNone, ShapeStrokeSolid

_THEME = THEME_XML.replace(
    "</a:themeElements>",
    '<a:fmtScheme><a:lnStyleLst><a:ln w="-1"/><a:ln w="9525"/>'
    '<a:ln w="31750"/></a:lnStyleLst></a:fmtScheme></a:themeElements>',
)
_SOLID = '<a:solidFill><a:schemeClr val="tx1"/></a:solidFill>'


def _drawing(index: str, attrs: str = "", fill: str = _SOLID) -> str:
    return (
        '<w:p><w:r><w:drawing><wp:inline><wp:extent cx="952500" cy="95250"/>'
        '<a:graphic><a:graphicData><wps:wsp><wps:spPr><a:prstGeom prst="line"/>'
        f'<a:ln{attrs}>{fill}</a:ln></wps:spPr><wps:style><a:lnRef idx="{index}"/>'
        '</wps:style></wps:wsp></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
    )


@pytest.mark.parametrize(
    ("index", "attrs", "expected"),
    [("2", "", 0.75), ("3", "", 2.5), ("3", ' w="12700"', 1.0),
     ("1", "", 1.0), ("0", "", 1.0), ("99", "", 1.0), ("2.5", "", 1.0)],
)
def test_wsp_outline_matrix_width(index: str, attrs: str, expected: float) -> None:
    result = run_import(styled_docx(_drawing(index, attrs), theme_xml=_THEME))
    stroke = ShapeStrokeSolid(color="#000000", width_pt=expected)
    assert first_shape(result.doc).stroke == stroke
    assert first_shape(run_import(write_docx(result.doc).bytes).doc).stroke == stroke


def test_wsp_outline_matrix_no_fill() -> None:
    result = run_import(styled_docx(_drawing("2", fill="<a:noFill/>"), theme_xml=_THEME))
    assert first_shape(result.doc).stroke == ShapeStrokeNone()


def test_wsp_outline_matrix_width_in_header() -> None:
    result = run_import(make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            '<w:p/><w:sectPr><w:headerReference w:type="default" r:id="rId1"/></w:sectPr>'
        ),
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("rId1", REL_TYPES.header, "header1.xml"),
        ]),
        "word/theme/theme1.xml": _THEME,
        "word/header1.xml": header_part_xml(_drawing("2")),
    }))
    header = result.doc.section.header
    assert header is not None
    shape = next(block for block in header if isinstance(block, ShapeBlock))
    assert shape.stroke == ShapeStrokeSolid(color="#000000", width_pt=0.75)
