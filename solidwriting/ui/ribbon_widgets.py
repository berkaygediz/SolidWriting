# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""Shared ribbon building blocks: the constant tables every tab reads, the small
helper functions, the popover painting family, and the format snapshot the
ribbon predicates run against. Both the per-tab mixins and the facade module
``solidwriting.ui.ribbon_commands`` import from here; nothing here imports back."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal

from PySide6.QtCore import QByteArray, QEvent, QObject, QSize, Qt
from PySide6.QtGui import QFont, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QBoxLayout,
    QComboBox,
    QLabel,
    QLayout,
    QWidget,
)

from solidwriting.editor.commands import CaseMode, para_break_value, sdt_at_position
from solidwriting.layout.clones import ToolbarFont, ToolbarFontsConfig, toolbar_fonts
from solidwriting.model.document import ShapePreset
from solidwriting.model.query import get_block_by_id
from solidwriting.model.text import block_by_id, locate_paragraph, style_at_runs
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    theme_pick,
)
from solidwriting.ui.ui_tokens import tokens_for

if TYPE_CHECKING:  # pragma: no cover - typing only, never imported at runtime
    from solidwriting.ui.main_window import EditorApp


# ---------------------------------------------------------------------------
# - the caret / chevron glyphs
# ---------------------------------------------------------------------------

CARET_SVG: Final = (
    '<svg class="caret" viewBox="0 0 8 8" fill="none" stroke="currentColor" '
    'stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M1.5 3 4 5.5 6.5 3"/></svg>'
)
#: same 4 px down-chevron the SVG strokes (U+25BE reads identically at 11 px).
CARET_GLYPH: Final = "\u25be"
CHEVRON_GLYPH_UP: Final = "\u25b4"
CHEVRON_GLYPH_DOWN: Final = "\u25be"
TAB_OVERFLOW_GLYPH: Final = "\u22ef"

