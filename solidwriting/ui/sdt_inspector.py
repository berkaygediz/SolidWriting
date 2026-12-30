# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The pane shows the type badge in the head, the properties list (one row per property, each
one editable in place), the content column with its ``editable``/``read-only`` hint, the
footer buttons and the mount step (empty marker, mounted editor, or read-only preview)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Final, Literal

import shiboken6
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.model.document import Block
from solidwriting.model.sdt import SdtListItem, SdtProps, SdtSymbol, SdtType
from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.mobile_sheet import dialog_viewport_bounds, is_mobile_viewport
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    ThemeName,
    colors_for,
    palette_with,
    scrollbar_stylesheet,
    theme_pick,
)
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.ui_tokens import (
    accent_button_hover_palette,
    accent_button_palette,
    tokens_for,
)

__all__ = [
    "SDT_TYPE_LABEL",
    "SdtInspectorData",
    "SdtInspectorEditor",
    "SdtInspectorHandle",
    "SdtInspectorOptions",
    "SdtPropRow",
    "show_sdt_inspector",
]

SDT_TYPE_LABEL: dict[SdtType, str] = {
    "richText": "Rich Text",
    "plainText": "Plain Text",
    "checkbox": "Check Box",
    "dropDown": "Drop-Down List",
    "comboBox": "Combo Box",
    "date": "Date Picker",
}

_PILL_COLUMNS = 4

_SECTION_CAPS = QFont.Capitalization.AllUppercase

#: The type badge ground and ink, per theme.
_BADGE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_subtle for theme in THEME_NAMES
}
_BADGE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_text for theme in THEME_NAMES
}

#: The section title and hint ink, per theme.
_SECTION_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}
_HINT_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: The properties column ground, per theme.
_LEFT_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}

#: The property-label ink, per theme.
_LABEL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_secondary for theme in THEME_NAMES
}

#: The ``code`` value ground and ink, per theme.
_CODE_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_subtle for theme in THEME_NAMES
}
_CODE_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The pill ground and ink, per theme.
_PILL_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}
_PILL_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_primary for theme in THEME_NAMES
}

#: The italic helper's ink, per theme (a readable muted tone in each).
_ITALIC_COLOR: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).text for theme in THEME_NAMES
}

#: The empty-marker ink, per theme.
_EMPTY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).ink_muted for theme in THEME_NAMES
}

#: The preview edge and ground, per theme.
_PREVIEW_EDGE: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_subtle for theme in THEME_NAMES
}
_PREVIEW_GROUND: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_card for theme in THEME_NAMES
}

#: The footer button ground, ink, border and hover ground, per theme.
_BUTTON_FILL: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button for theme in THEME_NAMES
}
_BUTTON_TEXT: Final[dict[ThemeName, str]] = {
    theme: colors_for(theme).button_text for theme in THEME_NAMES
}
_BUTTON_BORDER: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).border_strong for theme in THEME_NAMES
}
_BUTTON_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).surface_hover for theme in THEME_NAMES
}

#: The primary button ground/border, ink and hover ground, per theme.
_PRIMARY_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_fill for theme in THEME_NAMES
}
_PRIMARY_TEXT: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_ink for theme in THEME_NAMES
}
_PRIMARY_HOVER_FILL: Final[dict[ThemeName, str]] = {
    theme: tokens_for(theme).accent_hover_fill for theme in THEME_NAMES
}

_PANEL_FONT_PX = 13
_SECTION_FONT_PX = 11
_BTN_HEIGHT_PX = 30
_LEFT_WIDTH_PX = 300
#: The preview's inactive box: a 120px content floor plus 14px padding and a
#: 1px border on each side (Qt minimums are outer, so the sum is what sets it).
_PREVIEW_MIN_HEIGHT = 120 + 2 * 14 + 2 * 1


