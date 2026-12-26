# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Auto spacing from paragraph-property import through export."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import AUTO_PARA_SPACING_PX, Paragraph


def para(b) -> Paragraph:
    """
    return b }."""
    assert b.kind == "paragraph"
    assert isinstance(b, Paragraph)
    return b


def exported_xml(d) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


# A paragraph with autospacing on and explicit before/after = 0 (what OOXML writes).
AUTOSPACED = (
    '<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:beforeAutospacing="1"'
    ' w:afterAutospacing="1"/></w:pPr><w:r><w:t>auto</w:t></w:r></w:p>'
)

# ---------------------------------------------------------------------------


def test_bakes_an_auto_value_instead_of_collapsing_to_the_explicit_0() -> None:
    r"""
    "bakes an auto value instead of collapsing to the explicit 0"
    """
    d = run_import(simple_docx(AUTOSPACED)).doc
    s = para(d.blocks[0]).style
    assert s.space_before_auto is True
    assert s.space_after_auto is True
    assert s.space_before_px == AUTO_PARA_SPACING_PX
    assert s.space_after_px == AUTO_PARA_SPACING_PX


def test_leaves_a_normal_paragraphs_spacing_untouched_no_autospacing() -> None:
    r"""
    "leaves a normal paragraph's spacing untouched (no autospacing)"
    """
    d = run_import(
        simple_docx(
            '<w:p><w:pPr><w:spacing w:before="240" w:after="0"/></w:pPr>'
            "<w:r><w:t>x</w:t></w:r></w:p>"
        )
    ).doc
    s = para(d.blocks[0]).style
    assert s.space_before_auto is None
    assert s.space_before_px == 16  # 240 twips = 16px, unchanged
    assert s.space_after_px == 0


def test_reemits_the_autospacing_attributes_on_export() -> None:
    r"""
    "re-emits the autospacing attributes on export"
    """
    xml = exported_xml(run_import(simple_docx(AUTOSPACED)).doc)
    assert 'w:beforeAutospacing="1"' in xml
    assert 'w:afterAutospacing="1"' in xml


def test_survives_import_export_import_autospacing_not_lost() -> None:
    r"""
    "survives import → export → import (autospacing not lost)"
    """
    a = run_import(simple_docx(AUTOSPACED)).doc
    b = run_import(write_docx(a).bytes).doc
    s = para(b.blocks[0]).style
    assert s.space_before_auto is True
    assert s.space_after_auto is True
    assert s.space_before_px == AUTO_PARA_SPACING_PX
