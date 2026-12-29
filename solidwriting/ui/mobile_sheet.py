# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared mobile bottom-sheet presentation and gesture helpers.

The desktop shell keeps its native framed, centred dialogs. On compact
phone/tablet viewports the same dialogs become bottom sheets: a drag handle
and header sit above the content, the body scrolls vertically with touch drag
support, the sheet clamps to safe screen margins, and a downward swipe past a
distance or velocity threshold dismisses it.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontInfo,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QTouchEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    build_palette,
    colors_for,
    palette_with,
    pin_text_ink_deep,
    scrollbar_stylesheet,
)
from solidwriting.ui.platform_profile import (
    PlatformProfile,
    detect_platform_profile,
    resolve_platform_profile,
)
from solidwriting.ui.responsive import clamp_dialog_size, classify_viewport
from solidwriting.ui.scroll_kinetics import KineticScrollController

__all__ = [
    "BOTTOM_SHEET_BOTTOM_MARGIN",
    "BOTTOM_SHEET_SIDE_MARGIN",
    "BOTTOM_SHEET_TOP_INSET",
    "MOBILE_BREAKPOINT_HEIGHT",
    "MOBILE_BREAKPOINT_WIDTH",
    "SHEET_HANDLE_HEIGHT",
    "SHEET_HEADER_HEIGHT",
    "SHEET_SWIPE_DISMISS_PX",
    "SHEET_SWIPE_DISMISS_VELOCITY",
    "AdaptiveDialog",
    "BottomSheetController",
    "HorizontalSwipeFilter",
    "MobileScrollWrapper",
    "SheetChrome",
    "SheetGrip",
    "SwipeDismissFilter",
    "SwipeDownTracker",
    "apply_mobile_touch_targets",
    "bottom_sheet_geometry",
    "compact_mobile_typography",
    "configure_mobile_combo_popup",
    "dialog_viewport_bounds",
    "finish_touch_scroll",
    "infer_theme_name",
    "install_horizontal_swipe",
    "install_mobile_scroll_handlers",
    "install_touch_scroll",
    "is_mobile_viewport",
    "keyboard_bottom_inset",
    "mobile_font_base_px",
    "polish_surface_buttons",
    "restore_mobile_typography",
    "sheet_top_inset",
    "wrap_layout_in_scroll",
]

MOBILE_BREAKPOINT_WIDTH: Final = 720
MOBILE_BREAKPOINT_HEIGHT: Final = 560
BOTTOM_SHEET_SIDE_MARGIN: Final = 8
BOTTOM_SHEET_BOTTOM_MARGIN: Final = 8
BOTTOM_SHEET_TOP_INSET: Final = 24
SHEET_HANDLE_HEIGHT: Final = 44
SHEET_HEADER_HEIGHT: Final = 48
SHEET_SWIPE_DISMISS_PX: Final = 96.0
SHEET_SWIPE_DISMISS_VELOCITY: Final = 900.0
SHEET_SWIPE_SLOP_PX: Final = 8.0
SHEET_SWIPE_MIN_FLICK_PX: Final = 48.0
SHEET_SWIPE_MAX_FLICK_MS: Final = 350.0
SHEET_PAGE_SWIPE_PX: Final = 64.0

_MOBILE_TOUCH_TYPES: Final = (
    QPushButton,
    QToolButton,
    QComboBox,
    QLineEdit,
    QAbstractSpinBox,
    QCheckBox,
    QRadioButton,
    QSlider,
)


def mobile_font_base_px() -> int:
    """Return a phone-friendly base text size close to the system UI font.

    Desktop dialogs use fixed pixel sizes (13px body, 20px headings) so layouts
    stay deterministic.  On a phone those fixed sizes ignore the Android font
    scale and make everything feel oversized.  This base follows the platform
    application font, clamped to the readable 12-14px range.
    """
    app = QApplication.instance()
    if isinstance(app, QApplication):
        info = QFontInfo(app.font())
        px = info.pixelSize()
        if 9 <= px <= 20:
            return max(12, min(14, px))
    return 13


def compact_mobile_typography(root: QWidget) -> int:
    """Scale inflated pixel fonts under ``root`` down to the phone base size.

    Original sizes are recorded on each widget so repeated calls stay
    idempotent; :func:`restore_mobile_typography` puts them back when a window
    returns to a desktop-sized layout.
    """
    base = mobile_font_base_px()
    changed = 0
    widgets = (root, *root.findChildren(QWidget))
    for widget in widgets:
        try:
            font = widget.font()
        except RuntimeError:  # pragma: no cover - widget deleted mid-walk
            continue
        px = font.pixelSize()
        if px <= 0:
            continue
        original = widget.property("_swOrigFontPx")
        if not isinstance(original, int) or original <= 0:
            original = px
            widget.setProperty("_swOrigFontPx", original)
        target = original
        if original >= 18:
            target = max(15, base + 4)
        elif original >= 15:
            target = max(14, base + 2)
        elif original >= 13:
            target = max(12, min(original, base + 1))
        if target != px:
            font.setPixelSize(target)
            widget.setFont(font)
            changed += 1
    return changed


def restore_mobile_typography(root: QWidget) -> int:
    """Restore fonts recorded by :func:`compact_mobile_typography`."""
    restored = 0
    for widget in (root, *root.findChildren(QWidget)):
        original = widget.property("_swOrigFontPx")
        if not isinstance(original, int) or original <= 0:
            continue
        try:
            font = widget.font()
        except RuntimeError:  # pragma: no cover - widget deleted mid-walk
            continue
        if font.pixelSize() != original:
            font.setPixelSize(original)
            widget.setFont(font)
            restored += 1
        widget.setProperty("_swOrigFontPx", None)
    return restored


def polish_surface_buttons(root: QWidget) -> int:
    """Stop solid primary buttons from painting square blocks behind rounded faces.

    A flat accent button whose Window/Button/Light/Dark roles all name the same
    ground is painted by the native style with rounded corners; its
    ``autoFillBackground`` rectangle fills the corners instead, which shows as a
    dark corner artifact where the button sits at a dialog/panel edge.  Grid
    cells and chips whose border roles differ keep their auto-fill ground.
    """
    changed = 0
    for button in root.findChildren(QAbstractButton):
        if not button.autoFillBackground():
            continue
        pal = button.palette()
        ground = pal.color(QPalette.ColorRole.Button)
        if (
            pal.color(QPalette.ColorRole.Window) == ground
            and pal.color(QPalette.ColorRole.Light) == ground
            and pal.color(QPalette.ColorRole.Dark) == ground
        ):
            button.setAutoFillBackground(False)
            changed += 1
    return changed


def _looks_mobile_size(width: int, height: int) -> bool:
    if width <= 0 or height <= 0:
        return False
    if width < MOBILE_BREAKPOINT_WIDTH or height < MOBILE_BREAKPOINT_HEIGHT:
        return True
    # Phone/tablet portrait viewports are taller than they are wide and still
    # compact. The default offscreen 800x800/800x600 desktop surfaces stay
    # classified as desktop.
    return height > width and width < 900


