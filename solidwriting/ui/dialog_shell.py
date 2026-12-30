# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared scaffolding for the editor's floating dialogs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal

import shiboken6
from PySide6.QtCore import QEvent, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QKeyEvent, QPainter, QPaintEvent, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.floating_dialog import (
    FloatingDialogOptions,
    center_place,
    make_floating_dialog,
)
from solidwriting.ui.mobile_sheet import (
    BOTTOM_SHEET_BOTTOM_MARGIN,
    BOTTOM_SHEET_SIDE_MARGIN,
    BottomSheetController,
    compact_mobile_typography,
    install_mobile_scroll_handlers,
    install_touch_scroll,
    is_mobile_viewport,
    keyboard_bottom_inset,
    polish_surface_buttons,
    sheet_top_inset,
)
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    pin_text_ink_deep,
    scrollbar_stylesheet,
)
from solidwriting.ui.responsive import classify_viewport
from solidwriting.ui.surface_manager import (
    ManagedSurface,
    SurfaceHandle,
    handle_escape,
    open_surface,
)

__all__ = [
    "DIALOG_VIEWPORT_MARGIN_X",
    "DIALOG_VIEWPORT_MARGIN_Y",
    "ColorButton",
    "DialogShell",
    "DialogShellOptions",
    "WrappingCheckBox",
    "create_dialog_shell",
    "dialog_viewport_bounds",
    "dialog_viewport_size",
]

#: Horizontal/vertical space reserved around a dialog's client area for the
#: native window frame and the screen work-area edge.  The vertical reserve
#: leaves room for a desktop title bar (~31 logical px) plus a small margin.
DIALOG_VIEWPORT_MARGIN_X: Final = 16
DIALOG_VIEWPORT_MARGIN_Y: Final = 72


@dataclass(frozen=True, slots=True, kw_only=True)
class DialogShellOptions:
    """
    ``width`` / ``min_width`` / the ``*_gap`` fields carry values read from the
    dialogs' own sizing rules, which Qt cannot evaluate itself. ``theme`` picks
    the palette the shell paints the body with; every dialog stamps its own
    chrome from the same theme.

    """

    prefix: str
    title: str
    head_extras: tuple[QWidget, ...] = ()
    extra_no_drag: tuple[str, ...] = ()
    on_close: Callable[[], None] | None = None
    width: int | None = None
    height: int | None = None
    min_width: int | None = None
    head_gap: int = 10
    body_gap: int = 0
    foot_gap: int = 8
    theme: ThemeName = "light"
    scrollable_body: bool = True
    surface_kind: Literal["dialog", "overlay"] = "dialog"
    mobile_fullscreen: bool = False


@dataclass(frozen=True, slots=True)
class DialogShell:
    """``backdrop``/``signal`` are host-side; ``show`` exists
    ``close`` is idempotent and fires ``on_close`` once."""

    dialog: QDialog
    #: ``head`` exists only for dialogs with ``head_extras``; ``title_el`` and
    #: ``close_btn`` are inactive (None) - the native title bar owns them.
    head: QFrame | None
    title_el: QLabel | None
    close_btn: QPushButton | None
    body: QFrame
    foot: QFrame
    head_layout: QHBoxLayout | None
    body_layout: QVBoxLayout
    foot_layout: QHBoxLayout
    show: Callable[[], None]
    close: Callable[[], None]


class _WidgetSurface:

    def __init__(self, widget: QWidget) -> None:
        self._widget = widget

    def set_z_index(self, z_index: int) -> None:
        """Raise the widget to the top of its stack."""
        del z_index  # restack order already raises newest-last
        self._widget.raise_()

    def is_connected(self) -> bool:
        """False once Qt has destroyed the dialog."""
        return shiboken6.isValid(self._widget)


class _ShellDialog(QDialog):
    """Dialog with the single-Escape -> close-topmost wiring."""

    #: A raw OS window close (Alt+F4 / taskbar × / ``QWidget.close``)
    #: bypasses the shell's ``close()`` closure entirely; this hook routes it
    #: back through that once-only release so the managed surface never leaks
    #: (``has_open_surface()`` must go false on EVERY close path).
    on_window_close: Callable[[], None] | None = None

    def keyPressEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Back):
                handle_escape()
                event.accept()
                return
        super().keyPressEvent(event)  # type: ignore[arg-type]

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        super().closeEvent(event)
        if self.on_window_close is not None:
            self.on_window_close()  # release and call on_close exactly once


