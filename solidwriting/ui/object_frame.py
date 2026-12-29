# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Qt view behind ``solidwriting.input.object_controller`` (the selection frame)."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Final

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsItem, QLabel

from solidwriting.input.object_controller import (
    HANDLES,
    ROTATE_GAP_PX,
    ROTATE_GLYPH,
    ROTATE_SIZE_PX,
    BoxPx,
    ClientRect,
    ObjectFrameView,
    PageHost,
)
from solidwriting.layout.geometry import Rect
from solidwriting.ui.image_registry import resolve_image
from solidwriting.ui.scene import PaintView

__all__ = ["CoSelectOverlay", "PageHostAdapter", "QtObjectFrameView", "qt_cursor"]

FRAME_BLUE: Final = "#1a73e8"
FRAME_BORDER_PX: Final = 2.0
HANDLE_FILL: Final = "#ffffff"
BADGE_BASE: Final = "#1a73e8"
BADGE_SNAP: Final = "#137333"
SIZE_GHOST_STROKE: Final = "#5f6368"
COSELECT_BLUE: Final = "#1a73e8"

HANDLE_DIAMETER_PX: Final = 8.0
HANDLE_BORDER_PX: Final = 1.5
#: Half the STROKE radius - the pen is centred on the path, so a 1.5px band
#: drawn at 4.75 covers 4..5.5px: the white disc at 4 and the blue ring out to
HANDLE_STROKE_RADIUS_PX: Final = HANDLE_DIAMETER_PX / 2 + HANDLE_BORDER_PX / 2
#: by 8px on TOUCH only; a fine pointer hits the box itself.
HANDLE_HIT_RADIUS_PX: Final = HANDLE_DIAMETER_PX / 2 + HANDLE_BORDER_PX
TOUCH_HANDLE_HIT_RADIUS_PX: Final = 22.0
ROTATE_STROKE_RADIUS_PX: Final = ROTATE_SIZE_PX / 2 - HANDLE_BORDER_PX / 2
ROTATE_HIT_RADIUS_PX: Final = ROTATE_SIZE_PX / 2
TOUCH_ROTATE_HIT_RADIUS_PX: Final = 22.0
ROTATE_GLYPH_PX: Final = 12.0
BADGE_FONT_PX: Final = 11

_CURSORS: Final[dict[str, Qt.CursorShape]] = {
    "nwse-resize": Qt.CursorShape.SizeFDiagCursor,
    "nesw-resize": Qt.CursorShape.SizeBDiagCursor,
    "ns-resize": Qt.CursorShape.SizeVerCursor,
    "ew-resize": Qt.CursorShape.SizeHorCursor,
    "grab": Qt.CursorShape.OpenHandCursor,
    "grabbing": Qt.CursorShape.ClosedHandCursor,
}


def qt_cursor(name: str) -> Qt.CursorShape:
    """A cursor name → Qt's cursor shape."""
    return _CURSORS.get(name, Qt.CursorShape.ArrowCursor)


def _zoom_out(zoom: float) -> float:
    """Guard the ``/ zoom`` conversions against a degenerate transform."""
    return max(zoom, 1e-6)


_glyph_renderer: QSvgRenderer | None = None


def _rotate_renderer() -> QSvgRenderer | None:
    """The ``ICONS.rotate`` arc-arrow, parsed once (None when QtSvg rejects it).
writes the SVG inline into the button and colours it with the handle's
    ``color:#1a73e8``; ``currentColor`` has no cascade here, so the stroke is
    bound to the literal instead."""
    global _glyph_renderer
    if _glyph_renderer is None:
        svg = ROTATE_GLYPH.replace('stroke="currentColor"', f'stroke="{FRAME_BLUE}"')
        _glyph_renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    renderer = _glyph_renderer
    return renderer if renderer is not None and renderer.isValid() else None


class PageHostAdapter:
    """The page element ``deps.get_page_element`` returns.

    Supplies the computed background the resize ghost blends with and carries
    the :class:`solidwriting.ui.scene.PageItem` the overlay items parent to,
    which is the Qt owner of the page widgets."""

    __slots__ = ("_view", "page_item")

    def __init__(self, view: PaintView, page_item: object) -> None:
        from solidwriting.ui.scene import PageItem

        assert isinstance(page_item, PageItem)
        self._view = view
        self.page_item: PageItem = page_item

    @property
    def client_width(self) -> float:
        """The page box in display px (width px * zoom)."""
        width = self._view.layer.page_geometry(self.page_item.page_index)[2]
        return width * _zoom_out(self._view.zoom)

    @property
    def background_color(self) -> str:
        """The page background; ``PageItem`` fills #fff."""
        return "#ffffff"