def _explicit_mobile_shell_flag(widget: QWidget | None) -> bool | None:
    """Read a host window's ``mobile-shell`` property when it is present."""
    if widget is None:
        return None
    candidates: list[QWidget] = []
    win = widget.window()
    if win is not None:
        candidates.append(win)
    parent = widget.parentWidget()
    while parent is not None:
        candidates.append(parent)
        candidates.append(parent.window())
        parent = parent.parentWidget()
    seen: set[int] = set()
    for candidate in candidates:
        if id(candidate) in seen:
            continue
        seen.add(id(candidate))
        value = candidate.property("mobile-shell")
        if value is not None:
            return bool(value)
        if candidate.property("_sw_mobile"):
            return True
    app = QApplication.instance()
    if isinstance(app, QApplication):
        hidden_mobile: bool | None = None
        for top in reversed(app.topLevelWidgets()):
            if top is widget or bool(top.property("_sw_destroyed")):
                continue
            value = top.property("mobile-shell")
            if value is None:
                continue
            if top.isVisible():
                return bool(value)
            if bool(value) and hidden_mobile is None:
                hidden_mobile = True
        if hidden_mobile is not None:
            return hidden_mobile
    return None


def is_mobile_viewport(
    width: int,
    height: int,
    widget: QWidget | None = None,
    *,
    platform_profile: PlatformProfile | str | None = None,
) -> bool:
    """True when the active platform profile selects the mobile touch shell.

    Platform identity comes from :mod:`platform_profile` (and the host
    window's explicit ``mobile-shell`` flag); a narrow desktop window stays
    desktop, while an Android/tablet host stays mobile at any width.
    """
    if platform_profile is not None:
        profile = resolve_platform_profile(platform_profile)
        state = classify_viewport(width, height, platform_profile=profile)
        return bool(state.is_mobile)
    explicit = _explicit_mobile_shell_flag(widget)
    if explicit is not None:
        return explicit
    profile = detect_platform_profile()
    state = classify_viewport(width, height, platform_profile=profile)
    return bool(state.is_mobile)


def dialog_viewport_bounds(widget: QWidget | None) -> tuple[int, int, int, int]:
    """Usable ``(x, y, w, h)`` for a mobile-aware dialog.

    A compact host window or child container supplies the bounds because its
    geometry is the app surface the sheet lives in; otherwise the screen's
    available geometry is used.
    """
    screen = (widget.screen() if widget is not None else None) or QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - headless Qt always has a screen
        gx, gy, gw, gh = 0, 0, 1024, 768
    else:
        geo = screen.availableGeometry()
        gx, gy, gw, gh = geo.x(), geo.y(), geo.width(), geo.height()

    parent = widget.parentWidget() if widget is not None else None
    host = parent.window() if parent is not None else None
    if host is not None and host is not widget and host.width() > 0 and host.height() > 0:
        hw, hh = host.width(), host.height()
        if _looks_mobile_size(hw, hh):
            if host.isVisible():
                origin = host.mapToGlobal(QPoint(0, 0))
                return (origin.x(), origin.y(), min(gw, hw), min(gh, hh))
            return (0, 0, min(gw, hw), min(gh, hh))
    return (gx, gy, gw, gh)


def sheet_top_inset(viewport_height: int) -> int:
    """Safe top inset for a mobile sheet, capped on short landscape screens."""
    h = max(1, int(viewport_height))
    return max(16, min(BOTTOM_SHEET_TOP_INSET, round(h * 0.04)))


def keyboard_bottom_inset(widget: QWidget | None = None) -> int:
    """Bottom inset for an on-screen soft keyboard when the platform reports one."""
    app = QGuiApplication.instance()
    if not isinstance(app, QGuiApplication):
        return 0
    try:
        input_method = app.inputMethod()
    except Exception:  # pragma: no cover - binding/platform guard
        return 0
    if input_method is None:
        return 0
    try:
        rect_f = input_method.keyboardRectangle()
        rect = rect_f.toRect() if isinstance(rect_f, QRectF) else rect_f
    except Exception:  # pragma: no cover - binding/platform guard
        return 0
    if rect.isNull() or rect.height() <= 0:
        return 0
    screen = (widget.screen() if widget is not None else None) or QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - headless Qt always has a screen
        return max(0, int(rect.height()))
    avail = screen.availableGeometry()
    overlap = avail.intersected(rect)
    if overlap.height() <= 0:
        return 0
    return max(0, int(overlap.height()))