PALETTE: Final[tuple[str, ...]] = (
    "#000000", "#444444", "#666666", "#999999", "#cccccc", "#ffffff",
    "#c00000", "#ff0000", "#ffc000", "#ffff00", "#92d050", "#00b050",
    "#00b0f0", "#0070c0", "#002060", "#7030a0", "#e84393", "#a0522d",
)
THEME_COLORS: Final[tuple[str, ...]] = (
    "#ffffff", "#000000", "#e7e6e6", "#44546a", "#4472c4", "#ed7d31",
    "#a5a5a5", "#ffc000", "#5b9bd5", "#70ad47",
)
COLOR_RECENT_KEY: Final = "sw-color-recent"
SHAPE_RECENT_KEY: Final = "sw-shape-recent"
CHROME_PREF_KEY: Final = "solidwriting:pref:chrome"
#: The theme UI is offered when the settings are enabled and a theme is
#: selected. Chrome can be turned on separately, so the File-tab gate is
#: settings enabled AND (theme UI offered OR chrome) - six live commands
#: either way.
THEME_UI_OFFERED: Final = True
#: surface (Share group, Activity button) belongs elsewhere, so it is False here
#: and those entries are never built.
ONLINE: Final = False
SIZE_PRESETS: Final[tuple[int, ...]] = (
    8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72,
)
SPACINGS: Final[tuple[tuple[float, str], ...]] = (
    (1.0, "1.0"), (1.15, "1.15"), (1.5, "1.5"), (2.0, "2.0"),
    (2.5, "2.5"), (3.0, "3.0"),
)
CASES: Final[tuple[tuple[str, CaseMode], ...]] = (
    ("Sentence case", "sentence"),
    ("lowercase", "lower"),
    ("UPPERCASE", "upper"),
    ("Capitalize Each Word", "title"),
    ("tOGGLE cASE", "toggle"),
)
SHAPE_STROKE_WIDTHS: Final[tuple[float, ...]] = (0.5, 1, 1.5, 2, 3, 4.5, 6)
SHAPE_DASHES: Final[tuple[tuple[str, str], ...]] = (
    ("solid", "Solid"),
    ("dash", "Dash"),
    ("dot", "Dot"),
    ("dashDot", "Dash-dot"),
    ("lgDash", "Long dash"),
)
ZOOM_PRESETS: Final[tuple[float, ...]] = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0)
GRID_SPACINGS: Final[tuple[tuple[int, str], ...]] = (
    (12, 'Grid: 1/8"'),
    (24, 'Grid: 1/4"'),
    (48, 'Grid: 1/2"'),
)
SHAPES_COLS: Final = 4
SHAPE_CATEGORIES: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("Lines", ("line",)),
    (
        "Basic Shapes",
        (
            "rect", "roundRect", "ellipse", "triangle", "diamond", "pentagon",
            "hexagon", "star5", "parallelogram", "trapezoid", "textbox",
        ),
    ),
    ("Block Arrows", ("rightArrow", "leftArrow", "upArrow", "downArrow")),
)
SHAPE_ITEMS: Final[dict[str, tuple[str, str, ShapePreset | None]]] = {
    "line": ("shapeLine", "Line", "line"),
    "rect": ("shapeRect", "Rectangle", "rect"),
    "roundRect": ("shapeRoundRect", "Rounded rectangle", "roundRect"),
    "ellipse": ("shapeEllipse", "Ellipse", "ellipse"),
    "triangle": ("shapeTriangle", "Triangle", "triangle"),
    "diamond": ("shapeDiamond", "Diamond", "diamond"),
    "pentagon": ("shapePentagon", "Pentagon", "pentagon"),
    "hexagon": ("shapeHexagon", "Hexagon", "hexagon"),
    "star5": ("shapeStar5", "5-point star", "star5"),
    "parallelogram": ("shapeParallelogram", "Parallelogram", "parallelogram"),
    "trapezoid": ("shapeTrapezoid", "Trapezoid", "trapezoid"),
    "textbox": ("shapeTextBox", "Text Box", None),
    "rightArrow": ("shapeRightArrow", "Right arrow", "rightArrow"),
    "leftArrow": ("shapeLeftArrow", "Left arrow", "leftArrow"),
    "upArrow": ("shapeUpArrow", "Up arrow", "upArrow"),
    "downArrow": ("shapeDownArrow", "Down arrow", "downArrow"),
}
TABLE_GRID_ROWS: Final = 8
TABLE_GRID_COLS: Final = 10
IMAGE_MAX_WIDTH_PX: Final = 480
IMAGE_FALLBACK_WIDTH_PX: Final = 320
IMAGE_FALLBACK_HEIGHT_PX: Final = 200
#: The sentence each inserted control reports in the status slot, so the
SDT_INSERT_FLASH: Final[dict[str, str]] = {
    "richText": (
        "Rich text content control inserted: edit the whole field as one block; "
        "Remove keeps its text."
    ),
    "plainText": "Plain text content control inserted: accepts one line of text.",
    "checkbox": "Check box inserted: click the box in the document to toggle it.",
    "dropDown": "Drop-down list inserted: click it in the document to choose an item.",
    "comboBox": "Combo box inserted: click it in the document to type or choose a value.",
    "date": "Date picker inserted: click it in the document to open the calendar.",
}




# ---------------------------------------------------------------------------
# - popover and separator colours, as palette roles
# ---------------------------------------------------------------------------

#: Separator hairline, the same in both themes.
_SEP_HAIRLINE: Final = "#e1dfdd"

#: Popover row ink, per theme. Text follows the ground it sits on: the dark
#: theme pairs its panel ink with the dark panel ground.
_POP_ROW_TEXT: Final[dict[ThemeName, str]] = {theme: tokens_for(theme).ink_primary for theme in THEME_NAMES}
_POP_ROW_HOVER: Final[dict[ThemeName, str]] = {theme: tokens_for(theme).surface_hover for theme in THEME_NAMES}
_POP_META_TEXT: Final[dict[ThemeName, str]] = {theme: tokens_for(theme).ink_muted for theme in THEME_NAMES}

