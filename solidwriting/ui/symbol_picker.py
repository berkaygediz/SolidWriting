# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The floating Insert symbol panel: bundled-font Unicode symbols with human labels.

The panel is built through :func:`solidwriting.ui.dialog_shell.create_dialog_shell`.
A category select (Arrows, Math, Greek, Currency & marks, Shapes) filters the grid.  Every
offered glyph is a Unicode code point present in one of the bundled font faces; legacy
Symbol/Wingdings private-use code points are never offered or written to recents.  Each
cell shows its glyph at 18px and carries a human-readable label plus its code point in its
tooltip and accessible name.  Clicking a glyph calls the injected
``on_pick(font, UPPER-CASE hex)`` callback and pushes the pair onto the persisted recent
list."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import is_mobile_viewport
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    build_palette,
    colors_for,
    palette_with,
    scrollbar_stylesheet,
    theme_pick,
)
from solidwriting.ui.preference_store import preference_store
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "CATEGORIES",
    "FONTS",
    "FIRST_CP",
    "LAST_CP",
    "RECENT_KEY",
    "RECENT_MAX",
    "RecentSymbol",
    "SymbolEntry",
    "SymbolPickerHandle",
    "SymbolPickerOptions",
    "glyph_of",
    "read_recent",
    "show_symbol_picker",
    "symbol_entries",
    "write_recent",
]

#: Legacy PUA loop bounds retained for callers/tests; the picker not offers PUA.
FIRST_CP = 0xF020

LAST_CP = 0xF0FF

RECENT_KEY = "sw-symbol-recent"

RECENT_MAX = 16

#: Bundled font faces that can render the curated symbol catalog.
_BUNDLED_SYMBOL_FONTS: Final[tuple[str, ...]] = (
    "STIX Two Math",
    "Arimo",
    "Carlito",
    "Tinos",
    "Cousine",
    "Gelasio",
)

