# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Coordinate page paint, scroll and zoom over a paint host."""

from __future__ import annotations

import bisect
import math
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import Any, Literal, Protocol

from PySide6.QtCore import QCoreApplication, QTimer

from solidwriting.layout.custom_registry import CustomFontRegistry, set_active_font_registry
from solidwriting.layout.geometry import CaretRect, Rect
from solidwriting.layout.layout_tree import LayoutTree, Page
from solidwriting.model.document import Watermark
from solidwriting.ui.decorations import (
    BADGE_DOT_RADIUS,
    BADGE_HEIGHT,
    EMPTY_DECORATIONS,
    ResolvedDecorations,
)
from solidwriting.ui.renderer import (
    EMPTY_REVIEW_DECOS,
    PIN_OFFSET_PX,
    PIN_RADIUS_PX,
    AdornLayer,
    ColumnGuide,
    ImageResolver,
    PaintInputs,
    PaintMemos,
    ReviewDecorations,
    RowGuide,
    TableMoveHandle,
    page_damage,
    pages_of,
    paint_inputs_equal,
)
from solidwriting.ui.theme import ResolvedTheme
from solidwriting.ui.ui_constants import ZOOM_MAX, ZOOM_MIN, clamp_zoom

__all__ = [
    "CARET_BLINK_HIDDEN_MS",
    "CARET_BLINK_VISIBLE_MS",
    "PaintHost",
    "PaintLayer",
    "PaintLayerOptions",
    "PagePoint",
    "PageSurface",
    "RemoteCaret",
    "create_paint_layer",
]

#: ``@keyframes sw-caret-blink{0%,55%{opacity:1}…}`` of a 1.06s step-end cycle).
CARET_BLINK_VISIBLE_MS: int = 583
#: Caret hidden window of the same cycle (1060ms − 583ms).
CARET_BLINK_HIDDEN_MS: int = 477

#: Wall-clock slice of ONE timer-driven flush pass. A far scroll jump can
#: dirty six+ mounted pages (~95ms of rasterization each on a large doc);
#: painting them in a single synchronous pass is a ~1s freeze the user
#: experiences as a white buffer. The timer path paints the exposed pages
#: first and yields to the event loop between slices; the public
#: :meth:`PaintLayer.flush` keeps its paint-everything contract (tests,
#: print and export drive it directly with no event loop).
_FLUSH_SLICE_MS: float = 12.0
#: Hard page ceiling per timer slice, independent of wall clock: fast pages
#: cannot turn one slice into a full-screen synchronous repaint burst.
_FLUSH_MAX_PAGES: int = 4