#: Grid cell ground, edge and selected pair, per theme.
_CELL_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_CELL_ON_FILL: Final[dict[ThemeName, str]] = {theme: tokens_for(theme).selection_fill for theme in THEME_NAMES}
_CELL_EDGE: Final[dict[ThemeName, str]] = {theme: tokens_for(theme).border_strong for theme in THEME_NAMES}
_CELL_ON_EDGE: Final[dict[ThemeName, str]] = {theme: tokens_for(theme).focus_ring for theme in THEME_NAMES}

#: Popover select ground, ink and edge, per theme.
_SELECT_FILL: Final[dict[ThemeName, str]] = {theme: colors_for(theme).base for theme in THEME_NAMES}
_SELECT_TEXT: Final[dict[ThemeName, str]] = {theme: colors_for(theme).text for theme in THEME_NAMES}
_SELECT_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: Popover font ladder, in pixels.
_POP_FONT_PX: Final = 13
_META_FONT_PX: Final = 12
_CAT_FONT_PX: Final = 11
_SELECT_FONT_PX: Final = 12
#: Minimum menu width in pixels.
_MENU_MIN_WIDTH: Final = 168
#: Minimum row-label width in pixels.
_ROW_LABEL_MIN_WIDTH: Final = 52
#: The hairline between stacked popover actions, the same in both themes.
_POP_ACTION_RULE: Final = "#edebe9"


# ---------------------------------------------------------------------------
# - Ribbon slugs and ids
# ---------------------------------------------------------------------------


def rib_slug(text: str) -> str:
    """Turn text into a stable ribbon slug.

    Lowercase the text, drop parenthesised groups, collapse non-alphanumerics
    to dashes, trim, cap at 40 characters and fall back to ``item``.
    """
    lowered = text.lower()
    stripped = re.sub(r"\([^)]*\)", " ", lowered)
    dashed = re.sub(r"[^a-z0-9]+", "-", stripped).strip("-")
    return dashed[:40] or "item"


def rib_unique_id(root: str, taken: Any) -> str:
    candidate = root
    n = 2
    while candidate in taken:
        candidate = f"{root}-{n}"
        n += 1
    return candidate


# ---------------------------------------------------------------------------
# - the element factory + button faces
# ---------------------------------------------------------------------------


def _with_ink(icon: str, ink: str | None = None) -> str:
    """Pin ``currentColor`` to ``ink`` (the palette's text) before rendering.
    An SVG on its own has no cascade, so ``currentColor`` would paint black.
    A missing ``ink`` falls back to the application palette, which is what a
    widget's label paints its text with."""
    if ink is None:
        app = QApplication.instance()
        ink = (
            app.palette().color(QPalette.ColorRole.WindowText).name()
            if isinstance(app, QApplication)
            else "#000000"
        )
    return icon.replace("currentColor", ink)


#: Rendered glyph cache keyed by ``(resolved source, pixel size)``.
#: ``_with_ink`` folds the palette's current text colour into the markup, so
#: a theme change yields a different key and re-renders on its own. The set
#: is bounded by ICONS x sizes x themes (tiny), while the win is large: a
#: rebuilt pane would re-render the same pencil/trash glyph thousands of
#: times per keystroke (measured: 10956 renders per press on a 2739-
#: bookmark document).
_PIXMAP_CACHE: dict[tuple[str, int], QPixmap] = {}


def _svg_pixmap(icon: str, size: int = 16, ink: str | None = None) -> QPixmap | None:
    """Render SVG glyph markup to a ``size`` px pixmap (None if invalid).
    ``currentColor`` is a cascade reference and stands for nothing once the
    markup is on its own, so the renderer would fall back to black and the
    glyph would vanish on the dark theme's chrome. ``ink`` names the stroke;
    it defaults to the application palette's own text colour, so a ribbon built
    under one theme keeps painting after the theme changes.
    Hits come from ``_PIXMAP_CACHE``; callers treat the pixmap as read-only
    (Qt's implicit sharing keeps a later mutation from leaking into siblings)."""
    source = _with_ink(icon, ink)
    key = (source, size)
    hit = _PIXMAP_CACHE.get(key)
    if hit is not None:
        return hit
    renderer = QSvgRenderer(QByteArray(source.encode("utf-8")))
    if not renderer.isValid():
        return None
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    renderer.render(painter)
    painter.end()
    _PIXMAP_CACHE[key] = pix
    return pix


