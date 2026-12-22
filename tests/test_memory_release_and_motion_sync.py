# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Document-replacement memory release and caret/scroll motion contracts."""

from __future__ import annotations

import gc
import time
import weakref
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import char_key, doc_of, place_caret, send
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QPalette, QWheelEvent

from solidwriting.layout import geometry, page_cache
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import warm_tree_index
from solidwriting.layout.page_cache import (
    open_page_cache,
    read_engine_cache,
    release_document_caches,
    write_engine_cache,
    write_page_cache,
)
from solidwriting.model.document import ImageBlock
from solidwriting.ui import image_registry
from solidwriting.ui.image_registry import (
    clear_images,
    image_bytes,
    prune_images,
    register_image,
)
from solidwriting.ui.native_theme import build_palette
from solidwriting.ui.preference_store import preference_store
from solidwriting.ui.smooth_motion import CaretGlideTracker

ENV = "memory-release-test"


def _doc_with_images(*srcs: str) -> Any:
    base = doc_of("image host")
    images = tuple(
        ImageBlock(
            id=f"img{i}",
            revision=0,
            src=src,
            width_px=40.0,
            height_px=40.0,
            align="left",
        )
        for i, src in enumerate(srcs)
    )
    return type(base)(
        section=base.section,
        blocks=(*base.blocks, *images),
    )


def test_replace_document_releases_outgoing_tree_page_and_model(
    build: Any,
) -> None:
    """A document swap must not leave the outgoing tree/index/model pinned."""
    old_doc = doc_of(*[f"old paragraph {i}" for i in range(60)])
    editor = build(doc=doc_of("live document"), ribbon=False)
    old_doc_ref = weakref.ref(old_doc)
    editor.replace_document(old_doc)
    del old_doc
    old_tree = editor.tree
    old_tree_ref = weakref.ref(old_tree)
    warm_tree_index(old_tree)
    assert geometry._merge_memo is not None
    assert geometry._index_cache.get(old_tree) is not None
    assert geometry._page_index_cache._data
    del old_tree

    editor.replace_document(doc_of("replacement"))
    gc.collect()

    assert old_tree_ref() is None, "the replaced layout tree stayed alive"
    assert old_doc_ref() is None, "the replaced document stayed alive"
    assert geometry._merge_memo is None
    assert geometry._page_index_cache._data == {}
    assert editor._pass_doc is None
    assert editor._sections_cache is None
    assert editor._sel_rects_source is None
    assert editor._fmt_memo is None
    assert editor._wc_doc is not old_doc_ref()


def test_destroy_releases_editor_layout_and_pane_document_caches(
    build: Any,
) -> None:
    """Teardown clears engine/geometry/pane caches instead of keeping them."""
    editor = build(doc=doc_of(*[f"line {i}" for i in range(12)]), ribbon=False)
    editor.refresh_outline()
    assert editor.engine._lines_cache
    warm_tree_index(editor.tree)
    editor.destroy()

    assert editor.engine._lines_cache == {}
    assert editor.engine._table_cache == {}
    assert editor.engine._band_layout_cache == {}
    assert geometry._index_cache._data == {}
    assert geometry._merge_memo is None
    navigator = getattr(editor, "_navigator", None)
    if navigator is not None:
        assert getattr(navigator, "_entries_doc", None) is None


