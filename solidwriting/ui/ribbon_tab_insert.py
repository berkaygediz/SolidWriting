# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
# ruff: noqa: E501 - moved lines keep the widths they had in
# ``solidwriting.ui.ribbon_commands``.

"""The Insert tab: pages, links, tables, controls, images and symbols."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.commands import (
    bring_shape_to_front,
    fresh_block_id,
    group_shapes,
    insert_content_control,
    insert_endnote_cmd,
    insert_field_cmd,
    insert_footnote_cmd,
    insert_image,
    insert_image_in_cell,
    insert_link_to_place_cmd,
    insert_page_break,
    insert_section_break,
    insert_shape,
    insert_table,
    insert_text,
    insert_text_box,
    insert_toc_cmd,
    link_targets,
    remove_block_object,
    remove_content_control,
    sdt_at_position,
    send_shape_to_back,
    set_image_props,
    set_link_cmd,
    set_shape_layer,
    set_shape_props,
    toc_entry_blocks,
    tr,
    ungroup_shape,
    wrap_image_in_content_control,
)
from solidwriting.editor.state import Command, EditorState, Transaction
from solidwriting.formats.recalc.recalc_toc import TocEdit, compute_toc_edits, toc_entry_candidates
from solidwriting.layout.geometry import CaretRect, object_rect
from solidwriting.model.document import (
    FieldSpecPage,
    Paragraph,
    ShapeDash,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
)
from solidwriting.model.ops import (
    DeleteRangeOp,
    ImagePropsPatch,
    InsertTextOp,
    Op,
    ShapePropsPatch,
)
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtListItem
from solidwriting.model.text import block_by_id, style_at_runs
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.image_registry import media_src, register_image
from solidwriting.ui.input_dialog import InputDialogOptions
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import ThemeName, palette_with, theme_pick
from solidwriting.ui.recent_list import push_recent, read_recent
from solidwriting.ui.ribbon_widgets import (
    _CAT_FONT_PX,
    _CELL_EDGE,
    _CELL_FILL,
    _CELL_ON_EDGE,
    _CELL_ON_FILL,
    _ROW_LABEL_MIN_WIDTH,
    IMAGE_FALLBACK_HEIGHT_PX,
    IMAGE_FALLBACK_WIDTH_PX,
    IMAGE_MAX_WIDTH_PX,
    PALETTE,
    SDT_INSERT_FLASH,
    SHAPE_CATEGORIES,
    SHAPE_DASHES,
    SHAPE_ITEMS,
    SHAPE_RECENT_KEY,
    SHAPE_STROKE_WIDTHS,
    SHAPES_COLS,
    TABLE_GRID_COLS,
    TABLE_GRID_ROWS,
    MenuItem,
    _class_with,
    _paint_pop_label,
    _paint_pop_row,
    _paint_pop_select,
    _pop_action_rule,
    set_control_icon,
)


class _HoverButton(QPushButton):
    """``mouseenter`` -> ``enterEvent``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.on_hover: Callable[[], None] | None = None

    def enterEvent(self, event: Any) -> None:  # noqa: N802 - Qt naming
        if self.on_hover is not None:
            self.on_hover()
        super().enterEvent(event)


def _extend_tip(button: QAbstractButton, detail: str) -> None:
    button.setToolTip(f"{button.toolTip()}\n{detail}")


def _recalculate_toc_cmd(edits: tuple[TocEdit, ...]) -> Command:

    def command(state: EditorState) -> Transaction:
        ops: list[Op] = []
        for e in edits:
            block = block_by_id(state.doc, e.block_id)
            if block is None:
                continue  # Skip a stale entry.
            style = style_at_runs(block.runs, e.start)
            if style is None:  # Fall back to the entry's style.
                style = e.style
            ops.append(DeleteRangeOp(block_id=e.block_id, start=e.start, end=e.end))
            ops.append(
                InsertTextOp(
                    at=DocPosition(block_id=e.block_id, offset=e.start),
                    text=e.text,
                    style=style,  # ``...(style? { style }: {})``
                )
            )
        return tr(ops, state.selection, "command")

    return command


class _CellFace(QObject):
    """Paint a table-grid cell and its selected state on ``QEvent.Paint``.

    A Qt button face rounds its corners and shades its ground, so a palette
    alone cannot produce a flat tile. The cell therefore paints its two
    colours directly, the same shape the context menu uses for its rows.
    :meth:`set_on` toggles the selected state, and the filter installs itself
    on construction.
    """

    def __init__(self, cell: QWidget, theme: ThemeName) -> None:
        super().__init__(cell)
        self._cell = cell
        #: The cell colours are the same in both themes, so the theme only
        #: records which palette this face was built under.
        self.theme = theme
        self._on = False
        cell.installEventFilter(self)

    def set_on(self, on: bool) -> None:
        """Set the selected state, repainting only when it flips."""
        if self._on == on:
            return
        self._on = on
        self._cell.update()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        del obj
        if event.type() != QEvent.Type.Paint:
            return False
        painter = QPainter(self._cell)
        ground = QColor(theme_pick(_CELL_ON_FILL if self._on else _CELL_FILL, self.theme))
        painter.fillRect(self._cell.rect(), ground)
        painter.setPen(QColor(theme_pick(_CELL_ON_EDGE if self._on else _CELL_EDGE, self.theme)))
        painter.drawRect(self._cell.rect().adjusted(0, 0, -1, -1))
        return True


def _place_of(item: QListWidgetItem) -> tuple[str, Any]:
    """The ``(kind, value)`` a place-list row carries: ``"top"``/``None``,
    ``"heading"``/block id or ``"bookmark"``/name. A section label row is
    not a place and reads back as ``"group"``."""
    kind = item.data(Qt.ItemDataRole.UserRole)
    if kind is None:
        return ("group", None)
    return (str(kind), item.data(Qt.ItemDataRole.UserRole + 1))


def _place_items(w: QListWidget, places: Any) -> None:
    """Fill the place list the way OOXML's / does: the top of the
    document first, then the headings (indented by level) and the bookmarks
    under their own labels."""
    top = QListWidgetItem("Top of the Document")
    top.setData(Qt.ItemDataRole.UserRole, "top")
    w.addItem(top)
    if places.headings:
        w.addItem(_place_group("Headings"))
        for block_id, level, text in places.headings:
            row = QListWidgetItem(("    " * min(level - 1, 8)) + (text or "(untitled)"))
            row.setData(Qt.ItemDataRole.UserRole, "heading")
            row.setData(Qt.ItemDataRole.UserRole + 1, block_id)
            w.addItem(row)
    if places.bookmarks:
        w.addItem(_place_group("Bookmarks"))
        for name in places.bookmarks:
            row = QListWidgetItem(name)
            row.setData(Qt.ItemDataRole.UserRole, "bookmark")
            row.setData(Qt.ItemDataRole.UserRole + 1, name)
            w.addItem(row)
    w.setCurrentRow(0)


def _place_group(title: str) -> QListWidgetItem:
    """A non-selectable section label row (the semibold "Headings" /
    "Bookmarks" labels of the reference list)."""
    row = QListWidgetItem(title)
    row.setFlags(Qt.ItemFlag.NoItemFlags)
    return row


def _match_place(w: QListWidget, target: str) -> None:
    """Select the row a ``#name``-style link points at (a bookmark name, a
    heading block id or the top of the document)."""
    if target in ("_top", ""):
        for i in range(w.count()):
            if _place_of(w.item(i))[0] == "top":
                w.setCurrentRow(i)
                return
    for i in range(w.count()):
        kind, value = _place_of(w.item(i))
        if kind in ("bookmark", "heading") and value == target:
            w.setCurrentRow(i)
            return