def _viewport_bounds(widget: QWidget | None) -> tuple[int, int, int, int]:
    """Usable viewport ``(x, y, w, h)``, clamping to narrow main windows."""
    screen = (widget.screen() if widget is not None else None) or QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - headless Qt always has a screen
        gx, gy, gw, gh = 0, 0, 1024, 768
    else:
        geo = screen.availableGeometry()
        gx, gy, gw, gh = geo.x(), geo.y(), geo.width(), geo.height()

    parent = widget.parentWidget() if widget is not None else None
    host = parent.window() if parent is not None else QApplication.activeWindow()
    if (
        not isinstance(host, QMainWindow)
        or host is widget
        or not host.isVisible()
        or bool(host.property("_sw_destroyed"))
    ):
        host = None
        for top in reversed(QApplication.topLevelWidgets()):
            if (
                isinstance(top, QMainWindow)
                and top is not widget
                and top.isVisible()
                and not bool(top.property("_sw_destroyed"))
            ):
                host = top
                break
    if (
        isinstance(host, QMainWindow)
        and host is not widget
        and host.isVisible()
        and not bool(host.property("_sw_destroyed"))
        and host.width() > 0
        and host.height() > 0
    ):
        bx = max(gx, host.x())
        by = max(gy, host.y())
        br = min(gx + gw, host.x() + host.width())
        bb = min(gy + gh, host.y() + host.height())
        if br - bx >= 240 and bb - by >= 180:
            return (bx, by, br - bx, bb - by)
    return (gx, gy, gw, gh)


def _viewport_size(widget: QWidget | None) -> tuple[int, int]:
    """Usable screen/window size for dialog placement."""
    _x, _y, w, h = _viewport_bounds(widget)
    return (w, h)


def dialog_viewport_bounds(widget: QWidget | None = None) -> tuple[int, int, int, int]:
    """Public access to the usable ``(x, y, w, h)`` viewport for ``widget``."""
    return _viewport_bounds(widget)


def dialog_viewport_size(widget: QWidget | None = None) -> tuple[int, int]:
    """Public access to the usable ``(w, h)`` viewport for ``widget``."""
    return _viewport_size(widget)


def _clamp_frame_to_viewport(
    dialog: QDialog, bounds: tuple[int, int, int, int], margin: int = 8
) -> None:
    """Shrink/move a shown dialog when its native frame overshoots the work area."""
    bx, by, bw, bh = bounds
    frame = dialog.frameGeometry()
    geo = dialog.geometry()
    extra_w = max(0, frame.width() - geo.width())
    extra_h = max(0, frame.height() - geo.height())
    max_client_w = max(240, bw - 2 * margin - extra_w)
    max_client_h = max(200, bh - 2 * margin - extra_h)
    fixed_w = dialog.minimumWidth() == dialog.maximumWidth()
    fixed_h = dialog.minimumHeight() == dialog.maximumHeight()
    new_w = min(dialog.width(), max_client_w) if not fixed_w else dialog.width()
    new_h = min(dialog.height(), max_client_h) if not fixed_h else dialog.height()
    if new_w != dialog.width() or new_h != dialog.height():
        dialog.resize(new_w, new_h)
        frame = dialog.frameGeometry()
    dx = 0
    dy = 0
    if frame.left() < bx + margin:
        dx = bx + margin - frame.left()
    elif frame.right() > bx + bw - 1 - margin:
        dx = bx + bw - 1 - margin - frame.right()
    if frame.top() < by + margin:
        dy = by + margin - frame.top()
    elif frame.bottom() > by + bh - 1 - margin:
        dy = by + bh - 1 - margin - frame.bottom()
    if dx or dy:
        dialog.move(dialog.x() + dx, dialog.y() + dy)