def _page_item_of(host: PageHost) -> QGraphicsItem | None:
    """The :class:`PageItem` behind a :class:`PageHost` (None for a foreign host)."""
    item = getattr(host, "page_item", None)
    return item if isinstance(item, QGraphicsItem) else None


class _FrameItem(QGraphicsItem):
    """The object frame with its eight handles and the rotate handle.
    State is plain attributes; every setter that
    changes the box calls ``prepareGeometryChange`` first, which is what keeps
    the scene's index honest across a zoom - the box itself is stored in
    document px, so a zoom only re-strokes the paint."""

    def __init__(self, zoom: Callable[[], float]) -> None:
        super().__init__()
        self._zoom = zoom
        self._box = QRectF()
        self._has_box = False
        self._handles = [False] * len(HANDLES)
        self._corner_outset = 0.0
        self._rotate = False
        self._rotate_left = False
        self._editing = False
        self._name: str | None = None
        self.setZValue(2.0)  # above the page box and the previews
        self.setVisible(False)

    # --- state -----------------------------------------------------------------
    @property
    def has_box(self) -> bool:
        """True once ``frame_box`` has pinned a box."""
        return self._has_box

    @property
    def box(self) -> QRectF:
        """The border box in page-local DOCUMENT px (``QRectF()`` before show)."""
        return QRectF(self._box)

    @property
    def accessible_name(self) -> str | None:
        """The frame's accessible name, set and cleared by the controller."""
        return self._name

    def set_box(self, box: BoxPx) -> None:
        """Place the border box from canvas pixels, converted to document px."""
        z = _zoom_out(self._zoom())
        self.prepareGeometryChange()
        self._box = QRectF(box.left / z, box.top / z, box.width / z, box.height / z)
        self._has_box = True
        self.update()

    def set_handles(self, visible: Sequence[bool], corner_outset: float) -> None:
        """Show or hide the handles and offset the corners outward."""
        self.prepareGeometryChange()
        self._handles = list(visible)
        self._corner_outset = corner_outset
        self.update()

    def handle_shown(self, index: int) -> bool:
        return self._handles[index]

    def set_handle(self, index: int, visible: bool, corner_outset: float) -> None:
        """Show or hide one handle and set the shared corner offset."""
        handles = list(self._handles)
        handles[index] = visible
        self.set_handles(handles, corner_outset)

    def set_rotate(self, visible: bool) -> None:
        """Show or hide the rotate handle."""
        if visible == self._rotate:
            return
        self.prepareGeometryChange()
        self._rotate = visible
        self.update()

    @property
    def rotate_shown(self) -> bool:
        return self._rotate

    def set_rotate_left(self, flipped: bool) -> None:
        """Move the rotate handle to the left side when the box is flipped."""
        if flipped == self._rotate_left:
            return
        self.prepareGeometryChange()
        self._rotate_left = flipped
        self.update()

    def set_rotation(self, deg: float | None) -> None:
        """Rotate the frame about its centre; ``None`` clears the rotation."""
        self.prepareGeometryChange()
        if deg is None:
            self.setRotation(0.0)
        else:
            self.setTransformOriginPoint(self._box.center())
            self.setRotation(deg)
        self.update()

    def set_accessible_name(self, name: str | None) -> None:
        """Set or clear the frame's accessible name."""
        self._name = name

    def set_editing(self, editing: bool) -> None:
        """Toggle dashed text-box editing outline (suppresses resize handles)."""
        if self._editing == editing:
            return
        self.prepareGeometryChange()
        self._editing = editing
        self.update()

    # --- geometry ---------------------------------------------------------------
    def handle_center(self, index: int) -> QPointF:
        """Handle centre in page-local document px."""
        spec = HANDLES[index]
        x = self._box.left() + spec.dx * self._box.width()
        y = self._box.top() + spec.dy * self._box.height()
        outset = self._corner_outset / _zoom_out(self._zoom())
        if outset and spec.name in ("nw", "ne", "se", "sw"):
            # dx/dy 0 → the NEGATIVE direction (corners push outward).
            x += -outset if spec.dx == 0 else outset
            y += -outset if spec.dy == 0 else outset
        return QPointF(x, y)

    def rotate_center(self) -> QPointF:
        """The rotate circle's centre."""
        z = _zoom_out(self._zoom())
        reach = (ROTATE_GAP_PX + ROTATE_SIZE_PX / 2) / z
        x = self._box.right() + reach if not self._rotate_left else self._box.left() - reach
        return QPointF(x, self._box.center().y())

    def boundingRect(self) -> QRectF:
        """Box + room for the handles and the rotate circle (which hangs outside)."""
        if not self._has_box:
            return QRectF()
        z = _zoom_out(self._zoom())
        pad = (ROTATE_GAP_PX + ROTATE_SIZE_PX + HANDLE_DIAMETER_PX + 8) / z
        pad += self._corner_outset / z
        return self._box.adjusted(-pad, -pad, pad, pad)

    def paint(
        self,
        painter: QPainter,
        option: object,
        widget: object = None,
    ) -> None:
        """Draw the blue box, then the handles, then the rotate circle + glyph."""
        _ = option, widget
        if not self.isVisible() or not self._has_box:
            return
        z = _zoom_out(self._zoom())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # 2px band is stroked on a path inset by half its own width.
        inset = 1.0 / z
        pen = QPen(QColor(FRAME_BLUE), FRAME_BORDER_PX / z)
        if self._editing:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self._box.adjusted(inset, inset, -inset, -inset))
        if self._editing:
            return
        handle_pen = QPen(QColor(FRAME_BLUE), HANDLE_BORDER_PX / z)
        for index, _spec in enumerate(HANDLES):
            if not self._handles[index]:
                continue
            painter.setPen(handle_pen)
            painter.setBrush(QColor(HANDLE_FILL))
            center = self.handle_center(index)
            painter.drawEllipse(
                center, HANDLE_STROKE_RADIUS_PX / z, HANDLE_STROKE_RADIUS_PX / z
            )
        if self._rotate:
            center = self.rotate_center()
            painter.setPen(QPen(QColor(FRAME_BLUE), HANDLE_BORDER_PX / z))
            painter.setBrush(QColor(HANDLE_FILL))
            painter.drawEllipse(
                center, ROTATE_STROKE_RADIUS_PX / z, ROTATE_STROKE_RADIUS_PX / z
            )
            renderer = _rotate_renderer()
            if renderer is not None:
                half = ROTATE_GLYPH_PX / (2 * z)
                box = QRectF(center.x() - half, center.y() - half, half * 2, half * 2)
                renderer.render(painter, box)


