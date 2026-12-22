# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor PDF exports rasterize SVG media before passing it to ReportLab."""

from types import SimpleNamespace

import pytest
from PySide6.QtGui import QImage

from solidwriting.formats import export_pipeline
from solidwriting.layout.custom_registry import ResolvedFontsConfig
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps
from solidwriting.ui import main_window

_SVG_SRC = "sw-media:svg-only"
_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="16">'
    b'<rect width="24" height="16" fill="#336699"/></svg>'
)


def test_editor_pdf_export_rasterizes_svg_only_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    image = ImageBlock(
        id="svg-only",
        revision=0,
        src=_SVG_SRC,
        width_px=48,
        height_px=32,
        align="left",
    )
    doc = Document(section=section, blocks=(image,))
    cjk = SimpleNamespace(
        locale=None,
        fallback_font=None,
        arabic_fallback_font=None,
        hangul_fallback_font=None,
        hebrew_fallback_font=None,
    )
    fake_app = SimpleNamespace(
        config=SimpleNamespace(fonts=ResolvedFontsConfig((), ()), cjk=cjk),
        runtime=SimpleNamespace(doc=doc, review=SimpleNamespace(suggestions=())),
    )
    source_images = {_SVG_SRC: _SVG}
    passed_images: dict[str, bytes] = {}
    run_export = export_pipeline.run_export

    def capture_images(doc, format, **kwargs):
        passed_images.update(kwargs["images"])
        return run_export(doc, format, **kwargs)

    monkeypatch.setattr(main_window, "registered_images", lambda: dict(source_images))
    monkeypatch.setattr(export_pipeline, "run_export", capture_images)
    pdf, warnings = main_window.EditorApp._export_bytes(fake_app, "pdf")

    raster = passed_images[_SVG_SRC]
    decoded = QImage.fromData(raster, "PNG")
    assert raster.startswith(b"\x89PNG\r\n\x1a\n")
    assert not decoded.isNull()
    center_color = decoded.pixelColor(decoded.width() // 2, decoded.height() // 2).name()
    assert center_color == "#336699"
    assert source_images[_SVG_SRC] == _SVG
    assert pdf.startswith(b"%PDF")
    assert b"/Subtype /Image" in pdf
    assert not any(warning.code == "image-format-unsupported" for warning in warnings)
