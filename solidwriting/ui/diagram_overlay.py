# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Live floating Diagram Text Pane (Type your text here) anchored beside a selected diagram."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from unified_libs.ooxml.diagram import DiagramSpec

from solidwriting.ui.chart_data_dialog import (
    DIAGRAM_LAYOUTS,
    apply_dialog_theme,
    outline_from_diagram_spec,
    diagram_spec_from_outline,
)
from solidwriting.ui.native_theme import ThemeName, resolve_theme_name

__all__ = ["DiagramTextPaneOverlay"]

_LAYOUT_LABELS: dict[str, str] = dict(DIAGRAM_LAYOUTS)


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
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-diagram-text-pane")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFixedWidth(250)
        self.setMinimumHeight(260)
        self._block_id: str | None = None
        self._spec: DiagramSpec | None = None
        self._items: list[tuple[int, str]] = []
        self._syncing = False
        self._on_update_diagram = on_update_diagram
        self._theme: ThemeName = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Type your text here", self)
        tf = title.font()
        tf.setBold(True)
        title.setFont(tf)
        hdr.addWidget(title, 1)
        close_btn = QPushButton("x", self)
        close_btn.setFixedSize(22, 22)
        close_btn.setAccessibleName("Close diagram text pane")
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        self._list = _OutlineListWidget(
            self,
            on_demote=self.demote_selected,
            on_promote=self.promote_selected,
            on_add_after=self.add_shape_after,
        )
        self._list.itemChanged.connect(self._on_item_edited)
        root.addWidget(self._list, 1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        for lbl, tip, cb in (
            ("+", "Add shape after", self.add_shape_after),
            ("-", "Remove selected shape", self.remove_selected),
            ("<", "Promote (Shift+Tab)", self.promote_selected),
            (">", "Demote (Tab)", self.demote_selected),
            ("Up", "Move up", self.move_up),
            ("Dn", "Move down", self.move_down),
        ):
            b = QPushButton(lbl, self)
            b.setToolTip(tip)
            b.setFixedHeight(24)
            b.clicked.connect(cb)
            btn_row.addWidget(b)
        root.addLayout(btn_row)

        self._layout_footer = QLabel("Diagram", self)
        root.addWidget(self._layout_footer)

        self.apply_theme("light")
        self.hide()

    def apply_theme(self, theme: ThemeName | str) -> None:
        self._theme = resolve_theme_name(theme)
        apply_dialog_theme(self, self._theme)

    def load_diagram(self, block_id: str, spec: DiagramSpec) -> None:
        """Load `spec` into the live outline pane."""
        self._block_id = block_id
        self._spec = spec
        self._items = outline_from_diagram_spec(spec) or [(0, "Item 1")]
        self._layout_footer.setText(_LAYOUT_LABELS.get(spec.layout, spec.layout.title()))
        self._rebuild_list(select_row=0)

    def _rebuild_list(self, *, select_row: int = 0) -> None:
        self._syncing = True
        try:
            self._list.clear()
            for depth, text in self._items:
                prefix = ("  " * depth) + "\u2022 "
                item = QListWidgetItem(f"{prefix}{text}")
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
        cleaned = item.text().lstrip(" \t\u2022").strip() or f"Item {row + 1}"
        self._items[row] = (depth, cleaned)
        self._syncing = True
        try:
            item.setText(("  " * depth) + "\u2022 " + cleaned)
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
