# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Object selection frame: 8 resize handles + rotate + crop sessions."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from solidwriting.layout.geometry import Rect

__all__ = [
    "BoxPx",
    "ClientRect",
    "CORNER_HANDLES",
    "CropInsets",
    "FramePointerEvent",
    "HANDLES",
    "HandleAdaptation",
    "HandleSpec",
    "MIN_SIZE_PX",
    "ObjectFrame",
    "ObjectFrameDeps",
    "ObjectFrameView",
    "PageHost",
    "ROTATE_GAP_PX",
    "ROTATE_GLYPH",
    "ROTATE_SIZE_PX",
    "ResizeAnchor",
    "RotateKeyEvent",
    "adaptive_handles",
    "create_object_frame",
    "crop_insets_from_window",
    "flip_rotate_left",
    "full_source_rect",
    "is_empty_crop",
    "normalize_deg",
    "pointer_angle_deg",
    "rotation_from_drag",
    "snap_rotation",
    "window_rect_from_insets",
]


def _svg(body: str) -> str:
    return (
        '<svg viewBox="0 0 16 16" xmlns="http://www.w3.org/2000/svg" fill="none" '
        'stroke="currentColor" stroke-width="1.3" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    )


ROTATE_GLYPH: str = _svg(
    '<path d="M12.5 5.2A5 5 0 1 0 13.4 9"/><path d="M13.7 2.8 12.7 5.6l-2.9-.7"/>'
)


# ---------------------------------------------------------------------------


def _round_half_up(x: float) -> int:
    """Round to the nearest integer, with halves going up."""
    return math.floor(x + 0.5)


def normalize_deg(deg: float) -> float:
    return ((deg % 360) + 360) % 360


def snap_rotation(deg: float, snap: bool, step: float = 15) -> float:
    """Snap an angle to the nearest multiple of ``step`` when ``snap`` is set."""
    return _round_half_up(deg / step) * step if snap else deg


def pointer_angle_deg(cx: float, cy: float, px: float, py: float) -> float:
    return (math.atan2(py - cy, px - cx) * 180) / math.pi


def rotation_from_drag(
    start_rotation: float,
    start_pointer_deg: float,
    cur_pointer_deg: float,
    snap: bool,
) -> float:
    return normalize_deg(
        snap_rotation(start_rotation + (cur_pointer_deg - start_pointer_deg), snap)
    )


# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CropInsets:
    """Fractions trimmed from each edge of the source image (OOXML ``a:srcRect``)."""

    left: float
    top: float
    right: float
    bottom: float


_NO_CROP = CropInsets(left=0, top=0, right=0, bottom=0)


def full_source_rect(rect: Rect, crop: CropInsets) -> Rect:
    """Return the full source footprint so the current crop window maps onto ``rect``."""
    wx = max(0.01, 1 - crop.left - crop.right)
    wy = max(0.01, 1 - crop.top - crop.bottom)
    width = rect.width / wx
    height = rect.height / wy
    return Rect(
        page_index=rect.page_index,
        x=rect.x - crop.left * width,
        y=rect.y - crop.top * height,
        width=width,
        height=height,
    )


def window_rect_from_insets(full: Rect, crop: CropInsets) -> Rect:
    """Return the visible crop window in document pixels."""
    return Rect(
        page_index=full.page_index,
        x=full.x + crop.left * full.width,
        y=full.y + crop.top * full.height,
        width=max(1, (1 - crop.left - crop.right) * full.width),
        height=max(1, (1 - crop.top - crop.bottom) * full.height),
    )


def crop_insets_from_window(full: Rect, win: Rect) -> CropInsets:
    """Return the fraction trimmed from each edge, clamped below 1.0."""

    def clamp(v: float) -> float:
        return min(0.999, max(0, v))

    return CropInsets(
        left=clamp((win.x - full.x) / full.width),
        top=clamp((win.y - full.y) / full.height),
        right=clamp(1 - (win.x + win.width - full.x) / full.width),
        bottom=clamp(1 - (win.y + win.height - full.y) / full.height),
    )


def is_empty_crop(crop: CropInsets) -> bool:
    """True when every inset rounds to zero, so the crop field should be cleared."""
    return crop.left < 1e-3 and crop.top < 1e-3 and crop.right < 1e-3 and crop.bottom < 1e-3


# ---------------------------------------------------------------------------

ResizeAnchor = Literal["left", "center", "right"]


@dataclass(frozen=True, slots=True)
class HandleSpec:

    name: str
    #: Unit position of the handle on the box: 0 / 0.5 / 1 per axis.
    dx: float
    dy: float
    cursor: str


HANDLES: tuple[HandleSpec, ...] = (
    HandleSpec("nw", 0, 0, "nwse-resize"),
    HandleSpec("n", 0.5, 0, "ns-resize"),
    HandleSpec("ne", 1, 0, "nesw-resize"),
    HandleSpec("e", 1, 0.5, "ew-resize"),
    HandleSpec("se", 1, 1, "nwse-resize"),
    HandleSpec("s", 0.5, 1, "ns-resize"),
    HandleSpec("sw", 0, 1, "nesw-resize"),
    HandleSpec("w", 0, 0.5, "ew-resize"),
)

MIN_SIZE_PX = 16

CORNER_HANDLES = frozenset({"nw", "ne", "se", "sw"})

MIDPOINT_MIN_PX = 24

CORNER_OUTSET_AT_PX = MIN_SIZE_PX

CORNER_OUTSET_PX = 6


@dataclass(frozen=True, slots=True)
class HandleAdaptation:

    visible: frozenset[str]
    #: Px each corner handle is pushed diagonally OUTWARD (0 when roomy).
    corner_outset: float


def adaptive_handles(box_w_px: float, box_h_px: float) -> HandleAdaptation:
    """
    Return which handles a box of this on-screen size shows.

    Also reports how far the corners move out. Edge midpoints drop per axis
    (north/south when narrow, east/west when short)."""
    visible: set[str] = set()
    for h in HANDLES:
        if h.name in CORNER_HANDLES:
            visible.add(h.name)
            continue
        too_tight = box_w_px < MIDPOINT_MIN_PX if h.dx == 0.5 else box_h_px < MIDPOINT_MIN_PX
        if not too_tight:
            visible.add(h.name)
    corner_outset = (
        CORNER_OUTSET_PX if min(box_w_px, box_h_px) <= CORNER_OUTSET_AT_PX else 0
    )
    return HandleAdaptation(visible=frozenset(visible), corner_outset=corner_outset)


# ---------------------------------------------------------------------------

ROTATE_SIZE_PX = 18
ROTATE_GAP_PX = 8


def flip_rotate_left(
    frame_right_px: float,
    page_width_px: float,
    reserve_px: float = ROTATE_GAP_PX + ROTATE_SIZE_PX + 2,
) -> bool:
    """
    Return True when the rotate handle must move to the left edge.

    That happens when the right-side handle would spill past the page's right
    edge."""
    return frame_right_px + reserve_px > page_width_px


# ---------------------------------------------------------------------------
# Seam types the Qt host implements.


class PageHost(Protocol):

    @property
    def client_width(self) -> float:
        ...

    @property
    def background_color(self) -> str:
        ...


@dataclass(frozen=True, slots=True)
class BoxPx:

    left: float
    top: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class ClientRect:

    left: float
    top: float
    width: float
    height: float


class ObjectFrameView(Protocol):

    # mounting
    def mount_frame(self, host: PageHost) -> None:
        ...

    def mount_ghost(self, host: PageHost) -> None:
        ...

    def mount_size_ghost(self, host: PageHost) -> None:
        ...

    def mount_badge(self) -> None:
        ...

    def mount_crop(self, host: PageHost) -> None:
        ...

    # ---- the selection frame ---------------------------------------------
    def frame_box(self, box: BoxPx) -> None:
        ...

    def frame_visible(self, visible: bool) -> None:
        ...

    def frame_transform(self, deg: float | None) -> None:
        ...

    def frame_accessible_name(self, name: str | None) -> None:
        ...

    def frame_client_rect(self) -> ClientRect:
        ...

    def handle_style(self, index: int, visible: bool, corner_outset: float) -> None:
        ...

    def rotate_visible(self, visible: bool) -> None:
        ...

    def rotate_handle_left(self, flipped: bool) -> None:
        """Pin the handle just beyond the frame's far edge when ``flipped``."""
        ...

    def rotate_cursor(self, cursor: str) -> None:
        ...

    # ---- angle badge -------------------------------------------------------
    def badge_anchor(self, x: float, y: float) -> None:
        ...

    def badge_paint(self, text: str, snapped: bool) -> None:
        """Paint the snapped ink, or the accent colour otherwise."""
        ...

    def badge_visible(self, visible: bool) -> None:
        ...

    # ---- resize ghost + silhouette ----------------------------------------
    def ghost_arm(self, src: str, backdrop: str) -> None:
        ...

    def ghost_box(
        self, box: BoxPx, bg_pos_x: float, bg_pos_y: float, size_w: float, size_h: float
    ) -> None:
        ...

    def ghost_move_cross_page(
        self,
        source_host: PageHost,
        target_host: PageHost,
        source_box: BoxPx,
        target_box: BoxPx,
        src: str,
        source_backdrop: str,
        target_backdrop: str,
    ) -> None:
        """Paint a source-page mask and image-only preview on the target page."""
        ...

    def ghost_hide(self) -> None:
        ...

    def size_ghost_box(self, box: BoxPx) -> None:
        ...

    def size_ghost_visible(self, visible: bool) -> None:
        ...

    # ---- crop overlay ------------------------------------------------------
    def crop_backgrounds(self, src: str | None) -> None:
        ...

    def crop_visible(self, visible: bool) -> None:
        ...

    def crop_paint(self, full: BoxPx, win: BoxPx, win_bg_pos: tuple[float, float]) -> None:
        """
        Show the crop window with ``win_bg_pos`` as its background position;
        background sizes derive from ``full``."""
        ...

    # ---- pointer capture (never raises) -----------------------------------
    def capture_pointer(self, target: str, pointer_id: int) -> None:
        ...

    def release_pointer(self, target: str, pointer_id: int) -> None:
        """
        - swallowing "pointer already released" is part of the contract."""
        ...

    def dispose(self) -> None:
        ...


@dataclass(slots=True)
class FramePointerEvent:

    client_x: float
    client_y: float
    shift_key: bool = False
    pointer_id: int = 0
    handle: str | None = None
    prevented_default: bool = False
    stopped: bool = False

    def prevent_default(self) -> None:
        self.prevented_default = True

    def stop_propagation(self) -> None:
        self.stopped = True


@dataclass(slots=True)
class RotateKeyEvent:

    key: str
    prevented_default: bool = False
    stopped: bool = False

    def prevent_default(self) -> None:
        self.prevented_default = True

    def stop_propagation(self) -> None:
        self.stopped = True


@dataclass(frozen=True, slots=True)
class ObjectFrameDeps:
    """
    Dependencies for the object frame.

    Page access, zoom, the commit callbacks, and the frame-scheduling pair the
    factory closes over."""

    get_page_element: Callable[[int], PageHost | None]
    get_zoom: Callable[[], float]
    on_resize_commit: Callable[[float, float], None]
    on_rotate_commit: Callable[[float], None]
    on_crop_preview: Callable[[CropInsets], None]
    schedule_frame: Callable[[Callable[[], None]], object]
    cancel_frame: Callable[[object], None]
    on_resize_commit_offset: Callable[[float, float, float, float], None] | None = None


# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Current:

    rect: Rect
    max_width: float
    anchor: ResizeAnchor
    rotation: float


@dataclass(frozen=True, slots=True)
class _ResizeDrag:

    spec: HandleSpec
    start_x: float
    start_y: float
    start_w: float
    start_h: float
    anchor: ResizeAnchor
    start_rect: Rect


@dataclass(frozen=True, slots=True)
class _MoveDrag:

    start_rect: Rect
    source_host: PageHost | None


@dataclass(frozen=True, slots=True)
class _RotateDrag:
    """Angle and rotation captured when a rotate drag starts."""

    center_x: float
    center_y: float
    start_pointer_deg: float
    start_rotation: float


@dataclass(slots=True)
class _CropSession:

    rect: Rect
    src: str
    original_crop: CropInsets
    live_crop: CropInsets


@dataclass(frozen=True, slots=True)
class _CropDrag:
    """
    the window at drag start (both doc px, zoom read per move)."""

    spec: HandleSpec
    start_x: float
    start_y: float
    full: Rect
    start_win: Rect


class ObjectFrame:
    """The resize, rotate and crop frame around a selected object.

    The frame wires its own pointer and key closures so the host can attach
    and detach it; the node surface lives behind ``ObjectFrameView``."""

    def __init__(self, deps: ObjectFrameDeps, view: ObjectFrameView) -> None:
        self._deps = deps
        self._view = view
        # current / drag.
        self._current: _Current | None = None
        self._drag: _ResizeDrag | None = None
        self._ghost_src: str | None = None
        # dragEl / dragPointerId ("handle:<name>" target).
        self._drag_el: str | None = None
        self._drag_pointer_id = 0
        # movePending / moveRaf (preview coalescing).
        self._move_pending: tuple[float, float] | None = None
        self._move_raf: object | None = None
        # Object MOVE preview (overlay-only, mirrors the resize preview above).
        # Kept separate from the resize _move_pending/_move_raf pair so the two
        # drags can never clobber each other's coalescing state.
        self._move_drag: _MoveDrag | None = None
        self._move_prev_pending: Rect | None = None
        self._move_prev_raf: object | None = None
        self._frame_host: PageHost | None = None
        self._ghost_host: PageHost | None = None
        self._size_ghost_host: PageHost | None = None
        self._badge_mounted = False
        self._crop_host: PageHost | None = None
        # Rotation drag state: the active drag, the element that owns it and
        # the pointer id.
        self._rot_drag: _RotateDrag | None = None
        self._rot_drag_el: str | None = None
        self._rot_pointer_id = 0
        # Crop state: the session, the active drag and its coalesced repaint.
        self._crop_session: _CropSession | None = None
        self._crop_drag: _CropDrag | None = None
        self._crop_drag_el: str | None = None
        self._crop_pointer_id = 0
        self._crop_move_raf: object | None = None
        self._crop_move_pending = False

    # resize preview

    def _flush_move(self) -> None:
        self._move_raf = None
        pending = self._move_pending
        if pending is not None and self._drag is not None:
            self._paint_preview(pending[0], pending[1])
        self._move_pending = None

    def _cancel_pending_move(self) -> None:
        if self._move_raf is not None:
            self._deps.cancel_frame(self._move_raf)
        self._move_raf = None
        self._move_pending = None

    def _paint_preview(self, w: float, h: float) -> None:
        """Paint the frame boxes at the anchored position during a resize drag."""
        drag = self._drag
        if drag is None:
            return
        r = drag.start_rect
        z = self._deps.get_zoom()
        # Hold the same horizontal edge the committed layout will.
        if drag.anchor == "center":
            x = r.x + (r.width - w) / 2
        elif drag.anchor == "right":
            x = r.x + (r.width - w)
        else:
            x = r.x
        cover_left = min(r.x, x)
        cover_w = (max(r.x + r.width, x + w) - cover_left) * z
        cover_h = max(r.height, h) * z
        self._view.ghost_box(
            BoxPx(left=cover_left * z, top=r.y * z, width=cover_w, height=cover_h),
            (x - cover_left) * z,
            0.0,  # a resize keeps the top edge: the cover starts AT the object
            w * z,
            h * z,
        )
        self._view.frame_box(
            BoxPx(left=x * z - 2, top=r.y * z - 2, width=w * z + 4, height=h * z + 4)
        )

    def _hide_ghost(self) -> None:
        """Retire both drag overlays: the live preview and the pinned silhouette."""
        self._view.ghost_hide()
        self._view.size_ghost_visible(False)

    def _end_drag(self) -> None:
        if self._drag_el is None:
            return
        self._view.release_pointer(self._drag_el, self._drag_pointer_id)
        self._drag_el = None

    def on_handle_down(self, ev: FramePointerEvent) -> None:
        current = self._current
        if current is None:
            return
        spec = next((h for h in HANDLES if h.name == ev.handle), None)
        if spec is None:
            return
        ev.prevent_default()
        ev.stop_propagation()
        self._drag = _ResizeDrag(
            spec=spec,
            start_x=ev.client_x,
            start_y=ev.client_y,
            start_w=current.rect.width,
            start_h=current.rect.height,
            anchor=current.anchor,
            start_rect=current.rect,
        )
        # Arm the ghost with the bitmap + a page-colored backdrop.
        host = self._frame_host
        if self._ghost_src is not None and host is not None:
            if self._ghost_host is not host:
                self._view.mount_ghost(host)
                self._ghost_host = host
            page_bg = host.background_color
            backdrop = page_bg if page_bg and page_bg != "rgba(0, 0, 0, 0)" else "#fff"
            self._view.ghost_arm(self._ghost_src, backdrop)
        # Pin the original-size silhouette to the starting footprint.
        if host is not None:
            if self._size_ghost_host is not host:
                self._view.mount_size_ghost(host)
                self._size_ghost_host = host
            z = self._deps.get_zoom()
            r = self._drag.start_rect
            self._view.size_ghost_box(
                BoxPx(left=r.x * z, top=r.y * z, width=r.width * z, height=r.height * z)
            )
            self._view.size_ghost_visible(True)
        self._drag_el = f"handle:{spec.name}"
        self._drag_pointer_id = ev.pointer_id
        self._view.capture_pointer(self._drag_el, ev.pointer_id)

    def _size_from_drag(self, ev: FramePointerEvent) -> tuple[float, float]:
        """Return the dragged size in document pixels; corners preserve the aspect ratio."""
        drag = self._drag
        current = self._current
        assert drag is not None and current is not None  # ``drag!`` / ``current!``
        # Horizontal handles pull away from the opposite edge; middles are fixed.
        sx = -1 if drag.spec.dx == 0 else (1 if drag.spec.dx == 1 else 0)
        sy = -1 if drag.spec.dy == 0 else (1 if drag.spec.dy == 1 else 0)
        # Screen px → document px (÷ zoom) before applying.
        z = self._deps.get_zoom()
        w = drag.start_w + (sx * (ev.client_x - drag.start_x)) / z
        h = drag.start_h + (sy * (ev.client_y - drag.start_y)) / z
        corner = sx != 0 and sy != 0
        if corner:
            # OOXML behavior: corner handles preserve aspect ratio.
            ratio = drag.start_w / max(1, drag.start_h)
            by_w = abs(w - drag.start_w) >= abs(h - drag.start_h) * ratio
            if by_w:
                h = w / ratio
            else:
                w = h * ratio
        if sx == 0:
            w = drag.start_w
        if sy == 0:
            h = drag.start_h
        w = min(current.max_width, max(MIN_SIZE_PX, w))
        if corner:
            h = (w / max(1, drag.start_w)) * drag.start_h  # re-clamp keeps ratio
        h = max(MIN_SIZE_PX, h)
        return (_round_half_up(w), _round_half_up(h))

    def on_handle_move(self, ev: FramePointerEvent) -> None:
        """
        Coalesce resize previews to one paint per animation frame."""
        if self._drag is None:
            return
        self._move_pending = self._size_from_drag(ev)
        if self._move_raf is None:
            self._move_raf = self._deps.schedule_frame(self._flush_move)

    def on_handle_up(self, ev: FramePointerEvent) -> None:
        """
        the FINAL size; any queued preview is dropped first."""
        drag = self._drag
        if drag is None:
            return
        w, h = self._size_from_drag(ev)
        dx = (drag.start_w - w) if drag.spec.dx == 0 else 0.0
        dy = (drag.start_h - h) if drag.spec.dy == 0 else 0.0
        self._cancel_pending_move()
        self._drag = None
        self._end_drag()
        self._hide_ghost()
        if self._deps.on_resize_commit_offset is not None:
            self._deps.on_resize_commit_offset(w, h, dx, dy)
        else:
            self._deps.on_resize_commit(w, h)

    # ---- object move preview (overlay-only; no model mutation) --------------
    # A drag of an anchored image/shape would dispatch a transient move on
    # EVERY mousemove, each one re-running the layout seam + a full page raster
    # (~60ms). The pointer outran the model and the object smeared/doubled.
    # Instead the drag now paints a ghost + frame box in the overlay (exactly
    # like the resize preview above) and the model changes ONLY on release.

    def begin_move(self, rect: Rect) -> None:
        """Arm the move ghost at ``rect`` (the object's current page rect)."""
        self._move_drag = _MoveDrag(start_rect=rect, source_host=self._frame_host)
        # Arm the ghost with the bitmap + a page-colored backdrop (mirrors
        # on_handle_down ); no pointer capture here - the drag is
        # driven by the selection controller's mousemove, not a frame handle.
        host = self._frame_host
        if self._ghost_src is not None and host is not None:
            if self._ghost_host is not host:
                self._view.mount_ghost(host)
                self._ghost_host = host
            page_bg = host.background_color
            backdrop = page_bg if page_bg and page_bg != "rgba(0, 0, 0, 0)" else "#fff"
            self._view.ghost_arm(self._ghost_src, backdrop)
        # Pin the original-size silhouette to the starting footprint.
        if host is not None:
            if self._size_ghost_host is not host:
                self._view.mount_size_ghost(host)
                self._size_ghost_host = host
            z = self._deps.get_zoom()
            self._view.size_ghost_box(
                BoxPx(
                    left=rect.x * z,
                    top=rect.y * z,
                    width=rect.width * z,
                    height=rect.height * z,
                )
            )
            self._view.size_ghost_visible(True)

    def move_preview(self, target: Rect) -> None:
        """Queue a coalesced overlay paint of the object at ``target``."""
        self._move_prev_pending = target
        if self._move_prev_raf is None:
            self._move_prev_raf = self._deps.schedule_frame(self._flush_move_preview)

    def _flush_move_preview(self) -> None:
        self._move_prev_raf = None
        pending = self._move_prev_pending
        drag = self._move_drag
        self._move_prev_pending = None
        if pending is None or drag is None:
            return
        start = drag.start_rect
        z = self._deps.get_zoom()
        if pending.page_index != start.page_index:
            source_host = drag.source_host
            target_host = self._deps.get_page_element(pending.page_index)
            if source_host is not None and target_host is not None and self._ghost_src:
                source_bg = source_host.background_color
                target_bg = target_host.background_color
                self._view.ghost_move_cross_page(
                    source_host,
                    target_host,
                    BoxPx(
                        left=start.x * z,
                        top=start.y * z,
                        width=start.width * z,
                        height=start.height * z,
                    ),
                    BoxPx(
                        left=pending.x * z,
                        top=pending.y * z,
                        width=pending.width * z,
                        height=pending.height * z,
                    ),
                    self._ghost_src,
                    source_bg if source_bg and source_bg != "rgba(0, 0, 0, 0)" else "#fff",
                    target_bg if target_bg and target_bg != "rgba(0, 0, 0, 0)" else "#fff",
                )
            if target_host is not None:
                self._view.mount_frame(target_host)
                self._frame_host = target_host
            self._view.frame_box(
                BoxPx(
                    left=pending.x * z - 2,
                    top=pending.y * z - 2,
                    width=pending.width * z + 4,
                    height=pending.height * z + 4,
                )
            )
            return

        # A move back onto its source page resumes the single-page composite
        # preview and returns the selection chrome to its original page.
        source_host = drag.source_host
        if source_host is not None and self._frame_host is not source_host:
            self._view.mount_frame(source_host)
            self._frame_host = source_host
        # Paint the bitmap ghost only for image objects that carry a ghost_src.
        # Shapes, charts, and diagrams have no bitmap src, so showing _GhostItem
        # would paint an opaque page-coloured rectangle over them during drag.
        if self._ghost_src is not None:
            self._view.ghost_box(
                BoxPx(
                    left=pending.x * z,
                    top=pending.y * z,
                    width=pending.width * z,
                    height=pending.height * z,
                ),
                0.0,
                0.0,
                pending.width * z,
                pending.height * z,
            )
        self._view.frame_box(
            BoxPx(
                left=pending.x * z - 2,
                top=pending.y * z - 2,
                width=pending.width * z + 4,
                height=pending.height * z + 4,
            )
        )

    def end_move(self) -> None:
        """Retire the move overlay: drop any queued paint, hide the ghost."""
        if self._move_prev_raf is not None:
            self._deps.cancel_frame(self._move_prev_raf)
        self._move_prev_raf = None
        self._move_prev_pending = None
        self._move_drag = None
        self._hide_ghost()

    # rotate handle

    def _apply_rotate_preview(self, deg: float) -> None:
        self._view.frame_transform(deg)
        self._paint_badge(deg)

    def _end_rotate_drag(self) -> None:
        if self._rot_drag_el is None:
            return
        self._view.release_pointer(self._rot_drag_el, self._rot_pointer_id)
        self._view.rotate_cursor("grab")
        self._rot_drag_el = None
        self._view.badge_visible(False)  # drag over - retire the angle readout
        # Key handling is the host's contract.

    def _cancel_rotate_drag(self) -> None:
        """
        Cancel the preview; the object keeps its prior rotation."""
        if self._rot_drag is None:
            return
        self._rot_drag = None
        self._end_rotate_drag()
        self._view.frame_transform(None)

    def _deg_from_event(self, ev: FramePointerEvent) -> float:
        drag = self._rot_drag
        assert drag is not None  # ``rotDrag!``
        cur = pointer_angle_deg(drag.center_x, drag.center_y, ev.client_x, ev.client_y)
        return rotation_from_drag(drag.start_rotation, drag.start_pointer_deg, cur, ev.shift_key)

    def on_rotate_move(self, ev: FramePointerEvent) -> None:
        if self._rot_drag is None:
            return
        self._apply_rotate_preview(self._deg_from_event(ev))

    def on_rotate_up(self, ev: FramePointerEvent) -> None:
        if self._rot_drag is None:
            return
        deg = self._deg_from_event(ev)
        self._rot_drag = None
        self._end_rotate_drag()
        self._view.frame_transform(None)  # the relayout repaints the object rotated
        self._deps.on_rotate_commit(deg)

    def on_rotate_cancel(self) -> None:
        self._cancel_rotate_drag()

    def on_rotate_key(self, ev: RotateKeyEvent) -> None:
        """Cancel an in-flight rotate drag on Escape."""
        if ev.key == "Escape" and self._rot_drag is not None:
            ev.prevent_default()
            ev.stop_propagation()
            self._cancel_rotate_drag()

    def _paint_badge(self, deg: float) -> None:
        """Paint the rotation badge, marking angles on the 15-degree grid."""
        d = _round_half_up(normalize_deg(deg))
        self._view.badge_paint(f"{d}\N{DEGREE SIGN}", d % 15 == 0)

    def on_rotate_handle_down(self, ev: FramePointerEvent) -> None:
        current = self._current
        if current is None:
            return
        ev.prevent_default()
        ev.stop_propagation()
        box = self._view.frame_client_rect()  # pre-transform: object center
        center_x = box.left + box.width / 2
        center_y = box.top + box.height / 2
        self._rot_drag = _RotateDrag(
            center_x=center_x,
            center_y=center_y,
            start_pointer_deg=pointer_angle_deg(center_x, center_y, ev.client_x, ev.client_y),
            start_rotation=current.rotation,
        )
        # Anchor the badge just above the (fixed) object box.
        self._view.badge_anchor(center_x, box.top - 8)
        if not self._badge_mounted:
            self._view.mount_badge()
            self._badge_mounted = True
        self._paint_badge(current.rotation)
        self._view.badge_visible(True)
        self._view.rotate_cursor("grabbing")
        self._rot_drag_el = "rotate"
        self._rot_pointer_id = ev.pointer_id
        self._view.capture_pointer("rotate", ev.pointer_id)

    # crop mode

    @staticmethod
    def _box(r: Rect, z: float) -> BoxPx:
        return BoxPx(left=r.x * z, top=r.y * z, width=r.width * z, height=r.height * z)

    def _paint_crop(self) -> None:
        session = self._crop_session
        if session is None:
            return
        z = self._deps.get_zoom()
        full = full_source_rect(session.rect, session.original_crop)
        win = window_rect_from_insets(full, session.live_crop)
        self._view.crop_paint(
            self._box(full, z),
            self._box(win, z),
            (-(win.x - full.x) * z, -(win.y - full.y) * z),
        )

    def _hide_crop_overlay(self) -> None:
        self._view.crop_visible(False)
        self._view.crop_backgrounds(None)

    def _show_crop_overlay(self, rect: Rect, src: str, crop: CropInsets) -> None:
        host = self._deps.get_page_element(rect.page_index)
        if host is None:
            return
        self._view.frame_visible(False)  # crop mode supersedes the resize frame
        self._hide_ghost()
        self._crop_session = _CropSession(
            rect=rect, src=src, original_crop=crop, live_crop=crop
        )
        self._view.crop_backgrounds(src)
        if self._crop_host is not host:
            self._view.mount_crop(host)
            self._crop_host = host
        self._view.crop_visible(True)
        self._paint_crop()

    def _win_from_crop_drag(self, ev: FramePointerEvent) -> Rect:
        """Return the crop window implied by a handle drag.

        The window never shrinks below 8 document pixels on either axis and
        never leaves the full source.
        """
        drag = self._crop_drag
        assert drag is not None  # the active crop drag
        z = self._deps.get_zoom()
        dx = (ev.client_x - drag.start_x) / z
        dy = (ev.client_y - drag.start_y) / z
        full = drag.full
        min_size = 8  # window never shrinks below 8 document px on either axis
        start = drag.start_win
        x, y, width, height = start.x, start.y, start.width, start.height
        if drag.spec.dx == 0:
            nx = min(start.x + start.width - min_size, max(full.x, start.x + dx))
            width = start.x + start.width - nx
            x = nx
        elif drag.spec.dx == 1:
            right = min(full.x + full.width, max(start.x + min_size, start.x + start.width + dx))
            width = right - start.x
        if drag.spec.dy == 0:
            ny = min(start.y + start.height - min_size, max(full.y, start.y + dy))
            height = start.y + start.height - ny
            y = ny
        elif drag.spec.dy == 1:
            bottom = min(full.y + full.height, max(start.y + min_size, start.y + start.height + dy))
            height = bottom - start.y
        return Rect(page_index=full.page_index, x=x, y=y, width=width, height=height)

    def _flush_crop_move(self) -> None:
        self._crop_move_raf = None
        if self._crop_move_pending:
            self._paint_crop()
        self._crop_move_pending = False

    def on_crop_handle_move(self, ev: FramePointerEvent) -> None:
        drag = self._crop_drag
        session = self._crop_session
        if drag is None or session is None:
            return
        session.live_crop = crop_insets_from_window(drag.full, self._win_from_crop_drag(ev))
        self._crop_move_pending = True
        if self._crop_move_raf is None:
            self._crop_move_raf = self._deps.schedule_frame(self._flush_crop_move)

    def _end_crop_drag(self) -> None:
        if self._crop_drag_el is None:
            return
        self._view.release_pointer(self._crop_drag_el, self._crop_pointer_id)
        self._crop_drag_el = None

    def on_crop_handle_up(self, ev: FramePointerEvent) -> None:
        """Settle the final crop window and write it as a live preview."""
        if self._crop_drag is None:
            return
        self.on_crop_handle_move(ev)  # settle on the final window
        if self._crop_move_raf is not None:
            self._deps.cancel_frame(self._crop_move_raf)
        self._crop_move_raf = None
        self._crop_move_pending = False
        self._crop_drag = None
        self._end_crop_drag()
        self._paint_crop()
        if self._crop_session is not None:
            self._deps.on_crop_preview(self._crop_session.live_crop)

    def on_crop_handle_down(self, ev: FramePointerEvent) -> None:
        session = self._crop_session
        if session is None:
            return
        spec = next((h for h in HANDLES if h.name == ev.handle), None)
        if spec is None:
            return
        ev.prevent_default()
        ev.stop_propagation()
        full = full_source_rect(session.rect, session.original_crop)
        self._crop_drag = _CropDrag(
            spec=spec,
            start_x=ev.client_x,
            start_y=ev.client_y,
            full=full,
            start_win=window_rect_from_insets(full, session.live_crop),
        )
        self._crop_drag_el = f"crop:{spec.name}"
        self._crop_pointer_id = ev.pointer_id
        self._view.capture_pointer(self._crop_drag_el, ev.pointer_id)

    # the ObjectFrame surface

    def show(
        self,
        rect: Rect,
        max_width: float,
        src: str | None = None,
        anchor: ResizeAnchor = "left",
        resizable: bool = True,
        rotatable: bool = False,
        rotation_deg: float = 0,
    ) -> None:
        host = self._deps.get_page_element(rect.page_index)
        if host is None:
            return
        self._current = _Current(
            rect=rect, max_width=max_width, anchor=anchor, rotation=rotation_deg
        )
        self._ghost_src = src
        # Handle set adapts to the on-screen size; non-resizable objects get a
        # plain box.
        z0 = self._deps.get_zoom()
        adapt = adaptive_handles(rect.width * z0, rect.height * z0)
        for i, h in enumerate(HANDLES):
            shown = resizable and h.name in adapt.visible
            outset = (
                adapt.corner_outset
                if shown and adapt.corner_outset > 0 and h.name in CORNER_HANDLES
                else 0
            )
            self._view.handle_style(i, shown, outset)
        # Only shapes + images get the rotate handle.
        self._view.rotate_visible(rotatable)
        # Clear any stale rotate-preview transform; a live drag keeps it.
        if self._rot_drag is None:
            self._view.frame_transform(None)
        if self._frame_host is not host:
            self._view.mount_frame(host)
            self._frame_host = host
            # Re-parenting implicitly released the pointer captures - re-acquire
            # them or the in-flight drag silently dies.
            if self._drag is not None and self._drag_el is not None:
                self._view.capture_pointer(self._drag_el, self._drag_pointer_id)
            if self._rot_drag is not None and self._rot_drag_el is not None:
                self._view.capture_pointer(self._rot_drag_el, self._rot_pointer_id)
        z = self._deps.get_zoom()
        self._view.frame_visible(True)
        self._view.frame_box(
            BoxPx(
                left=rect.x * z - 2,
                top=rect.y * z - 2,
                width=rect.width * z + 4,
                height=rect.height * z + 4,
            )
        )
        # Rotate-handle collision: flip LEFT against the right page margin
        # when the right-side handle would spill off the page.
        if rotatable and self._rot_drag is None:
            flip = flip_rotate_left(rect.x * z + rect.width * z, host.client_width)
            self._view.rotate_handle_left(flip)

    def hide(self) -> None:
        self._current = None
        self._ghost_src = None
        self._cancel_rotate_drag()  # drop any in-flight rotate + its preview
        self._view.frame_transform(None)
        self._view.frame_visible(False)
        self._view.frame_accessible_name(None)  # drop the stale accessible name
        self._hide_ghost()

    def set_accessible_name(self, name: str | None) -> None:
        self._view.frame_accessible_name(name or None)

    def begin_crop(self, rect: Rect, src: str, crop: CropInsets | None = None) -> None:
        self._show_crop_overlay(rect, src, _NO_CROP if crop is None else crop)

    def refresh_crop(self, rect: Rect) -> None:
        """Follow a relayout or zoom change; the live window is held in fractions."""
        session = self._crop_session
        if session is None:
            return
        # A relayout can move the image to another page; follow it.
        host = self._deps.get_page_element(rect.page_index)
        if host is not None and self._crop_host is not host:
            self._view.mount_crop(host)
            self._crop_host = host
        session.rect = rect
        self._paint_crop()

    def is_cropping(self) -> bool:
        return self._crop_session is not None

    def end_crop(self) -> CropInsets | None:
        """Finish cropping and return the committed insets, or ``None`` when nothing was cropped.
        """
        session = self._crop_session
        if self._crop_drag is not None:
            self._crop_drag = None
            self._end_crop_drag()
        if self._crop_move_raf is not None:
            self._deps.cancel_frame(self._crop_move_raf)
        self._crop_move_raf = None
        self._crop_move_pending = False
        self._hide_crop_overlay()
        self._crop_session = None
        if session is None:
            return None
        return None if is_empty_crop(session.live_crop) else session.live_crop

    def destroy(self) -> None:
        self._cancel_pending_move()  # drop any in-flight resize preview
        self._cancel_rotate_drag()  # release a rotate capture + its listener
        if self._crop_move_raf is not None:
            self._deps.cancel_frame(self._crop_move_raf)
        self._hide_ghost()
        self._view.dispose()


def create_object_frame(deps: ObjectFrameDeps, view: ObjectFrameView) -> ObjectFrame:
    """Return the handler object over an injected view.

    The host creates the widgets, attaches them to the pages and routes
    captured pointer events back into the ``on_*`` methods."""
    return ObjectFrame(deps, view)
