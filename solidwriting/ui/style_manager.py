# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The dialog is one non-blocking surface with three columns: a left rail listing every style
grouped by kind, a center editor pane swapped through the per-kind ``mount_*_style_editor``
registry and a right live preview fed by a child document. Edits resolve against a DRAFT
stylesheet, so the preview updates before the change is committed; on Apply the spec becomes
an editor command (``upsert_named_style`` and friends)."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from typing import Any, Final, Literal, Protocol, cast

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPaintEvent, QPalette, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import (
    NamedStyleSpec,
    delete_list_definition,
    delete_named_style,
    delete_table_style,
    merge_duplicate_styles,
    set_default_style,
    upsert_list_definition,
    upsert_named_style,
    upsert_table_style,
)
from solidwriting.editor.state import Command
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CellMargin,
    CharStyle,
    Document,
    Paragraph,
    ParaStyle,
    Run,
)
from solidwriting.model.lists import ListDefinition, bullet_list_definition
from solidwriting.model.stylesheet import (
    NamedStyle,
    NamedStyleType,
    Stylesheet,
    default_stylesheet,
    descendants_of,
    merge_duplicate_named_styles,
    resolve_char_style,
    resolve_style,
    style_by_id,
    style_type,
)
from solidwriting.model.table_styles import TableCondProps, TableStyle
from solidwriting.ui.context_menu import MenuEntry, MenuItem, MenuSeparator, show_context_menu
from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_bounds,
)
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    build_palette,
    colors_for,
    install_drag_scroll,
    palette_with,
    scrollbar_stylesheet,
    theme_pick,
)
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.style_editor_list import (
    ListStyleController,
    ListStyleEditorInit,
    mount_list_style_editor,
)
from solidwriting.ui.style_editor_table import (
    TableStyleController,
    TableStyleEditorInit,
    mount_table_style_editor,
)
from solidwriting.ui.style_editor_text import (
    BasedOnOption,
    StyleEditorController,
    TextStyleEditorInit,
    mount_text_style_editor,
)
from solidwriting.ui.ui_tokens import (
    accent_button_hover_palette,
    accent_button_palette,
    tokens_for,
)

__all__ = [
    "FALLBACK_CHAR",
    "FALLBACK_PARA",
    "KIND_LABELS",
    "KIND_ORDER",
    "ChildContent",
    "ChildPreview",
    "ChildRenderOptions",
    "HeldPane",
    "RailCard",
    "SampleSpec",
    "StyleKind",
    "StyleManagerController",
    "StyleManagerEditor",
    "StyleManagerHandle",
    "StyleManagerOptions",
    "StyleManagerWidgets",
    "based_on_options",
    "default_table_style",
    "derive_id",
    "sample_blocks",
    "sample_spec",
    "show_style_manager",
    "style_sample_char",
]

StyleKind = Literal["paragraph", "character", "list", "table"]

KIND_LABELS: Final[dict[StyleKind, str]] = {
    "paragraph": "Paragraph styles",
    "character": "Character styles",
    "list": "List styles",
    "table": "Table styles",
}

KIND_ORDER: Final[tuple[StyleKind, ...]] = ("paragraph", "character", "list", "table")

FALLBACK_CHAR: Final[dict[str, Any]] = {
    "font_family": "Georgia, serif",
    "font_size_px": 16,
    "bold": False,
    "italic": False,
    "underline": False,
    "strikethrough": False,
    "color": "#202124",
}

FALLBACK_PARA: Final[dict[str, Any]] = {
    "align": "left",
    "line_height": 1.5,
    "space_before_px": 0,
    "space_after_px": 0,
    "indent_first_line_px": 0,
    "indent_left_px": 0,
}

_NEW_TABLE_BORDER: Final[CellBorder] = CellBorder(color="#bfbfbf", width_px=1.0)

#: The rail and preview-column ground, per theme.
_LIST_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_window for theme in THEME_NAMES
}
_PREVIEW_COL_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_window for theme in THEME_NAMES
}

#: The section-head ink, the card name ink and the badge ink.
_SECTION_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
_CARD_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_BADGE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

#: The empty-group ink and the preview caption ink, per theme.
_EMPTY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
_TTL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: The card hover ground, and the selected card's ground/border.
_CARD_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}
_CARD_SEL_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_subtle for theme in THEME_NAMES
}
_CARD_SEL_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).focus_ring for theme in THEME_NAMES
}
#: Unselected card frame and its hover twin.
_CARD_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}
_CARD_HOVER_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}

#: Document samples keep white paper across themes.
_PREVIEW_EDGE: Final = "#dadce0"
_PREVIEW_GROUND: Final = "#ffffff"
_SWATCH_GROUND: Final = "#ffffff"

#: The button ground/ink/border and its hover ground, per theme.
_BUTTON_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_BUTTON_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}
_BUTTON_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_BUTTON_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}

#: The primary button's ground/ink and its hover ground.
_PRIMARY_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_PRIMARY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}
_PRIMARY_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_hover_fill for theme in THEME_NAMES
}

#: The delete button's hover ground/border/ink, per theme.
_DANGER_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_fill for theme in THEME_NAMES
}
_DANGER_HOVER_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}
_DANGER_HOVER_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).danger_ink for theme in THEME_NAMES
}

#: The dialog design's font ladder, in pixels (the dialog body is 13px).
_PANEL_FONT_PX = 13
_HEADING_FONT_PX = 11
_CARD_FONT_PX = 13
_BADGE_FONT_PX = 10
_EMPTY_FONT_PX = 12
_TTL_FONT_PX = 11
_BTN_FONT_PX = 13

_CHAR_FIELDS: Final[frozenset[str]] = frozenset(f.name for f in fields(CharStyle))
_PARA_FIELDS: Final[frozenset[str]] = frozenset(f.name for f in fields(ParaStyle))


# the child-document seam


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildRenderOptions:

    padding: int = 0
    fit: bool = False
    width_px: int | None = None
    max_height_px: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChildContent:
    """
    Only the fields of the ``kind`` in play are set: ``blocks`` for
    ``"blocks"``, ``list_def``+``levels`` for ``"listSample"``,
    ``table_style``+``rows``+``cols`` for ``"tableSample"`` and
    ``style_id``+``sample_text`` for ``"styleSample"``.
    """

    kind: Literal["blocks", "listSample", "tableSample", "styleSample"]
    blocks: tuple[Paragraph, ...] = ()
    list_def: ListDefinition | None = None
    table_style: TableStyle | None = None
    style_id: str | None = None
    sample_text: str | None = None
    levels: int | None = None
    rows: int | None = None
    cols: int | None = None


class ChildPreview(Protocol):
    """
    The host injects the real renderer (layout-engine paint) or a test double.
    """

    def render(
        self, host: QWidget, content: ChildContent, opts: ChildRenderOptions
    ) -> None:
        ...

    def destroy(self) -> None:
        ...


# swatch typography


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleSpec:
    """The typography one ``AaBbCc`` swatch paints with (the fitted sample).

    ``px`` is the FITTED size - ``font_size_px`` scaled by the fit zoom, so a
    swatch never outgrows its box and never grows past the style's own size.
    ``family`` is the FIRST family of the font stack (Qt resolves one family
    per widget).

    :meth:`qss` emits the declarations on the swatch's own sheet: an ancestor
    rule (the gallery's ``.style-card .preview``) outranks ``QWidget.setFont``
    (probe-verified), while a widget's own sheet outranks its ancestors.
    """

    family: str
    px: float
    bold: bool
    italic: bool
    colour: str

    def font(self) -> QFont:
        """The :class:`QFont` the fit measured this swatch with."""
        qfont = QFont(self.family)
        qfont.setPixelSize(max(1, round(self.px)))
        qfont.setBold(self.bold)
        qfont.setItalic(self.italic)
        return qfont

    def qss(self) -> str:
        """The widget-level declarations (Qt takes numeric ``font-weight``)."""
        return (
            f"font-family: {self.family}; font-size: {self.px:.4g}px;"
            f" font-weight: {700 if self.bold else 400};"
            f" font-style: {'italic' if self.italic else 'normal'};"
            f" color: {self.colour};"
        )


