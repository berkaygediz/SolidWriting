# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve authored paragraph border clearance through DOCX and layout."""

from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from docx_fixture import simple_docx
from test_engine import layout, must_placed

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.mark.parametrize(
    ("points", "model_space", "gap"),
    [(None, None, 0.0), (0, 0.0, 0.0), (6, 8.0, 8.0)],
)
def test_para_border_explicit_space_survives_layout_and_docx(
    points: int | None, model_space: float | None, gap: float
) -> None:
    attr = "" if points is None else f' w:space="{points}"'
    first_xml = "<w:r><w:t>First</w:t></w:r>"
    second_xml = (
        f'<w:pPr><w:pBdr><w:top w:val="single" w:sz="6"{attr}/></w:pBdr></w:pPr>'
        "<w:r><w:t>Second</w:t></w:r>"
    )
    doc = run_import(simple_docx(f"<w:p>{first_xml}</w:p><w:p>{second_xml}</w:p>")).doc
    second = doc.blocks[1]
    assert isinstance(second, Paragraph)
    borders = second.style.borders
    assert borders is not None and borders.top is not None
    assert borders.top.space_px == model_space

    tree = layout(doc)
    placed = must_placed(tree, second.id).pb
    assert placed.para_decor is not None
    assert placed.para_decor.pad == pytest.approx(gap)
    reference = run_import(
        simple_docx(f"<w:p>{first_xml}</w:p><w:p><w:r><w:t>Second</w:t></w:r></w:p>")
    ).doc
    reference_y = must_placed(layout(reference), reference.blocks[1].id).pb.y
    assert placed.y == pytest.approx(reference_y + borders.top.width_px / 2 + gap)

    exported = write_docx(doc).bytes
    with ZipFile(BytesIO(exported)) as z:
        node = ElementTree.fromstring(z.read("word/document.xml")).find(f".//{_W}pBdr/{_W}top")
    assert node is not None
    assert node.get(f"{_W}space") == (None if points is None else str(points))

    reimported = run_import(exported).doc.blocks[1]
    assert isinstance(reimported, Paragraph)
    assert reimported.style.borders == borders