#: :class:`SdtInspectorData` is the source field name verbatim (it shadows the
#: builtin within this module only).
PropKind = Literal["text", "code", "italic", "pills"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SdtInspectorData:

    id: str
    props: SdtProps
    text: str
    paragraph_count: int
    char_count: int


@dataclass(frozen=True, slots=True)
class SdtInspectorEditor:

    get_blocks: Callable[[], tuple[Block, ...]]
    insert_image: Callable[[bytes, str], object]


@dataclass(frozen=True, slots=True, kw_only=True)
class SdtInspectorOptions:

    editable: bool = False
    render_preview: Callable[[QWidget], None] | None = None
    mount_editor: Callable[[QWidget], SdtInspectorEditor] | None = None
    on_save: Callable[[tuple[Block, ...]], bool] | None = None
    on_save_props: Callable[[SdtProps], bool] | None = None
    allow_images: bool = False
    on_close: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class SdtPropRow:
    """Qt seam: one ``<dt>``/``<dd>`` pair, as the source built it."""

    label: str
    #: The ``dd``'s text (``""`` for the ``pills`` kind - see ``pills``).
    value: str
    kind: PropKind
    pills: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SdtInspectorHandle:

    shell: DialogShell
    badge: QLabel
    left: QWidget
    dl: QWidget
    content_title: QWidget
    hint: QLabel
    preview: QWidget
    copy_btn: QPushButton
    image_btn: QPushButton | None
    cancel_btn: QPushButton | None
    save_btn: QPushButton | None
    content_close_btn: QPushButton | None
    editable: bool
    child_editor: SdtInspectorEditor | None
    rows: Callable[[], tuple[SdtPropRow, ...]]
    apply_props_btn: QPushButton | None = None

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (the shell's close-once guard)."""
        self.shell.close()


def write_clipboard(text: str) -> None:
    """
    The test suite replaces this seam and never touches the system clipboard.
    """
    QGuiApplication.clipboard().setText(text)


def _label_palette(theme: ThemeName, hexes: dict[ThemeName, str]) -> QPalette:
    """One text colour on the theme's own ground (labels fill nothing)."""
    return palette_with(theme, {QPalette.ColorRole.WindowText: theme_pick(hexes, theme)})


def _surface_palette(
    theme: ThemeName, fill: dict[ThemeName, str], ink: dict[ThemeName, str]
) -> QPalette:
    """A filled label: the ground on ``Window``/``Base``, the ink on the text roles.

    The ground reaches the roles a widget fills itself from, so the label can
    carry the chip ground with ``setAutoFillBackground(True)``.
    """
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Window: theme_pick(fill, theme),
            QPalette.ColorRole.Base: theme_pick(fill, theme),
            QPalette.ColorRole.WindowText: theme_pick(ink, theme),
            QPalette.ColorRole.Text: theme_pick(ink, theme),
        },
    )