#: Curated Unicode symbols, grouped by human-readable category.
_CANDIDATE_SYMBOLS: Final[dict[str, tuple[tuple[str, int], ...]]] = {
    "Arrows": (
        ("Left arrow", 0x2190),
        ("Up arrow", 0x2191),
        ("Right arrow", 0x2192),
        ("Down arrow", 0x2193),
        ("Left-right arrow", 0x2194),
        ("Up-down arrow", 0x2195),
        ("Up-left arrow", 0x2196),
        ("Up-right arrow", 0x2197),
        ("Down-right arrow", 0x2198),
        ("Down-left arrow", 0x2199),
        ("Right arrow with hook", 0x21A9),
        ("Left arrow with hook", 0x21AA),
        ("Clockwise open circle arrow", 0x21BB),
        ("Anticlockwise open circle arrow", 0x21BA),
        ("Leftwards double arrow", 0x21D0),
        ("Rightwards double arrow", 0x21D2),
        ("Left right double arrow", 0x21D4),
        ("Upwards double arrow", 0x21D1),
        ("Downwards double arrow", 0x21D3),
        ("Rightwards arrow from bar", 0x21A6),
        ("Leftwards arrow to bar", 0x21E4),
        ("Rightwards arrow to bar", 0x21E5),
        ("Upwards arrow from bar", 0x21A5),
        ("Downwards arrow from bar", 0x21A7),
        ("Right arrow curving down", 0x2935),
        ("Down arrow curving left", 0x2936),
        ("Right arrow curving up", 0x2934),
        ("Left arrow curving right", 0x2937),
        ("Heavy rightwards arrow", 0x2794),
        ("Heavy right arrow", 0x27A1),
        ("Heavy left arrow", 0x2B05),
        ("Heavy up arrow", 0x2B06),
        ("Heavy down arrow", 0x2B07),
    ),
    "Math": (
        ("Plus-minus sign", 0x00B1),
        ("Multiplication sign", 0x00D7),
        ("Division sign", 0x00F7),
        ("Not equal", 0x2260),
        ("Almost equal", 0x2248),
        ("Less than or equal", 0x2264),
        ("Greater than or equal", 0x2265),
        ("Infinity", 0x221E),
        ("Summation", 0x2211),
        ("Product", 0x220F),
        ("Integral", 0x222B),
        ("Double integral", 0x222C),
        ("Partial derivative", 0x2202),
        ("Increment", 0x2206),
        ("Nabla", 0x2207),
        ("Square root", 0x221A),
        ("Cube root", 0x221B),
        ("Fourth root", 0x221C),
        ("Element of", 0x2208),
        ("Not element of", 0x2209),
        ("Contains as member", 0x220B),
        ("Empty set", 0x2205),
        ("Intersection", 0x2229),
        ("Union", 0x222A),
        ("Subset of", 0x2282),
        ("Superset of", 0x2283),
        ("Subset of or equal", 0x2286),
        ("Superset of or equal", 0x2287),
        ("Logical and", 0x2227),
        ("Logical or", 0x2228),
        ("Logical not", 0x00AC),
        ("For all", 0x2200),
        ("There exists", 0x2203),
        ("There does not exist", 0x2204),
        ("Circled plus", 0x2295),
        ("Circled times", 0x2297),
        ("Proportional to", 0x221D),
        ("Angle", 0x2220),
        ("Therefore", 0x2234),
        ("Because", 0x2235),
        ("Parallel to", 0x2225),
        ("Perpendicular", 0x22A5),
        ("Minus sign", 0x2212),
        ("Dot operator", 0x22C5),
        ("Tilde operator", 0x223C),
        ("Approximately equal", 0x2245),
        ("Identical to", 0x2261),
        ("Not identical to", 0x2262),
        ("Much less than", 0x226A),
        ("Much greater than", 0x226B),
    ),
    "Greek": (
        ("Small alpha", 0x03B1),
        ("Small beta", 0x03B2),
        ("Small gamma", 0x03B3),
        ("Small delta", 0x03B4),
        ("Small epsilon", 0x03B5),
        ("Small zeta", 0x03B6),
        ("Small eta", 0x03B7),
        ("Small theta", 0x03B8),
        ("Small iota", 0x03B9),
        ("Small kappa", 0x03BA),
        ("Small lambda", 0x03BB),
        ("Small mu", 0x03BC),
        ("Small nu", 0x03BD),
        ("Small xi", 0x03BE),
        ("Small omicron", 0x03BF),
        ("Small pi", 0x03C0),
        ("Small rho", 0x03C1),
        ("Small sigma", 0x03C3),
        ("Small tau", 0x03C4),
        ("Small upsilon", 0x03C5),
        ("Small phi", 0x03C6),
        ("Small chi", 0x03C7),
        ("Small psi", 0x03C8),
        ("Small omega", 0x03C9),
        ("Capital alpha", 0x0391),
        ("Capital beta", 0x0392),
        ("Capital gamma", 0x0393),
        ("Capital delta", 0x0394),
        ("Capital theta", 0x0398),
        ("Capital lambda", 0x039B),
        ("Capital xi", 0x039E),
        ("Capital pi", 0x03A0),
        ("Capital sigma", 0x03A3),
        ("Capital phi", 0x03A6),
        ("Capital psi", 0x03A8),
        ("Capital omega", 0x03A9),
    ),
    "Currency & marks": (
        ("Euro sign", 0x20AC),
        ("Pound sign", 0x00A3),
        ("Yen sign", 0x00A5),
        ("Rupee sign", 0x20B9),
        ("Ruble sign", 0x20BD),
        ("Won sign", 0x20A9),
        ("Turkish lira sign", 0x20BA),
        ("Cent sign", 0x00A2),
        ("Bitcoin sign", 0x20BF),
        ("Copyright sign", 0x00A9),
        ("Registered sign", 0x00AE),
        ("Trade mark sign", 0x2122),
        ("Section sign", 0x00A7),
        ("Pilcrow sign", 0x00B6),
        ("Dagger", 0x2020),
        ("Double dagger", 0x2021),
        ("Bullet", 0x2022),
        ("Horizontal ellipsis", 0x2026),
        ("Per mille sign", 0x2030),
        ("Prime", 0x2032),
        ("Double prime", 0x2033),
        ("Single left angle quote", 0x2039),
        ("Single right angle quote", 0x203A),
        ("Left guillemet", 0x00AB),
        ("Right guillemet", 0x00BB),
        ("Inverted exclamation mark", 0x00A1),
        ("Inverted question mark", 0x00BF),
        ("Degree sign", 0x00B0),
        ("Micro sign", 0x00B5),
        ("Numero sign", 0x2116),
        ("Middle dot", 0x00B7),
        ("Reversed prime", 0x2035),
        ("Double low line", 0x2017),
        ("Reference mark", 0x203B),
    ),
    "Shapes": (
        ("Black square", 0x25A0),
        ("White square", 0x25A1),
        ("Black up-pointing triangle", 0x25B2),
        ("White up-pointing triangle", 0x25B3),
        ("Black right-pointing triangle", 0x25B6),
        ("White right-pointing triangle", 0x25B7),
        ("Black down-pointing triangle", 0x25BC),
        ("White down-pointing triangle", 0x25BD),
        ("Black left-pointing triangle", 0x25C0),
        ("White left-pointing triangle", 0x25C1),
        ("Black diamond", 0x25C6),
        ("White diamond", 0x25C7),
        ("White circle", 0x25CB),
        ("Black circle", 0x25CF),
        ("Fisheye", 0x25C9),
        ("Bullseye", 0x25CE),
        ("Black star", 0x2605),
        ("White star", 0x2606),
        ("Black four-pointed star", 0x2726),
        ("White four-pointed star", 0x2727),
        ("Black right-pointing pointer", 0x25BA),
        ("White right-pointing pointer", 0x25BB),
        ("Lozenge", 0x25CA),
        ("Black diamond minus white x", 0x2756),
        ("Black sun with rays", 0x2600),
        ("White sun behind cloud", 0x26C5),
        ("Black telephone", 0x260E),
        ("Ballot box with check", 0x2611),
        ("Ballot box with x", 0x2612),
        ("Hot beverage", 0x2615),
        ("White smiling face", 0x263A),
        ("Black smiling face", 0x263B),
        ("Spade suit", 0x2660),
        ("Club suit", 0x2663),
        ("Heart suit", 0x2665),
        ("Diamond suit", 0x2666),
        ("Eighth note", 0x266A),
        ("Beamed eighth notes", 0x266B),
        ("Sharp sign", 0x266F),
        ("Peace symbol", 0x262E),
        ("Warning sign", 0x26A0),
        ("High voltage", 0x26A1),
        ("Gear", 0x2699),
        ("Scales", 0x2696),
        ("Alembic", 0x2697),
        ("Atom symbol", 0x269B),
        ("Recycling symbol", 0x267B),
        ("Check mark", 0x2713),
        ("Heavy check mark", 0x2714),
        ("Cross mark", 0x2717),
        ("Heavy cross mark", 0x2718),
        ("Envelope", 0x2709),
        ("Scissors", 0x2702),
        ("Airplane", 0x2708),
        ("White florette", 0x2740),
        ("Black florette", 0x273F),
    ),
}

