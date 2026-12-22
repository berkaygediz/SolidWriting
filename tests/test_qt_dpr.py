# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DPR > 1 verification - backing store, hairlines, snapshot at 2x."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QImage
from qt_fixture import load_fixture_tree

from solidwriting.layout.layout_tree import Page
from solidwriting.model.document import PageMargins
from solidwriting.ui.qt_canvas import QPainterPaintSurface
from solidwriting.ui.renderer import PaintInputs, paint_page
from solidwriting.ui.scene import PaintView

#: Synthetic page box (paint helper geometry) - 816×1056 Letter.
MARGINS = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
#: ``theme.grid_mesh`` = ``rgba(0,0,0,0.08)`` over a white floor: a fully
#: covered pixel reads ``255 × 0.92 = 234.6 -> 235``, i.e. delta 20.4.
GRID_DELTA = 255.0 * 0.08
#: Grid step in document px ( / ``PaintInputs.grid_spacing_px``).
GRID_STEP = 24.0
#: ``theme.canvas_background`` - the gutter above the page box.
CANVAS = "#e8eaed"


def white_page(width: float = 816.0, height: float = 1056.0) -> Page:
    """An empty white page - no content, so only the floor + grid paint."""
    return Page(
        index=0,
        number=1,
        blocks=(),
        width_px=width,
        height_px=height,
        margin_px=MARGINS,
        content_top_px=96.0,
        content_bottom_px=height - 96.0,
    )


def paint_at_scale(page: Page, scale: float, *, grid: bool = False) -> QImage:
    """One direct ``paint_page`` pass at ``scale``."""
    width, height = round(page.width_px * scale), round(page.height_px * scale)
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("#ffffff"))
    inputs = PaintInputs(scale=scale, show_grid=grid, grid_spacing_px=GRID_STEP)
    with QPainterPaintSurface(image) as ctx:
        paint_page(ctx, page, inputs)
    return image


class HiDpiPaintView(PaintView):
    """A ``PaintView`` that reports a HiDPI ``device_pixel_ratio``."""

    def __init__(self, dpr: float) -> None:
        super().__init__()
        self._dpr = dpr

    def device_pixel_ratio(self) -> float:
        return self._dpr


@pytest.fixture
def make_view() -> Iterator[Callable[[PaintView], PaintView]]:
    """Views built here are destroyed with their layer (stops the timers)."""
    made: list[PaintView] = []

    def factory(view: PaintView) -> PaintView:
        view.show()  # offscreen: applies the deferred resize synchronously
        made.append(view)
        return view

    yield factory
    for view in made:
        view.layer.destroy()
        view.close()


# --- the platform value + the protocol seam ----------------------------------


def test_paint_view_reports_the_platform_device_pixel_ratio(
    make_view: Callable[[PaintView], PaintView],
) -> None:
    """``PaintView.device_pixel_ratio`` is Qt's own ``devicePixelRatioF``."""
    view = make_view(PaintView())
    assert view.device_pixel_ratio() == float(view.devicePixelRatioF())
    # The offscreen QPA has no HiDPI screen - the baseline every reference pins.
    assert view.device_pixel_ratio() == 1.0


def test_device_pixel_ratio_reaches_paint_inputs_through_the_host(
    make_view: Callable[[PaintView], PaintView],
) -> None:
    """``scale = host.device_pixel_ratio() × zoom``, end to end."""
    view = make_view(HiDpiPaintView(2.0))
    view.resize(600, 800)
    view.layer.set_tree(load_fixture_tree("01_plain_wrapping"))
    view.layer.flush()
    assert view.device_pixel_ratio() == 2.0
    assert view.layer._paint_inputs().scale == pytest.approx(2.0)  # dpr 2 × zoom 1
    view.layer.set_zoom(1.5)
    view.layer.flush()
    assert view.layer._paint_inputs().scale == pytest.approx(3.0)  # dpr 2 × zoom 1.5


# --- backing-store geometry  ------------------------------------


