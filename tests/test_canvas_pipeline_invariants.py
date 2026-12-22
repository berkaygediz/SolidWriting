# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A1 canvas pipeline regressions: gesture zoom, deadlines, budgets, DPR, caret."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QEventPoint, QPointingDevice, QTouchEvent
from PySide6.QtWidgets import QApplication

from solidwriting.layout.geometry import CaretRect
from solidwriting.layout.layout_tree import LayoutTree, Page
from solidwriting.model.document import PageMargins
from solidwriting.ui.paint_layer import (
    PageSurface,
    PaintLayer,
    PaintLayerOptions,
    RemoteCaret,
    create_paint_layer,
)
from solidwriting.ui.renderer import PaintInputs
from solidwriting.ui.scene import PaintView
from solidwriting.ui.theme import DEFAULT_THEME

MARGINS = PageMargins(top=0.0, right=0.0, bottom=0.0, left=0.0)
CARET = CaretRect(page_index=0, x=30.0, y=40.0, height=18.0)


def page(index: int, *, width: float = 200.0, height: float = 300.0) -> Page:
    return Page(
        index=index,
        number=index + 1,
        blocks=(),
        width_px=width,
        height_px=height,
        margin_px=MARGINS,
        content_top_px=0.0,
        content_bottom_px=height,
    )


def tree_of(*pages: Page) -> LayoutTree:
    first = pages[0]
    return LayoutTree(
        pages=tuple(pages),
        page_width_px=first.width_px,
        page_height_px=first.height_px,
        margin_px=MARGINS,
    )


class ToggleDprView(PaintView):
    def __init__(self, dpr: float = 1.0, opts: PaintLayerOptions | None = None) -> None:
        self._dpr = dpr
        super().__init__(opts=opts)

    def device_pixel_ratio(self) -> float:
        return self._dpr


@pytest.fixture
def make_view(qapp: Any) -> Iterator[Callable[..., PaintView]]:
    del qapp
    made: list[PaintView] = []

    def factory(view: PaintView | None = None) -> PaintView:
        view = view if view is not None else PaintView()
        view.show()
        made.append(view)
        return view

    yield factory
    for view in made:
        view.layer.destroy()
        view.close()


# --- deterministic fake host for deadline tests ------------------------------


@dataclass
class TimedSurface(PageSurface):
    index: int
    chrome: bool
    clock: list[float]
    cost_ms: float
    geometry: tuple[float, float, float, float] | None = None
    mounted: bool = False
    renders: list[PaintInputs] = field(default_factory=list)

    def mount(self) -> None:
        self.mounted = True

    def unmount(self) -> None:
        self.mounted = False

    def is_mounted(self) -> bool:
        return self.mounted

    def render(self, page_obj: Page, inputs: PaintInputs) -> None:
        del page_obj
        self.renders.append(inputs)
        self.clock[0] += self.cost_ms

    def set_geometry(self, left: float, top: float, width: float, height: float) -> None:
        self.geometry = (left, top, width, height)

    def set_caret_overlay(self, caret: CaretRect | None) -> None:
        del caret

    def set_caret_blink(self, visible: bool) -> None:
        del visible

    def set_remote_overlays(self, carets: Sequence[RemoteCaret]) -> None:
        del carets


class TimedHost:
    def __init__(self, clock: list[float], *, cost_ms: float = 20.0) -> None:
        self.clock = clock
        self.cost_ms = cost_ms
        self._theme = DEFAULT_THEME
        self._dpr = 1.0
        self._container = (400.0, 400.0)
        self.scroll = (0.0, 0.0)
        self.zoom = 1.0
        self.surfaces: list[TimedSurface] = []
        self.layer: PaintLayer | None = None

    @property
    def theme(self) -> Any:
        return self._theme

    def bind_layer(self, layer: PaintLayer) -> None:
        self.layer = layer

    def make_surface(self, page_index: int, chrome: bool) -> PageSurface:
        surface = TimedSurface(page_index, chrome, self.clock, self.cost_ms)
        self.surfaces.append(surface)
        return surface

    def drop_surface(self, surface: PageSurface) -> None:
        del surface

    def device_pixel_ratio(self) -> float:
        return self._dpr

    def container_client_size(self) -> tuple[float, float]:
        return self._container

    def scroll_offset(self) -> tuple[float, float]:
        return self.scroll

    def scroll_by(self, dx: float, dy: float) -> None:
        self.scroll = (self.scroll[0] + dx, self.scroll[1] + dy)

    def client_to_scene(self, x: float, y: float) -> tuple[float, float]:
        return ((x + self.scroll[0]) / self.zoom, (y + self.scroll[1]) / self.zoom)

    def exposed_scene_rect(self) -> tuple[float, float, float, float]:
        x, y = self.client_to_scene(0.0, 0.0)
        return (x, y, self._container[0] / self.zoom, self._container[1] / self.zoom)

    def apply_zoom(self, zoom: float) -> None:
        self.zoom = zoom

    def set_scene_rect(self, width: float, height: float) -> None:
        del width, height

    def materialize_page(self, page_index: int) -> Page | None:
        del page_index
        return None