#: Display order of the symbol categories.
CATEGORIES: tuple[str, ...] = tuple(_CANDIDATE_SYMBOLS)

#: Backwards-compatible alias: the selectable groups exposed by the picker.
FONTS: tuple[str, ...] = CATEGORIES

#: Panel text, per theme (the dark twin is the shared chrome's).
_PANEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: Row and section label text, per theme.
_ROW_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}
_SECTION_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: Select ground, per theme (text is the panel's own).
_SELECT_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}

#: The select's hairline border, per theme.
_SELECT_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: Grid and recent-cell ground, per theme.
_CELL_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_RECENT_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}

#: The cell border (both cell kinds share it), per theme.
_CELL_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: The shared cell hover pair, per theme.
_CELL_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}
_CELL_HOVER_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: 18 px face for both cell kinds.
_CELL_FONT_PX: Final = 18

#: 13 px panel and select face.
_PANEL_FONT_PX: Final = 13

#: 11 px semibold face for both label kinds.
_LABEL_FONT_PX: Final = 11

#: The scroll cap: a 260 px list plus its 2 px padding.
_GRID_MAX_HEIGHT_PX: Final = 264

_INT_HEX_RE = re.compile(r"^\s*(?P<sign>[+-]?)(?:0[xX])?(?P<digits>[0-9a-fA-F]+)")

_GRID_COLUMNS = 8


