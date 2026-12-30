# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""QPalette themes for the native Qt shell."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPalette, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QLineEdit,
    QMenu,
    QMenuBar,
    QRadioButton,
    QScrollArea,
    QTabBar,
    QWidget,
)

__all__ = [
    "AQUA_COLORS",
    "DARK_COLORS",
    "DARK_THEMES",
    "FRUTIGER_AERO_COLORS",
    "HIGH_CONTRAST_COLORS",
    "LIGHT_COLORS",
    "LUNA_COLORS",
    "THEME_NAMES",
    "ThemeColors",
    "ThemeName",
    "WIN98_COLORS",
    "WCAG_AA_NON_TEXT",
    "WCAG_AA_TEXT",
    "apply_native_theme",
    "build_palette",
    "clear_rest_face",
    "colors_for",
    "contrast_ratio",
    "detect_system_theme",
    "format_shortcut",
    "install_drag_scroll",
    "install_hover_deep",
    "is_dark_theme",
    "palette_with",
    "pin_text_ink",
    "pin_text_ink_deep",
    "resolve_theme_name",
    "scrollbar_stylesheet",
    "set_rest_face",
    "theme_pick",
]

ThemeName = Literal[
    "light",
    "dark",
    "high_contrast",
    "frutiger_aero",
    "win98",
    "luna",
    "aqua",
]

THEME_NAMES: Final[tuple[ThemeName, ...]] = (
    "light",
    "dark",
    "high_contrast",
    "frutiger_aero",
    "win98",
    "luna",
    "aqua",
)

#: WCAG 2.1 AA minimum contrast for normal-size text.
WCAG_AA_TEXT: Final[float] = 4.5
#: WCAG 2.1 AA minimum contrast for large text and UI boundaries.
WCAG_AA_NON_TEXT: Final[float] = 3.0

DARK_THEMES: Final[frozenset[str]] = frozenset({"dark", "high_contrast"})

_LEGACY_THEME_ALIASES: Final[dict[str, ThemeName]] = {
    "warm_paper": "light",
    "warm-paper": "light",
    "warm paper": "light",
    "warm": "light",
    "paper": "light",
    "slate": "dark",
    "frutiger-aero": "frutiger_aero",
    "frutiger aero": "frutiger_aero",
    "win-98": "win98",
    "classic 98": "win98",
    "classic_98": "win98",
    "win_98": "win98",
    "high-contrast": "high_contrast",
    "high contrast": "high_contrast",
    "contrast": "high_contrast",
}


def is_dark_theme(theme: str) -> bool:
    """True for dark-surface themes (dark, high_contrast)."""
    return theme in DARK_THEMES


def detect_system_theme() -> ThemeName:
    """Return ``"dark"`` when the OS colour scheme is dark, else ``"light"``."""
    try:
        hints = QGuiApplication.styleHints()
        if hints is not None and hints.colorScheme() == Qt.ColorScheme.Dark:
            return "dark"
    except Exception:
        pass
    return "light"


def resolve_theme_name(name: str) -> ThemeName:
    """Resolve an arbitrary theme string (including ``"system"``) to a :data:`ThemeName`."""
    raw = name.strip().lower() if name else ""
    if raw in ("system", "auto", "system (auto)"):
        return detect_system_theme()
    key = raw.replace("_", " ")
    if raw in THEME_NAMES:
        return cast(ThemeName, raw)
    if raw in _LEGACY_THEME_ALIASES:
        return _LEGACY_THEME_ALIASES[raw]
    if key in _LEGACY_THEME_ALIASES:
        return _LEGACY_THEME_ALIASES[key]
    return "dark" if is_dark_theme(raw) else "light"


