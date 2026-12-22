# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Offscreen visibility of an image imported from a synthetic ODT."""

from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import paint_ready
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage
from test_odt_import import _content, _odt_package

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.ui.image_registry import clear_images


def test_odt_inline_image_visible_in_offscreen_editor(build: Any, qapp: Any) -> None:
    """The import-to-editor route paints the synthetic image pixels."""
    image = QImage(32, 32, QImage.Format.Format_RGB32)
    image.fill(QColor("#e419a3"))
    data = QByteArray()
    buffer = QBuffer(data)
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    buffer.close()
    content = _content(
        '<text:p>before<draw:frame text:anchor-type="as-char" '
        'svg:width="0.6in" svg:height="0.6in"><draw:image '
        'xlink:href="Pictures/synthetic.png" draw:mime-type="image/png"/>'
        "</draw:frame>after</text:p>"
    )
    result = run_import(
        _odt_package(content, parts={"Pictures/synthetic.png": bytes(data)}),
        opts=RunImportOpts(collect_media_bytes=True),
    )
    clear_images()
    try:
        editor = build()
        editor._install_import_result(result, Path("synthetic.odt"))
        snapshot = paint_ready(editor, qapp)
        target = QColor("#e419a3").rgb()
        matching = sum(
            snapshot.pixelColor(x, y).rgb() == target
            for y in range(0, snapshot.height(), 2)
            for x in range(0, snapshot.width(), 2)
        )
        assert matching >= 100, "imported image pixels were not visible"
    finally:
        clear_images()