def test_a1_pinch_gesture_updates_only_view_transform_until_end(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view()
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    image = surface.image
    assert image is not None
    geometry = view.layer.page_geometry(0)
    mounted = view.layer.mounted_pages()
    assert view.layer.dirty_pages() == ()

    view.layer.begin_zoom_gesture()
    for zoom in (1.15, 1.3, 1.45):
        view.layer.set_zoom(zoom)  # an in-gesture set_zoom must stay transform-only
        assert view.transform().m11() == pytest.approx(zoom)
        assert view.layer.zoom == pytest.approx(zoom)
        assert view.layer.page_geometry(0) == geometry
        assert view.layer.dirty_pages() == ()
        assert surface.image is image
        assert view.layer.mounted_pages() == mounted
    view.layer.end_zoom_gesture()
    assert view.transform().m11() == pytest.approx(1.45)
    assert view.layer.page_geometry(0)[0] == pytest.approx(
        (view.container_client_size()[0] / 1.45 - geometry[2]) / 2
    )
    view.layer.flush()
    assert surface.image is not None
    width, height = surface.image.width(), surface.image.height()
    assert (width, height) == (
        round(geometry[2] * 1.45),
        round(geometry[3] * 1.45),
    )


def test_a1_touch_pinch_routes_through_transform_only_gesture(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of(*[f"pinch line {i}" for i in range(60)]))
    editor.window.resize(900, 500)
    editor.window.show()
    qapp.processEvents()
    editor.view.layer.flush()
    layer = editor.view.layer
    start_zoom = layer.get_zoom()
    start_geometry = layer.page_geometry(0)
    surfaces = dict(editor.view.surfaces)
    images = {
        index: surface.image
        for index, surface in surfaces.items()
        if surface.image is not None
    }
    assert images
    dev = QPointingDevice(
        "pinch-a1",
        1,
        QPointingDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QPointingDevice.Capability.Position,
        10,
        0,
    )
    p0_a = QEventPoint(0, QEventPoint.State.Pressed, QPointF(200.0, 200.0), QPointF(200.0, 200.0))
    p1_a = QEventPoint(1, QEventPoint.State.Pressed, QPointF(300.0, 200.0), QPointF(300.0, 200.0))
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [p0_a, p1_a]),
    )
    assert layer.zoom_gesture_active is True
    p0_b = QEventPoint(0, QEventPoint.State.Updated, QPointF(150.0, 200.0), QPointF(150.0, 200.0))
    p1_b = QEventPoint(1, QEventPoint.State.Updated, QPointF(350.0, 200.0), QPointF(350.0, 200.0))
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchUpdate, dev, Qt.KeyboardModifier.NoModifier, [p0_b, p1_b]),
    )
    assert editor.view.transform().m11() > start_zoom
    assert layer.get_zoom() == pytest.approx(editor.view.transform().m11())
    assert layer.page_geometry(0) == start_geometry
    assert layer.dirty_pages() == ()
    assert all(
        surfaces[index].image is image
        for index, image in images.items()
    )
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [p0_b]),
    )
    assert layer.zoom_gesture_active is False
    assert layer.page_geometry(0) != start_geometry
    assert layer.dirty_pages() != ()
    layer.flush()
    assert surfaces[0].image is not None
    assert surfaces[0].image.width() == round(
        start_geometry[2] * layer.get_zoom()
    )


