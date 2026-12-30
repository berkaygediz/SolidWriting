# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Live floating Diagram Text Pane (Type your text here) anchored beside a selected diagram."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from unified_libs.ooxml.diagrams import DiagramSpec

from solidwriting.ui.chart_data_dialog import (
    DIAGRAM_LAYOUTS,
    apply_dialog_theme,
    diagram_spec_from_outline,
    outline_from_diagram_spec,
)
from solidwriting.ui.i18n import tl
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import ThemeName, resolve_theme_name, scrollbar_stylesheet
from solidwriting.ui.ribbon_widgets import set_control_icon

__all__ = ["DiagramTextPaneOverlay", "DiagramToggleHandle"]

_LAYOUT_LABELS: dict[str, str] = dict(DIAGRAM_LAYOUTS)


class DiagramToggleHandle(QToolButton):
    """Crisp chevron handle pinned to a selected diagram's left edge."""

    def __init__(self, parent: QWidget, *, on_toggle: Callable[[], None]) -> None:
        super().__init__(parent)
        self.setObjectName("sw-diagram-toggle-handle")
        self.setFixedSize(22, 34)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.setToolTip(tl("Show / Hide Diagram Text Pane"))
        self.setAccessibleName(tl("Show / Hide Diagram Text Pane"))
        self._expanded = False
        self._theme: ThemeName = "light"
        self.setText("")
        self.clicked.connect(on_toggle)
        self.apply_theme("light")
        self.hide()

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.update()

    def apply_touch_metrics(self, mobile: bool) -> None:
        if mobile:
            self.setFixedSize(36, 44)
        else:
            self.setFixedSize(22, 34)

    def apply_theme(self, theme: ThemeName | str) -> None:
        from solidwriting.ui.ui_tokens import tokens_for

        resolved = resolve_theme_name(theme)
        self._theme = resolved
        tok = tokens_for(resolved)
        self.setStyleSheet(
            f"QToolButton {{ background-color: {tok.surface_card}; color: {tok.ink_primary};"
            f"  border: 1px solid {tok.border_strong}; border-radius: 5px; padding: 0px; }}"
            f"QToolButton:hover {{ background-color: {tok.surface_hover};"
            f"  border-color: {tok.accent_fill}; }}"
        )
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt API
        super().paintEvent(event)  # type: ignore[arg-type]
        from solidwriting.ui.ui_tokens import tokens_for

        tok = tokens_for(self._theme)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(tok.ink_primary), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        if self._expanded:
            p.drawLine(int(cx + 2), int(cy - 5), int(cx - 3), int(cy))
            p.drawLine(int(cx - 3), int(cy), int(cx + 2), int(cy + 5))
        else:
            p.drawLine(int(cx - 2), int(cy - 5), int(cx + 3), int(cy))
            p.drawLine(int(cx + 3), int(cy), int(cx - 2), int(cy + 5))
        p.end()


