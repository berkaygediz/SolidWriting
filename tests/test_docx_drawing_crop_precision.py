# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DrawingML crop precision survives import and export."""

import io
import zipfile

import pytest
from docx_fixture import PNG_1PX
from test_docx_misc_roundtrip import cropped_drawing, docx_with_image, first_image

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import ImageCrop


@pytest.mark.parametrize(
    ("edges", "crop"),
    [
        ((12345, 23456, 34567, 4567), ImageCrop(0.12345, 0.23456, 0.34567, 0.04567)),
        ((99999, 0, 0, 0), ImageCrop(0.99999, 0, 0, 0)),
        ((1, 0, 0, 0), ImageCrop(0.00001, 0, 0, 0)),
    ],
)
def test_docx_crop_preserves_ooxml_precision_and_non_degenerate_window(
    edges: tuple[int, int, int, int], crop: ImageCrop
) -> None:
    drawing = cropped_drawing(*edges)
    doc = run_import(docx_with_image(f"<w:p><w:r>{drawing}</w:r></w:p>")).doc
    image = first_image(doc)
    assert image.crop == crop
    assert crop.left + crop.right < 1
    assert crop.top + crop.bottom < 1

    data = write_docx(doc, {image.src: PNG_1PX}).bytes
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml").decode()
    left, top, right, bottom = edges
    assert f'<a:srcRect l="{left}" t="{top}" r="{right}" b="{bottom}"/>' in xml
    assert first_image(run_import(data).doc).crop == crop
