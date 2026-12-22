# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Painting for the explicitly modeled plain-stretch DrawingML shape fill."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.pdf.paint_block import PaintCtx, paint_placed_shape_pdf
from solidwriting.layout.engine import _placed_shape_of
from solidwriting.layout.layout_tree import PlacedBlock
from solidwriting.layout.paint_style import SHAPE_DEFAULT_FILL
from solidwriting.model.document import (
    ShapeBlock,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapeStrokeSolid,
)
from solidwriting.ui.qt_canvas import QPainterPaintSurface, QtPaintImage, qcolor
from solidwriting.ui.renderer import PaintInputs, paint_block

_DRAWING_TEMPLATE = """<w:p><w:r><w:drawing>
  <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="PictureFill"/>
    <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
      <wps:wsp><wps:cNvSpPr/><wps:spPr>
        <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
        <a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>
        <a:blipFill><a:blip r:embed="rId4" \
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>{fill}</a:blipFill>
      </wps:spPr><wps:bodyPr/></wps:wsp>
    </a:graphicData></a:graphic>
  </wp:inline>
</w:drawing></w:r></w:p>"""


def _png_bytes() -> bytes:
    image = QImage(32, 32, QImage.Format.Format_RGB32)
    for y in range(image.height()):
        for x in range(image.width()):
            image.setPixelColor(x, y, QColor("#ef2828") if x < 16 else QColor("#245be8"))
    buffer = QBuffer()
    assert buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    return bytes(buffer.data())


def _import_picture_shape(
    fill: str = '<a:stretch><a:fillRect/></a:stretch>',
    png: bytes | None = None,
) -> tuple[ShapeBlock, dict[str, bytes]]:
    payload = _png_bytes() if png is None else png
    source = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(_DRAWING_TEMPLATE.format(fill=fill)),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId4", type=REL_TYPES.image, target="media/pic.png")]
            ),
            "word/media/pic.png": payload,
        }
    )
    result = run_import(source, opts=RunImportOpts(collect_media_bytes=True))
    shape = next(block for block in result.doc.blocks if isinstance(block, ShapeBlock))
    media = {item.src: item.bytes for item in result.media}
    return shape, media


@pytest.mark.parametrize(
    ("fill", "renderable"),
    [
        ("<a:stretch><a:fillRect/></a:stretch>", True),
        ('<a:srcRect l="10000"/><a:stretch><a:fillRect/></a:stretch>', False),
        ('<a:stretch><a:fillRect l="5000"/></a:stretch>', False),
        ("<a:tile/>", False),
        ("<a:stretch/>", False),
    ],
    ids=("plain-stretch", "source-crop", "fill-rect-inset", "tile", "incomplete-stretch"),
)
def test_shape_picture_fill_only_marks_plain_stretch_for_rendering(
    fill: str, renderable: bool
) -> None:
    shape, _media = _import_picture_shape(fill)

    assert shape.fill_image_stretch is renderable


def test_shape_picture_fill_paints_clipped_image_through_qt_adapter() -> None:
    shape, media = _import_picture_shape()
    placed = _placed_shape_of(shape)
    assert placed.fill_image_src == shape.fill_image_src
    assert placed.fill_image_stretch is True

    image = QImage(120, 120, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    surface = QPainterPaintSurface(image)
    block = PlacedBlock(
        block_id=shape.id,
        x=12,
        y=12,
        first_line_index=0,
        lines=(),
        shape=placed,
    )

    def resolve(src: str) -> QtPaintImage:
        return QtPaintImage(QImage.fromData(media[src]))

    paint_block(surface, block, 0, PaintInputs(image_resolver=resolve))
    surface.end()

    assert image.pixelColor(32, 60) == QColor("#ef2828")
    assert image.pixelColor(88, 60) == QColor("#245be8")
    assert image.pixelColor(13, 13).alpha() == 0


def test_shape_picture_fill_clip_is_restored_before_full_width_stroke() -> None:
    shape, media = _import_picture_shape()
    shape = replace(shape, stroke=ShapeStrokeSolid(color="#19a34a", width_pt=6))
    placed = _placed_shape_of(shape)
    x, y = 20, 12
    image = QImage(140, 120, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    surface = QPainterPaintSurface(image)
    block = PlacedBlock(
        block_id=shape.id,
        x=x,
        y=y,
        first_line_index=0,
        lines=(),
        shape=placed,
    )

    def resolve(src: str) -> QtPaintImage:
        return QtPaintImage(QImage.fromData(media[src]))

    paint_block(surface, block, 0, PaintInputs(image_resolver=resolve))
    surface.end()

    # The centered outline extends outside the ellipse path. The picture clip
    # must be restored before the stroke so this exterior half remains visible.
    assert image.pixelColor(x - 2, y + 48) == QColor("#19a34a")


def test_shape_picture_fill_missing_bitmap_keeps_default_shape_fill() -> None:
    shape, _media = _import_picture_shape()
    placed = _placed_shape_of(shape)
    image = QImage(120, 120, QImage.Format.Format_ARGB32)
    image.fill(QColor(0, 0, 0, 0))
    surface = QPainterPaintSurface(image)
    block = PlacedBlock(
        block_id=shape.id,
        x=12,
        y=12,
        first_line_index=0,
        lines=(),
        shape=placed,
    )

    paint_block(surface, block, 0, PaintInputs(image_resolver=lambda _src: None))
    surface.end()

    assert image.pixelColor(60, 60) == qcolor(SHAPE_DEFAULT_FILL)
    assert image.pixelColor(13, 13).alpha() == 0


class _RecordingDoc:
    def __init__(self) -> None:
        self.ops: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args: Any, **kwargs: Any) -> _RecordingDoc:
            self.ops.append((name, args, kwargs))
            return self

        return record


def test_shape_picture_fill_pdf_clips_image_before_stroke() -> None:
    shape, media = _import_picture_shape()
    rotated_child = replace(shape, rotation=30)
    group = ShapeBlock(
        id="group",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=shape.width_px,
        height_px=shape.height_px,
        align="left",
        group=ShapeGroup(
            children=(ShapeGroupChild(x_px=0, y_px=0, shape=rotated_child),),
            child_offset_x_px=0,
            child_offset_y_px=0,
            child_extent_x_px=shape.width_px,
            child_extent_y_px=shape.height_px,
        ),
        rotation=15,
    )
    placed = _placed_shape_of(group)
    assert placed.children is not None
    child = placed.children[0].shape
    assert child.fill_image_src == shape.fill_image_src
    assert child.fill_image_stretch is True
    source = shape.fill_image_src
    assert source is not None
    doc = _RecordingDoc()
    warnings: list[tuple[str, str | None]] = []
    ctx = PaintCtx(
        doc=doc,
        font=lambda _family, _bold, _italic: "unused",
        image=lambda src: media.get(src),
        warn=lambda code, detail=None: warnings.append((code, detail)),
    )

    paint_placed_shape_pdf(ctx, placed, 8, 12)

    names = [name for name, _args, _kwargs in doc.ops]
    assert names.index("clip") < names.index("image") < names.index("stroke")
    rotations = [args[0] for name, args, _kwargs in doc.ops if name == "rotate"]
    assert rotations == [15, 30]
    assert "fill" not in names
    image_call = next(args for name, args, _kwargs in doc.ops if name == "image")
    assert image_call == (media[source], 8, 12, child.width, child.height)
    assert warnings == []