@pytest.mark.parametrize("dpr", [1.0, 2.0])
@pytest.mark.parametrize("zoom", [1.0, 2.0])
def test_backing_bitmap_is_round_rect_times_dpr_times_zoom(
    make_view: Callable[[PaintView], PaintView],
    dpr: float,
    zoom: float,
) -> None:
    """Backing bitmap is round rect times dpr times zoom."""
    view = make_view(HiDpiPaintView(dpr))
    view.resize(600, 900)
    view.layer.set_tree(load_fixture_tree("01_plain_wrapping"))
    view.layer.flush()
    if zoom != 1.0:
        view.layer.set_zoom(zoom)
        view.layer.flush()
    surface = view.surfaces[0]
    _left, _top, width, height = view.layer.page_geometry(0)
    assert surface.image is not None
    assert (surface.image.width(), surface.image.height()) == (
        round(width * dpr * zoom),
        round(height * dpr * zoom),
    )


def test_snapshot_is_non_blank_at_2x(make_view: Callable[[PaintView], PaintView]) -> None:
    """The 2x page still composes into the viewport: white box + dark text."""
    view = make_view(HiDpiPaintView(2.0))
    view.resize(1000, 1150)
    view.layer.set_tree(load_fixture_tree("01_plain_wrapping"))
    view.layer.flush()
    snapshot = view.snapshot()
    assert (snapshot.width(), snapshot.height()) == (
        view.viewport().width(),
        view.viewport().height(),
    )
    dark = sum(
        1
        for y in range(0, snapshot.height(), 4)
        for x in range(0, snapshot.width(), 4)
        if snapshot.pixelColor(x, y).red() < 128
    )
    assert dark > 0, "blank snapshot at dpr=2"
    left, top, _width, _height = view.layer.page_geometry(0)
    # The page centre can contain a glyph, depending on the fonts already
    # loaded by other tests. Sample the empty page margin in viewport space.
    margin = view.mapFromScene(QPointF(left + 24, top + 24))
    assert snapshot.pixelColor(margin) == QColor("#ffffff")  # the page box floor
    assert snapshot.pixelColor(4, 4) == QColor(CANVAS)  # the gutter above it


# --- hairlines in device pixels  --------------------------------


@pytest.mark.parametrize("scale", [1.0, 2.0, 4.0])
def test_grid_hairline_is_one_device_pixel_at_every_scale(scale: float) -> None:
    """``line_width = 1/scale`` ⇒ exactly one device-pixel row, crisp, no spill.

    ``ink`` is the cross-section coverage of one horizontal grid line (rows
    ``r±1`` must be untouched); a regression to a document-space ``line_width``
    would read ≈``scale`` here instead of ≈1.
    """
    page = white_page()
    image = paint_at_scale(page, scale, grid=True)
    assert (image.width(), image.height()) == (
        round(page.width_px * scale),
        round(page.height_px * scale),
    )
    # Line centre: (_round(24) + 0.5/scale) × scale = 24×scale + 0.5 device px.
    row = int(GRID_STEP * scale)
    # Columns between two vertical lines (device x = 24×scale, 48×scale).
    cols = range(int(GRID_STEP * scale) + 2, int(2 * GRID_STEP * scale) - 2)
    ink = [(255.0 - image.pixelColor(x, row).red()) / GRID_DELTA for x in cols]
    above = max(255 - image.pixelColor(x, row - 1).red() for x in cols)
    below = max(255 - image.pixelColor(x, row + 1).red() for x in cols)
    mean = sum(ink) / len(ink)
    assert 0.85 <= mean <= 1.15, f"scale {scale}: hairline ink {mean:.3f} device px"
    assert above == 0 and below == 0, f"scale {scale}: hairline bled out of row {row}"


def test_grid_hairline_occupies_one_row_at_both_scales() -> None:
    """Same 1-device-px line at dpr 1 and 2: both crisp, both a single row -
    crispness is bought in DEVICE px (``1/scale``), not in document px."""
    page = white_page()
    for scale in (1.0, 2.0):
        image = paint_at_scale(page, scale, grid=True)
        row = int(GRID_STEP * scale)
        # Columns between the 2nd and 3rd vertical line (48×scale, 72×scale).
        cols = range(int(2 * GRID_STEP * scale) + 2, int(3 * GRID_STEP * scale) - 2)
        covered = [
            r
            for r in (row - 1, row, row + 1)
            if any(image.pixelColor(x, r).red() < 250 for x in cols)
        ]
        assert covered == [row], f"scale {scale}: covered rows {covered}"
