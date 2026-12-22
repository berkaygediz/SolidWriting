# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Automatic paragraph spacing sides remain independent in style definitions."""

from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree

import pytest
from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.stylesheet import style_by_id

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.mark.parametrize("side", ["before", "after"])
def test_style_auto_spacing_sides_roundtrip_independently(side: str) -> None:
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:styleId="AutoSide">'
        '<w:name w:val="Auto Side"/>'
        f'<w:pPr><w:spacing w:{side}Autospacing="1"/></w:pPr>'
        "</w:style>"
    )
    source = styled_docx(
        '<w:p><w:pPr><w:pStyle w:val="AutoSide"/></w:pPr>'
        "<w:r><w:t>text</w:t></w:r></w:p>",
        styles,
    )
    original = run_import(source).doc
    written = write_docx(original).bytes
    with zipfile.ZipFile(io.BytesIO(written)) as archive:
        root = ElementTree.fromstring(archive.read("word/styles.xml"))
    style = root.find(f".//{W}style[@{W}styleId='AutoSide']")
    assert style is not None
    spacing = style.find(f"{W}pPr/{W}spacing")
    assert spacing is not None
    assert spacing.get(f"{W}{side}Autospacing") == "1"
    other = "after" if side == "before" else "before"
    assert spacing.get(f"{W}{other}Autospacing") is None

    reopened = run_import(written).doc
    assert reopened.stylesheet is not None
    restored = style_by_id(reopened.stylesheet, "AutoSide")
    assert restored is not None
    assert restored.para is not None
    assert restored.para.get(f"space_{side}_auto") is True
    assert restored.para.get(f"space_{other}_auto") is not True