#: Dynamic property carrying the SVG source a control's icon was rendered
#: from. ``QIcon`` keeps a raster, so the stroke colour baked at build time
#: survives a live Light/Dark switch - a magnifier drawn dark stays dark on
#: the dark face. Storing the source (not the pixmap) lets
#: :func:`refresh_icons_deep` redraw it with the fresh palette.
_ICON_SRC: Final[str] = "_swIconSrc"
_ICON_SIZE: Final[str] = "_swIconSize"


def set_control_icon(
    widget: QAbstractButton,
    icon: str,
    size: int = 16,
    *,
    resize: bool = True,
    ink: str | None = None,
) -> None:
    """Give ``widget`` a themed icon and remember how to redraw it.

    The icon source and pixel size travel with the widget as Qt dynamic
    properties so a theme switch can repaint it. ``ink`` pins ``currentColor``
    to a theme hex for transients built after a switch, and ``resize=False``
    lets the style choose the icon size (the Navigator rail relies on that).
    """
    pix = _svg_pixmap(icon, size, ink)
    if pix is None:
        return
    widget.setIcon(pix)
    if resize:
        widget.setIconSize(QSize(size, size))
    widget.setProperty(_ICON_SRC, icon if ink is None else _with_ink(icon, ink))
    widget.setProperty(_ICON_SIZE, size if resize else 0)


def refresh_icons_deep(root: QWidget) -> int:
    """Redraw every icon under ``root`` with the CURRENT application ink.

    Walked after :func:`solidwriting.ui.native_theme.pin_text_ink_deep`, which
    is the text half of the same defect. Only controls that recorded a source
    through :func:`set_control_icon` are touched; returns how many were
    re-inked.
    """
    reinked = 0
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, QAbstractButton):
            continue
        source = widget.property(_ICON_SRC)
        if not isinstance(source, str) or not source:
            continue
        size = widget.property(_ICON_SIZE)
        pixels = int(size) if isinstance(size, int) and size > 0 else 16
        pix = _svg_pixmap(source, pixels)
        if pix is None:
            continue
        widget.setIcon(pix)
        if isinstance(size, int) and size > 0:
            widget.setIconSize(QSize(size, size))
        reinked += 1
    return reinked


def _apply_face_style(widget: QWidget, style: str, theme: ThemeName) -> None:
    if not style:
        return
    font = widget.font()
    ink: str | None = None
    for decl in style.split(";"):
        if ":" not in decl:
            continue
        prop, _, value = decl.partition(":")
        prop = prop.strip().lower()
        value = value.strip().lower()
        if not prop or not value:
            continue
        if prop == "font-weight":
            font.setBold(value in ("600", "700", "800", "bold"))
        elif prop == "font-style":
            font.setItalic(value == "italic")
        elif prop == "text-decoration":
            if "underline" in value:
                font.setUnderline(True)
            if "line-through" in value:
                font.setStrikeOut(True)
        elif prop == "font-size" and value.endswith("px"):
            font.setPixelSize(int(float(value[:-2])))
        elif prop == "font-family":
            font.setFamilies([p.strip().strip("'\"") for p in value.split(",")])
        elif prop == "font-variant":
            # ``font-variant: small-caps`` -> Qt's Capitalization enum.
            font.setCapitalization(
                QFont.Capitalization.SmallCaps
                if "small-caps" in value
                else QFont.Capitalization.MixedCase
            )
        elif prop == "letter-spacing" and value.endswith("px"):
            font.setLetterSpacing(
                QFont.SpacingType.AbsoluteSpacing, float(value[:-2])
            )
        elif prop == "color":
            ink = value
    widget.setFont(font)
    if ink is not None:
        role = (
            QPalette.ColorRole.ButtonText
            if isinstance(widget, QAbstractButton)
            else QPalette.ColorRole.WindowText
        )
        widget.setPalette(palette_with(theme, {role: ink}))


