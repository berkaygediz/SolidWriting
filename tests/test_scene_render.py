# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.scene`` - the Qt host (``PageItem`` + ``PaintView``)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import CaretRect, Rect
from solidwriting.layout.layout_tree import LayoutTree, Page
from solidwriting.model.document import PageMargins
from solidwriting.model.persist_serialize import deserialize_document, from_json
from solidwriting.ui.paint_layer import PaintLayerOptions, RemoteCaret
from solidwriting.ui.scene import PageItem, PaintView
from solidwriting.ui.theme import DEFAULT_THEME

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "layout"
MARGINS = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
BACKGROUND = QColor(DEFAULT_THEME.canvas_background)


# --- helpers ----------------------------------------------------------------


def page(index: int, *, height: float = 300.0, width: float = 200.0) -> Page:
    """An empty white page with exact dimensions (no blocks to paint)."""
    return Page(
        index=index,
        number=index + 1,
        blocks=(),
        width_px=width,
        height_px=height,
        margin_px=MARGINS,
        content_top_px=96.0,
        content_bottom_px=height - 96.0,
    )


def tree_of(*pages: Page) -> LayoutTree:
    first = pages[0] if pages else page(0)
    return LayoutTree(
        pages=tuple(pages),
        page_width_px=first.width_px,
        page_height_px=first.height_px,
        margin_px=MARGINS,
    )


def load_tree(fixture: str) -> LayoutTree:
    """Lay out a shared layout fixture through the fixture path."""
    snap = from_json(json.loads((FIXTURE_DIR / f"{fixture}.json").read_text(encoding="utf-8")))
    return create_layout_engine().layout(deserialize_document(snap))


def px(image: QImage, x: float, y: float) -> QColor:
    """One sampled pixel; scene (x, y) == viewport (x, y) at zoom 1, scroll 0."""
    xi, yi = round(x), round(y)
    assert 0 <= xi < image.width() and 0 <= yi < image.height(), (xi, yi, image.size())
    return image.pixelColor(xi, yi)


@pytest.fixture
def make_view() -> Iterator[Callable[..., PaintView]]:
    """Factory that destroys every view's layer (stops its timers) on teardown."""
    made: list[PaintView] = []

    def factory(*args: object, **kwargs: object) -> PaintView:
        view = PaintView(*args, **kwargs)
        # A hidden top-level defers its resize event (the viewport would stay
        # at Qt's 640×480 default); offscreen show() applies it synchronously
        # so every later resize() reaches refresh_layout immediately.
        view.show()
        made.append(view)
        return view

    yield factory
    for view in made:
        view.layer.destroy()


def build(
    make_view: Callable[..., PaintView],
    *pages: Page,
    size: tuple[int, int] = (400, 500),
    opts: PaintLayerOptions | None = None,
) -> PaintView:
    """A resized view with ``pages`` laid out (resize BEFORE set_tree)."""
    view = make_view(opts=opts)
    view.resize(*size)
    view.layer.set_tree(tree_of(*pages))
    return view


# --- background + page rendering ---------------------------------------------


def test_snapshot_is_the_canvas_background_before_any_pages(
    make_view: Callable[..., PaintView],
) -> None:
    view = make_view()
    view.resize(400, 500)
    image = view.snapshot()
    assert image.size() == view.viewport().size()  # the vertical bar is reserved
    assert px(image, 200, 250) == BACKGROUND  # DEFAULT_THEME.canvas_background


def test_page_renders_white_with_shadow_and_background(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, page(0))
    view.layer.flush()
    left, top, width, height = view.layer.page_geometry(0)
    image = view.snapshot()
    # the white page box (background:#fff + the page floor paint)
    assert px(image, left + width / 2, top + height / 2) == QColor("#ffffff")
    # above the page: the wrap's background, untouched by the shadow
    assert px(image, left + width / 2, 8) == BACKGROUND
    # just left of the box: the box-shadow band is darker than the canvas
    edge = px(image, left - 3, top + height / 2)
    assert edge.red() < BACKGROUND.red()
    assert edge.red() > 60  # translucent, not a black block