def create_dialog_shell(o: DialogShellOptions) -> DialogShell:
    """
    Builds the modal/head/title/×/body/foot scaffold, registers the dialog
    with the surface manager (exclusivity + z-order), installs the header drag
    and the ×-to-close wiring, and paints the body from the theme palette (no
    stylesheet at all). The caller populates ``body``/``foot`` and then calls
    the returned ``show()``.
    """
    dialog = _ShellDialog()
    dialog.setObjectName(f"{o.prefix}-modal")  # native scaffold name
    dialog.setProperty("role", "dialog")  # the dialog role
    dialog.setAccessibleName(o.title)  # the ARIA label
    # A native window frame: the OS owns the title AND the window controls, so
    # the frameless-era in-dialog chrome (title label + × button) is inactive -
    # rebuilding it here duplicated the OS title bar. The head survives only
    # for dialogs that carry ``head_extras`` (badges/unit switches), which are
    # content, not chrome; ``title_el``/``close_btn`` stay None and the close
    # paths are the OS title-bar × (``on_window_close``), Escape and ``close()``.
    dialog.setWindowTitle(o.title)

    root = QVBoxLayout(dialog)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    head: QFrame | None = None
    head_layout: QHBoxLayout | None = None
    title_el: QLabel | None = None
    close_btn: QPushButton | None = None
    if o.head_extras:
        head = QFrame()
        head.setObjectName(f"{o.prefix}-head")
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(0, 0, 0, 0)
        head_layout.setSpacing(o.head_gap)
        for extra in o.head_extras:  # content row where the title would sit
            head_layout.addWidget(extra)

    body = QFrame()
    body.setObjectName(f"{o.prefix}-body")
    body_layout = QVBoxLayout(body)
    body_layout.setContentsMargins(0, 0, 0, 0)
    body_layout.setSpacing(o.body_gap)

    foot = QFrame()
    foot.setObjectName(f"{o.prefix}-foot")
    foot_layout = QHBoxLayout(foot)
    foot_layout.setContentsMargins(0, 0, 0, 0)
    foot_layout.setSpacing(o.foot_gap)
    foot_layout.addStretch(1)  # push the buttons to the trailing edge

    if head is not None:
        root.addWidget(head)
    root.addWidget(body, 1)
    root.addWidget(foot)
    body_scroll: QScrollArea | None = None

    # --- close-once --------------------------------------------------------
    closed = False
    surface: SurfaceHandle | None = None

    def close() -> None:
        nonlocal closed, surface
        if closed:
            return
        closed = True
        if surface is not None:
            surface.release()
        dialog.close()
        dialog.deleteLater()
        if o.on_close is not None:
            o.on_close()

    surface = open_surface(
        ManagedSurface(el=_WidgetSurface(dialog), close=close, kind=o.surface_kind)
    )
    dialog.on_window_close = close  # the OS-close path above

    if head is not None:
        # Drag only survives on extras heads; a plain body has the OS title
        # bar to grab, and the × left no drag exclusion to honour.
        make_floating_dialog(
            FloatingDialogOptions(dialog=dialog, handle=head, no_drag=o.extra_no_drag)
        )

    # scaffold inherits it. The title/close chrome now lives in the OS title
    # bar (see the native-frame note above).
    dialog.setAutoFillBackground(True)
    dialog.setPalette(build_palette(o.theme))

    sheet_controller: BottomSheetController | None = None

    def show() -> None:
        nonlocal body_scroll, sheet_controller
        vw, vh = _viewport_size(dialog)
        bounds = _viewport_bounds(dialog)
        mobile = is_mobile_viewport(vw, vh, dialog)
        narrow = mobile or vw < 760 or vh < 560
        max_w = max(280, vw - DIALOG_VIEWPORT_MARGIN_X)
        max_h = max(220, vh - DIALOG_VIEWPORT_MARGIN_Y)

        def _is_zero_margins(layout: QVBoxLayout | QHBoxLayout) -> bool:
            m = layout.contentsMargins()
            return (m.left(), m.top(), m.right(), m.bottom()) == (0, 0, 0, 0)

        has_foot_controls = any(
            foot_layout.itemAt(index) is not None
            and foot_layout.itemAt(index).widget() is not None  # type: ignore[union-attr]
            for index in range(foot_layout.count())
        )
        if _is_zero_margins(body_layout):
            body_layout.setContentsMargins(
                *( (8, 6, 8, 10) if mobile else (14, 0, 14, 12) )
            )
        if has_foot_controls and _is_zero_margins(foot_layout):
            foot_layout.setContentsMargins(
                *( (8, 4, 8, 10) if mobile else (14, 8, 14, 12) )
            )
        if mobile:
            if sheet_controller is None:
                sheet_controller = BottomSheetController(
                    dialog,
                    prefix=o.prefix,
                    title=o.title,
                    theme=o.theme,
                    on_dismiss=close,
                    root_layout=root,
                    insert_index=0,
                    min_hit_px=max(44, classify_viewport(vw, vh).min_hit_px),
                )
                dialog._sw_bottom_sheet_controller = sheet_controller  # type: ignore[attr-defined]
            else:
                sheet_controller.min_hit_px = max(
                    44, classify_viewport(vw, vh).min_hit_px
                )
                sheet_controller.apply_theme(o.theme)
            sheet_controller.prepare_window(True)
            chrome = sheet_controller.ensure_chrome()
            chrome.show()
            sheet_max_w = max(1, vw - 2 * BOTTOM_SHEET_SIDE_MARGIN)
            sheet_max_h = max(
                160, vh - sheet_top_inset(vh) - BOTTOM_SHEET_BOTTOM_MARGIN
            )
            dialog.setMinimumWidth(0)
            dialog.setFixedWidth(sheet_max_w)
            dialog.setMaximumHeight(sheet_max_h)
            max_h = sheet_max_h
        else:
            if sheet_controller is not None:
                sheet_controller.prepare_window(False)
                sheet_controller.hide_chrome()
            dialog.setMaximumHeight(min(dialog.maximumHeight(), max_h))
            if narrow:
                if o.min_width is not None:
                    dialog.setMinimumWidth(min(o.min_width, max_w))
                if o.width is not None:
                    dialog.setFixedWidth(min(o.width, max_w))
                dialog.setMaximumWidth(min(dialog.maximumWidth(), max_w))
            else:
                if o.min_width is not None:
                    dialog.setMinimumWidth(o.min_width)
                if o.width is not None:
                    dialog.setFixedWidth(o.width)
        root_layout = dialog.layout()
        if root_layout is not None:
            root_layout.activate()
        hint = dialog.sizeHint()
        body_hint = body.sizeHint()
        body_natural_h = body_hint.height()
        if mobile:
            # OOXML-wrapped mobile labels only report their real height after
            # the body has been given the sheet width; measure at that width
            # (minus a vertical scrollbar and safe edges) before sizing.
            body_margins = body_layout.contentsMargins()
            content_w = max(
                1,
                vw
                - 2 * BOTTOM_SHEET_SIDE_MARGIN
                - 12
                - body_margins.left()
                - body_margins.right(),
            )
            old_min_w = body.minimumWidth()
            old_max_w = body.maximumWidth()
            body.setFixedWidth(content_w)
            body_layout_obj = body.layout()
            if body_layout_obj is not None:
                body_layout_obj.activate()
            body_natural_h = max(
                body_natural_h,
                body.sizeHint().height(),
                body.heightForWidth(content_w),
            )
            body.setMinimumWidth(old_min_w)
            body.setMaximumWidth(old_max_w)
        head_h = head.sizeHint().height() if head is not None else 0
        foot_h = foot.sizeHint().height()
        chrome_h = 0
        if mobile and sheet_controller is not None and sheet_controller.chrome is not None:
            chrome_h = sheet_controller.chrome.sizeHint().height()
        natural_w = max(hint.width(), body_hint.width())
        natural_h = max(hint.height(), head_h + body_natural_h + foot_h + 6 + chrome_h)
        need_scroll = o.scrollable_body and (mobile or narrow or natural_h > max_h)
        if need_scroll and body_scroll is None:
            body_idx = root.indexOf(body)
            root.removeWidget(body)
            body_scroll = QScrollArea(dialog)
            body_scroll.setObjectName(f"{o.prefix}-scroll")
            body_scroll.setFrameShape(QFrame.Shape.NoFrame)
            body_scroll.setWidgetResizable(True)
            body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            body_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            body_scroll.setPalette(build_palette(o.theme))
            body_scroll.viewport().setAutoFillBackground(False)
            bar_qss = scrollbar_stylesheet(o.theme)
            body_scroll.verticalScrollBar().setStyleSheet(bar_qss)
            body_scroll.horizontalScrollBar().setStyleSheet(bar_qss)
            body_scroll.setWidget(body)
            # The scroll area's stylesheet switches its subtree to
            # QStyleSheetStyle, where a parentless-created body otherwise falls
            # back to the application palette instead of the dialog theme.
            body.setPalette(build_palette(o.theme))
            body.setAutoFillBackground(True)
            root.insertWidget(max(0, body_idx), body_scroll, 1)
            if root_layout is not None:
                root_layout.activate()
            hint = dialog.sizeHint()
        if mobile:
            assert sheet_controller is not None
            if body_scroll is not None:
                install_touch_scroll(body_scroll)
            install_mobile_scroll_handlers(dialog)
            compact_mobile_typography(dialog)
            polish_surface_buttons(dialog)
            full_screen = (
                o.mobile_fullscreen
                or natural_h >= int(max_h * 0.68)
                or (o.height is not None and o.height >= int(vh * 0.65))
            )
            desired_h = None if full_screen else min(max_h, natural_h + 8)
            sheet_bounds = (bounds[0], bounds[1], vw, vh)
            sheet_controller.present(
                sheet_bounds,
                full_screen=full_screen,
                desired_height=desired_h,
                bottom_inset=keyboard_bottom_inset(dialog),
            )
            if sheet_controller.chrome is not None:
                sheet_controller.chrome.apply_theme(o.theme)
            pin_text_ink_deep(dialog, theme=o.theme)
            dialog.show()
            sheet_controller.after_show(animate=True)
            dialog.raise_()
            return
        raw_w = o.width if o.width is not None else natural_w
        width = min(raw_w, max_w) if narrow else raw_w
        target_h = o.height if (o.height is not None and not narrow) else natural_h
        height = (
            min(target_h, max_h)
            if (narrow or need_scroll or o.height is not None)
            else min(hint.height(), max_h)
        )
        left, top = center_place(
            width=width, height=height, viewport_width=vw, viewport_height=vh
        )
        bx, by, bw, bh = bounds
        if (bw, bh) == (vw, vh):
            left += bx
            top += by
        dialog.resize(width, height)
        dialog.move(left, top)
        polish_surface_buttons(dialog)
        pin_text_ink_deep(dialog, theme=o.theme)
        dialog.show()
        _clamp_frame_to_viewport(dialog, bounds)
        dialog.raise_()

    return DialogShell(
        dialog=dialog,
        head=head,
        title_el=title_el,
        close_btn=close_btn,
        body=body,
        foot=foot,
        head_layout=head_layout,
        body_layout=body_layout,
        foot_layout=foot_layout,
        show=show,
        close=close,
    )