def _class_with(widget: QWidget, token: str, on: bool) -> None:
    """Set or clear the boolean flag ``token`` on ``widget``."""
    widget.setProperty(token, bool(on))
    if token == "active":
        if isinstance(widget, QAbstractButton):
            widget.setProperty("aria-pressed", "true" if on else "false")
        widget.update()


def _insert_widget(layout: QLayout, index: int, widget: QWidget) -> None:
    """Qt puts ``insertWidget`` on the box/grid layouts the ribbon containers
    does when the reference element is already gone."""
    if isinstance(layout, QBoxLayout):
        layout.insertWidget(index, widget)
    else:
        layout.addWidget(widget)


def _toolbar_fonts(app: EditorApp) -> tuple[ToolbarFont, ...]:
    """The font-dropdown entries for this instance - .
    Bridges the app's ``ResolvedFontsConfig`` onto the field-identical
    ``ToolbarFontsConfig`` ``solidwriting.layout.clones.toolbar_fonts`` accepts (that
    module is read-only for this phase)."""
    fonts = app.config.fonts
    return toolbar_fonts(
        ToolbarFontsConfig(disable_builtin=fonts.disable_builtin, fonts=fonts.fonts)
    )


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------


def _effective_char(rt: Any, char: Any) -> dict[str, Any]:
    """Return the character format to show: the base run plus any pending style.

    The pending style is what the next typed text would take.
    """
    base: dict[str, Any] = {}
    if char is not None:
        base = {name: getattr(char, name) for name in char.__dataclass_fields__}
    pending = rt.pending_style
    if pending:
        base.update(dict(pending))
    return base


def _list_kind(doc: Any, block: Any) -> Literal["bullet", "number"] | None:
    ref = block.style.list if block is not None else None
    if ref is None:
        return None
    lists = doc.lists or {}
    definition = lists.get(ref.list_id)
    if definition is None or not definition.levels:
        return None
    level = definition.levels[min(ref.level, len(definition.levels) - 1)]
    if level is None:
        return None
    return "bullet" if level.format == "bullet" else "number"