def _button_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """One footer button: the button rule or its ``primary`` twin."""
    if primary:
        return accent_button_palette(theme)
    ground, ink, edge = (
        theme_pick(_BUTTON_FILL, theme),
        theme_pick(_BUTTON_TEXT, theme),
        theme_pick(_BUTTON_BORDER, theme),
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


def _button_hover_palette(theme: ThemeName, *, primary: bool) -> QPalette:
    """Hover fill for a button palette (ground only)."""
    if primary:
        return accent_button_hover_palette(theme)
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


class _HoverSwap(QObject):
    """Swap one widget between its rest and its hover palette.

    Qt has no hover palette role, so the widget carries two palettes and
    swaps between them on ``Enter`` and ``Leave``, the same shape the context
    menu uses for its rows.
    """

    def __init__(self, widget: QWidget, rest: QPalette, hover: QPalette) -> None:
        super().__init__(widget)
        self._widget = widget
        self._rest = rest
        self._hover = hover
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
            self._widget.setAutoFillBackground(False)
            return False
        return False


def _later(ms: int, widget: QWidget, fn: Callable[[], None]) -> None:
    """
    The callback is dropped if ``widget`` is gone by the time it would run.
    """

    def run() -> None:
        if shiboken6.isValid(widget):
            fn()

    QTimer.singleShot(ms, run)


def _section_title(text: str, *, theme: ThemeName) -> QLabel:
    label = QLabel(text)
    label.setObjectName("sw-sdt-section-title")
    font = label.font()
    font.setCapitalization(_SECTION_CAPS)  # the uppercase
    font.setPixelSize(_SECTION_FONT_PX)
    label.setFont(font)
    label.setPalette(_label_palette(theme, _SECTION_TEXT))
    return label


def _dt_label(text: str, *, theme: ThemeName) -> QLabel:
    label = QLabel(text)
    label.setPalette(_label_palette(theme, _LABEL_TEXT))
    return label


def _code_label(text: str, *, theme: ThemeName) -> QLabel:
    label = QLabel(text)
    label.setObjectName("code")
    font = QFont("Consolas")  # the monospace stack
    font.setPixelSize(_SECTION_FONT_PX)
    label.setFont(font)
    label.setPalette(_surface_palette(theme, _CODE_FILL, _CODE_TEXT))
    label.setAutoFillBackground(True)  # the chip ground
    return label


def _italic_label(text: str, *, theme: ThemeName) -> QLabel:
    label = QLabel(text)
    label.setPalette(
        palette_with(
            theme, {QPalette.ColorRole.WindowText: theme_pick(_ITALIC_COLOR, theme)}
        )
    )
    return label


def _empty_marker(*, theme: ThemeName) -> QLabel:
    """
    A plain ``QLabel`` carrying the ``sw-sdt-empty`` class plus the ink
    and italic face - a palette, unlike the inline colour it would wear.
    """
    label = QLabel("(empty)")
    label.setObjectName("sw-sdt-empty")
    font = label.font()
    font.setItalic(True)
    label.setFont(font)
    label.setPalette(_label_palette(theme, _EMPTY_TEXT))
    return label


def _pills_widget(pills: tuple[str, ...], *, theme: ThemeName) -> QWidget:
    wrap = QWidget()
    lay = QGridLayout(wrap)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setHorizontalSpacing(4)  # the pill row's 4px gutters
    lay.setVerticalSpacing(4)
    for i, text in enumerate(pills):
        pill = QLabel(text)
        pill.setObjectName("sw-sdt-pill")
        pill.setPalette(_surface_palette(theme, _PILL_FILL, _PILL_TEXT))
        pill.setAutoFillBackground(True)  # the pill ground
        lay.addWidget(pill, i // _PILL_COLUMNS, i % _PILL_COLUMNS)
    # The pills fill a row of four and the slack stays to the right of the
    # last used cell (the inline-block flow).
    lay.setColumnStretch(_PILL_COLUMNS, 1)
    return wrap


def _mk_btn(label: str, *, primary: bool, theme: ThemeName, mobile: bool = False) -> QPushButton:
    b = QPushButton(label)
    b.setObjectName("sw-sdt-btn")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        b.setProperty("primary", True)
    b.setFixedHeight(44 if mobile else _BTN_HEIGHT_PX)
    rest = _button_palette(theme, primary=primary)
    b.setPalette(rest)
    _HoverSwap(b, rest, _button_hover_palette(theme, primary=primary))
    return b


def _pill_text(display: str, value: str) -> str:
    return display if value == display else f"{display} ({value})"


def show_sdt_inspector(
    data: SdtInspectorData,
    opts: SdtInspectorOptions | None = None,
    *,
    theme: ThemeName = "light",
) -> SdtInspectorHandle:
    if opts is None:
        opts = SdtInspectorOptions()  # the empty options object
    props = data.props
    editable = (  # all three or nothing
        opts.editable is True and opts.on_save is not None and opts.mount_editor is not None
    )
    child_editor: SdtInspectorEditor | None = None
    title = (props.alias or "").strip() or SDT_TYPE_LABEL[props.type]

    badge = QLabel(SDT_TYPE_LABEL[props.type])  # the head's type badge
    badge.setObjectName("sw-sdt-badge")
    badge_font = badge.font()  # the 11px DemiBold badge
    badge_font.setPixelSize(_SECTION_FONT_PX)
    badge_font.setWeight(QFont.Weight.DemiBold)
    badge.setFont(badge_font)
    badge.setPalette(_surface_palette(theme, _BADGE_FILL, _BADGE_TEXT))
    badge.setAutoFillBackground(True)  # the badge ground

    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-sdt",
            title=title,
            head_extras=(badge,),
            on_close=opts.on_close,
            width=960,
            head_gap=10,
            foot_gap=8,
            theme=theme,
            mobile_fullscreen=True,
        )
    )
    if shell.head_layout is not None:
        shell.head_layout.setContentsMargins(16, 13, 16, 13)  # the head padding
    shell.foot_layout.setContentsMargins(16, 11, 16, 11)  # the foot padding
    panel_font = shell.dialog.font()
    panel_font.setPixelSize(_PANEL_FONT_PX)  # the panel font
    shell.dialog.setFont(panel_font)

    vbounds = dialog_viewport_bounds(shell.dialog)
    mobile = is_mobile_viewport(vbounds[2], vbounds[3], shell.dialog)
    if mobile and isinstance(shell.body_layout, QBoxLayout):
        shell.body_layout.setDirection(QBoxLayout.Direction.TopToBottom)

    # --- body: properties (left) + content (right) -----------------------------
    left = QWidget()
    left.setObjectName("sw-sdt-left")
    if not mobile:
        left.setFixedWidth(_LEFT_WIDTH_PX)
    left.setPalette(palette_with(theme, {QPalette.ColorRole.Window: theme_pick(_LEFT_FILL, theme)}))
    left.setAutoFillBackground(True)  # the column ground
    left_lay = QVBoxLayout(left)
    left_lay.setContentsMargins(16, 12, 16, 12)  # the column padding
    left_lay.setSpacing(8)  # the section gap

    right = QWidget()
    right.setObjectName("sw-sdt-right")
    right_lay = QVBoxLayout(right)
    right_lay.setContentsMargins(16, 12, 16, 12)  # the column padding
    right_lay.setSpacing(8)  # the section gap

    props_title = _section_title("Properties", theme=theme)
    dl = QWidget()
    dl.setObjectName("sw-sdt-props")
    dl_lay = QGridLayout(dl)  # 6 px rows and 10 px columns
    dl_lay.setContentsMargins(0, 0, 0, 0)
    dl_lay.setHorizontalSpacing(10)
    dl_lay.setVerticalSpacing(6)
    dl_lay.setColumnStretch(1, 1)  # the value column takes the slack

    rows_list: list[SdtPropRow] = []

    def add_prop(label: str, value: str, kind: PropKind = "text") -> None:
        row = dl_lay.rowCount()
        dl_lay.addWidget(_dt_label(label, theme=theme), row, 0)
        if kind == "code":
            dd: QWidget = _code_label(value, theme=theme)
        elif kind == "italic":
            dd = _italic_label(value, theme=theme)
        else:
            dd = QLabel(value)
        dl_lay.addWidget(dd, row, 1)
        rows_list.append(SdtPropRow(label=label, value=value, kind=kind))

    def add_pills(label: str, pills: tuple[str, ...]) -> None:
        row = dl_lay.rowCount()
        dl_lay.addWidget(_dt_label(label, theme=theme), row, 0)
        dl_lay.addWidget(_pills_widget(pills, theme=theme), row, 1)
        rows_list.append(SdtPropRow(label=label, value="", kind="pills", pills=pills))

    # --- the property table ----------------------------------------------------
    add_prop("Type", SDT_TYPE_LABEL[props.type])
    add_prop("Title (alias)", props.alias or "—", "code" if props.alias else "italic")
    add_prop("Tag", props.tag or "—", "code" if props.tag else "italic")
    if props.type == "checkbox":
        add_prop("Checked", "Yes" if props.checked else "No")
    if props.type == "date":
        add_prop(
            "Date format",
            props.date_format or "default",
            "code" if props.date_format else "italic",
        )
    if props.list_items:
        add_pills(f"List items ({len(props.list_items)})", tuple(
            _pill_text(li.display, li.value) for li in props.list_items
        ))
    locks: list[str] = []
    if props.lock_content:
        locks.append("Content can't be edited")
    if props.lock_control:
        locks.append("Control can't be deleted")
    add_prop("Locks", "; ".join(locks) if locks else "none", "text" if locks else "italic")
    add_prop(
        "Placeholder",
        "Showing placeholder text" if props.placeholder else "no",
        "text" if props.placeholder else "italic",
    )
    add_prop(
        "Spans",
        f"{data.paragraph_count} paragraph"
        f"{'' if data.paragraph_count == 1 else 's'} · {data.char_count} chars",
    )
    add_prop("Control id", data.id, "code")

    # --- content column ---------------------------------------------------------
    content_title = QWidget()  # the section-title row of the content column
    content_title.setObjectName("sw-sdt-section-title")
    title_lay = QHBoxLayout(content_title)
    title_lay.setContentsMargins(0, 0, 0, 0)
    title_lay.setSpacing(8)  # the section gap
    content_label = QLabel("Content")
    font = content_label.font()
    font.setCapitalization(_SECTION_CAPS)  # the uppercase
    font.setPixelSize(_SECTION_FONT_PX)
    content_label.setFont(font)
    content_label.setPalette(_label_palette(theme, _SECTION_TEXT))
    hint = QLabel("editable; Save to apply" if editable else "read-only")
    hint.setObjectName("hint")
    hint_font = hint.font()  # the hint inherits the section's 11px, not its ink
    hint_font.setPixelSize(_SECTION_FONT_PX)
    hint.setFont(hint_font)
    hint.setPalette(_label_palette(theme, _HINT_TEXT))
    title_lay.addWidget(content_label)
    title_lay.addWidget(hint)
    title_lay.addStretch(1)

    preview = _BorderFrame(  # the preview pane
        width_px=1.0,
        style="solid",
        color=theme_pick(_PREVIEW_EDGE, theme),
        ground=theme_pick(_PREVIEW_GROUND, theme),
        radius_px=8,
    )
    preview.setObjectName("sw-sdt-preview")
    preview.setProperty("editable", bool(editable))
    preview.setMinimumHeight(_PREVIEW_MIN_HEIGHT)  # the box's floor
    preview_lay = QVBoxLayout(preview)
    preview_lay.setContentsMargins(16, 14, 16, 14)  # the preview padding
    preview_lay.setSpacing(0)

    left_lay.addWidget(props_title)
    left_lay.addWidget(dl)

    apply_props_btn: QPushButton | None = None
    if opts.on_save_props is not None:
        edit_title = _section_title("Edit Properties", theme=theme)
        left_lay.addWidget(edit_title)
        edit_host = QWidget()
        edit_host.setObjectName("sw-sdt-props-edit")
        edit_grid = QGridLayout(edit_host)
        edit_grid.setContentsMargins(0, 0, 0, 0)
        edit_grid.setHorizontalSpacing(8)
        edit_grid.setVerticalSpacing(6)
        edit_grid.setColumnStretch(1, 1)

        t_tok = tokens_for(theme)
        sb_qss = scrollbar_stylesheet(theme)
        ctrl_h = 40 if mobile else 30

        alias_in = QLineEdit(props.alias or "")
        alias_in.setObjectName("sw-sdt-edit-alias")
        alias_in.setPlaceholderText("Title (alias)")
        alias_in.setMinimumHeight(ctrl_h)
        tag_in = QLineEdit(props.tag or "")
        tag_in.setObjectName("sw-sdt-edit-tag")
        tag_in.setPlaceholderText("Tag")
        tag_in.setMinimumHeight(ctrl_h)
        edit_grid.addWidget(_dt_label("Title", theme=theme), 0, 0)
        edit_grid.addWidget(alias_in, 0, 1)
        edit_grid.addWidget(_dt_label("Tag", theme=theme), 1, 0)
        edit_grid.addWidget(tag_in, 1, 1)

        row_idx = 2
        date_fmt_in: QLineEdit | None = None
        if props.type == "date":
            date_fmt_in = QLineEdit(props.date_format or "M/d/yyyy")
            date_fmt_in.setObjectName("sw-sdt-edit-date-format")
            date_fmt_in.setMinimumHeight(ctrl_h)
            edit_grid.addWidget(_dt_label("Format", theme=theme), row_idx, 0)
            edit_grid.addWidget(date_fmt_in, row_idx, 1)
            row_idx += 1
            presets_row = QHBoxLayout()
            presets_row.setContentsMargins(0, 0, 0, 0)
            presets_row.setSpacing(4)
            for fmt_preset in ("yyyy-MM-dd", "dd-MM-yyyy", "M/d/yyyy", "MMMM d, yyyy"):
                pbtn = QPushButton(fmt_preset)
                pbtn.setObjectName("sw-sdt-date-preset")
                pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
                pbtn.setMinimumHeight(32 if mobile else 24)
                pbtn.setStyleSheet(
                    f"QPushButton {{ background: {t_tok.surface_subtle}; "
                    f"color: {t_tok.ink_primary}; border: 1px solid {t_tok.border_subtle}; "
                    "border-radius: 4px; padding: 2px 6px; font-size: 11px; }"
                    f"QPushButton:hover {{ background: {t_tok.surface_hover}; }}"
                )
                pbtn.clicked.connect(
                    lambda _c=False, f=fmt_preset, inp=date_fmt_in: inp.setText(f)
                )
                presets_row.addWidget(pbtn)
            presets_row.addStretch(1)
            edit_grid.addLayout(presets_row, row_idx, 0, 1, 2)
            row_idx += 1

        list_items_in: QLineEdit | None = None
        list_table: QTableWidget | None = None
        if props.type in ("dropDown", "comboBox"):
            list_items_in = QLineEdit(
                ", ".join(li.display for li in (props.list_items or ()))
            )
            list_items_in.setObjectName("sw-sdt-edit-list-items")
            list_items_in.setPlaceholderText("Item 1, Item 2, ...")
            list_items_in.setMinimumHeight(ctrl_h)
            edit_grid.addWidget(_dt_label("Items", theme=theme), row_idx, 0)
            edit_grid.addWidget(list_items_in, row_idx, 1)
            row_idx += 1

            list_table = QTableWidget(0, 2)
            list_table.setObjectName("sw-sdt-edit-list-table")
            list_table.setHorizontalHeaderLabels(["Display", "Value"])
            list_table.verticalHeader().setVisible(False)
            list_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            list_table.setMinimumHeight(100)
            list_table.setMaximumHeight(160)
            list_table.verticalScrollBar().setStyleSheet(sb_qss)
            for li in (props.list_items or ()):
                r = list_table.rowCount()
                list_table.insertRow(r)
                list_table.setItem(r, 0, QTableWidgetItem(li.display))
                list_table.setItem(r, 1, QTableWidgetItem(li.value))
            edit_grid.addWidget(list_table, row_idx, 0, 1, 2)
            row_idx += 1

            list_btns = QHBoxLayout()
            list_btns.setContentsMargins(0, 0, 0, 0)
            list_btns.setSpacing(6)
            add_item_btn = _mk_btn("Add Item", primary=False, theme=theme, mobile=mobile)
            add_item_btn.setObjectName("sw-sdt-add-list-item")
            rem_item_btn = _mk_btn("Remove Item", primary=False, theme=theme, mobile=mobile)
            rem_item_btn.setObjectName("sw-sdt-remove-list-item")

            def _sync_text_from_table() -> None:
                if list_table is None or list_items_in is None:
                    return
                vals: list[str] = []
                for r in range(list_table.rowCount()):
                    d_it = list_table.item(r, 0)
                    txt = d_it.text().strip() if d_it is not None else ""
                    if txt:
                        vals.append(txt)
                list_items_in.blockSignals(True)
                list_items_in.setText(", ".join(vals))
                list_items_in.blockSignals(False)

            def _add_list_row() -> None:
                if list_table is None:
                    return
                r = list_table.rowCount()
                list_table.insertRow(r)
                label = f"Option {r + 1}"
                list_table.setItem(r, 0, QTableWidgetItem(label))
                list_table.setItem(r, 1, QTableWidgetItem(label))
                _sync_text_from_table()

            def _rem_list_row() -> None:
                if list_table is None:
                    return
                r = list_table.currentRow()
                if r < 0:
                    r = list_table.rowCount() - 1
                if r >= 0:
                    list_table.removeRow(r)
                    _sync_text_from_table()

            add_item_btn.clicked.connect(lambda _c=False: _add_list_row())
            rem_item_btn.clicked.connect(lambda _c=False: _rem_list_row())
            list_table.itemChanged.connect(lambda _it: _sync_text_from_table())
            list_btns.addWidget(add_item_btn)
            list_btns.addWidget(rem_item_btn)
            list_btns.addStretch(1)
            edit_grid.addLayout(list_btns, row_idx, 0, 1, 2)
            row_idx += 1

        cb_sym_combo: QComboBox | None = None
        if props.type == "checkbox":
            cb_sym_combo = QComboBox()
            cb_sym_combo.setObjectName("sw-sdt-edit-checkbox-symbols")
            cb_sym_combo.setMinimumHeight(ctrl_h)
            cb_sym_combo.setCursor(Qt.CursorShape.PointingHandCursor)
            sym_choices = (
                ("☑ / ☐ (Ballot check)", ("2611", "2610")),
                ("☒ / ☐ (Ballot X)", ("2612", "2610")),
                ("✓ / ○ (Check / Circle)", ("2713", "25CB")),
            )
            for label, pair in sym_choices:
                cb_sym_combo.addItem(label, pair)
            cur_chk = props.checked_symbol.val.upper() if props.checked_symbol else "2611"
            for idx, (_lbl, pair) in enumerate(sym_choices):
                if pair[0] == cur_chk:
                    cb_sym_combo.setCurrentIndex(idx)
                    break
            edit_grid.addWidget(_dt_label("Symbols", theme=theme), row_idx, 0)
            edit_grid.addWidget(cb_sym_combo, row_idx, 1)
            row_idx += 1

        multiline_cb: QCheckBox | None = None
        if props.type == "plainText":
            multiline_cb = QCheckBox("Allow carriage returns (multiple paragraphs)")
            multiline_cb.setObjectName("sw-sdt-edit-multiline")
            multiline_cb.setChecked(bool(props.multi_line))
            edit_grid.addWidget(multiline_cb, row_idx, 0, 1, 2)
            row_idx += 1

        placeholder_cb = QCheckBox("Show as placeholder text")
        placeholder_cb.setObjectName("sw-sdt-edit-placeholder")
        placeholder_cb.setChecked(bool(props.placeholder))
        temporary_cb = QCheckBox("Remove control when contents are edited")
        temporary_cb.setObjectName("sw-sdt-edit-temporary")
        temporary_cb.setChecked(bool(props.temporary))
        lock_content_cb = QCheckBox("Lock content (read-only)")
        lock_content_cb.setObjectName("sw-sdt-edit-lock-content")
        lock_content_cb.setChecked(bool(props.lock_content))
        lock_control_cb = QCheckBox("Lock control (prevent delete)")
        lock_control_cb.setObjectName("sw-sdt-edit-lock-control")
        lock_control_cb.setChecked(bool(props.lock_control))
        edit_grid.addWidget(placeholder_cb, row_idx, 0, 1, 2)
        edit_grid.addWidget(temporary_cb, row_idx + 1, 0, 1, 2)
        edit_grid.addWidget(lock_content_cb, row_idx + 2, 0, 1, 2)
        edit_grid.addWidget(lock_control_cb, row_idx + 3, 0, 1, 2)
        row_idx += 4

        apply_props_btn = _mk_btn("Apply Properties", primary=False, theme=theme, mobile=mobile)
        apply_props_btn.setObjectName("sw-sdt-apply-props")
        save_props_cb = opts.on_save_props

        def _apply_props() -> None:
            new_alias = alias_in.text().strip() or None
            new_tag = tag_in.text().strip() or None
            new_date_fmt = (
                (date_fmt_in.text().strip() or None)
                if date_fmt_in is not None
                else props.date_format
            )
            new_list_items = props.list_items
            if list_items_in is not None:
                # Prefer direct text edit if it differs from table rows (keeps
                # quick comma-separated entry + tests working seamlessly).
                table_items: list[SdtListItem] = []
                if list_table is not None:
                    for r in range(list_table.rowCount()):
                        d_it = list_table.item(r, 0)
                        v_it = list_table.item(r, 1)
                        disp = d_it.text().strip() if d_it is not None else ""
                        val = v_it.text().strip() if v_it is not None else disp
                        if disp:
                            table_items.append(SdtListItem(display=disp, value=val or disp))
                table_joined = ", ".join(li.display for li in table_items)
                raw_text = list_items_in.text().strip()
                if raw_text != table_joined:
                    parsed = tuple(
                        SdtListItem(display=item.strip(), value=item.strip())
                        for item in raw_text.split(",")
                        if item.strip()
                    )
                    new_list_items = parsed or None
                else:
                    new_list_items = tuple(table_items) or None
            new_checked_sym = props.checked_symbol
            new_unchecked_sym = props.unchecked_symbol
            if cb_sym_combo is not None:
                sym_pair = cb_sym_combo.currentData()
                if isinstance(sym_pair, tuple) and len(sym_pair) == 2:
                    new_checked_sym = SdtSymbol(font="Segoe UI Symbol", val=str(sym_pair[0]))
                    new_unchecked_sym = SdtSymbol(font="Segoe UI Symbol", val=str(sym_pair[1]))
            updated = replace(
                props,
                alias=new_alias,
                tag=new_tag,
                placeholder=placeholder_cb.isChecked() or None,
                temporary=temporary_cb.isChecked() or None,
                multi_line=(
                    (multiline_cb.isChecked() or None)
                    if multiline_cb is not None
                    else props.multi_line
                ),
                lock_content=lock_content_cb.isChecked(),
                lock_control=lock_control_cb.isChecked(),
                date_format=new_date_fmt,
                list_items=new_list_items,
                checked_symbol=new_checked_sym,
                unchecked_symbol=new_unchecked_sym,
            )
            ok = save_props_cb(updated)
            assert apply_props_btn is not None
            apply_props_btn.setText("Applied \u2713" if ok else "Couldn't apply")
            _later(1200, apply_props_btn, lambda: apply_props_btn.setText("Apply Properties"))

        apply_props_btn.clicked.connect(_apply_props)
        edit_grid.addWidget(apply_props_btn, row_idx, 0, 1, 2)
        left_lay.addWidget(edit_host)
    left_lay.addStretch(1)
    right_lay.addWidget(content_title)
    right_lay.addWidget(preview, 1)  # the preview takes the slack
    shell.body_layout.addWidget(left)
    shell.body_layout.addWidget(right, 1)

    # --- footer -----------------------------------------------------------------
    copy_btn = _mk_btn("Copy Text", primary=False, theme=theme, mobile=mobile)

    def copy_clicked() -> None:
        """Copy, flip the label, revert after 1400ms."""
        try:
            write_clipboard(data.text)
        except Exception:  # the rejected branch
            copy_btn.setText("Copy failed")
        else:
            copy_btn.setText("Copied ✓")  # the fulfilled branch
        _later(1400, copy_btn, lambda: copy_btn.setText("Copy Text"))

    copy_btn.clicked.connect(copy_clicked)
    # The foot's leading stretch IS the spacer, so
    # ``copy_btn`` goes before it and everything added afterwards sits to its
    # right.
    shell.foot_layout.insertWidget(0, copy_btn)

    image_btn: QPushButton | None = None
    if editable and opts.allow_images:
        image_btn = _mk_btn("Insert Image…", primary=False, theme=theme)
        image_btn.clicked.connect(lambda _c=False: _insert_image())
        shell.foot_layout.addWidget(image_btn)

    save_btn: QPushButton | None = None
    cancel_btn: QPushButton | None = None
    content_close_btn: QPushButton | None = None

    if editable:
        save_btn = _mk_btn("Save Changes", primary=True, theme=theme, mobile=mobile)
        cancel_btn = _mk_btn("Cancel", primary=False, theme=theme, mobile=mobile)
        cancel_btn.clicked.connect(lambda _c=False: shell.close())
        shell.foot_layout.addWidget(cancel_btn)
        shell.foot_layout.addWidget(save_btn)
    else:
        content_close_btn = _mk_btn("Close", primary=True, theme=theme, mobile=mobile)
        content_close_btn.clicked.connect(lambda _c=False: shell.close())
        shell.foot_layout.addWidget(content_close_btn)

    def save_clicked() -> None:
        """``on_save(get_blocks())``, then a timer either way."""
        assert save_btn is not None
        ok = (
            opts.on_save(child_editor.get_blocks())
            if child_editor is not None and opts.on_save is not None
            else False
        )
        if ok:
            save_btn.setText("Saved ✓")
            _later(450, shell.dialog, shell.close)
        else:
            save_btn.setText("Couldn't save")
            _later(1600, save_btn, lambda: save_btn.setText("Save Changes"))

    if save_btn is not None:
        save_btn.clicked.connect(save_clicked)

    def _insert_image() -> None:
        """Pick an image, hand its bytes to the child editor."""
        if child_editor is None:  # no editor, no insert
            return
        path, _ = QFileDialog.getOpenFileName(  
            shell.dialog,
            "Insert image",
            "",
            "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)",
        )
        if not path:
            return
        with open(path, "rb") as handle:
            payload = handle.read()
        mime = MIME_BY_SUFFIX.get(path.rsplit(".", 1)[-1].lower(), "image/png")
        child_editor.insert_image(payload, mime)

    # --- mount ------------------------------------------------------------------
    if data.text.strip() == "" and not editable:
        preview_lay.addWidget(_empty_marker(theme=theme))  # the empty marker
    elif editable and opts.mount_editor is not None:
        child_editor = opts.mount_editor(preview)
    elif opts.render_preview is not None:
        opts.render_preview(preview)

    shell.show()
    return SdtInspectorHandle(
        shell=shell,
        badge=badge,
        left=left,
        dl=dl,
        content_title=content_title,
        hint=hint,
        preview=preview,
        copy_btn=copy_btn,
        image_btn=image_btn,
        cancel_btn=cancel_btn,
        save_btn=save_btn,
        content_close_btn=content_close_btn,
        editable=editable,
        child_editor=child_editor,
        rows=lambda: tuple(rows_list),
        apply_props_btn=apply_props_btn,
    )


MIME_BY_SUFFIX: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
}
