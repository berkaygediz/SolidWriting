# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""OOXML's floating format mini-toolbar."""

from __future__ import annotations

import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Literal

import shiboken6
from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPalette, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from solidwriting.ui.config import (
    FloatingToolbarButtonSpec,
    FloatingToolbarItem,
    ResolvedFloatingToolbar,
)
from solidwriting.ui.context_menu import MenuEntry, MenuItem, MenuSeparator, show_context_menu
from solidwriting.ui.context_toolbar import BUILTIN_CONTEXT_TOOLBAR_PRIORITIES, ContextToolbar
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.dialog_shell import ColorButton
from solidwriting.ui.floating_bar_position import AnchorRect, BarSize, Viewport, place_selection_bar
from solidwriting.ui.mobile_sheet import (
    apply_mobile_touch_targets,
    compact_mobile_typography,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import THEME_NAMES, ThemeName, palette_with
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "FontChoice",
    "FloatingFormatBar",
    "FloatingFormatBarActions",
    "FloatingFormatBarDeps",
    "HIGHLIGHT_COLORS",
    "SIZE_PRESETS",
    "ToggleKey",
    "create_floating_format_bar",
]

ToggleKey = Literal["bold", "italic", "underline", "strikethrough"]

HIGHLIGHT_COLORS: Final[tuple[tuple[str, str], ...]] = (
    ("Yellow", "#ffff00"),
    ("Bright green", "#00ff00"),
    ("Turquoise", "#00ffff"),
    ("Pink", "#ff00ff"),
    ("Gray", "#bfbfbf"),
)

SIZE_PRESETS: Final[tuple[int, ...]] = (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72)

_BAR_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_BAR_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}
_ACTIVE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_ACTIVE_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).focus_ring for theme in THEME_NAMES
}
#: Ink over the active (pressed) face. High contrast swaps to a yellow fill,
#: so white ink would vanish there; the other themes keep the bar ink.
_ACTIVE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}
_CARET_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}
_SEP_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}

#: The dialog design's font ladder, in pixels.
_BAR_FONT_PX: Final = 13
_CARET_FONT_PX: Final = 10