def test_a1_zoom_gesture_commits_crisp_raster_on_end(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view(ToggleDprView(2.0))
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    before = surface.image
    assert before is not None
    view.layer.begin_zoom_gesture()
    view.layer.update_zoom_gesture(1.5)
    assert surface.image is before
    assert view.layer.dirty_pages() == ()
    view.layer.end_zoom_gesture()
    assert 0 in view.layer.dirty_pages()
    view.layer.flush()
    assert surface.image is not None
    _left, _top, width, height = view.layer.page_geometry(0)
    assert (surface.image.width(), surface.image.height()) == (
        round(width * 2.0 * 1.5),
        round(height * 2.0 * 1.5),
    )
    snapshot = view.snapshot()
    assert snapshot.pixelColor(4, 4) == QColor(DEFAULT_THEME.canvas_background)


def test_a1_flush_slice_budgets_exposed_pages_and_completes(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    del qapp
    clock = [0.0]
    host = TimedHost(clock, cost_ms=20.0)
    layer = create_paint_layer(host, PaintLayerOptions(chrome=False))
    try:
        layer.set_tree(tree_of(*(page(i, width=200.0, height=50.0) for i in range(10))))
        layer.flush()
        assert len(layer.mounted_pages()) == 10
        for surface in host.surfaces:
            surface.renders.clear()
        monkeypatch.setattr(
            "solidwriting.ui.paint_layer.time",
            SimpleNamespace(perf_counter=lambda: clock[0]),
        )
        monkeypatch.setattr("solidwriting.ui.paint_layer._FLUSH_SLICE_MS", 5.0)
        clock[0] = 0.0
        for index in layer.mounted_pages():
            layer._dirty[index] = None
        layer._flush_slice()
        # One render costs 20 ms > the 5 ms slice budget: only the first
        # (current/top) exposed page paints in this turn and the rest stay dirty.
        assert len(host.surfaces[0].renders) == 1
        assert len(layer.dirty_pages()) == 9
        assert layer._flush_timer is not None and layer._flush_timer.isActive()
        turns = 1
        while layer.dirty_pages():
            layer._flush_slice()
            turns += 1
            assert turns <= 20
        assert turns == 10
        assert sorted(len(surface.renders) for surface in host.surfaces) == [1] * 10
    finally:
        layer.destroy()


def test_a1_flush_slice_page_budget_caps_fast_pages(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    del qapp
    clock = [0.0]
    host = TimedHost(clock, cost_ms=0.0)
    layer = create_paint_layer(host, PaintLayerOptions(chrome=False))
    try:
        layer.set_tree(tree_of(*(page(i, width=200.0, height=50.0) for i in range(10))))
        layer.flush()
        for surface in host.surfaces:
            surface.renders.clear()
        monkeypatch.setattr(
            "solidwriting.ui.paint_layer.time",
            SimpleNamespace(perf_counter=lambda: clock[0]),
        )
        for index in layer.mounted_pages():
            layer._dirty[index] = None
        layer._flush_slice()
        painted = sum(len(surface.renders) for surface in host.surfaces)
        assert 1 <= painted <= 4
        assert painted < len(layer.mounted_pages())
        assert layer.dirty_pages()
        turns = 1
        while layer.dirty_pages():
            layer._flush_slice()
            turns += 1
            assert turns <= 10
        assert turns <= 4
        assert sorted(len(surface.renders) for surface in host.surfaces) == [1] * 10
    finally:
        layer.destroy()


def test_a1_page_raster_clamps_to_pixel_budget_and_reuses_buffer(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view(PaintView(opts=PaintLayerOptions(max_raster_pixels=150_000)))
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    view.layer.set_zoom(3.0)
    view.layer.flush()
    image = surface.image
    assert image is not None
    assert 0 < image.width() * image.height() <= 150_000
    assert image.width() / image.height() == pytest.approx(200.0 / 300.0, rel=0.02)
    same = image
    view.layer.invalidate_pages([0])
    view.layer.flush()
    assert surface.image is same  # same target size reuses the QImage allocation


def test_a1_lru_raster_budget_evicts_oldest_and_rerenders_on_reuse(
    qapp: Any,
) -> None:
    del qapp
    view = PaintView(
        opts=PaintLayerOptions(
            chrome=False,
            max_raster_pixels=0,
            raster_budget_bytes=60_000,
        )
    )
    try:
        view.show()
        view.resize(400, 100)
        pages = [page(i, width=100.0, height=25.0) for i in range(10)]
        view.layer.set_tree(tree_of(*pages))
        view.layer.flush()
        mounted = view.layer.mounted_pages()
        assert len(mounted) >= 6
        x, y, w, h = view.exposed_scene_rect()
        exposed = {
            index
            for index in mounted
            if min(view.layer.page_geometry(index)[1] + 25.0, y + h)
            > max(view.layer.page_geometry(index)[1], y)
        }
        protected_bytes = len(exposed) * 10_000
        assert protected_bytes <= 60_000

        def total_bytes() -> int:
            return sum(
                surface.image.sizeInBytes()
                for surface in view.surfaces.values()
                if surface.image is not None
            )

        assert total_bytes() <= 60_000
        kept = [
            index
            for index in mounted
            if view.surfaces[index].image is not None
        ]
        assert set(exposed).issubset(kept)
        evicted = [index for index in mounted if index not in kept]
        non_exposed = [index for index in mounted if index not in exposed]
        assert evicted == non_exposed[: len(non_exposed) - (60_000 // 10_000 - len(exposed))]

        # Re-rendering an evicted mounted page restores it and evicts the LRU
        # non-exposed raster instead of growing past the budget.
        victim = evicted[0]
        view.layer.invalidate_pages([victim])
        view.layer.flush()
        assert view.surfaces[victim].image is not None
        assert view.surfaces[victim].image.sizeInBytes() == 10_000
        assert total_bytes() <= 60_000

        # A mounted visible page whose raster was dropped is re-dirtied by the
        # mount-window pass and repainted on the next flush.
        exposed_victim = sorted(exposed)[0]
        view.surfaces[exposed_victim].drop_raster()
        view.layer._dirty.clear()
        view.layer.refresh_mounts()
        assert exposed_victim in view.layer.dirty_pages()
        view.layer.flush()
        assert view.surfaces[exposed_victim].image is not None
        assert view.surfaces[exposed_victim].image.sizeInBytes() == 10_000
        assert total_bytes() <= 60_000
    finally:
        view.layer.destroy()
        view.close()


def test_a1_device_pixel_ratio_change_invalidates_and_rerasterizes(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view(ToggleDprView(1.0))
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    assert surface.image is not None and surface.image.width() == 200
    old = surface.image
    view._dpr = 2.0
    QApplication.sendEvent(view, QEvent(QEvent.Type.DevicePixelRatioChange))
    assert 0 in view.layer.dirty_pages()
    view.layer.flush()
    assert surface.image is not None
    assert surface.image is not old
    assert (surface.image.width(), surface.image.height()) == (400, 600)


def test_a1_screen_change_handler_invalidates_new_dpr(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view(ToggleDprView(1.0))
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    view._dpr = 1.5
    view._on_screen_changed(None)
    assert 0 in view.layer.dirty_pages()
    view.layer.flush()
    assert surface.image is not None
    assert (surface.image.width(), surface.image.height()) == (300, 450)


def test_a1_low_res_preview_pass_precedes_crisp_settle(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view(PaintView(opts=PaintLayerOptions(preview_quality=0.5)))
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    view.layer.set_zoom(3.0)
    view.layer._flush_slice()
    assert surface.image is not None
    assert (surface.image.width(), surface.image.height()) == (300, 450)
    assert 0 in view.layer.dirty_pages()  # preview keeps the page dirty for the crisp pass
    view.layer._flush_slice()
    assert (surface.image.width(), surface.image.height()) == (600, 900)
    assert view.layer.dirty_pages() == ()


def test_a1_caret_overlay_updates_only_small_region_without_reraster(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view()
    view.resize(600, 800)
    view.layer.set_tree(tree_of(page(0)))
    view.layer.flush()
    surface = view.surfaces[0]
    page_image = surface.image
    assert page_image is not None
    updates: list[tuple[object, ...]] = []
    surface.update = lambda *args: updates.append(args)  # type: ignore[method-assign]
    view.layer.set_caret(CARET)
    assert surface.image is page_image  # caret overlay never re-rasterizes the page
    assert updates and len(updates[-1]) == 1
    overlay_rect = updates[-1][0]
    assert isinstance(overlay_rect, QRectF)
    assert overlay_rect.width() * overlay_rect.height() < 200.0 * 300.0 * 0.05
    left, top, _w, _h = view.layer.page_geometry(0)
    snapshot = view.snapshot()
    bar = view.mapFromScene(left + CARET.x, top + CARET.y + 8.0)
    assert snapshot.pixelColor(round(bar.x()), round(bar.y())) == QColor(DEFAULT_THEME.caret)
    updates.clear()
    surface.set_caret_blink(False)
    assert surface.image is page_image
    assert updates and isinstance(updates[0][0], QRectF)
    assert updates[0][0].width() * updates[0][0].height() < 200.0 * 300.0 * 0.05
    snapshot = view.snapshot()
    assert snapshot.pixelColor(round(bar.x()), round(bar.y())) == QColor("#ffffff")