@dataclass(frozen=True, slots=True)
class RecentSymbol:

    font: str
    char: str


@dataclass(frozen=True, slots=True)
class SymbolEntry:
    """One offered Unicode symbol with its human label and bundled font."""

    label: str
    char: str
    glyph: str
    font: str

    @property
    def tooltip(self) -> str:
        return f"{self.label} (U+{self.char})"

    @classmethod
    def from_pick(cls, label: str, cp: int, font: str) -> SymbolEntry:
        return cls(label=label, char=f"{cp:04X}", glyph=chr(cp), font=font)


_symbol_cache: tuple[tuple[SymbolEntry, ...], ...] | None = None


def _ensure_symbol_fonts_loaded() -> None:
    """Register the bundled faces when the caller has not loaded them yet."""
    try:
        families = set(QFontDatabase.families())
    except Exception:
        return
    if all(family in families for family in _BUNDLED_SYMBOL_FONTS[:2]):
        return
    try:
        from solidwriting.resources import fonts_dir

        for path in sorted(fonts_dir().glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(path))
    except Exception:
        pass


def _font_for_cp(cp: int) -> str | None:
    _ensure_symbol_fonts_loaded()
    families = set(QFontDatabase.families())
    for family in _BUNDLED_SYMBOL_FONTS:
        if family not in families:
            continue
        if QFontMetrics(QFont(family)).inFontUcs4(cp):
            return family
    return None


def _catalog() -> tuple[tuple[SymbolEntry, ...], ...]:
    global _symbol_cache
    if QApplication.instance() is None:
        return tuple(() for _ in CATEGORIES)
    if _symbol_cache is not None:
        return _symbol_cache
    seen: set[int] = set()
    categories: list[tuple[SymbolEntry, ...]] = []
    for category in CATEGORIES:
        entries: list[SymbolEntry] = []
        for label, cp in _CANDIDATE_SYMBOLS[category]:
            if cp in seen:
                continue
            seen.add(cp)
            if 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000:
                continue
            font = _font_for_cp(cp)
            if font is None:
                continue
            entries.append(SymbolEntry.from_pick(label, cp, font))
        categories.append(tuple(entries))
    _symbol_cache = tuple(categories)
    return _symbol_cache


def symbol_entries(category: str) -> tuple[SymbolEntry, ...]:
    """Available bundled-font symbols for ``category`` in catalog order."""
    try:
        index = CATEGORIES.index(category)
    except ValueError:
        return ()
    return _catalog()[index]


def _entry_for_hex(char_hex: str) -> SymbolEntry | None:
    cp = _parse_int_hex(char_hex)
    if cp is None or cp <= 0 or cp > 0x10FFFF:
        return None
    if 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000:
        return None
    hex_upper = f"{cp:04X}"
    for entries in _catalog():
        for entry in entries:
            if entry.char == hex_upper:
                return entry
    return None


@dataclass(frozen=True, slots=True, kw_only=True)
class SymbolPickerOptions:

    on_pick: Callable[[str, str], None]
    on_close: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class SymbolPickerHandle:

    shell: DialogShell
    font_sel: QComboBox
    grid: QScrollArea
    grid_buttons: Callable[[], tuple[QPushButton, ...]]
    recent_wrap: QWidget
    recent_row: QWidget
    recent_buttons: Callable[[], tuple[QPushButton, ...]]
    shown_recent: Callable[[], tuple[RecentSymbol, ...]]
    stored_recent: Callable[[], tuple[RecentSymbol, ...]]

    @property
    def dialog(self) -> QDialog:
        """The floating panel (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Close the dialog once; repeated calls are no-ops."""
        self.shell.close()


def _parse_int_hex(text: str) -> int | None:
    m = _INT_HEX_RE.match(text)
    if m is None:
        return None
    value = int(m.group("digits"), 16)
    return -value if m.group("sign") == "-" else value


def glyph_of(char_hex: str) -> str:
    cp = _parse_int_hex(char_hex)
    if cp is None or not cp > 0 or cp > 0x10FFFF:
        return "�"
    return chr(cp)