def test_paint_page_fixture_draws_text_through_the_view(
    make_view: Callable[..., PaintView],
) -> None:
    """End to end: fixture tree → layer → PageItem bitmap → snapshot pixels."""
    view = make_view()
    view.resize(600, 800)
    view.layer.set_tree(load_tree("01_plain_wrapping"))
    view.layer.flush()
    left, top, width, height = view.layer.page_geometry(0)
    image = view.snapshot()
    assert px(image, 8, 5) == BACKGROUND  # above the page box (top = 24)
    # the top margin is clean floor …
    center_x = left + width / 2
    assert px(image, center_x, top + 40) == QColor("#ffffff")
    # … and the body region carries dark text pixels
    content_top = round(top + 100)
    dark = sum(
        1
        for y in range(content_top, min(round(top + height) - 10, image.height()), 3)
        for x in range(0, image.width(), 3)
        if px(image, x, y).red() < 128
    )
    assert dark > 0


# --- overlays  -------------------


def test_local_caret_paints_the_theme_color_and_blinks(
    make_view: Callable[..., PaintView],
) -> None:
    view = build(make_view, page(0))
    left, top, _width, _height = view.layer.page_geometry(0)
    caret = CaretRect(page_index=0, x=50.0, y=60.0, height=16.0)
    view.layer.set_caret(caret)
    bar = (left + 50 - 0.5, top + 68)  # left = x·zoom − 1 ⇒ 2px bar centred near x+1
    image = view.snapshot()
    assert px(image, *bar) == QColor(DEFAULT_THEME.caret)
    # the blink phase is pushed by the layer; hidden → the page shows through
    view.surfaces[0].set_caret_blink(False)
    image = view.snapshot()
    assert px(image, *bar) == QColor("#ffffff")


def test_remote_selection_caret_and_flag_paint(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, page(0))
    left, top, _width, _height = view.layer.page_geometry(0)
    remote = RemoteCaret(
        site_id="s1",
        color="#ff0000",
        label="Ada",
        rect=CaretRect(page_index=0, x=10.0, y=40.0, height=16.0),
        rects=(Rect(page_index=0, x=20.0, y=100.0, width=40.0, height=10.0),),
    )
    view.layer.set_remote_carets((remote,))
    image = view.snapshot()
    # focus bar: 2px in the site colour (left = x·zoom − 1)
    assert px(image, left + 10 - 0.5, top + 48) == QColor("#ff0000")
    # selection: the colour at .36 opacity over the white page
    sel = px(image, left + 40, top + 105)
    assert sel.red() >= 250 and 150 <= sel.green() <= 175
    # the label pill sits above the bar (13px tall, site colour background)
    flag = any(
        px(image, x, y) == QColor("#ff0000")
        for x in range(round(left + 8), round(left + 45))
        for y in range(round(top + 27), round(top + 40))
    )
    assert flag


def test_overlays_of_other_pages_stay_hidden(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, page(0), page(1))
    view.layer.flush()
    view.layer.set_remote_carets(
        (
            RemoteCaret(
                site_id="s1",
                color="#ff0000",
                label="Ada",
                rect=CaretRect(page_index=1, x=10.0, y=40.0, height=16.0),
            ),
        )
    )
    left0, top0, _, _ = view.layer.page_geometry(0)
    image = view.snapshot()
    # page 0 must stay untouched (its own box is white where the bar would be)
    assert px(image, left0 + 10 - 0.5, top0 + 48) == QColor("#ffffff")
    # … while page 1 shows the caret (its geometry is below the viewport top)
    left1, top1, _, _ = view.layer.page_geometry(1)
    if 0 <= round(top1 + 48) < image.height():
        assert px(image, left1 + 10 - 0.5, top1 + 48) == QColor("#ff0000")


# --- virtualization + scrollbars  ---------------------


