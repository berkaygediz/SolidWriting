# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Qt scene hosting page items and the paint view."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QResizeEvent,
    QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsView,
    QStyleOptionGraphicsItem,
    QWidget,
)

from solidwriting.layout.geometry import CaretRect
from solidwriting.layout.layout_tree import Page
from solidwriting.ui.image_registry import resolve_image
from solidwriting.ui.paint_layer import (
    PageSurface,
    PaintLayer,
    PaintLayerOptions,
    RemoteCaret,
    create_paint_layer,
)
from solidwriting.ui.qt_canvas import QPainterPaintSurface, qcolor
from solidwriting.ui.renderer import PaintInputs, paint_page
from solidwriting.ui.theme import DEFAULT_THEME, ResolvedTheme

__all__ = ["PageItem", "PaintView"]

REMOTE_SEL_OPACITY: float = 0.36
FLAG_HEIGHT_PX: float = 13
FLAG_FONT_PX: float = 10
FLAG_PAD_X_PX: float = 4
FLAG_RADIUS_PX: float = 3


def _paint_layer_palette(color: str) -> QColor | None:
    """Resolve an overlay colour; None for garbage (invalid → not painted)."""
    try:
        return qcolor(color)
    except ValueError:
        return None


class PageItem(QGraphicsItem):
    """One page box.

    Implements the :class:`solidwriting.ui.paint_layer.PageSurface` protocol: the layer
    drives geometry/mount/render and the overlay pushes; everything is drawn
    in item-local (scene) coordinates, so the view transform is the zoom and
    every display px appears as ``px / zoom`` scene units.
    """

    def __init__(self, page_index: int, chrome: bool, view: PaintView) -> None:
        super().__init__()
        self._index = page_index
        self._chrome = chrome
        self._view = view
        self._rect = QRectF()
        self._image: QImage | None = None
        self._mounted = False
        self._caret: CaretRect | None = None
        self._blink_visible = True
        self._remote: tuple[RemoteCaret, ...] = ()

    # PageSurface protocol
    @property
    def page_index(self) -> int:
        """Which page of the tree this box mirrors (host bookkeeping)."""
        return self._index

    @property
    def image(self) -> QImage | None:
        """The live backing bitmap, or None while unmounted (tests)."""
        return self._image

    @property
    def raster_bytes(self) -> int:
        """Bytes held by the current backing bitmap (0 when dropped)."""
        return int(self._image.sizeInBytes()) if self._image is not None else 0

    @property
    def has_raster(self) -> bool:
        return self._image is not None

    def drop_raster(self) -> None:
        """Release the backing bitmap under LRU memory pressure."""
        if self._image is not None:
            self._image = None
            self.update()

    def mount(self) -> None:
        """Attach the live canvas.
        The bitmap itself is allocated lazily by :meth:`render`, whose
        ``inputs.scale`` is the only sizing source."""
        self._mounted = True
        self.update()

    def unmount(self) -> None:
        """Drop the backing store."""
        self._mounted = False
        self._image = None
        self.update()

    def take_raster(self) -> QImage | None:
        """Detach and return the current backing raster without copying."""
        img = self._image
        self._image = None
        return img

    def adopt_raster(self, image: QImage) -> None:
        """Reuse a clean detached raster immediately without re-painting."""
        self._image = image
        self.update()

    def is_mounted(self) -> bool:
        return self._mounted

    def _raster_request(self, inputs: PaintInputs) -> tuple[int, int, PaintInputs]:
        quality = max(0.05, min(1.0, float(inputs.raster_quality)))
        raster_scale = max(0.001, float(inputs.scale) * quality)
        max_pixels = max(0, int(inputs.max_raster_pixels))
        if max_pixels > 0 and self._rect.width() > 0 and self._rect.height() > 0:
            desired = (self._rect.width() * raster_scale) * (
                self._rect.height() * raster_scale
            )
            if desired > max_pixels:
                raster_scale *= math.sqrt(max_pixels / desired)
        width = max(1, round(self._rect.width() * raster_scale))
        height = max(1, round(self._rect.height() * raster_scale))
        if max_pixels > 0 and width * height > max_pixels:
            factor = math.sqrt(max_pixels / (width * height))
            width = max(1, min(width, int(width * factor) or 1))
            height = max(1, min(height, int(height * factor) or 1))
            while width * height > max_pixels:
                if width >= height and width > 1:
                    width -= 1
                elif height > 1:
                    height -= 1
                else:
                    break
        if abs(raster_scale - float(inputs.scale)) > 1e-9:
            render_inputs = replace(
                inputs,
                scale=raster_scale,
                raster_quality=1.0,
                max_raster_pixels=0,
            )
        else:
            render_inputs = inputs
        return width, height, render_inputs

    def render(self, page: Page, inputs: PaintInputs) -> None:
        """Repaint the bitmap at ``inputs.scale`` within the pixel budget."""
        width, height, render_inputs = self._raster_request(inputs)
        image = self._image
        if image is None or image.width() != width or image.height() != height:
            image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            image.fill(QColor(0, 0, 0, 0))
            self._image = image
        with QPainterPaintSurface(image) as ctx:
            paint_page(ctx, page, render_inputs)
        self.update()

    def render_band(
        self, page: Page, inputs: PaintInputs, y0: float, y1: float
    ) -> None:
        """Repaint only the page-space ``[y0, y1]`` band into the retained bitmap.

        The rest of the prior raster is preserved (only the band is overwritten).
        Falls back to a full :meth:`render` when there is no valid prior raster
        to preserve (never allocated, or the size changed on zoom/dpr).
        """
        width, height, render_inputs = self._raster_request(inputs)
        image = self._image
        if image is None or image.width() != width or image.height() != height:
            self.render(page, inputs)
            return
        with QPainterPaintSurface(image) as ctx:
            paint_page(ctx, page, render_inputs, band=(y0, y1))
        self.update()

    def set_geometry(self, left: float, top: float, width: float, height: float) -> None:
        """Move/resize the box."""
        self.prepareGeometryChange()
        self._rect = QRectF(0, 0, width, height)
        self.setPos(left, top)
        self.update()

    def _overlay_rect(self) -> QRectF | None:
        """Conservative item-local bounds of the caret/remote overlays."""
        zoom = max(float(self._view.zoom), 1e-6)
        rects: list[QRectF] = []
        caret = self._caret
        if caret is not None:
            bar = QRectF(caret.x - 1 / zoom, caret.y, 2 / zoom, caret.height)
            pad = 2 / zoom
            if caret.angle:
                center = bar.center()
                radius = math.hypot(bar.width() / 2, bar.height() / 2) + pad
                rect = QRectF(
                    center.x() - radius,
                    center.y() - radius,
                    2 * radius,
                    2 * radius,
                )
            else:
                rect = bar.adjusted(-pad, -pad, pad, pad)
            rects.append(rect)
        for remote in self._remote:
            r = remote.rect
            if r is not None and r.page_index == self._index:
                bar = QRectF(r.x - 1 / zoom, r.y, 2 / zoom, r.height)
                if remote.label:
                    width = (
                        len(remote.label) * FLAG_FONT_PX * 1.3 + 2 * FLAG_PAD_X_PX
                    ) / zoom
                    height = FLAG_HEIGHT_PX / zoom
                    flag = QRectF(
                        bar.left() - 1 / zoom,
                        bar.top() - height,
                        width,
                        height,
                    )
                    bar = bar.united(flag)
                rects.append(bar.adjusted(-2 / zoom, -2 / zoom, 2 / zoom, 2 / zoom))
            for selection in remote.rects:
                if selection.page_index == self._index:
                    rects.append(
                        QRectF(
                            selection.x,
                            selection.y,
                            selection.width,
                            selection.height,
                        ).adjusted(-2 / zoom, -2 / zoom, 2 / zoom, 2 / zoom)
                    )
        if not rects:
            return None
        region = rects[0]
        for rect in rects[1:]:
            region = region.united(rect)
        return region

    def _update_overlay_region(
        self, old: QRectF | None, new: QRectF | None
    ) -> None:
        if old is None:
            region = new
        elif new is None:
            region = old
        else:
            region = old.united(new)
        if region is None:
            return
        pad = 3 / max(float(self._view.zoom), 1e-6)
        self.update(region.adjusted(-pad, -pad, pad, pad))

    def set_caret_overlay(self, caret: CaretRect | None) -> None:
        old = self._overlay_rect()
        self._caret = caret
        self._update_overlay_region(old, self._overlay_rect())

    def set_caret_blink(self, visible: bool) -> None:
        self._blink_visible = visible
        region = self._overlay_rect()
        self._update_overlay_region(region, region)

    def set_remote_overlays(self, carets: Sequence[RemoteCaret]) -> None:
        old = self._overlay_rect()
        self._remote = tuple(carets)
        self._update_overlay_region(old, self._overlay_rect())

    # --- QGraphicsItem -------------------------------------------------------
    def boundingRect(self) -> QRectF:
        """Box + room for the shadow and the flag that hangs above a caret."""
        zoom = self._view.zoom
        pad = 6 / zoom  # shadow: 4px blur + 1px offset, rounded up
        return self._rect.adjusted(-pad, -(pad + (FLAG_HEIGHT_PX + 2) / zoom), pad, pad)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """Draw the stacked page: shadow, white box, bitmap, then overlays.

        The remote selection sits above the bitmap, and the local and remote
        carets with their flags sit above that.
        """
        _ = option, widget  # the scene passes style options we never read
        zoom = self._view.zoom
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if self._chrome:
            self._paint_shadow(painter, zoom)
        painter.fillRect(self._rect, QColor("#ffffff"))  # the white page
        if self._image is not None:
            painter.drawImage(self._rect, self._image)
        self._paint_remote_selection(painter, zoom)
        self._paint_local_caret(painter, zoom)
        self._paint_remote_carets(painter, zoom)

    # --- pieces of paint() ---------------------------------------------------
    def _paint_shadow(self, painter: QPainter, zoom: float) -> None:
        """Draw a soft modern page elevation shadow and subtle 1px hairline border."""
        drop = 1.5 / zoom
        for margin, alpha in ((5.0, 0.014), (3.0, 0.024), (1.5, 0.042)):
            spread = margin / zoom
            rect = self._rect.adjusted(-spread, -spread + drop, spread, spread + drop)
            painter.fillRect(rect, QColor(0, 0, 0, round(alpha * 255)))
        edge = 1.0 / zoom
        painter.fillRect(
            self._rect.adjusted(-edge, -edge, edge, edge),
            QColor(0, 0, 0, 22),
        )

    def _paint_remote_selection(
        self, painter: QPainter, zoom: float
    ) -> None:
        painter.save()
        painter.setOpacity(REMOTE_SEL_OPACITY)
        painter.setPen(Qt.PenStyle.NoPen)
        for remote in self._remote:
            brush = _paint_layer_palette(remote.color)
            if brush is None:
                continue
            painter.setBrush(brush)
            for rect in remote.rects:
                if rect.page_index != self._index:
                    continue
                target = QRectF(rect.x, rect.y, rect.width, rect.height)
                painter.drawRoundedRect(target, 1 / zoom, 1 / zoom)
        painter.restore()

    def _paint_local_caret(self, painter: QPainter, zoom: float) -> None:
        caret = self._caret
        if caret is None:
            return
        color = _paint_layer_palette(self._view.theme.caret)
        if color is None:
            return
        painter.save()
        painter.setOpacity(1.0 if self._blink_visible else 0.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        bar = QRectF(caret.x - 1 / zoom, caret.y, 2 / zoom, caret.height)
        if caret.angle:
            painter.translate(bar.center())
            painter.rotate(math.degrees(caret.angle))
            painter.translate(-bar.center())
        painter.drawRect(bar)
        painter.restore()

    def _paint_remote_carets(self, painter: QPainter, zoom: float) -> None:
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for remote in self._remote:
            rect = remote.rect
            if rect is None or rect.page_index != self._index:
                continue
            color = _paint_layer_palette(remote.color)
            if color is None:
                continue
            painter.setBrush(color)
            bar = QRectF(rect.x - 1 / zoom, rect.y, 2 / zoom, rect.height)
            painter.drawRect(bar)
            if remote.label:
                self._paint_flag(painter, remote.label, color, bar, zoom)
        painter.restore()

    def _paint_flag(
        self,
        painter: QPainter,
        label: str,
        color: QColor,
        bar: QRectF,
        zoom: float,
    ) -> None:
        font = QFont()
        font.setFamilies(["Segoe UI", "Roboto", "sans-serif"])
        font.setPixelSize(max(1, round(FLAG_FONT_PX / zoom)))
        font.setWeight(QFont.Weight(600))
        painter.save()
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        text_width = metrics.horizontalAdvance(label)
        height = FLAG_HEIGHT_PX / zoom
        flag = QRectF(
            bar.left() - 1 / zoom,
            bar.top() - height,
            text_width + 2 * FLAG_PAD_X_PX / zoom,
            height,
        )
        radius = FLAG_RADIUS_PX / zoom
        painter.setBrush(color)
        painter.drawRoundedRect(flag, radius, radius)
        # Square off the bottom-left corner of the rounded flag.
        painter.drawRect(QRectF(flag.left(), flag.bottom() - radius, radius, radius))
        painter.setPen(QColor("#ffffff"))
        painter.drawText(flag, int(Qt.AlignmentFlag.AlignCenter), label)
        painter.restore()


class PaintView(QGraphicsView):
    """The scroll/zoom container.

    Implements :class:`solidwriting.ui.paint_layer.PaintHost`: scene coordinates
    are document px, the view transform is the zoom (``apply_zoom``), and
    scrollbar metrics come from the view's own geometry."""

    def __init__(
        self,
        theme: ResolvedTheme | None = None,
        opts: PaintLayerOptions | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        base = opts if opts is not None else PaintLayerOptions()
        # The image seam (solidwriting.ui.image_registry): the shell registers bytes and
        # the layer decodes them through resolve_image, which answers None for
        # every UNREGISTERED src - the same value image_resolver=None gives, so
        # a document with no registered media paints exactly as before. An
        # explicit opts.image_resolver always wins (tests inject their own).
        if base.image_resolver is None:
            base = replace(base, image_resolver=resolve_image)
        # The layer's theme (opts > argument > default) also paints the view
        # background and the caret, so resolve it once and share it.
        chosen = base.theme if base.theme is not None else theme
        effective = chosen if chosen is not None else DEFAULT_THEME
        self._theme = effective
        self._zoom = 1.0
        self._layer: PaintLayer | None = None
        self._bound_window: Any = None
        self._bound_screen: Any = None
        # Windowed cache mounts: the editor wires its on-demand page store
        # reader here (see EditorApp._materialize_page); the layer consults it
        # when it mounts a placeholder page. None = placeholders stay as-is
        # (previews, tests, cold mounts).
        self.page_provider: Callable[[int], Page | None] | None = None
        self.surfaces: dict[int, PageItem] = {}
        self.setScene(QGraphicsScene(self))
        # Pages are laid out from the top-left; the layer centers them itself
        # . The vertical
        # scrollbar is always reserved: otherwise its appearance would shrink
        # the container and make set_scene_rect ↔ refresh_layout oscillate
        # .
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setBackgroundBrush(qcolor(effective.canvas_background))
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.ime_enabled_provider: Callable[[], bool] | None = None
        self.ime_cursor_rect_provider: Callable[[], QRectF | None] | None = None
        self.ime_state_provider: Callable[[], tuple[str, int, int] | None] | None = None
        self.setInputMethodHints(Qt.InputMethodHint.ImhMultiLine)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.verticalScrollBar().valueChanged.connect(self._on_scrollbar)
        self.horizontalScrollBar().valueChanged.connect(self._on_scrollbar)
        self._layer = create_paint_layer(self, replace(base, theme=effective))
        self.viewport().installEventFilter(self)

    def _install_touch_filter(self) -> None:
        """Keep the canvas pinch filter ahead of the shell's touch controller.

        The touch controller calls ``EditorApp.set_zoom`` -> ``layer.set_zoom``
        on every two-finger update. Seeing TouchBegin/TouchUpdate/End here
        first brackets that sequence as a transform-only zoom gesture so the
        controller's callbacks become cheap previews and one crisp commit runs
        when the fingers lift.
        """
        viewport = self.viewport()
        viewport.removeEventFilter(self)
        viewport.installEventFilter(self)

    def begin_zoom_gesture(self) -> None:
        if self._layer is not None:
            self._layer.begin_zoom_gesture()

    def update_zoom_gesture(self, zoom: float) -> float:
        return self._layer.update_zoom_gesture(zoom) if self._layer is not None else zoom

    def end_zoom_gesture(self) -> None:
        if self._layer is not None:
            self._layer.end_zoom_gesture()

    # --- PaintHost protocol --------------------------------------------------
    @property
    def theme(self) -> ResolvedTheme:
        return self._theme

    def set_theme(self, theme: ResolvedTheme) -> None:
        if theme is self._theme:
            return
        self._theme = theme
        self.setBackgroundBrush(qcolor(theme.canvas_background))
        if self._layer is not None:
            self._layer.set_theme(theme)

    @property
    def layer(self) -> PaintLayer:
        """The bound paint layer (set during :func:`create_paint_layer`)."""
        assert self._layer is not None, "PaintView created without a layer"
        return self._layer

    @property
    def zoom(self) -> float:
        """The presentational zoom the layer last applied."""
        return self._zoom

    def bind_layer(self, layer: PaintLayer) -> None:
        self._layer = layer

    def materialize_page(self, page_index: int) -> Page | None:
        """PaintHost: ask the page_provider for the real page behind a placeholder."""
        provider = self.page_provider
        if provider is None:
            return None
        return provider(page_index)

    def materialize_surface(self, page_index: int) -> PageItem | None:
        """Overlay host: create the page ITEM on demand (lazy surfaces).

        The object frame needs a concrete page item for an off-screen page;
        the layer creates it without mounting (invisible until scrolled to).
        """
        surface = self.layer.ensure_surface(page_index)
        assert surface is None or isinstance(surface, PageItem)
        return surface

    def make_surface(self, page_index: int, chrome: bool) -> PageSurface:
        item = PageItem(page_index, chrome, self)
        self.surfaces[page_index] = item
        assert self.scene() is not None
        self.scene().addItem(item)
        return item

    def drop_surface(self, surface: PageSurface) -> None:
        assert isinstance(surface, PageItem)
        self.surfaces.pop(surface.page_index, None)
        assert self.scene() is not None
        self.scene().removeItem(surface)

    def device_pixel_ratio(self) -> float:
        return float(self.devicePixelRatioF())

    def container_client_size(self) -> tuple[float, float]:
        size = self.viewport().size()
        return (float(size.width()), float(size.height()))

    def scroll_offset(self) -> tuple[float, float]:
        return (
            float(self.horizontalScrollBar().value()),
            float(self.verticalScrollBar().value()),
        )

    def scroll_by(self, dx: float, dy: float) -> None:
        self.horizontalScrollBar().setValue(
            self.horizontalScrollBar().value() + round(dx)
        )
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + round(dy))

    def client_to_scene(self, x: float, y: float) -> tuple[float, float]:
        point = self.mapToScene(round(x), round(y))
        return (point.x(), point.y())

    def exposed_scene_rect(self) -> tuple[float, float, float, float]:
        """Viewport as a scene rect - the virtualization root."""
        bounds = self.mapToScene(self.viewport().rect()).boundingRect()
        return (bounds.x(), bounds.y(), bounds.width(), bounds.height())

    def apply_zoom(self, zoom: float) -> None:
        """``QGraphicsView.setTransform`` recentres the scrollbars (it zooms
        display-px scroll offset is saved and restored around the change -"""
        hbar, vbar = self.scroll_offset()
        self._zoom = zoom
        self.setTransform(QTransform().scale(zoom, zoom))
        self.horizontalScrollBar().setValue(round(hbar))
        self.verticalScrollBar().setValue(round(vbar))

    def set_scene_rect(self, width: float, height: float) -> None:
        """Size the scrollable content; a scrollbar appearing re-runs layout."""
        before = self.viewport().size()
        self.setSceneRect(QRectF(0, 0, width, height))
        if self._layer is not None and self.viewport().size() != before:
            # settled viewport (terminates: the second pass changes nothing).
            self._layer.refresh_layout()

    # --- screen / DPR signals ------------------------------------------------
    def _notify_dpr_changed(self) -> None:
        if self._layer is not None:
            self._layer.note_device_pixel_ratio_changed()

    def _bind_screen_signals(self) -> None:
        handle = self.windowHandle()
        if handle is not self._bound_window:
            old_window = self._bound_window
            if old_window is not None:
                try:
                    old_window.screenChanged.disconnect(self._on_screen_changed)
                except (RuntimeError, TypeError, AttributeError):
                    pass
            self._bound_window = handle
            if handle is not None:
                try:
                    handle.screenChanged.connect(self._on_screen_changed)
                except (RuntimeError, TypeError, AttributeError):
                    pass
        screen = handle.screen() if handle is not None else None
        if screen is not self._bound_screen:
            old_screen = self._bound_screen
            if old_screen is not None:
                for signal_name in ("logicalDotsPerInchChanged", "physicalDotsPerInchChanged"):
                    signal = getattr(old_screen, signal_name, None)
                    if signal is not None:
                        try:
                            signal.disconnect(self._on_dpr_signal)
                        except (RuntimeError, TypeError, AttributeError):
                            pass
            self._bound_screen = screen
            if screen is not None:
                for signal_name in ("logicalDotsPerInchChanged", "physicalDotsPerInchChanged"):
                    signal = getattr(screen, signal_name, None)
                    if signal is not None:
                        try:
                            signal.connect(self._on_dpr_signal)
                        except (RuntimeError, TypeError, AttributeError):
                            pass

    def _on_screen_changed(self, *_args: object) -> None:
        """QWindow.screenChanged: rebind screen signals and re-raster if DPR moved."""
        self._bind_screen_signals()
        self._notify_dpr_changed()

    def _on_dpr_signal(self, *_args: object) -> None:
        self._notify_dpr_changed()

    def event(self, event: QEvent) -> bool:
        etype = event.type()
        result = super().event(event)
        if etype == QEvent.Type.DevicePixelRatioChange:
            self._notify_dpr_changed()
        elif etype in (QEvent.Type.Show, QEvent.Type.WinIdChange):
            self._bind_screen_signals()
            self._install_touch_filter()
        elif etype == QEvent.Type.ScreenChangeInternal:
            self._bind_screen_signals()
            self._notify_dpr_changed()
        return result

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if watched is self.viewport():
            etype = event.type()
            if etype in (
                QEvent.Type.TouchBegin,
                QEvent.Type.TouchUpdate,
                QEvent.Type.TouchEnd,
                QEvent.Type.TouchCancel,
            ):
                points = getattr(event, "points", None)
                try:
                    count = len(points()) if callable(points) else 0
                except (AttributeError, TypeError):
                    count = 0
                if self._layer is not None:
                    if etype in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate) and count >= 2:
                        if not self._layer.zoom_gesture_active:
                            self._layer.begin_zoom_gesture()
                    elif self._layer.zoom_gesture_active and (
                        etype in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel)
                        or count < 2
                    ):
                        self._layer.end_zoom_gesture()
        return super().eventFilter(watched, event)  # type: ignore[arg-type]

    # --- host glue -----------------------------------------------------------
    def _on_scrollbar(self, _value: int) -> None:
        """Scrolling re-evaluates the mount window."""
        if self._layer is not None:
            self._layer.refresh_mounts()

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt's camelCase name
        super().resizeEvent(event)
        if self._layer is not None:
            self._layer.refresh_layout()

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(event)
        provider = self.ime_enabled_provider
        enabled = bool(provider()) if provider is not None else True
        # QGraphicsView clears WA_InputMethodEnabled on focus-in when no child
        # QGraphicsItem accepts input methods; keep both view and viewport editable.
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, enabled)
        vp = self.viewport()
        if vp is not None:
            vp.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, enabled)

    def inputMethodQuery(self, query: Qt.InputMethodQuery) -> object:  # noqa: N802 - Qt API
        if query == Qt.InputMethodQuery.ImEnabled:
            provider = self.ime_enabled_provider
            return bool(provider()) if provider is not None else True
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            rect_provider = self.ime_cursor_rect_provider
            rect = rect_provider() if rect_provider is not None else None
            if rect is not None:
                return rect
        if query == Qt.InputMethodQuery.ImHints:
            return Qt.InputMethodHint.ImhMultiLine.value
        state_provider = self.ime_state_provider
        if state_provider is not None:
            state = state_provider()
            if state is not None:
                text, cursor_pos, anchor_pos = state
                if query == Qt.InputMethodQuery.ImSurroundingText:
                    return text
                if query == Qt.InputMethodQuery.ImCursorPosition:
                    return cursor_pos
                if query == Qt.InputMethodQuery.ImAnchorPosition:
                    return anchor_pos
                if query == Qt.InputMethodQuery.ImCurrentSelection:
                    lo, hi = sorted((cursor_pos, anchor_pos))
                    return text[lo:hi]
        return super().inputMethodQuery(query)

    def snapshot(self) -> QImage:
        """Render the viewport to a bitmap (tests + the print/export seam)."""
        size: QSize = self.viewport().size()
        image = QImage(max(1, size.width()), max(1, size.height()), QImage.Format.Format_ARGB32)
        image.fill(qcolor(self._theme.canvas_background))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # (painter, QPoint) - QWidget.render's positional-only stub overload.
        self.viewport().render(painter, QPoint(0, 0))
        painter.end()
        return image