def read_recent() -> tuple[RecentSymbol, ...]:
    """Any storage error, non-array payload or non-conforming entry yields ``()``"""
    try:
        raw = preference_store().get_item(RECENT_KEY)
        if not raw:
            return ()
        parsed: object = json.loads(raw)
    except Exception:
        return ()
    if not isinstance(parsed, list):
        return ()
    out: list[RecentSymbol] = []
    for item in parsed:
        if (
            isinstance(item, dict)
            and isinstance(item.get("font"), str)
            and isinstance(item.get("char"), str)
        ):
            entry = _entry_for_hex(item["char"])
            if entry is None:
                continue
            if item["font"] not in _BUNDLED_SYMBOL_FONTS:
                continue
            if not QFontMetrics(QFont(item["font"])).inFontUcs4(ord(entry.glyph)):
                continue
            out.append(RecentSymbol(font=entry.font, char=entry.char))
    return tuple(out[:RECENT_MAX])  # ``.slice(0, RECENT_MAX)``


def write_recent(font: str, char: str) -> tuple[RecentSymbol, ...]:
    next_list = (
        RecentSymbol(font=font, char=char),
        *(s for s in read_recent() if not (s.font == font and s.char == char)),
    )[:RECENT_MAX]
    try:
        payload = json.dumps(
            [{"font": s.font, "char": s.char} for s in next_list],
            separators=(",", ":"),
            ensure_ascii=False,
        )
        preference_store().set_item(RECENT_KEY, payload)
    except Exception:
        pass
    return next_list


def _clear(layout: QLayout, retired: list[QWidget]) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            break
        w = item.widget()
        if w is not None:
            w.setParent(None)
            retired.append(w)  # freed by a later rebuild, never mid-signal


def _children(layout: QLayout) -> tuple[QWidget, ...]:
    """The widgets of ``layout`` in layout order."""
    out: list[QWidget] = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item is None:
            continue
        w = item.widget()
        if w is not None:
            out.append(w)
    return tuple(out)


def _paint_label(label: QLabel, theme: ThemeName, hexes: dict[ThemeName, str]) -> None:
    """Paint both label kinds: 11px semibold text over the surrounding ground."""
    font = label.font()
    font.setPixelSize(_LABEL_FONT_PX)
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)}))


def _paint_select(select: QComboBox, theme: ThemeName) -> None:
    """The font select: ground, text, border and 13px font.

    The light theme uses the palette's base colour; the dark theme uses
    ``#1e1f22``.
    """
    border = theme_pick(_SELECT_BORDER, theme)
    select.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: theme_pick(_SELECT_FILL, theme),
                QPalette.ColorRole.Base: theme_pick(_SELECT_FILL, theme),
                QPalette.ColorRole.Button: theme_pick(_SELECT_FILL, theme),
                QPalette.ColorRole.Text: theme_pick(_PANEL_TEXT, theme),
                QPalette.ColorRole.WindowText: theme_pick(_PANEL_TEXT, theme),
                QPalette.ColorRole.ButtonText: theme_pick(_PANEL_TEXT, theme),
                QPalette.ColorRole.Light: border,
                QPalette.ColorRole.Mid: border,
                QPalette.ColorRole.Dark: border,
            },
        )
    )
    font = select.font()
    font.setPixelSize(_PANEL_FONT_PX)
    select.setFont(font)