def style_sample_char(sheet: Stylesheet, style_id: str) -> tuple[dict[str, Any], float]:
    """
    Returns the resolved ``char`` record (``{...FALLBACK_CHAR, ...default.char,
    ...target.char}``) plus the paragraph's ``line_height`` - the two inputs
    the fit math needs. An id absent from ``sheet`` resolves to nothing, so
    the swatch falls back to the default style.
    """
    base = resolve_style(sheet, sheet.default_style_id)
    target = resolve_style(sheet, style_id)
    char = {**FALLBACK_CHAR, **base.char, **target.char}
    para = {**FALLBACK_PARA, **base.para, **target.para}
    return char, float(para.get("line_height", 1.5))


def sample_spec(
    char: Mapping[str, Any],
    *,
    text: str,
    line_height: float = 1.5,
    fit: bool = False,
    box_w: int | None = None,
    box_h: int | None = None,
    ink: str | None = None,
) -> SampleSpec:
    """``content_w``/``content_h`` are the laid-out sample's bounds: the text at its natural
    size, and a line box of ``max(natural, line_height * font_size)`` - which is why a 1.5
    line-height makes every gallery swatch land on the same fitted size. The zoom shrinks
    only: ``min(1, box_w / content_w, box_h / content_h)``; ``box_w=None`` means no width cap
    (ratio 1) and ``box_h=None`` no height cap (infinite).

    ``ink`` overrides ONLY the emitted colour, leaving family, size, weight and style as the
    document style's. A swatch is data about the style, so the default stays the style's own
    """
    stack = str(char.get("font_family", FALLBACK_CHAR["font_family"]))
    from PySide6.QtGui import QFontDatabase

    _font_subst: dict[str, tuple[str, ...]] = {
        "calibri": ("Carlito", "Liberation Sans"),
        "cambria": ("Caladea", "Liberation Serif"),
        "times new roman": ("Liberation Serif", "Tinos"),
        "arial": ("Liberation Sans", "Arimo"),
        "georgia": ("Gelasio", "Liberation Serif"),
        "courier new": ("Liberation Mono", "Cousine"),
    }
    available = {f.lower(): f for f in QFontDatabase.families()}
    family = ""
    candidates = [p.strip().strip("\"'") for p in stack.split(",") if p.strip().strip("\"'")]
    for cand in candidates:
        low = cand.lower()
        if low in available:
            family = available[low]
            break
        for alt in _font_subst.get(low, ()):
            if alt.lower() in available:
                family = available[alt.lower()]
                break
        if family:
            break
    if not family:
        family = (
            candidates[0]
            if candidates
            else str(FALLBACK_CHAR["font_family"]).split(",")[0]
        )
    px = float(char.get("font_size_px", FALLBACK_CHAR["font_size_px"]))
    bold = bool(char.get("bold", False))
    italic = bool(char.get("italic", False))
    colour = str(char.get("color", FALLBACK_CHAR["color"])) if ink is None else ink

    font = QFont(family)
    font.setPixelSize(max(1, round(px)))
    font.setBold(bold)
    font.setItalic(italic)
    metrics = QFontMetricsF(font)
    content_w = max(1.0, metrics.horizontalAdvance(text))
    content_h = max(1.0, max(metrics.height(), line_height * px))

    zoom = 1.0
    if fit:
        width_zoom = 1.0 if not box_w else float(box_w) / content_w
        height_zoom = float("inf") if box_h is None else float(box_h) / content_h
        zoom = min(1.0, width_zoom, height_zoom)
    return SampleSpec(family=family, px=px * zoom, bold=bold, italic=italic, colour=colour)


class StyleManagerEditor(Protocol):

    def get_document(self) -> Document:
        ...

    def dispatch(self, cmd: Command) -> None:
        ...

    def create_child(self) -> ChildPreview:
        ...

    def focus(self) -> None:
        ...


@dataclass(frozen=True, slots=True, kw_only=True)
class StyleManagerOptions:
    """``initial_selection`` is the ``(kind, id)`` pair to preselect;
    ``theme`` names the dialog theme."""

    editor: StyleManagerEditor
    initial_selection: tuple[StyleKind, str] | None = None
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True, kw_only=True)
class StyleManagerWidgets:
    """The dialog's stable controls."""

    list_host: QWidget
    editor_host: QWidget
    preview_col: QWidget
    prev_host: QWidget
    new_btn: QPushButton
    del_btn: QPushButton
    merge_btn: QPushButton
    apply_btn: QPushButton
    close_btn: QPushButton
    list_inner: QWidget | None = None
    filter_input: QLineEdit | None = None
    count_label: QLabel | None = None
    summary_label: QLabel | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RailCard:
    """One left-rail card; ``badge`` is the ``default`` pill."""

    kind: StyleKind
    id: str
    widget: QPushButton
    name_label: QLabel
    badge: QLabel | None
    swatch: QWidget


@dataclass(frozen=True, slots=True, kw_only=True)
class HeldPane:

    kind: Literal["text", "list", "table"]
    ctl: StyleEditorController | ListStyleController | TableStyleController


def _char_style(delta: Mapping[str, Any]) -> CharStyle:
    merged = {**FALLBACK_CHAR, **dict(delta)}
    return CharStyle(**{k: v for k, v in merged.items() if k in _CHAR_FIELDS})


def _para_style(delta: Mapping[str, Any]) -> ParaStyle:
    merged = {**FALLBACK_PARA, **dict(delta)}
    return ParaStyle(**{k: v for k, v in merged.items() if k in _PARA_FIELDS})


def sample_blocks(spec: NamedStyleSpec, sheet: Stylesheet) -> tuple[Paragraph, ...]:
    draft_id = spec.id if spec.id is not None else "__sw_draft__"
    draft = NamedStyle(
        id=draft_id,
        name=spec.name or "Sample",
        type=spec.type,
        char=dict(spec.char or {}),
        para=dict(spec.para or {}),
        based_on=spec.based_on,
    )
    draft_sheet = replace(
        sheet,
        styles=tuple(x for x in sheet.styles if x.id != draft_id) + (draft,),
    )
    d = resolve_style(draft_sheet, draft_sheet.default_style_id)
    para = _para_style(d.para)
    if spec.type == "character":
        base_char = _char_style(d.char)
        styled = _char_style({**d.char, **resolve_char_style(draft_sheet, draft_id)})
        return (
            Paragraph(
                id="sw-sm-prev",
                revision=0,
                runs=(
                    Run(text="Normal text, ", style=base_char),
                    Run(text="styled sample", style=styled),
                    Run(text=", normal text.", style=base_char),
                ),
                style=para,
            ),
        )
    r = resolve_style(draft_sheet, draft_id)
    char = _char_style(r.char)
    p_para = _para_style(r.para)
    return (
        Paragraph(
            id="sw-sm-prev",
            revision=0,
            style=p_para,
            runs=(
                Run(
                    text="The quick brown fox jumps over the lazy dog. 0123456789",
                    style=char,
                ),
            ),
        ),
    )


def based_on_options(
    kind: NamedStyleType, current_id: str | None, sheet: Stylesheet
) -> tuple[BasedOnOption, ...]:
    excl = descendants_of(sheet, current_id) if current_id else set()
    return tuple(
        BasedOnOption(id=x.id, name=x.name)
        for x in sheet.styles
        if style_type(x) == kind and x.id != current_id and x.id not in excl
    )


def default_table_style(id: str) -> TableStyle:
    whole = TableCondProps(
        borders=CellBorders(
            top=_NEW_TABLE_BORDER,
            right=_NEW_TABLE_BORDER,
            bottom=_NEW_TABLE_BORDER,
            left=_NEW_TABLE_BORDER,
        ),
        margin=CellMargin(top=1, right=6, bottom=1, left=6),
    )
    return TableStyle(
        id=id,
        name="New Table Style",
        row_band_size=1,
        conds={
            "wholeTable": whole,
            "firstRow": TableCondProps(
                shading="#4472c4", char={"bold": True, "color": "#ffffff"}
            ),
            "band1Horz": TableCondProps(shading="#d9e2f3"),
        },
    )


def derive_id(spec: NamedStyleSpec) -> str:
    if spec.id is not None:
        return spec.id
    return re.sub(r"\s+", "", spec.name.strip())