def test_mount_window_follows_the_vertical_scrollbar(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, *(page(i) for i in range(4)), size=(400, 300))
    # viewport (298 tall) + 100% overscan covers rows y ≤ 596 → pages 0 and 1
    assert view.layer.mounted_pages() == (0, 1)
    assert all(view.surfaces[i].is_mounted() for i in (0, 1))
    survivor = view.surfaces[1]
    view.verticalScrollBar().setValue(700)  # host scroll → refresh_mounts
    assert view.layer.mounted_pages() == (1, 2, 3)
    assert 0 not in view.surfaces  # the scrolled-away item is dropped, not parked
    assert view.surfaces[1] is survivor  # in-window pages keep their item identity


def test_exposed_scene_rect_tracks_scroll_and_zoom(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, page(0), size=(400, 300))
    width, height = view.container_client_size()
    assert view.exposed_scene_rect() == pytest.approx((0.0, 0.0, width, height))
    view.verticalScrollBar().setValue(20)  # scroll 20 display px = 20 scene px
    assert view.exposed_scene_rect()[1] == pytest.approx(20.0)
    view.layer.set_zoom(2.0)  # the same 20 display px are now 10 scene px
    assert view.exposed_scene_rect() == pytest.approx((0.0, 10.0, width / 2, height / 2))


# --- zoom  ----------------------------------------------------


def test_zoom_drives_the_view_transform_and_still_renders(
    make_view: Callable[..., PaintView],
) -> None:
    view = build(make_view, page(0))
    view.layer.flush()
    view.layer.set_zoom(2.0)
    view.layer.flush()
    assert view.zoom == 2.0
    assert view.transform().m11() == 2.0 and view.transform().m22() == 2.0
    left, top, width, height = view.layer.page_geometry(0)
    left_of_page = view.container_client_size()[0] / 2.0
    expected_left = 0.0 if width > left_of_page else (left_of_page - width) / 2.0
    assert (left, top) == (expected_left, 24.0)
    image = view.snapshot()
    # device = (scene − scroll/zoom)·zoom; map through the view to sample the
    # page's body (at zoom 2 the 300px box extends past the viewport bottom)
    probe = view.mapFromScene(left + width / 2, top + 100.0)
    assert px(image, probe.x(), probe.y()) == QColor("#ffffff")


def test_theme_option_paints_the_background_and_the_caret(
    make_view: Callable[..., PaintView],
) -> None:
    theme = replace(DEFAULT_THEME, canvas_background="#123456", caret="#00ff00")
    view = build(make_view, page(0), opts=PaintLayerOptions(theme=theme))
    assert view.theme is theme and view.layer.theme is theme
    view.layer.set_caret(CaretRect(page_index=0, x=50.0, y=60.0, height=16.0))
    left, top, _, _ = view.layer.page_geometry(0)
    image = view.snapshot()
    assert px(image, 8, 8) == QColor("#123456")
    assert px(image, left + 50 - 0.5, top + 68) == QColor("#00ff00")


# --- host mapping + lifecycle ------------------------------------------------


def test_client_to_scene_agrees_with_the_layer_hit_test(
    make_view: Callable[..., PaintView],
) -> None:
    view = build(make_view, page(0))
    assert view.client_to_scene(50.0, 60.0) == (50.0, 60.0)  # zoom 1, scroll 0
    point = view.layer.client_to_page(150.0, 100.0)
    assert point is not None
    scene_x, scene_y = view.client_to_scene(150.0, 100.0)
    left, top, _, _ = view.layer.page_geometry(point.page_index)
    assert point.x == pytest.approx(scene_x - left)
    assert point.y == pytest.approx(scene_y - top)
    assert point.inside is True


def test_set_tree_keeps_item_identity_in_the_scene(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, page(0), page(1))
    original = dict(view.surfaces)
    assert set(view.surfaces) == {0, 1}
    view.layer.set_tree(tree_of(page(0), page(1), page(2)))
    assert set(view.surfaces) == {0, 1, 2}
    assert view.surfaces[0] is original[0] and view.surfaces[1] is original[1]
    assert len(view.scene().items()) == 3
    assert isinstance(view.surfaces[0], PageItem)


def test_destroy_clears_every_surface_from_the_scene(make_view: Callable[..., PaintView]) -> None:
    view = build(make_view, page(0), page(1))
    view.layer.destroy()
    assert view.surfaces == {}
    assert view.scene().items() == []