def theme_pick(mapping: Mapping[Any, str], theme: str) -> str:
    """Resolve ``theme`` in a theme lookup table with light/dark fallback."""
    resolved = resolve_theme_name(theme)
    if resolved in mapping:
        return mapping[resolved]
    return mapping["dark" if is_dark_theme(resolved) else "light"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ThemeColors:
    """The hex values one theme paints with - one field per QPalette role."""

    window: str
    window_text: str
    base: str
    alternate_base: str
    text: str
    button: str
    button_text: str
    bright_text: str
    highlight: str
    highlighted_text: str
    link: str
    accent: str
    placeholder_text: str
    tool_tip_base: str
    tool_tip_text: str
    light: str
    midlight: str
    mid: str
    dark: str
    shadow: str
    disabled_text: str


LIGHT_COLORS: Final[ThemeColors] = ThemeColors(
    window="#f7f7f5",
    window_text="#18181b",
    base="#ffffff",
    alternate_base="#fafaf8",
    text="#18181b",
    button="#ffffff",
    button_text="#18181b",
    bright_text="#ffffff",
    highlight="#e8f0fe",
    highlighted_text="#1e3a8a",
    link="#1d4ed8",
    accent="#1d4ed8",
    placeholder_text="#52525b",
    tool_tip_base="#f1f1ee",
    tool_tip_text="#18181b",
    light="#ffffff",
    midlight="#f1f1ee",
    mid="#d4d4d8",
    dark="#6e6e78",
    shadow="#18181b",
    disabled_text="#5e5e67",
)

DARK_COLORS: Final[ThemeColors] = ThemeColors(
    window="#1e1f22",
    window_text="#dfe1e5",
    base="#1e1f22",
    alternate_base="#25272c",
    text="#dfe1e5",
    button="#30333b",
    button_text="#dfe1e5",
    bright_text="#ffffff",
    highlight="#2e436e",
    highlighted_text="#ffffff",
    link="#a9c7ff",
    accent="#548af7",
    placeholder_text="#b0b7c3",
    tool_tip_base="#26282e",
    tool_tip_text="#dfe1e5",
    light="#4a4f5a",
    midlight="#3b3f49",
    mid="#34373e",
    dark="#101113",
    shadow="#000000",
    disabled_text="#b0b7c3",
)

HIGH_CONTRAST_COLORS: Final[ThemeColors] = ThemeColors(
    window="#000000",
    window_text="#ffffff",
    base="#000000",
    alternate_base="#0e0e0e",
    text="#ffffff",
    button="#141414",
    button_text="#ffffff",
    bright_text="#ffffff",
    highlight="#f59e0b",
    highlighted_text="#000000",
    link="#f59e0b",
    accent="#f59e0b",
    placeholder_text="#d4d4d4",
    tool_tip_base="#141414",
    tool_tip_text="#ffffff",
    light="#ffffff",
    midlight="#2a2a2a",
    mid="#666666",
    dark="#000000",
    shadow="#000000",
    disabled_text="#8a8a8a",
)

FRUTIGER_AERO_COLORS: Final[ThemeColors] = ThemeColors(
    window="#c6e2f0",
    window_text="#123750",
    base="#fafdff",
    alternate_base="#f0f9fd",
    text="#123750",
    button="#d2f0fa",
    button_text="#123750",
    bright_text="#ffffff",
    highlight="#def2fc",
    highlighted_text="#123750",
    link="#0a4d6e",
    accent="#0082be",
    placeholder_text="#2e5a76",
    tool_tip_base="#fafdff",
    tool_tip_text="#123750",
    light="#ffffff",
    midlight="#e8f5fc",
    mid="#b8e4f5",
    dark="#3f7896",
    shadow="#123750",
    disabled_text="#2e5a76",
)

WIN98_COLORS: Final[ThemeColors] = ThemeColors(
    window="#c0c0c0",
    window_text="#000000",
    base="#ffffff",
    alternate_base="#f5f5f5",
    text="#000000",
    button="#c0c0c0",
    button_text="#000000",
    bright_text="#ffffff",
    highlight="#dedef0",
    highlighted_text="#000080",
    link="#000080",
    accent="#000080",
    placeholder_text="#3a3a3a",
    tool_tip_base="#ffffff",
    tool_tip_text="#000000",
    light="#ffffff",
    midlight="#d8d8d8",
    mid="#808080",
    dark="#404040",
    shadow="#000000",
    disabled_text="#5a5a5a",
)

LUNA_COLORS: Final[ThemeColors] = ThemeColors(
    window="#ece9d8",
    window_text="#000000",
    base="#ffffff",
    alternate_base="#faf8f0",
    text="#000000",
    button="#f3f1e4",
    button_text="#000000",
    bright_text="#ffffff",
    highlight="#e1ebfc",
    highlighted_text="#1556c5",
    link="#1556c5",
    accent="#1556c5",
    placeholder_text="#4a4a3e",
    tool_tip_base="#ffffff",
    tool_tip_text="#000000",
    light="#ffffff",
    midlight="#f3f1e4",
    mid="#c0bba6",
    dark="#6b6550",
    shadow="#000000",
    disabled_text="#4a4a3e",
)

AQUA_COLORS: Final[ThemeColors] = ThemeColors(
    window="#ececec",
    window_text="#141923",
    base="#fafafc",
    alternate_base="#f2f4f8",
    text="#141923",
    button="#e0e4ec",
    button_text="#141923",
    bright_text="#ffffff",
    highlight="#dfecfc",
    highlighted_text="#0066cc",
    link="#004c99",
    accent="#0066cc",
    placeholder_text="#4a5362",
    tool_tip_base="#fafafc",
    tool_tip_text="#141923",
    light="#ffffff",
    midlight="#e0e4ec",
    mid="#aaacb6",
    dark="#626b7a",
    shadow="#141923",
    disabled_text="#4a5362",
)

_COLORS_BY_THEME: Final[dict[ThemeName, ThemeColors]] = {
    "light": LIGHT_COLORS,
    "dark": DARK_COLORS,
    "high_contrast": HIGH_CONTRAST_COLORS,
    "frutiger_aero": FRUTIGER_AERO_COLORS,
    "win98": WIN98_COLORS,
    "luna": LUNA_COLORS,
    "aqua": AQUA_COLORS,
}

#: Text roles the disabled group paints with a muted colour instead.
_DISABLED_TEXT_ROLES: Final[tuple[QPalette.ColorRole, ...]] = (
    QPalette.ColorRole.WindowText,
    QPalette.ColorRole.Text,
    QPalette.ColorRole.ButtonText,
    QPalette.ColorRole.PlaceholderText,
    QPalette.ColorRole.Link,
)


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG 2.1 contrast ratio between two ``#rrggbb`` (or ``#rgb``) colours."""
    fg = _rel_luminance(foreground)
    bg = _rel_luminance(background)
    hi, lo = max(fg, bg), min(fg, bg)
    return (hi + 0.05) / (lo + 0.05)


def _rel_luminance(color: str) -> float:
    hexv = color.lstrip("#")
    if len(hexv) == 3:
        hexv = "".join(ch * 2 for ch in hexv)
    ch = [int(hexv[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in ch]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def colors_for(theme: ThemeName) -> ThemeColors:
    """Return the ``ThemeColors`` palette for ``theme``."""
    return _COLORS_BY_THEME.get(theme, LIGHT_COLORS)


def format_shortcut(chord: str, *, mac: bool | None = None) -> str:
    """Format a keyboard shortcut string for the current OS (Cmd on macOS, Ctrl elsewhere)."""
    is_mac = (sys.platform == "darwin") if mac is None else mac
    if is_mac:
        return chord.replace("Ctrl+", "Cmd+").replace("Mod+", "Cmd+")
    return chord.replace("Mod+", "Ctrl+")


def _role_colors(colors: ThemeColors) -> dict[QPalette.ColorRole, str]:
    """Map every palette role the shell paints to its hex value."""
    return {
        QPalette.ColorRole.Window: colors.window,
        QPalette.ColorRole.WindowText: colors.window_text,
        QPalette.ColorRole.Base: colors.base,
        QPalette.ColorRole.AlternateBase: colors.alternate_base,
        QPalette.ColorRole.Text: colors.text,
        QPalette.ColorRole.Button: colors.button,
        QPalette.ColorRole.ButtonText: colors.button_text,
        QPalette.ColorRole.BrightText: colors.bright_text,
        QPalette.ColorRole.Highlight: colors.highlight,
        QPalette.ColorRole.HighlightedText: colors.highlighted_text,
        QPalette.ColorRole.Link: colors.link,
        QPalette.ColorRole.Accent: colors.accent,
        QPalette.ColorRole.PlaceholderText: colors.placeholder_text,
        QPalette.ColorRole.ToolTipBase: colors.tool_tip_base,
        QPalette.ColorRole.ToolTipText: colors.tool_tip_text,
        QPalette.ColorRole.Light: colors.light,
        QPalette.ColorRole.Midlight: colors.midlight,
        QPalette.ColorRole.Mid: colors.mid,
        QPalette.ColorRole.Dark: colors.dark,
        QPalette.ColorRole.Shadow: colors.shadow,
    }


_COLOR_GROUPS: Final[tuple[QPalette.ColorGroup, ...]] = (
    QPalette.ColorGroup.Active,
    QPalette.ColorGroup.Inactive,
    QPalette.ColorGroup.Disabled,
)
_BASE_PALETTE_CACHE: dict[ThemeName, QPalette] = {}


def _cached_base_palette(theme: ThemeName) -> QPalette:
    """Return the shared immutable base palette for ``theme``."""
    resolved = resolve_theme_name(theme)
    cached = _BASE_PALETTE_CACHE.get(resolved)
    if cached is not None:
        return cached
    colors = colors_for(resolved)
    palette = QPalette()
    roles = _role_colors(colors)
    for group in _COLOR_GROUPS:
        for role, value in roles.items():
            palette.setColor(group, role, QColor(value))
    muted = QColor(colors.disabled_text)
    for role in _DISABLED_TEXT_ROLES:
        palette.setColor(QPalette.ColorGroup.Disabled, role, muted)
    _BASE_PALETTE_CACHE[resolved] = palette
    return palette


def build_palette(theme: ThemeName = "light") -> QPalette:
    """A palette carrying ``theme``'s colours in every color group.

    Every role the shell paints is set explicitly, so the result does not
    depend on whatever default palette the platform hands out. The disabled
    group keeps the theme's surfaces and mutes the text roles.
    """
    return QPalette(_cached_base_palette(theme))


def palette_with(
    theme: ThemeName, recolour: Mapping[QPalette.ColorRole, str]
) -> QPalette:
    """The theme's palette with a few named roles repainted.

    A dialog that needs one accent the theme does not carry (the primary
    button of a form, the border of a preview pane) asks for it here instead
    of writing a stylesheet. The named roles override the theme in every
    color group, except that text roles keep the theme's muted colour in the
    disabled group so a disabled widget does not paint full-contrast text.
    """
    palette = build_palette(theme)
    muted = QColor(colors_for(theme).disabled_text)
    for role, value in recolour.items():
        color = QColor(value)
        palette.setColor(QPalette.ColorGroup.Active, role, color)
        palette.setColor(QPalette.ColorGroup.Inactive, role, color)
        if role in _DISABLED_TEXT_ROLES:
            palette.setColor(QPalette.ColorGroup.Disabled, role, muted)
        else:
            palette.setColor(QPalette.ColorGroup.Disabled, role, color)
    return palette


def scrollbar_stylesheet(theme: ThemeName = "light", *, large_handle: bool = False) -> str:
    """Theme-aware QScrollBar styling with clear thumb contrast across all themes."""
    # Handles step at least 3:1 against their tracks (WCAG 1.4.11); hover and
    # pressed states step further so the pointer target stays obvious.
    styles: dict[str, tuple[str, str, str, str, str]] = {
        "light": ("#f1f1ee", "#83838d", "#6e6e78", "#52525b", "#d4d4d8"),
        "dark": ("#18191c", "#8a93a2", "#b0b7c3", "#dfe1e5", "#3c4049"),
        "high_contrast": ("#0a0a0a", "#d4d4d4", "#f59e0b", "#ffffff", "#d4d4d4"),
        "frutiger_aero": ("#e8f5fc", "#3f7896", "#2e5a76", "#123750", "#87c3e1"),
        "win98": ("#d4d0c8", "#5a5a5a", "#303030", "#000000", "#808080"),
        "luna": ("#f3f1e4", "#6b6550", "#4a4a3e", "#000000", "#a09d8c"),
        "aqua": ("#f2f4f8", "#626b7a", "#4a5362", "#141923", "#aaacb6"),
    }
    track, thumb, hover, pressed, border = styles.get(theme, styles["light"])
    if large_handle:
        width_px, handle_px, radius_px, margin_px = 20, 72, 6, 3
    else:
        width_px, handle_px, radius_px, margin_px = 12, 32, 4, 2
    return "\n".join(
        (
            f"QScrollBar:vertical {{ background: {track}; width: {width_px}px; margin: 0px;"
            f" border-left: 1px solid {border}; }}",
            f"QScrollBar::handle:vertical {{ background: {thumb}; min-height: {handle_px}px;"
            f" border-radius: {radius_px}px; margin: {margin_px}px; }}",
            f"QScrollBar::handle:vertical:hover {{ background: {hover}; }}",
            f"QScrollBar::handle:vertical:pressed {{ background: {pressed}; }}",
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }",
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical"
            " { background: transparent; }",
            f"QScrollBar:horizontal {{ background: {track}; height: {width_px}px; margin: 0px;"
            f" border-top: 1px solid {border}; }}",
            f"QScrollBar::handle:horizontal {{ background: {thumb}; min-width: {handle_px}px;"
            f" border-radius: {radius_px}px; margin: {margin_px}px; }}",
            f"QScrollBar::handle:horizontal:hover {{ background: {hover}; }}",
            f"QScrollBar::handle:horizontal:pressed {{ background: {pressed}; }}",
            "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }",
            "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal"
            " { background: transparent; }",
        )
    )


def native_menu_stylesheet(theme: ThemeName = "light") -> str:
    """Theme-safe stylesheet for native QMenu popups (e.g. QLineEdit right-click).

    Prevents dark-mode OS defaults from painting light text onto a light QMenu
    surface when the app uses the Light theme.
    """
    from solidwriting.ui.ui_tokens import tokens_for

    t = tokens_for(theme)
    return (
        f"QMenu {{ background-color: {t.surface_card}; color: {t.ink_primary}; "
        f"border: 1px solid {t.border_strong}; border-radius: 6px; padding: 4px; }}"
        f"QMenu::item {{ color: {t.ink_primary}; padding: 5px 18px 5px 10px; border-radius: 4px; }}"
        f"QMenu::item:selected {{ background-color: {t.accent_subtle}; color: {t.ink_primary}; }}"
        f"QMenu::item:disabled {{ color: {t.disabled_ink}; background-color: transparent; }}"
        f"QMenu::separator {{ height: 1px; background: {t.border_subtle}; margin: 4px 6px; }}"
    )


class _NativeMenuThemeFilter(QObject):
    """Apply theme-safe QMenu styling per-popup without setting a global QApp stylesheet.

    Setting ``QApplication.setStyleSheet`` switches the entire application into
    ``QStyleSheetStyle``, breaking pure-palette inheritance across dialogs.
    Styling each ``QMenu`` on polish/show keeps native right-click menus legible
    in Light and Dark themes while leaving ``QApplication.styleSheet()`` empty.
    """

    def __init__(self, theme: ThemeName = "light") -> None:
        super().__init__()
        self._theme: ThemeName = theme
        self._qss: str = native_menu_stylesheet(theme)

    def set_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        self._qss = native_menu_stylesheet(theme)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: ANN201
        if isinstance(watched, QMenu) and event.type() in (
            QEvent.Type.Polish,
            QEvent.Type.Show,
        ):
            if not watched.styleSheet() or watched.property("_sw_menu_qss_applied"):
                watched.setStyleSheet(self._qss)
                watched.setProperty("_sw_menu_qss_applied", True)
        return False


_NATIVE_MENU_FILTER: _NativeMenuThemeFilter | None = None


def apply_native_theme(app: QApplication, theme: ThemeName = "light") -> None:
    """Make ``theme``'s palette the application-wide default.

    Widgets with no stylesheet and no palette of their own resolve through
    this one, which is how a native dialog knows its background colour.
    """
    global _NATIVE_MENU_FILTER
    current_key = int(app.palette().cacheKey())
    if (
        app.property("_sw_native_theme") == theme
        and app.property("_sw_native_palette_cache_key") == current_key
    ):
        return
    palette = build_palette(theme)
    app.setPalette(palette)
    if _NATIVE_MENU_FILTER is None:
        _NATIVE_MENU_FILTER = _NativeMenuThemeFilter(theme)
        app.installEventFilter(_NATIVE_MENU_FILTER)
    else:
        _NATIVE_MENU_FILTER.set_theme(theme)
    app.setProperty("_sw_native_theme", theme)
    app.setProperty("_sw_native_palette_cache_key", int(app.palette().cacheKey()))


# The roles QWindows11Style reads when it paints a native control's label/text.
_TEXT_INK_ROLES: Final[tuple[QPalette.ColorRole, ...]] = (
    QPalette.ColorRole.ButtonText,
    QPalette.ColorRole.WindowText,
    QPalette.ColorRole.Text,
)

_PINNED_CONTROL_TYPES: Final[tuple[type[QWidget], ...]] = (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QMenuBar,
    QMenu,
    QAbstractSpinBox,
    QGroupBox,
    QTabBar,
    QLineEdit,
)

# "this widget's ink was pinned here" marker, so a live Light/Dark switch can
# find the widgets it froze again without touching the ones that chose their own.
_INK_PIN_MARK: Final[str] = "_swInkPinned"


def _resolve_role_mask(role: QPalette.ColorRole) -> int:
    """The resolve-mask bits one ``QPalette`` role owns (one bit per group)."""
    probe = QPalette()
    probe.setColor(role, QColor("#010203"))
    return probe.resolveMask()


_ROLE_RESOLVE_MASK: Final[dict[QPalette.ColorRole, int]] = {
    role: _resolve_role_mask(role) for role in _TEXT_INK_ROLES
}


def pin_text_ink(widget: QWidget, *, theme: ThemeName | None = None) -> bool:
    """Stop a native control deriving a white label on the light theme.

    ``QWindows11Style`` paints the label of native buttons, combos, menu bars,
    group boxes, and inputs WHITE unless ``ButtonText``/``WindowText``/``Text``
    are set EXPLICITLY on that widget's own palette: the resolve-mask only
    honours the roles it finds set, and everything inherited is discarded.

    Only these text roles are pinned: a full theme palette would clobber the
    accents a dialog sets on purpose. A control that already names one of the
    roles, or that inherits a custom colour, is left alone. Returns True when
    the widget's palette was touched.
    """
    if theme is not None:
        ref_pal = _cached_base_palette(theme)
    else:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return False
        ref_pal = app.palette()
    pal = widget.palette()
    indicator_fixed = False
    if isinstance(widget, (QCheckBox, QRadioButton)):
        # QWindows11Style paints checked checkbox/radio indicators with Button
        # instead of Accent whenever Button is resolved on the widget's own
        # palette (which palette_with() sets). Clear Button from resolveMask
        # so checked indicators stay crisp blue in both Light and Dark themes.
        mask_before = pal.resolveMask()
        if mask_before & _BUTTON_ROLE_MASK:
            pal.setResolveMask(mask_before & ~_BUTTON_ROLE_MASK)
            indicator_fixed = True
    if not widget.property(_INK_PIN_MARK):
        mask = pal.resolveMask()
        for role in _TEXT_INK_ROLES:
            if mask & _ROLE_RESOLVE_MASK[role]:
                if indicator_fixed:
                    widget.setPalette(pal)
                return indicator_fixed  # the widget chose its own ink - never touch it
            if pal.color(QPalette.ColorGroup.Active, role) != ref_pal.color(
                QPalette.ColorGroup.Active, role
            ):
                if indicator_fixed:
                    widget.setPalette(pal)
                return indicator_fixed  # it inherits a custom ink from an ancestor
    for role in _TEXT_INK_ROLES:
        for group in _COLOR_GROUPS:
            pal.setColor(group, role, ref_pal.color(group, role))
    if isinstance(widget, (QLineEdit, QAbstractSpinBox)):
        pal.setColor(QPalette.ColorRole.Base, ref_pal.color(QPalette.ColorRole.Base))
        pal.setColor(QPalette.ColorRole.Window, ref_pal.color(QPalette.ColorRole.Window))
    widget.setPalette(pal)
    widget.setProperty(_INK_PIN_MARK, True)
    return True


def pin_text_ink_deep(root: QWidget, *, theme: ThemeName | None = None) -> int:
    """Pin the label ink of every native control under ``root``.

    Walked once after the shell or lazy pane/dialog is built and again after a
    live theme switch, because a pinned control stops inheriting and would
    otherwise keep the theme it was mounted with. Returns the number of
    controls pinned.
    """
    pinned = 0
    if isinstance(root, _PINNED_CONTROL_TYPES) and pin_text_ink(root, theme=theme):
        pinned += 1
    for widget in root.findChildren(QWidget):
        if isinstance(widget, _PINNED_CONTROL_TYPES) and pin_text_ink(widget, theme=theme):
            pinned += 1
    return pinned


# Pointer feedback Measured on the real strip (``probe_ribbon_face.py``): while ``QPalette::
# Button`` is only INHERITED the style paints a white chip at alpha 0.059, so on Light the
# face and the strip are BOTH #ffffff and there is nothing to see, while on Dark the chip
# already lifts the resting face to (51,53,56) and the design's ``#34373c`` hover ground only
# moves it by 4/255. Naming the role on the control's OWN palette flips the same style to an
# OPAQUE face (1400 of 2016 px land solid) - the same resolve-mask mechanism
# :func:`pin_text_ink` uses for the label. So the resting face is pinned to the control's OWN
# strip colour (Light: unchanged white; Dark: the chip flattened away) and Enter swaps in the

#: Hover ground for window buttons, per theme. The dialogs use the darker
#: ``#f1f3f4`` family, but the strip's resting band sits between the two, so
#: this tone still steps away from it in both themes.
_HOVER_FILL: Final[dict[ThemeName, str]] = {
    "light": "#ecece8",
    "dark": "#3b3f49",
    "high_contrast": "#262626",
    "frutiger_aero": "#b8e4f5",
    "win98": "#d8d8d8",
    "luna": "#e6e2cc",
    "aqua": "#cfd6e4",
}

# "this control is watched" - set on the widget, so a destroyed control takes
# its own state with it and re-running the install is a no-op.
_HOVER_ON_MARK: Final[str] = "_swHoverOn"

# "this control's resting face is this colour" - a hex string. A control whose
# resting face is NOT its strip (a checked ribbon tab, which sits one tone
# above the strip so it reads as open) names it here; anything that never does
# falls back to its own ``Window``, which is the strip for every ordinary
# control.
_REST_FACE_MARK: Final[str] = "_swRestFace"

_BUTTON_ROLE_MASK: Final[int] = _resolve_role_mask(QPalette.ColorRole.Button)


def _paint_button_face(widget: QWidget, color: QColor) -> None:
    """Put ``Button`` on ``widget``'s own palette and repaint the face."""
    pal = widget.palette()
    pal.setColor(QPalette.ColorRole.Button, color)
    widget.setPalette(pal)
    widget.update()


def _rest_face(widget: QWidget) -> QColor:
    """The colour ``Leave`` puts back, and the one ``Enter`` steps away from.

    A widget may name its own resting face (``set_rest_face``); otherwise the
    resting face is its strip, read from ``Window`` - which Qt re-resolves on
    every theme change, so a live Light/Dark switch can never freeze the old
    theme into a resting face.
    """
    named = widget.property(_REST_FACE_MARK)
    if isinstance(named, str) and named:
        return QColor(named)
    return widget.palette().color(QPalette.ColorRole.Window)


def set_rest_face(widget: QWidget, color: QColor) -> None:
    """Name ``widget``'s resting face and repaint it.

    For a control the hover filter already watches, this is what makes the
    resting face something other than the strip - a checked ribbon tab rests a
    tone above the strip so it reads as the open one, and ``Leave`` puts that
    tone back rather than flattening it into the strip.
    """
    widget.setProperty(_REST_FACE_MARK, color.name())
    _paint_button_face(widget, color)


def clear_rest_face(widget: QWidget) -> None:
    """Take a named resting face back, so ``Leave`` falls to the strip again.

    The ribbon calls this on every tab it closes: the tab goes back to resting
    on its strip, and a later theme switch re-reads the strip instead of
    repeating a colour the previous theme chose.
    """
    widget.setProperty(_REST_FACE_MARK, None)
    _paint_button_face(widget, widget.palette().color(QPalette.ColorRole.Window))


def _may_swap_button_face(widget: QWidget) -> bool:
    """True for a control whose face is (or was never more than) its rest face.

    A form that names a ``Button`` colour nothing else shares - a primary
    button - has a face on purpose and must keep both it and whatever hover
    its own code paints.
    """
    pal = widget.palette()
    if not pal.resolveMask() & _BUTTON_ROLE_MASK:
        return True
    return pal.color(QPalette.ColorRole.Button) == _rest_face(widget)


class _HoverFaceFilter(QObject):
    """Swap ``QPalette::Button`` for the design's hover ground on Enter."""

    def __init__(self) -> None:
        super().__init__()
        self.fill = QColor(_HOVER_FILL["light"])

    def set_theme(self, theme: ThemeName) -> None:
        """Point later Enter events at ``theme``'s hover ground."""
        self.fill = QColor(_HOVER_FILL[theme])

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: ANN201
        if not isinstance(watched, (QAbstractButton, QComboBox)):
            return False
        if isinstance(watched, (QCheckBox, QRadioButton)):
            return False
        kind = event.type()
        if kind == QEvent.Type.Enter:
            if isinstance(watched, QAbstractButton) and (
                not watched.isEnabled() or watched.isChecked()
            ):
                return False
            _paint_button_face(watched, self.fill)
        elif kind == QEvent.Type.Leave:
            _paint_button_face(watched, _rest_face(watched))
        return False


_HOVER_FILTER: Final[_HoverFaceFilter] = _HoverFaceFilter()


def install_hover_deep(root: QWidget, theme: ThemeName) -> int:
    """Teach every native control under ``root`` to show the pointer.

    Each control is watched once (``_swHoverOn``), and its resting face is
    re-pinned here - to its named rest face, or to its own ``Window`` when it
    has none - so a live Light/Dark switch also unwinds a control the pointer
    happened to be sitting on. Returns the number of controls newly watched.
    """
    _HOVER_FILTER.set_theme(theme)
    watched = 0
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, (QAbstractButton, QComboBox)):
            continue
        if isinstance(widget, (QCheckBox, QRadioButton)):
            continue
        if widget.property(_HOVER_ON_MARK):
            _paint_button_face(widget, _rest_face(widget))
            continue
        if not _may_swap_button_face(widget):
            continue
        _paint_button_face(widget, _rest_face(widget))
        widget.installEventFilter(_HOVER_FILTER)
        widget.setProperty(_HOVER_ON_MARK, True)
        watched += 1
    return watched


_DRAG_SCROLL_MARK: Final[str] = "_swDragScrollOn"


class _DragScrollFilter(QObject):
    """Smooth drag-to-scroll (even across child buttons) and animated wheel scroll."""

    def __init__(
        self,
        area: QAbstractScrollArea,
        *,
        horizontal: bool = True,
        vertical: bool = False,
    ) -> None:
        super().__init__(area)
        self._area = area
        self._horizontal = horizontal
        self._vertical = vertical
        self._press_pos: QPoint | None = None
        self._start_h = 0
        self._start_v = 0
        self._dragging = False
        self._pressed_widget: QWidget | None = None
        self._h_anim: QPropertyAnimation | None = None

    def watch_subtree(self, root: QWidget) -> None:
        if not root.property(_DRAG_SCROLL_MARK):
            root.setProperty(_DRAG_SCROLL_MARK, True)
            root.installEventFilter(self)
        for child in root.findChildren(QWidget):
            if not child.property(_DRAG_SCROLL_MARK):
                child.setProperty(_DRAG_SCROLL_MARK, True)
                child.installEventFilter(self)

    def _animate_hbar(self, delta_px: int) -> bool:
        hbar = self._area.horizontalScrollBar()
        if hbar.maximum() <= hbar.minimum():
            return False
        target = max(hbar.minimum(), min(hbar.maximum(), hbar.value() - delta_px))
        if target == hbar.value():
            return False
        if self._h_anim is None:
            self._h_anim = QPropertyAnimation(hbar, b"value", self)
            self._h_anim.setDuration(110)
            self._h_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._h_anim.stop()
        self._h_anim.setStartValue(hbar.value())
        self._h_anim.setEndValue(target)
        self._h_anim.start()
        return True

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: ANN201
        kind = event.type()
        if kind == QEvent.Type.ChildAdded and isinstance(watched, QWidget):
            child = getattr(event, "child", lambda: None)()
            if isinstance(child, QWidget):
                self.watch_subtree(child)
            return False
        if kind == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
            if self._horizontal and not self._vertical:
                delta = event.angleDelta().x() or event.angleDelta().y()
                if delta and self._animate_hbar(round(delta * 0.65)):
                    event.accept()
                    return True
            return False
        if isinstance(event, QMouseEvent):
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._press_pos = event.globalPosition().toPoint()
                self._start_h = self._area.horizontalScrollBar().value()
                self._start_v = self._area.verticalScrollBar().value()
                self._dragging = False
                self._pressed_widget = watched if isinstance(watched, QWidget) else None
                return False
            if kind == QEvent.Type.MouseMove and self._press_pos is not None:
                if not (event.buttons() & Qt.MouseButton.LeftButton):
                    self._press_pos = None
                    self._dragging = False
                    return False
                cur = event.globalPosition().toPoint()
                dx = cur.x() - self._press_pos.x()
                dy = cur.y() - self._press_pos.y()
                if not self._dragging:
                    can_h = self._horizontal and self._area.horizontalScrollBar().maximum() > 0
                    can_v = self._vertical and self._area.verticalScrollBar().maximum() > 0
                    if (can_h and abs(dx) >= 6) or (can_v and abs(dy) >= 6):
                        self._dragging = True
                        if isinstance(self._pressed_widget, QAbstractButton):
                            self._pressed_widget.setDown(False)
                if self._dragging:
                    if self._horizontal:
                        hbar = self._area.horizontalScrollBar()
                        hbar.setValue(max(hbar.minimum(), min(hbar.maximum(), self._start_h - dx)))
                    if self._vertical:
                        vbar = self._area.verticalScrollBar()
                        vbar.setValue(max(vbar.minimum(), min(vbar.maximum(), self._start_v - dy)))
                    event.accept()
                    return True
            if kind == QEvent.Type.MouseButtonRelease and self._press_pos is not None:
                was_dragging = self._dragging
                if was_dragging and isinstance(self._pressed_widget, QAbstractButton):
                    self._pressed_widget.setDown(False)
                self._press_pos = None
                self._dragging = False
                self._pressed_widget = None
                if was_dragging:
                    event.accept()
                    return True
        return False


def install_drag_scroll(
    area: QAbstractScrollArea,
    *,
    horizontal: bool = True,
    vertical: bool = False,
) -> None:
    """Attach drag-to-scroll and animated wheel scrolling to ``area``."""
    if area.property(_DRAG_SCROLL_MARK):
        return
    area.setProperty(_DRAG_SCROLL_MARK, True)
    filt = _DragScrollFilter(area, horizontal=horizontal, vertical=vertical)
    vp = area.viewport()
    if vp is not None:
        filt.watch_subtree(vp)
    if isinstance(area, QScrollArea):
        inner = area.widget()
        if inner is not None:
            filt.watch_subtree(inner)
