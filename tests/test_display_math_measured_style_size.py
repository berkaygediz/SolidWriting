# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Measured paragraph-style sizing for unsized display equations."""

import pytest
from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, make_docx, rels_xml
from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import EquationBlock


@pytest.mark.parametrize(
    ("default_size", "style_size", "expected_points"),
    [(20, None, 10), (24, None, 12), (20, 32, 16)],
)
def test_display_math_inherits_measured_style_size(
    default_size: int, style_size: int | None, expected_points: int
) -> None:
    size = f'<w:rPr><w:sz w:val="{style_size}"/></w:rPr>' if style_size else ""
    styles = (
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="{default_size}"/>'
        "</w:rPr></w:rPrDefault></w:docDefaults>"
        '<w:style w:type="paragraph" w:styleId="Example">'
        f'<w:name w:val="Example"/>{size}</w:style></w:styles>'
    )
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        '<w:body><w:p><w:pPr><w:pStyle w:val="Example"/></w:pPr>'
        "<m:oMathPara><m:oMath><m:r><m:t>ABCxyz</m:t></m:r></m:oMath>"
        "</m:oMathPara></w:p><w:sectPr/></w:body></w:document>"
    )
    data = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document,
        "word/styles.xml": styles,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("styles", REL_TYPES.styles, "styles.xml")
        ]),
    })
    block = next(b for b in run_import(data).doc.blocks if isinstance(b, EquationBlock))
    assert block.scale is not None
    assert block.scale * EQUATION_DISPLAY_PX == pytest.approx(expected_points * 4 / 3)


@pytest.mark.parametrize("half_points", [20, 24])
def test_display_math_inherits_document_default_without_paragraph_style(half_points: int) -> None:
    styles = (
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:docDefaults><w:rPrDefault><w:rPr><w:sz w:val="{half_points}"/>'
        "</w:rPr></w:rPrDefault></w:docDefaults></w:styles>"
    )
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        "<w:body><w:p><m:oMathPara><m:oMath><m:r><m:t>ABCxyz</m:t></m:r></m:oMath>"
        "</m:oMathPara></w:p><w:sectPr/></w:body></w:document>"
    )
    data = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document,
        "word/styles.xml": styles,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("styles", REL_TYPES.styles, "styles.xml")
        ]),
    })
    block = next(b for b in run_import(data).doc.blocks if isinstance(b, EquationBlock))
    assert block.scale is not None
    assert block.scale * EQUATION_DISPLAY_PX == pytest.approx(half_points * 2 / 3)


def test_display_math_style_precedes_paragraph_mark_size() -> None:
    styles = (
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:styleId="Example">'
        '<w:name w:val="Example"/><w:rPr><w:sz w:val="32"/></w:rPr>'
        "</w:style></w:styles>"
    )
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        '<w:body><w:p><w:pPr><w:pStyle w:val="Example"/>'
        '<w:rPr><w:sz w:val="28"/></w:rPr></w:pPr>'
        "<m:oMathPara><m:oMath><m:r><m:t>ABCxyz</m:t></m:r></m:oMath>"
        "</m:oMathPara></w:p><w:sectPr/></w:body></w:document>"
    )
    data = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document,
        "word/styles.xml": styles,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("styles", REL_TYPES.styles, "styles.xml")
        ]),
    })
    block = next(b for b in run_import(data).doc.blocks if isinstance(b, EquationBlock))
    assert block.scale is not None
    assert block.scale * EQUATION_DISPLAY_PX == pytest.approx(16 * 4 / 3)


def test_display_math_uniform_explicit_run_size_is_respected() -> None:
    styles = (
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:style w:type="paragraph" w:styleId="Example">'
        '<w:name w:val="Example"/><w:rPr><w:sz w:val="32"/></w:rPr>'
        "</w:style></w:styles>"
    )
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        '<w:body><w:p><w:pPr><w:pStyle w:val="Example"/>'
        '<w:rPr><w:sz w:val="28"/></w:rPr></w:pPr><m:oMathPara><m:oMath>'
        '<m:r><w:rPr><w:sz w:val="36"/></w:rPr><m:t>ABC</m:t></m:r>'
        '<m:r><w:rPr><w:sz w:val="36"/></w:rPr><m:t>xyz</m:t></m:r>'
        "</m:oMath></m:oMathPara></w:p><w:sectPr/></w:body></w:document>"
    )
    data = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document,
        "word/styles.xml": styles,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("styles", REL_TYPES.styles, "styles.xml")
        ]),
    })
    block = next(b for b in run_import(data).doc.blocks if isinstance(b, EquationBlock))
    assert block.scale is not None
    assert block.scale * EQUATION_DISPLAY_PX == pytest.approx(18 * 4 / 3)