def _clear(layout: QLayout | None, retired: deque[QWidget]) -> None:
    """
    A widget taken out of its layout and dropped is IMMEDIATELY
    Python-owned and freed - and a C++ delete cascades to every child.  The
    removed subtrees therefore go into ``inactive`` (same shape as
    ``symbol_picker._clear`` / ``field_constructor._clear``): freed by a later
    rebuild, never mid-signal and never while ``_TextChildPreview`` still
    holds a label inside them.
    """
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        if item is None:
            break
        w = item.widget()
        if w is not None:
            w.setParent(None)
            retired.append(w)  # freed by a later rebuild


def _column(name: str, *, spacing: int, margins: int) -> tuple[QWidget, QVBoxLayout]:
    """One body column: a named widget plus its flow layout."""
    w = QWidget()
    w.setObjectName(name)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(margins, margins, margins, margins)
    lay.setSpacing(spacing)
    return w, lay


def _ground(widget: QWidget, theme: ThemeName, fill: str) -> None:
    """Fill one body column from a inactive background literal.

    ``Button`` rides along with ``Window``: a widget nested in a QPushButton
    (a rail swatch is) takes its autoFill ground from ``Button``, so a column
    or a swatch that only sets ``Window`` paints the theme's button colour
    instead of its own fill.
    """
    widget.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: fill,
                QPalette.ColorRole.Base: fill,
                QPalette.ColorRole.AlternateBase: fill,
                QPalette.ColorRole.Button: fill,
            },
        )
    )
    widget.setAutoFillBackground(True)


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _caption(
    label: QLabel,
    *,
    theme: ThemeName,
    ink: dict[ThemeName, str],
    px: int,
    tracking: float | None = None,
) -> None:
    """Give one caption its inactive pixel size, caps, tracking and ink."""
    font = label.font()
    font.setPixelSize(px)
    font.setWeight(QFont.Weight.Bold)
    font.setCapitalization(QFont.Capitalization.AllUppercase)
    if tracking is not None:
        font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, tracking)
    label.setFont(font)
    label.setPalette(_label_palette(theme, ink))


def _card_palette(
    theme: ThemeName,
    *,
    fill: str,
    border: str | None = None,
) -> QPalette:
    """One rail card: the card ink on ``fill``, plus an optional frame colour.

    ``fill`` doubles as the frame: an unselected card wears the rail's own
    ground, which is how a transparent 1 px border looked
    once Qt's button style painted its 1px frame from ``Light``/``Mid``/``Dark``.
    """
    edge = fill if border is None else border
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: fill,
            QPalette.ColorRole.Button: fill,
            QPalette.ColorRole.WindowText: theme_pick(_CARD_TEXT, theme),
            QPalette.ColorRole.Text: theme_pick(_CARD_TEXT, theme),
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


def _card_hover_palette(theme: ThemeName, *, fill: str, border: str) -> QPalette:
    """The card hover twin: ground plus the card ink, frame unchanged."""
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: fill,
            QPalette.ColorRole.Button: fill,
            QPalette.ColorRole.WindowText: theme_pick(_CARD_TEXT, theme),
            QPalette.ColorRole.Text: theme_pick(_CARD_TEXT, theme),
            QPalette.ColorRole.Light: border,
            QPalette.ColorRole.Mid: border,
            QPalette.ColorRole.Dark: border,
        },
    )


def _button_palette(theme: ThemeName) -> QPalette:
    """One regular footer button: the ground/ink/border triple."""
    ground, ink, edge = (
        theme_pick(_BUTTON_FILL, theme),
        theme_pick(_BUTTON_TEXT, theme),
        theme_pick(_BUTTON_BORDER, theme),
    )
    pal = palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )
    t = tokens_for(theme)
    disabled = QPalette.ColorGroup.Disabled
    pal.setColor(disabled, QPalette.ColorRole.Button, t.surface_subtle)
    pal.setColor(disabled, QPalette.ColorRole.Window, t.surface_subtle)
    pal.setColor(disabled, QPalette.ColorRole.ButtonText, t.ink_muted)
    pal.setColor(disabled, QPalette.ColorRole.WindowText, t.ink_muted)
    pal.setColor(disabled, QPalette.ColorRole.Text, t.ink_muted)
    pal.setColor(disabled, QPalette.ColorRole.Light, t.border_subtle)
    pal.setColor(disabled, QPalette.ColorRole.Mid, t.border_subtle)
    pal.setColor(disabled, QPalette.ColorRole.Dark, t.border_subtle)
    return pal


def _button_hover_palette(theme: ThemeName) -> QPalette:
    """The button hover twin (ground only)."""
    fill = theme_pick(_BUTTON_HOVER_FILL, theme)
    ink = theme_pick(_BUTTON_TEXT, theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: fill,
            QPalette.ColorRole.Button: fill,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
        },
    )


def _primary_palette(theme: ThemeName) -> QPalette:
    """The Apply button: the primary ground/ink/border."""
    return accent_button_palette(theme)


def _primary_hover_palette(theme: ThemeName) -> QPalette:
    """The primary hover twin (ground only)."""
    return accent_button_hover_palette(theme)


def _danger_hover_palette(theme: ThemeName) -> QPalette:
    """The Delete hover twin: ground, border and ink."""
    ground, edge, ink = (
        theme_pick(_DANGER_HOVER_FILL, theme),
        theme_pick(_DANGER_HOVER_BORDER, theme),
        theme_pick(_DANGER_HOVER_TEXT, theme),
    )
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: ground,
            QPalette.ColorRole.Button: ground,
            QPalette.ColorRole.WindowText: ink,
            QPalette.ColorRole.ButtonText: ink,
            QPalette.ColorRole.Text: ink,
            QPalette.ColorRole.Light: edge,
            QPalette.ColorRole.Mid: edge,
            QPalette.ColorRole.Dark: edge,
        },
    )


class _HoverSwap(QObject):
    """Swap one widget between its rest and its hover palette.

    Qt has no hover role, so the widget
    carries two palettes and swaps between them on ``Enter``/``Leave``. The
    rest state's own auto-fill flag is restored on ``Leave`` - a rail card
    fills only when a hover or a selection says so.
    """

    def __init__(self, widget: QWidget, rest: QPalette, hover: QPalette) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
        self._auto_fill = widget.autoFillBackground()
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        del obj
        etype = event.type()
        if etype == QEvent.Type.Enter:
            if not self._widget.isEnabled():
                return False
            self._widget.setPalette(self._hover)
            self._widget.setAutoFillBackground(True)
            return False
        if etype == QEvent.Type.Leave:
            self._widget.setPalette(self._rest)
            self._widget.setAutoFillBackground(self._auto_fill)
            return False
        return False