class _FormatBarChevron(QLabel):
    """Compact downward vector chevron for floating format bar dropdown triggers."""

    def __init__(self, color_hex: str, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self._color = QColor(color_hex)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.WindowText, self._color)
        self.setPalette(pal)
        cf = self.font()
        cf.setPixelSize(_CARET_FONT_PX)
        self.setFont(cf)
        self.setFixedSize(10, 14)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt widget API
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(
            self._color,
            1.3,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        cx = self.width() * 0.5
        cy = self.height() * 0.5 + 0.5
        path = QPainterPath()
        path.moveTo(cx - 2.6, cy - 1.2)
        path.lineTo(cx, cy + 1.4)
        path.lineTo(cx + 2.6, cy - 1.2)
        painter.drawPath(path)


@dataclass(frozen=True, slots=True, kw_only=True)
class FontChoice:

    value: str
    label: str


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatingFormatBarActions:

    toggle: Callable[[ToggleKey], None]
    set_font_family: Callable[[str], None]
    set_font_size_pt: Callable[[float], None]
    set_color: Callable[[str], None]
    set_highlight: Callable[[str], None]
    clear_highlight: Callable[[], None]
    clear_formatting: Callable[[], None]


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatingFormatBarDeps:
    """Methods become callable fields."""

    #: Viewport anchor rect of the selection, or ``None`` when there is none.
    anchor_rect: Callable[[], AnchorRect | None]
    #: Live character format at the selection.
    format: Callable[[], CurrentFormat]
    #: True when a non-empty range selection exists.
    has_range_selection: Callable[[], bool]
    #: Font family choices for the picker.
    fonts: Callable[[], Sequence[FontChoice]]
    #: px→pt for the size readout.
    px_to_pt: Callable[[float], float]
    #: Return caret focus to the editor after a built-in action.
    focus: Callable[[], None]
    #: Resolved config: enabled flag, caret behaviour, button list.
    config: ResolvedFloatingToolbar
    #: Built-in edits.
    actions: FloatingFormatBarActions
    #: Invoke a custom button.
    run_custom_button: Callable[[FloatingToolbarButtonSpec], None]


def _fmt(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _swatch(value: str) -> str:
    return (
        f'<svg width="12" height="12" xmlns="http://www.w3.org/2000/svg">'
        f'<rect x="0.5" y="0.5" width="11" height="11" fill="{value}" stroke="#999"/></svg>'
    )


def _paint_face_font(button: QPushButton, cls: str) -> None:
    """Apply the face attributes selected by ``cls``.

    The ``-b`` token is bold, ``-i`` italic in Georgia, ``-u`` underlined
    and ``-s`` struck through. The two swatch faces (``-hl`` and
    ``-color``) are bold and underlined.
    """
    tokens = set(cls.split())
    font = button.font()
    if tokens & {"sw-fmtbar-b", "sw-fmtbar-hl", "sw-fmtbar-color"}:
        font.setBold(True)
    if "sw-fmtbar-i" in tokens:
        font.setItalic(True)
        font.setFamilies(["Georgia", "serif"])
    if "sw-fmtbar-u" in tokens:
        font.setUnderline(True)
    if "sw-fmtbar-s" in tokens:
        font.setStrikeOut(True)
    if tokens & {"sw-fmtbar-hl", "sw-fmtbar-color"}:
        font.setUnderline(True)  # the 3px underline
    button.setFont(font)


def _window_viewport() -> Viewport:
    """The screen's usable size."""
    screen = QApplication.primaryScreen()
    if screen is None:  # pragma: no cover - offscreen Qt always has a screen
        return Viewport(width=1024.0, height=768.0)
    geo = screen.availableGeometry()
    return Viewport(width=float(geo.width()), height=float(geo.height()))


@dataclass(frozen=True, slots=True, kw_only=True)
class _PlaceOptions:

    gap: float = 8.0
    margin: float = 8.0
    top_guard: float = 56.0
    mode: Literal["above", "gutter"] = "above"


def _button_palette(
    theme: ThemeName, *, active: bool = False, hover: bool = False
) -> QPalette:
    """One bar button: ground, ink and the pressed border.

    ``active`` beats ``hover``; otherwise the button uses the bar's own ground.
    """
    if active:
        ground, edge = _ACTIVE_FILL[theme], _ACTIVE_BORDER[theme]
        ink = _ACTIVE_TEXT[theme]
    elif hover:
        ground, edge = _HOVER_FILL[theme], _HOVER_FILL[theme]
        ink = _BAR_TEXT[theme]
    else:
        ground, edge = _BAR_FILL[theme], _BAR_FILL[theme]
        ink = _BAR_TEXT[theme]
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


class _FmtHover(QObject):
    """Hover fill for bar buttons.

    ``Enter`` swaps an unpressed button to the hover palette (a pressed one
    keeps its ``.active`` fill - the cascade); ``Leave`` restores the palette
    the ``aria-pressed`` state asks for, so a toggle that flips under the
    cursor is reflected on the way out.
    """

    def __init__(self, button: QPushButton, theme: ThemeName) -> None:
        super().__init__(button)
        self._button = button
        self._theme = theme
        button.installEventFilter(self)

    def _pressed(self) -> bool:
        return self._button.property("aria-pressed") == "true"  

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter and not self._pressed():
            self._button.setPalette(_button_palette(self._theme, hover=True))
            return False
        if etype == QEvent.Type.Leave:
            self._button.setPalette(_button_palette(self._theme, active=self._pressed()))
            return False
        return False


class _FloatingBar:
    """The floating bar mounted above the page content.

    Content is built by the caller into ``el``. The bar records its fixed sizes;
    :meth:`visible` exposes visibility.
    """

    __slots__ = ("_lay", "_place", "_shown", "el")

    def __init__(
        self,
        *,
        class_name: str,
        aria_label: str | None = None,
        place: _PlaceOptions | None = None,
        theme: ThemeName = "light",
    ) -> None:
        el = QWidget()
        el.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        el.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        el.setObjectName(class_name)
        el.setProperty("role", "toolbar")
        if aria_label is not None:
            el.setAccessibleName(aria_label)
        # never steal the selection: no widget takes focus.
        el.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay = QHBoxLayout(el)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(1)
        el.setAutoFillBackground(True)
        el.setPalette(
            palette_with(
                theme,
                {
                    QPalette.ColorRole.Window: _BAR_FILL[theme],
                    QPalette.ColorRole.WindowText: _BAR_TEXT[theme],
                },
            )
        )
        bar_font = el.font()
        bar_font.setFamilies(["Arial", "sans-serif"])
        bar_font.setPixelSize(_BAR_FONT_PX)
        el.setFont(bar_font)
        self.el = el
        self._lay = lay
        self._place = place if place is not None else _PlaceOptions()
        self._shown = False

    def place(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        """Show, measure and position the bar."""
        self.el.show()  # ``display: flex``
        self._shown = True
        resolved_viewport = viewport if viewport is not None else _window_viewport()
        if is_mobile_viewport(
            max(1, int(resolved_viewport.width)),
            max(1, int(resolved_viewport.height)),
            self.el,
        ):
            apply_mobile_touch_targets(self.el, 44)
            compact_mobile_typography(self.el)
        self._lay.activate()
        size = self.el.sizeHint()
        placement = place_selection_bar(
            anchor,
            BarSize(width=float(size.width()), height=float(size.height())),
            resolved_viewport,
            gap=self._place.gap,
            margin=self._place.margin,
            top_guard=self._place.top_guard,
            mode=self._place.mode,
        )
        self.el.move(int(placement.left), int(placement.top))

    def hide(self) -> None:
        """Idempotent: hiding a hidden bar is a no-op."""
        if not self._shown:
            return
        self._shown = False
        self.el.hide()

    def visible(self) -> bool:
        return self._shown

    def destroy(self) -> None:
        self._shown = False
        self.el.hide()
        if shiboken6.isValid(self.el):
            self.el.deleteLater()


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatingFormatBar:

    id: str
    priority: int
    deps: FloatingFormatBarDeps
    fb: _FloatingBar
    bar: QWidget
    buttons: Mapping[str, QPushButton]
    separators: tuple[QFrame, ...]
    _refreshers: tuple[Callable[[CurrentFormat], None], ...]

    def resolve(self) -> AnchorRect | None:
        if not self.deps.config.enabled:
            return None
        if not (self.deps.config.on_caret or self.deps.has_range_selection()):
            return None
        return self.deps.anchor_rect()

    def show(self, anchor: AnchorRect, viewport: Viewport | None = None) -> None:
        fmt = self.deps.format()
        for update in self._refreshers:
            update(fmt)
        self.fb.place(anchor, viewport)

    def hide(self) -> None:
        self.fb.hide()

    def destroy(self) -> None:
        self.fb.destroy()


def _conforms(toolbar: FloatingFormatBar) -> ContextToolbar:
    """Structural conformance to ``ContextToolbar``."""
    return toolbar


def create_floating_format_bar(
    deps: FloatingFormatBarDeps,
    *,
    theme: ThemeName = "light",
) -> FloatingFormatBar:
    """Build the floating format bar; ``theme`` is keyword-only, host-side."""
    # The bar paints from the theme palette.
    fb = _FloatingBar(class_name="sw-fmtbar", aria_label="Text formatting", theme=theme)
    bar = fb.el
    lay = bar.layout()
    assert isinstance(lay, QHBoxLayout)

    # Per-button state updaters, run on every refresh.
    refreshers: list[Callable[[CurrentFormat], None]] = []
    buttons: dict[str, QPushButton] = {}
    separators: list[QFrame] = []

    def act(run: Callable[[], None]) -> None:
        run()
        deps.focus()

    def button(cls: str, title: str, on_click: Callable[[], None]) -> QPushButton:
        b = QPushButton()
        b.setObjectName(cls)  
        b.setToolTip(title)  # ``b.title``
        b.setFixedHeight(26)
        b.setMinimumWidth(26)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setAutoFillBackground(True)
        b.setPalette(_button_palette(theme))
        _FmtHover(b, theme)
        b.clicked.connect(lambda _checked=False, fn=on_click: fn())  
        lay.addWidget(b)
        return b

    def sep() -> QFrame:
        s = QFrame()
        s.setObjectName("sep")
        s.setFixedSize(1, 18)
        s.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        s.setAutoFillBackground(True)
        s.setPalette(palette_with(theme, {QPalette.ColorRole.Window: _SEP_FILL[theme]}))
        lay.addWidget(s)
        return s

    def face(b: QPushButton, text: str, *, lbl_cls: str | None = None) -> QLabel:
        inner = QHBoxLayout(b)
        inner.setContentsMargins(5, 0, 5, 0)
        inner.setSpacing(2)
        lbl = QLabel(text)
        if lbl_cls is not None:
            lbl.setObjectName(lbl_cls)
        inner.addWidget(lbl)
        caret = _FormatBarChevron(_CARET_TEXT[theme], b)
        caret.setObjectName("sw-fmtbar-caret")
        inner.addWidget(caret)
        inner.addStretch(1)
        return lbl

    def toggle_button(cls: str, title: str, on_click: Callable[[], None]) -> QPushButton:
        b = button(cls, title, on_click)
        b.setProperty("aria-pressed", "false")  
        return b

    def set_pressed(b: QPushButton, on: bool) -> None:
        b.setProperty("active", bool(on))
        b.setProperty("aria-pressed", "true" if on else "false")  
        b.setPalette(_button_palette(theme, active=on))

    def open_menu(anchor: QWidget, entries: Sequence[MenuEntry]) -> None:
        left = anchor.mapToGlobal(QPoint(0, 0))
        bottom = anchor.mapToGlobal(QPoint(0, anchor.height()))
        show_context_menu(left.x(), bottom.y() + 2, entries, theme=theme)

    # built-in control builders

    def build_font() -> QPushButton:
        def run() -> None:
            fmt = deps.format()
            cur = fmt.font_family.lower() if fmt.font_family else None
            entries: list[MenuEntry] = [
                MenuItem(
                    kind="item",
                    label=f.label,
                    # - the current face is ticked, case-insensitively.
                    shortcut="✓" if f.value.lower() == cur else None,
                    on_click=pick(f.value),
                )
                for f in deps.fonts()
            ]
            open_menu(b, entries)  

        def pick(value: str) -> Callable[[], None]:
            def click() -> None:
                act(lambda: deps.actions.set_font_family(value))

            return click

        b = button("sw-fmtbar-font", "Font", run)  
        b.setMinimumWidth(74)
        b.setMaximumWidth(120)
        lbl = face(b, "Font", lbl_cls="lbl")

        def refresh(fmt: CurrentFormat) -> None:
            if fmt.font_family:
                match = next(
                    (x for x in deps.fonts() if x.value.lower() == fmt.font_family.lower()),
                    None,
                )
                lbl.setText(match.label if match is not None else fmt.font_family)
            else:
                lbl.setText("Font")

        refreshers.append(refresh)
        return b

    def build_font_size() -> QPushButton:
        def cur_pt() -> float:
            px = deps.format().font_size_px
            return deps.px_to_pt(px) if px is not None else 11.0

        shrink = button(
            "",
            "Shrink font",
            lambda: act(lambda: deps.actions.set_font_size_pt(cur_pt() - 1)),  
        )
        shrink.setText("A−")

        def pick(pt: int) -> Callable[[], None]:
            def click() -> None:
                act(lambda: deps.actions.set_font_size_pt(pt))

            return click

        def run() -> None:
            open_menu(
                size_btn,  
                [MenuItem(kind="item", label=str(p), on_click=pick(p)) for p in SIZE_PRESETS],
            )

        size_btn = button("sw-fmtbar-size", "Font size", run)  
        size_btn.setMinimumWidth(34)

        grow = button(
            "",
            "Grow font",
            lambda: act(lambda: deps.actions.set_font_size_pt(cur_pt() + 1)),  
        )
        grow.setText("A+")

        def refresh(fmt: CurrentFormat) -> None:
            size_btn.setText(
                "" if fmt.font_size_px is None else _fmt(deps.px_to_pt(fmt.font_size_px))
            )

        refreshers.append(refresh)
        return size_btn

    def build_toggle(
        cls: str,
        title: str,
        glyph: str,
        key: ToggleKey,
        read: Callable[[CurrentFormat], bool],
    ) -> QPushButton:
        b = toggle_button(cls, title, lambda: act(lambda: deps.actions.toggle(key)))  
        b.setText(glyph)  
        _paint_face_font(b, cls)
        refreshers.append(lambda fmt: set_pressed(b, read(fmt)))  
        return b

    def build_color() -> QPushButton:
        b = ColorButton("#e00000")  # ``lastColor``
        b.setObjectName("sw-fmtbar-color")  
        b.setText("A")  
        b.setToolTip("Font colour")  # title
        b.setFixedHeight(26)
        b.setMinimumWidth(26)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        _paint_face_font(b, "sw-fmtbar-color")

        def on_color(value: str) -> None:
            act(lambda: deps.actions.set_color(value))

        b.colorChanged.connect(on_color)
        lay.addWidget(b)
        return b

    def build_highlight() -> QPushButton:
        def pick(value: str) -> Callable[[], None]:
            def click() -> None:
                act(lambda: deps.actions.set_highlight(value))

            return click

        def run() -> None:
            entries: list[MenuEntry] = [
                MenuItem(
                    kind="item",
                    label=label,
                    icon=_swatch(value),  
                    on_click=pick(value),
                )
                for label, value in HIGHLIGHT_COLORS
            ]
            entries.append(MenuSeparator(kind="sep"))  
            entries.append(
                MenuItem(
                    kind="item",
                    label="No colour",
                    on_click=lambda: act(deps.actions.clear_highlight),  
                )
            )
            open_menu(b, entries)

        b = toggle_button("sw-fmtbar-hl", "Text highlight colour", run)  
        _paint_face_font(b, "sw-fmtbar-hl")
        face(b, "H")  # append a text node "H" and the caret
        refreshers.append(lambda fmt: set_pressed(b, fmt.highlight))  
        return b

    def build_clear() -> QPushButton:
        b = button(
            "",
            "Clear all formatting",
            lambda: act(deps.actions.clear_formatting),  
        )
        b.setText("⌫")
        return b

    def build_custom(spec: FloatingToolbarButtonSpec) -> QPushButton:
        active = spec.active
        title = spec.tooltip if spec.tooltip is not None else (spec.label or spec.id)  
        if active is not None:
            b = toggle_button("sw-fmtbar-custom", title, lambda: deps.run_custom_button(spec))
        else:
            b = button("sw-fmtbar-custom", title, lambda: deps.run_custom_button(spec))  
        if spec.icon is not None:
            b.setProperty("sw_icon", spec.icon)  # icon data
        b.setText(spec.label if spec.label is not None else spec.id)  
        if active is not None:
            refreshers.append(lambda fmt: set_pressed(b, active(fmt)))  
        return b

    def build_item(item: FloatingToolbarItem) -> None:
        if item == "|":
            separators.append(sep())  
            return
        if not isinstance(item, str):
            buttons[item.id] = build_custom(item)  
            return
        if item == "font":
            buttons[item] = build_font()
        elif item == "font_size":
            buttons[item] = build_font_size()
        elif item == "bold":
            buttons[item] = build_toggle(
                "sw-fmtbar-b", "Bold (Ctrl+B)", "B", "bold", lambda f: f.bold
            )
        elif item == "italic":
            buttons[item] = build_toggle(
                "sw-fmtbar-i", "Italic (Ctrl+I)", "I", "italic", lambda f: f.italic
            )
        elif item == "underline":
            buttons[item] = build_toggle(
                "sw-fmtbar-u", "Underline (Ctrl+U)", "U", "underline", lambda f: f.underline
            )
        elif item == "strikethrough":
            buttons[item] = build_toggle(
                "sw-fmtbar-s", "Strikethrough", "S", "strikethrough", lambda f: f.strikethrough
            )
        elif item == "color":
            buttons[item] = build_color()
        elif item == "highlight":
            buttons[item] = build_highlight()
        elif item == "clearFormat":
            buttons[item] = build_clear()
        else:
            # ``console.warn``.
            warnings.warn(
                f"[solidwriting] unknown floating toolbar button: {item}",
                stacklevel=2,
            )

    for item in deps.config.buttons:  
        build_item(item)

    built = FloatingFormatBar(
        id="text-format",  
        priority=BUILTIN_CONTEXT_TOOLBAR_PRIORITIES["text-format"],  # (20)
        deps=deps,
        fb=fb,
        bar=bar,
        buttons=MappingProxyType(buttons),
        separators=tuple(separators),
        _refreshers=tuple(refreshers),
    )
    _conforms(built)  # - the ContextToolbar contract is satisfied
    return built