# --- data records ------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class PagePoint:
    """A client point mapped onto page-local coordinates.

    """

    page_index: int
    x: float
    y: float
    #: False when the point fell OUTSIDE the page rect and ``x``/``y`` were
    #: clamped to the nearest edge (object selection must not "hit").
    inside: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoteCaret:
    """A remote collaborator's presence: caret (focus) + selection rects.

    """

    site_id: str
    color: str
    label: str
    #: Focus caret in page-local document coords, or None when hidden.
    rect: CaretRect | None = None
    #: Selection highlight rects, page-local document coords.
    rects: tuple[Rect, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class PaintLayerOptions:
    """Optional render-surface tuning.

    ``max_raster_pixels`` bounds one page backing image; ``raster_budget_bytes``
    bounds the mounted page rasters kept by the LRU; ``preview_quality`` is
    an optional temporary resolution factor for a first frame after a zoom or
    DPR transition before the crisp settle pass. It defaults to full quality
    so committed zoomed pages are sharp immediately.
    """

    chrome: bool = True
    theme: ResolvedTheme | None = None  # None → the host's theme
    zoom_min: float = ZOOM_MIN
    zoom_max: float = ZOOM_MAX
    font_registry: CustomFontRegistry | None = None
    image_resolver: ImageResolver | None = None
    memos: PaintMemos | None = None
    max_raster_pixels: int = 16_000_000
    raster_budget_bytes: int = 256 * 1024 * 1024
    preview_quality: float = 1.0


# --- host + surface protocols ------------------------------------------------


class PageSurface(Protocol):
    """One page's render target.

    Placeholder styling plus the mount/unmount of the live canvas and the
    overlays that hang off it. The Qt implementation is ``solidwriting.ui.scene.PageItem``;
    tests fake it with a dataclass.
    """

    def mount(self) -> None:
        """Attach the live backing store."""

    def unmount(self) -> None:
        """Drop the backing store."""

    def is_mounted(self) -> bool:
        """Whether the backing store is attached."""

    def render(self, page: Page, inputs: PaintInputs) -> None:
        """Repaint one page at ``inputs.scale``."""

    def set_geometry(self, left: float, top: float, width: float, height: float) -> None:
        """Move/resize the page box (scene coordinates)."""

    def set_caret_overlay(self, caret: CaretRect | None) -> None:
        """Show the local caret on this page (None hides it)."""

    def set_caret_blink(self, visible: bool) -> None:
        """Push the blink phase."""

    def set_remote_overlays(self, carets: Sequence[RemoteCaret]) -> None:
        """Reconcile the remote-presence overlays."""


class PaintHost(Protocol):
    """The scrolling/zooming container.
    ``scene`` coordinates are document px (the view transform is the zoom);
    ``client`` coordinates are viewport px and ``scroll`` values are display px,"""

    @property
    def theme(self) -> ResolvedTheme:
        """The container's resolved theme (source of the layer's default)."""

    def bind_layer(self, layer: PaintLayer) -> None:
        """Register the layer so the host can drive ``refresh_mounts``/geometry."""

    def make_surface(self, page_index: int, chrome: bool) -> PageSurface:
        """Create the placeholder for ``page_index``."""

    def drop_surface(self, surface: PageSurface) -> None:
        """Destroy a placeholder created by :meth:`make_surface`."""

    def device_pixel_ratio(self) -> float:
        """Device px per display px."""

    def container_client_size(self) -> tuple[float, float]:
        """Viewport size in display px."""

    def scroll_offset(self) -> tuple[float, float]:
        """Scroll position in display px."""

    def scroll_by(self, dx: float, dy: float) -> None:
        """Scroll by display px."""

    def client_to_scene(self, x: float, y: float) -> tuple[float, float]:
        """Map a viewport point to scene coordinates (mapToScene)."""

    def exposed_scene_rect(self) -> tuple[float, float, float, float]:
        """Viewport as a scene rect ``(x, y, w, h)`` - virtualization root."""

    def apply_zoom(self, zoom: float) -> None:
        """Apply the presentational zoom to the view transform."""

    def set_scene_rect(self, width: float, height: float) -> None:
        """Size the scrollable content (scene origin stays at ``0, 0``)."""

    def materialize_page(self, page_index: int) -> Page | None:
        """Fill a windowed-mount placeholder with the host's real page, or None.

        The layer calls this when it mounts a page whose tree entry is a
        PLACEHOLDER (``blocks=()``): the entry came from a cache mount that
        rebuilt only a prefix from the page store and defers the rest to
        on-demand reads. Returning the real page adopts it into the layer's
        working copy for every later paint; returning None leaves the
        placeholder (its geometry still holds). Hosts without an opinion -
        previews, tests - simply answer None and painting is unchanged.
        """


# --- the layer ---------------------------------------------------------------


_UNSET: Any = object()
_DETACHED_RASTER_CAP: int = 12


class PaintLayer:
    """The implemented ``PaintScheduler``.
    Construct it through :func:`create_paint_layer`; every public method is the"""

    __slots__ = (
        "_band_edit",
        "_hovered_band",
        "_caret",
        "_caret_page",
        "_chrome",
        "_col_guide",
        "_debug",
        "_decorations",
        "_destroyed",
        "_dirty",
        "_extent_pages",
        "_filled",
        "_field",
        "_flush_timer",
        "_font_registry",
        "_geometry",
        "_grid_spacing",
        "_host",
        "_image_resolver",
        "_inspector",
        "_layout_cols",
        "_blink_timer",
        "_blink_enabled",
        "_blink_visible",
        "_caret_pushed",
        "_detached_rasters",
        "_memos",
        "_mount_refresh_suspended",
        "_mounted",
        "_page_layout_mode",
        "_placeholders",
        "_preview_pending",
        "_preview_quality",
        "_prev_pages",
        "_raster_budget_bytes",
        "_raster_dpr",
        "_raster_lru",
        "_raster_max_pixels",
        "_remote",
        "_review",
        "_row_guide",
        "_scheduled",
        "_scene_size",
        "_search_rects",
        "_selection_pages",
        "_selection_provider",
        "_selection_static",
        "_sdt",
        "_show_grid",
        "_show_marks",
        "_snap",
        "_table_move_handle",
        "_theme",
        "_tree",
        "_watermark",
        "_zoom",
        "_zoom_gesture_active",
        "_zoom_gesture_commit",
        "_zoom_max",
        "_zoom_min",
    )

    def __init__(self, host: PaintHost, opts: PaintLayerOptions | None = None) -> None:
        opts = opts if opts is not None else PaintLayerOptions()
        self._host = host
        self._theme = opts.theme if opts.theme is not None else host.theme
        # Page chrome (shadow + gaps) is on by default; previews turn it off.
        # The gap also feeds clientToPage hit-testing.
        self._chrome = opts.chrome
        self._zoom_min = opts.zoom_min
        self._zoom_max = opts.zoom_max
        self._font_registry = opts.font_registry
        self._image_resolver = opts.image_resolver
        self._memos = opts.memos if opts.memos is not None else PaintMemos()
        self._raster_max_pixels = max(0, int(opts.max_raster_pixels))
        self._raster_budget_bytes = max(0, int(opts.raster_budget_bytes))
        self._preview_quality = max(0.1, min(1.0, float(opts.preview_quality)))
        self._preview_pending = False
        self._zoom_gesture_active = False
        self._zoom_gesture_commit = 1.0
        try:
            self._raster_dpr = float(host.device_pixel_ratio())
        except AttributeError:
            # A host subclass may assign its saved DPR after super().__init__().
            self._raster_dpr = 1.0
        self._raster_lru: OrderedDict[int, None] = OrderedDict()
        self._detached_rasters: OrderedDict[int, tuple[tuple[object, ...], Any]] = OrderedDict()
        self._tree: LayoutTree | None = None
        # Page boxes by index. A slot is a live surface ONLY while its page is
        # mounted (or while an overlay forced one via ensure_surface); None is
        # the overwhelmingly common case on a large document - only the few
        # viewport pages carry a QGraphicsItem, so a 16k-page open builds and
        # tears down ~a screenful of items instead of 16k.
        self._placeholders: list[PageSurface | None] = []
        self._mounted: dict[int, PageSurface] = {}
        # The (page, surface) the caret overlay currently sits on. An overlay
        # only ever exists on that one page, so a caret move clears exactly one
        # slot instead of walking the whole per-page placeholder list (64,473
        # entries at the big fixture - 4.6ms per publish).
        self._caret_pushed: tuple[int, PageSurface] | None = None
        self._geometry: list[tuple[float, float, float, float]] = []
        self._scene_size: tuple[float, float] = (0.0, 0.0)
        # Estimated TOTAL page count for the scroll extent. When the tree holds
        # only a laid-out PREFIX (windowed open), the scene must still span the
        # whole document so the scrollbar maps 1:1 across it; ``None`` = no
        # estimate, scene is exactly the materialized pages.
        self._extent_pages: int | None = None
        self._dirty: dict[int, tuple[float, float] | None] = {}
        self._prev_pages: dict[int, Page] = {}
        # Real pages adopted over PLACEHOLDER tree entries (a windowed cache
        # mount, filled on demand by materialize_page): keyed by page index,
        # painted instead of ``tree.pages[index]``. Lives beside the tree
        # because partial tree swaps keep surviving indexes valid; dropped by
        # clear_fills (the store behind it is going away) and destroy.
        self._filled: dict[int, Page] = {}
        self._selection_static: tuple[Rect, ...] = ()
        # A whole-document selection hands over a per-page callback instead
        # of every rect (a 64k-page select-all would build tens of millions).
        # ``_selection_pages`` is the set of pages it can paint on, would
        # damage the right boxes when the selection moves.
        self._selection_provider: Callable[[LayoutTree, int], Sequence[Rect]] | None = None
        self._selection_pages: range | tuple[int, ...] = ()
        self._search_rects: tuple[Rect, ...] = ()
        self._review: ReviewDecorations = EMPTY_REVIEW_DECOS
        self._decorations: ResolvedDecorations = EMPTY_DECORATIONS
        self._sdt: tuple[AdornLayer, ...] | None = None
        self._field: AdornLayer | None = None
        self._inspector: AdornLayer | None = None
        self._debug: set[str] = set()
        self._band_edit: Literal["header", "footer"] | None = None
        self._hovered_band: tuple[Literal["header", "footer"], int] | None = None
        self._col_guide: ColumnGuide | None = None
        self._row_guide: RowGuide | None = None
        self._table_move_handle: TableMoveHandle | None = None
        self._show_grid = False
        self._snap = False
        self._grid_spacing = 24.0  # 1/4 inch @96dpi
        self._show_marks = False
        self._watermark: Watermark | None = None
        self._caret: CaretRect | None = None
        self._caret_page: int | None = None
        self._remote: tuple[RemoteCaret, ...] = ()
        self._flush_timer: QTimer | None = None
        self._blink_timer: QTimer | None = None
        self._blink_enabled = True
        self._blink_visible = True
        self._zoom = 1.0
        self._page_layout_mode: Literal["single", "multiple"] = "single"
        self._layout_cols: int = 1
        self._scheduled = False
        self._destroyed = False
        self._mount_refresh_suspended = False
        host.bind_layer(self)

    @property
    def zoom(self) -> float:
        """Current presentational zoom."""
        return self._zoom

    @property
    def theme(self) -> ResolvedTheme:
        """The resolved theme this layer paints with."""
        return self._theme

    @property
    def gap(self) -> float:
        """Inter-page gap in document px (``chrome ? theme.page_gap_px : 0``).

        The layout multiplies this by zoom, so the on-screen gap is the same
        number in unscaled layout px.
        """
        return self._theme.page_gap_px if self._chrome else 0.0

    def dirty_pages(self) -> tuple[int, ...]:
        return tuple(self._dirty)

    def mounted_pages(self) -> tuple[int, ...]:
        """Pages with a live backing store, ascending."""
        return tuple(sorted(self._mounted))

    def page_geometry(self, page_index: int) -> tuple[float, float, float, float]:
        """Scene ``(left, top, width, height)`` of a page box."""
        return self._geometry[page_index]

    def page_box_count(self) -> int:
        return len(self._geometry)

    def covered_bottom(self) -> float:
        """Scene Y of the bottom edge of the last MATERIALIZED page box.

        The materialized frontier: scene beyond this line has no boxes yet
        (during a cold progressive pass the extent estimate has already
        stretched the scene hundreds of pages past it), so a viewport resting
        past it would paint blank. Geometry is written in page order, hence
        the last entry. 0.0 when no boxes exist.
        """
        if not self._geometry:
            return 0.0
        _left, top, _width, height = self._geometry[-1]
        return top + height

    def first_page_after(self, scene_y: float) -> int | None:
        """First page whose bottom edge lies past ``scene_y``.

        Page boxes are written top-to-bottom with a fixed gap, so their
        bottoms are monotonic. The vertical ruler needs the page under the
        viewport top on every scroll tick; scanning from page 0 made a 64k
        document pay tens of thousands of ``page_geometry`` calls per tick
        (the reported scroll lag). Binary-search instead, mirroring
        :meth:`refresh_mounts`.
        """
        if not self._geometry:
            return None
        index = bisect.bisect_right(
            self._geometry, scene_y, key=lambda g: g[1] + g[3]
        )
        return index if index < len(self._geometry) else None

    # damage: set_tree + the rebuild
    def set_tree(
        self, tree: LayoutTree, *, extent_pages: int | None | object = _UNSET
    ) -> None:
        """Swap the layout tree and repaint only what changed.

        Page-set changes reconcile the placeholder boxes, but dirtying is
        ALWAYS decided per mounted page by the ``paintInputsEqual`` structural
        compare (identity short-circuits). The old dims path wholesale-cleared
        ``_prev_pages`` and unconditionally dirtied every mounted page, which
        repainted the viewport on EVERY partial tree of a progressive open
        (~280 times) for zero visible change.
        """
        if self._destroyed:
            return
        self._preview_pending = False
        extent_changed = False
        if extent_pages is not _UNSET:
            norm_extent = (
                None if extent_pages is None else max(0, int(extent_pages))  # type: ignore[call-overload]
            )
            if norm_extent != self._extent_pages:
                self._extent_pages = norm_extent
                extent_changed = True
        previous = self._tree
        if previous is not None and len(previous.pages) == len(tree.pages):
            # Both digests known: compare two ints (see LayoutTree.dims_rev).
            # Unknown on either side (a window mount, a spliced tree whose page
            # count changed) keeps the exact per-page scan below.
            if previous.dims_rev is not None and tree.dims_rev is not None:
                dims_changed = previous.dims_rev != tree.dims_rev
            else:
                dims_changed = any(
                    previous.pages[i].width_px != page.width_px
                    or previous.pages[i].height_px != page.height_px
                    for i, page in enumerate(tree.pages)
                )
        else:
            dims_changed = True
        self._tree = tree
        if self._selection_provider is not None:
            # The lazy selection resolved its endpoints against the OLD tree;
            # damage its pages so the next flush asks for fresh rects.
            self._mark(self._selection_pages)
        if dims_changed or extent_changed:
            # Surviving pages keep their index (a progressive open only grows
            # the tail), so their prev entries stay valid - prune past the new
            # end instead of dropping them wholesale.
            for key in [k for k in self._prev_pages if k >= len(tree.pages)]:
                del self._prev_pages[key]
            for key in [k for k in self._filled if k >= len(tree.pages)]:
                del self._filled[key]
            for key in [k for k in self._detached_rasters if k >= len(tree.pages)]:
                del self._detached_rasters[key]
            self._rebuild_placeholders()
        for index in tuple(self._mounted):
            # A windowed mount paints its ADOPTED fill, not the placeholder the
            # tree still carries - compare what is actually on screen.
            page = self._filled[index] if index in self._filled else tree.pages[index]
            prev = self._prev_pages.get(index)
            if prev is not None and paint_inputs_equal(prev, page):
                continue
            self._prev_pages[index] = page
            if prev is None:
                # No previous paint record means the mounted surface can hold
                # an outgoing document's bitmap (release_document_caches clears
                # _prev_pages). Repaint the whole page instead of asking
                # page_damage(None, page), which reports no change.
                self._dirty[index] = None
                continue
            dmg = page_damage(prev, page)
            if dmg is None:
                continue
            if dmg.full:
                self._dirty[index] = None
            else:
                self._band_union(index, (dmg.y0, dmg.y1))
        self.schedule()

    def _rebuild_placeholders(self) -> None:
        """Reconcile the page boxes against ``tree.pages``.
        Surplus boxes are trimmed from the tail and deficits appended; a
        SURVIVING MOUNTED page keeps its identity (and any overlay child) so an
        image-resize drag never loses pointer capture. Surfaces are lazy: a
        deficit appends an empty slot, and the QGraphicsItem is created on
        first mount (see :meth:`_mount`), so rebuilding a 16k-page tree costs
        list churn, not 16k scene items."""
        tree = self._tree
        if tree is None:
            for index in range(len(self._placeholders) - 1, -1, -1):
                self._unmount(index)  # drops a mounted surface
                surface = self._placeholders.pop()
                if surface is not None:  # off-screen overlay host (ensure_surface)
                    self._host.drop_surface(surface)
            self._geometry.clear()
            self._caret = None
            self._caret_page = None
            self._caret_pushed = None
            return
        want = len(tree.pages)
        while len(self._placeholders) > want:
            index = len(self._placeholders) - 1
            self._unmount(index)  # drops a mounted surface
            surface = self._placeholders.pop()
            if surface is not None:  # off-screen overlay host (ensure_surface)
                self._host.drop_surface(surface)
        while len(self._placeholders) < want:
            self._placeholders.append(None)
        self.refresh_layout()
        # Mounted pages are dirtied by set_tree's paint-inputs compare after
        # this returns - an unconditional dirty here repainted the viewport on
        # every partial tree (growing page count) with nothing visible changed.
        # The rebuilt boxes lost their overlay children - re-push them.
        self._push_caret()
        self._push_remote()

    def set_page_estimate(self, pages: int | None) -> None:
        """Set the ESTIMATED total page count driving the scroll extent.

        A windowed open materializes only the laid-out prefix in ``self._tree``;
        without an estimate the scene (and scrollbar) would stop at that prefix.
        The estimate extends the scene so the scrollbar spans the whole document
        while the tail pages are still unmaterialized. ``None`` clears it.
        """
        pages = None if pages is None else max(0, int(pages))
        if pages == self._extent_pages:
            return
        self._extent_pages = pages
        self.refresh_layout()

    def refresh_layout(self) -> None:
        """Recompute every page box and the scrollable scene size.

        Also re-evaluates the mount window, so placeholder resizing cannot
        re-fire a mount check outside ``set_tree``/``set_zoom``.
        """
        tree = self._tree
        if tree is None:
            return
        container_w, _ = self._host.container_client_size()
        zoom = self._zoom
        if not self._placeholders:
            # An empty document still shows the wrap's padding block.
            self._scene_size = (container_w / zoom, 2 * self.gap)
            self._host.set_scene_rect(*self._scene_size)
            return
        gap_scene = self.gap
        left_of_page = container_w / zoom
        top = gap_scene
        total_right = 0.0
        if self._page_layout_mode == "multiple" and len(tree.pages) >= 2:
            pages = tree.pages
            n_pages = len(pages)
            p0_w = pages[0].width_px
            fit_cols = int((left_of_page - gap_scene) // (p0_w + gap_scene))
            if fit_cols >= 2:
                cols = min(4, fit_cols)
            elif container_w >= 640:
                cols = 2
            else:
                cols = 1
            self._layout_cols = cols
            placeholders = self._placeholders
            n_placeholders = len(placeholders)
            geom_list = self._geometry
            for row_start in range(0, n_pages, cols):
                row_end = min(n_pages, row_start + cols)
                row_w = (row_end - row_start - 1) * gap_scene
                for i in range(row_start, row_end):
                    row_w += pages[i].width_px
                cur_x = max(gap_scene, (left_of_page - row_w) / 2.0)
                row_h = 0.0
                for index in range(row_start, row_end):
                    page = pages[index]
                    width, height = page.width_px, page.height_px
                    geometry = (cur_x, top, width, height)
                    if index < n_placeholders:
                        placeholder = placeholders[index]
                        if placeholder is not None and (
                            index >= len(geom_list) or geom_list[index] != geometry
                        ):
                            placeholder.set_geometry(*geometry)
                    if index < len(geom_list):
                        geom_list[index] = geometry
                    else:
                        geom_list.append(geometry)
                    total_right = max(total_right, cur_x + width + gap_scene)
                    cur_x += width + gap_scene
                    if height > row_h:
                        row_h = height
                top += row_h + gap_scene
        else:
            self._layout_cols = 1
            for index, page in enumerate(tree.pages):
                width, height = page.width_px, page.height_px
                if width > left_of_page:
                    # Zoomed wider than viewport: anchor page at scene x=0 so no
                    # left-hand negative coordinates are clipped past scroll min.
                    left = 0.0
                    edge_right = width
                else:
                    left = (left_of_page - width) / 2.0
                    edge_right = left + width
                geometry = (left, top, width, height)
                if index < len(self._placeholders):
                    # Skip the QGraphicsItem round-trip (prepareGeometryChange +
                    # scene re-index) when the box did not move: a progressive
                    # open re-runs this on every partial tree, and unchanged pages
                    # made it O(pages x partials) - 128k set_geometry calls on a
                    # 707-page open. Page boxes are fixed paper size, so once laid
                    # out their tuples only change on zoom/resize/page-count edits.
                    # A lazy (unmaterialized) slot has no item to move - its
                    # geometry lives in ``self._geometry`` and is applied at mount.
                    placeholder = self._placeholders[index]
                    if placeholder is not None and (
                        index >= len(self._geometry) or self._geometry[index] != geometry
                    ):
                        placeholder.set_geometry(*geometry)
                if index < len(self._geometry):
                    self._geometry[index] = geometry
                else:
                    self._geometry.append(geometry)
                total_right = max(total_right, edge_right)
                top += height + gap_scene
        while len(self._geometry) > len(tree.pages):
            self._geometry.pop()
        # ``top`` already ends at padding-bottom: gap + Σ(height + gap) equals
        # the wrap's total box.
        height_total = top
        extent = self._extent_pages
        if extent is not None and extent > len(tree.pages) and tree.pages:
            avg_page = sum(p.height_px for p in tree.pages) / len(tree.pages)
            cols = max(1, self._layout_cols)
            rem_rows = (extent - len(tree.pages) + cols - 1) // cols
            height_total += rem_rows * (avg_page + gap_scene)
        self._scene_size = (max(left_of_page, total_right), height_total)
        self._host.set_scene_rect(*self._scene_size)
        # Resized boxes shift every page's position → the exposed rect may
        # cover a different page set.
        self.refresh_mounts()

    # virtualization
    def set_mount_refresh_suspended(self, suspended: bool) -> None:
        """Coalesce mount-window updates while a view animation repositions scrollbars.

        Zoom preview frames change transform, scene width and both scrollbar
        values in sequence. Without this guard each intermediate scrollbar
        value ran a mount-window pass and could unmount/remount pages (and
        dirty their rasters) several times per frame on a large document. The
        caller resumes and calls :meth:`refresh_mounts` once for the final
        frame state.
        """
        self._mount_refresh_suspended = bool(suspended)

    def refresh_mounts(self) -> None:
        """Mount/unmount pages against the exposed rect.

        The old loop walked every page box on every scroll event, so a 64k-page
        document paid 64k tuple unpacks per wheel tick just to decide that a
        screenful was visible. Page tops are monotonic, so binary-search the
        first page whose bottom reaches the overscan top and stop at the first
        page below the overscan bottom; only mounted pages outside that range
        need an unmount.
        """
        if self._tree is None or self._mount_refresh_suspended:
            return
        x, y, width, height = self._host.exposed_scene_rect()
        over = height  # 100% of the root height, above and below
        top, bottom = y - over, y + height + over
        geom = self._geometry
        if not geom:
            for index in tuple(self._mounted):
                self._unmount(index)
            return
        start = bisect.bisect_left(geom, top, key=lambda g: g[1] + g[3])
        if self._layout_cols > 1:
            start = (start // self._layout_cols) * self._layout_cols
        hit: set[int] = set()
        for index in range(start, len(geom)):
            left, ntop, pw, _ph = geom[index]
            if ntop > bottom:
                break
            if not (left + pw < x or left > x + width):
                hit.add(index)
        for index in tuple(self._mounted):
            if index not in hit:
                self._unmount(index)
        for index in sorted(hit):
            was_mounted = index in self._mounted
            self._mount(index)
            if not was_mounted:
                continue
            surface = self._mounted.get(index)
            if surface is None:
                continue
            has_raster = getattr(surface, "has_raster", None)
            if has_raster is not None:
                has_value = has_raster() if callable(has_raster) else has_raster
                if not bool(has_value):
                    # An LRU-evicted mounted page came back into view: repaint
                    # it instead of painting the empty white floor forever.
                    self._dirty[index] = None
                    self.schedule()

    def clear_fills(self) -> None:
        """Drop adopted real pages (windowed cache mount).

        Called when the store behind the fills is going away (an edit, a
        document replace, the installed final tree, destroy): future mounts
        fall back to whatever pages the current tree actually carries.
        """
        self._filled.clear()
        self._detached_rasters.clear()

    def release_document_caches(self) -> None:
        """Drop cached references to the outgoing document's pages and overlays."""
        self._filled.clear()
        self._prev_pages.clear()
        self._dirty.clear()
        self._raster_lru.clear()
        self._detached_rasters.clear()
        self._selection_provider = None
        self._selection_pages = ()
        self._selection_static = ()
        self._search_rects = ()

    def _detached_tag(self, page: Page) -> tuple[object, ...] | None:
        """Cache key for detached clean page rasters; None when overlays vary."""
        if (
            self._selection_static
            or self._selection_provider is not None
            or self._search_rects
            or self._band_edit is not None
            or self._hovered_band is not None
            or self._col_guide is not None
            or self._row_guide is not None
            or self._table_move_handle is not None
            or self._sdt is not None
            or self._field is not None
            or self._inspector is not None
            or self._debug
            or self._review is not EMPTY_REVIEW_DECOS
            or self._decorations is not EMPTY_DECORATIONS
        ):
            return None
        return (
            id(page),
            round(self._zoom, 4),
            round(self._raster_dpr, 3),
            self._chrome,
            id(self._theme),
            self._show_marks,
            self._show_grid,
            self._grid_spacing,
            self._watermark,
        )

    def _mount(self, index: int) -> None:
        tree = self._tree
        if tree is None or index in self._mounted or index >= len(self._placeholders):
            return
        surface = self._placeholders[index]
        if surface is None:
            # Lazy surface: the item is born on first mount (a 16k-page open
            # only ever builds a screenful), carrying the box geometry the
            # layout recorded for this index.
            surface = self._host.make_surface(index, self._chrome)
            self._placeholders[index] = surface
            if index < len(self._geometry):
                surface.set_geometry(*self._geometry[index])
        page = tree.pages[index]
        if not page.blocks:
            # A windowed cache mount defers pages past its window: ask the
            # host to materialize the real page BEFORE first paint so the
            # surface never renders the empty placeholder when the fill
            # exists (the store read is ~1ms per page).
            materialize = getattr(self._host, "materialize_page", None)
            if materialize is not None:
                filled = materialize(index)
                if filled is not None:
                    self._filled[index] = filled
                    page = filled
        surface.mount()
        self._mounted[index] = surface
        adopted = False
        cached = self._detached_rasters.pop(index, None)
        if cached is not None:
            cached_tag, cached_img = cached
            cur_tag = self._detached_tag(page)
            adopt_fn = getattr(surface, "adopt_raster", None)
            if cur_tag is not None and cached_tag == cur_tag and callable(adopt_fn):
                adopt_fn(cached_img)
                adopted = True
        if not adopted:
            self._dirty[index] = None
        else:
            self._touch_raster_lru(index)
        self._prev_pages[index] = page
        # Overlays were pushed while this slot was an empty hole (or before
        # the page was born) - re-push for THIS surface only.
        if index == self._caret_page and self._caret is not None:
            surface.set_caret_overlay(self._caret)
            surface.set_caret_blink(self._blink_visible)
            # Keep the "the overlay lives on exactly this surface" invariant
            # that `_push_caret` relies on when the caret moves away later.
            self._caret_pushed = (index, surface)
        if self._remote:
            surface.set_remote_overlays(self._remote)
        if not adopted:
            self.schedule()

    def _unmount(self, index: int) -> None:
        surface = self._mounted.pop(index, None)
        if surface is None:
            return
        self._raster_lru.pop(index, None)
        prev_page = self._prev_pages.pop(index, None)
        was_dirty = self._dirty.pop(index, _UNSET) is not _UNSET
        if not was_dirty and prev_page is not None and not self._destroyed:
            tag = self._detached_tag(prev_page)
            take_fn = getattr(surface, "take_raster", None)
            if tag is not None and callable(take_fn):
                img = take_fn()
                if img is not None:
                    self._detached_rasters[index] = (tag, img)
                    self._detached_rasters.move_to_end(index)
                    while len(self._detached_rasters) > _DETACHED_RASTER_CAP:
                        self._detached_rasters.popitem(last=False)
        surface.unmount()
        # The item's life ends here: drop it from the scene so an unmount on
        # scroll-away frees the Qt item instead of keeping every visited page
        # alive until close (destroy would pay 21.9s dropping 16k items).
        self._placeholders[index] = None
        self._host.drop_surface(surface)

    # scheduling
    def schedule(self) -> None:
        """Coalesce: paint once on the next tick."""
        if self._scheduled or self._destroyed:
            return
        self._scheduled = True
        timer = self._flush_source()
        if timer is not None:
            timer.start(0)  # zero-delay single shot runs on the next event-loop turn

    def _flush_source(self) -> QTimer | None:
        """The shared single-shot ``QTimer(0)`` would coalesce flush requests,
        or None headless.

        Created lazily on first use and only when a ``QCoreApplication``
        exists - ``QTimer.start`` would otherwise fail silently, and a test
        drives :meth:`flush` directly instead.
        """
        if self._destroyed:
            return None
        if self._flush_timer is None:
            if QCoreApplication.instance() is None:
                return None
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(self._flush_slice)
            self._flush_timer = timer
        return self._flush_timer

    def flush(self) -> None:
        """Paint every dirty mounted page synchronously at full raster quality.

        Public on purpose: tests, print and export have no event loop. When a
        ``QCoreApplication`` exists the timer merely defers this call.
        """
        self._scheduled = False
        if self._flush_timer is not None:
            self._flush_timer.stop()
        tree = self._tree
        if tree is None:
            self._dirty.clear()
            self._preview_pending = False
            return
        if self._font_registry is not None:
            # Assert this instance's fonts for the whole synchronous pass so
            # charStyleToFont resolves against them.
            set_active_font_registry(self._font_registry)
        self._sync_device_pixel_ratio()
        self._preview_pending = False
        inputs = self._paint_inputs(self._dirty)
        exposed, primary = self._exposed_indices()
        protected = self._visible_mounted_indices() | set(exposed)
        for index in tuple(self._dirty):
            surface = self._mounted.get(index)
            if surface is None or index >= len(tree.pages):
                continue
            self._paint_surface(
                surface, index, self._filled.get(index, tree.pages[index]), inputs
            )
            self._touch_raster_lru(index)
            self._enforce_raster_budget(protected, primary)
        self._dirty.clear()

    def _paint_surface(
        self, surface: PageSurface, index: int, page: Page, inputs: PaintInputs
    ) -> None:
        """Paint one dirty page, narrowing to its pending band when recorded.

        ``self._dirty[index]`` is ``None`` (full page) or a ``(y0, y1)`` band.
        Feature-detects ``render_band`` so a surface that only implements the
        full ``render`` (test fakes) keeps working unchanged.
        """
        band = self._dirty.get(index)
        render_band = getattr(surface, "render_band", None)
        if band is not None and render_band is not None:
            render_band(page, inputs, band[0], band[1])
        else:
            surface.render(page, inputs)

    def _flush_slice(self) -> None:
        """Timer target: paint dirty pages within a wall-clock slice budget.

        Exposed pages are ordered first (top/current page first), then the
        prefetch ring. The first page always paints in the current turn so the
        viewport makes progress even when a single page exceeds the budget;
        every later page is checked against :data:`_FLUSH_SLICE_MS`. A low-
        resolution preview pass renders the primary exposed page for the first
        frame after a zoom/DPR change and leaves it dirty for the crisp pass on
        the next event-loop turn.
        """
        self._scheduled = False
        if self._flush_timer is not None:
            self._flush_timer.stop()
        tree = self._tree
        if tree is None:
            self._dirty.clear()
            self._preview_pending = False
            return
        if self._font_registry is not None:
            set_active_font_registry(self._font_registry)
        self._sync_device_pixel_ratio()
        if not self._dirty:
            self._preview_pending = False
            return
        exposed, primary = self._exposed_indices()
        exposed_set = set(exposed)
        valid: list[int] = []
        ordered = [*exposed, *sorted(i for i in self._dirty if i not in exposed_set)]
        for index in ordered:
            if index in self._mounted and index < len(tree.pages):
                valid.append(index)
            else:
                self._dirty.pop(index, None)
        if not valid:
            self._preview_pending = False
            return
        if self._preview_pending and self._preview_quality < 1.0 and primary is not None:
            self._preview_pending = False
            if primary in self._dirty and primary in self._mounted:
                preview_inputs = self._paint_inputs(
                    [primary], quality=self._preview_quality
                )
                self._paint_surface(
                    self._mounted[primary],
                    primary,
                    self._filled.get(primary, tree.pages[primary]),
                    preview_inputs,
                )
                self._touch_raster_lru(primary)
                self._enforce_raster_budget(set(exposed), primary)
            self.schedule()
            return
        self._preview_pending = False
        inputs = self._paint_inputs(self._dirty)
        deadline = time.perf_counter() + _FLUSH_SLICE_MS / 1000.0
        protected = self._visible_mounted_indices() | exposed_set
        painted_any = False
        painted_count = 0
        for index in valid:
            if painted_any and (
                time.perf_counter() >= deadline
                or painted_count >= _FLUSH_MAX_PAGES
            ):
                break
            surface = self._mounted.get(index)
            if surface is None or index >= len(tree.pages):
                self._dirty.pop(index, None)
                continue
            self._paint_surface(
                surface, index, self._filled.get(index, tree.pages[index]), inputs
            )
            self._dirty.pop(index, None)
            self._touch_raster_lru(index)
            self._enforce_raster_budget(protected, primary)
            painted_any = True
            painted_count += 1
        if self._dirty:
            self.schedule()

    def _visible_mounted_indices(self) -> set[int]:
        """Mounted pages currently overlapping the exposed viewport."""
        if self._tree is None:
            return set()
        x, y, width, height = self._host.exposed_scene_rect()
        visible: set[int] = set()
        for index in self._mounted:
            if index >= len(self._tree.pages):
                continue
            box = self._geometry[index] if index < len(self._geometry) else None
            if box is None:
                continue
            left, top, pw, ph = box
            overlap = min(top + ph, y + height) - max(top, y)
            horizontal = min(left + pw, x + width) - max(left, x)
            if overlap > 0 and horizontal > 0:
                visible.add(index)
        return visible

    def _exposed_indices(self) -> tuple[list[int], int | None]:
        """Dirty mounted pages overlapping the viewport, sorted top-first."""
        if self._tree is None:
            return [], None
        x, y, width, height = self._host.exposed_scene_rect()
        exposed: list[int] = []
        for index in self._dirty:
            if index not in self._mounted or index >= len(self._tree.pages):
                continue
            box = self._geometry[index] if index < len(self._geometry) else None
            if box is None:
                continue
            left, top, pw, ph = box
            overlap = min(top + ph, y + height) - max(top, y)
            horizontal = min(left + pw, x + width) - max(left, x)
            if overlap > 0 and horizontal > 0:
                exposed.append(index)
        exposed.sort()
        return exposed, (exposed[0] if exposed else None)

    def _touch_raster_lru(self, index: int) -> None:
        if index in self._raster_lru:
            self._raster_lru.move_to_end(index)
        else:
            self._raster_lru[index] = None

    @staticmethod
    def _surface_raster_bytes(surface: PageSurface) -> int:
        prop = getattr(surface, "raster_bytes", 0)
        value = prop() if callable(prop) else prop
        return max(0, int(value or 0))

    def _enforce_raster_budget(
        self, protected: set[int], primary: int | None
    ) -> None:
        """Evict least-recently-painted rasters until the byte budget holds."""
        if self._raster_budget_bytes <= 0:
            return
        total = sum(
            self._surface_raster_bytes(surface)
            for surface in self._mounted.values()
        )
        if total <= self._raster_budget_bytes:
            return

        def evict(index: int) -> bool:
            nonlocal total
            surface = self._mounted.get(index)
            if surface is None:
                return False
            drop = getattr(surface, "drop_raster", None)
            if not callable(drop):
                return False
            before = self._surface_raster_bytes(surface)
            if before <= 0:
                self._raster_lru.pop(index, None)
                return False
            drop()
            self._raster_lru.pop(index, None)
            total -= before
            return True

        for index in list(self._raster_lru):
            if total <= self._raster_budget_bytes:
                return
            if index in protected or index == primary:
                continue
            evict(index)
        for index in list(self._raster_lru):
            if total <= self._raster_budget_bytes:
                return
            if index == primary:
                continue
            evict(index)

    def _paint_inputs(
        self, pages: Iterable[int] | None = None, *, quality: float = 1.0
    ) -> PaintInputs:
        """Build the immutable ``PaintInputs`` for one flush.

        ``pages`` lets a lazy selection answer just for the pages being
        painted; ``None`` (tests, export) materializes the whole selection.
        """
        selection = self._selection_static
        provider = self._selection_provider
        tree = self._tree
        if provider is not None and tree is not None:
            wanted = self._selection_pages if pages is None else pages
            selection = tuple(
                rect for index in wanted for rect in provider(tree, index)
            )
        return PaintInputs(
            theme=self._theme,
            scale=self._host.device_pixel_ratio() * self._zoom,
            raster_quality=max(0.1, min(1.0, float(quality))),
            max_raster_pixels=self._raster_max_pixels,
            search_rects=self._search_rects,
            selection_rects=selection,
            review=self._review,
            decorations=self._decorations,
            sdt_adorn=self._sdt,
            field_adorn=self._field,
            inspector_adorn=self._inspector,
            debug_overlays=frozenset(self._debug),
            band_edit_mode=self._band_edit,
            hovered_band=self._hovered_band,
            col_guide=self._col_guide,
            row_guide=self._row_guide,
            table_move_handle=self._table_move_handle,
            show_grid=self._show_grid,
            grid_spacing_px=self._grid_spacing,
            show_formatting_marks=self._show_marks,
            watermark=self._watermark,
            image_resolver=self._image_resolver,
            memos=self._memos,
        )

    def repaint_all_live(self) -> None:
        """Repaint every mounted page."""
        self._detached_rasters.clear()
        for index in tuple(self._mounted):
            self._dirty[index] = None
        self.schedule()

    # overlay setters
    def _band_union(self, index: int, band: tuple[float, float]) -> None:
        """Widen a pending band dirty for ``index`` (keeps a full dirty as full).

        Consecutive ``set_tree``/overlay diffs union so a raster built from an
        older tree is still fully covered: ``prev0→prev1 ∪ prev1→prev2`` ⊇ the
        total delta.
        """
        cur = self._dirty.get(index)
        if index in self._dirty and cur is None:
            return  # already a full-page dirty
        if cur is None:
            self._dirty[index] = band
        else:
            self._dirty[index] = (min(cur[0], band[0]), max(cur[1], band[1]))

    def _mark(
        self, page_indexes: Iterable[int], band: tuple[float, float] | None = None
    ) -> None:
        """Dirty the given pages that are actually mounted, then schedule.
        ``band`` narrows the repaint to a page-space y-range (None = full page,
        the historic behavior). Takes any iterable so the callers can hand over"""
        for index in page_indexes:
            if index in self._mounted:
                if band is None:
                    self._dirty[index] = None
                else:
                    self._band_union(index, band)
        self.schedule()

    def set_band_edit_mode(self, band: Literal["header", "footer"] | None) -> None:
        if band == self._band_edit:
            return
        self._band_edit = band
        self.repaint_all_live()

    def set_hovered_band(
        self, hovered: tuple[Literal["header", "footer"], int] | None
    ) -> None:
        if hovered == self._hovered_band:
            return
        old = self._hovered_band
        self._hovered_band = hovered
        tree = self._tree
        if tree is None:
            return
        for entry in (old, hovered):
            if entry is None:
                continue
            band, page_idx = entry
            if 0 <= page_idx < len(tree.pages):
                pg = tree.pages[page_idx]
                y_span = (
                    (0.0, pg.content_top_px + 4.0)
                    if band == "header"
                    else (max(0.0, pg.content_bottom_px - 4.0), pg.height_px)
                )
                self._mark((page_idx,), band=y_span)

    @property
    def _selection_rects(self) -> tuple[Rect, ...]:
        """Every selection rect, materializing a lazy provider on demand.

        Only introspection and tests read this: the painter asks the provider
        for the pages it is painting (see ``_paint_inputs``), so a select-all
        over 64k pages never builds the whole list.
        """
        provider = self._selection_provider
        if provider is None:
            return self._selection_static
        tree = self._tree
        if tree is None:
            return ()
        return tuple(
            rect for index in self._selection_pages for rect in provider(tree, index)
        )

    def set_selection_rects(self, rects: Sequence[Rect]) -> None:
        affected = chain(
            self._selection_pages,
            pages_of(self._selection_static),
            pages_of(rects),
        )
        self._selection_provider = None
        self._selection_pages = ()
        self._selection_static = tuple(rects)
        self._mark(affected)

    def set_selection_provider(
        self,
        provider: Callable[[LayoutTree, int], Sequence[Rect]],
        pages: range | tuple[int, ...],
    ) -> None:
        """Paint the selection from a per-page callback instead of a full list.

        ``pages`` bounds where the selection can appear, so an empty new
        selection still damages exactly the pages the old one painted.
        """
        affected = chain(
            self._selection_pages,
            pages,
            pages_of(self._selection_static),
        )
        self._selection_provider = provider
        self._selection_pages = pages
        self._selection_static = ()
        self._mark(affected)

    def set_search_rects(self, rects: Sequence[Rect]) -> None:
        affected = dict.fromkeys([*pages_of(self._search_rects), *pages_of(rects)])
        self._search_rects = tuple(rects)
        self._mark(affected)

    def set_review_decorations(self, decos: ReviewDecorations) -> None:

        def all_pages(decoset: ReviewDecorations) -> list[int]:
            return [
                *pages_of(decoset.comments),
                *pages_of(decoset.inserts),
                *pages_of(decoset.deletes),
                *pages_of(decoset.change_bars),
                *pages_of(decoset.pins),
            ]

        affected = dict.fromkeys([*all_pages(self._review), *all_pages(decos)])
        self._review = decos
        self._mark(affected)

    def set_decorations(self, decos: ResolvedDecorations) -> None:

        def all_pages(decoset: ResolvedDecorations) -> list[int]:
            return [
                *pages_of(decoset.highlights),
                *pages_of(decoset.underlines),
                *pages_of(decoset.boxes),
                *pages_of(decoset.badges),
            ]

        affected = dict.fromkeys([*all_pages(self._decorations), *all_pages(decos)])
        self._decorations = decos
        self._mark(affected)

    def set_sdt_adornment(self, layers: Sequence[AdornLayer] | None) -> None:

        def flat(items: Sequence[AdornLayer] | None) -> tuple[Rect, ...]:
            return tuple(rect for layer in (items or ()) for rect in layer.rects)

        affected = dict.fromkeys([*pages_of(flat(self._sdt)), *pages_of(flat(layers))])
        self._sdt = tuple(layers) if layers else None
        self._mark(affected)

    def set_field_adornment(self, adorn: AdornLayer | None) -> None:
        affected = dict.fromkeys(
            [
                *pages_of(self._field.rects if self._field else ()),
                *pages_of(adorn.rects if adorn else ()),
            ]
        )
        self._field = adorn
        self._mark(affected)

    def set_inspector_rects(self, adorn: AdornLayer | None) -> None:
        affected = dict.fromkeys(
            [
                *pages_of(self._inspector.rects if self._inspector else ()),
                *pages_of(adorn.rects if adorn else ()),
            ]
        )
        self._inspector = adorn
        self._mark(affected)

    def set_column_guide(self, guide: ColumnGuide | None) -> None:
        old = self._col_guide
        if old is None and guide is None:
            return
        if old is not None and guide is not None and (
            old.page_index,
            old.x,
            old.y,
            old.height,
        ) == (
            guide.page_index,
            guide.x,
            guide.y,
            guide.height,
        ):
            return
        self._col_guide = guide
        self._mark(_guide_pages(old, guide))

    def set_row_guide(self, guide: RowGuide | None) -> None:
        old = self._row_guide
        if old is None and guide is None:
            return
        if old is not None and guide is not None and (
            old.page_index,
            old.x,
            old.y,
            old.width,
        ) == (
            guide.page_index,
            guide.x,
            guide.y,
            guide.width,
        ):
            return
        self._row_guide = guide
        self._mark(_guide_pages(old, guide))

    def set_watermark(self, watermark: Watermark | None) -> None:
        if watermark == self._watermark:
            return
        self._watermark = watermark
        self.repaint_all_live()

    def set_table_move_handle(self, handle: TableMoveHandle | None) -> None:
        """Show the table move handle (the corner icon, with its drag ghost) or
        clear it.

        Same value-deduping contract as the two guides: hover fires per pointer
        move, so an unchanged handle must not repaint its page. The ghost rides
        along in the comparison - a drag whose preview changed (new pointer
        position, new size) IS a change, a re-park at the same geometry is not.
        """
        old = self._table_move_handle
        if old is None and handle is None:
            return
        if old is not None and handle is not None and (
            old.page_index,
            old.x,
            old.y,
            old.width,
            old.height,
            old.ghost,
            old.cursor,
        ) == (
            handle.page_index,
            handle.x,
            handle.y,
            handle.width,
            handle.height,
            handle.ghost,
            handle.cursor,
        ):
            return
        self._table_move_handle = handle
        self._mark(_guide_pages(old, handle))

    def set_debug_overlay(self, kind: str, on: bool) -> None:
        if on == (kind in self._debug):
            return
        if on:
            self._debug.add(kind)
        else:
            self._debug.discard(kind)
        self.repaint_all_live()

    # local caret
    def set_caret(self, caret: CaretRect | None) -> None:
        self._caret = caret
        self._caret_page = caret.page_index if caret is not None else None
        self._push_caret()
        self._restart_blink()

    def _push_caret(self) -> None:
        """The placeholder list carries one slot PER PAGE (64,473 on the big
        fixture), and this would clear every other slot on every caret set:
        4.6ms per publish, 148 publishes per keystroke. An overlay only ever
        lives on the page pushed last, so clearing that one slot is enough.
        ``_mount`` re-pushes the caret when its page's surface is born later
        and the identity check below covers a slot that was unmounted."""
        pushed = self._caret_pushed
        self._caret_pushed = None
        caret_page = self._caret_page
        if pushed is not None and pushed[0] != caret_page:
            page, previous_surface = pushed
            if (
                page < len(self._placeholders)
                and self._placeholders[page] is previous_surface
            ):
                previous_surface.set_caret_overlay(None)
        if self._caret is None or caret_page is None:
            return
        if not (0 <= caret_page < len(self._placeholders)):
            return
        surface = self._placeholders[caret_page]
        if surface is None:
            return  # lazy hole - _mount pushes the overlay when it appears
        surface.set_caret_overlay(self._caret)
        self._caret_pushed = (caret_page, surface)

    def _restart_blink(self) -> None:
        """Restart the animation: visible immediately, then alternate."""
        self._blink_visible = True
        if self._caret_page is not None and self._caret_page < len(self._placeholders):
            caret_surface = self._placeholders[self._caret_page]
            if caret_surface is not None:
                caret_surface.set_caret_blink(True)
        timer = self._caret_timer()
        if timer is None:
            return
        if self._caret is None or not self._blink_enabled:
            timer.stop()
        else:
            timer.start(CARET_BLINK_VISIBLE_MS)

    def _caret_timer(self) -> QTimer | None:
        """The single-shot caret-blink timer, or None when no
        ``QCoreApplication`` exists (headless: there is no animation at all)."""
        if self._destroyed:
            return None
        if self._blink_timer is None:
            if QCoreApplication.instance() is None:
                return None
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(self._on_blink)
            self._blink_timer = timer
        return self._blink_timer

    def set_caret_blink_enabled(self, enabled: bool) -> None:
        """Switch between a blinking and a steady caret."""
        if enabled != self._blink_enabled:
            self._blink_enabled = enabled
            self._restart_blink()

    def _on_blink(self) -> None:
        """One animation tick: flip the caret's opacity phase and re-arm."""
        if self._destroyed or self._caret is None:
            return
        self._blink_visible = not self._blink_visible
        if self._caret_page is not None and self._caret_page < len(self._placeholders):
            caret_surface = self._placeholders[self._caret_page]
            if caret_surface is not None:
                caret_surface.set_caret_blink(self._blink_visible)
        timer = self._blink_timer
        if timer is not None:
            timer.start(CARET_BLINK_VISIBLE_MS if self._blink_visible else CARET_BLINK_HIDDEN_MS)

    # remote presence
    def set_remote_carets(self, carets: Sequence[RemoteCaret]) -> None:
        """Replace the whole remote-presence set."""
        self._remote = tuple(carets)
        self._push_remote()

    def _push_remote(self) -> None:
        for surface in self._mounted.values():
            surface.set_remote_overlays(self._remote)

    # dirty helper
    def invalidate_pages(self, page_indexes: Sequence[int]) -> None:
        self._mark(page_indexes)

    # hit-testing
    def client_to_page(self, client_x: float, client_y: float) -> PagePoint | None:
        """Map a viewport point onto page-local document coordinates."""
        tree = self._tree
        geom = self._geometry
        if tree is None or not self._placeholders or not geom:
            return None
        sx, sy = self._host.client_to_scene(client_x, client_y)
        cols = max(1, self._layout_cols)
        idx = bisect.bisect_left(geom, sy, key=lambda g: g[1] + g[3])
        if idx >= len(geom):
            idx = len(geom) - 1
        row_idx = idx // cols
        start = max(0, (row_idx - 1) * cols)
        end = min(len(geom), (row_idx + 2) * cols)
        best_idx = start
        best_dist = math.inf
        best_pt = (0.0, 0.0)
        for i in range(start, end):
            left, top, width, height = geom[i]
            if left <= sx <= left + width and top <= sy <= top + height:
                return PagePoint(
                    page_index=i,
                    x=sx - left,
                    y=sy - top,
                    inside=True,
                )
            cx = min(left + width, max(left, sx))
            cy = min(top + height, max(top, sy))
            dx = sx - cx
            dy = sy - cy
            dist = dx * dx + dy * dy
            if dist < best_dist:
                best_dist = dist
                best_idx = i
                best_pt = (cx - left, cy - top)
        return PagePoint(
            page_index=best_idx,
            x=best_pt[0],
            y=best_pt[1],
            inside=False,
        )

    def decoration_at(self, client_x: float, client_y: float) -> int | None:
        """The topmost INTERACTIVE decoration's source-spec index, or None.

        each is walked BACKWARD; badges/boxes sit over text, underlines and
        highlights under it.
        """
        point = self.client_to_page(client_x, client_y)
        if point is None:
            return None

        def in_box(rect: Rect) -> bool:
            return (
                rect.page_index == point.page_index
                and point.x >= rect.x
                and point.x <= rect.x + rect.width
                and point.y >= rect.y
                and point.y <= rect.y + rect.height
            )

        for badge in reversed(self._decorations.badges):
            if not badge.interactive or badge.page_index != point.page_index:
                continue
            if badge.label:
                # Approximate the pill's width from the label so hit-testing
                # needs no measure.
                width = max(BADGE_HEIGHT, len(badge.label) * 7 + 8)
                if (
                    badge.x <= point.x <= badge.x + width
                    and badge.y - BADGE_HEIGHT - 1 <= point.y <= badge.y - 1
                ):
                    return badge.spec_index
            else:
                dx, dy = point.x - badge.x, point.y - badge.y
                reach = BADGE_DOT_RADIUS + 2
                if dx * dx + dy * dy <= reach * reach:
                    return badge.spec_index
        for boxes in (self._decorations.boxes, self._decorations.underlines):
            for deco in reversed(boxes):
                if deco.interactive and in_box(deco):
                    return deco.spec_index
        for deco in reversed(self._decorations.highlights):
            if deco.interactive and in_box(deco):
                return deco.spec_index
        return None

    def review_pin_at(self, client_x: float, client_y: float) -> str | None:
        """The comment thread whose margin pin is at a client point, or None.

        painted disc's centre (``pin.y + PIN_OFFSET_PX``).
        """
        point = self.client_to_page(client_x, client_y)
        if point is None:
            return None
        best_id: str | None = None
        best_d2 = math.inf
        for pin in self._review.pins:
            if pin.page_index != point.page_index:
                continue
            dx = point.x - pin.x
            dy = point.y - (pin.y + PIN_OFFSET_PX)
            d2 = dx * dx + dy * dy
            if d2 <= PIN_RADIUS_PX * PIN_RADIUS_PX * 4 and d2 < best_d2:
                best_id, best_d2 = pin.thread_id, d2
        return best_id

    def get_page_surface(self, page_index: int) -> PageSurface | None:
        """The page box."""
        if 0 <= page_index < len(self._placeholders):
            return self._placeholders[page_index]
        return None

    def ensure_surface(self, page_index: int) -> PageSurface | None:
        """Materialize the page item on demand without mounting it.

        Overlays that need a concrete host page for an OFF-SCREEN page (the
        object frame attaching to a selection that jumped below the viewport)
        call this; the item stays invisible until :meth:`_mount` paints it.
        """
        if not (0 <= page_index < len(self._placeholders)):
            return None
        surface = self._placeholders[page_index]
        if surface is None:
            surface = self._host.make_surface(page_index, self._chrome)
            self._placeholders[page_index] = surface
            if page_index < len(self._geometry):
                surface.set_geometry(*self._geometry[page_index])
        return surface

    def caret_to_container(self, caret: CaretRect) -> tuple[float, float] | None:
        """Container-relative caret position in display px."""
        if not (0 <= caret.page_index < len(self._geometry)):
            return None
        left, top, _width, _height = self._geometry[caret.page_index]
        return (
            (left + caret.x) * self._zoom,
            (top + caret.y) * self._zoom,
        )

    def ensure_visible(
        self, caret: CaretRect, align: Literal["nearest", "center"] = "nearest"
    ) -> None:
        """Scroll the container to reveal the caret."""
        if not (0 <= caret.page_index < len(self._geometry)):
            return
        _container_w, container_h = self._host.container_client_size()
        _scroll_x, scroll_y = self._host.scroll_offset()
        left, top, _width, _height = self._geometry[caret.page_index]
        caret_top = (top + caret.y) * self._zoom - scroll_y  # viewport-relative
        caret_height = caret.height * self._zoom
        caret_bottom = caret_top + caret_height
        if align == "center":
            self._host.scroll_by(0.0, caret_top + caret_height / 2 - container_h / 2)
            return
        margin = 32
        if caret_top < margin:
            self._host.scroll_by(0.0, caret_top - margin)
        elif caret_bottom > container_h - margin:
            self._host.scroll_by(0.0, caret_bottom - (container_h - margin))

    # zoom + presentation toggles
    @property
    def zoom_gesture_active(self) -> bool:
        """Whether a pinch/zoom gesture currently owns the view transform."""
        return self._zoom_gesture_active

    def begin_zoom_gesture(self) -> None:
        """Start a transform-only zoom gesture (pinch).

        Intermediate updates change only the view transform; layout geometry
        and page rasters stay untouched until :meth:`end_zoom_gesture` commits
        one crisp repaint at the final zoom.
        """
        if self._destroyed or self._zoom_gesture_active:
            return
        self._zoom_gesture_active = True
        self._zoom_gesture_commit = self._zoom

    def update_zoom_gesture(self, zoom: float) -> float:
        """Preview one gesture zoom step using the view transform only."""
        if self._destroyed:
            return self._zoom
        if not self._zoom_gesture_active:
            self.begin_zoom_gesture()
        clamped = clamp_zoom(zoom, self._zoom_min, self._zoom_max)
        if clamped != self._zoom:
            self._zoom = clamped
            self._host.apply_zoom(clamped)
        return clamped

    def cancel_zoom_gesture(self) -> None:
        """Abort a gesture and restore the committed zoom transform."""
        if not self._zoom_gesture_active:
            return
        self._zoom_gesture_active = False
        commit = self._zoom_gesture_commit
        if self._zoom != commit:
            self._zoom = commit
            self._host.apply_zoom(commit)

    def end_zoom_gesture(self) -> None:
        """Commit the gesture's final zoom with one crisp relayout/repaint."""
        if not self._zoom_gesture_active:
            return
        self._zoom_gesture_active = False
        if self._zoom == self._zoom_gesture_commit:
            return
        self._host.apply_zoom(self._zoom)
        self.refresh_layout()  # placeholder resize
        self.repaint_all_live()
        self._preview_pending = self._preview_quality < 1.0
        self._push_caret()
        self._push_remote()

    def _sync_device_pixel_ratio(self) -> bool:
        """Invalidate mounted rasters when the host DPR changed."""
        if self._destroyed:
            return False
        current = float(self._host.device_pixel_ratio())
        if abs(current - self._raster_dpr) < 1e-6:
            return False
        self._raster_dpr = current
        for index in tuple(self._mounted):
            self._dirty[index] = None
        self._preview_pending = self._preview_quality < 1.0
        return True

    def note_device_pixel_ratio_changed(self) -> bool:
        """Host signal entry point for QWindow/screen DPR changes."""
        changed = self._sync_device_pixel_ratio()
        if changed:
            self.schedule()
        return changed

    def set_zoom(self, zoom: float) -> None:
        """Presentational zoom, clamped to ``[zoom_min, zoom_max]``.

        During an active zoom/pinch gesture this stays a view-transform-only
        preview. Outside a gesture it commits synchronously, redraws live
        canvases, repositions the caret and peers' overlays - the layout tree
        is untouched.
        """
        if self._zoom_gesture_active:
            self.update_zoom_gesture(zoom)
            return
        clamped = clamp_zoom(zoom, self._zoom_min, self._zoom_max)
        if clamped == self._zoom:
            return
        self._zoom = clamped
        self._host.apply_zoom(clamped)
        self.refresh_layout()  # placeholder resize
        self.repaint_all_live()
        self._preview_pending = self._preview_quality < 1.0
        self._push_caret()
        self._push_remote()  # peers' carets follow the new zoom

    def set_show_grid(self, show: bool) -> None:
        if show == self._show_grid:
            return
        self._show_grid = show
        self.repaint_all_live()

    def set_theme(self, theme: ResolvedTheme) -> None:
        if self._destroyed or theme is self._theme:
            return
        self._theme = theme
        self.repaint_all_live()

    def get_show_grid(self) -> bool:
        return self._show_grid

    def set_snap_to_grid(self, snap: bool) -> None:
        self._snap = snap

    def get_snap_to_grid(self) -> bool:
        return self._snap

    def set_grid_spacing(self, px: float) -> None:
        nxt = max(1.0, float(math.floor(px + 0.5)))  # round half up
        if nxt == self._grid_spacing:
            return
        self._grid_spacing = nxt
        if self._show_grid:
            self.repaint_all_live()

    def get_grid_spacing(self) -> float:
        return self._grid_spacing

    def set_show_formatting_marks(self, show: bool) -> None:
        if show == self._show_marks:
            return
        self._show_marks = show
        self.repaint_all_live()

    def get_show_formatting_marks(self) -> bool:
        return self._show_marks

    def get_zoom(self) -> float:
        return self._zoom

    def get_page_layout_mode(self) -> Literal["single", "multiple"]:
        return self._page_layout_mode

    def set_page_layout_mode(self, mode: Literal["single", "multiple"]) -> None:
        if mode == self._page_layout_mode:
            return
        self._page_layout_mode = mode
        self.refresh_layout()

    def destroy(self) -> None:
        self._destroyed = True
        for timer in (self._flush_timer, self._blink_timer):
            if timer is not None:
                timer.stop()
                timer.deleteLater()
        self._flush_timer = None
        self._blink_timer = None
        self._tree = None
        self._mount_refresh_suspended = False
        self._zoom_gesture_active = False
        self._preview_pending = False
        self._rebuild_placeholders()  # unmount + drop every surface
        self._dirty.clear()
        self._prev_pages.clear()
        self._filled.clear()
        self._raster_lru.clear()
        self._detached_rasters.clear()


def create_paint_layer(host: PaintHost, opts: PaintLayerOptions | None = None) -> PaintLayer:
    """Build the paint layer.
    the caret/remote styles live in ``solidwriting.ui.scene.PageItem``'s ``paint``."""
    layer = PaintLayer(host, opts)
    layer.refresh_layout()
    layer.refresh_mounts()
    return layer


def _guide_pages(*guides: ColumnGuide | RowGuide | TableMoveHandle | None) -> list[int]:
    """``pagesOf(old) ∪ pagesOf(new)`` - a guide leaving its page repaints it."""
    return list(dict.fromkeys([guide.page_index for guide in guides if guide is not None]))