class _GhostItem(QGraphicsItem):
    """The live-resize preview: the object's bitmap over a page-coloured cover box.
    A bitmap of the object at its in-progress size over an opaque page-coloured
    backdrop covering the ORIGINAL footprint, so the model can stay untouched
    for the whole drag."""

    def __init__(self, zoom: Callable[[], float]) -> None:
        super().__init__()
        self._zoom_of = zoom
        self._box = QRectF()
        self._shown = False
        self._backdrop = QColor("#ffffff")
        self._image: QPixmap | None = None
        self._img_pos = QPointF()
        self._img_size = QSizeF()
        self._draw_backdrop = True
        self._draw_image = True
        self.setZValue(1.0)  # above the page box
        self.setVisible(False)

    def arm(self, src: str, backdrop: str) -> None:
        """Load the preview bitmap and its backdrop colour."""
        resolved = resolve_image(src)
        image = resolved.image if resolved is not None else None
        self._image = QPixmap.fromImage(image) if image is not None and not image.isNull() else None
        try:
            self._backdrop = QColor(backdrop)
            if not self._backdrop.isValid():
                self._backdrop = QColor("#ffffff")
        except ValueError:
            self._backdrop = QColor("#ffffff")

    def set_render_mode(self, *, backdrop: bool, image: bool) -> None:
        """Select which layer this overlay contributes during a cross-page move."""
        self._draw_backdrop = backdrop
        self._draw_image = image
        self.update()

    def set_box(
        self, box: BoxPx, bg_pos_x: float, bg_pos_y: float, size_w: float, size_h: float
    ) -> None:
        """Position the preview's cover box and the bitmap inside it.
        ``bg_pos_x``/``bg_pos_y`` locate the bitmap INSIDE the cover box: the
        backdrop spans the whole start→target span while the object itself sits
        at its landing inside that span. Vertical parity with the horizontal
        axis matters - a fixed y pinned the ghost to the cover's top edge, so a
        drag moved the object sideways only and stretched the backdrop below it."""
        z = _zoom_out(self._zoom_of())
        self.prepareGeometryChange()
        self._box = QRectF(box.left / z, box.top / z, box.width / z, box.height / z)
        self._img_pos = QPointF(bg_pos_x / z, bg_pos_y / z)
        self._img_size = QSizeF(size_w / z, size_h / z)
        self._shown = True
        self.setVisible(True)
        self.update()

    def hide_ghost(self) -> None:
        """Hide the preview and drop the bitmap."""
        self.prepareGeometryChange()
        self._shown = False
        self._image = None
        self.setVisible(False)
        self.update()

    def boundingRect(self) -> QRectF:
        if not self._shown:
            return QRectF()
        return self._box

    def paint(self, painter: QPainter, option: object, widget: object = None) -> None:
        _ = option, widget
        if not self._shown:
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.setPen(Qt.PenStyle.NoPen)
        if self._draw_backdrop:
            painter.setBrush(self._backdrop)
            painter.drawRect(self._box)
        if self._draw_image and self._image is not None:
            # Scale the bitmap to the cover box.
            target = QRectF(self._box.topLeft() + self._img_pos, self._img_size)
            source = QRectF(0.0, 0.0, self._image.width(), self._image.height())
            painter.drawPixmap(target, self._image, source)