class InsertTabMixin:
    """The Insert tab plus the table / link / shape popovers it opens."""
    if TYPE_CHECKING:
        # facade members (generated for mypy)
        # Declared here so the mixin type-checks on its own; the facade
        # supplies the real implementations (see ribbon_commands.py).
        app: Any
        tabs_by_id: Any

        def _dispatch(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _inspect_content_control_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def _note_unavailable(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def begin_col(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def big_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def close_pop(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def enable(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def end_col(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def focus_editor(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def group(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_equation_editor(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_pop(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def open_symbol_picker(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def small_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def tab(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def toggle(self, *args: Any, **kwargs: Any) -> Any:
            ...
        def txt_btn(self, *args: Any, **kwargs: Any) -> Any:
            ...

    # ------------------------------------------------------------------
    # - Table grid and shape popovers
    # ------------------------------------------------------------------

    def _touch_ui(self: Any) -> bool:
        """True on mobile/touch profiles where ribbon popovers need 44px targets."""
        profile = getattr(self.app, "platform_profile", None)
        if getattr(profile, "is_mobile", False):
            return True
        touch_sim = getattr(self.app, "touch_simulation_enabled", None)
        if callable(touch_sim):
            try:
                if touch_sim():
                    return True
            except Exception:  # pragma: no cover - defensive
                pass
        state = getattr(self.app, "responsive_state", None)
        return bool(getattr(state, "touch_mode", False))

    def _prepare_insert(self: Any, *, ensure_selection: bool = True) -> bool:
        """Check read-only/mode gates and make sure a caret/selection exists."""
        if bool(getattr(self.app, "readonly", False)) or self.app.runtime.mode != "edit":
            self._flash("Editing is off. Switch to Edit mode to insert.")
            return False
        if ensure_selection and self.app.runtime.selection is None:
            ensure = getattr(self.app, "_ensure_paragraph_selection", None)
            if callable(ensure):
                ensure()
            if self.app.runtime.selection is None:
                self._flash("Place the caret in the text first.")
                return False
        return True

    def table_grid_popover(self: Any, anchor: QWidget) -> None:
        """Open the table grid popover; a click inserts the hovered rows and columns.

        The grid offers up to 8 rows by 10 columns.
        """
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        label = QLabel(tl("Insert table"), wrap)
        label.setObjectName("sw-grid-label")
        _paint_pop_label(label, self.app.theme_name)
        grid = QWidget(wrap)
        grid.setObjectName("sw-grid")
        cells = QGridLayout(grid)
        cells.setContentsMargins(0, 0, 0, 0)
        touch = bool(self._touch_ui())
        cells.setSpacing(4 if touch else 2)
        cell_size = 44 if touch else 15
        matrix: list[list[_HoverButton]] = [
            [_HoverButton(grid) for _ in range(TABLE_GRID_COLS)]
            for _ in range(TABLE_GRID_ROWS)
        ]

        def highlight(row: int, col: int) -> None:
            for r in range(TABLE_GRID_ROWS):
                for c in range(TABLE_GRID_COLS):
                    on = r <= row and c <= col
                    _class_with(matrix[r][c], "on", on)
                    faces[r][c].set_on(on)
                    matrix[r][c].setAccessibleName(
                        f"Insert {c + 1} by {r + 1} table"
                        + (" (selected)" if on else "")
                    )
            label.setText(f"{col + 1} \u00d7 {row + 1} table")

        faces: list[list[_CellFace]] = [
            [_CellFace(matrix[r][c], self.app.theme_name) for c in range(TABLE_GRID_COLS)]
            for r in range(TABLE_GRID_ROWS)
        ]
        for r in range(TABLE_GRID_ROWS):
            for c in range(TABLE_GRID_COLS):
                cell = matrix[r][c]
                # The object name marks the cell for the face painter; without it
                # the grid paints as bare buttons and the hover highlight
                # never shows.
                cell.setObjectName("cell")
                cell.setFixedSize(cell_size, cell_size)
                cell.setToolTip(f"{c + 1} \u00d7 {r + 1} table")
                cell.setAccessibleName(f"Insert {c + 1} by {r + 1} table")
                cell.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                cell.clicked.connect(
                    lambda _checked=False, rr=r, cc=c: self._insert_table(rr, cc)
                )
                # ``mouseenter`` -> ``enterEvent``.
                cell.on_hover = lambda rr=r, cc=c: highlight(rr, cc)
                cells.addWidget(cell, r, c)
        if touch:
            grid_scroll = QScrollArea(wrap)
            grid_scroll.setObjectName("sw-grid-scroll")
            grid_scroll.setFrameShape(QFrame.Shape.NoFrame)
            grid_scroll.setWidgetResizable(True)
            grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            grid_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            grid_scroll.setWidget(grid)
            vp_w = int(self.app.window.width()) if self.app.window is not None else 390
            vp_h = int(self.app.window.height()) if self.app.window is not None else 700
            max_w = max(220, min(340, vp_w - 36))
            max_h = max(200, min(320, vp_h - 240))
            grid_w = TABLE_GRID_COLS * cell_size + (TABLE_GRID_COLS - 1) * 4
            grid_h = TABLE_GRID_ROWS * cell_size + (TABLE_GRID_ROWS - 1) * 4
            grid_scroll.setFixedSize(min(grid_w, max_w), min(grid_h, max_h))
            install_touch_scroll(grid_scroll, horizontal=True, vertical=True)
            outer.addWidget(grid_scroll)
        else:
            outer.addWidget(grid)
        outer.addWidget(label)
        self.open_pop(anchor, wrap)

    def _insert_table(self: Any, row: int, col: int) -> None:
        self.close_pop()
        if not self._prepare_insert():
            return
        self._dispatch(insert_table(row + 1, col + 1))
        self.focus_editor()

    def shapes_popover(self: Any, anchor: QWidget) -> None:
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)
        label = QLabel(tl("Insert shape"), wrap)
        label.setObjectName("sw-grid-label")
        _paint_pop_label(label, self.app.theme_name)
        touch = self._touch_ui()
        cell_px = 44 if touch else 28
        icon_px = 20 if touch else 18
        theme_name = self.app.theme_name
        from solidwriting.ui.ui_tokens import tokens_for

        token = tokens_for(theme_name)
        cell_palette = palette_with(
            theme_name,
            {
                QPalette.ColorRole.Window: token.surface_subtle,
                QPalette.ColorRole.Button: token.surface_subtle,
                QPalette.ColorRole.WindowText: token.ink_primary,
                QPalette.ColorRole.ButtonText: token.ink_primary,
            },
        )

        def section(title: str, ids: Sequence[str]) -> None:
            head = QLabel(title, wrap)
            head.setObjectName("sw-grid-cat")
            _paint_pop_label(head, self.app.theme_name, px=_CAT_FONT_PX, bold=True)
            outer.addWidget(head)
            grid = QWidget(wrap)
            grid.setObjectName("sw-grid")
            cells = QGridLayout(grid)
            cells.setContentsMargins(0, 0, 0, 0)
            cells.setSpacing(4 if touch else 2)
            for index, item_id in enumerate(ids):
                if item_id not in SHAPE_ITEMS:
                    continue
                icon_key, name, _preset = SHAPE_ITEMS[item_id]
                cell = QPushButton(grid)
                cell.setFixedSize(cell_px, cell_px)
                cell.setToolTip(name)
                cell.setAccessibleName(f"Insert {name}")
                cell.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
                cell.setPalette(cell_palette)
                cell.setAutoFillBackground(False)
                set_control_icon(
                    cell, ICONS.get(icon_key, ""), icon_px, ink=token.ink_primary
                )
                cell.clicked.connect(
                    lambda _checked=False, i=item_id, n=name: self._insert_shape(i, n)
                )
                cells.addWidget(cell, index // SHAPES_COLS, index % SHAPES_COLS)
            outer.addWidget(grid)

        recent = [i for i in read_recent(SHAPE_RECENT_KEY, 8) if i in SHAPE_ITEMS]
        if recent:
            section("Recently used", recent)
        for title, ids in SHAPE_CATEGORIES:
            section(title, ids)
        outer.addWidget(label)
        self.open_pop(anchor, wrap)

    def _insert_shape(self: Any, item_id: str, name: str) -> None:
        push_recent(SHAPE_RECENT_KEY, item_id, 8)
        self.close_pop()
        if not self._prepare_insert():
            return
        if self.app.runtime.state().selection is None:
            self.app.select_object(None)
            ensure = getattr(self.app, "_ensure_paragraph_selection", None)
            if callable(ensure):
                ensure()
            if self.app.runtime.selection is None:
                self._flash("Place the caret in the text first.")
                return
        _icon_key, _name, preset = SHAPE_ITEMS[item_id]
        if preset is None:
            shape_id = fresh_block_id()
            para_id = fresh_block_id()
            self._dispatch(insert_text_box(shape_id, para_id))
            from solidwriting.model.ops import locate_shape

            if locate_shape(self.app.runtime.doc, shape_id) is None:
                self._flash("Text box not inserted. Place the caret in the text first.")
                self.focus_editor()
                return
            self.app.select_object(shape_id)
            enter = getattr(self.app, "enter_shape_text", None)
            if not callable(enter):
                enter = getattr(self.app, "_start_shape_text", None)
            if callable(enter):
                enter(shape_id)
            self.focus_editor()
            return
        from solidwriting.model.ops import locate_shape

        shape_id = fresh_block_id()
        self._dispatch(insert_shape(preset, shape_id))
        if locate_shape(self.app.runtime.doc, shape_id) is None:
            self.app.flash_status("Could not insert shape: place the cursor in a paragraph first.")
            self.focus_editor()
            return
        self.app.select_object(shape_id)
        rect = object_rect(self.app.tree, shape_id)
        if rect is not None:
            self.app.view.layer.ensure_visible(
                CaretRect(
                    page_index=rect.page_index,
                    x=rect.x,
                    y=rect.y,
                    height=rect.height,
                ),
                "center",
            )
        self.focus_editor()  # arm keyboard (Delete / Escape / Enter-to-edit)

    # ------------------------------------------------------------------
    # - linkDialog (Web address / This document)
    # ------------------------------------------------------------------

    def link_dialog(self: Any, anchor: QWidget, url: str = "") -> None:
        """Web address, email, or a place in this document (top / heading /
        bookmark); ``#name`` preselects the bookmark, Remove / Apply /
        Enter-to-apply."""
        from solidwriting.ui.native_theme import scrollbar_stylesheet
        from solidwriting.ui.ui_tokens import RADIUS_SM, style_primary_button, tokens_for

        theme = self.app.theme_name
        tok = tokens_for(theme)
        doc = self.app.runtime.doc
        places = link_targets(doc)
        bookmarks = places.bookmarks
        start_internal = url.startswith("#")
        start_email = url.lower().startswith("mailto:")
        wrap = QWidget()
        wrap.setObjectName("sw-link-popover")
        wrap.setMinimumWidth(290)
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(8)

        tab_qss = (
            f"QPushButton {{ background: {tok.surface_subtle}; color: {tok.ink_secondary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 10px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {tok.surface_hover}; color: {tok.ink_primary}; }}"
            f"QPushButton[active='true'] {{ background: {tok.accent_subtle}; "
            f"color: {tok.accent_text}; border: 1px solid {tok.accent_fill}; }}"
        )
        input_qss = (
            f"QLineEdit {{ background: {tok.surface_card}; color: {tok.ink_primary}; "
            f"border: 1px solid {tok.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 8px; }"
            f"QLineEdit:focus {{ border-color: {tok.accent_fill}; }}"
        )

        modes = QWidget(wrap)
        mode_layout = QHBoxLayout(modes)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(4)
        web_tab = QPushButton(tl("Web address"), modes)
        email_tab = QPushButton(tl("Email"), modes)
        doc_tab = QPushButton(tl("This document"), modes)
        for tb in (web_tab, email_tab, doc_tab):
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.setMinimumHeight(28)
            tb.setStyleSheet(tab_qss)
            mode_layout.addWidget(tb, 1)
        outer.addWidget(modes)

        address = QLineEdit(wrap)
        address.setObjectName("sw-link-url-input")
        address.setPlaceholderText("https://example.com")
        address.setMinimumHeight(30)
        address.setStyleSheet(input_qss)
        address.setText("" if (start_internal or start_email) else url)
        outer.addWidget(address)

        email_host = QWidget(wrap)
        email_lay = QVBoxLayout(email_host)
        email_lay.setContentsMargins(0, 0, 0, 0)
        email_lay.setSpacing(6)
        email_addr = QLineEdit(email_host)
        email_addr.setObjectName("sw-link-email-input")
        email_addr.setPlaceholderText("name@example.com")
        email_addr.setMinimumHeight(30)
        email_addr.setStyleSheet(input_qss)
        email_subj = QLineEdit(email_host)
        email_subj.setObjectName("sw-link-email-subject")
        email_subj.setPlaceholderText(tl("Subject (optional)"))
        email_subj.setMinimumHeight(30)
        email_subj.setStyleSheet(input_qss)
        if start_email:
            raw_mail = url[7:]
            if "?subject=" in raw_mail:
                m_addr, m_subj = raw_mail.split("?subject=", 1)
                email_addr.setText(m_addr)
                email_subj.setText(m_subj)
            else:
                email_addr.setText(raw_mail)
        email_lay.addWidget(email_addr)
        email_lay.addWidget(email_subj)
        outer.addWidget(email_host)

        bm_host = QWidget(wrap)
        bm_layout = QVBoxLayout(bm_host)
        bm_layout.setContentsMargins(0, 0, 0, 0)
        bm_layout.setSpacing(4)
        bm_label = QLabel(tl("Select a place in this document:"), bm_host)
        bm_label.setWordWrap(True)
        bm_select = QListWidget(bm_host)
        bm_select.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bm_select.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        bm_select.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        bm_select.setMinimumHeight(120)
        bm_select.setMaximumHeight(220)
        bm_select.setStyleSheet(
            f"QListWidget {{ background: {tok.surface_card}; color: {tok.ink_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: {RADIUS_SM}px; }}"
            f"QListWidget::item:selected {{ background: {tok.accent_subtle}; "
            f"color: {tok.ink_primary}; }}"
        )
        bm_select.verticalScrollBar().setStyleSheet(scrollbar_stylesheet(theme))
        _place_items(bm_select, places)
        if start_internal:
            _match_place(bm_select, url[1:])
        bm_layout.addWidget(bm_label)
        bm_layout.addWidget(bm_select)
        note = QLabel(
            "No bookmarks yet. Add one from Navigator > Marks.", bm_host
        )
        note.setObjectName("sw-grid-label")
        note.setWordWrap(True)
        _paint_pop_label(note, theme)
        note.setVisible(not bookmarks)
        bm_layout.addWidget(note)
        outer.addWidget(bm_host)

        state: dict[str, str] = {
            "mode": "doc" if start_internal else ("email" if start_email else "web")
        }

        def apply_mode() -> None:
            mode = state["mode"]
            address.setVisible(mode == "web")
            email_host.setVisible(mode == "email")
            bm_host.setVisible(mode == "doc")
            note.setVisible(mode == "doc" and not bookmarks)
            for tb, active in (
                (web_tab, mode == "web"),
                (email_tab, mode == "email"),
                (doc_tab, mode == "doc"),
            ):
                tb.setProperty("active", "true" if active else "false")
                tb.style().unpolish(tb)
                tb.style().polish(tb)
                _class_with(tb, "active", active)
            apply.setEnabled(True)

        web_tab.clicked.connect(lambda _c=False: _set_mode("web"))
        email_tab.clicked.connect(lambda _c=False: _set_mode("email"))
        doc_tab.clicked.connect(lambda _c=False: _set_mode("doc"))

        def _set_mode(mode: str) -> None:
            state["mode"] = mode
            apply_mode()
            if mode == "web":
                address.setFocus()
            elif mode == "email":
                email_addr.setFocus()

        rows = QWidget(wrap)
        row_layout = QHBoxLayout(rows)
        row_layout.setContentsMargins(0, 2, 0, 0)
        row_layout.setSpacing(6)
        remove = QPushButton(tl("Remove"), rows)
        remove.setObjectName("danger")
        remove.setCursor(Qt.CursorShape.PointingHandCursor)
        remove.setMinimumHeight(30)
        remove.setStyleSheet(
            f"QPushButton {{ background: {tok.surface_subtle}; color: {tok.danger_ink}; "
            f"border: 1px solid {tok.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 12px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {tok.danger_fill}; color: {tok.danger_ink}; }}"
        )
        apply = QPushButton(tl("Apply"), rows)
        apply.setObjectName("primary")
        apply.setCursor(Qt.CursorShape.PointingHandCursor)
        apply.setMinimumHeight(30)
        style_primary_button(apply, theme)
        apply.setStyleSheet(
            f"QPushButton {{ background: {tok.accent_fill}; color: {tok.accent_ink}; "
            f"border: 1px solid {tok.accent_fill}; border-radius: {RADIUS_SM}px; "
            "padding: 4px 14px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {tok.accent_hover_fill}; }}"
        )
        row_layout.addStretch(1)
        row_layout.addWidget(remove)
        row_layout.addWidget(apply)
        outer.addWidget(rows)

        def do_apply() -> None:
            mode = state["mode"]
            if mode == "doc":
                item = bm_select.currentItem()
                if item is None:
                    return
                kind, value = _place_of(item)
            elif mode == "email":
                mail = email_addr.text().strip()
                if not mail:
                    return
                subj = email_subj.text().strip()
                target_url = f"mailto:{mail}" + (f"?subject={subj}" if subj else "")
                kind, value = ("url", target_url)
            else:
                text = address.text().strip()
                kind, value = ("url", text) if text else ("none", None)
            self.close_pop()
            if kind == "url":
                self._dispatch(set_link_cmd(value))
            elif kind == "bookmark":
                self._dispatch(insert_link_to_place_cmd(bookmark=value))
            elif kind == "heading":
                self._dispatch(insert_link_to_place_cmd(heading=value))
            elif kind == "top":
                self._dispatch(insert_link_to_place_cmd(top=True))
            self.focus_editor()

        apply.clicked.connect(lambda _c=False: do_apply())
        remove.clicked.connect(lambda _c=False: self._remove_link())
        address.returnPressed.connect(do_apply)
        email_addr.returnPressed.connect(do_apply)
        email_subj.returnPressed.connect(do_apply)
        apply_mode()
        self.open_pop(anchor, wrap)

    def _remove_link(self: Any) -> None:
        self.close_pop()
        self._dispatch(set_link_cmd(None))
        self.focus_editor()

    # ------------------------------------------------------------------
    # - drawing-shape fill / outline pickers (both surfaces)
    # ------------------------------------------------------------------

    def selected_object(self: Any) -> str | None:
        """The primary object selection, straight from the shell's host state; ``None`` while
        nothing is selected, which is exactly"""
        return self.app.selected_object_id()

    def selected_shape(self: Any) -> Any:
        """DRAWING SHAPE block, or ``None`` when the selection is anything else."""
        shape_id = self.selected_object()
        if shape_id is None:
            return None
        from solidwriting.model.ops import locate_shape

        loc = locate_shape(self.app.runtime.doc, shape_id)
        return loc.block if loc is not None else None

    def shape_fill_popover(self: Any, anchor: QWidget) -> None:
        shape_id = self.selected_object()
        shape = self.selected_shape()
        if shape_id is None or shape is None:
            return
        last = (
            shape.fill.color
            if getattr(shape.fill, "color", None) is not None
            else "#bcd6ef"
        )

        def dispatch(patch: ShapePropsPatch) -> None:
            from solidwriting.editor.commands import set_shape_props

            self._dispatch(set_shape_props(shape_id, patch))
            self.focus_editor()

        def on_pick(color: str) -> None:
            dispatch(ShapePropsPatch(fill=ShapeFillSolid(color=color)))

        def on_clear() -> None:
            dispatch(ShapePropsPatch(fill=ShapeFillNone()))

        self.color_popover(anchor, last, "No fill", on_pick, on_clear)

    def shape_outline_popover(self: Any, anchor: QWidget) -> None:
        """
        Width / Dash rows + ``No outline`` + ``More colours...``."""
        shape_id = self.selected_object()
        shape = self.selected_shape()
        if shape_id is None or shape is None:
            return
        stroke = shape.stroke
        current = stroke if getattr(stroke, "color", None) else None
        base_color = current.color if current is not None else "#41719c"
        base_width = current.width_pt if current is not None else 1.0
        base_dash = getattr(current, "dash", None)
        state: dict[str, Any] = {
            "color": base_color,
            "width": base_width,
            "dash": base_dash,
        }

        from solidwriting.editor.commands import set_shape_props

        def dispatch(patch: ShapePropsPatch) -> None:
            self._dispatch(set_shape_props(shape_id, patch))
            self.focus_editor()

        def _dispatch_stroke() -> None:
            dispatch(
                ShapePropsPatch(
                    stroke=ShapeStrokeSolid(
                        color=state["color"],
                        width_pt=state["width"],
                        dash=state["dash"],
                    )
                )
            )

        def _stroke(color: str) -> None:
            self.record_color(color)
            state["color"] = color
            _dispatch_stroke()

        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)
        outer.addWidget(self.swatch_grid(PALETTE, lambda c: _stroke(c)))

        width_sel = QComboBox(wrap)
        # stay out of Qt's focus chain (ribbon-button rule).
        width_sel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for width in SHAPE_STROKE_WIDTHS:
            width_sel.addItem(f"{width} pt", width)
            if abs(width - base_width) < 1e-6:
                width_sel.setCurrentIndex(width_sel.count() - 1)
        def _width_changed(_index: int) -> None:
            state["width"] = float(width_sel.currentData())
            _dispatch_stroke()

        width_sel.currentIndexChanged.connect(_width_changed)
        dash_sel = QComboBox(wrap)
        # stay out of Qt's focus chain (ribbon-button rule).
        dash_sel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for dash, name in SHAPE_DASHES:
            dash_sel.addItem(name, dash)
            if (base_dash or "solid") == dash:
                dash_sel.setCurrentIndex(dash_sel.count() - 1)
        def _dash_changed(_index: int) -> None:
            dash = cast(ShapeDash, str(dash_sel.currentData()))
            state["dash"] = None if dash == "solid" else dash
            _dispatch_stroke()

        dash_sel.currentIndexChanged.connect(_dash_changed)
        outer.addWidget(self._labelled_row(wrap, "Width", width_sel))
        outer.addWidget(self._labelled_row(wrap, "Dash", dash_sel))
        _pop_action_rule(outer, self.app.theme_name)
        none = QPushButton(tl("No outline"), wrap)
        none.setObjectName("pop-action")
        _paint_pop_row(none, self.app.theme_name)
        none.clicked.connect(
            lambda _c=False: self._run_menu_item(
                lambda: dispatch(ShapePropsPatch(stroke=ShapeStrokeNone()))
            )
        )
        outer.addWidget(none)
        _pop_action_rule(outer, self.app.theme_name)
        more = QPushButton(tl("More colours\u2026"), wrap)
        more.setObjectName("pop-action")
        _paint_pop_row(more, self.app.theme_name)
        more.clicked.connect(
            lambda _c=False: self._more_colours(state["color"], _stroke)
        )
        outer.addWidget(more)
        self.open_pop(anchor, wrap)

    def _stroke_dash(
        self: Any,
        dash_sel: QComboBox,
        color: str,
        width_pt: float,
        dispatch: Callable[[ShapePropsPatch], None],
    ) -> None:
        dash = cast(ShapeDash, str(dash_sel.currentData()))
        dispatch(
            ShapePropsPatch(
                stroke=ShapeStrokeSolid(
                    color=color, width_pt=width_pt, dash=None if dash == "solid" else dash
                )
            )
        )

    def _labelled_row(
        self: Any, parent: QWidget, text: str, control: QWidget
    ) -> QWidget:
        row = QWidget(parent)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label = QLabel(text, row)
        label.setObjectName("pop-row-label")
        _paint_pop_label(label, self.app.theme_name)
        label.setMinimumWidth(_ROW_LABEL_MIN_WIDTH)  # 52 px minimum
        if isinstance(control, QComboBox):
            _paint_pop_select(control, self.app.theme_name)
        layout.addWidget(label)
        layout.addWidget(control, 1)
        return row

    # ------------------------------------------------------------------
    # creates in the middle of this block, )
    # ------------------------------------------------------------------

    def build_insert_tab(self: Any, panel: QWidget) -> None:
        self.group(panel, "Pages")
        prev = self.begin_col()
        page_break_btn = self.small_btn(
            ICONS["pageBreak"], "Page Break", "Page break (Ctrl+Enter)", self._insert_page_break
        )
        _extend_tip(
            page_break_btn,
            "Split the paragraph at the caret and start the next one on a new "
            "page. Main text only (a page break cannot go inside a table cell).",
        )
        section_break_btn = self.small_btn(
            ICONS["sectionBreak"],
            "Section Break",
            "Section break - next page",
            self._insert_section_break,
        )
        self.end_col(prev)
        _extend_tip(
            section_break_btn,
            "End the current section at the caret and start the next one on a "
            "new page, keeping this section's page setup (size, margins, "
            "columns, headers and footers). Main text only.",
        )
        prev = self.begin_col()

        def insert_cover_page() -> None:
            from solidwriting.editor.commands import (
                apply_named_style,
                set_char_style,
                set_para_props,
            )
            from solidwriting.model.position import DocPosition, DocSelection

            self.app._ensure_paragraph_selection()
            self._dispatch(insert_text("Document Title"))
            sel = self.app.runtime.selection
            if sel is not None:
                blk = block_by_id(self.app.runtime.doc, sel.focus.block_id)
                if isinstance(blk, Paragraph):
                    end_off = sum(len(r.text) for r in blk.runs)
                    self.app.set_selection(
                        DocSelection(DocPosition(blk.id, 0), DocPosition(blk.id, end_off))
                    )
                    self._dispatch(apply_named_style("Title"))
                    self._dispatch(set_para_props({"align": "center", "space_after_px": 10.0}))
                    self.app.set_selection(
                        DocSelection(DocPosition(blk.id, end_off), DocPosition(blk.id, end_off))
                    )
            self._dispatch(insert_text("\nDocument Subtitle"))
            sub_sel = self.app.runtime.selection
            if sub_sel is not None:
                sub_blk = block_by_id(self.app.runtime.doc, sub_sel.focus.block_id)
                if isinstance(sub_blk, Paragraph):
                    sub_end = sum(len(r.text) for r in sub_blk.runs)
                    self.app.set_selection(
                        DocSelection(DocPosition(sub_blk.id, 0), DocPosition(sub_blk.id, sub_end))
                    )
                    self._dispatch(set_para_props({"align": "center", "space_after_px": 24.0}))
                    self._dispatch(set_char_style({"font_size_px": 16.0, "italic": True}))
                    self.app.set_selection(
                        DocSelection(
                            DocPosition(sub_blk.id, sub_end), DocPosition(sub_blk.id, sub_end)
                        )
                    )
            self._dispatch(insert_page_break())
            self.focus_editor()

        self.small_btn(
            ICONS["newDoc"],
            "Cover Page",
            "Insert a cover title block and page break",
            insert_cover_page,
        )
        self.end_col(prev)

        self.group(panel, "Tables")

        def open_table_grid() -> None:
            self.table_grid_popover(ins_table_btn)

        ins_table_btn = self.big_btn(
            ICONS["table"], "Table", "Insert table", open_table_grid, caret=True
        )

        ctl: Any = self

        def open_quick_tables() -> None:
            entries = [
                MenuItem(
                    label="Quick Table: Tabular List",
                    on_click=lambda: ctl.app.insert_quick_table("tabular_list"),
                ),
                MenuItem(
                    label="Quick Table: Matrix",
                    on_click=lambda: ctl.app.insert_quick_table("matrix"),
                ),
                MenuItem(
                    label="Quick Table: Calendar",
                    on_click=lambda: ctl.app.insert_quick_table("calendar"),
                ),
                MenuItem(
                    label="Convert Text to Table",
                    on_click=lambda: ctl.app.convert_selection_to_table("\t"),
                ),
            ]
            ctl.open_pop(quick_table_btn, ctl.menu(entries))

        prev = self.begin_col()
        quick_table_btn = self.small_btn(
            ICONS["table"],
            "Quick Tables",
            "Insert a Quick Table preset or convert text to a table",
            open_quick_tables,
            caret=True,
        )
        self.enable(quick_table_btn, lambda _fmt: self.app.runtime.mode == "edit", "Editing only")
        self.small_btn(
            ICONS["toc"],
            "Page Number",
            "Insert a live page number field at the caret",
            lambda: (self._dispatch(insert_field_cmd(FieldSpecPage())), self.focus_editor()),
        )
        self.end_col(prev)

        self.group(panel, "Illustrations")
        self.big_btn(
            ICONS["image"],
            "Pictures",
            "Insert image from your device",
            self._pick_and_insert_image,
        )

        def open_shapes() -> None:
            self.shapes_popover(ins_shape_btn)

        ins_shape_btn = self.big_btn(
            ICONS["shapes"], "Shapes", "Insert a shape", open_shapes, caret=True
        )
        self.small_btn(
            ICONS["shapeTextBox"],
            "Text Box",
            "Insert a text box",
            lambda: self._insert_shape("textbox", "Text Box"),
        )
        prev = self.begin_col()

        def open_charts() -> None:
            cast(Any, self).chart_insert_popover(ins_chart_btn)

        ins_chart_btn = self.small_btn(
            ICONS["chart"],
            "Chart",
            "Insert a live editable chart",
            open_charts,
            caret=True,
        )

        def open_diagram() -> None:
            cast(Any, self).diagram_insert_popover(ins_sa_btn)

        ins_sa_btn = self.small_btn(
            ICONS["diagram"],
            "Diagram",
            "Insert a live editable diagram",
            open_diagram,
            caret=True,
        )
        self.end_col(prev)

        self.group(panel, "Links")
        prev = self.begin_col()

        def open_link() -> None:
            self.link_dialog(ins_link_btn, self.app.link_at_caret() or "")

        ins_link_btn = self.small_btn(
            ICONS["link"], "Link", "Insert/remove hyperlink", open_link
        )
        self.toggle(ins_link_btn, lambda _fmt: self.app.link_at_caret() is not None)
        self.small_btn(
            ICONS["bookmark"],
            "Bookmark",
            "Add, jump to, or delete bookmarks",
            self.app.open_bookmarks_dialog,
        )
        self.end_col(prev)
        prev = self.begin_col()
        self.small_btn(
            ICONS["dateTime"],
            "Date && Time",
            "Insert current date or time (static text or live field)",
            self.app.open_date_time_dialog,
        )
        self.end_col(prev)

        self.group(panel, "Symbols")
        self.big_btn(
            ICONS["equation"],
            "Equation",
            "Insert equation (MathML)",
            self.open_equation_editor,
            item_id="insert.equation.insert-equation",
        )
        self.big_btn(
            ICONS["symbol"],
            "Symbol",
            "Insert symbol or special character",
            self.open_symbol_picker,
            item_id="insert.symbols.insert-symbol-or-special-character",
        )

        self.group(panel, "Controls")
        prev = self.begin_col()
        rich_btn = self.small_btn(
            ICONS["sdtText"],
            "Rich Text",
            "Rich text content control (wraps the selection or selected image)",
            self._insert_rich_sdt,
        )
        _extend_tip(
            rich_btn,
            "Wrap the caret, the selected text or the selected image in one "
            "field you can restyle and refill as a unit. A selection spanning "
            "two paragraphs cannot be wrapped.",
        )
        plain_btn = self.small_btn(
            ICONS["sdtText"],
            "Plain Text",
            "Plain text content control (single-format editable field)",
            lambda: self._insert_sdt("plainText", {"alias": "Plain Text"}),
        )
        _extend_tip(
            plain_btn,
            "Insert an unformatted text field for short single-line values "
            "such as names or codes.",
        )
        self.end_col(prev)

        prev = self.begin_col()
        check_btn = self.small_btn(
            ICONS["sdtCheckbox"],
            "Check Box",
            "Check box content control",
            lambda: self._insert_sdt("checkbox", {"alias": "Check Box"}),
        )
        _extend_tip(
            check_btn,
            "Insert a clickable check box. Clicking it in the document toggles "
            "it: no dialog and no keystroke needed.",
        )
        combo_btn = self.small_btn(
            ICONS["sdtDropdown"],
            "Combo Box",
            "Combo box content control (list choices plus custom typing)",
            self._insert_combobox_sdt,
        )
        _extend_tip(
            combo_btn,
            "Insert a combo box that offers preset choices while still "
            "letting you type a custom value directly.",
        )
        self.end_col(prev)

        prev = self.begin_col()
        drop_btn = self.small_btn(
            ICONS["sdtDropdown"],
            "Drop-Down",
            "Drop-down list content control",
            self._insert_dropdown_sdt,
        )
        _extend_tip(
            drop_btn,
            "Insert a field offering a fixed list of choices; clicking it in the "
            "document opens the list. You are asked for the items first.",
        )
        date_btn = self.small_btn(
            ICONS["sdtDate"],
            "Date Picker",
            "Date picker content control",
            lambda: self._insert_sdt(
                "date", {"alias": "Date", "date_format": "M/d/yyyy"}
            ),
        )
        _extend_tip(
            date_btn,
            "Insert a date field; clicking it in the document opens a calendar "
            "and writes the choice in the control's own date format.",
        )
        self.end_col(prev)

        prev = self.begin_col()
        props_btn = self.small_btn(
            ICONS["sdtProps"],
            "Properties",
            "Content control properties & content "
            "(inspect the control at the caret)",
            self._inspect_content_control_btn,
        )
        self._sdt_props_btn = props_btn
        _extend_tip(
            props_btn,
            "Show the control's type, title, locks and content side by side. "
            "Unavailable until the caret sits inside a content control.",
        )
        self.enable(
            props_btn,
            lambda f: f.in_content_control,
            "place the caret in a content control",
        )
        remove_btn = self.small_btn(
            ICONS["sdtRemove"],
            "Remove",
            "Remove the content control at the caret or around the selected "
            "image (keeps its content)",
            self._remove_sdt,
        )
        _extend_tip(
            remove_btn,
            "Strip the control's frame and leave its text exactly as it is. "
            "Unavailable until the caret sits inside a content control.",
        )
        self.enable(
            remove_btn,
            lambda f: f.in_content_control,
            "place the caret in a content control",
        )
        self.end_col(prev)
        prev_dm = self.begin_col()
        design_btn = self.small_btn(
            ICONS["sdtProps"],
            "Design Mode",
            "Toggle Design Mode to highlight all content controls",
            lambda: self.app.toggle_sdt_design_mode(),
        )
        design_btn.setObjectName("sw-sdt-design-mode")
        self.toggle(design_btn, lambda _f: bool(getattr(self.app, "_sdt_design_mode", False)))
        self.end_col(prev_dm)

    def _build_picture_tab(self: Any) -> None:
        panel = self.tabs_by_id["picture"].panel
        self.group(panel, "Adjust")
        self.enable(
            self.btn(
                ICONS["image"],
                "Format Picture inspector (size, position, crop, alt text)",
                lambda: self.app.open_format_object_inspector(),
            ),
            lambda f: f.image_selected,
            "select an image first",
        )
        self.enable(
            self.small_btn(
                ICONS["image"],
                "Change",
                "Replace picture file while keeping size and wrap",
                self._change_selected_picture,
            ),
            lambda f: f.image_selected,
            "select an image first",
        )
        self.enable(
            self.small_btn(
                ICONS["comment"],
                "Alt Text",
                "Edit alternative text for accessibility",
                lambda: self.app.open_format_object_inspector(),
            ),
            lambda f: f.image_selected,
            "select an image first",
        )
        self.enable(
            self.btn(
                ICONS["undo"],
                "Reset picture crop and rotation",
                self._reset_selected_picture,
            ),
            lambda f: f.image_selected,
            "select an image first",
        )

        self.group(panel, "Arrange")
        pos_btn: Any = None
        pos_btn = self.btn(
            ICONS["alignCenter"],
            "Position on page (9-grid)",
            lambda: self._open_position_menu(pos_btn),
            caret=True,
        )
        self.enable(pos_btn, lambda f: f.image_selected, "select an image first")
        wrap_btn: Any = None
        wrap_btn = self.btn(
            ICONS["wrapSquare"],
            "Wrap Text (7 wrap modes)",
            lambda: self._open_wrap_menu(wrap_btn),
            caret=True,
        )
        self.enable(wrap_btn, lambda f: f.image_selected, "select an image first")
        self.enable(
            self.btn(
                ICONS["wrapSquare"],
                "Wrap text around image (square)",
                lambda: self._set_image_wrap("square", "left"),
            ),
            lambda f: f.image_selected,
            "select an image first",
        )
        self.enable(
            self.btn(
                ICONS["wrapInline"],
                "Image in line with text (block)",
                lambda: self._set_image_wrap("block", "center"),
            ),
            lambda f: f.image_selected,
            "select an image first",
        )
        align_btn: Any = None
        align_btn = self.btn(
            ICONS["alignLeft"],
            "Align image to page or margin",
            lambda: self._open_align_menu(align_btn),
            caret=True,
        )
        self.enable(align_btn, lambda f: f.image_selected, "select an image first")
        rot_btn: Any = None
        rot_btn = self.btn(
            ICONS["redo"],
            "Rotate image",
            lambda: self._open_rotate_menu(rot_btn),
            caret=True,
        )
        self.enable(rot_btn, lambda f: f.image_selected, "select an image first")
        self.enable(
            self.btn(
                ICONS["outline"],
                "Selection Pane",
                lambda: self.app.open_selection_pane(),
            ),
            lambda f: f.image_selected,
            "select an image first",
        )

        self.group(panel, "Size")
        self.enable(
            self.btn(ICONS["crop"], "Crop", lambda: self.app.toggle_crop_mode()),
            lambda f: f.image_selected,
            "select an image first",
        )
        self._pic_w_spin, self._pic_h_spin, self._pic_rot_spin = self._build_inline_size_spins(
            panel, kind="image"
        )
        self.enable(
            self.btn(
                ICONS["ruler"],
                "Size & Position inspector",
                lambda: self.app.open_format_object_inspector(),
            ),
            lambda f: f.image_selected,
            "select an image first",
        )

    def _build_shape_tab(self: Any) -> None:
        panel = self.tabs_by_id["shape"].panel
        self.group(panel, "Shape Styles")

        def open_fill() -> None:
            self.shape_fill_popover(shape_fill_btn)

        shape_fill_btn = self.btn(
            ICONS["shapeFill"], "Shape fill", open_fill, caret=True
        )
        self.enable(shape_fill_btn, lambda f: f.shape_selected, "select a shape first")

        def open_outline() -> None:
            self.shape_outline_popover(shape_outline_btn)

        shape_outline_btn = self.btn(
            ICONS["outline"],
            "Shape outline (colour, width, dash)",
            open_outline,
            caret=True,
        )
        self.enable(
            shape_outline_btn, lambda f: f.shape_selected, "select a shape first"
        )
        self.enable(
            self.btn(
                ICONS["shapeTextBox"],
                "Add or edit text in shape",
                self._add_or_edit_shape_text,
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )

        self.group(panel, "Arrange")
        shp_pos_btn: Any = None
        shp_pos_btn = self.btn(
            ICONS["alignCenter"],
            "Position on page (9-grid)",
            lambda: self._open_position_menu(shp_pos_btn),
            caret=True,
        )
        self.enable(shp_pos_btn, lambda f: f.shape_selected, "select a shape first")
        shp_wrap_btn: Any = None
        shp_wrap_btn = self.btn(
            ICONS["wrapSquare"],
            "Wrap Text (7 wrap modes)",
            lambda: self._open_wrap_menu(shp_wrap_btn),
            caret=True,
        )
        self.enable(shp_wrap_btn, lambda f: f.shape_selected, "select a shape first")
        self.enable(
            self.btn(
                ICONS["wrapSquare"],
                "Wrap text around shape (square)",
                lambda: self._set_shape_wrap("square", "left"),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        self.enable(
            self.btn(
                ICONS["wrapInline"],
                "Shape in line with text (block)",
                lambda: self._set_shape_wrap("block", "center"),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        self.enable(
            self.btn(
                ICONS["behindText"],
                "Move shape behind text",
                lambda: self._set_shape_behind(True),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        self.enable(
            self.btn(
                ICONS["inFrontText"],
                "Move shape in front of text",
                lambda: self._set_shape_behind(False),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        self.enable(
            self.btn(
                ICONS["bringFront"],
                "Bring shape to front",
                lambda: self._reorder_shape(front=True),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        self.enable(
            self.btn(
                ICONS["sendBack"],
                "Send shape to back",
                lambda: self._reorder_shape(front=False),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        shp_align_btn: Any = None
        shp_align_btn = self.btn(
            ICONS["alignLeft"],
            "Align shape to page or margin",
            lambda: self._open_align_menu(shp_align_btn),
            caret=True,
        )
        self.enable(shp_align_btn, lambda f: f.shape_selected, "select a shape first")
        shp_rot_btn: Any = None
        shp_rot_btn = self.btn(
            ICONS["redo"],
            "Rotate shape",
            lambda: self._open_rotate_menu(shp_rot_btn),
            caret=True,
        )
        self.enable(shp_rot_btn, lambda f: f.shape_selected, "select a shape first")
        self.enable(
            self.btn(
                ICONS["group"],
                "Group shapes",
                self._group_selected_shapes,
            ),
            lambda f: f.multiple_shapes_selected,
            "Shift-click a second shape first",
        )
        self.enable(
            self.btn(
                ICONS["ungroup"],
                "Ungroup shape",
                self._ungroup_selected_shape,
            ),
            lambda f: f.group_selected,
            "select a group first",
        )
        self.enable(
            self.btn(
                ICONS["outline"],
                "Selection Pane",
                lambda: self.app.open_selection_pane(),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        conn_btn: Any = None
        conn_btn = self.txt_btn(
            "Connectors",
            "Connect shapes, fit drawing canvas, or link text boxes",
            lambda: self._open_connectors_menu(conn_btn),
            caret=True,
        )
        self.enable(conn_btn, lambda f: f.shape_selected, "select a shape first")

        self.group(panel, "Size")
        self._shp_w_spin, self._shp_h_spin, self._shp_rot_spin = self._build_inline_size_spins(
            panel, kind="shape"
        )
        self.enable(
            self.btn(
                ICONS["ruler"],
                "Format Shape & Size inspector",
                lambda: self.app.open_format_object_inspector(),
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )
        self.enable(
            self.btn(
                ICONS["trash"],
                "Delete shape",
                self._delete_selected_shape,
            ),
            lambda f: f.shape_selected,
            "select a shape first",
        )

    def _open_position_menu(self: Any, anchor: Any) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return

        def make_place(h_slot: str, v_slot: str, oid: str) -> Callable[[], None]:
            def run() -> None:
                self.app.place_object_at_grid_position(oid, h_slot, v_slot)
                self.focus_editor()

            return run

        entries: list[MenuItem] = []
        for v_slot, v_lbl in (("top", "Top"), ("middle", "Middle"), ("bottom", "Bottom")):
            for h_slot, h_lbl in (("left", "Left"), ("center", "Center"), ("right", "Right")):
                entries.append(
                    MenuItem(
                        label=f"{v_lbl} {h_lbl}",
                        on_click=make_place(h_slot, v_slot, obj_id),
                    )
                )
        self.open_pop(anchor, self.menu(entries))

    def _open_connectors_menu(self: Any, anchor: Any) -> None:
        primary = self._selected_obj_id()
        co = [i for i in getattr(self.app, "_co_selected", ()) if isinstance(i, str) and i]
        ids = list(dict.fromkeys(([primary] if primary else []) + co))
        two = "Select two shapes first"

        def make_connect(kind: str) -> Callable[[], None]:
            def run() -> None:
                self.app.connect_shapes(ids[0], ids[1], kind=kind)

            return run

        def make_fit() -> Callable[[], None]:
            def run() -> None:
                self.app.fit_drawing_canvas(ids[0], ids[1:])

            return run

        def make_expand() -> Callable[[], None]:
            def run() -> None:
                if primary is not None:
                    self.app.expand_drawing_canvas(primary)

            return run

        def make_link() -> Callable[[], None]:
            def run() -> None:
                self.app.link_text_boxes(ids[0], ids[1])

            return run

        def make_unlink() -> Callable[[], None]:
            def run() -> None:
                self.app.unlink_text_box(primary)

            return run

        entries = [
            MenuItem(
                label=label,
                enabled=len(ids) >= 2,
                tooltip=None if len(ids) >= 2 else two,
                on_click=make_connect(kind),
            )
            for kind, label in (
                ("straight", "Connect Shapes (Straight)"),
                ("elbow", "Connect Shapes (Elbow)"),
                ("curved", "Connect Shapes (Curved)"),
            )
        ]
        entries.append(
            MenuItem(
                label="Fit Drawing Canvas Around Selection",
                enabled=len(ids) >= 2,
                tooltip=None if len(ids) >= 2 else two,
                on_click=make_fit(),
            )
        )
        entries.append(
            MenuItem(
                label="Expand Drawing Canvas (+24px)",
                enabled=primary is not None,
                tooltip=None if primary is not None else "Select a shape first",
                on_click=make_expand(),
            )
        )
        entries.append(
            MenuItem(
                label="Link Selected Text Boxes",
                enabled=len(ids) >= 2,
                tooltip=None if len(ids) >= 2 else two,
                on_click=make_link(),
            )
        )
        entries.append(
            MenuItem(
                label="Break Text Box Link",
                enabled=primary is not None,
                tooltip=None if primary is not None else "Select a shape first",
                on_click=make_unlink(),
            )
        )
        self.open_pop(anchor, self.menu(entries))

    def _open_wrap_menu(self: Any, anchor: Any) -> None:
        from solidwriting.ui.object_position_overlays import WRAP_MODES

        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        current_mode, _fixed = self.app._current_wrap_mode_for(obj_id)

        def make_wrap(mode_id: str) -> Callable[[], None]:
            def run() -> None:
                self.app.set_object_wrap_mode(obj_id, mode_id)

            return run

        entries = [
            MenuItem(
                label=label,
                current=mode_id == current_mode,
                on_click=make_wrap(mode_id),
            )
            for mode_id, label, _icon in WRAP_MODES
        ]
        self.open_pop(anchor, self.menu(entries))

    def _open_align_menu(self: Any, anchor: Any) -> None:
        def make_align(edge: str) -> Callable[[], None]:
            def run() -> None:
                self.app.align_selected_object(edge)

            return run

        entries = [
            MenuItem(label=label, on_click=make_align(edge))
            for edge, label in (
                ("left", "Align Left"),
                ("center", "Align Center"),
                ("right", "Align Right"),
                ("top", "Align Top"),
                ("middle", "Align Middle"),
                ("bottom", "Align Bottom"),
            )
        ]
        self.open_pop(anchor, self.menu(entries))

    def _open_rotate_menu(self: Any, anchor: Any) -> None:
        def make_rotate(delta: float, absolute: bool) -> Callable[[], None]:
            def run() -> None:
                self.app.rotate_selected_object(delta, absolute=absolute)

            return run

        entries = [
            MenuItem(label=label, on_click=make_rotate(delta, absolute))
            for label, delta, absolute in (
                ("Rotate Right 90\u00b0", 90.0, False),
                ("Rotate Left 90\u00b0", -90.0, False),
                ("Reset Rotation (0\u00b0)", 0.0, True),
            )
        ]
        self.open_pop(anchor, self.menu(entries))

    def _reset_selected_picture(self: Any) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        self._dispatch(
            set_image_props(obj_id, ImagePropsPatch(crop=None, rotation=0.0))
        )

    def _build_inline_size_spins(
        self: Any, panel: Any, *, kind: str
    ) -> tuple[Any, Any, Any]:
        """Build inline numeric W / H / Rotation spinboxes in a contextual Size group."""
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QWidget

        prev = self.begin_col(spacing=2)
        spins: list[QDoubleSpinBox] = []
        for idx, (field, suffix, lo, hi) in enumerate(
            (
                ("W", " px", 8.0, 2400.0),
                ("H", " px", 8.0, 2400.0),
                ("Rot", "°", -360.0, 360.0),
            )
        ):
            if idx == 2:
                self.end_col(prev)
                prev = self.begin_col(spacing=2)
            row = QWidget(panel)
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(0, 0, 0, 0)
            rlay.setSpacing(3)
            lbl = QLabel(f"{field}:", row)
            lbl.setFixedWidth(24)
            spin = QDoubleSpinBox(row)
            spin.setObjectName(f"sw-ribbon-{kind}-{field.lower()}")
            spin.setRange(lo, hi)
            spin.setDecimals(0)
            spin.setSingleStep(5.0 if field != "Rot" else 15.0)
            spin.setSuffix(suffix)
            spin.setFixedWidth(74)
            spin.setFixedHeight(22)
            spin.setKeyboardTracking(False)
            spin.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            spin.valueChanged.connect(
                lambda val, f=field, k=kind: self._apply_inline_object_metric(k, f, float(val))
            )
            rlay.addWidget(lbl)
            rlay.addWidget(spin)
            col_lay = self.controls.layout()
            if col_lay is not None:
                col_lay.addWidget(row)
            spins.append(spin)
        self.end_col(prev)
        return spins[0], spins[1], spins[2]

    def _apply_inline_object_metric(self: Any, kind: str, field: str, value: float) -> None:
        if getattr(self, "_syncing_object_spins", False):
            return
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        if kind == "image":
            if field == "W":
                self._dispatch(set_image_props(obj_id, ImagePropsPatch(width_px=max(8.0, value))))
            elif field == "H":
                self._dispatch(set_image_props(obj_id, ImagePropsPatch(height_px=max(8.0, value))))
            elif field == "Rot":
                self._dispatch(set_image_props(obj_id, ImagePropsPatch(rotation=value % 360.0)))
        else:
            if field == "W":
                self._dispatch(set_shape_props(obj_id, ShapePropsPatch(width_px=max(8.0, value))))
            elif field == "H":
                self._dispatch(set_shape_props(obj_id, ShapePropsPatch(height_px=max(8.0, value))))
            elif field == "Rot":
                self._dispatch(set_shape_props(obj_id, ShapePropsPatch(rotation=value % 360.0)))

    def sync_object_size_controls(self: Any) -> None:
        """Keep inline W / H / Rotation spinboxes synchronized with the selected object."""
        from solidwriting.editor.commands import locate_image, locate_shape

        obj_id = self._selected_obj_id()
        doc = self.app.runtime.doc
        img_loc = locate_image(doc, obj_id) if obj_id else None
        shp_loc = locate_shape(doc, obj_id) if (obj_id and img_loc is None) else None
        blk: Any = (
            img_loc.image
            if img_loc is not None
            else (shp_loc.block if shp_loc is not None else None)
        )
        w = float(getattr(blk, "width_px", 120.0) or 120.0)
        h = float(getattr(blk, "height_px", 80.0) or 80.0)
        rot = float(getattr(blk, "rotation", 0.0) or 0.0)
        is_img = img_loc is not None
        is_shp = shp_loc is not None
        self._syncing_object_spins = True
        try:
            for pair, enabled in (
                (
                    (
                        getattr(self, "_pic_w_spin", None),
                        getattr(self, "_pic_h_spin", None),
                        getattr(self, "_pic_rot_spin", None),
                    ),
                    is_img,
                ),
                (
                    (
                        getattr(self, "_shp_w_spin", None),
                        getattr(self, "_shp_h_spin", None),
                        getattr(self, "_shp_rot_spin", None),
                    ),
                    is_shp,
                ),
            ):
                ws, hs, rs = pair
                if ws is not None and hs is not None and rs is not None:
                    ws.setEnabled(enabled)
                    hs.setEnabled(enabled)
                    rs.setEnabled(enabled)
                    if enabled:
                        ws.setValue(w)
                        hs.setValue(h)
                        rs.setValue(rot)
        finally:
            self._syncing_object_spins = False

    def _change_selected_picture(self: Any) -> None:
        from PySide6.QtWidgets import QFileDialog

        from solidwriting.editor.commands import locate_image
        from solidwriting.ui.image_registry import register_image

        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        img_loc = locate_image(self.app.runtime.doc, obj_id)
        if img_loc is None:
            return
        blk = img_loc.image
        path, _ = QFileDialog.getOpenFileName(
            self.app.window,
            "Change Picture",
            "",
            "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)",
        )
        if not path:
            return
        with open(path, "rb") as fh:
            data = fh.read()
        src = str(getattr(blk, "src", "") or "")
        if not src:
            return
        register_image(src, data)
        if hasattr(self.app, "view") and hasattr(self.app.view, "layer"):
            self.app.view.layer.repaint_all_live()
        self._flash("Picture replaced.")

    def _selected_obj_id(self: Any) -> str | None:
        obj = self.selected_object()
        if obj is None:
            return None
        return obj if isinstance(obj, str) else getattr(obj, "id", None)

    def _set_image_wrap(self: Any, wrap: str, align: str) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        setter = getattr(self.app, "set_object_wrap_mode", None)
        if callable(setter):
            setter(obj_id, "inline" if wrap == "block" else wrap)
            return
        self._dispatch(
            set_image_props(
                obj_id,
                ImagePropsPatch(wrap=cast(Any, wrap), align=cast(Any, align), anchor=None),
            )
        )

    def _set_shape_wrap(self: Any, wrap: str, align: str) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        setter = getattr(self.app, "set_object_wrap_mode", None)
        if callable(setter):
            setter(obj_id, "inline" if wrap == "block" else wrap)
            return
        self._dispatch(
            set_shape_props(
                obj_id,
                ShapePropsPatch(wrap=cast(Any, wrap), align=cast(Any, align), anchor=None),
            )
        )

    def _add_or_edit_shape_text(self: Any) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        enter = getattr(self.app, "enter_shape_text", None)
        if not callable(enter):
            enter = getattr(self.app, "_start_shape_text", None)
        if callable(enter):
            enter(obj_id)

    def _set_shape_behind(self: Any, behind: bool) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        self._dispatch(set_shape_layer(obj_id, behind))

    def _reorder_shape(self: Any, *, front: bool) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        self._dispatch(bring_shape_to_front(obj_id) if front else send_shape_to_back(obj_id))

    def _delete_selected_shape(self: Any) -> None:
        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        self._dispatch(remove_block_object(obj_id))

    def _group_selected_shapes(self: Any) -> None:
        from solidwriting.editor.commands import GroupMemberRect
        from solidwriting.model.ids import fresh_id
        from solidwriting.model.text import block_by_id

        primary = self._selected_obj_id()
        co = list(getattr(self.app, "_co_selected", ()))
        ids = [primary, *co] if primary else co
        unique = list(dict.fromkeys(i for i in ids if isinstance(i, str) and i))
        if len(unique) < 2:
            return
        doc = self.app.runtime.doc
        members: list[GroupMemberRect] = []
        for bid in unique:
            blk = block_by_id(doc, bid)
            anchor = getattr(blk, "anchor", None) if blk is not None else None
            x = float(getattr(anchor, "x_px", 0.0) or 0.0)
            y = float(getattr(anchor, "y_px", 0.0) or 0.0)
            members.append(GroupMemberRect(block_id=bid, x_px=x, y_px=y))
        gid = fresh_id()
        self._dispatch(group_shapes(members, gid))

    def _ungroup_selected_shape(self: Any) -> None:
        from solidwriting.model.text import block_by_id

        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        blk = block_by_id(self.app.runtime.doc, obj_id)
        anchor = getattr(blk, "anchor", None) if blk is not None else None
        x = float(getattr(anchor, "x_px", 0.0) or 0.0)
        y = float(getattr(anchor, "y_px", 0.0) or 0.0)
        self._dispatch(ungroup_shape(obj_id, x, y))

    def _open_shape_size_dialog(self: Any) -> None:
        from solidwriting.model.text import block_by_id
        from solidwriting.ui.input_dialog import InputDialogOptions, show_input_dialog

        obj_id = self._selected_obj_id()
        if obj_id is None:
            return
        block = block_by_id(self.app.runtime.doc, obj_id)
        w = round(float(getattr(block, "width_px", 120.0)), 1)
        h = round(float(getattr(block, "height_px", 80.0)), 1)

        def submit(raw: str) -> None:
            parts = [p.strip() for p in raw.lower().replace(",", "x").split("x") if p.strip()]
            if len(parts) != 2:
                self._flash("Enter size as width x height (e.g. 200 x 120).")
                return
            try:
                nw, nh = float(parts[0]), float(parts[1])
            except ValueError:
                self._flash("Enter numeric width and height values.")
                return
            if nw < 8 or nh < 8:
                self._flash("Minimum shape size is 8 x 8 px.")
                return
            self._dispatch(set_shape_props(obj_id, ShapePropsPatch(width_px=nw, height_px=nh)))

        show_input_dialog(
            InputDialogOptions(
                title="Shape size",
                label="Width x Height (px)",
                initial=f"{w:g} x {h:g}",
                ok_label="Apply",
                on_submit=submit,
                theme=self.app.theme_name,
            )
        )

    # Insert tab command handlers

    def _flash(self: Any, text: str) -> None:
        self.app.flash_status(text)

    def _insert_page_break(self: Any) -> None:
        command = insert_page_break()
        if command(self.app.runtime.state()) is None:
            self._flash(
                "Page break not inserted: place the caret in the main text "
                "(a page break cannot go inside a table cell)."
            )
            return
        self._dispatch(command)
        self.focus_editor()
        self._flash("Page break inserted: the next paragraph starts a new page.")

    def _insert_section_break(self: Any) -> None:
        command = insert_section_break()
        if command(self.app.runtime.state()) is None:
            self._flash(
                "Section break not inserted: place the caret in the main text "
                "(headers, footers and footnotes cannot start a section)."
            )
            return
        self._dispatch(command)
        self.focus_editor()
        self._flash("Section break inserted: a new section starts on the next page.")

    def _pick_and_insert_image(self: Any) -> None:
        if not self._prepare_insert():
            return
        try:
            path, _ = QFileDialog.getOpenFileName(
                self.app.window,
                "Insert image",
                "",
                "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)",
            )
        except Exception as exc:  # noqa: BLE001 - platform picker can fail
            self.app.flash_status(f"Could not open the image picker ({exc}).")
            return
        if not path:  # ``if (!file) return;``
            return
        try:
            source: Any = path
            if str(path).startswith("content://"):
                from solidwriting.ui.android_entry import stage_image_content_uri

                source = stage_image_content_uri(path)
            with open(source, "rb") as handle:
                payload = handle.read()
        except OSError as exc:
            message = f"Image not inserted: {path} could not be read ({exc})."
            report = getattr(self.app, "_report_save_error", None)
            if callable(report):
                report(message, exc, title="Could not insert image")
            else:
                self._flash(message)
            return
        media_id = media_id_for_bytes(payload)  # content address
        src = media_src(media_id)  # session image URL
        register_image(src, payload)  # register the bytes
        width = IMAGE_FALLBACK_WIDTH_PX
        height = IMAGE_FALLBACK_HEIGHT_PX
        image = QImage.fromData(payload)
        if not image.isNull():  # decode through Qt
            width = image.width()
            height = image.height()
        if width > IMAGE_MAX_WIDTH_PX:  # - ``const MAX_W = 480``
            height = int(math.floor(height * IMAGE_MAX_WIDTH_PX / width + 0.5))
            width = IMAGE_MAX_WIDTH_PX
        from solidwriting.editor.commands import table_at_selection

        if table_at_selection(self.app.runtime.state()) is not None:
            self._dispatch(insert_image_in_cell(src, width, height, media_id))
        else:
            self._dispatch(insert_image(src, width, height, media_id))
        self.focus_editor()
        self.app.flash_status("Picture inserted.")

    def _insert_toc(self: Any) -> None:
        command = insert_toc_cmd()
        if command(self.app.runtime.state()) is None:
            self._flash(
                "Table of contents not added: there is no heading to list yet. "
                "Give a paragraph the Heading 1 style first."
            )
            return
        self._dispatch(command)
        self.focus_editor()
        count = self._toc_entry_count()
        self._flash(
            f"Table of contents added: {count} heading{'' if count == 1 else 's'} "
            "listed. Ctrl+click an entry to jump to its heading."
        )

    def _recalculate_toc(self: Any) -> None:
        candidates = toc_entry_candidates(self.app.runtime.doc)
        if not candidates:
            self._flash(
                "No table of contents to update: use Insert > Table of contents "
                "(Ctrl+click an entry jumps to its heading)."
            )
            self.focus_editor()
            return
        edits = compute_toc_edits(self.app.runtime.doc, self.app.tree)
        if len(edits) > 0:
            self._dispatch(_recalculate_toc_cmd(edits))
            n = len(edits)
            self._flash(
                f"Table of contents updated: {n} page number"
                f"{'' if n == 1 else 's'} rewritten from the current layout."
            )
        else:
            self._flash(
                f"Table of contents already lists {len(candidates)} entry"
                f"{'' if len(candidates) == 1 else 's'} with no page number to rewrite."
            )
        # 's console.log is (a no-op here); 's focus
        # runs either way.
        self.focus_editor()

    def _toc_entries(self: Any) -> tuple[Paragraph, ...]:
        """The TOC's real entry paragraphs - the title paragraph excluded."""
        return tuple(
            b for b in toc_entry_blocks(self.app.runtime.doc) if b.style.toc_entry is not None
        )

    def _toc_entry_count(self: Any) -> int:
        """How many headings the freshly built TOC lists (:meth:`_toc_entries`)."""
        return len(self._toc_entries())

    def _insert_footnote(self: Any) -> None:
        self._dispatch(insert_footnote_cmd())
        self.focus_editor()

    def _insert_endnote(self: Any) -> None:
        self._dispatch(insert_endnote_cmd())
        self.focus_editor()

    def _insert_sdt(self: Any, kind: str, props: Mapping[str, Any]) -> None:
        if bool(getattr(self.app, "readonly", False)) or self.app.runtime.mode != "edit":
            self._flash("Editing is off. Switch to Edit mode to insert.")
            return
        if self.app.runtime.selection is None:
            ensure = getattr(self.app, "_ensure_paragraph_selection", None)
            if callable(ensure):
                ensure()
        command = insert_content_control(cast(Any, kind), dict(props))
        if command(self.app.runtime.state()) is None:
            self._flash(
                "Content control not inserted: place the caret in the text "
                "(or select the text it should wrap)."
            )
            return
        self._dispatch(command)
        self.focus_editor()
        self._flash(SDT_INSERT_FLASH.get(kind, "Content control inserted."))

    def _insert_rich_sdt(self: Any) -> None:
        obj = self.selected_object()
        if obj is not None:  # object selection never happens here
            command = wrap_image_in_content_control(obj, "richText", {"alias": "Text"})
            if command(self.app.runtime.state()) is None:
                self._flash(
                    "Content control not inserted: the selected image is gone or "
                    "is no longer wrappable."
                )
                return
            self._dispatch(command)
            self._flash(SDT_INSERT_FLASH["richText"] + " It wraps the selected image.")
            return
        self._insert_sdt("richText", {"alias": "Text"})

    def _insert_combobox_sdt(self: Any) -> None:
        from solidwriting.ui import ribbon_commands

        if bool(getattr(self.app, "readonly", False)) or self.app.runtime.mode != "edit":
            self._flash("Editing is off. Switch to Edit mode to insert.")
            return
        if self.app.runtime.selection is None:
            ensure = getattr(self.app, "_ensure_paragraph_selection", None)
            if callable(ensure):
                ensure()

        def submit(raw: str) -> None:
            items = [s.strip() for s in raw.split(",") if s.strip()]
            self._insert_sdt(
                "comboBox",
                {
                    "alias": "Combo Box",
                    "list_items": tuple(SdtListItem(display=s, value=s) for s in items),
                },
            )

        self._input_dlg = self._dialog(
            ribbon_commands.show_input_dialog(
                InputDialogOptions(
                    title="Combo box",
                    label="Preset choices (comma-separated)",
                    initial="Option A, Option B, Option C",
                    ok_label="Insert",
                    validate=lambda v: (
                        None
                        if any(s.strip() for s in v.split(","))
                        else "Enter at least one item."
                    ),
                    on_submit=submit,
                    theme=self.app.theme_name,
                )
            )
        )

    def _insert_dropdown_sdt(self: Any) -> None:

        from solidwriting.ui import ribbon_commands

        if bool(getattr(self.app, "readonly", False)) or self.app.runtime.mode != "edit":
            self._flash("Editing is off. Switch to Edit mode to insert.")
            return
        if self.app.runtime.selection is None:
            ensure = getattr(self.app, "_ensure_paragraph_selection", None)
            if callable(ensure):
                ensure()

        def submit(raw: str) -> None:
            items = [s.strip() for s in raw.split(",") if s.strip()]
            # List items mapped from the source items - the Python ``SdtProps``
            # field is snake_case and holds a tuple of ``SdtListItem``.
            self._insert_sdt(
                "dropDown",
                {
                    "alias": "Drop-Down List",
                    "list_items": tuple(SdtListItem(display=s, value=s) for s in items),
                },
            )

        self._input_dlg = self._dialog(
            ribbon_commands.show_input_dialog(
                InputDialogOptions(
                    title="Drop-down list",
                    label="List items (comma-separated)",
                    initial="Yes, No, N/A",
                    ok_label="Insert",
                    validate=lambda v: (
                        None
                        if any(s.strip() for s in v.split(","))
                        else "Enter at least one item."
                    ),
                    on_submit=submit,
                    theme=self.app.theme_name,
                )
            )
        )

    def _remove_sdt(self: Any) -> None:
        if bool(getattr(self.app, "readonly", False)) or self.app.runtime.mode != "edit":
            self._flash("Editing is off. Switch to Edit mode to remove controls.")
            return
        doc = self.app.runtime.doc
        selection = self.app.runtime.selection
        sdt_id = (
            sdt_at_position(doc, selection.focus)
            if selection is not None and selection.focus is not None
            else None
        )
        if sdt_id is None:
            self._flash(
                "No content control to remove: click inside one first "
                "(Remove keeps the control's content)."
            )
            return
        command = remove_content_control(sdt_id, False)
        if command(self.app.runtime.state()) is None:
            self._flash(
                "Content control not removed: its control is locked; open "
                "Properties & content to see the lock."
            )
            return
        self._dispatch(command)
        self._flash("Content control removed. Its content was kept.")
