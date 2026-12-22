# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for OMML round-trip."""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Sequence
from dataclasses import asdict, replace

import pytest
from unified_libs.math.mathml import parse_mathml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.document import (
    CharStyle,
    Document,
    EquationBlock,
    FieldDef,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.sdt import SdtProps

FRAC = "<math><mfrac><mrow><mi>a</mi><mo>+</mo><mn>1</mn></mrow><mn>2</mn></mfrac></math>"

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def para_of(runs: Sequence[Run]) -> Paragraph:
    return Paragraph(
        id="p1",
        revision=0,
        runs=tuple(runs),
        style=ParaStyle(
            align="left",
            line_height=1,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        ),
    )


def export_bytes(doc: Document) -> bytes:
    return run_export(doc, "docx").bytes


def document_xml_of(bytes_: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(bytes_)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def imported(bytes_: bytes) -> Document:
    return run_import(bytes_).doc


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


def _first_equation(d: Document) -> EquationBlock | None:
    return next((b for b in d.blocks if isinstance(b, EquationBlock)), None)


def _frac_doc(*, align: str = "center", scale: float | None = None) -> Document:
    return Document(
        section=SECTION,
        blocks=(
            EquationBlock(
                id="e1",
                revision=0,
                align=align,  # type: ignore[arg-type]
                equation=replace(parse_mathml(FRAC), display=True),
                scale=scale,
            ),
        ),
    )


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


# ---------------------------------------------------------------------------


def test_preserves_a_display_equation_through_export_then_import() -> None:
    r"""
    "preserves a display equation through export then import"
    """
    doc = _frac_doc()
    bytes_ = export_bytes(doc)
    xml = bytes_.decode("utf-8", errors="replace")
    del xml  # (bytes are a zip; the assertion below re-imports instead of grepping)

    back = imported(bytes_)
    eq = _first_equation(back)
    assert eq is not None
    root = eq.equation.root
    # Top level should be the fraction (collapsed from the single m:oMath child).
    frac = next((n for n in root.children if n.type == "frac"), None)
    assert frac is not None
    if frac is not None and frac.type == "frac":
        # numerator carries a + b structure, denominator is 2
        assert '"+"' in json.dumps(asdict(frac.num), ensure_ascii=False)
        assert '"2"' in json.dumps(asdict(frac.den), ensure_ascii=False)


def test_wraps_the_display_equation_in_a_w_p() -> None:
    r"""
    "wraps the display equation in a w:p (m:oMathPara is not a valid child of w:body)"
    """
    doc = _frac_doc()
    xml = document_xml_of(export_bytes(doc))
    assert "<w:p><m:oMathPara" in xml
    # The bug: a bare m:oMathPara sitting directly under w:body.
    assert "<w:body><m:oMathPara" not in xml
    assert re.search(r"</w:p><m:oMathPara", xml) is None


def test_preserves_a_right_aligned_display_equation_through_export_then_import() -> None:
    r"""
    "preserves a right-aligned display equation through export then import"
    """
    doc = _frac_doc(align="right")
    back = imported(export_bytes(doc))
    eq = _first_equation(back)
    assert eq is not None and eq.align == "right"


def test_preserves_a_drag_resized_equations_scale_through_export_then_import() -> None:
    r"""
    "preserves a drag-resized equation's scale through export then import"
    """
    doc = _frac_doc(scale=1.5)
    bytes_ = export_bytes(doc)
    xml = document_xml_of(bytes_)
    assert re.search(
        r"<w:p><w:pPr><w:rPr><w:sz w:val=\"\d+\"/><w:szCs w:val=\"\d+\"/></w:rPr></w:pPr>"
        r"<m:oMathPara",
        xml,
    )

    back = imported(bytes_)
    eq = _first_equation(back)
    assert eq is not None and eq.scale == _near(1.5, 1)  # half-point rounding tolerates ~1%


def test_emits_no_w_ppr_w_sz_for_an_unscaled_equation_scale_1_stays_byte_identical() -> None:
    r"""
    "emits no w:pPr/w:sz for an unscaled equation (scale 1 stays byte-identical)"
    """
    doc = _frac_doc()
    bytes_ = export_bytes(doc)
    xml = document_xml_of(bytes_)
    assert "<w:p><m:oMathPara" in xml  # no w:pPr inserted
    back = imported(bytes_)
    eq = _first_equation(back)
    assert eq is not None and eq.scale is None


def test_preserves_munderover_a_double_struck_variant_and_mspace_through_the_full_pipeline() -> (
    None
):
    r"""
    "preserves munderover, a double-struck variant, and mspace through the full pipeline"
    """
    mathml = (
        '<math display="block">'
        + "<munderover><mi>X</mi><mrow><mi>n</mi><mo>=</mo><mn>1</mn></mrow><mi>∞</mi></munderover>"
        + '<mspace width="0.5em"/>'
        + '<mi mathvariant="double-struck">R</mi>'
        + "</math>"
    )
    doc = Document(
        section=SECTION,
        blocks=(
            EquationBlock(
                id="e1",
                revision=0,
                align="center",
                equation=parse_mathml(mathml),
            ),
        ),
    )
    back = imported(export_bytes(doc))
    eq = _first_equation(back)
    assert eq is not None
    root_json = json.dumps(asdict(eq.equation.root), ensure_ascii=False)
    # munderover came back as ONE limit with both under and over (not left nested).
    limit = next((n for n in eq.equation.root.children if n.type == "limit"), None)
    assert limit is not None
    if limit is not None:
        assert getattr(limit, "under", None) is not None
        assert getattr(limit, "over", None) is not None
    # double-struck variant survived via m:scr.
    assert '"double-struck"' in root_json
    # mspace recovered as a space node.
    assert any(n.type == "space" for n in eq.equation.root.children)


def test_keeps_a_hyperlink_on_an_inline_equation_through_the_docx_round_trip() -> None:
    r"""
    "keeps a hyperlink on an inline equation through the docx round-trip"
    """
    url = "https://example.com/math"
    doc = Document(
        section=SECTION,
        blocks=(
            para_of(
                (
                    Run(text="see ", style=CHAR),
                    Run(
                        text="￼",
                        style=replace(
                            CHAR,
                            equation=replace(parse_mathml(FRAC), display=False),
                            link=url,
                        ),
                    ),
                )
            ),
        ),
    )
    back = imported(export_bytes(doc))
    para = next((b for b in back.blocks if isinstance(b, Paragraph)), None)
    eq_run = next((r for r in (para.runs if para else ()) if r.style.equation is not None), None)
    assert eq_run is not None
    assert eq_run.style.link == url


def test_preserves_a_display_equation_wrapped_in_a_block_level_content_control() -> None:
    r"""
    "preserves a display equation wrapped in a block-level content control"
    """
    # The equation lives inside a block-level w:sdt; its sdt_path must round-trip
    # (the wrapper is reconstructed by emitBlocks, not dropped on export).
    doc = Document(
        section=SECTION,
        sdts={"eqctl": SdtProps(type="richText", tag="equation-control")},
        blocks=(
            EquationBlock(
                id="e1",
                revision=0,
                align="center",
                equation=replace(parse_mathml(FRAC), display=True),
                sdt_path=("eqctl",),
            ),
        ),
    )
    back = imported(export_bytes(doc))
    eq = _first_equation(back)
    assert eq is not None
    assert eq.sdt_path is not None and len(eq.sdt_path) == 1
    assert back.sdts is not None
    assert back.sdts[eq.sdt_path[0]].tag == "equation-control"


def test_preserves_a_display_equation_captured_inside_a_custom_field() -> None:
    r"""
    "preserves a display equation captured inside a custom field"
    """
    # The equation is the result region of a custom (host-resolvable) complex
    # field; its field_id must round-trip and the field definition must survive.
    field_def = FieldDef(
        kind="custom",
        id="f1",
        instruction=' MYEQUATION "sales" ',
        name="MYEQUATION",
    )
    doc = Document(
        section=SECTION,
        fields={"f1": field_def},
        blocks=(
            EquationBlock(
                id="e1",
                revision=0,
                align="center",
                equation=replace(parse_mathml(FRAC), display=True),
                field_id="f1",
            ),
        ),
    )
    back = imported(export_bytes(doc))
    eq = _first_equation(back)
    assert eq is not None
    assert eq.field_id is not None
    assert back.fields is not None
    defn = back.fields.get(eq.field_id)
    assert defn is not None and defn.instruction == ' MYEQUATION "sales" '


def test_exports_an_equation_to_pdf_without_crashing_and_emits_real_bytes() -> None:
    r"""
    "exports an equation to PDF without crashing and emits real bytes"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            EquationBlock(
                id="e1",
                revision=0,
                align="center",
                equation=replace(parse_mathml(FRAC), display=True),
            ),
        ),
    )
    result = run_export(doc, "pdf")
    assert len(result.bytes) > 1000
    assert result.bytes[:5].decode("utf-8") == "%PDF-"