class _SizeGhostItem(QGraphicsItem):
    """The dashed original-size silhouette shown during a resize.
    Pinned to the footprint at drag start so the user can compare the "before"
    size against the live ghost."""

    def __init__(self, zoom: Callable[[], float]) -> None:
        super().__init__()
        self._zoom_of = zoom
        self._box = QRectF()
        self._shown = False
        self.setZValue(1.5)
        self.setVisible(False)

    def set_box(self, box: BoxPx) -> None:
        """Place the size readout in canvas px."""
        z = _zoom_out(self._zoom_of())
        self.prepareGeometryChange()
        self._box = QRectF(box.left / z, box.top / z, box.width / z, box.height / z)
        self.update()

    def set_shown(self, visible: bool) -> None:
        self.prepareGeometryChange()
        self._shown = visible
        self.setVisible(visible)
        self.update()

    def boundingRect(self) -> QRectF:
        if not self._shown:
            return QRectF()
        pad = 2.0 / _zoom_out(self._zoom_of())
        return self._box.adjusted(-pad, -pad, pad, pad)

    def paint(self, painter: QPainter, option: object, widget: object = None) -> None:
        _ = option, widget
        if not self._shown:
            return
        z = _zoom_out(self._zoom_of())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(SIZE_GHOST_STROKE), 1.0 / z)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(QColor(95, 99, 104, 15))
        painter.drawRect(self._box)


class _CoSelectItem(QGraphicsItem):

    def __init__(self, zoom: Callable[[], float]) -> None:
        super().__init__()
        self._zoom_of = zoom
        self._box = QRectF()
        self._shown = False
        self.setZValue(2.0)
        self.setVisible(False)

    def place(self, box: BoxPx) -> None:
        """Place the pooled outline in canvas px."""
        z = _zoom_out(self._zoom_of())
        self.prepareGeometryChange()
        self._box = QRectF(box.left / z, box.top / z, box.width / z, box.height / z)
        self._shown = True
        self.setVisible(True)
        self.update()

    def hide_item(self) -> None:
        self.prepareGeometryChange()
        self._shown = False
        self.setVisible(False)
        self.update()

    @property
    def shown(self) -> bool:
        return self._shown

    @property
    def box(self) -> QRectF:
        """The outline box in page-local DOCUMENT px (``QRectF()`` when hidden)."""
        return QRectF(self._box)

    def boundingRect(self) -> QRectF:
        if not self._shown:
            return QRectF()
        pad = 3.0 / _zoom_out(self._zoom_of())
        return self._box.adjusted(-pad, -pad, pad, pad)

    def paint(self, painter: QPainter, option: object, widget: object = None) -> None:
        _ = option, widget
        if not self._shown:
            return
        z = _zoom_out(self._zoom_of())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(COSELECT_BLUE), 2.0 / z)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(QColor(26, 115, 232, 15))
        painter.drawRect(self._box)


class CoSelectOverlay:

    def __init__(self, view: PaintView) -> None:
        self._view = view
        self._items: list[_CoSelectItem] = []

    @property
    def items(self) -> tuple[_CoSelectItem, ...]:
        """Every pooled outline (tests read their boxes + visibility)."""
        return tuple(self._items)

    def hide_all(self) -> None:
        for item in self._items:
            item.hide_item()

    def dispose(self) -> None:
        """Detach every pooled outline (``EditorApp.destroy``)."""
        for item in self._items:
            item.setParentItem(None)  # type: ignore[arg-type]
            item.setVisible(False)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._items.clear()

    def place(self, index: int, rect: Rect, host: PageHost | None) -> bool:
        """Show outline #``index`` at ``rect`` on ``host``'s page (False if no host)."""
        while len(self._items) <= index:
            self._items.append(_CoSelectItem(lambda: self._view.zoom))
        item = self._items[index]
        if host is None:
            item.hide_item()
            return False
        page = _page_item_of(host)
        if page is None:
            item.hide_item()
            return False
        if item.parentItem() is not page:
            item.setParentItem(page)
        z = _zoom_out(self._view.zoom)
        item.place(
            BoxPx(
                left=rect.x * z - 2,
                top=rect.y * z - 2,
                width=rect.width * z + 4,
                height=rect.height * z + 4,
            )
        )
        return True