def current_format(app: EditorApp) -> CurrentFormat:
    """The snapshot every ribbon predicate reads (``toggle``/``enable``/
    ``sync_toolbar``). The four object flags come from ``selected_is_image()``/
    ``selected_is_shape()``/``can_group_selection()``/``selected_is_group()`` -
    this editor has no object selection, so they are always False."""
    rt = app.runtime
    # Per-turn memo: a keystroke reaches this probe from four call
    # sites (sync_toolbar, ribbon tabs, floating toolbars, the context menu)
    # and every hit walks runs/styles/para breaks (~5.5ms apiece). The tuple
    # holds STRONG refs to each input the probe reads - doc/selection/
    # cell_selection/pending_style are all rebound (never mutated in place), as
    # are the object-selection attributes the flags derive from - so identity
    # comparison cannot miss a change and id-reuse is impossible.
    memo = getattr(app, "_fmt_memo", None)
    if (
        memo is not None
        and memo[0] is rt.doc
        and memo[1] is rt.selection
        and memo[2] is rt.cell_selection
        and memo[3] is rt.pending_style
        and memo[4] is app._selected_object
        and memo[5] is app._co_selected
    ):
        return memo[6]
    doc = rt.doc
    selection = rt.selection
    focus = selection.focus if selection is not None else None
    block = block_by_id(doc, focus.block_id) if focus is not None else None
    equation_block = (
        get_block_by_id(doc, focus.block_id) if focus is not None else None
    )
    selected_id = getattr(app, "_selected_object", None)
    selected_block = (
        get_block_by_id(doc, selected_id) if isinstance(selected_id, str) else None
    )
    char = (
        style_at_runs(block.runs, focus.offset)
        if (block is not None and focus is not None)
        else None
    )
    inline_equation = bool(
        block is not None
        and focus is not None
        and (
            getattr(char, "equation", None) is not None
            or (
                focus.offset > 0
                and getattr(
                    style_at_runs(block.runs, focus.offset - 1),
                    "equation",
                    None,
                )
                is not None
            )
        )
    )
    effective = _effective_char(rt, char)
    style = block.style if block is not None else None
    loc = locate_paragraph(doc, focus.block_id) if focus is not None else None
    # A block with no named style still reports ``"Normal"``, which the
    # swatch, pencil and manage-styles buttons rely on.
    style_id = (
        style.named_style
        if style is not None and style.named_style is not None
        else ("Normal" if block is not None else None)
    )
    result = CurrentFormat(
        style_id=style_id,
        font_family=effective.get("font_family"),
        font_size_px=effective.get("font_size_px"),
        line_height=style.line_height if style is not None else None,
        bold=effective.get("bold") is True,
        italic=effective.get("italic") is True,
        underline=effective.get("underline") is True,
        strikethrough=effective.get("strikethrough") is True,
        highlight=effective.get("highlight_color") is not None,
        superscript=effective.get("vertical_align") == "super",
        subscript=effective.get("vertical_align") == "sub",
        caps=effective.get("caps") is True,
        small_caps=effective.get("small_caps") is True,
        double_strikethrough=effective.get("double_strikethrough") is True,
        underline_style=effective.get("underline_style"),
        underline_color=effective.get("underline_color"),
        position_px=effective.get("position_px"),
        width_scale_pct=effective.get("width_scale_pct"),
        letter_spacing_px=effective.get("letter_spacing_px"),
        kerning_min_px=effective.get("kerning_min_px"),
        emphasis_mark=effective.get("emphasis_mark"),
        outline=effective.get("outline") is True,
        shadow=effective.get("shadow") is True,
        emboss=effective.get("emboss") is True,
        imprint=effective.get("imprint") is True,
        fit_text_px=effective.get("fit_text_px"),
        align=style.align if style is not None else None,
        direction=style.direction if style is not None else None,
        list_kind=_list_kind(doc, block),
        image_selected=app.selected_is_image(),
        shape_selected=app.selected_is_shape(),
        multiple_shapes_selected=app.can_group_selection(),
        group_selected=app.selected_is_group(),
        in_table=bool(rt.cell_selection)
        or (loc is not None and loc.kind == "cell"),
        in_content_control=(
            sdt_at_position(doc, focus) is not None if focus is not None else False
        ),
        keep_with_next=para_break_value(doc, selection, "keep_with_next"),
        keep_lines_together=para_break_value(doc, selection, "keep_lines_together"),
        page_break_before=para_break_value(doc, selection, "page_break_before"),
        widow_control=para_break_value(doc, selection, "widow_control"),
        in_equation=(
            (
                equation_block is not None
                and getattr(equation_block, "kind", None) == "equation"
            )
            or (
                selected_block is not None
                and getattr(selected_block, "kind", None) == "equation"
            )
            or inline_equation
            or bool(getattr(app, "_active_equation_id", None))
        ),
        in_chart=bool(
            selected_block is not None and getattr(selected_block, "chart", None) is not None
        ),
        in_diagram=bool(
            selected_block is not None and getattr(selected_block, "diagram", None) is not None
        ),
    )
    app._fmt_memo = (
        rt.doc,
        rt.selection,
        rt.cell_selection,
        rt.pending_style,
        app._selected_object,
        app._co_selected,
        result,
    )
    return result


def _sep_palette(theme: ThemeName) -> QPalette:
    """The separator fill, carried on the ``Window`` role."""
    return palette_with(theme, {QPalette.ColorRole.Window: _SEP_HAIRLINE})


def _pop_row_palette(theme: ThemeName, *, hover: bool = False) -> QPalette:
    """One popover row.

    The row has no ground of its own, so every surface and edge role carries
    the panel ground, or the hover fill, while the ink stays the row's own.
    """
    ground = theme_pick(_POP_ROW_HOVER, theme) if hover else colors_for(theme).window
    row_ink = theme_pick(_POP_ROW_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: row_ink,
            QPalette.ColorRole.ButtonText: row_ink,
            QPalette.ColorRole.Light: ground,
            QPalette.ColorRole.Midlight: ground,
            QPalette.ColorRole.Mid: ground,
            QPalette.ColorRole.Dark: ground,
        },
    )