class ColorButton(QPushButton):

    colorChanged = Signal(str)

    def __init__(self, value: str = "#000000", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("sw_kind", "color")
        self.setAutoFillBackground(True)
        self._value = "#000000"
        self.set_value(value)
        self.clicked.connect(self._pick)

    def value(self) -> str:
        """The current ``#rrggbb`` value (the colour input's value)."""
        return self._value

    def set_value(self, value: str) -> None:
        """Set + repaint (the colour input's ``value`` write)."""
        self._value = value
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Button, QColor(value))
        palette.setColor(QPalette.ColorRole.Window, QColor(value))
        self.setPalette(palette)
        self.update()
        self.colorChanged.emit(value)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Paint the colour swatch directly so native styles never wash it out."""
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        color = QColor(self._value)
        if not color.isValid():
            color = QColor("#000000")
        painter.setBrush(color)
        pal = self.palette()
        if self.hasFocus():
            border = pal.color(QPalette.ColorRole.Link)
        else:
            border = pal.color(QPalette.ColorRole.WindowText)
            border.setAlpha(120)
        painter.setPen(QPen(border, 2.0 if self.hasFocus() else 1.0))
        painter.drawRoundedRect(rect, 3.0, 3.0)
        painter.end()

    def _pick(self) -> None:
        """``<input type=color>``'s picker → ``QColorDialog`` (modal, native)."""
        chosen = QColorDialog.getColor(
            QColor(self._value),
            self,
            "Color",
            QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if chosen.isValid():
            self.set_value(chosen.name())


class WrappingCheckBox(QCheckBox):
    """A check box whose label wraps within narrow dialogs.

    Qt's native ``QCheckBox`` never wraps its text, so a long label forces the
    enclosing layout wider than a phone screen.  This subclass paints the
    standard indicator and draws the label with word wrapping, reporting a
    height-for-width size hint so vertical layouts grow instead of clipping.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.setMinimumWidth(0)

    def _label_inset(self) -> int:
        style = self.style()
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        indicator = style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth, opt, self)
        spacing = style.pixelMetric(QStyle.PixelMetric.PM_CheckBoxLabelSpacing, opt, self)
        return int(indicator) + int(spacing) + 4

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        fm = self.fontMetrics()
        text_w = max(1, width - self._label_inset())
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap)
        rect = fm.boundingRect(QRect(0, 0, text_w, 10000), flags, self.text())
        return max(fm.height() + 4, rect.height() + 4)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        fm = self.fontMetrics()
        inset = self._label_inset()
        text_w = fm.horizontalAdvance(self.text())
        width = min(320, inset + text_w + 4)
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        fm = self.fontMetrics()
        longest_word = max(
            (fm.horizontalAdvance(word) for word in self.text().split()), default=0
        )
        width = min(220, self._label_inset() + max(longest_word, 40))
        return QSize(width, self.heightForWidth(width))

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        height = self.heightForWidth(self.width())
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        opt.text = ""
        self.style().drawControl(QStyle.ControlElement.CE_CheckBox, opt, painter, self)
        text_rect = self.rect().adjusted(self._label_inset(), 0, 0, 0)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        flags |= int(Qt.TextFlag.TextWordWrap)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.drawText(text_rect, flags, self.text())
        painter.end()