class _CropOverlayItem(QGraphicsItem):
    """Painted crop mask + L-bracket crop handles over the active image."""

    def __init__(self, zoom_fn: Callable[[], float]) -> None:
        super().__init__()
        self._zoom_fn = zoom_fn
        self._full: BoxPx | None = None
        self._win: BoxPx | None = None
        self.setZValue(95.0)
        self.setVisible(False)

    def set_geometry(self, full: BoxPx, win: BoxPx) -> None:
        self.prepareGeometryChange()
        self._full = full
        self._win = win
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802
        if self._full is None:
            return QRectF()
        pad = 12.0 / max(self._zoom_fn(), 0.25)
        return QRectF(
            self._full.left - pad,
            self._full.top - pad,
            self._full.width + 2.0 * pad,
            self._full.height + 2.0 * pad,
        )

    def paint(
        self,
        painter: QPainter,
        _option: object,
        _widget: object = None,
    ) -> None:
        if self._full is None or self._win is None:
            return
        z = max(self._zoom_fn(), 0.25)
        full_r = QRectF(self._full.left, self._full.top, self._full.width, self._full.height)
        win_r = QRectF(self._win.left, self._win.top, self._win.width, self._win.height)
        painter.save()
        dim = QColor(0, 0, 0, 110)
        if win_r.top() > full_r.top():
            painter.fillRect(
                QRectF(full_r.left(), full_r.top(), full_r.width(), win_r.top() - full_r.top()),
                dim,
            )
        if win_r.bottom() < full_r.bottom():
            painter.fillRect(
                QRectF(
                    full_r.left(),
                    win_r.bottom(),
                    full_r.width(),
                    full_r.bottom() - win_r.bottom(),
                ),
                dim,
            )
        if win_r.left() > full_r.left():
            painter.fillRect(
                QRectF(full_r.left(), win_r.top(), win_r.left() - full_r.left(), win_r.height()),
                dim,
            )
        if win_r.right() < full_r.right():
            painter.fillRect(
                QRectF(
                    win_r.right(),
                    win_r.top(),
                    full_r.right() - win_r.right(),
                    win_r.height(),
                ),
                dim,
            )

        dash_pen = QPen(QColor("#ffffff"), 1.0 / z, Qt.PenStyle.DashLine)
        painter.setPen(dash_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(win_r)

        arm = 11.0 / z
        thick = 3.0 / z
        crop_pen = QPen(
            QColor("#111827"), thick, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap
        )
        painter.setPen(crop_pen)
        left, top, right, bottom = (
            win_r.left(),
            win_r.top(),
            win_r.right(),
            win_r.bottom(),
        )
        cx, cy = (left + right) * 0.5, (top + bottom) * 0.5
        painter.drawLine(QPointF(left, top), QPointF(left + arm, top))
        painter.drawLine(QPointF(left, top), QPointF(left, top + arm))
        painter.drawLine(QPointF(right, top), QPointF(right - arm, top))
        painter.drawLine(QPointF(right, top), QPointF(right, top + arm))
        painter.drawLine(QPointF(left, bottom), QPointF(left + arm, bottom))
        painter.drawLine(QPointF(left, bottom), QPointF(left, bottom - arm))
        painter.drawLine(QPointF(right, bottom), QPointF(right - arm, bottom))
        painter.drawLine(QPointF(right, bottom), QPointF(right, bottom - arm))
        half = arm * 0.5
        painter.drawLine(QPointF(cx - half, top), QPointF(cx + half, top))
        painter.drawLine(QPointF(cx - half, bottom), QPointF(cx + half, bottom))
        painter.drawLine(QPointF(left, cy - half), QPointF(left, cy + half))
        painter.drawLine(QPointF(right, cy - half), QPointF(right, cy + half))
        painter.restore()


class QtObjectFrameView(ObjectFrameView):
    """The ``ObjectFrameView`` protocol implemented with Qt.

    One instance per :class:`solidwriting.ui.main_window.EditorApp`; the controller
    (``solidwriting.input.object_controller.ObjectFrame``) owns it through the protocol,
    while the host reaches back for the three things a protocol of *writes*
    cannot express: the page host factory (the ``get_page_element`` dep), the
    pointer-capture state it must route on, and the hit tests that turn a
    viewport press into ``on_handle_down`` / ``on_rotate_handle_down``.
    """

    def __init__(self, view: PaintView) -> None:
        self._view = view
        self._frame = _FrameItem(lambda: view.zoom)
        self._ghost = _GhostItem(lambda: view.zoom)
        self._move_ghost = _GhostItem(lambda: view.zoom)
        self._size_ghost = _SizeGhostItem(lambda: view.zoom)
        self._crop_item = _CropOverlayItem(lambda: view.zoom)
        self._badge = _BadgeLabel(view.viewport())
        self._capture: str | None = None
        self._capture_pointer = 0
        self._rotate_cursor = "grab"
        self._cursor_saved: object | None = None
        # Crop chrome: recorded, never painted - ``beginCrop`` has no caller in
        # this editor (``enterCropMode`` is not implemented), so no session can start.
        self._crop_shown = False
        self._crop_src: str | None = None
        self._crop_host: PageHost | None = None
        self._crop_full: BoxPx | None = None
        self._crop_win: BoxPx | None = None
        self._crop_bg_pos: tuple[float, float] = (0.0, 0.0)
        self._disposed = False

    # ---- host seams (not part of the protocol) --------------------------------
    @property
    def view(self) -> PaintView:
        """The canvas view - the host's ``paint`` stand-in."""
        return self._view

    @property
    def frame_item(self) -> _FrameItem:
        """The frame graphics item (tests read its box / handles / name)."""
        return self._frame

    @property
    def active_capture(self) -> str | None:
        """``"handle:<name>"`` or ``"rotate"`` while a drag owns the pointer."""
        return self._capture

    def page_host(self, page_index: int) -> PageHost | None:
        """The page host for ``page_index``, or None while the page box does not exist."""
        item = self._view.surfaces.get(page_index)
        if item is None:
            # Lazy surfaces: an off-screen page has no item until an overlay
            # asks for one - materialize it (invisible until mounted).
            item = self._view.materialize_surface(page_index)
        if item is None:
            return None
        return PageHostAdapter(self._view, item)

    def _touch_handles(self) -> bool:
        if self._view.property("swTouchHandles") is True:
            return True
        win = self._view.window()
        if win is not None:
            if win.property("mobile-shell") is True:
                return True
            if win.width() > 0 and win.width() < 640:
                return True
        return False

    def handle_at(self, client_x: float, client_y: float) -> str | None:
        """The handle under the viewport point (None off-handle / not shown).

        Hit radii are layout px because both sides of the comparison are viewport
        px: ``mapFromScene`` un-does the zoom for us.
        """
        if self._capture is not None or not self._frame.isVisible() or not self._frame.has_box:
            return None
        page = self._frame.parentItem()
        if page is None:
            return None
        hit_r = TOUCH_HANDLE_HIT_RADIUS_PX if self._touch_handles() else HANDLE_HIT_RADIUS_PX
        for index, spec in enumerate(HANDLES):
            if not self._frame.handle_shown(index):
                continue
            scene_pt = self._frame.mapToScene(self._frame.handle_center(index))
            point = self._view.mapFromScene(scene_pt)
            if math.hypot(point.x() - client_x, point.y() - client_y) <= hit_r:
                return spec.name
        return None

    def rotate_at(self, client_x: float, client_y: float) -> bool:
        """True when the ROTATE circle is under the point."""
        if self._capture is not None or not self._frame.isVisible() or not self._frame.rotate_shown:
            return False
        page = self._frame.parentItem()
        if page is None:
            return False
        hit_r = TOUCH_ROTATE_HIT_RADIUS_PX if self._touch_handles() else ROTATE_HIT_RADIUS_PX
        point = self._view.mapFromScene(self._frame.mapToScene(self._frame.rotate_center()))
        return math.hypot(point.x() - client_x, point.y() - client_y) <= hit_r

    def cursor_at(self, client_x: float, client_y: float) -> str | None:
        """The cursor for the point (handle/rotate), else None → reset."""
        handle = self.handle_at(client_x, client_y)
        if handle is not None:
            return next(spec.cursor for spec in HANDLES if spec.name == handle)
        if self.rotate_at(client_x, client_y):
            return self._rotate_cursor
        return None

    def apply_cursor(self, name: str | None) -> None:
        """Set the viewport cursor, restoring the saved one when ``name`` is None.

        The canvas carries its own cursor from the stylesheet, so a plain
        ``setCursor(Arrow)`` would stomp it; the pre-handle cursor is captured
        once and put back when the pointer leaves the handle.
        """
        viewport = self._view.viewport()
        if name is None:
            saved = self._cursor_saved
            if saved is not None:
                viewport.setCursor(saved)  # type: ignore[arg-type]
                self._cursor_saved = None
            return
        if self._cursor_saved is None:
            self._cursor_saved = viewport.cursor()
        viewport.setCursor(qt_cursor(name))

    # ---- mounting --------------------------------------------------------------
    def mount_frame(self, host: PageHost) -> None:
        """Re-parent the frame to the page box."""
        page = _page_item_of(host)
        if page is not None:
            self._frame.setParentItem(page)

    def set_editing(self, editing: bool) -> None:
        """Switch the frame between solid selection handles and dashed text editing."""
        self._frame.set_editing(editing)

    def mount_ghost(self, host: PageHost) -> None:
        """Re-parent the resize preview to the page box."""
        page = _page_item_of(host)
        if page is not None:
            self._ghost.setParentItem(page)

    def mount_move_ghost(self, host: PageHost) -> None:
        """Mount the image-only half of a cross-page drag preview."""
        page = _page_item_of(host)
        if page is not None:
            self._move_ghost.setParentItem(page)

    def mount_size_ghost(self, host: PageHost) -> None:
        """Re-parent the size readout to the page box."""
        page = _page_item_of(host)
        if page is not None:
            self._size_ghost.setParentItem(page)

    def mount_badge(self) -> None:
        viewport = self._view.viewport()
        if self._badge.parent() is not viewport:
            self._badge.setParent(viewport)

    def mount_crop(self, host: PageHost) -> None:
        """Record the crop host; the crop overlay is never painted."""
        self._crop_host = host

    # ---- the selection frame ----------------------------------------------------
    def frame_box(self, box: BoxPx) -> None:
        """Place the selection frame."""
        self._frame.set_box(box)

    def frame_visible(self, visible: bool) -> None:
        """Show or hide the selection frame."""
        self._frame.setVisible(visible)
        if not visible:
            self.apply_cursor(None)  # the hover cursor must not outlive the frame

    def frame_transform(self, deg: float | None) -> None:
        """Rotate the selection frame; ``None`` clears the rotation."""
        self._frame.set_rotation(deg)

    def frame_accessible_name(self, name: str | None) -> None:
        """Set the accessible name; the shape itself is announced separately."""
        self._frame.set_accessible_name(name)

    def frame_client_rect(self) -> ClientRect:
        """The frame box in viewport px, before rotation."""
        page = self._frame.parentItem()
        box = self._frame.box
        if page is None or not self._frame.has_box:
            return ClientRect(left=0.0, top=0.0, width=0.0, height=0.0)
        top_left = self._view.mapFromScene(page.mapToScene(box.topLeft()))
        bottom_right = self._view.mapFromScene(page.mapToScene(box.bottomRight()))
        return ClientRect(
            left=top_left.x(),
            top=top_left.y(),
            width=bottom_right.x() - top_left.x(),
            height=bottom_right.y() - top_left.y(),
        )

    def handle_style(self, index: int, visible: bool, corner_outset: float) -> None:
        """Show or hide one handle and offset the corners."""
        self._frame.set_handle(index, visible, corner_outset)

    def rotate_visible(self, visible: bool) -> None:
        """Show or hide the rotate handle."""
        self._frame.set_rotate(visible)

    def rotate_handle_left(self, flipped: bool) -> None:
        """Move the rotate handle to the left to avoid a collision."""
        self._frame.set_rotate_left(flipped)

    def rotate_cursor(self, cursor: str) -> None:
        """Use the grab or grabbing cursor for the rotate handle."""
        self._rotate_cursor = cursor
        if cursor == "grabbing":
            self.apply_cursor(cursor)

    # ---- angle badge -------------------------------------------------------------
    def badge_anchor(self, x: float, y: float) -> None:
        self._badge.set_anchor(x, y)

    def badge_paint(self, text: str, snapped: bool) -> None:
        """``paintBadge`` - whole degrees, green on the 15° grid."""
        self._badge.set_text(text, BADGE_SNAP if snapped else BADGE_BASE)

    def badge_visible(self, visible: bool) -> None:
        self._badge.set_shown(visible)

    # ---- resize ghost + silhouette ----------------------------------------------
    def ghost_arm(self, src: str, backdrop: str) -> None:
        """Load the resize preview bitmap and its backdrop colour."""
        self._ghost.set_render_mode(backdrop=True, image=True)
        self._ghost.arm(src, backdrop)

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
        """Cover the source object and paint its bitmap at a target-page landing."""
        self.mount_ghost(source_host)
        self.mount_move_ghost(target_host)
        self._ghost.arm(src, source_backdrop)
        self._ghost.set_render_mode(backdrop=True, image=False)
        self._ghost.set_box(source_box, 0.0, 0.0, source_box.width, source_box.height)
        self._move_ghost.arm(src, target_backdrop)
        self._move_ghost.set_render_mode(backdrop=False, image=True)
        self._move_ghost.set_box(target_box, 0.0, 0.0, target_box.width, target_box.height)

    def ghost_box(
        self, box: BoxPx, bg_pos_x: float, bg_pos_y: float, size_w: float, size_h: float
    ) -> None:
        """Position the cover box and the bitmap inside it."""
        self._ghost.set_render_mode(backdrop=True, image=True)
        self._move_ghost.hide_ghost()
        self._ghost.set_box(box, bg_pos_x, bg_pos_y, size_w, size_h)

    def ghost_hide(self) -> None:
        """Hide the resize preview."""
        self._ghost.hide_ghost()
        self._move_ghost.hide_ghost()

    def size_ghost_box(self, box: BoxPx) -> None:
        """Place the size readout in canvas px."""
        self._size_ghost.set_box(box)

    def size_ghost_visible(self, visible: bool) -> None:
        """Show or hide the size readout."""
        self._size_ghost.set_shown(visible)

    # ---- crop overlay (painted dimmed mask + L-bracket crop handles) ---------------
    def crop_backgrounds(self, src: str | None) -> None:
        """Record the crop bitmap source."""
        self._crop_src = src

    def crop_visible(self, visible: bool) -> None:
        self._crop_shown = visible
        parent = self._frame.parentItem()
        if visible and parent is not None and self._crop_item.parentItem() is not parent:
            self._crop_item.setParentItem(parent)
        self._crop_item.setVisible(visible)

    def crop_paint(self, full: BoxPx, win: BoxPx, win_bg_pos: tuple[float, float]) -> None:
        """Record and paint the crop geometry on the active page surface."""
        self._crop_full = full
        self._crop_win = win
        self._crop_bg_pos = win_bg_pos
        parent = self._frame.parentItem()
        if parent is not None and self._crop_item.parentItem() is not parent:
            self._crop_item.setParentItem(parent)
        self._crop_item.set_geometry(full, win)
        if self._crop_shown:
            self._crop_item.setVisible(True)

    # ---- pointer capture (never raises) --------------------------------------------
    def capture_pointer(self, target: str, pointer_id: int) -> None:
        """Bind pointer events for ``target`` to the active drag token."""
        self._capture = target
        self._capture_pointer = pointer_id

    def release_pointer(self, target: str, pointer_id: int) -> None:
        """Release a capture held for ``target``; unknown targets are a no-op."""
        if target == self._capture:
            self._capture = None
            self._capture_pointer = 0
        if target == "rotate":
            self.apply_cursor(None)  # the dragging hand cursor ends with the drag

    def dispose(self) -> None:
        """Detach every overlay item (idempotent)."""
        if self._disposed:
            return
        self._disposed = True
        self._capture = None
        for item in (self._frame, self._ghost, self._move_ghost, self._size_ghost):
            item.setParentItem(None)  # type: ignore[arg-type]
            item.setVisible(False)
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._badge.set_shown(False)
        self.apply_cursor(None)


class _BadgeLabel(QLabel):

    def __init__(self, viewport: object) -> None:
        from PySide6.QtWidgets import QWidget

        assert isinstance(viewport, QWidget)
        super().__init__(viewport)
        self._anchor = (0.0, 0.0)
        font = QFont("Arial")
        font.setPixelSize(BADGE_FONT_PX)
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        self._bg = QColor(BADGE_BASE)
        self.setContentsMargins(6, 2, 6, 2)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#ffffff"))
        self.setPalette(palette)
        # Without this Qt resolves the Text role (the app's body-ink grey).
        self.setForegroundRole(QPalette.ColorRole.WindowText)
        # Never take pointer input.
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setHidden(True)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt signature)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)
        painter.fillPath(path, self._bg)
        painter.end()
        super().paintEvent(event)

    def set_anchor(self, x: float, y: float) -> None:
        self._anchor = (x, y)
        self._reposition()

    def set_text(self, text: str, background: str) -> None:
        self.setText(text)
        self._bg = QColor(background)
        self.update()
        self._reposition()

    def set_shown(self, visible: bool) -> None:
        self.setHidden(not visible)
        if visible:
            self.raise_()
            self._reposition()

    def _reposition(self) -> None:
        """Centre the measured label above its anchor point."""
        size = self.sizeHint()
        x, y = self._anchor
        self.move(round(x - size.width() / 2), round(y - size.height()))
