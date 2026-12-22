# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""ReportLab must embed the right face when bundled PostScript names collide."""

from __future__ import annotations

import subprocess
import sys
import textwrap

import pytest


@pytest.mark.parametrize("family", ["Arimo", "Gelasio"])
@pytest.mark.parametrize("italic", [False, True])
@pytest.mark.parametrize("bold_first", [False, True])
def test_pdf_distinct_duplicate_postscript_faces(
    family: str, italic: bool, bold_first: bool
) -> None:
    """Check actual subsets, extraction and raster in a clean font registry."""
    pytest.importorskip("pymupdf")
    script = textwrap.dedent(
        """
        import io
        import sys

        import pymupdf
        from fontTools.ttLib import TTFont

        from solidwriting.formats.pdf.font_resolver import fonts_dir
        from solidwriting.formats.pdf.pdf_document import PdfDocument
        from solidwriting.formats.pdf.units import PT

        family, italic, bold_first = sys.argv[1], sys.argv[2] == "1", sys.argv[3] == "1"
        normal = "Italic" if italic else "Regular"
        bold = "BoldItalic" if italic else "Bold"
        styles = [bold, normal] if bold_first else [normal, bold]
        doc = PdfDocument()
        doc.add_page(300, 100)
        doc.scale(PT)
        for index, style in enumerate(styles):
            name = f"{family}-{style}.ttf"
            doc.register_font(name, (fonts_dir() / name).read_bytes())
            doc.font(name).font_size(16).text("Hamburgefontsiv", 10, 30 + index * 35)
        pdf = pymupdf.open(stream=doc.end(), filetype="pdf")
        page = pdf[0]
        fonts = [entry for entry in page.get_fonts() if entry[1] == "ttf"]
        assert len(fonts) == 2, fonts
        assert len({entry[3] for entry in fonts}) == 2, fonts
        weights = []
        for entry in fonts:
            _, _, _, data = pdf.extract_font(entry[0])
            font = TTFont(io.BytesIO(data))
            weights.append(font["OS/2"].usWeightClass)
        assert sorted(weights) == [400, 700], weights
        assert page.get_text().count("Hamburgefontsiv") == 2, page.get_text()
        pix = page.get_pixmap(
            matrix=pymupdf.Matrix(96 / 72, 96 / 72),
            colorspace=pymupdf.csGRAY,
            alpha=False,
        )
        assert (pix.width, pix.height) == (300, 100)
        ink = [
            sum(255 - pix.samples[y * pix.width + x]
                for y in rows for x in range(pix.width)) / 255
            for rows in (range(0, 50), range(50, 100))
        ]
        by_style = dict(zip(styles, ink, strict=True))
        assert by_style[bold] > by_style[normal] * 1.15, by_style
        """
    )
    result = subprocess.run(
        [sys.executable, "-c", script, family, str(int(italic)), str(int(bold_first))],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
