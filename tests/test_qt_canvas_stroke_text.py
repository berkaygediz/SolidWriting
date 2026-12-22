# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Outlined (stroke-mode) text on the Qt canvas.

Custom blocks paint through ``QPainterPaintSurface``; the PaintSurface protocol
declares ``stroke_text`` so the same block renders an *outline* there instead
of silently falling back to a fill. Geometry mirrors ``fill_text`` (shared
``_text_geometry``), so an outlined run sits exactly where the filled run
would. Qt pens do not outline filled ``drawText`` glyphs — the adapter uses
a ``QTextCharFormat::setTextOutline`` format on a ``QTextLayout``.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QImage

from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.record_ctx import RecordingPaintSurface

_W, _H = 120, 60


def ink_bbox(image: QImage) -> tuple[int, int, int, int]:
    top = bottom = left = right = -1
    for y in range(_H):
        for x in range(_W):
            if QColor(image.pixel(x, y)).lightness() > 250:
                continue
            if top < 0:
                top = y
            bottom = y
            left = x if left < 0 else min(left, x)
            right = max(right, x)
    return top, bottom, left, right


def surface() -> tuple[QImage, QPainterPaintSurface]:
    image = QImage(_W, _H, QImage.Format_ARGB32)
    image.fill(QColor(255, 255, 255))
    ctx = QPainterPaintSurface(image)
    ctx.font = "20px Arial"
    return image, ctx


def test_stroke_text_paints_outline_not_fill() -> None:
    stroke_img, sc = surface()
    sc.stroke_style = "#ff0000"
    sc.fill_style = "#0000ff"
    sc.line_width = 2.0
    sc.stroke_text("H", 10, 40)
    sc.end()

    red_dominant = 0
    blue_dominant = 0
    for y in range(_H):
        for x in range(_W):
            c = QColor(stroke_img.pixel(x, y))
            if c.red() > c.green() and c.red() > c.blue():
                red_dominant += 1
            if c.blue() > c.red() and c.blue() > c.green():
                blue_dominant += 1
    assert red_dominant > 0
    assert blue_dominant == 0


def test_stroke_text_sits_where_fill_text_sits() -> None:
    stroke_img, sc = surface()
    sc.stroke_style = "#000000"
    sc.line_width = 2.0
    sc.stroke_text("H", 10, 40)
    sc.end()

    fill_img, fc = surface()
    fc.fill_style = "#000000"
    fc.fill_text("H", 10, 40)
    fc.end()

    _s_top, _s_bottom, s_left, s_right = ink_bbox(stroke_img)
    _f_top, _f_bottom, f_left, f_right = ink_bbox(fill_img)
    assert abs(s_left - f_left) <= 2
    assert abs(s_right - f_right) <= 2


def test_stroke_text_records_on_the_recording_surface() -> None:
    canvas = RecordingPaintSurface()
    canvas.stroke_text("H", 10, 40)
    canvas.stroke_text("H", 10, 40, 40.0)
    calls = [op for op in canvas.ops if op[0] == "call"]
    assert ["call", "stroke_text", "H", 10, 40] in calls
    assert ["call", "stroke_text", "H", 10, 40, 40.0] in calls
