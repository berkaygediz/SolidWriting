# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.paint_layer`` - the implemented ``PaintScheduler``.

Coverage additions: the wrap-gap ratio test below. Existing-test edits re-baselined for the
document-px gap (a deliberate deviation, reported):
``test_set_zoom_relayouts_and_repaints_the_live_pages`` and
``test_client_to_page_scales_with_zoom`` here, ``test_zoom_drives_the_view_
transform_and_still_renders`` in ``test_scene_render.py``, and the two gap-mirror helpers
``client_point`` (``test_decorations_dispatch.py``) and ``_expected_ vruler``
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace

import pytest

from solidwriting.layout.custom_registry import (
    active_font_registry,
    create_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.geometry import CaretRect, Rect
from solidwriting.layout.layout_tree import LayoutTree, Page
from solidwriting.model.document import PageMargins
from solidwriting.ui.decorations import ResolvedBadge, ResolvedDecoBox, ResolvedDecorations
from solidwriting.ui.paint_layer import (
    PagePoint,
    PageSurface,
    PaintHost,
    PaintLayer,
    PaintLayerOptions,
    RemoteCaret,
    create_paint_layer,
)
from solidwriting.ui.renderer import (
    AdornLayer,
    ColumnGuide,
    PaintInputs,
    PaintMemos,
    ReviewDecorations,
    ReviewPin,
    RowGuide,
    TableMoveGhost,
    TableMoveHandle,
)
from solidwriting.ui.theme import DEFAULT_THEME, ResolvedTheme
from solidwriting.ui.ui_constants import ZOOM_MAX, ZOOM_MIN

#: Page margins shared by the synthetic pages (document px).
MARGINS = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
#: The default harness: 400 × 300 viewport, two 200 × 300 pages, dpr 1.
CONTAINER = (400.0, 300.0)


# --- synthetic layout records ------------------------------------------------


def make_page(
    index: int,
    *,
    width: float = 200.0,
    height: float = 300.0,
    page_color_hex: str | None = None,
) -> Page:
    """An empty ``Page`` with exact dimensions (blocks are irrelevant here)."""
    return Page(
        index=index,
        number=index + 1,
        blocks=(),
        width_px=width,
        height_px=height,
        margin_px=MARGINS,
        content_top_px=96.0,
        content_bottom_px=height - 96.0,
        page_color_hex=page_color_hex,
    )


def make_tree(pages: Sequence[Page]) -> LayoutTree:
    """Wrap pages into a tree the scheduler can reconcile against."""
    first = pages[0] if pages else make_page(0)
    return LayoutTree(
        pages=tuple(pages),
        page_width_px=first.width_px,
        page_height_px=first.height_px,
        margin_px=MARGINS,
    )


def default_pages() -> list[Page]:
    return [make_page(0), make_page(1)]


# --- fake surface + host -----------------------------------------------------


@dataclass
class FakeSurface(PageSurface):
    """A ``PageSurface`` that records what the layer asks of it."""

    index: int
    chrome: bool
    geometry: tuple[float, float, float, float] | None = None
    mounted: bool = False
    mount_calls: int = 0
    unmount_calls: int = 0
    renders: list[tuple[Page, PaintInputs]] = field(default_factory=list)
    caret: CaretRect | None = None
    caret_blink: bool = True
    #: How many times ``set_caret_overlay`` ran - the caret push must stay O(1)
    #: in the page count, not walk every placeholder slot.
    caret_sets: int = 0
    remote: tuple[RemoteCaret, ...] = ()

    def mount(self) -> None:
        self.mounted = True
        self.mount_calls += 1

    def unmount(self) -> None:
        self.mounted = False
        self.unmount_calls += 1

    def is_mounted(self) -> bool:
        return self.mounted

    def render(self, page: Page, inputs: PaintInputs) -> None:
        self.renders.append((page, inputs))

    def set_geometry(self, left: float, top: float, width: float, height: float) -> None:
        self.geometry = (left, top, width, height)

    def set_caret_overlay(self, caret: CaretRect | None) -> None:
        self.caret = caret
        self.caret_sets += 1

    def set_caret_blink(self, visible: bool) -> None:
        self.caret_blink = visible

    def set_remote_overlays(self, carets: Sequence[RemoteCaret]) -> None:
        self.remote = tuple(carets)


class FakeHost(PaintHost):
    """A ``PaintHost`` whose scroll/zoom are plain numbers.

    Scene mapping follows the real view: ``scene = (client + scroll) / zoom``
    and the exposed rect is the viewport expressed in scene units.
    """

    def __init__(
        self,
        *,
        dpr: float = 1.0,
        container: tuple[float, float] = CONTAINER,
        theme: ResolvedTheme = DEFAULT_THEME,
    ) -> None:
        self._theme = theme
        self._dpr = dpr
        self._container = container
        self.scroll: tuple[float, float] = (0.0, 0.0)
        self.zoom = 1.0
        self.surfaces: list[FakeSurface] = []
        self.dropped: list[FakeSurface] = []
        self.zoom_calls: list[float] = []
        self.scroll_calls: list[tuple[float, float]] = []
        self.scene_size: tuple[float, float] = (0.0, 0.0)
        self.layer: PaintLayer | None = None

    @property
    def theme(self) -> ResolvedTheme:
        return self._theme

    def bind_layer(self, layer: PaintLayer) -> None:
        self.layer = layer

    def make_surface(self, page_index: int, chrome: bool) -> PageSurface:
        surface = FakeSurface(page_index, chrome)
        self.surfaces.append(surface)
        return surface

    def drop_surface(self, surface: PageSurface) -> None:
        assert isinstance(surface, FakeSurface)
        self.dropped.append(surface)

    def device_pixel_ratio(self) -> float:
        return self._dpr

    def container_client_size(self) -> tuple[float, float]:
        return self._container

    def scroll_offset(self) -> tuple[float, float]:
        return self.scroll

    def scroll_by(self, dx: float, dy: float) -> None:
        self.scroll_calls.append((dx, dy))
        self.scroll = (max(0.0, self.scroll[0] + dx), max(0.0, self.scroll[1] + dy))

    def client_to_scene(self, x: float, y: float) -> tuple[float, float]:
        return ((x + self.scroll[0]) / self.zoom, (y + self.scroll[1]) / self.zoom)

    def exposed_scene_rect(self) -> tuple[float, float, float, float]:
        x, y = self.client_to_scene(0.0, 0.0)
        width, height = self._container
        return (x, y, width / self.zoom, height / self.zoom)

    def apply_zoom(self, zoom: float) -> None:
        self.zoom = zoom
        self.zoom_calls.append(zoom)

    def set_scene_rect(self, width: float, height: float) -> None:
        self.scene_size = (width, height)


# --- fixtures ----------------------------------------------------------------


class Harness:
    """A fake host plus a live layer over ``pages`` (destroyed by the fixture)."""

    def __init__(
        self,
        pages: Sequence[Page] | None = None,
        *,
        dpr: float = 1.0,
        container: tuple[float, float] = CONTAINER,
        opts: PaintLayerOptions | None = None,
    ) -> None:
        self.host = FakeHost(dpr=dpr, container=container)
        self.layer: PaintLayer = create_paint_layer(self.host, opts)
        self.layer.set_tree(make_tree(default_pages() if pages is None else pages))

    def close(self) -> None:
        self.layer.destroy()


@pytest.fixture
def make_harness() -> Iterator[Callable[..., Harness]]:
    """Factory that destroys every harness it built (stops the layer's timers)."""
    made: list[Harness] = []

    def factory(*args: object, **kwargs: object) -> Harness:
        harness = Harness(*args, **kwargs)
        made.append(harness)
        return harness

    yield factory
    for harness in made:
        harness.close()


@pytest.fixture
def harness(make_harness: Callable[..., Harness]) -> Harness:
    """The default two-page harness."""
    return make_harness()


# --- layout + geometry  -------------------------------


def test_create_paint_layer_lays_out_one_box_per_page(harness: Harness) -> None:
    assert harness.host.layer is harness.layer  # bind_layer ran during __init__
    assert harness.layer.gap == 24.0  # DEFAULT_THEME.pageGapPx, chrome on
    assert harness.layer.page_geometry(0) == (100.0, 24.0, 200.0, 300.0)
    assert harness.layer.page_geometry(1) == (100.0, 348.0, 200.0, 300.0)
    assert harness.host.surfaces[0].geometry == (100.0, 24.0, 200.0, 300.0)
    # wrap box: padding 24 + 2 pages + one 24 gap between them = 672 tall.
    assert harness.host.scene_size == (400.0, 672.0)
    assert [s.chrome for s in harness.host.surfaces] == [True, True]


def test_chrome_off_drops_the_gap(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(opts=PaintLayerOptions(chrome=False))
    assert h.layer.gap == 0.0
    assert h.layer.page_geometry(1) == (100.0, 300.0, 200.0, 300.0)
    assert h.host.scene_size == (400.0, 600.0)
    assert [s.chrome for s in h.host.surfaces] == [False, False]


def test_first_page_after_binary_searches_the_scene(harness: Harness) -> None:
    """The vertical ruler's page lookup must not scan from page 0 per tick."""
    layer = harness.layer
    assert layer.first_page_after(0.0) == 0
    assert layer.first_page_after(323.9) == 0
    assert layer.first_page_after(324.0) == 1
    assert layer.first_page_after(647.9) == 1
    assert layer.first_page_after(648.0) is None


def test_empty_document_sizes_the_wrap_padding_only(
    make_harness: Callable[..., Harness],
) -> None:
    h = make_harness(pages=[])
    assert h.host.scene_size == (400.0, 48.0)  # padding: 24 top + 24 bottom


def test_page_estimate_extends_the_scroll_extent(
    make_harness: Callable[..., Harness],
) -> None:
    """A windowed open materializes only a prefix; the estimate must make the
    scene (scrollbar) span the WHOLE document so the scrollbar maps 1:1, while
    the materialized pages keep their real positions.
    """
    h = make_harness()  # 2 pages, 200x300, gap 24 -> scene 672 tall
    assert h.host.scene_size == (400.0, 672.0)
    base_geom = [h.layer.page_geometry(i) for i in range(2)]

    h.layer.set_page_estimate(10)
    # real prefix (672) + 8 estimated pages x (300 height + 24 gap)
    assert h.host.scene_size == (400.0, 672.0 + 8 * 324.0)
    # materialized pages must NOT move when the extent is applied.
    assert [h.layer.page_geometry(i) for i in range(2)] == base_geom

    # An estimate at/below the materialized count must not pad the scene.
    h.layer.set_page_estimate(2)
    assert h.host.scene_size == (400.0, 672.0)
    h.layer.set_page_estimate(1)
    assert h.host.scene_size == (400.0, 672.0)

    # Clearing restores the exact materialized-only scene.
    h.layer.set_page_estimate(10)
    h.layer.set_page_estimate(None)
    assert h.host.scene_size == (400.0, 672.0)


def test_page_estimate_is_recomputed_with_a_growing_tree(
    make_harness: Callable[..., Harness],
) -> None:
    """As the windowed flow materializes more pages the extent shrinks toward
    the truth; the scene must always be real-prefix + estimated-tail."""
    h = make_harness()
    h.layer.set_page_estimate(6)
    # 3 real pages (24 + 300 + 24 + 300 + 24 + 300 + 24 = 996) + 3 estimated.
    three = make_tree(default_pages() + default_pages()[:1])
    h.layer.set_tree(three)
    real = 24.0 + 3 * (300.0 + 24.0)
    assert h.host.scene_size == (400.0, real + 3 * 324.0)


def test_theme_option_overrides_the_host_theme(make_harness: Callable[..., Harness]) -> None:
    theme = replace(DEFAULT_THEME, page_gap_px=10.0, canvas_background="#000000")
    h = make_harness(opts=PaintLayerOptions(theme=theme))
    assert h.layer.theme is theme
    assert h.layer.gap == 10.0
    assert h.layer.page_geometry(0)[1] == 10.0


# --- virtualization  ----------------------------------


def test_mount_window_is_one_viewport_of_overscan(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(pages=[make_page(i) for i in range(5)])
    # viewport (0…300 scene) + 100% overscan ⇒ rows 0…600 cover pages at
    # y=24 (300 tall) and y=348; page 2 starts at 672 - outside.
    assert h.layer.mounted_pages() == (0, 1)
    h.host.scroll = (0.0, 700.0)
    h.layer.refresh_mounts()
    assert h.layer.mounted_pages() == (1, 2, 3)
    assert h.host.surfaces[0].unmount_calls == 1
    assert h.host.surfaces[2].mount_calls == 1


def test_mounts_are_idempotent(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(pages=[make_page(i) for i in range(3)])
    h.layer.refresh_mounts()
    h.layer.refresh_mounts()
    assert [s.mount_calls for s in h.host.surfaces[:2]] == [1, 1]


def test_invalidate_pages_skips_unmounted_pages(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(pages=[make_page(i) for i in range(5)])  # 0 and 1 mounted
    h.layer.flush()
    h.layer.invalidate_pages([0, 2, 3])
    assert h.layer.dirty_pages() == (0,)


def test_unmount_drops_the_page_from_the_dirty_set(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(pages=[make_page(i) for i in range(5)])
    h.layer.flush()
    h.layer.invalidate_pages([0])
    h.host.scroll = (0.0, 700.0)
    h.layer.refresh_mounts()  # page 0 unmounts with its pending damage
    h.layer.flush()
    assert len(h.host.surfaces[0].renders) == 1  # never repainted after unmount


# --- scheduling  ------------------------------------------------


def test_flush_renders_each_dirty_page_once_then_clears(harness: Harness) -> None:
    assert harness.layer.dirty_pages() == (0, 1)  # both mounted at creation
    harness.layer.flush()
    for surface in harness.host.surfaces:
        assert len(surface.renders) == 1
        page, inputs = surface.renders[0]
        assert page.index == surface.index
        assert inputs.scale == 1.0
        assert inputs.theme is DEFAULT_THEME
        assert isinstance(inputs.memos, PaintMemos)
    assert harness.layer.dirty_pages() == ()
    harness.layer.flush()  # nothing dirty → no repaint
    assert [len(s.renders) for s in harness.host.surfaces] == [1, 1]


def test_schedule_defers_until_flush_and_coalesces(harness: Harness) -> None:
    harness.layer.flush()
    for _ in range(3):  # three invalidations, one repaint (one frame turn)
        harness.layer.invalidate_pages([0])
    assert [len(s.renders) for s in harness.host.surfaces] == [1, 1]
    harness.layer.flush()
    assert [len(s.renders) for s in harness.host.surfaces] == [2, 1]


def test_flush_shares_one_memo_table_across_passes(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.invalidate_pages([0])
    harness.layer.flush()
    first, second = harness.host.surfaces[0].renders
    assert first[1].memos is second[1].memos  # the layer's PaintMemos instance


def test_paint_inputs_scale_is_dpr_times_zoom(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(dpr=2.0)
    h.layer.set_zoom(1.5)
    h.layer.flush()
    inputs = h.host.surfaces[0].renders[-1][1]
    assert inputs.scale == pytest.approx(3.0)  # dpr × zoom


def test_font_registry_is_asserted_for_each_flush(make_harness: Callable[..., Harness]) -> None:
    registry = create_font_registry()
    previous = active_font_registry()
    try:
        h = make_harness(opts=PaintLayerOptions(font_registry=registry))
        h.layer.flush()
        assert active_font_registry() is registry
    finally:
        set_active_font_registry(previous)


# --- set_tree damage  ------------------------------------------


def test_set_tree_keeps_surfaces_and_dirties_only_changed_pages(
    make_harness: Callable[..., Harness],
) -> None:
    h = make_harness()
    h.layer.flush()
    original = list(h.host.surfaces)
    changed = make_tree([make_page(0, page_color_hex="#123456"), make_page(1)])
    h.layer.set_tree(changed)
    assert h.host.surfaces == original  # identity kept
    assert h.host.dropped == []
    assert h.layer.dirty_pages() == (0,)  # page 1 compared equal


def test_set_tree_dirties_mounted_pages_after_caches_were_released(
    make_harness: Callable[..., Harness],
) -> None:
    h = make_harness()
    h.layer.flush()
    h.layer.release_document_caches()
    h.layer.set_tree(make_tree([make_page(0, page_color_hex="#654321"), make_page(1)]))
    # No previous paint record survives the release, so every mounted surface
    # may still hold the outgoing document's pixels and must be repainted.
    assert h.layer.dirty_pages() == (0, 1)


def test_set_tree_rebuilds_geometry_when_dims_change(make_harness: Callable[..., Harness]) -> None:
    h = make_harness()
    h.layer.flush()
    original = list(h.host.surfaces)
    h.layer.set_tree(make_tree([make_page(0, width=260.0), make_page(1)]))
    assert h.host.surfaces == original  # survivors keep their identity
    assert h.host.dropped == []
    assert h.layer.page_geometry(0) == (70.0, 24.0, 260.0, 300.0)  # (400−260)/2
    assert h.host.surfaces[0].geometry == (70.0, 24.0, 260.0, 300.0)
    # paint-inputs compare now runs on BOTH set_tree paths (the non-dims path
    # pinned at above). Page 0's width_px changed -> dirtied; page 1's
    # inputs did not -> its surface keeps identical pixels. The wholesale
    # dirty repainted the viewport on every partial tree of a progressive
    # open (~280x on a 707-page doc) for zero visible change.
    assert h.layer.dirty_pages() == (0,)


def test_set_tree_drops_surplus_placeholders_from_the_tail(
    make_harness: Callable[..., Harness],
) -> None:
    h = make_harness(pages=[make_page(i, height=150.0) for i in range(3)])
    assert len(h.host.surfaces) == 3  # the host's creation log
    h.layer.set_tree(make_tree([make_page(0, height=150.0)]))
    # trimmed from the tail: page 2 first, then page 1
    assert len(h.host.dropped) == 2
    assert h.host.dropped == [h.host.surfaces[2], h.host.surfaces[1]]
    assert h.host.surfaces[2].unmount_calls == 1  # both were mounted (150px pages)
    assert h.host.surfaces[1].unmount_calls == 1
    assert h.layer.mounted_pages() == (0,)
    assert h.layer.get_page_surface(1) is None
    assert h.layer.get_page_surface(2) is None


# --- hit-testing  ---------------------------------


def test_client_to_page_maps_into_the_page_box(harness: Harness) -> None:
    harness.layer.flush()
    point = harness.layer.client_to_page(150.0, 84.0)  # page box starts (100, 24)
    assert point == PagePoint(page_index=0, x=50.0, y=60.0, inside=True)


def test_client_to_page_clamps_outside_points(harness: Harness) -> None:
    point = harness.layer.client_to_page(60.0, 84.0)  # 40px left of page 0
    assert point is not None
    assert point.inside is False
    assert point.x == 0.0 and point.y == 60.0


def test_client_to_page_splits_the_gap_at_its_midpoint(harness: Harness) -> None:
    # gap spans display y 324…348: 330 → page 0 (below it, so outside), 342 → page 1.
    first = harness.layer.client_to_page(150.0, 330.0)
    second = harness.layer.client_to_page(150.0, 342.0)
    assert first is not None and (first.page_index, first.inside) == (0, False)
    assert second is not None and (second.page_index, second.inside) == (1, False)
    assert first.y == 300.0 and second.y == 0.0  # clamped onto the page edge


def test_client_to_page_follows_scroll(harness: Harness) -> None:
    harness.host.scroll = (0.0, 324.0)  # exactly one page + gap down
    point = harness.layer.client_to_page(150.0, 60.0)
    assert point == PagePoint(page_index=1, x=50.0, y=36.0, inside=True)


def test_client_to_page_scales_with_zoom(make_harness: Callable[..., Harness]) -> None:
    h = make_harness()
    h.layer.set_zoom(2.0)  # geometry: page 0 at scene (0, 24), 200×300 doc px
    point = h.layer.client_to_page(100.0, 100.0)
    assert point == PagePoint(page_index=0, x=50.0, y=26.0, inside=True)


def test_decoration_at_walks_badges_then_boxes_then_highlights(harness: Harness) -> None:
    box = ResolvedDecoBox(
        page_index=0,
        x=40.0,
        y=90.0,
        width=30.0,
        height=30.0,
        color="#00ff00",
        spec_index=2,
        interactive=True,
    )
    highlight = ResolvedDecoBox(
        page_index=0,
        x=40.0,
        y=90.0,
        width=30.0,
        height=30.0,
        color="#0000ff",
        spec_index=3,
        interactive=True,
    )
    badge = ResolvedBadge(
        page_index=0, x=50.0, y=100.0, color="#ff0000", spec_index=1, interactive=True
    )
    client = (150.0, 124.0)  # page-local (50, 100) at origin (100, 24)
    harness.layer.set_decorations(
        ResolvedDecorations(highlights=(highlight,), boxes=(box,), badges=(badge,))
    )
    assert harness.layer.decoration_at(*client) == 1  # badge dot on top
    harness.layer.set_decorations(ResolvedDecorations(highlights=(highlight,), boxes=(box,)))
    assert harness.layer.decoration_at(*client) == 2  # box beats the highlight
    harness.layer.set_decorations(ResolvedDecorations(highlights=(highlight,)))
    assert harness.layer.decoration_at(*client) == 3
    harness.layer.set_decorations(ResolvedDecorations())  # nothing interactive
    assert harness.layer.decoration_at(*client) is None
    assert harness.layer.decoration_at(10.0, 10.0) is None  # off the page box


def test_decoration_at_hits_a_labelled_badge_pill(harness: Harness) -> None:
    pill = ResolvedBadge(
        page_index=0,
        x=50.0,
        y=100.0,
        color="#ff0000",
        label="!",
        spec_index=7,
        interactive=True,
    )
    harness.layer.set_decorations(ResolvedDecorations(badges=(pill,)))
    # the pill is [x, x+w) × [y−BADGE_HEIGHT−1, y−1): w = max(14, 1·7+8) = 15
    assert harness.layer.decoration_at(150.0 + 14.0, 124.0 - 2.0) == 7
    assert harness.layer.decoration_at(150.0 + 16.0, 124.0 - 2.0) is None
    assert harness.layer.decoration_at(150.0 + 5.0, 124.0) is None  # y is under it


def test_review_pin_at_uses_a_double_radius_hit_test(harness: Harness) -> None:
    pin = ReviewPin(
        page_index=0, x=150.0, y=40.0, color="#ff0000", thread_id="t1", resolved=False
    )
    harness.layer.set_review_decorations(ReviewDecorations(pins=(pin,)))
    # the painted disc centre is (x, y + PIN_OFFSET_PX) = (150, 46) page-local
    center = (250.0, 70.0)
    assert harness.layer.review_pin_at(*center) == "t1"
    assert harness.layer.review_pin_at(center[0] + 9.0, center[1]) == "t1"  # ≤ 10px
    assert harness.layer.review_pin_at(center[0] + 11.0, center[1]) is None
    assert harness.layer.review_pin_at(center[0], center[1] - 11.0) is None


def test_review_pin_at_ignores_other_pages(harness: Harness) -> None:
    pin = ReviewPin(
        page_index=1, x=150.0, y=40.0, color="#ff0000", thread_id="t1", resolved=False
    )
    harness.layer.set_review_decorations(ReviewDecorations(pins=(pin,)))
    # the same client point resolves to page 0 → no hit
    assert harness.layer.review_pin_at(250.0, 70.0) is None


# --- overlay damage unions  -----------------------------------


def test_selection_rects_dirty_the_union_of_old_and_new_pages(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_selection_rects((Rect(page_index=1, x=0, y=0, width=10, height=10),))
    assert harness.layer.dirty_pages() == (1,)
    harness.layer.flush()
    harness.layer.set_selection_rects((Rect(page_index=0, x=0, y=0, width=10, height=10),))

    assert harness.layer.dirty_pages() == (1, 0)
    harness.layer.flush()
    _, inputs = harness.host.surfaces[0].renders[-1]
    assert inputs.selection_rects == (Rect(page_index=0, x=0, y=0, width=10, height=10),)


def test_a_selection_provider_answers_only_the_pages_being_painted(
    harness: Harness,
) -> None:
    """A 64k-page select-all hands over a callback, never every rect."""
    harness.layer.flush()
    asked: list[int] = []

    def provider(tree: LayoutTree, page_index: int) -> Sequence[Rect]:
        asked.append(page_index)
        return (Rect(page_index=page_index, x=0.0, y=0.0, width=10.0, height=10.0),)

    harness.layer.set_selection_provider(provider, range(0, 2))
    assert harness.layer.dirty_pages() == (0, 1)
    harness.layer.flush()
    # Only the pages being painted were asked for, and the union of their rects
    # is what the renderer sees.
    assert sorted(set(asked)) == [0, 1]
    _, inputs = harness.host.surfaces[0].renders[-1]
    assert inputs.selection_rects == (
        Rect(page_index=0, x=0.0, y=0.0, width=10.0, height=10.0),
        Rect(page_index=1, x=0.0, y=0.0, width=10.0, height=10.0),
    )
    harness.layer.flush()
    harness.layer.set_selection_rects(())
    # Dropping the provider damages exactly the pages it could paint on.
    assert harness.layer.dirty_pages() == (0, 1)


def test_search_rects_dirty_only_the_pages_they_leave_and_enter(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_search_rects((Rect(page_index=0, x=1, y=2, width=3, height=4),))
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    harness.layer.set_search_rects((Rect(page_index=1, x=1, y=2, width=3, height=4),))
    assert harness.layer.dirty_pages() == (0, 1)


def test_column_guide_dedupes_by_value_and_moves_dirty_across_pages(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_column_guide(ColumnGuide(page_index=0, x=80.0, y=40.0, height=60.0))
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    # hover fires per mouse move: an equal value must not repaint
    harness.layer.set_column_guide(ColumnGuide(page_index=0, x=80.0, y=40.0, height=60.0))
    assert harness.layer.dirty_pages() == ()
    harness.layer.flush()
    harness.layer.set_column_guide(ColumnGuide(page_index=1, x=90.0, y=40.0, height=60.0))
    assert harness.layer.dirty_pages() == (0, 1)  # the old page repaints too
    harness.layer.flush()
    harness.layer.set_column_guide(None)
    assert harness.layer.dirty_pages() == (1,)


def test_row_guide_dedupes_by_value_and_clears(harness: Harness) -> None:
    harness.layer.flush()
    guide = RowGuide(page_index=1, y=50.0, x=10.0, width=120.0)
    harness.layer.set_row_guide(guide)
    assert harness.layer.dirty_pages() == (1,)
    harness.layer.flush()
    harness.layer.set_row_guide(RowGuide(page_index=1, y=50.0, x=10.0, width=120.0))
    assert harness.layer.dirty_pages() == ()
    harness.layer.flush()
    harness.layer.set_row_guide(None)
    assert harness.layer.dirty_pages() == (1,)


def test_table_move_handle_dedupes_by_value_and_reaches_the_paint_inputs(
    harness: Harness,
) -> None:
    """The corner icon follows the same damage contract as the two guides:
    equal values never repaint, clearing repaints the page it leaves, and the
    parked handle reaches the flush's ``PaintInputs``."""
    harness.layer.flush()
    handle = TableMoveHandle(page_index=0, x=100.0, y=100.0, width=12.0, height=12.0)
    harness.layer.set_table_move_handle(handle)
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    # hover fires per pointer move: an equal handle must not repaint
    harness.layer.set_table_move_handle(
        TableMoveHandle(page_index=0, x=100.0, y=100.0, width=12.0, height=12.0)
    )
    assert harness.layer.dirty_pages() == ()
    harness.layer.flush()
    harness.layer.set_table_move_handle(None)
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    harness.layer.set_table_move_handle(handle)
    harness.layer.flush()
    _, inputs = harness.host.surfaces[0].renders[-1]
    assert inputs.table_move_handle == handle


def test_the_move_handles_ghost_and_cursor_are_part_of_the_dedupe(
    harness: Harness,
) -> None:
    """The drag ghost and the cursor name ride the SAME value-comparison the
    handle geometry does: a resized ghost repaints (the preview moved), an
    equal ghost re-parks silently, and the cursor flip repaints the pages both
    the old and the new handle touch."""
    harness.layer.flush()
    ghost = TableMoveGhost(
        x=10.0, y=20.0, width=200.0, height=60.0, col_lines=(80.0,), row_lines=()
    )
    handle = TableMoveHandle(
        page_index=0, x=10.0, y=20.0, width=14.0, height=14.0, ghost=ghost
    )
    harness.layer.set_table_move_handle(handle)
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    # An equal handle WITH an equal ghost is the same preview: no repaint.
    harness.layer.set_table_move_handle(
        TableMoveHandle(
            page_index=0,
            x=10.0,
            y=20.0,
            width=14.0,
            height=14.0,
            ghost=TableMoveGhost(
                x=10.0, y=20.0, width=200.0, height=60.0, col_lines=(80.0,), row_lines=()
            ),
        )
    )
    assert harness.layer.dirty_pages() == ()
    harness.layer.flush()
    # The drag grew the box: only the ghost's size changed, and THAT repaints.
    harness.layer.set_table_move_handle(
        TableMoveHandle(
            page_index=0,
            x=10.0,
            y=20.0,
            width=14.0,
            height=14.0,
            ghost=TableMoveGhost(
                x=10.0, y=20.0, width=260.0, height=90.0, col_lines=(80.0,), row_lines=()
            ),
        )
    )
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    # Same geometry, new cursor name (hover crossed into the corner): repaint.
    harness.layer.set_table_move_handle(
        TableMoveHandle(
            page_index=0,
            x=10.0,
            y=20.0,
            width=14.0,
            height=14.0,
            ghost=TableMoveGhost(
                x=10.0, y=20.0, width=260.0, height=90.0, col_lines=(80.0,), row_lines=()
            ),
            cursor="nwse-resize",
        )
    )
    assert harness.layer.dirty_pages() == (0,)
    harness.layer.flush()
    # The parked handle (ghost included) reaches the flush's PaintInputs.
    _, inputs = harness.host.surfaces[0].renders[-1]
    assert inputs.table_move_handle is not None
    assert inputs.table_move_handle.ghost is not None
    assert inputs.table_move_handle.ghost.width == 260.0  # the LATEST preview
    assert inputs.table_move_handle.cursor == "nwse-resize"


def test_flush_builds_paint_inputs_from_every_overlay_setter(harness: Harness) -> None:
    search = Rect(page_index=0, x=1, y=2, width=3, height=4)
    harness.layer.set_search_rects((search,))
    harness.layer.set_band_edit_mode("header")
    harness.layer.set_column_guide(ColumnGuide(page_index=0, x=5.0, y=6.0, height=7.0))
    harness.layer.set_row_guide(RowGuide(page_index=0, y=8.0, x=9.0, width=10.0))
    harness.layer.set_show_grid(True)
    harness.layer.set_grid_spacing(30.4)  # max(1, half-up rounding of px) → 30
    harness.layer.set_show_formatting_marks(True)
    harness.layer.set_debug_overlay("block", True)
    harness.layer.set_sdt_adornment(
        (AdornLayer(rects=(Rect(page_index=0, x=0, y=0, width=1, height=1),), label="SDT"),)
    )
    harness.layer.flush()
    _, inputs = harness.host.surfaces[0].renders[-1]
    assert inputs.search_rects == (search,)
    assert inputs.band_edit_mode == "header"
    assert inputs.col_guide == ColumnGuide(page_index=0, x=5.0, y=6.0, height=7.0)
    assert inputs.row_guide == RowGuide(page_index=0, y=8.0, x=9.0, width=10.0)
    assert inputs.show_grid is True
    assert inputs.grid_spacing_px == 30.0
    assert inputs.show_formatting_marks is True
    assert inputs.debug_overlays == frozenset({"block"})
    assert inputs.sdt_adorn is not None and inputs.sdt_adorn[0].label == "SDT"


def test_show_grid_and_marks_toggle_a_repaint(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_show_grid(True)
    assert harness.layer.dirty_pages() == (0, 1)
    assert harness.layer.get_show_grid() is True
    harness.layer.flush()
    harness.layer.set_show_grid(True)  # idempotent → no damage
    assert harness.layer.dirty_pages() == ()
    harness.layer.set_show_formatting_marks(True)
    assert harness.layer.dirty_pages() == (0, 1)
    assert harness.layer.get_show_formatting_marks() is True


def test_debug_overlay_repaints_all_live_pages(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_debug_overlay("lineBoxes", True)
    assert harness.layer.dirty_pages() == (0, 1)
    harness.layer.flush()
    harness.layer.set_debug_overlay("lineBoxes", True)  # already on
    assert harness.layer.dirty_pages() == ()
    harness.layer.set_debug_overlay("lineBoxes", False)
    assert harness.layer.dirty_pages() == (0, 1)


def test_band_edit_mode_repaints_once_per_change(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_band_edit_mode("footer")
    assert harness.layer.dirty_pages() == (0, 1)
    harness.layer.flush()
    harness.layer.set_band_edit_mode("footer")
    assert harness.layer.dirty_pages() == ()


# --- overlays: caret + remote presence  -------------


def test_caret_overlay_targets_only_its_page(harness: Harness) -> None:
    caret = CaretRect(page_index=1, x=12.0, y=30.0, height=16.0)
    harness.layer.set_caret(caret)
    assert harness.host.surfaces[0].caret is None
    assert harness.host.surfaces[1].caret is caret
    assert harness.host.surfaces[1].caret_blink is True  # restarts solid
    harness.layer.set_caret(None)
    assert all(surface.caret is None for surface in harness.host.surfaces)


def test_a_caret_move_pushes_only_the_two_pages_involved(harness: Harness) -> None:
    """The placeholder list is one slot per page; a caret set must not walk it.

    At 64,473 pages the old "clear every other surface" loop cost 4.6ms per
    publish and a key republishes ~148 times, so a plain move paid ~0.7s of
    caret work inside the typing echo.
    """
    layer = harness.layer
    layer.set_tree(make_tree([make_page(i) for i in range(40)]))
    for page_index in (3, 5):
        layer.ensure_surface(page_index)
        layer.flush()
    surface3 = layer.get_page_surface(3)
    surface5 = layer.get_page_surface(5)
    assert surface3 is not None and surface5 is not None
    first = CaretRect(page_index=3, x=12.0, y=30.0, height=16.0)
    layer.set_caret(first)
    assert surface3.caret is first
    before = surface3.caret_sets + surface5.caret_sets
    second = CaretRect(page_index=5, x=20.0, y=40.0, height=16.0)
    layer.set_caret(second)
    assert surface3.caret_sets + surface5.caret_sets - before == 2  # clear 3, push 5
    assert surface3.caret is None
    assert surface5.caret is second
    # A repeat move to the SAME page re-pushes the new position only.
    before = surface5.caret_sets
    moved = CaretRect(page_index=5, x=24.0, y=41.0, height=16.0)
    layer.set_caret(moved)
    assert surface5.caret_sets - before == 1
    assert surface5.caret is moved


def test_a_page_born_under_the_caret_is_cleared_when_the_caret_leaves(
    harness: Harness,
) -> None:
    """A surface mounted while the caret already sits on its page is recorded.

    ``_mount`` pushed the overlay without telling ``_push_caret`` where it
    went, so the next caret move left a stale caret on the newly born page.
    """
    layer = harness.layer
    layer.set_tree(make_tree([make_page(i) for i in range(40)]))
    caret = CaretRect(page_index=2, x=12.0, y=30.0, height=16.0)
    layer.set_caret(caret)
    layer._mount(2)  # the page surface is born under the caret
    surface2 = layer.get_page_surface(2)
    assert surface2 is not None and surface2.caret is caret
    layer.set_caret(CaretRect(page_index=4, x=1.0, y=2.0, height=16.0))
    assert surface2.caret is None


def test_rebuild_repushes_the_caret_overlay(harness: Harness) -> None:
    caret = CaretRect(page_index=1, x=12.0, y=30.0, height=16.0)
    harness.layer.set_caret(caret)
    harness.layer.set_tree(make_tree([make_page(0), make_page(1), make_page(2)]))
    assert harness.host.surfaces[1].caret is caret  # survivors keep their overlay
    assert harness.host.surfaces[0].caret is None
    # Page 2 is outside the mount window and stays a lazy hole - no surface
    # means no caret overlay (it re-pushes on first mount).
    assert harness.layer.get_page_surface(2) is None


def test_remote_carets_reach_every_surface(harness: Harness) -> None:
    remote = RemoteCaret(site_id="s1", color="#ff0000", label="Ada")
    harness.layer.set_remote_carets((remote,))
    assert [surface.remote for surface in harness.host.surfaces] == [(remote,), (remote,)]


def test_caret_to_container_reports_display_px(harness: Harness) -> None:
    caret = CaretRect(page_index=0, x=10.0, y=20.0, height=16.0)
    assert harness.layer.caret_to_container(caret) == (110.0, 44.0)  # origin (100, 24)
    assert harness.layer.caret_to_container(CaretRect(9, 0.0, 0.0, 16.0)) is None


def test_ensure_visible_scrolls_only_far_enough(harness: Harness) -> None:
    harness.layer.ensure_visible(CaretRect(page_index=0, x=0.0, y=0.0, height=16.0))
    assert harness.host.scroll_calls == [(0.0, -8.0)]  # top 24 < 32px margin
    harness.host.scroll_calls.clear()
    harness.host.scroll = (0.0, 0.0)
    # bottom 24+290+16 = 330 > 300−32 → reveal by 62px
    harness.layer.ensure_visible(CaretRect(page_index=0, x=0.0, y=290.0, height=16.0))
    assert harness.host.scroll_calls == [(0.0, 62.0)]
    harness.host.scroll_calls.clear()
    harness.host.scroll = (0.0, 0.0)
    harness.layer.ensure_visible(
        CaretRect(page_index=0, x=0.0, y=0.0, height=16.0), align="center"
    )
    assert harness.host.scroll_calls == [(0.0, 24.0 + 8.0 - 150.0)]
    harness.host.scroll_calls.clear()
    harness.layer.ensure_visible(CaretRect(page_index=9, x=0.0, y=0.0, height=16.0))
    assert harness.host.scroll_calls == []  # no such page → no scroll


# --- zoom  ----------------------------------------------------


def test_set_zoom_clamps_to_the_absolute_range(make_harness: Callable[..., Harness]) -> None:
    h = make_harness()
    h.layer.set_zoom(99.0)
    assert h.layer.zoom == ZOOM_MAX
    assert h.layer.get_zoom() == ZOOM_MAX
    assert h.host.zoom == ZOOM_MAX
    h.layer.set_zoom(0.01)
    assert h.layer.zoom == ZOOM_MIN
    calls = len(h.host.zoom_calls)
    h.layer.set_zoom(ZOOM_MIN)  # unchanged → the host is not bothered again
    assert len(h.host.zoom_calls) == calls


def test_set_zoom_relayouts_and_repaints_the_live_pages(
    make_harness: Callable[..., Harness],
) -> None:
    h = make_harness()
    h.layer.flush()
    h.layer.set_zoom(2.0)
    # the 24px gap is document px, so it stays 24 scene px; the page (200 wide)
    # now fills the 400px viewport exactly
    assert h.layer.page_geometry(0) == (0.0, 24.0, 200.0, 300.0)
    assert h.host.scene_size == (200.0, 672.0)
    h.layer.flush()
    # at zoom 2 the viewport spans 150 scene px: page 1 (y=324) left the
    # mount window, so only the still-live page 0 repaints
    assert h.layer.mounted_pages() == (0,)
    assert [len(s.renders) for s in h.host.surfaces] == [2, 1]


def test_zoom_recomputes_the_mount_window(make_harness: Callable[..., Harness]) -> None:
    h = make_harness(pages=[make_page(i) for i in range(5)])
    assert h.layer.mounted_pages() == (0, 1)
    h.layer.set_zoom(0.25)  # viewport now spans 400/0.25 = 1600 scene px
    assert h.layer.mounted_pages() == (0, 1, 2, 3, 4)


def test_the_page_gap_keeps_its_ratio_to_the_page_at_every_zoom(
    make_harness: Callable[..., Harness],
) -> None:
    """The inter-page gap is laid out in DOCUMENT px, so it zooms too."""
    h = make_harness()
    ratios: list[float] = []
    for zoom in (0.25, 0.5, 1.0, 2.0):
        h.layer.set_zoom(zoom)
        _x, top, _w, page_h = h.layer.page_geometry(0)
        next_top = h.layer.page_geometry(1)[1]
        scene_gap = next_top - (top + page_h)
        assert scene_gap == pytest.approx(h.layer.gap)  # document px, never rescaled
        screen_gap = scene_gap * zoom
        assert screen_gap == pytest.approx(24.0 * zoom)  # on screen it zooms WITH the page
        ratios.append(screen_gap / (page_h * zoom))

    assert max(ratios) - min(ratios) < 1e-12, f"the gap/page ratio moved: {ratios}"
    assert ratios[0] == pytest.approx(24.0 / 300.0)  # DEFAULT_THEME.pageGapPx / page height


def test_grid_spacing_rounds_and_needs_the_grid_on(make_harness: Callable[..., Harness]) -> None:
    h = make_harness()
    h.layer.flush()
    h.layer.set_grid_spacing(30.4)
    assert h.layer.get_grid_spacing() == 30.0
    assert h.layer.dirty_pages() == ()  # grid off → spacing is inert
    h.layer.set_show_grid(True)
    h.layer.flush()
    h.layer.set_grid_spacing(0.2)  # max(1, …) → 1
    assert h.layer.get_grid_spacing() == 1.0
    assert h.layer.dirty_pages() == (0, 1)


def test_set_snap_to_grid_never_repaints(harness: Harness) -> None:
    harness.layer.flush()
    harness.layer.set_snap_to_grid(True)
    assert harness.layer.get_snap_to_grid() is True
    assert harness.layer.dirty_pages() == ()


# --- lifecycle  -----------------------------------------------


def test_get_page_surface_returns_the_placeholder(harness: Harness) -> None:
    assert harness.layer.get_page_surface(0) is harness.host.surfaces[0]
    assert harness.layer.get_page_surface(7) is None


def test_destroy_unmounts_and_drops_every_surface(make_harness: Callable[..., Harness]) -> None:
    h = make_harness()
    h.layer.destroy()
    # Teardown walks pages from the tail, so drops arrive in reverse index
    # order; every surface that was ever created is dropped exactly once.
    assert sorted(h.host.dropped, key=lambda s: s.index) == h.host.surfaces
    assert h.layer.mounted_pages() == ()
    assert h.layer.dirty_pages() == ()
    assert h.layer.get_page_surface(0) is None
    # every entry point is inert afterwards
    h.layer.set_tree(make_tree([make_page(0)]))
    h.layer.schedule()
    h.layer.flush()
    assert h.layer.dirty_pages() == ()
    assert len(h.host.dropped) == 2


def test_flush_without_a_tree_just_clears_the_damage() -> None:
    layer = create_paint_layer(FakeHost())
    layer._dirty[0] = None  # simulate damage that outlived its tree
    layer.flush()
    assert layer.dirty_pages() == ()
    layer.destroy()