class _PopRowHover(QObject):
    """Hover fill for a popover row.

    Qt has no hover palette role, so the row carries two palettes and swaps
    between them on ``Enter`` and ``Leave``, the same shape the context menu
    uses. The filter installs itself on construction.
    """

    def __init__(self, row: QWidget, theme: ThemeName) -> None:
        super().__init__(row)
        self._row = row
        self._rest = _pop_row_palette(theme)
        self._hover = _pop_row_palette(theme, hover=True)
        row.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            self._row.setPalette(self._hover)
            return False
        if etype == QEvent.Type.Leave:
            self._row.setPalette(self._rest)
            return False
        return False


def _paint_pop_row(row: QWidget, theme: ThemeName) -> None:
    """Give a menu or popover row its ground, ink and hover fill."""
    row.setPalette(_pop_row_palette(theme))
    row.setAutoFillBackground(True)  # the row itself stays transparent
    _PopRowHover(row, theme)


def _pop_action_rule(layout: QLayout, theme: ThemeName) -> None:
    """Insert a hairline above a popover action.

    A one-sided border has no palette role, so the hairline is its own
    one-pixel widget, inserted above the row it separates.
    """
    rule = QWidget()
    rule.setFixedHeight(1)
    rule.setAutoFillBackground(True)
    rule.setPalette(palette_with(theme, {QPalette.ColorRole.Window: _POP_ACTION_RULE}))
    layout.addWidget(rule)


def _paint_pop_label(
    label: QLabel,
    theme: ThemeName,
    *,
    px: int = _META_FONT_PX,
    bold: bool = False,
    center: bool = False,
) -> None:
    """Apply meta-label ink and size to a grid or popover label."""
    label.setPalette(
        palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(_POP_META_TEXT, theme)})
    )
    font = label.font()
    font.setPixelSize(px)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)  # ``font-weight:600``
    label.setFont(font)
    if center:
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)  # ``text-align:center``


def _paint_pop_select(select: QComboBox, theme: ThemeName) -> None:
    """Apply ground, ink, edge and the 12 px face to a popover select."""
    select.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: theme_pick(_SELECT_FILL, theme),
                QPalette.ColorRole.Base: theme_pick(_SELECT_FILL, theme),
                QPalette.ColorRole.Button: theme_pick(_SELECT_FILL, theme),
                QPalette.ColorRole.WindowText: theme_pick(_SELECT_TEXT, theme),
                QPalette.ColorRole.Text: theme_pick(_SELECT_TEXT, theme),
                QPalette.ColorRole.ButtonText: theme_pick(_SELECT_TEXT, theme),
                QPalette.ColorRole.Light: theme_pick(_SELECT_EDGE, theme),
                QPalette.ColorRole.Mid: theme_pick(_SELECT_EDGE, theme),
                QPalette.ColorRole.Dark: theme_pick(_SELECT_EDGE, theme),
            },
        )
    )
    font = select.font()
    font.setPixelSize(_SELECT_FONT_PX)
    select.setFont(font)


@dataclass(frozen=True, slots=True, kw_only=True)
class EnableBinding:

    widget: QAbstractButton
    enabled: Callable[[CurrentFormat], bool]
    title: str
    hint: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MenuItem:

    label: str
    on_click: Callable[[], Any]
    sample: str | None = None
    current: bool = False
    enabled: bool = True
    tooltip: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RibbonAction:

    title: str
    icon: str
    run: Callable[[], None]


# ---------------------------------------------------------------------------
# module-level helpers + the child-preview/host adapters
# ---------------------------------------------------------------------------


def text_value(value: Any) -> str:
    """Text form for the numeric option values this module sets.
    1.0 becomes ``"1"`` and 12.5 stays ``"12.5"``; Qt's ``QVariant``
    stringification would keep the ``.0`` and miss ``findData``."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _pct(zoom: float) -> int:
    """Round zoom × 100 half away from zero."""
    return int(math.floor(zoom * 100 + 0.5)) if zoom >= 0 else int(math.ceil(zoom * 100 - 0.5))