class _OutlineListWidget(QListWidget):
    """Bullet list supporting Tab (demote), Shift+Tab (promote), and Enter (add item)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_demote: Callable[[], None],
        on_promote: Callable[[], None],
        on_add_after: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self._on_demote = on_demote
        self._on_promote = on_promote
        self._on_add_after = on_add_after

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        key = event.key()
        mods = event.modifiers()
        if key == Qt.Key.Key_Tab:
            self._on_demote()
            event.accept()
            return
        if key == Qt.Key.Key_Backtab or (
            key == Qt.Key.Key_Tab and bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ):
            self._on_promote()
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            self.state() == QListWidget.State.EditingState
        ):
            self._on_add_after()
            event.accept()
            return
        super().keyPressEvent(event)


class DiagramTextPaneOverlay(QFrame):
    """Floating live outline pane ('Type your text here') synced to the selected diagram."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_update_diagram: Callable[[str, DiagramSpec], None] | None = None,
        on_select_node: Callable[[int], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-diagram-text-pane")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(165)
        self.setMaximumWidth(240)
        self.resize(210, 290)
        self.setMinimumHeight(230)
        self._block_id: str | None = None
        self._spec: DiagramSpec | None = None
        self._items: list[tuple[int, str]] = []
        self._syncing = False
        self._on_update_diagram = on_update_diagram
        self._on_select_node = on_select_node
        self._on_close = on_close
        self._theme: ThemeName = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel(tl("Type your text here"), self)
        tf = title.font()
        tf.setBold(True)
        title.setFont(tf)
        hdr.addWidget(title, 1)
        close_btn = QToolButton(self)
        close_btn.setObjectName("sw-diagram-pane-close")
        close_btn.setFixedSize(26, 26)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        close_btn.setToolTip(tl("Close diagram text pane"))
        close_btn.setAccessibleName(tl("Close diagram text pane"))

        def _handle_close() -> None:
            self.hide()
            if self._on_close is not None:
                self._on_close()

        close_btn.clicked.connect(_handle_close)
        self._close_btn = close_btn
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        self._list = _OutlineListWidget(
            self,
            on_demote=self.demote_selected,
            on_promote=self.promote_selected,
            on_add_after=self.add_shape_after,
        )
        self._list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.itemChanged.connect(self._on_item_edited)
        self._list.currentRowChanged.connect(self._on_row_selected)
        self._list.viewport().installEventFilter(self)
        install_touch_scroll(self._list, vertical=True, horizontal=False)
        root.addWidget(self._list, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self._action_btns: list[tuple[QToolButton, str]] = []
        for obj_name, icon_key, tip, cb in (
            ("sw-diagram-act-add", "plus", tl("Add shape after"), self.add_shape_after),
            (
                "sw-diagram-act-remove",
                "minus",
                tl("Remove selected shape"),
                self.remove_selected,
            ),
            (
                "sw-diagram-act-promote",
                "indentDecrease",
                tl("Promote (Shift+Tab)"),
                self.promote_selected,
            ),
            (
                "sw-diagram-act-demote",
                "indentIncrease",
                tl("Demote (Tab)"),
                self.demote_selected,
            ),
            ("sw-diagram-act-up", "chevronUp", tl("Move up"), self.move_up),
            ("sw-diagram-act-down", "chevronDown", tl("Move down"), self.move_down),
        ):
            b = QToolButton(self)
            b.setObjectName(obj_name)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
            b.setFixedSize(28, 28)
            b.setIconSize(QSize(14, 14))
            b.clicked.connect(cb)
            btn_row.addWidget(b)
            self._action_btns.append((b, icon_key))
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        self._layout_footer = QLabel("Diagram", self)
        root.addWidget(self._layout_footer)

        self.apply_theme("light")
        self.hide()

    def is_editing(self) -> bool:
        """True while the user has an inline item text editor open."""
        return self._list.state() == QListWidget.State.EditingState

    def apply_touch_metrics(self, mobile: bool) -> None:
        if mobile:
            self.setMinimumWidth(220)
            self.setMaximumWidth(16777215)
            self._close_btn.setFixedSize(40, 40)
            for b, _ik in self._action_btns:
                b.setFixedSize(40, 40)
                b.setIconSize(QSize(18, 18))
        else:
            self.setMinimumWidth(185)
            self.setMaximumWidth(260)
            self._close_btn.setFixedSize(26, 26)
            for b, _ik in self._action_btns:
                b.setFixedSize(28, 28)
                b.setIconSize(QSize(14, 14))

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        event.accept()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if obj is self._list.viewport() and event.type() == QEvent.Type.Wheel:
            self._list.wheelEvent(event)  # type: ignore[arg-type]
            event.accept()
            return True
        return super().eventFilter(obj, event)

    def apply_theme(self, theme: ThemeName | str) -> None:
        from solidwriting.ui.ui_tokens import tokens_for

        self._theme = resolve_theme_name(theme)
        apply_dialog_theme(self, self._theme)
        tok = tokens_for(self._theme)
        sb_qss = scrollbar_stylesheet(self._theme)
        self._list.verticalScrollBar().setStyleSheet(sb_qss)
        self._list.horizontalScrollBar().setStyleSheet(sb_qss)
        btn_qss = (
            f"QToolButton {{ background: {tok.surface_subtle}; color: {tok.ink_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 0px; }}"
            f"QToolButton:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.border_strong}; }}"
        )
        self._close_btn.setStyleSheet(btn_qss)
        set_control_icon(self._close_btn, ICONS["close"], 14, ink=tok.ink_primary)
        for b, ik in self._action_btns:
            b.setStyleSheet(btn_qss)
            if ik in ICONS:
                set_control_icon(b, ICONS[ik], 14, ink=tok.ink_primary)

    def load_diagram(self, block_id: str, spec: DiagramSpec) -> None:
        """Load `spec` into the live outline pane."""
        self._block_id = block_id
        self._spec = spec
        self._items = outline_from_diagram_spec(spec) or [(0, "Item 1")]
        self._layout_footer.setText(_LAYOUT_LABELS.get(spec.layout, spec.layout.title()))
        self._rebuild_list(select_row=0)

    def _placeholder_text(self) -> str:
        translated = tl("[Text]")
        return translated if translated else "[Text]"

    def select_node(self, index: int) -> None:
        if 0 <= index < self._list.count() and self._list.currentRow() != index:
            self._syncing = True
            try:
                self._list.setCurrentRow(index)
            finally:
                self._syncing = False

    def _on_row_selected(self, row: int) -> None:
        if not self._syncing and row >= 0 and self._on_select_node is not None:
            self._on_select_node(row)

    def _rebuild_list(self, *, select_row: int = 0) -> None:
        self._syncing = True
        placeholder = self._placeholder_text()
        try:
            self._list.clear()
            for depth, text in self._items:
                prefix = ("  " * depth) + "\u2022 "
                display = text if text.strip() else placeholder
                item = QListWidgetItem(f"{prefix}{display}")
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                self._list.addItem(item)
            if self._items:
                row = max(0, min(select_row, len(self._items) - 1))
                self._list.setCurrentRow(row)
        finally:
            self._syncing = False

    def _emit_live_update(self) -> None:
        if self._block_id is None or self._spec is None or self._on_update_diagram is None:
            return
        updated = diagram_spec_from_outline(
            self._spec.layout,
            self._items,
            palette=self._spec.palette,
        )
        self._spec = updated
        self._on_update_diagram(self._block_id, updated)

    def _on_item_edited(self, item: QListWidgetItem) -> None:
        if self._syncing:
            return
        row = self._list.row(item)
        if not (0 <= row < len(self._items)):
            return
        depth, _old = self._items[row]
        placeholder = self._placeholder_text()
        raw_clean = item.text().lstrip(" \t\u2022").strip()
        cleaned = "" if raw_clean in ("", placeholder, "[Text]", "[Metin]") else raw_clean
        self._items[row] = (depth, cleaned)
        self._syncing = True
        try:
            item.setText(("  " * depth) + "\u2022 " + (cleaned or placeholder))
        finally:
            self._syncing = False
        self._emit_live_update()

    def add_shape_after(self) -> None:
        row = self._list.currentRow()
        if row < 0:
            row = len(self._items) - 1
        depth = self._items[row][0] if 0 <= row < len(self._items) else 0
        ins = row + 1
        self._items.insert(ins, (depth, f"Item {len(self._items) + 1}"))
        self._rebuild_list(select_row=ins)
        self._emit_live_update()

    def remove_selected(self) -> None:
        if len(self._items) <= 1:
            return
        row = self._list.currentRow()
        if 0 <= row < len(self._items):
            self._items.pop(row)
            self._rebuild_list(select_row=max(0, row - 1))
            self._emit_live_update()

    def promote_selected(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._items):
            depth, txt = self._items[row]
            if depth > 0:
                self._items[row] = (depth - 1, txt)
                self._rebuild_list(select_row=row)
                self._emit_live_update()

    def demote_selected(self) -> None:
        row = self._list.currentRow()
        if 0 < row < len(self._items):
            depth, txt = self._items[row]
            if depth < 2:
                self._items[row] = (depth + 1, txt)
                self._rebuild_list(select_row=row)
                self._emit_live_update()

    def move_up(self) -> None:
        row = self._list.currentRow()
        if row > 0:
            self._items[row - 1], self._items[row] = self._items[row], self._items[row - 1]
            self._rebuild_list(select_row=row - 1)
            self._emit_live_update()

    def move_down(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._items) - 1:
            self._items[row + 1], self._items[row] = self._items[row], self._items[row + 1]
            self._rebuild_list(select_row=row + 1)
            self._emit_live_update()