class _OutlinedButton(QPushButton):
    """Push button that paints a crisp rounded frame from its QPalette without QSS."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        pal = self.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fill = pal.color(QPalette.ColorRole.Button)
        edge = pal.color(QPalette.ColorRole.Light)
        ink = pal.color(QPalette.ColorRole.ButtonText)
        if not self.isEnabled():
            painter.setOpacity(0.55)
        focused = bool(opt.state & QStyle.StateFlag.State_HasFocus)
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1.5 if focused else 1.0))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 4.0, 4.0)
        painter.setFont(self.font())
        painter.setPen(ink)
        painter.drawText(
            self.rect().adjusted(8, 0, -8, 0),
            int(Qt.AlignmentFlag.AlignCenter),
            self.text(),
        )
        painter.end()


class _RailCard(QPushButton):
    """A rail card that paints its rest frame and selection accent."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._selected = False

    def set_selected(self, selected: bool) -> None:
        """Paint (or stop painting) the selection frame and accent bar."""
        self._selected = selected
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)
        edge = self.palette().color(QPalette.ColorGroup.Current, QPalette.ColorRole.Light)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        rect = self.rect().adjusted(0, 0, -1, -1)
        if self._selected:
            painter.setPen(QPen(QColor(edge), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 4.0, 4.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(edge))
            bar = self.rect().adjusted(2, 4, -self.rect().width() + 5, -4)
            painter.drawRoundedRect(bar, 1.5, 1.5)
        else:
            painter.setPen(QColor(edge))
            painter.drawRect(rect)
        painter.end()


class StyleManagerController:

    __slots__ = (
        "_editor",
        "_child",
        "_shell",
        "_widgets",
        "_theme",
        "_sel_kind",
        "_sel_id",
        "_held",
        "_rail",
        "_retired",
        "_on_close",
        "_closed",
        "_filter_text",
        "_compact_footer",
        "_on_editor_requested",
        # Re-entrancy coalescing for refresh()/rebuild_list().
        "_refreshing",
        "_refresh_pending",
        "_rebuilding",
        "_rebuild_pending",
        # PySide holds a weak reference to a bound-method receiver.
        "__weakref__",
    )

    def __init__(
        self,
        shell: DialogShell,
        widgets: StyleManagerWidgets,
        editor: StyleManagerEditor,
        child: ChildPreview,
        on_close: Callable[[], None] | None,
        theme: ThemeName = "light",
    ) -> None:
        self._shell = shell
        self._widgets = widgets
        self._editor = editor
        self._child = child
        self._on_close = on_close
        self._theme = theme
        self._closed = False
        self._filter_text = ""
        self._compact_footer = False
        self._on_editor_requested: Callable[[], None] | None = None
        self._refreshing = False
        self._refresh_pending = False
        self._rebuilding = False
        self._rebuild_pending = False
        self._sel_kind: StyleKind = "paragraph"
        self._sel_id: str | None = None  # null = an unsaved new style
        self._held: HeldPane | None = None
        self._rail: list[RailCard] = []
        self._retired: deque[QWidget] = deque(maxlen=32)  

    # state seams

    @property
    def widgets(self) -> StyleManagerWidgets:
        """The dialog's stable controls."""
        return self._widgets

    @property
    def sel_kind(self) -> StyleKind:
        return self._sel_kind

    @property
    def sel_id(self) -> str | None:
        return self._sel_id

    @property
    def held(self) -> HeldPane | None:
        return self._held

    @property
    def rail(self) -> tuple[RailCard, ...]:
        """The left-rail cards, in rebuild order."""
        return tuple(self._rail)

    # -- data access ---------------------------------------------------------

    def sheet(self) -> Stylesheet:
        sheet = self._editor.get_document().stylesheet
        return default_stylesheet() if sheet is None else sheet

    def lists(self) -> dict[str, ListDefinition]:
        return self._editor.get_document().lists or {}

    def table_styles(self) -> dict[str, TableStyle]:
        return self._editor.get_document().table_styles or {}

    # -- preview -------------------------------------------------------------

    def sample_blocks(self, spec: NamedStyleSpec) -> tuple[Paragraph, ...]:
        return sample_blocks(spec, self.sheet())

    def refresh_preview(self) -> None:
        h = self._held
        if h is None:  # nothing held: the preview host stays empty
            _clear(self._widgets.prev_host.layout(), self._retired)
            return
        try:  
            if h.kind == "list":
                list_ctl = cast(ListStyleController, h.ctl)
                content = ChildContent(kind="listSample", list_def=list_ctl.read())
            elif h.kind == "table":
                table_ctl = cast(TableStyleController, h.ctl)
                content = ChildContent(kind="tableSample", table_style=table_ctl.read())
            else:
                text_ctl = cast(StyleEditorController, h.ctl)
                content = ChildContent(
                    kind="blocks", blocks=self.sample_blocks(text_ctl.read())
                )
            self._child.render(self._widgets.prev_host, content, ChildRenderOptions(padding=8))
        except Exception:  # noqa: BLE001 - the preview stays best-effort
            pass

    # -- editor pane ---------------------------------------------------------

    def _mount_text_pane(self, spec: NamedStyleSpec, is_new: bool) -> None:
        self._dispose_held()
        _clear(self._widgets.editor_host.layout(), self._retired)
        s = self.sheet()
        if spec.based_on or spec.id:
            if spec.id and style_by_id(s, spec.id):
                draft_sheet = s
            else:
                draft = NamedStyle(
                    id=spec.id if spec.id is not None else "__sw_draft__",
                    name=spec.name,
                    type=spec.type,
                    char=dict(spec.char or {}),
                    para=dict(spec.para or {}),
                    based_on=spec.based_on,
                )
                draft_sheet = replace(s, styles=(*s.styles, draft))
            resolved = resolve_style(
                draft_sheet, spec.id if spec.id is not None else "__sw_draft__"
            )
        else:
            resolved = None  # a brand-new style resolves against nothing
        ctl = mount_text_style_editor(
            self._widgets.editor_host,
            TextStyleEditorInit(
                spec=spec,
                resolved_char={} if resolved is None else resolved.char,
                resolved_para={} if resolved is None else resolved.para,
                based_on_options=based_on_options(spec.type, spec.id, s),
                is_new=is_new,
            ),
            theme=self._theme,
        )
        self._held = HeldPane(kind="text", ctl=ctl)
        ctl.on_change(self.refresh_preview)
        self.refresh_preview()
        self.sync_footer()

    def _mount_list_pane(self, definition: ListDefinition, is_new: bool) -> None:
        self._dispose_held()
        _clear(self._widgets.editor_host.layout(), self._retired)
        ctl = mount_list_style_editor(
            self._widgets.editor_host,
            ListStyleEditorInit(definition=definition, is_new=is_new),
            theme=self._theme,
        )
        self._held = HeldPane(kind="list", ctl=ctl)
        ctl.on_change(self.refresh_preview)
        self.refresh_preview()
        self.sync_footer()

    def _mount_table_pane(self, style: TableStyle, is_new: bool) -> None:
        self._dispose_held()
        _clear(self._widgets.editor_host.layout(), self._retired)
        ctl = mount_table_style_editor(
            self._widgets.editor_host,
            TableStyleEditorInit(style=style, is_new=is_new),
            theme=self._theme,
        )
        self._held = HeldPane(kind="table", ctl=ctl)
        ctl.on_change(self.refresh_preview)
        self.refresh_preview()
        self.sync_footer()

    def _dispose_held(self) -> None:
        if self._held is not None:
            self._held.ctl.dispose()
            self._held = None

    # -- selection -----------------------------------------------------------

    def set_editor_requester(self, callback: Callable[[], None] | None) -> None:
        """Register the host hook that reveals the editor pane on narrow layouts."""
        self._on_editor_requested = callback

    def set_compact_footer(self, compact: bool) -> None:
        """Use short footer labels on narrow dialogs so buttons never clip."""
        self._compact_footer = compact
        self._sync_footer_labels()

    def _sync_footer_labels(self) -> None:
        sheet = self.sheet()
        dupes = len(merge_duplicate_named_styles(sheet).remap)
        if self._compact_footer:
            self._widgets.new_btn.setText("New")
            self._widgets.merge_btn.setText(f"Merge ({dupes})" if dupes > 0 else "Merge")
        else:
            self._widgets.new_btn.setText("New \u25be")
            self._widgets.merge_btn.setText(
                f"Merge duplicates ({dupes})" if dupes > 0 else "Merge duplicates"
            )

    def select_style(self, kind: StyleKind, id: str) -> None:
        self._sel_kind = kind
        self._sel_id = id
        if kind == "paragraph" or kind == "character":
            st = style_by_id(self.sheet(), id)
            if st is None:
                return
            spec = NamedStyleSpec(
                id=id,
                name=st.name,
                type=style_type(st),
                char=dict(st.char),
                para=dict(st.para),
                based_on=st.based_on,
            )
            self._mount_text_pane(spec, False)
        elif kind == "list":
            definition = self.lists().get(id)
            if definition is not None:
                self._mount_list_pane(definition, False)
        else:
            table_st = self.table_styles().get(id)
            if table_st is not None:
                self._mount_table_pane(table_st, False)
        self.rebuild_list()
        self._reveal_editor_pane()

    def _reveal_editor_pane(self) -> None:
        if self._on_editor_requested is not None:
            self._on_editor_requested()

    def new_style(self, kind: StyleKind, seed_from: NamedStyle | None = None) -> None:
        self._sel_kind = kind
        self._sel_id = None
        if kind == "paragraph" or kind == "character":
            base = self.sheet().default_style_id if kind == "paragraph" else None
            if seed_from is not None:
                spec = NamedStyleSpec(
                    name=f"{seed_from.name} Copy",
                    type=kind,
                    char=dict(seed_from.char),
                    para=dict(seed_from.para),
                    based_on=seed_from.based_on,
                )
            else:
                spec = NamedStyleSpec(
                    name=(
                        "New Character Style" if kind == "character" else "New Paragraph Style"
                    ),
                    type=kind,
                    char={},
                    para={},
                    based_on=base,
                )
            self._mount_text_pane(spec, True)
        elif kind == "list":  # a unique id so it can't clobber a definition
            n = 1
            while f"custom-list-{n}" in self.lists():
                n += 1
            self._mount_list_pane(bullet_list_definition(f"custom-list-{n}", "\u2022"), True)
        else:
            n = 1
            while f"CustomTable{n}" in self.table_styles():
                n += 1
            self._mount_table_pane(default_table_style(f"CustomTable{n}"), True)
        self.rebuild_list()
        self._reveal_editor_pane()

    # -- rail ----------------------------------------------------------------

    def card_entries(
        self, kind: StyleKind, st: NamedStyle, is_default: bool
    ) -> tuple[MenuEntry, ...]:
        """Public so the entries are inspectable without a QMenu."""
        return (
            MenuItem(
                kind="item",
                label="Modify",
                on_click=lambda: self.select_style(kind, st.id),
            ),
            MenuItem(
                kind="item",
                label="Duplicate",
                on_click=lambda: self.new_style(kind, st),
            ),
            MenuSeparator(kind="sep"),
            MenuItem(
                kind="item",
                label="Set as default",
                disabled=kind != "paragraph" or is_default,
                on_click=lambda: self._set_default(st.id),
            ),
            MenuItem(
                kind="item",
                label="Delete",
                danger=True,
                disabled=is_default,
                on_click=lambda: self.delete_style(kind, st.id),
            ),
        )

    def list_card_entries(self, definition: ListDefinition) -> tuple[MenuEntry, ...]:
        return (
            MenuItem(
                kind="item",
                label="Modify",
                on_click=lambda: self.select_style("list", definition.id),
            ),
            MenuItem(
                kind="item",
                label="Delete",
                danger=True,
                on_click=lambda: self.delete_style("list", definition.id),
            ),
        )

    def table_card_entries(self, st: TableStyle) -> tuple[MenuEntry, ...]:
        return (
            MenuItem(
                kind="item",
                label="Modify",
                on_click=lambda: self.select_style("table", st.id),
            ),
            MenuItem(
                kind="item",
                label="Delete",
                danger=True,
                on_click=lambda: self.delete_style("table", st.id),
            ),
        )

    def new_menu_entries(self) -> tuple[MenuEntry, ...]:
        return (
            MenuItem(
                kind="item",
                label="Paragraph style",
                on_click=lambda: self.new_style("paragraph"),
            ),
            MenuItem(
                kind="item",
                label="Character style",
                on_click=lambda: self.new_style("character"),
            ),
            MenuItem(
                kind="item",
                label="List style",
                on_click=lambda: self.new_style("list"),
            ),
            MenuItem(
                kind="item",
                label="Table style",
                on_click=lambda: self.new_style("table"),
            ),
        )

    def _set_default(self, id: str) -> None:
        self._editor.dispatch(set_default_style(id))
        self.rebuild_list()

    def _paint_card(self, card: _RailCard, name_label: QLabel, selected: bool) -> None:
        """Give one rail card its ink, readable weight and hover twin."""
        theme = self._theme
        fill = theme_pick(_CARD_SEL_FILL, theme) if selected else theme_pick(_LIST_FILL, theme)
        edge = (
            theme_pick(_CARD_SEL_BORDER, theme)
            if selected
            else theme_pick(_CARD_EDGE, theme)
        )
        rest = _card_palette(theme, fill=fill, border=edge)
        card.setPalette(rest)
        card.setFlat(True)  # the frame and accent bar are painted in paintEvent
        card.setAutoFillBackground(selected)  # a selected card fills its own ground
        card.set_selected(selected)
        name_font = name_label.font()
        name_font.setPixelSize(_CARD_FONT_PX)
        name_font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        name_label.setFont(name_font)
        name_label.setPalette(_label_palette(theme, _CARD_TEXT))
        # A selection outranks a hover in the dialog design, so a selected card
        # keeps its selection palette under the pointer; the frame never moves.
        _HoverSwap(
            card,
            rest,
            rest
            if selected
            else _card_hover_palette(
                theme,
                fill=theme_pick(_CARD_HOVER_FILL, theme),
                border=theme_pick(_CARD_HOVER_EDGE, theme),
            ),
        )

    def _make_card(
        self,
        kind: StyleKind,
        st: NamedStyle,
        is_default: bool,
        *,
        render_child: bool = True,
    ) -> RailCard:
        selected = self._sel_kind == kind and self._sel_id == st.id
        card = _RailCard()
        card.setObjectName("sw-sm-card")
        card.setProperty("sel", selected)
        card.setMinimumHeight(54)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(8, 6, 8, 6)  # the 6px/8px card padding
        inner.setSpacing(4)  # the card gap
        nm = QWidget()
        nm.setObjectName("nm")
        nm_lay = QHBoxLayout(nm)
        nm_lay.setContentsMargins(0, 0, 0, 0)
        nm_lay.setSpacing(6)  # the 6px name-row gap
        name_label = QLabel(st.name)
        self._paint_card(card, name_label, selected)
        nm_lay.addWidget(name_label)
        badge: QLabel | None = None
        if is_default:
            badge = QLabel("default")
            badge.setObjectName("def")
            badge_font = badge.font()  # the 9px pill
            badge_font.setPixelSize(_BADGE_FONT_PX)
            badge.setFont(badge_font)
            badge.setPalette(_label_palette(self._theme, _BADGE_TEXT))
            nm_lay.addWidget(badge)
        nm_lay.addStretch(1)
        sw = QWidget()
        sw.setObjectName("sw")
        sw.setMinimumHeight(24)  # the ``.sw`` min-height
        _ground(sw, self._theme, _SWATCH_GROUND)  # document paper, BOTH themes
        inner.addWidget(nm)
        inner.addWidget(sw)
        card.clicked.connect(lambda _=False, k=kind, i=st.id: self.select_style(k, i))
        card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.customContextMenuRequested.connect(
            lambda pos, k=kind, st=st, d=is_default: self._card_menu(k, st, d, card, pos)
        )
        sw_lay = QHBoxLayout(sw)
        sw_lay.setContentsMargins(6, 2, 6, 2)
        char, lh = style_sample_char(self.sheet(), st.id)
        spec = sample_spec(
            char, text="AaBbCcDd", line_height=lh, fit=True, box_w=172, box_h=20
        )
        lite = QLabel("AaBbCcDd", sw)
        lite.setObjectName("sw-sm-swatch-label")
        lite.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lite.setFont(spec.font())
        ink = spec.colour or "#18181b"
        lite.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.WindowText: ink,
                    QPalette.ColorRole.Text: ink,
                    QPalette.ColorRole.ButtonText: ink,
                },
            )
        )
        sw_lay.addWidget(lite)
        del render_child
        return RailCard(
            kind=kind,
            id=st.id,
            widget=card,
            name_label=name_label,
            badge=badge,
            swatch=sw,
        )

    def _make_list_card(self, definition: ListDefinition) -> RailCard:
        selected = self._sel_kind == "list" and self._sel_id == definition.id
        card = _RailCard()
        card.setObjectName("sw-sm-card")
        card.setProperty("sel", selected)
        card.setMinimumHeight(54)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(8, 6, 8, 6)  # the 6px/8px card padding
        inner.setSpacing(4)  # the card gap
        name_label = QLabel(definition.id)
        self._paint_card(card, name_label, selected)
        sw = QWidget()
        sw.setObjectName("sw")
        sw.setMinimumHeight(24)  # the ``.sw`` min-height
        _ground(sw, self._theme, _SWATCH_GROUND)  # document paper, BOTH themes
        inner.addWidget(name_label)
        inner.addWidget(sw)
        card.clicked.connect(
            lambda _=False, i=definition.id: self.select_style("list", i)
        )
        card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.customContextMenuRequested.connect(
            lambda pos, d=definition: self._simple_card_menu(
                self.list_card_entries(d), card, pos
            )
        )
        sw_lay = QHBoxLayout(sw)
        sw_lay.setContentsMargins(6, 2, 6, 2)
        list_sample = QLabel(f"\u2022 {definition.id}", sw)
        list_sample.setObjectName("sw-sm-swatch-label")
        list_sample.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        list_sample.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.WindowText: "#18181b",
                    QPalette.ColorRole.Text: "#18181b",
                    QPalette.ColorRole.ButtonText: "#18181b",
                },
            )
        )
        sw_lay.addWidget(list_sample)
        return RailCard(
            kind="list",
            id=definition.id,
            widget=card,
            name_label=name_label,
            badge=None,
            swatch=sw,
        )

    def _make_table_card(self, st: TableStyle) -> RailCard:
        selected = self._sel_kind == "table" and self._sel_id == st.id
        card = _RailCard()
        card.setObjectName("sw-sm-card")
        card.setProperty("sel", selected)
        card.setMinimumHeight(54)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(8, 6, 8, 6)  # the 6px/8px card padding
        inner.setSpacing(4)  # the card gap
        name_label = QLabel(st.name)
        self._paint_card(card, name_label, selected)
        sw = QWidget()
        sw.setObjectName("sw")
        sw.setMinimumHeight(24)  # the ``.sw`` min-height
        _ground(sw, self._theme, _SWATCH_GROUND)  # document paper, BOTH themes
        inner.addWidget(name_label)
        inner.addWidget(sw)
        card.clicked.connect(lambda _=False, i=st.id: self.select_style("table", i))
        card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.customContextMenuRequested.connect(
            lambda pos, s=st: self._simple_card_menu(self.table_card_entries(s), card, pos)
        )
        sw_lay = QHBoxLayout(sw)
        sw_lay.setContentsMargins(6, 2, 6, 2)
        table_sample = QLabel(f"3 \u00d7 3  \u2014  {st.name}", sw)
        table_sample.setObjectName("sw-sm-swatch-label")
        table_sample.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        table_sample.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.WindowText: "#18181b",
                    QPalette.ColorRole.Text: "#18181b",
                    QPalette.ColorRole.ButtonText: "#18181b",
                },
            )
        )
        sw_lay.addWidget(table_sample)
        return RailCard(
            kind="table",
            id=st.id,
            widget=card,
            name_label=name_label,
            badge=None,
            swatch=sw,
        )

    def _card_menu(
        self,
        kind: StyleKind,
        st: NamedStyle,
        is_default: bool,
        card: QWidget,
        pos: QPoint,
    ) -> None:
        p = card.mapToGlobal(pos)
        show_context_menu(
            p.x(), p.y(), self.card_entries(kind, st, is_default), theme=self._theme
        )

    def _simple_card_menu(
        self, entries: Sequence[MenuEntry], card: QWidget, pos: QPoint
    ) -> None:
        p = card.mapToGlobal(pos)
        show_context_menu(p.x(), p.y(), entries, theme=self._theme)

    def rebuild_list(self) -> None:
        """
        A stale handle (shell already closed) no-ops instead of
        touching dead widgets, and a re-entrant call - ``sync_toolbar``
        re-entering while this rebuild is on the stack - is coalesced into ONE
        trailing rebuild rather than recursing (a nested call only ever means
        "re-read the latest state").
        """
        if self._closed:
            return
        if self._rebuilding:
            self._rebuild_pending = True
            return
        self._rebuilding = True
        try:
            while True:
                self._rebuild_pending = False
                self._rebuild_list_once()
                if not self._rebuild_pending:
                    break
        finally:
            self._rebuilding = False

    def filter_styles(self, query: str) -> None:
        """Filter the left style rail cleanly without touching the open editor."""
        self._filter_text = query
        self.rebuild_list()

    def _update_summary(self) -> None:
        summary = self._widgets.summary_label
        if summary is None:
            return
        kind = self._sel_kind
        sid = self._sel_id
        if sid is None:
            summary.setText(f"New {kind} style (unsaved draft)")
            return
        if kind in ("paragraph", "character"):
            st = style_by_id(self.sheet(), sid)
            if st is None:
                summary.setText("")
                return
            base = st.based_on or "None"
            role = "Default" if self.sheet().default_style_id == sid else kind.title()
            summary.setText(f"{role}  |  Based on: {base}")
        else:
            summary.setText(f"{kind.title()} style: {sid}")

    def _rebuild_list_once(self) -> None:
        old = [c.widget for c in self._rail]
        self._retired.extend(old)  # keep the sender alive
        self._rail = []
        sheet = self.sheet()
        target_host = self._widgets.list_inner or self._widgets.list_host
        lay = cast(QVBoxLayout | None, target_host.layout())
        _clear(lay, self._retired)
        needle = self._filter_text.strip().lower()
        total_count = (
            len(sheet.styles) + len(self.lists()) + len(self.table_styles())
        )
        shown_count = 0
        heavy_budget = 40
        for kind in KIND_ORDER:
            sec = QWidget()
            sec.setObjectName("sw-sm-sec")
            sec_lay = QVBoxLayout(sec)
            sec_lay.setContentsMargins(0, 0, 0, 0)
            sec_lay.setSpacing(0)
            heading = QLabel(KIND_LABELS[kind])
            heading.setObjectName("h4")
            heading.setMargin(4)  # 4 px side margin
            _caption(
                heading,
                theme=self._theme,
                ink=_SECTION_TEXT,
                px=_HEADING_FONT_PX,
                tracking=106.0,
            )
            sec_lay.addSpacing(2)
            sec_lay.addWidget(heading)
            sec_lay.addSpacing(2)
            cards: list[RailCard] = []
            if kind == "paragraph" or kind == "character":
                rows = [
                    x
                    for x in sheet.styles
                    if style_type(x) == kind
                    and (not needle or needle in x.name.lower() or needle in x.id.lower())
                ]
                if not rows:
                    sec_lay.addWidget(self._empty())
                for st in rows:
                    cards.append(
                        self._make_card(
                            kind,
                            st,
                            sheet.default_style_id == st.id,
                            render_child=shown_count < heavy_budget,
                        )
                    )
                    shown_count += 1
            elif kind == "list":
                defs = [
                    d
                    for d in self.lists().values()
                    if not needle or needle in d.id.lower()
                ]
                if not defs:
                    sec_lay.addWidget(self._empty())
                for definition in defs:
                    cards.append(self._make_list_card(definition))
                    shown_count += 1
            else:
                defs_t = [
                    ts
                    for ts in self.table_styles().values()
                    if not needle or needle in ts.name.lower() or needle in ts.id.lower()
                ]
                if not defs_t:
                    sec_lay.addWidget(self._empty())
                for table_st in defs_t:
                    cards.append(self._make_table_card(table_st))
                    shown_count += 1
            for i, c in enumerate(cards):
                if i:
                    sec_lay.addSpacing(2)
                sec_lay.addWidget(c.widget)
            self._rail.extend(cards)
            if lay is not None:
                lay.addWidget(sec)
                lay.addSpacing(8)
        if lay is not None:
            lay.addStretch(1)
        if self._widgets.count_label is not None:
            if needle:
                self._widgets.count_label.setText(f"{shown_count}/{total_count}")
            else:
                self._widgets.count_label.setText(f"{total_count}")
        self._update_summary()

    def _empty(self) -> QWidget:
        """The ``None yet`` placeholder, padded like the rule."""
        e = QLabel("None yet")
        e.setObjectName("sw-sm-empty")
        empty_font = e.font()  # the 11px muted placeholder
        empty_font.setPixelSize(_EMPTY_FONT_PX)
        e.setFont(empty_font)
        e.setPalette(_label_palette(self._theme, _EMPTY_TEXT))
        box = QWidget()
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(8, 6, 8, 6)  # the 6px/8px padding
        box_lay.setSpacing(0)
        box_lay.addWidget(e)
        return box

    # -- actions -------------------------------------------------------------

    def apply(self) -> None:
        h = self._held
        if h is None:
            return
        if h.kind == "list":
            list_ctl = cast(ListStyleController, h.ctl)
            definition = list_ctl.read()
            self._editor.dispatch(upsert_list_definition(definition))
            if definition.id in self.lists():
                self.select_style("list", definition.id)
            else:
                self.rebuild_list()
            return
        if h.kind == "table":
            table_ctl = cast(TableStyleController, h.ctl)
            table_style = table_ctl.read()
            self._editor.dispatch(upsert_table_style(table_style))
            if table_style.id in self.table_styles():
                self.select_style("table", table_style.id)
            else:
                self.rebuild_list()
            return
        text_ctl = cast(StyleEditorController, h.ctl)
        spec = text_ctl.read()
        if not spec.name.strip():
            self._editor.focus()
            return
        id = derive_id(spec)
        self._editor.dispatch(upsert_named_style(spec))
        if style_by_id(self.sheet(), id):
            self.select_style(spec.type, id)
        else:
            self.rebuild_list()

    def delete_style(self, kind: StyleKind, id: str) -> None:
        if kind == "paragraph" or kind == "character":
            self._editor.dispatch(delete_named_style(id))
        elif kind == "list":
            self._editor.dispatch(delete_list_definition(id))
        else:
            self._editor.dispatch(delete_table_style(id))
        if self._sel_id == id:
            self.select_style("paragraph", self.sheet().default_style_id)
        else:
            self.rebuild_list()

    def sync_footer(self) -> None:
        sheet = self.sheet()
        is_default = self._sel_id is not None and sheet.default_style_id == self._sel_id
        self._widgets.del_btn.setEnabled(self._sel_id is not None and not is_default)
        dupes = len(merge_duplicate_named_styles(sheet).remap)
        self._widgets.merge_btn.setEnabled(dupes > 0)
        self._sync_footer_labels()

    def _on_new_clicked(self) -> None:
        btn = self._widgets.new_btn
        p = btn.mapToGlobal(QPoint(0, btn.height()))  # below the button
        show_context_menu(p.x(), p.y(), self.new_menu_entries(), theme=self._theme)

    def _on_delete_clicked(self) -> None:
        if self._sel_id is not None:
            self.delete_style(self._sel_kind, self._sel_id)

    def _on_merge_clicked(self) -> None:
        self._editor.dispatch(merge_duplicate_styles())
        if self._sel_id and not style_by_id(self.sheet(), self._sel_id):
            self.select_style("paragraph", self.sheet().default_style_id)
        else:
            self.rebuild_list()
            self.sync_footer()

    # -- lifecycle -----------------------------------------------------------

    def refresh(self) -> None:
        """
        A closed shell makes the call a no-op (the dialog's C++
        tree is already deleteLater'd), and a re-entrant refresh is coalesced
        into one trailing pass over :meth:`rebuild_list` + ``sync_footer``.
        """
        if self._closed:
            return
        if self._refreshing:
            self._refresh_pending = True
            return
        self._refreshing = True
        try:
            while True:
                self._refresh_pending = False
                self.rebuild_list()
                self.sync_footer()
                if not self._refresh_pending:
                    break
        finally:
            self._refreshing = False

    def close(self) -> None:
        self._shell.close()

    def _on_shell_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._dispose_held()
        self._child.destroy()
        if self._on_close is not None:
            self._on_close()

    def _initial_selection(self, initial: tuple[StyleKind, str] | None) -> None:
        self.rebuild_list()
        if initial is not None:
            kind, id = initial
            if kind == "paragraph" or kind == "character":
                exists = style_by_id(self.sheet(), id) is not None
            elif kind == "list":
                exists = id in self.lists()
            else:
                exists = id in self.table_styles()
            if exists:
                self.select_style(kind, id)
                return
        self.select_style("paragraph", self.sheet().default_style_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class StyleManagerHandle:

    shell: DialogShell
    ctl: StyleManagerController
    widgets: StyleManagerWidgets

    def close(self) -> None:
        self.shell.close()

    def refresh(self) -> None:
        self.ctl.refresh()


def _cap_modal_height(dialog: QWidget) -> None:
    """Clamp the modal height to 640 px or 92% of the usable viewport."""
    if bool(dialog.property("_swMobileSheet")):
        return  # mobile sheet geometry is already clamped by the shell
    _x, _y, _vw, vh = dialog_viewport_bounds(dialog)
    height = min(640, int(vh * 0.92), dialog.maximumHeight())
    dialog.resize(dialog.width(), max(220, height))


def show_style_manager(o: StyleManagerOptions) -> StyleManagerHandle:
    theme = o.theme
    child = o.editor.create_child()

    # ``create_dialog_shell`` captures its close hook at build time, so the
    # controller is reached through a holder (styleEditorTable's ``ctl_holder``).
    holder: dict[str, StyleManagerController] = {}

    def on_shell_close() -> None:
        held = holder.get("ctl")
        if held is not None:
            held._on_shell_close()

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-sm",
            title="Manage Styles",
            min_width=320,
            width=860,
            height=580,
            foot_gap=8,
            scrollable_body=True,
            on_close=on_shell_close,
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    panel_font = shell.dialog.font()  # the 13px dialog body
    panel_font.setPixelSize(_PANEL_FONT_PX)
    shell.dialog.setFont(panel_font)
    shell.foot_layout.setContentsMargins(16, 11, 16, 11)  # the foot padding

    mobile_bar = QWidget(shell.body)
    mobile_bar.setObjectName("sw-sm-mobile-tabs")
    mobile_bar_lay = QHBoxLayout(mobile_bar)
    mobile_bar_lay.setContentsMargins(8, 6, 8, 6)
    mobile_bar_lay.setSpacing(6)
    tab_btns: dict[str, QPushButton] = {}
    for key, label in (("styles", "Styles"), ("editor", "Edit"), ("preview", "Preview")):
        tb = QPushButton(label, mobile_bar)
        tb.setObjectName(f"sw-sm-tab-{key}")
        tb.setCheckable(True)
        tb.setFixedHeight(34)
        tab_font = tb.font()
        tab_font.setPixelSize(_BTN_FONT_PX)
        tab_font.setWeight(QFont.Weight.DemiBold)
        tb.setFont(tab_font)
        tb.setAutoFillBackground(True)
        tb.setCursor(Qt.CursorShape.PointingHandCursor)
        mobile_bar_lay.addWidget(tb, 1)
        tab_btns[key] = tb
    mobile_bar.setVisible(False)

    body_row = QHBoxLayout()
    body_row.setContentsMargins(0, 0, 0, 0)
    body_row.setSpacing(0)

    list_host, list_col_lay = _column("sw-sm-list", spacing=6, margins=8)
    list_host.setFixedWidth(230)  # the 230px rail
    _ground(list_host, theme, theme_pick(_LIST_FILL, theme))

    filter_bar = QHBoxLayout()
    filter_bar.setContentsMargins(0, 0, 0, 0)
    filter_bar.setSpacing(6)
    filter_input = QLineEdit(list_host)
    filter_input.setObjectName("sw-sm-filter")
    filter_input.setPlaceholderText("Filter styles...")
    filter_input.setClearButtonEnabled(True)
    filter_input.setFixedHeight(26)
    field_border = tokens_for(theme).border_strong
    filter_input.setPalette(
        palette_with(
            theme,
            {
                QPalette.ColorRole.Window: colors_for(theme).base,
                QPalette.ColorRole.Base: colors_for(theme).base,
                QPalette.ColorRole.Button: colors_for(theme).base,
                QPalette.ColorRole.Text: colors_for(theme).text,
                QPalette.ColorRole.WindowText: colors_for(theme).text,
                QPalette.ColorRole.ButtonText: colors_for(theme).text,
                QPalette.ColorRole.PlaceholderText: tokens_for(theme).placeholder_ink,
                QPalette.ColorRole.Light: field_border,
                QPalette.ColorRole.Mid: field_border,
                QPalette.ColorRole.Dark: field_border,
            },
        )
    )
    count_label = QLabel("0", list_host)
    count_label.setObjectName("sw-sm-count")
    count_label.setPalette(_label_palette(theme, _SECTION_TEXT))
    filter_bar.addWidget(filter_input, 1)
    filter_bar.addWidget(count_label, 0)
    list_col_lay.addLayout(filter_bar)

    list_scroll = QScrollArea(list_host)
    list_scroll.setObjectName("sw-sm-list-scroll")
    list_scroll.setFrameShape(QFrame.Shape.NoFrame)
    list_scroll.setWidgetResizable(True)
    list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    list_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    list_scroll.setPalette(build_palette(theme))
    list_scroll.viewport().setAutoFillBackground(False)
    list_scroll.verticalScrollBar().setStyleSheet(scrollbar_stylesheet(theme))
    list_inner, _ = _column("sw-sm-list-inner", spacing=0, margins=0)
    _ground(list_inner, theme, theme_pick(_LIST_FILL, theme))
    list_scroll.setWidget(list_inner)
    install_drag_scroll(list_scroll, horizontal=False, vertical=True)
    list_col_lay.addWidget(list_scroll, 1)

    editor_scroll = QScrollArea(shell.body)
    editor_scroll.setObjectName("sw-sm-editor-scroll")
    editor_scroll.setFrameShape(QFrame.Shape.NoFrame)
    editor_scroll.setWidgetResizable(True)
    editor_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    editor_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    editor_scroll.setPalette(build_palette(theme))
    editor_scroll.viewport().setAutoFillBackground(False)
    editor_scroll.verticalScrollBar().setStyleSheet(scrollbar_stylesheet(theme))
    editor_host, _ = _column("sw-sm-editor", spacing=0, margins=16)
    editor_host.setPalette(build_palette(theme))
    editor_host.setAutoFillBackground(True)
    editor_scroll.setWidget(editor_host)
    install_drag_scroll(editor_scroll, horizontal=False, vertical=True)

    preview_col, preview_lay = _column("sw-sm-preview", spacing=8, margins=16)
    preview_col.setFixedWidth(270)  # the 270px preview column
    _ground(preview_col, theme, theme_pick(_PREVIEW_COL_FILL, theme))
    ttl = QLabel("Preview")
    ttl.setObjectName("ttl")
    _caption(ttl, theme=theme, ink=_TTL_TEXT, px=_TTL_FONT_PX, tracking=105.0)
    prev_host = _BorderFrame(
        width_px=1.0,
        style="solid",
        color=_PREVIEW_EDGE,
        ground=_PREVIEW_GROUND,  # document paper across themes
        radius_px=8,
    )
    prev_host.setObjectName("sw-sm-prevhost")
    prev_host.setMinimumHeight(90)
    prev_lay = QVBoxLayout(prev_host)
    prev_lay.setContentsMargins(8, 8, 8, 8)
    prev_lay.setSpacing(0)
    summary_label = QLabel("", preview_col)
    summary_label.setObjectName("sw-sm-meta")
    summary_label.setWordWrap(True)
    summary_label.setPalette(_label_palette(theme, _TTL_TEXT))
    preview_lay.addWidget(ttl)
    preview_lay.addWidget(prev_host, 1)
    preview_lay.addWidget(summary_label)
    body_row.addWidget(list_host)
    body_row.addWidget(editor_scroll, 1)
    body_row.addWidget(preview_col)
    shell_root = shell.dialog.layout()
    if shell_root is not None and isinstance(shell_root, QVBoxLayout):
        body_pos = 1 if shell.head is not None else 0
        shell_root.insertWidget(body_pos, mobile_bar)
    else:
        shell.body_layout.addWidget(mobile_bar)
    shell.body_layout.addLayout(body_row, 1)

    def button(label: str, cls: str = "sw-sm-btn") -> QPushButton:
        """One footer button: its classes plus the 32px/13px chrome."""
        b = _OutlinedButton(label)
        classes = cls.split()
        b.setObjectName("sw-sm-btn")
        b.setProperty("danger", "danger" in classes)
        b.setProperty("primary", "primary" in classes)
        if "primary" in classes:
            rest, hover = _primary_palette(theme), _primary_hover_palette(theme)
        elif "danger" in classes:
            rest, hover = _button_palette(theme), _danger_hover_palette(theme)
        else:
            rest, hover = _button_palette(theme), _button_hover_palette(theme)
        b.setFixedHeight(32)
        btn_font = b.font()
        btn_font.setPixelSize(_BTN_FONT_PX)
        btn_font.setWeight(QFont.Weight.DemiBold)
        b.setFont(btn_font)
        b.setPalette(rest)
        b.setAutoFillBackground(False)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        _HoverSwap(b, rest, hover)
        return b

    new_btn = button("New \u25be")
    del_btn = button("Delete", "sw-sm-btn danger")
    merge_btn = button("Merge duplicates")
    merge_btn.setToolTip("Collapse styles that are identical except for their name")
    apply_btn = button("Apply", "sw-sm-btn primary")
    close_btn = button("Close")
    # The shell's stretch IS the spacer, so insert the leading three before it.
    foot = shell.foot_layout
    foot.insertWidget(0, new_btn)
    foot.insertWidget(1, del_btn)
    foot.insertWidget(2, merge_btn)
    foot.addWidget(apply_btn)
    foot.addWidget(close_btn)

    widgets = StyleManagerWidgets(
        list_host=list_host,
        editor_host=editor_host,
        preview_col=preview_col,
        prev_host=prev_host,
        new_btn=new_btn,
        del_btn=del_btn,
        merge_btn=merge_btn,
        apply_btn=apply_btn,
        close_btn=close_btn,
        list_inner=list_inner,
        filter_input=filter_input,
        count_label=count_label,
        summary_label=summary_label,
    )
    ctl = StyleManagerController(
        shell=shell,
        widgets=widgets,
        editor=o.editor,
        child=child,
        on_close=o.on_close,
        theme=theme,
    )
    holder["ctl"] = ctl

    filter_input.textChanged.connect(ctl.filter_styles)
    new_btn.clicked.connect(ctl._on_new_clicked)
    apply_btn.clicked.connect(ctl.apply)
    del_btn.clicked.connect(ctl._on_delete_clicked)
    merge_btn.clicked.connect(ctl._on_merge_clicked)
    close_btn.clicked.connect(ctl.close)

    mobile_pane = ["editor"]

    def _sync_mobile_panes() -> None:
        w = shell.dialog.width()
        narrow = 0 < w < 680
        mobile_bar.setVisible(narrow)
        compact_foot = 0 < w < 480
        ctl.set_compact_footer(compact_foot)
        shell.foot_layout.setSpacing(4 if compact_foot else 8)
        if not narrow:
            list_host.setFixedWidth(230)
            preview_col.setFixedWidth(270)
            list_host.setVisible(True)
            editor_scroll.setVisible(True)
            editor_host.setVisible(True)
            preview_col.setVisible(True)
            return
        if w < 520:
            list_host.setMinimumWidth(0)
            list_host.setMaximumWidth(16777215)
            preview_col.setMinimumWidth(0)
            preview_col.setMaximumWidth(16777215)
            cur = mobile_pane[0]
            list_host.setVisible(cur == "styles")
            editor_scroll.setVisible(cur == "editor")
            editor_host.setVisible(cur == "editor")
            preview_col.setVisible(cur == "preview")
        else:
            list_host.setFixedWidth(180)
            preview_col.setMinimumWidth(0)
            preview_col.setMaximumWidth(16777215)
            cur = "preview" if mobile_pane[0] == "preview" else "editor"
            list_host.setVisible(True)
            editor_scroll.setVisible(cur == "editor")
            editor_host.setVisible(cur == "editor")
            preview_col.setVisible(cur == "preview")
        for key, tb in tab_btns.items():
            active = key == mobile_pane[0]
            tb.setChecked(active)
            tb.setPalette(_primary_palette(theme) if active else _button_palette(theme))

    def _select_mobile_pane(key: str) -> None:
        mobile_pane[0] = key
        _sync_mobile_panes()

    ctl.set_editor_requester(lambda: _select_mobile_pane("editor"))
    for key, tb in tab_btns.items():
        tb.clicked.connect(lambda _c=False, k=key: _select_mobile_pane(k))

    class _ResponsiveStylesFilter(QObject):
        def eventFilter(self, obj: QObject, event: QEvent) -> bool:
            if event.type() == QEvent.Type.Resize:
                _sync_mobile_panes()
            return False

    resp_filter = _ResponsiveStylesFilter(shell.dialog)
    shell.dialog.installEventFilter(resp_filter)

    ctl._initial_selection(o.initial_selection)
    shell.show()
    _cap_modal_height(shell.dialog)  # the modal height cap
    _sync_mobile_panes()
    return StyleManagerHandle(shell=shell, ctl=ctl, widgets=widgets)