def test_engine_cache_lru_bounds_total_tier_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Aggregate tier entries are bounded, not just the number of documents."""
    page_cache.clear_memory_caches()
    monkeypatch.setattr(page_cache, "ENGINE_CACHE_MAX_ENTRIES", 4)
    monkeypatch.setattr(page_cache, "ENGINE_CACHE_MAX_TOTAL_ENTRIES", 6)
    doc_a = doc_of("a")
    doc_b = doc_of("b")
    doc_c = doc_of("c")
    try:
        for doc in (doc_a, doc_b):
            engine = SimpleNamespace(
                _lines_cache={f"k{i}": i for i in range(4)},
                _table_cache={},
                _band_layout_cache={},
            )
            assert write_engine_cache(doc, environment=ENV, engine=engine) is not None
        # The second entry pushes the aggregate over the bound; oldest goes.
        assert read_engine_cache(doc_a, environment=ENV) is None
        assert read_engine_cache(doc_b, environment=ENV) is not None
        oversized = SimpleNamespace(
            _lines_cache={f"x{i}": i for i in range(7)},
            _table_cache={},
            _band_layout_cache={},
        )
        assert write_engine_cache(doc_c, environment=ENV, engine=oversized) is None
    finally:
        page_cache.clear_memory_caches()


def test_release_document_caches_evicts_known_outgoing_entries() -> None:
    """Explicit replacement releases page-store and engine-cache entries."""
    page_cache.clear_memory_caches()
    doc_a = doc_of("first document", "second paragraph")
    doc_b = doc_of("other document", "another paragraph")
    pages_a = create_layout_engine().layout(doc_a).pages
    pages_b = create_layout_engine().layout(doc_b).pages
    engine = SimpleNamespace(
        _lines_cache={"a": 1},
        _table_cache={},
        _band_layout_cache={},
    )
    try:
        assert write_page_cache(doc_a, environment=ENV, pages=pages_a) is not None
        assert write_engine_cache(doc_a, environment=ENV, engine=engine) is not None
        assert write_page_cache(doc_b, environment=ENV, pages=pages_b) is not None
        assert write_engine_cache(doc_b, environment=ENV, engine=engine) is not None
        assert release_document_caches(doc_a, environment=ENV) is True
        assert open_page_cache(doc_a, environment=ENV) is None
        assert read_engine_cache(doc_a, environment=ENV) is None
        assert open_page_cache(doc_b, environment=ENV) is not None
        assert read_engine_cache(doc_b, environment=ENV) is not None
    finally:
        page_cache.clear_memory_caches()


def test_destroy_accepts_an_engine_without_a_reset_hook(build: Any) -> None:
    """Teardown tolerates lightweight engine doubles with no reset method."""
    editor = build(doc=doc_of("plain document"), ribbon=False)
    editor.engine = SimpleNamespace()
    editor.destroy()
    assert editor._torn_down is True


def test_replace_document_prunes_unreferenced_image_registry_media(
    build: Any,
) -> None:
    """Old media bytes leave the global image registry with their document."""
    clear_images()
    old_src, keep_src, extra_src = "sw-media:old", "sw-media:keep", "sw-media:extra"
    register_image(old_src, b"old-media-bytes")
    register_image(keep_src, b"keep-media-bytes")
    register_image(extra_src, b"extra-media-bytes")
    # Populate the decoded-image cache entries (invalid bytes cache as None).
    assert image_registry.resolve_image(old_src) is None
    assert image_registry.resolve_image(keep_src) is None
    assert old_src in image_registry._decoded
    try:
        editor = build(doc=_doc_with_images(old_src, extra_src), ribbon=False)
        editor.replace_document(_doc_with_images(keep_src))
        assert image_bytes(old_src) is None
        assert image_bytes(extra_src) is None
        assert image_bytes(keep_src) == b"keep-media-bytes"
        assert old_src not in image_registry._decoded
        assert keep_src in image_registry._decoded
        assert prune_images([keep_src]) == 0
    finally:
        clear_images()


def test_typing_snaps_caret_without_glide_lag_while_navigation_glides(
    build: Any, qapp: Any
) -> None:
    """Typing/editing keeps the caret on the glyph boundary; moves still glide."""
    editor = build(doc=doc_of("hello world"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_editor_setting("sw-animation-effects", "on")
    editor.set_editor_setting("sw-smooth-caret", "on")
    place_caret(editor, "p0", 0)
    qapp.processEvents()
    glide = editor._caret_glide
    layer = editor.view.layer

    # A non-edit selection move still uses the 120 ms glide path.
    place_caret(editor, "p0", 5)
    assert glide.isHidden() is False
    assert glide.tracker.active is True
    assert layer._caret is None

    # Typing glides smoothly when smooth caret glide is enabled; auto-repeat and
    # bulk multi-op edits snap immediately.
    for index, char in enumerate("abc"):
        send(editor, char_key(char))
        qapp.processEvents()
        selection = editor.runtime.selection
        assert selection is not None
        assert selection.focus.offset == 5 + index + 1
        expected = editor._caret_of(selection.focus)
        assert expected is not None
        assert editor._last_caret_rect == expected
        assert glide.tracker.active is True
        assert glide.isHidden() is False
        assert editor._caret_glide_target == expected

    # Turning smooth caret OFF snaps immediately without glide animation.
    editor.set_editor_setting("sw-smooth-caret", "off")
    send(editor, char_key("d"))
    qapp.processEvents()
    selection = editor.runtime.selection
    assert selection is not None
    expected = editor._caret_of(selection.focus)
    assert expected is not None
    assert layer._caret == expected
    assert glide.isHidden() is True
    assert glide.tracker.active is False

    # Re-enabling smooth caret makes subsequent navigation glide again.
    editor.set_editor_setting("sw-smooth-caret", "on")
    place_caret(editor, "p0", 1)
    assert glide.isHidden() is False
    assert glide.tracker.active is True
    assert editor._caret_glide_target is not None


def test_wheel_smooth_scroll_frames_are_monotonic_and_land_exactly(
    build: Any, qapp: Any
) -> None:
    """Smooth wheel scrolling steps smoothly and reaches the exact target."""
    editor = build(
        doc=doc_of(*[f"Scroll paragraph {i}" for i in range(120)]),
        ribbon=False,
    )
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_smooth_scroll(True)
    editor.set_editor_setting("sw-scroll-speed", "normal")
    vsb = editor.view.verticalScrollBar()
    vsb.setValue(0)
    event = QWheelEvent(
        QPointF(200.0, 200.0),
        QPointF(200.0, 200.0),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    assert editor._handle_wheel_event(event) is True
    assert editor._smooth_scroll_timer.isActive()
    assert editor._smooth_scroll_timer.timerType() == Qt.TimerType.PreciseTimer
    # No instantaneous jump on the event itself; the animation steps it.
    assert vsb.value() == 0
    now = editor._smooth_scroll_last_ms
    values: list[int] = []
    for _ in range(80):
        now += 16.0
        editor._tick_smooth_scroll(now_ms=now)
        values.append(vsb.value())
        if not editor._smooth_scroll_timer.isActive():
            break
    assert len(values) >= 8, "smooth scroll should span multiple frames"
    assert all(a <= b for a, b in zip(values, values[1:], strict=False))
    assert values[-1] == 108
    assert editor._smooth_scroll_rem_y == 0.0
    assert editor._smooth_scroll_timer.isActive() is False


def test_caret_glide_tracker_default_duration_stays_120ms() -> None:
    tracker = CaretGlideTracker()
    assert tracker._duration_ms == 120.0
    assert tracker.set_target(0.0, 0.0, 16.0, now_ms=1000.0) is False
    assert tracker.set_target(100.0, 0.0, 16.0, now_ms=1000.0) is True
    assert tracker.active is True
    end = tracker.advance(now_ms=1120.0)
    assert end == (100.0, 0.0, 16.0)
    assert tracker.active is False


def test_default_motion_preferences_enable_caret_and_zoom_and_respect_off(
    build: Any,
) -> None:
    """Motion defaults are on when unset; explicit off and effects-off still win."""
    editor = build(doc=doc_of("Motion default text"), ribbon=False)
    assert editor.smooth_caret_enabled() is True
    assert editor.smooth_zoom_enabled() is True

    editor.set_editor_setting("sw-smooth-caret", "off")
    assert editor.smooth_caret_enabled() is False
    editor.set_editor_setting("sw-smooth-zoom", "off")
    assert editor.smooth_zoom_enabled() is False
    editor.set_editor_setting("sw-smooth-caret", "on")
    editor.set_editor_setting("sw-smooth-zoom", "on")
    assert editor.smooth_caret_enabled() is True
    assert editor.smooth_zoom_enabled() is True

    preference_store().set_item("sw-smooth-caret", "0")
    preference_store().set_item("sw-smooth-zoom", "0")
    assert editor.smooth_caret_enabled() is False
    assert editor.smooth_zoom_enabled() is False
    preference_store().set_item("sw-smooth-caret", "1")
    preference_store().set_item("sw-smooth-zoom", "1")
    assert editor.smooth_caret_enabled() is True
    assert editor.smooth_zoom_enabled() is True

    editor.set_editor_setting("sw-animation-effects", "off")
    assert editor.smooth_caret_enabled() is True
    assert editor.smooth_zoom_enabled() is True
    editor.set_editor_setting("sw-animation-effects", "on")
    assert editor.smooth_caret_enabled() is True
    assert editor.smooth_zoom_enabled() is True


def test_caret_glide_tracker_duplicate_target_keeps_progress() -> None:
    """A repeated selection seam must not restart or abort the in-flight glide."""
    tracker = CaretGlideTracker(duration_ms=100.0)
    assert tracker.set_target(0.0, 0.0, 16.0, now_ms=0.0) is False
    assert tracker.set_target(100.0, 0.0, 16.0, now_ms=0.0) is True
    mid = tracker.advance(now_ms=50.0)
    assert mid is not None and 50.0 < mid[0] < 100.0
    assert tracker.set_target(100.0, 0.0, 16.0, now_ms=50.0) is True
    assert tracker.active is True
    end = tracker.advance(now_ms=100.0)
    assert end == (100.0, 0.0, 16.0)
    assert tracker.active is False


def test_caret_glide_primes_after_mount_scroll_and_large_doc_moves(
    build: Any, qapp: Any
) -> None:
    """Default caret glide starts on the first move and stays off the layout path."""
    editor = build(
        doc=doc_of(
            *[f"Large paragraph {i} with enough text to make the caret move" for i in range(180)]
        ),
        ribbon=False,
    )
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    layer = editor.view.layer
    glide = editor._caret_glide
    layout_revision = editor._layout_doc_revision
    base_geometry = [
        layer.page_geometry(i) for i in range(min(3, layer.page_box_count()))
    ]

    place_caret(editor, "p0", 0)
    qapp.processEvents()
    assert layer._caret is not None
    assert glide.isHidden() is True

    # The very first navigation after mount glides without an explicit toggle.
    place_caret(editor, "p0", 10)
    assert glide.isHidden() is False
    assert glide.tracker.active is True
    assert layer._caret is None
    assert editor._caret_glide_target is not None
    start = glide.tracker.current
    assert start is not None
    xs: list[float] = []
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        current = glide.tracker.current
        if current is not None and glide.tracker.active:
            xs.append(current[0])
        if not glide.tracker.active and glide.isHidden():
            break
        time.sleep(0.004)
    assert xs and max(xs) > start[0]
    assert all(a <= b + 1e-6 for a, b in zip(xs, xs[1:], strict=False))
    assert glide.isHidden() is True
    assert layer._caret == editor._last_caret_rect
    assert editor._layout_doc_revision == layout_revision
    assert [
        layer.page_geometry(i) for i in range(len(base_geometry))
    ] == base_geometry

    # Scrolling cancels the overlay but re-seeds the tracker for the next move.
    editor.view.verticalScrollBar().setValue(120)
    qapp.processEvents()
    assert glide.isHidden() is True
    place_caret(editor, "p0", 3)
    assert glide.tracker.active is True
    assert glide.isHidden() is False


def test_smooth_zoom_preview_and_commit_keep_center_anchor_without_snap(
    build: Any, qapp: Any
) -> None:
    """Transform preview keeps the center anchor and matches the committed state."""
    editor = build(
        doc=doc_of(*[f"Zoom center paragraph {i} with body text" for i in range(80)]),
        ribbon=False,
    )
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_editor_setting("sw-animation-effects", "on")
    editor.set_editor_setting("sw-smooth-zoom", "on")
    layer = editor.view.layer
    view = editor.view
    vp = view.viewport()
    layer.flush()
    vsb = view.verticalScrollBar()
    vsb.setValue(300)
    qapp.processEvents()
    layer.flush()
    base_geometry = [
        layer.page_geometry(i) for i in range(min(3, layer.page_box_count()))
    ]
    base_images = {
        index: surface.image for index, surface in view.surfaces.items()
    }
    assert base_images and all(image is not None for image in base_images.values())

    anchor = (vp.width() / 2.0, vp.height() / 2.0)
    editor.animate_zoom_to(1.5, duration_ms=500)
    local = editor._zoom_anim_anchor_local
    assert local is not None
    page_index, local_x, local_y = local

    def anchor_delta() -> tuple[float, float]:
        left, top, _, _ = layer.page_geometry(page_index)
        point = view.viewportTransform().map(QPointF(left + local_x, top + local_y))
        return (abs(point.x() - anchor[0]), abs(point.y() - anchor[1]))

    for zoom in (1.1, 1.25, 1.4, 1.48):
        editor._on_smooth_zoom_step(zoom)
        assert view.transform().m11() == pytest.approx(zoom)
        assert layer.get_zoom() == pytest.approx(1.0)
        assert layer.page_geometry(0) == pytest.approx(base_geometry[0])
        assert layer.dirty_pages() == ()
        for index, image in base_images.items():
            if index in view.surfaces:
                assert view.surfaces[index].image is image
        dx, dy = anchor_delta()
        assert dx <= 1.6 and dy <= 1.6

    editor.finish_zoom_animation()
    qapp.processEvents()
    assert layer.get_zoom() == pytest.approx(1.5)
    assert view.transform().m11() == pytest.approx(1.5)
    dx, dy = anchor_delta()
    assert dx <= 1.6 and dy <= 1.6
    assert view.alignment() == (
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
    )
    left0, _top0, width0, _height0 = layer.page_geometry(0)
    expected_scene_width = max(vp.width() / 1.5, left0 + width0)
    assert view.sceneRect().width() == pytest.approx(expected_scene_width, abs=1.0)

    # Zooming out keeps the center and lands centered without an end snap.
    center = (vp.width() / 2.0, vp.height() / 2.0)
    editor.animate_zoom_to(0.8, duration_ms=500)
    local2 = editor._zoom_anim_anchor_local
    assert local2 is not None
    for zoom in (1.4, 1.2, 1.0, 0.85):
        editor._on_smooth_zoom_step(zoom)
        left, top, _, _ = layer.page_geometry(local2[0])
        point = view.viewportTransform().map(QPointF(left + local2[1], top + local2[2]))
        assert abs(point.x() - center[0]) <= 1.6
        assert abs(point.y() - center[1]) <= 1.6
    editor.finish_zoom_animation()
    qapp.processEvents()
    left, top, width, _height = layer.page_geometry(0)
    box_left = view.viewportTransform().map(QPointF(left, top)).x()
    box_right = view.viewportTransform().map(QPointF(left + width, top)).x()
    assert abs((box_left + box_right) / 2.0 - vp.width() / 2.0) <= 1.6
    assert box_left > 0 and box_right < vp.width()


def test_smooth_zoom_preview_and_commit_keep_pointer_anchor_and_crisp_raster(
    build: Any, qapp: Any
) -> None:
    """Pointer-anchored preview stays invariant and commits a full-resolution page."""
    from solidwriting.ui.paint_layer import PaintLayerOptions

    assert PaintLayerOptions().preview_quality == 1.0
    editor = build(
        doc=doc_of(
            *[f"Zoom pointer paragraph {i} with enough body text" for i in range(120)]
        ),
        ribbon=False,
    )
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_editor_setting("sw-animation-effects", "on")
    editor.set_editor_setting("sw-smooth-zoom", "on")
    layer = editor.view.layer
    view = editor.view
    editor.set_zoom(1.5)
    qapp.processEvents()
    layer.flush()
    view.verticalScrollBar().setValue(400)
    view.horizontalScrollBar().setValue(0)
    qapp.processEvents()

    anchor = (700.0, 240.0)
    editor.animate_zoom_to(2.0, anchor_viewport=anchor, duration_ms=500)
    local = editor._zoom_anim_anchor_local
    assert local is not None
    page_index, local_x, local_y = local

    def delta() -> tuple[float, float]:
        left, top, _, _ = layer.page_geometry(page_index)
        point = view.viewportTransform().map(QPointF(left + local_x, top + local_y))
        return (abs(point.x() - anchor[0]), abs(point.y() - anchor[1]))

    for zoom in (1.6, 1.75, 1.9, 1.98):
        editor._on_smooth_zoom_step(zoom)
        dx, dy = delta()
        assert dx <= 1.6 and dy <= 1.6
    editor.finish_zoom_animation()
    dx, dy = delta()
    assert dx <= 1.6 and dy <= 1.6
    assert layer.get_zoom() == pytest.approx(2.0)
    assert view.transform().m11() == pytest.approx(2.0)

    # The first flush after the commit is already the crisp full-size raster.
    layer._flush_slice()
    image = view.surfaces[page_index].image
    assert image is not None
    _left, _top, width, height = layer.page_geometry(page_index)
    assert (image.width(), image.height()) == (
        round(width * 2.0),
        round(height * 2.0),
    )


def test_legacy_high_contrast_pref_cannot_override_theme_palette(build: Any) -> None:
    """The legacy high-contrast flag must never distort the selected theme."""
    preference_store().set_item("sw-high-contrast", "on")
    editor = build(doc=doc_of("Contrast text"), ribbon=False, theme_name="light")
    expected_light = build_palette("light")
    palette = editor.window.palette()
    assert (
        palette.color(QPalette.ColorRole.Text).name()
        == expected_light.color(QPalette.ColorRole.Text).name()
    )
    assert (
        palette.color(QPalette.ColorRole.Highlight).name()
        == expected_light.color(QPalette.ColorRole.Highlight).name()
    )
    editor.set_editor_setting("sw-high-contrast", "on")
    palette = editor.window.palette()
    assert (
        palette.color(QPalette.ColorRole.Text).name()
        == expected_light.color(QPalette.ColorRole.Text).name()
    )
    assert (
        palette.color(QPalette.ColorRole.Highlight).name()
        == expected_light.color(QPalette.ColorRole.Highlight).name()
    )

    editor.set_theme("dark")
    expected_dark = build_palette("dark")
    palette = editor.window.palette()
    assert (
        palette.color(QPalette.ColorRole.Text).name()
        == expected_dark.color(QPalette.ColorRole.Text).name()
    )
    assert (
        palette.color(QPalette.ColorRole.Highlight).name()
        == expected_dark.color(QPalette.ColorRole.Highlight).name()
    )

    high_contrast = build(
        doc=doc_of("High contrast text"),
        ribbon=False,
        theme_name="high_contrast",
    )
    expected_hc = build_palette("high_contrast")
    hc_palette = high_contrast.window.palette()
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.Highlight,
        QPalette.ColorRole.HighlightedText,
    ):
        assert hc_palette.color(role).name() == expected_hc.color(role).name()