def _cell_palette(theme: ThemeName, fill: str, *, hover: bool = False) -> QPalette:
    """One glyph cell's palette: the ``background``/``color``/border.
    The ground reaches both ``Window`` (the ``autoFillBackground`` fill, which
    is what a corner pixel away from the rounded face resolves to) and
    ``Button`` (where a Qt style reads a button face from); the glyph ink is
    the panel's own text colour, and the hairline border reaches the
    ``Light``/``Dark`` roles, which is where a style reads a frame edge from."""
    ground = theme_pick(_CELL_HOVER_FILL, theme) if hover else fill
    edge = theme_pick(_CELL_HOVER_BORDER, theme) if hover else theme_pick(_CELL_BORDER, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: theme_pick(_PANEL_TEXT, theme),
            QPalette.ColorRole.ButtonText: theme_pick(_PANEL_TEXT, theme),
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


class _HoverSwap(QObject):
    """Swap a widget between its rest and hover palettes.

    Qt has no hover palette role, so the widget carries two palettes and
    swaps them on ``Enter`` and ``Leave``. ``fill_at_rest`` decides whether
    the widget keeps its own ground when nothing points at it.
    """

    def __init__(
        self,
        widget: QWidget,
        rest: QPalette,
        hover: QPalette,
        *,
        fill_at_rest: bool = False,
    ) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
        self._fill_at_rest = fill_at_rest
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            self._widget.setPalette(self._hover)
            self._widget.setAutoFillBackground(True)
            return False
        if etype == QEvent.Type.Leave:
            self._widget.setPalette(self._rest)
            self._widget.setAutoFillBackground(self._fill_at_rest)
            return False
        return False


def _glyph_button(
    text: str, *, font: str, title: str, theme: ThemeName, fill: str
) -> QPushButton:
    """One cell of the grid or the recent row."""
    b = QPushButton(text)
    f = b.font()
    f.setFamilies([font, "sans-serif"])  # ``${font}, sans-serif``
    f.setPixelSize(_CELL_FONT_PX)
    b.setFont(f)
    b.setToolTip(title)  # ``b.title``
    rest = _cell_palette(theme, fill)
    b.setPalette(rest)
    b.setAutoFillBackground(True)  # the cell ``background``
    _HoverSwap(b, rest, _cell_palette(theme, fill, hover=True), fill_at_rest=True)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def show_symbol_picker(
    o: SymbolPickerOptions, *, theme: ThemeName = "light"
) -> SymbolPickerHandle:
    # The shell paints from the theme palette; no per-dialog sheet is set.
    shell = create_dialog_shell(  
        DialogShellOptions(
            prefix="sw-symp",
            title="Insert symbol",  # ``<span class="t">Insert symbol</span>``
            width=360,
            head_gap=6,
            body_gap=10,
            surface_kind="overlay",  
            on_close=o.on_close,
            theme=theme,
        )
    )
    shell.body_layout.setContentsMargins(12, 12, 12, 12)
    shell.foot.hide()  # appends head+body only

    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)
    shell.dialog.setFont(panel_font)

    retired: list[QWidget] = []

    # category selector
    font_row = QWidget()
    font_row.setObjectName("sw-symp-row")
    font_lay = QHBoxLayout(font_row)
    font_lay.setContentsMargins(0, 0, 0, 0)
    font_lay.setSpacing(8)
    font_label = QLabel("Category")
    _paint_label(font_label, theme, _ROW_LABEL_TEXT)
    font_sel = QComboBox()
    _paint_select(font_sel, theme)
    catalog = _catalog()
    for name, entries in zip(CATEGORIES, catalog, strict=True):
        if entries:
            font_sel.addItem(name, name)
    if font_sel.count() == 0:  # pragma: no cover - fonts are always bundled
        font_sel.addItem(CATEGORIES[0], CATEGORIES[0])
    font_lay.addWidget(font_label)
    font_lay.addWidget(font_sel, 1)

    # recently used
    recent_wrap = QWidget()
    recent_wrap.setObjectName("sw-symp-recent-wrap")  
    recent_lay = QVBoxLayout(recent_wrap)
    recent_lay.setContentsMargins(0, 0, 0, 0)
    recent_lay.setSpacing(0)
    recent_label = QLabel("Recently used")  
    recent_label.setObjectName("sw-symp-label")  
    _paint_label(recent_label, theme, _SECTION_LABEL_TEXT)
    recent_row = QWidget()
    recent_row.setObjectName("sw-symp-recent")  
    recent_grid = QGridLayout(recent_row)  # wraps as needed
    recent_grid.setContentsMargins(0, 0, 0, 0)
    recent_grid.setSpacing(3)
    recent_lay.addWidget(recent_label)
    recent_lay.addWidget(recent_row)

    # glyph grid
    symbol_width, symbol_height = dialog_viewport_size(shell.dialog)
    mobile_symbols = is_mobile_viewport(symbol_width, symbol_height, shell.dialog)
    grid_label = QLabel("Symbols")  
    grid_label.setObjectName("sw-symp-label")  
    _paint_label(grid_label, theme, _SECTION_LABEL_TEXT)
    grid = QScrollArea()  # capped at 260 px, scrolls vertically
    grid.setObjectName("sw-symp-grid")  
    grid.setWidgetResizable(True)
    grid.setFrameShape(QScrollArea.Shape.NoFrame)
    grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    if not mobile_symbols:
        grid.setMaximumHeight(_GRID_MAX_HEIGHT_PX)  # the design's cap, in code
    else:
        grid.setMaximumHeight(min(_GRID_MAX_HEIGHT_PX, max(180, symbol_height - 260)))
    grid.setPalette(build_palette(theme))
    grid.verticalScrollBar().setStyleSheet(scrollbar_stylesheet(theme))
    grid_host = QWidget()
    grid_host.setPalette(build_palette(theme))
    grid_host.setAutoFillBackground(True)
    grid_host_lay = QGridLayout(grid_host)
    grid_host_lay.setContentsMargins(2, 2, 2, 2)
    grid_host_lay.setSpacing(3)
    grid.setWidget(grid_host)

    shell.body_layout.addWidget(font_row)  # the shell body appends the font row
    shell.body_layout.addWidget(recent_wrap)
    shell.body_layout.addWidget(grid_label)
    shell.body_layout.addWidget(grid, 1)

    # pick + renderers
    shown: tuple[RecentSymbol, ...] = ()
    if mobile_symbols:
        # Compact 44x44px touch buttons with zero extra padding fit 5-7 columns
        # cleanly inside the mobile sheet width with zero horizontal overflow.
        cell_span = 44 + 3
        avail = max(180, symbol_width - 76)
        grid_columns = max(5, min(_GRID_COLUMNS, (avail + 3) // cell_span))
    else:
        grid_columns = _GRID_COLUMNS

    def pick(font: str, char: str) -> None:  
        o.on_pick(font, char)
        render_recent(write_recent(font, char))

    def render_recent(items: tuple[RecentSymbol, ...]) -> None:
        nonlocal shown
        shown = items
        _clear(recent_grid, retired)  # ``recentRow.replaceChildren``
        for i, s in enumerate(items):
            entry = _entry_for_hex(s.char)
            if entry is None:
                continue
            b = _glyph_button(
                entry.glyph,
                font=entry.font,
                title=entry.tooltip,
                theme=theme,
                fill=theme_pick(_RECENT_FILL, theme),
            )
            b.setAccessibleName(entry.tooltip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet("min-width: 0px; padding: 0px;")
            if mobile_symbols:
                b.setFixedSize(44, 44)
            else:
                b.setFixedSize(34, 34)
            b.clicked.connect(
                lambda _c=False, f=entry.font, ch=entry.char: pick(f, ch)
            )
            recent_grid.addWidget(b, i // _GRID_COLUMNS, i % _GRID_COLUMNS)
        recent_wrap.setVisible(bool(items))

    def render_grid() -> None:
        category = str(font_sel.currentData())
        _clear(grid_host_lay, retired)  # drop the inactive grid widgets
        for index, entry in enumerate(symbol_entries(category)):
            b = _glyph_button(
                entry.glyph,
                font=entry.font,
                title=entry.tooltip,
                theme=theme,
                fill=theme_pick(_CELL_FILL, theme),
            )
            b.setAccessibleName(entry.tooltip)
            b.setMinimumWidth(0)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.setFixedHeight(44 if mobile_symbols else 34)
            b.clicked.connect(
                lambda _c=False, f=entry.font, ch=entry.char: pick(f, ch)
            )
            grid_host_lay.addWidget(
                b, index // grid_columns, index % grid_columns
            )

    font_sel.currentIndexChanged.connect(lambda _i=0: render_grid())  # ``change``

    # lifecycle
    render_recent(read_recent())  
    render_grid()  
    shell.show()  # the floating panel

    return SymbolPickerHandle(
        shell=shell,
        font_sel=font_sel,
        grid=grid,
        grid_buttons=lambda: tuple(
            w for w in _children(grid_host_lay) if isinstance(w, QPushButton)
        ),
        recent_wrap=recent_wrap,
        recent_row=recent_row,
        recent_buttons=lambda: tuple(
            w for w in _children(recent_grid) if isinstance(w, QPushButton)
        ),
        shown_recent=lambda: shown,
        stored_recent=read_recent,
    )