def bottom_sheet_geometry(
    viewport_bounds: tuple[int, int, int, int],
    *,
    desired_width: int | None = None,
    desired_height: int | None = None,
    full_screen: bool = False,
    side_margin: int = BOTTOM_SHEET_SIDE_MARGIN,
    bottom_margin: int = BOTTOM_SHEET_BOTTOM_MARGIN,
    top_inset: int | None = None,
    bottom_inset: int = 0,
) -> tuple[int, int, int, int]:
    """Compute ``(x, y, w, h)`` for a bottom-anchored mobile sheet.

    The result respects side/bottom safe margins, never exceeds the viewport,
    and uses :func:`responsive.clamp_dialog_size` for its final fit.
    """
    bx, by, bw, bh = viewport_bounds
    if bw <= 0 or bh <= 0:  # pragma: no cover - defensive for headless hosts
        return (bx, by, max(240, desired_width or 320), max(160, desired_height or 240))
    margin_x = max(0, min(int(side_margin), max(0, (bw - 1) // 2)))
    avail_w = max(1, bw - 2 * margin_x)
    margin_bottom = max(0, int(bottom_margin), int(bottom_inset))
    inset_top = sheet_top_inset(bh) if top_inset is None else max(0, int(top_inset))
    avail_h = max(1, bh - inset_top - margin_bottom)

    if full_screen:
        w, h = clamp_dialog_size(avail_w, avail_h, avail_w, avail_h, margin=0)
        w, h = min(w, avail_w), min(h, avail_h)
        x = bx + margin_x + (avail_w - w) // 2
        y = by + inset_top + (avail_h - h)
        return (x, y, max(1, w), max(1, h))

    ideal_w = avail_w if desired_width is None else max(1, int(desired_width))
    if desired_height is None:
        ideal_h = avail_h
    else:
        ideal_h = max(1, int(desired_height))
    w, h = clamp_dialog_size(ideal_w, ideal_h, avail_w, avail_h, margin=0)
    w, h = min(w, avail_w), min(h, avail_h)
    if desired_height is None:
        h = avail_h
    else:
        h = min(max(160, h), avail_h)
    x = bx + margin_x + (avail_w - w) // 2
    y = by + bh - margin_bottom - h
    return (x, y, max(1, w), max(1, h))


class SwipeDownTracker:
    """Detect a downward dismissal gesture while ignoring taps/sideways drags."""

    def __init__(
        self,
        *,
        threshold_px: float = SHEET_SWIPE_DISMISS_PX,
        velocity_threshold: float = SHEET_SWIPE_DISMISS_VELOCITY,
        slop_px: float = SHEET_SWIPE_SLOP_PX,
        min_flick_px: float = SHEET_SWIPE_MIN_FLICK_PX,
        max_flick_ms: float = SHEET_SWIPE_MAX_FLICK_MS,
    ) -> None:
        self.threshold_px = float(threshold_px)
        self.velocity_threshold = float(velocity_threshold)
        self.slop_px = float(slop_px)
        self.min_flick_px = float(min_flick_px)
        self.max_flick_ms = float(max_flick_ms)
        self._pressed = False
        self._active = False
        self._rejected = False
        self._start_x = 0.0
        self._start_y = 0.0
        self._start_t = 0.0
        self._last_x = 0.0
        self._last_y = 0.0
        self._last_t = 0.0
        self._max_dy = 0.0
        self._velocity = 0.0

    @property
    def active(self) -> bool:
        """True once the pointer moved vertically past the drag slop."""
        return self._active

    @property
    def distance(self) -> float:
        """Largest downward travel seen in the current gesture."""
        return self._max_dy

    @property
    def velocity(self) -> float:
        """Latest downward velocity in px/s."""
        return self._velocity

    def press(self, x: float, y: float, timestamp_ms: float) -> None:
        self._pressed = True
        self._active = False
        self._rejected = False
        self._start_x = self._last_x = float(x)
        self._start_y = self._last_y = float(y)
        self._start_t = self._last_t = float(timestamp_ms)
        self._max_dy = 0.0
        self._velocity = 0.0

    def move(self, x: float, y: float, timestamp_ms: float) -> bool:
        if not self._pressed or self._rejected:
            return False
        dx = float(x) - self._start_x
        dy = float(y) - self._start_y
        if not self._active:
            if abs(dx) > abs(dy) and abs(dx) >= self.slop_px:
                self._rejected = True
                return False
            if dy < 0 and abs(dy) >= self.slop_px:
                self._rejected = True
                return False
            if dy >= self.slop_px and dy > abs(dx):
                self._active = True
            else:
                return False
        self._update_velocity(x, y, timestamp_ms)
        self._max_dy = max(self._max_dy, dy)
        self._last_x = float(x)
        self._last_y = float(y)
        self._last_t = float(timestamp_ms)
        return True

    def release(self, x: float, y: float, timestamp_ms: float) -> bool:
        if not self._pressed:
            return False
        if not self._active:
            self.cancel()
            return False
        self._update_velocity(x, y, timestamp_ms)
        dy = float(y) - self._start_y
        self._max_dy = max(self._max_dy, dy)
        elapsed = max(0.0, float(timestamp_ms) - self._start_t)
        should_dismiss = dy >= self.threshold_px or (
            dy >= self.min_flick_px
            and elapsed <= self.max_flick_ms
            and self._velocity >= self.velocity_threshold
        )
        self.cancel()
        return should_dismiss

    def cancel(self) -> None:
        self._pressed = False
        self._active = False
        self._rejected = False
        self._max_dy = 0.0
        self._velocity = 0.0

    def _update_velocity(self, x: float, y: float, timestamp_ms: float) -> None:
        del x
        t = float(timestamp_ms)
        dt = t - self._last_t
        dy = float(y) - self._last_y
        if dt > 0 and dy != 0.0:
            self._velocity = dy / dt * 1000.0


class SheetGrip(QWidget):
    """A 44px-tall grip strip that paints its pill from the active palette."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(SHEET_HANDLE_HEIGHT)
        self.setMinimumWidth(44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Drag down to close")
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)

    def paintEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ink = QColor(self.palette().color(QPalette.ColorRole.WindowText))
        ink.setAlpha(95)
        painter.setPen(QPen(Qt.PenStyle.NoPen))
        painter.setBrush(ink)
        pill_w = max(36, min(56, self.width() // 5))
        pill_h = 5
        rect = QRectF((self.width() - pill_w) / 2.0, (self.height() - pill_h) / 2.0, pill_w, pill_h)
        painter.drawRoundedRect(rect, pill_h / 2.0, pill_h / 2.0)
        painter.end()


class SheetChrome(QFrame):
    """Mobile sheet chrome: a drag handle strip and a title/close header."""

    def __init__(
        self,
        *,
        prefix: str,
        title: str,
        theme: ThemeName = "light",
        min_hit_px: int = 44,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(f"{prefix}-sheet-chrome")
        self.setProperty("role", "sheet-chrome")
        self.setAutoFillBackground(False)
        self._prefix = prefix
        self._min_hit = max(44, int(min_hit_px))
        self._theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.grip = SheetGrip(self)
        self.grip.setObjectName(f"{prefix}-sheet-handle")
        layout.addWidget(self.grip)

        self.header = QFrame(self)
        self.header.setObjectName(f"{prefix}-sheet-header")
        self.header.setMinimumHeight(SHEET_HEADER_HEIGHT)
        self.header.setAutoFillBackground(False)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(12, 2, 6, 4)
        header_layout.setSpacing(8)
        self.title_label = QLabel(title, self.header)
        self.title_label.setObjectName(f"{prefix}-sheet-title")
        self.title_label.setAccessibleName(title)
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        header_layout.addWidget(self.title_label, 1)

        self.close_button = QPushButton("Close", self.header)
        self.close_button.setObjectName(f"{prefix}-sheet-close")
        self.close_button.setAccessibleName("Close")
        self.close_button.setToolTip("Close")
        self.close_button.setMinimumSize(max(56, self._min_hit), self._min_hit)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        header_layout.addWidget(self.close_button, 0)
        layout.addWidget(self.header)
        self.apply_theme(theme)

    def apply_theme(self, theme: ThemeName) -> None:
        """Refresh palette roles so chrome ink stays legible in every theme."""
        self._theme = theme
        colors = colors_for(theme)
        palette = palette_with(
            theme,
            {
                QPalette.ColorRole.Window: colors.window,
                QPalette.ColorRole.WindowText: colors.window_text,
                QPalette.ColorRole.Button: colors.button,
                QPalette.ColorRole.ButtonText: colors.button_text,
            },
        )
        self.setPalette(palette)
        self.grip.setPalette(palette)
        self.header.setPalette(palette)
        self.title_label.setPalette(palette)
        self.close_button.setPalette(build_palette(theme))
        font = self.title_label.font()
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.DemiBold)
        self.title_label.setFont(font)
        close_font = self.close_button.font()
        close_font.setPixelSize(13)
        close_font.setWeight(QFont.Weight.DemiBold)
        self.close_button.setFont(close_font)


def _theme_by_window_hex(hex_value: str) -> ThemeName | None:
    """Resolve a palette ``Window`` hex back to its named SolidWriting theme."""
    for name in THEME_NAMES:
        if build_palette(name).color(QPalette.ColorRole.Window).name() == hex_value:
            return name
    return None


def infer_theme_name(widget: QWidget | None) -> ThemeName:
    """Infer the active SolidWriting theme from a parent or the application palette."""
    palettes: list[QPalette] = []
    if widget is not None:
        window = widget.window()
        palettes.append(window.palette())
        if window is not widget:
            palettes.append(widget.palette())
    app = QApplication.instance()
    if isinstance(app, QApplication):
        palettes.append(app.palette())
    for palette in palettes:
        resolved = _theme_by_window_hex(palette.color(QPalette.ColorRole.Window).name())
        if resolved is not None:
            return resolved
    if palettes:
        window_color = palettes[0].color(QPalette.ColorRole.Window)
        if window_color.lightness() < 128:
            return "dark"
        return "light"
    return "light"


def apply_mobile_touch_targets(root: QWidget, min_px: int = 44) -> int:
    """Raise interactive controls under ``root`` to at least ``min_px`` tall."""
    target = max(44, int(min_px))
    changed = 0
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, _MOBILE_TOUCH_TYPES):
            continue
        if widget.objectName().endswith("-sheet-close"):
            continue
        min_h = widget.minimumHeight()
        max_h = widget.maximumHeight()
        if min_h >= target and max_h >= target:
            continue
        if max_h == min_h and max_h < target:
            widget.setFixedHeight(target)
            changed += 1
        elif min_h < target:
            widget.setMinimumHeight(target)
            changed += 1
    return changed


def install_touch_scroll(
    area: QAbstractScrollArea,
    *,
    vertical: bool = True,
    horizontal: bool = False,
) -> KineticScrollController | None:
    """Enable follow-finger drag, fling and wheel scrolling on a scroll area."""
    existing = getattr(area, "_sw_kinetic_scroller", None)
    if isinstance(existing, KineticScrollController):
        return existing
    if area.property("_swMobileTouchScroll"):
        return None
    area.setProperty("_swMobileTouchScroll", True)
    controller = KineticScrollController(
        area,
        horizontal=horizontal,
        vertical=vertical,
    )
    area._sw_kinetic_scroller = controller  # type: ignore[attr-defined]
    return controller


def finish_touch_scroll(area: QAbstractScrollArea) -> None:
    """Jump any in-flight kinetic animation on ``area`` to its end value."""
    controller = getattr(area, "_sw_kinetic_scroller", None)
    if isinstance(controller, KineticScrollController):
        controller.finish_animation()


class _MobileComboItemDelegate(QStyledItemDelegate):
    """Give dropdown popup rows comfortable touch height on mobile shells."""

    def __init__(self, min_height: int = 40, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._min_height = min_height

    def sizeHint(  # noqa: N802 - Qt API
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        base = super().sizeHint(option, index)
        return QSize(base.width(), max(base.height(), self._min_height))


def configure_mobile_combo_popup(combo: QComboBox, *, mobile: bool) -> None:
    """Keep combo popups readable, touch-sized, and pixel-scrollable on mobile."""
    view = combo.view()
    if view is None:
        return
    applied = bool(combo.property("_swMobilePopupConfigured"))
    if mobile:
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        combo.setMaxVisibleItems(10)
        delegate = view.itemDelegate()
        preserve = bool(combo.property("_swPreserveDelegate")) or (
            delegate is not None
            and type(delegate) is not QStyledItemDelegate
            and not isinstance(delegate, _MobileComboItemDelegate)
        )
        if preserve:
            if delegate is not None and hasattr(delegate, "_touch_mode"):
                delegate._touch_mode = True
        elif not isinstance(delegate, _MobileComboItemDelegate):
            if delegate is not None and combo.property("_swBaseComboDelegate") is None:
                combo.setProperty("_swBaseComboDelegate", delegate)
            view.setItemDelegate(_MobileComboItemDelegate(40, view))
        min_w = max(combo.minimumWidth(), combo.width(), 110)
        if view.minimumWidth() < min_w:
            view.setMinimumWidth(min_w)
        if not bool(view.property("_swComboTouchScroll")):
            install_touch_scroll(view, vertical=True, horizontal=False)
            view.setProperty("_swComboTouchScroll", True)
        combo.setProperty("_swMobilePopupConfigured", True)
    elif applied:
        prev_delegate = combo.property("_swBaseComboDelegate")
        if prev_delegate is not None:
            view.setItemDelegate(prev_delegate)
        view.setMinimumWidth(0)
        combo.setProperty("_swMobilePopupConfigured", False)


def _inside_combo(widget: QWidget) -> bool:
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QComboBox):
            return True
        parent = parent.parentWidget()
    return False


def _scroll_axes_for(area: QAbstractScrollArea) -> tuple[bool, bool]:
    hbar = area.horizontalScrollBar()
    vbar = area.verticalScrollBar()
    hpolicy = area.horizontalScrollBarPolicy()
    vpolicy = area.verticalScrollBarPolicy()
    has_h = hbar.maximum() > hbar.minimum()
    has_v = vbar.maximum() > vbar.minimum()
    if isinstance(area, (QPlainTextEdit, QTextEdit)):
        horizontal = has_h and hpolicy != Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    else:
        horizontal = hpolicy != Qt.ScrollBarPolicy.ScrollBarAlwaysOff or has_h
    vertical = vpolicy != Qt.ScrollBarPolicy.ScrollBarAlwaysOff or has_v
    return horizontal, vertical


def install_mobile_scroll_handlers(root: QWidget) -> int:
    """Attach kinetic touch/wheel scrolling to every scrollable widget under ``root``.

    Existing scroll containers keep their controller; hidden tab pages are wired
    too so switching tabs never leaves a newly shown view without touch scrolling.
    """
    installed = 0
    candidates: list[QWidget] = []
    if isinstance(root, QAbstractScrollArea):
        candidates.append(root)
    candidates.extend(root.findChildren(QAbstractScrollArea))
    for widget in candidates:
        if not isinstance(widget, QAbstractScrollArea):
            continue
        if isinstance(widget, QHeaderView):
            continue
        if _inside_combo(widget):
            continue
        if getattr(widget, "_sw_kinetic_scroller", None) is not None:
            continue
        if widget.property("_swMobileTouchScroll"):
            continue
        horizontal, vertical = _scroll_axes_for(widget)
        if not horizontal and not vertical:
            continue
        if install_touch_scroll(widget, vertical=vertical, horizontal=horizontal) is not None:
            installed += 1
    return installed


def _chain(widget: QWidget | None, stop: QWidget) -> list[QWidget]:
    out: list[QWidget] = []
    cur = widget
    while cur is not None and cur is not stop:
        out.append(cur)
        cur = cur.parentWidget()
    if cur is stop:
        out.append(stop)
    return out


def _event_global_pos(event: QEvent) -> QPointF | None:
    if isinstance(event, QMouseEvent):
        return event.globalPosition()
    if isinstance(event, QTouchEvent):
        points = list(event.points())
        if points:
            return QPointF(points[0].globalPosition())
    return None


def _event_time_ms(controller: BottomSheetController) -> float:
    return controller.clock_ms()


class HorizontalSwipeFilter(QObject):
    """Detect left/right swipes on a scrollable page while preserving taps."""

    def __init__(
        self,
        on_swipe: Callable[[int], None],
        *,
        threshold_px: float = SHEET_PAGE_SWIPE_PX,
        slop_px: float = 10.0,
        enabled: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__()
        self._on_swipe = on_swipe
        self.threshold_px = float(threshold_px)
        self.slop_px = float(slop_px)
        self._enabled = enabled or (lambda: True)
        self._start: QPointF | None = None
        self._active = False
        self._rejected = False
        self._dx = 0.0
        self.swipes_seen = 0

    def reset(self) -> None:
        self._start = None
        self._active = False
        self._rejected = False
        self._dx = 0.0

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if not self._enabled():
            return False
        etype = event.type()
        if etype in (QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin):
            if isinstance(event, QMouseEvent) and event.button() != Qt.MouseButton.LeftButton:
                return False
            pos: QPointF | None = _event_global_pos(event)
            if pos is None:
                return False
            self._start = pos
            self._active = False
            self._rejected = False
            self._dx = 0.0
            return False
        if etype in (QEvent.Type.MouseMove, QEvent.Type.TouchUpdate) and self._start is not None:
            if (
                isinstance(event, QMouseEvent)
                and not (event.buttons() & Qt.MouseButton.LeftButton)
            ):
                return False
            pos = _event_global_pos(event)
            if pos is None:
                return False
            dx = pos.x() - self._start.x()
            dy = pos.y() - self._start.y()
            self._dx = dx
            if not self._active and not self._rejected:
                if abs(dy) >= self.slop_px and abs(dy) >= abs(dx):
                    self._rejected = True
                    return False
                if abs(dx) >= self.threshold_px and abs(dx) > abs(dy) * 1.4:
                    self._active = True
                    if isinstance(obj, QAbstractButton):
                        obj.setDown(False)
            if self._active:
                event.accept()
                return True
            return False
        if etype in (QEvent.Type.MouseButtonRelease, QEvent.Type.TouchEnd):
            if self._start is None:
                return False
            active = self._active
            dx = self._dx
            self.reset()
            if not active:
                return False
            direction = 1 if dx < 0 else -1
            self.swipes_seen += 1
            self._on_swipe(direction)
            event.accept()
            return True
        if etype == QEvent.Type.TouchCancel:
            self.reset()
        return False


def install_event_filter_deep(root: QWidget, filt: QObject) -> int:
    """Install ``filt`` on ``root`` and all current QWidget descendants."""
    count = 0
    for widget in (root, *root.findChildren(QWidget)):
        widget.installEventFilter(filt)
        count += 1
    return count


def install_horizontal_swipe(
    root: QWidget,
    filt: HorizontalSwipeFilter,
) -> int:
    """Install a horizontal page-swipe filter across a page widget tree."""
    if root.property("_swHorizontalSwipeInstalled"):
        return 0
    root.setProperty("_swHorizontalSwipeInstalled", True)
    return install_event_filter_deep(root, filt)


def _reparent_layout_widgets(layout: QLayout, target_parent: QWidget) -> None:
    """Recursively reparent every widget managed by ``layout`` to ``target_parent``."""
    for idx in range(layout.count()):
        item = layout.itemAt(idx)
        if item is None:
            continue
        w = item.widget()
        if w is not None and w.parentWidget() is not target_parent:
            was_hidden = w.isHidden()
            w.setParent(target_parent)
            if not was_hidden:
                w.show()
        sub = item.layout()
        if sub is not None:
            _reparent_layout_widgets(sub, target_parent)


def _transfer_box_items(
    src: QBoxLayout,
    dst: QBoxLayout,
    target_parent: QWidget,
    *,
    start_index: int = 0,
    insert_at: int | None = None,
) -> None:
    """Move items from ``src`` into ``dst`` while properly reparenting child widgets."""
    pos = insert_at
    while src.count() > start_index:
        stretch = src.stretch(start_index)
        item = src.takeAt(start_index)
        if item is None:
            continue
        w = item.widget()
        sub = item.layout()
        if w is not None:
            was_hidden = w.isHidden()
            if w.parentWidget() is not target_parent:
                w.setParent(target_parent)
            if pos is None:
                dst.addWidget(w, stretch)
            else:
                dst.insertWidget(pos, w, stretch)
                pos += 1
            if not was_hidden:
                w.show()
        elif sub is not None:
            sub.setParent(None)
            _reparent_layout_widgets(sub, target_parent)
            if pos is None:
                dst.addLayout(sub, stretch)
            else:
                dst.insertLayout(pos, sub, stretch)
                pos += 1
        else:
            if pos is None:
                dst.addItem(item)
            else:
                dst.insertItem(pos, item)
                pos += 1


def wrap_layout_in_scroll(
    dialog: QDialog,
    root: QVBoxLayout,
    *,
    prefix: str,
    theme: ThemeName = "light",
    insert_index: int = 0,
    object_name: str | None = None,
) -> QScrollArea:
    """Wrap existing root layout items in a vertical scroll area.

    Used by direct dialogs that were built as one vertical stack. On mobile
    the stack lives inside a ``QScrollArea`` whose content shrinks to the
    sheet width; desktop construction never calls this helper.
    """
    saved_margins = root.contentsMargins()
    content = QWidget(dialog)
    content.setObjectName(f"{prefix}-content")
    content_layout = QVBoxLayout(content)
    content_layout.setContentsMargins(saved_margins)
    content_layout.setSpacing(root.spacing())
    root.setContentsMargins(0, 0, 0, 0)
    _transfer_box_items(root, content_layout, content, start_index=insert_index)
    scroll = QScrollArea(dialog)
    scroll.setObjectName(object_name or f"{prefix}-scroll")
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setPalette(build_palette(theme))
    scroll.viewport().setAutoFillBackground(False)
    bar_qss = scrollbar_stylesheet(theme)
    scroll.verticalScrollBar().setStyleSheet(bar_qss)
    scroll.horizontalScrollBar().setStyleSheet(bar_qss)
    scroll.setWidget(content)
    content.setPalette(build_palette(theme))
    content.setAutoFillBackground(True)
    root.insertWidget(insert_index, scroll, 1)
    return scroll


class MobileScrollWrapper:
    """Wrap/unwrap a dialog's root layout in one mobile scroll area."""

    def __init__(
        self,
        dialog: QDialog,
        root_layout: QVBoxLayout,
        *,
        prefix: str,
        theme: ThemeName = "light",
        insert_index: int = 0,
    ) -> None:
        self.dialog = dialog
        self.root_layout = root_layout
        self.prefix = prefix
        self.theme = theme
        self.insert_index = insert_index
        self.scroll: QScrollArea | None = None
        self._wrapped = False
        self._saved_margins: tuple[int, int, int, int] | None = None

    @property
    def wrapped(self) -> bool:
        """True while root items live inside the mobile scroll area."""
        return self._wrapped

    def wrap(self) -> QScrollArea:
        if self.scroll is not None and self._wrapped:
            return self.scroll
        m = self.root_layout.contentsMargins()
        self._saved_margins = (m.left(), m.top(), m.right(), m.bottom())
        self.scroll = wrap_layout_in_scroll(
            self.dialog,
            self.root_layout,
            prefix=self.prefix,
            theme=self.theme,
            insert_index=self.insert_index,
        )
        self._wrapped = True
        install_touch_scroll(self.scroll)
        return self.scroll

    def unwrap(self) -> None:
        if not self._wrapped or self.scroll is None:
            return
        scroll = self.scroll
        content = scroll.widget()
        if isinstance(content, QWidget):
            content_layout = content.layout()
            if isinstance(content_layout, QVBoxLayout):
                _transfer_box_items(
                    content_layout,
                    self.root_layout,
                    self.dialog,
                    start_index=0,
                    insert_at=self.insert_index,
                )
        self.root_layout.removeWidget(scroll)
        if self._saved_margins is not None:
            self.root_layout.setContentsMargins(*self._saved_margins)
        scroll.takeWidget()
        if isinstance(content, QWidget):
            content.deleteLater()
        scroll.deleteLater()
        self.scroll = None
        self._wrapped = False


class SwipeDismissFilter(QObject):
    """Lightweight swipe-down handler for a panel with an existing handle/header."""

    def __init__(
        self,
        target: QWidget,
        on_dismiss: Callable[[], None],
        *,
        tracker: SwipeDownTracker | None = None,
    ) -> None:
        super().__init__(target)
        self.target = target
        self.on_dismiss = on_dismiss
        self.swipe = tracker or SwipeDownTracker()
        self._pressed = False
        self._origin = QPoint()
        self._completed = False

    def attach(self, widget: QWidget) -> None:
        widget.installEventFilter(self)
        widget.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)

    def _time_ms(self, event: QEvent) -> float:
        ts = getattr(event, "timestamp", None)
        if callable(ts):
            try:
                value = float(ts())
                if value > 0:
                    return value
            except Exception:  # pragma: no cover - defensive
                pass
        return time.monotonic() * 1000.0

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.MouseButtonPress:
            if not isinstance(event, QMouseEvent) or event.button() != Qt.MouseButton.LeftButton:
                return False
            pos = event.globalPosition()
            self._pressed = True
            self._origin = self.target.pos()
            self.swipe.press(pos.x(), pos.y(), self._time_ms(event))
            return False
        if etype == QEvent.Type.MouseMove and self._pressed:
            gpos = _event_global_pos(event)
            if gpos is None:
                return False
            if self.swipe.move(gpos.x(), gpos.y(), self._time_ms(event)):
                self.target.move(
                    self._origin.x(),
                    self._origin.y() + int(round(self.swipe.distance)),
                )
                return True
            return False
        if etype == QEvent.Type.MouseButtonRelease and self._pressed:
            gpos = _event_global_pos(event)
            if gpos is None:
                return False
            return self._finish(gpos, self._time_ms(event))
        if etype == QEvent.Type.TouchBegin:
            gpos = _event_global_pos(event)
            if gpos is not None:
                self._pressed = True
                self._origin = self.target.pos()
                self.swipe.press(gpos.x(), gpos.y(), self._time_ms(event))
            return False
        if etype == QEvent.Type.TouchUpdate and self._pressed:
            gpos = _event_global_pos(event)
            if gpos is None:
                return False
            if self.swipe.move(gpos.x(), gpos.y(), self._time_ms(event)):
                self.target.move(
                    self._origin.x(),
                    self._origin.y() + int(round(self.swipe.distance)),
                )
                return True
            return False
        if etype == QEvent.Type.TouchEnd and self._pressed:
            gpos = _event_global_pos(event)
            if gpos is None:
                return False
            return self._finish(gpos, self._time_ms(event))
        if etype == QEvent.Type.TouchCancel and self._pressed:
            self._pressed = False
            self.swipe.cancel()
            self.target.move(self._origin)
        return False

    def _finish(self, pos: QPointF, timestamp_ms: float) -> bool:
        was_active = self.swipe.active
        dismiss = self.swipe.release(pos.x(), pos.y(), timestamp_ms)
        self._pressed = False
        if dismiss:
            self._completed = True
            self.on_dismiss()
            return True
        if was_active:
            self.target.move(self._origin)
            return True
        return False


class BottomSheetController(QObject):
    """Mobile presentation controller for one dialog/panel."""

    def __init__(
        self,
        dialog: QDialog,
        *,
        prefix: str = "sw",
        title: str = "",
        theme: ThemeName = "light",
        on_dismiss: Callable[[], None] | None = None,
        root_layout: QVBoxLayout | None = None,
        insert_index: int = 0,
        min_hit_px: int = 44,
    ) -> None:
        super().__init__(dialog)
        self.dialog = dialog
        self.prefix = prefix
        self.title = title
        self.theme = theme
        self.on_dismiss = on_dismiss or dialog.reject
        self.root_layout = root_layout
        self.insert_index = insert_index
        self.min_hit_px = max(44, int(min_hit_px))
        self.chrome: SheetChrome | None = None
        self._mobile_active = False
        self._frameless_modified = False
        self._drag_origin = QPoint()
        self._drag_widget: QWidget | None = None
        self._swipe = SwipeDownTracker()
        self._clock: Callable[[], float] = lambda: time.monotonic() * 1000.0
        self._no_drag_names: frozenset[str] = frozenset()
        self._attached_widgets: list[QWidget] = []
        self._pressed = False
        self._anim: object | None = None
        self.last_geometry: tuple[int, int, int, int] | None = None

    @property
    def mobile_active(self) -> bool:
        """True while this dialog is presented as a mobile bottom sheet."""
        return self._mobile_active

    @property
    def swipe(self) -> SwipeDownTracker:
        """The distance/velocity tracker for the current sink gesture."""
        return self._swipe

    def set_clock(self, clock: Callable[[], float]) -> None:
        """Inject a millisecond clock for deterministic gesture tests."""
        self._clock = clock

    def clock_ms(self) -> float:
        """Milliseconds used for synthetic/real gesture timing."""
        return float(self._clock())

    def apply_theme(self, theme: ThemeName) -> None:
        self.theme = theme
        if self.chrome is not None:
            self.chrome.apply_theme(theme)

    def ensure_chrome(self) -> SheetChrome:
        """Create and insert the mobile chrome on first use."""
        if self.chrome is not None:
            return self.chrome
        chrome = SheetChrome(
            prefix=self.prefix,
            title=self.title,
            theme=self.theme,
            min_hit_px=self.min_hit_px,
            parent=self.dialog,
        )
        self.chrome = chrome
        if self.root_layout is not None:
            self.root_layout.insertWidget(self.insert_index, chrome)
        else:
            chrome.setParent(self.dialog)
        chrome.close_button.clicked.connect(self.dismiss)
        self.attach_swipe_widget(chrome.grip)
        self.attach_swipe_widget(chrome.header)
        self.attach_swipe_widget(chrome.title_label)
        return chrome

    def attach_swipe_widget(
        self,
        widget: QWidget,
        *,
        no_drag: tuple[str, ...] = (),
    ) -> None:
        """Route downward swipes on ``widget`` to the sheet dismiss gesture."""
        if widget in self._attached_widgets:
            return
        self._attached_widgets.append(widget)
        if no_drag:
            self._no_drag_names = frozenset(self._no_drag_names | set(no_drag))
        try:
            widget.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        except Exception:  # pragma: no cover - defensive
            pass
        widget.installEventFilter(self)

    def _is_no_drag_target(self, watched: QWidget) -> bool:
        if not self._no_drag_names:
            return False
        chain = _chain(watched, self.dialog)
        return any(w.objectName() in self._no_drag_names for w in chain[:1])

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if not self._mobile_active or obj not in self._attached_widgets:
            return False
        if not isinstance(obj, QWidget):
            return False
        etype = event.type()
        if etype == QEvent.Type.MouseButtonPress:
            mouse = event
            if not isinstance(mouse, QMouseEvent) or mouse.button() != Qt.MouseButton.LeftButton:
                return False
            if self._is_no_drag_target(obj):
                return False
            self._begin_swipe(obj, mouse.globalPosition(), self._time_from_event(mouse))
            return False
        if etype == QEvent.Type.MouseMove and self._pressed:
            mouse = event
            if not isinstance(mouse, QMouseEvent):
                return False
            if not (mouse.buttons() & Qt.MouseButton.LeftButton):
                self._end_swipe(mouse.globalPosition(), self._time_from_event(mouse))
                return False
            return self._move_swipe(mouse.globalPosition(), self._time_from_event(mouse))
        if etype == QEvent.Type.MouseButtonRelease and self._pressed:
            mouse = event
            if not isinstance(mouse, QMouseEvent):
                return False
            consumed = self._end_swipe(mouse.globalPosition(), self._time_from_event(mouse))
            return consumed
        if etype == QEvent.Type.TouchBegin:
            pos = _event_global_pos(event)
            if pos is not None and not self._is_no_drag_target(obj):
                self._begin_swipe(obj, pos, self._time_from_event(event))
            return False
        if etype == QEvent.Type.TouchUpdate and self._pressed:
            pos = _event_global_pos(event)
            if pos is None:
                return False
            return self._move_swipe(pos, self._time_from_event(event))
        if etype == QEvent.Type.TouchEnd and self._pressed:
            pos = _event_global_pos(event)
            if pos is None:
                return False
            return self._end_swipe(pos, self._time_from_event(event))
        if etype == QEvent.Type.TouchCancel and self._pressed:
            self._cancel_swipe()
        return False

    def _time_from_event(self, event: QEvent) -> float:
        ts = getattr(event, "timestamp", None)
        if callable(ts):
            try:
                value = float(ts())
                if value > 0:
                    return value
            except Exception:  # pragma: no cover - defensive
                pass
        return self.clock_ms()

    def _begin_swipe(self, widget: QWidget, global_pos: QPointF, timestamp_ms: float) -> None:
        self._pressed = True
        self._drag_widget = widget
        self._drag_origin = self.dialog.pos()
        self._swipe.press(global_pos.x(), global_pos.y(), timestamp_ms)
        if isinstance(widget, SheetGrip):
            widget.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _move_swipe(self, global_pos: QPointF, timestamp_ms: float) -> bool:
        active = self._swipe.move(global_pos.x(), global_pos.y(), timestamp_ms)
        if not active:
            return False
        dy = max(0.0, self._swipe.distance)
        self.dialog.move(self._drag_origin.x(), self._drag_origin.y() + int(round(dy)))
        return True

    def _end_swipe(self, global_pos: QPointF, timestamp_ms: float) -> bool:
        was_active = self._swipe.active
        dismiss = self._swipe.release(global_pos.x(), global_pos.y(), timestamp_ms)
        self._pressed = False
        widget = self._drag_widget
        self._drag_widget = None
        if isinstance(widget, SheetGrip):
            widget.setCursor(Qt.CursorShape.OpenHandCursor)
        if dismiss:
            self.dismiss()
            return True
        if was_active:
            self.dialog.move(self._drag_origin)
            return True
        return False

    def _cancel_swipe(self) -> None:
        self._swipe.cancel()
        self._pressed = False
        widget = self._drag_widget
        self._drag_widget = None
        if isinstance(widget, SheetGrip):
            widget.setCursor(Qt.CursorShape.OpenHandCursor)
        self.dialog.move(self._drag_origin)

    def dismiss(self) -> None:
        """Invoke the close/dismiss callback for the sheet."""
        self.on_dismiss()

    def prepare_window(self, mobile: bool) -> None:
        """Set or clear the frameless mobile flag before the dialog is shown."""
        dialog = self.dialog
        flags = dialog.windowFlags()
        is_frameless = bool(flags & Qt.WindowType.FramelessWindowHint)
        if mobile:
            if not is_frameless:
                dialog.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
                self._frameless_modified = True
            dialog.setProperty("_swMobileSheet", True)
            dialog.setProperty("_sw_mobile_sheet", True)
        else:
            dialog.setProperty("_swMobileSheet", False)
            dialog.setProperty("_sw_mobile_sheet", False)
            if self._frameless_modified and is_frameless:
                dialog.setWindowFlag(Qt.WindowType.FramelessWindowHint, False)
                self._frameless_modified = False
        self._mobile_active = mobile
        if self.chrome is not None:
            self.chrome.setVisible(mobile)

    def present(
        self,
        viewport_bounds: tuple[int, int, int, int],
        *,
        full_screen: bool = False,
        desired_width: int | None = None,
        desired_height: int | None = None,
        bottom_inset: int = 0,
    ) -> tuple[int, int, int, int]:
        """Prepare chrome, window flags, geometry and touch targets."""
        dialog = self.dialog
        chrome = self.ensure_chrome()
        self.prepare_window(True)
        chrome.show()
        geometry = bottom_sheet_geometry(
            viewport_bounds,
            desired_width=desired_width,
            desired_height=desired_height,
            full_screen=full_screen,
            bottom_inset=bottom_inset,
        )
        _x, _y, w, h = geometry
        _max_x, _max_y, _max_w, max_h = bottom_sheet_geometry(
            viewport_bounds,
            full_screen=True,
            bottom_inset=bottom_inset,
        )
        dialog.setProperty("_swMobileFullscreen", bool(full_screen))
        dialog.setFixedWidth(w)
        dialog.setMinimumHeight(0)
        dialog.setMaximumHeight(max_h)
        min_hint_h = dialog.minimumSizeHint().height()
        resolved_h = min(max_h, max(h, min_hint_h))
        resolved_y = geometry[1]
        if not full_screen:
            resolved_y -= resolved_h - h
        resolved_geometry = (geometry[0], resolved_y, w, resolved_h)
        dialog.resize(w, resolved_h)
        dialog.move(resolved_geometry[0], resolved_geometry[1])
        apply_mobile_touch_targets(dialog, self.min_hit_px)
        self.last_geometry = resolved_geometry
        return resolved_geometry

    def after_show(self, *, animate: bool = False) -> None:
        """Re-assert the final geometry after the platform window exists."""
        if not self._mobile_active or self.last_geometry is None:
            return
        x, y, w, h = self.last_geometry
        self.dialog.resize(w, h)
        self.dialog.move(x, y)
        if animate and QApplication.platformName() != "offscreen":
            self._slide_in(x, y, w, h)
        self.dialog.setFocus(Qt.FocusReason.OtherFocusReason)

    def _slide_in(self, x: int, y: int, w: int, h: int) -> None:
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation

        anim = QPropertyAnimation(self.dialog, b"pos", self)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(QPoint(x, y + h))
        anim.setEndValue(QPoint(x, y))
        anim.start()
        self._anim = anim

    def hide_chrome(self) -> None:
        if self.chrome is not None:
            self.chrome.setVisible(False)


class AdaptiveDialog(QDialog):
    """QDialog base that swaps in a bottom sheet on compact mobile viewports."""

    def __init__(
        self,
        parent: QWidget | None = None,
        flags: Qt.WindowType = Qt.WindowType.Dialog,
    ) -> None:
        super().__init__(parent, flags)
        self._sheet_controller: BottomSheetController | None = None
        self._sheet_prefix = "sw"
        self._sheet_title = ""
        self._sheet_theme: ThemeName = "light"
        self._sheet_on_dismiss: Callable[[], None] | None = None
        self._sheet_full_screen: bool | None = None
        self._sheet_root_layout: QVBoxLayout | None = None
        self._sheet_wrapper: MobileScrollWrapper | None = None
        self._sheet_natural_height = 0
        self._sheet_mobile = False
        self._sheet_configured = False
        self._sheet_desired_width: int | None = None
        self._sheet_desired_height: int | None = None
        self._sheet_bottom_inset = 0
        self._sheet_bounds: tuple[int, int, int, int] | None = None

    def configure_mobile_sheet(
        self,
        *,
        prefix: str,
        title: str,
        theme: ThemeName | None = None,
        on_dismiss: Callable[[], None] | None = None,
        full_screen: bool | None = None,
        desired_width: int | None = None,
        desired_height: int | None = None,
        root_layout: QVBoxLayout | None = None,
    ) -> None:
        """Store the mobile-sheet configuration and adapt immediately."""
        layout = root_layout
        candidate = self.layout()
        if layout is None and isinstance(candidate, QVBoxLayout):
            layout = candidate
        self._sheet_prefix = prefix
        self._sheet_title = title
        self._sheet_theme = theme or infer_theme_name(self.parentWidget())
        self._sheet_on_dismiss = on_dismiss
        self._sheet_full_screen = full_screen
        self._sheet_root_layout = layout
        self._sheet_desired_width = desired_width
        self._sheet_desired_height = desired_height
        self._sheet_configured = True
        self._sheet_natural_height = max(self.sizeHint().height(), 160)
        self._sync_mobile_presentation()

    def _controller(self) -> BottomSheetController:
        if self._sheet_controller is None:
            self._sheet_controller = BottomSheetController(
                self,
                prefix=self._sheet_prefix,
                title=self._sheet_title,
                theme=self._sheet_theme,
                on_dismiss=self._sheet_on_dismiss,
                root_layout=self._sheet_root_layout,
                insert_index=0,
                min_hit_px=44,
            )
            self._sheet_controller.setParent(self)
        return self._sheet_controller

    def _sync_mobile_presentation(self) -> bool:
        if not self._sheet_configured:
            return False
        bounds = dialog_viewport_bounds(self)
        self._sheet_bounds = bounds
        _bx, _by, bw, bh = bounds
        mobile = is_mobile_viewport(bw, bh, self)
        self._sheet_mobile = mobile
        controller = self._controller()
        if not mobile:
            controller.prepare_window(False)
            if self._sheet_wrapper is not None and self._sheet_wrapper.wrapped:
                self._sheet_wrapper.unwrap()
            restore_mobile_typography(self)
            return False

        controller.apply_theme(self._sheet_theme)
        if self._sheet_root_layout is None:
            return False
        if self._sheet_wrapper is None:
            self._sheet_wrapper = MobileScrollWrapper(
                self,
                self._sheet_root_layout,
                prefix=self._sheet_prefix,
                theme=self._sheet_theme,
                insert_index=1,
            )
        chrome = controller.ensure_chrome()
        # Chrome is inserted at index 0 (before content), so the scroll area
        # goes after it.
        if self._sheet_wrapper.scroll is None or not self._sheet_wrapper.wrapped:
            self._sheet_wrapper.insert_index = self._sheet_root_layout.indexOf(chrome) + 1
            self._sheet_wrapper.wrap()
        chrome.show()
        controller.prepare_window(True)
        compact_mobile_typography(self)
        polish_surface_buttons(self)
        layout = self.layout()
        if layout is not None:
            layout.activate()
        chrome_h = chrome.sizeHint().height()
        measured_content_h = self._sheet_desired_height or self._sheet_natural_height
        scroll_w = self._sheet_wrapper.scroll if self._sheet_wrapper is not None else None
        inner_content = scroll_w.widget() if scroll_w is not None else None
        if inner_content is not None:
            sheet_inner_w = max(200, bw - 2 * BOTTOM_SHEET_SIDE_MARGIN - 12)
            inner_lay = inner_content.layout()
            if inner_lay is not None:
                inner_lay.activate()
            hfw = inner_content.heightForWidth(sheet_inner_w)
            if hfw > 0:
                measured_content_h = max(measured_content_h, hfw + 12)
            else:
                measured_content_h = max(measured_content_h, inner_content.sizeHint().height() + 12)
        available_h = max(1, bh - sheet_top_inset(bh) - BOTTOM_SHEET_BOTTOM_MARGIN)
        full = self._sheet_full_screen
        if full is None:
            full = (measured_content_h + chrome_h) >= int(available_h * 0.68)
        desired = None if full else measured_content_h + chrome_h
        controller.present(
            bounds,
            full_screen=bool(full),
            desired_width=self._sheet_desired_width,
            desired_height=desired,
            bottom_inset=max(self._sheet_bottom_inset, keyboard_bottom_inset(self)),
        )
        pin_text_ink_deep(self, theme=self._sheet_theme)
        install_mobile_scroll_handlers(self)
        return True

    def _mobile_after_show(self) -> None:
        if self._sheet_mobile and self._sheet_controller is not None:
            self._sheet_controller.after_show(animate=True)
            install_mobile_scroll_handlers(self)

    def show(self) -> None:  # noqa: N802 - Qt API
        if self._sheet_configured:
            self._sync_mobile_presentation()
        super().show()
        self._mobile_after_show()

    def showEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        if (
            self._sheet_configured
            and self._sheet_controller is not None
            and self._sheet_mobile
            and not self._sheet_controller.mobile_active
        ):
            self._sync_mobile_presentation()
        super().showEvent(event)  # type: ignore[arg-type]

    def keyPressEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        if (
            self._sheet_mobile
            and event.type() == QEvent.Type.KeyPress
            and getattr(event, "key", lambda: None)() in (Qt.Key.Key_Back, Qt.Key.Key_Escape)
        ):
            event.accept()
            self.reject()
            return
        super().keyPressEvent(event)  # type: ignore[arg-type]

    def close_or_reject(self) -> None:
        """Dismiss the dialog through its reject path (marks notices seen)."""
        self.reject()
