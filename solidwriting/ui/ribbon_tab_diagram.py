# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contextual Diagram Design ribbon tab and Insert Diagram gallery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QToolButton, QWidget
from unified_libs.ooxml.diagrams import (
    DiagramLayoutKind,
    DiagramNode,
    DiagramSpec,
)

from solidwriting.editor.commands import (
    default_diagram_spec,
    fresh_block_id,
    insert_diagram_cmd,
    remove_block_object,
    update_diagram_cmd,
)
from solidwriting.model.document import ShapeBlock
from solidwriting.model.query import get_block_by_id
from solidwriting.ui.chart_data_dialog import (
    CHART_PALETTES,
    DIAGRAM_LAYOUTS,
    DiagramEditorDialog,
)
from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import MenuItem

__all__ = ["DiagramTabMixin"]


def _diagram_layout_thumb(layout: DiagramLayoutKind) -> QIcon:
    """Paint a 44x32 mini-diagram preview icon for the Diagram Layouts ribbon gallery."""
    pix = QPixmap(44, 32)
    pix.fill(QColor("#ffffff"))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor("#cbd5e1"), 1.0))
    p.drawRect(0, 0, 43, 31)
    fill = QColor("#156082")
    accent = QColor("#2b7a9b")
    p.setPen(QPen(QColor("#0f4c68"), 0.8))
    if layout == "list":
        for x, y in ((4, 5), (17, 5), (30, 5), (10, 17), (24, 17)):
            p.fillRect(x, y, 10, 9, fill)
    elif layout == "process":
        for x in (4, 17, 30):
            p.fillRect(x, 10, 10, 12, fill)
        p.setPen(QPen(QColor("#64748b"), 1.5))
        p.drawLine(14, 16, 17, 16)
        p.drawLine(27, 16, 30, 16)
    elif layout == "cycle":
        p.setBrush(fill)
        for cx, cy in ((22, 7), (32, 19), (12, 19)):
            p.drawEllipse(cx - 5, cy - 4, 10, 8)
    elif layout == "hierarchy":
        p.fillRect(16, 4, 12, 7, fill)
        p.fillRect(5, 19, 10, 7, accent)
        p.fillRect(17, 19, 10, 7, accent)
        p.fillRect(29, 19, 10, 7, accent)
        p.setPen(QPen(QColor("#64748b"), 1.0))
        p.drawLine(22, 11, 22, 19)
        p.drawLine(10, 15, 34, 15)
    elif layout == "pyramid":
        p.fillRect(16, 5, 12, 6, accent)
        p.fillRect(11, 13, 22, 6, fill)
        p.fillRect(6, 21, 32, 6, QColor("#0f4c68"))
    else:  # radial / matrix / venn
        p.setBrush(fill)
        p.drawEllipse(17, 11, 10, 10)
        p.setBrush(accent)
        for cx, cy in ((8, 8), (32, 8), (8, 22), (32, 22)):
            p.drawEllipse(cx - 3, cy - 3, 6, 6)
    p.end()
    return QIcon(pix)


class DiagramTabMixin:
    """Insert Diagram gallery and contextual Diagram Design ribbon tab."""

    def _selected_diagram_block(self: Any) -> ShapeBlock | None:
        selected_id = self.app.selected_object_id()
        if not selected_id:
            return None
        blk = get_block_by_id(self.app.runtime.doc, selected_id)
        if isinstance(blk, ShapeBlock) and blk.diagram is not None:
            return blk
        return None

    def _diagram_spec_of(self: Any, blk: ShapeBlock) -> DiagramSpec:
        from solidwriting.formats.docx._parser.charts import diagram_spec_for_block

        parsed = diagram_spec_for_block(blk)
        if parsed is not None:
            return parsed
        return default_diagram_spec("process")

    def _insert_diagram(self: Any, layout: DiagramLayoutKind) -> None:
        self.close_pop()
        if hasattr(self, "_prepare_insert") and not self._prepare_insert():
            return
        if self.app.runtime.state().selection is None:
            self.app.select_object(None)
            ensure = getattr(self.app, "_ensure_paragraph_selection", None)
            if callable(ensure):
                ensure()
            if self.app.runtime.selection is None:
                self._flash("Place the caret in the text first.")
                return
        bid = fresh_block_id()
        self._dispatch(insert_diagram_cmd(default_diagram_spec(layout), block_id=bid))
        select_fn = getattr(self.app, "select_object", None)
        if callable(select_fn):
            select_fn(bid)
        self.focus_editor()

    def _make_insert_sa_cb(self: Any, layout: DiagramLayoutKind) -> Callable[[], None]:
        def _cb() -> None:
            self._insert_diagram(layout)

        return _cb

    def _make_switch_layout_cb(self: Any, layout: DiagramLayoutKind) -> Callable[[], None]:
        def _cb() -> None:
            self._switch_diagram_layout(layout)

        return _cb

    def _make_sa_palette_cb(self: Any, palette: tuple[str, ...]) -> Callable[[], None]:
        def _cb() -> None:
            self._apply_diagram_palette(palette)

        return _cb

    def diagram_insert_popover(self: Any, anchor: QWidget) -> None:
        items = [
            MenuItem(
                label=label,
                on_click=self._make_insert_sa_cb(layout),
            )
            for layout, label in DIAGRAM_LAYOUTS
        ]
        self.open_pop(anchor, self.menu(items))

    def _open_diagram_text_pane(self: Any) -> None:
        blk = self._selected_diagram_block()
        if blk is None:
            return
        self.app.toggle_diagram_text_pane(blk.id)

    def _open_diagram_dialog(self: Any) -> None:
        blk = self._selected_diagram_block()
        if blk is None:
            return
        spec = self._diagram_spec_of(blk)
        dlg = DiagramEditorDialog(spec, self.app.window)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._dispatch(update_diagram_cmd(blk.id, dlg.result_spec()))

    def _add_diagram_item(self: Any) -> None:
        blk = self._selected_diagram_block()
        if blk is None:
            return
        spec = self._diagram_spec_of(blk)
        nxt = len(spec.nodes) + 1
        new_nodes = (*spec.nodes, DiagramNode(id=f"n{nxt}", text=f"Item {nxt}"))
        self._dispatch(update_diagram_cmd(blk.id, replace(spec, nodes=new_nodes)))

    def _demote_diagram_item(self: Any) -> None:
        """Demote the selected diagram node (or the last top-level node)."""
        pane = getattr(self.app, "_diagram_text_pane", None)
        if pane is not None and pane.isVisible() and hasattr(pane, "demote_selected"):
            pane.demote_selected()
            return
        blk = self._selected_diagram_block()
        if blk is None:
            return
        spec = self._diagram_spec_of(blk)
        if len(spec.nodes) < 2:
            return
        parent = spec.nodes[-2]
        child = spec.nodes[-1]
        updated_parent = replace(parent, children=(*parent.children, child))
        new_nodes = (*spec.nodes[:-2], updated_parent)
        self._dispatch(update_diagram_cmd(blk.id, replace(spec, nodes=new_nodes)))

    def _promote_diagram_item(self: Any) -> None:
        """Promote the selected child node (or the last nested child node) back to top-level."""
        pane = getattr(self.app, "_diagram_text_pane", None)
        if pane is not None and pane.isVisible() and hasattr(pane, "promote_selected"):
            pane.promote_selected()
            return
        blk = self._selected_diagram_block()
        if blk is None:
            return
        spec = self._diagram_spec_of(blk)
        nodes = list(spec.nodes)
        for idx in range(len(nodes) - 1, -1, -1):
            if nodes[idx].children:
                promoted = nodes[idx].children[-1]
                nodes[idx] = replace(nodes[idx], children=nodes[idx].children[:-1])
                nodes.insert(idx + 1, promoted)
                self._dispatch(update_diagram_cmd(blk.id, replace(spec, nodes=tuple(nodes))))
                return

    def _switch_diagram_layout(self: Any, layout: DiagramLayoutKind) -> None:
        blk = self._selected_diagram_block()
        if blk is None:
            return
        spec = self._diagram_spec_of(blk)
        self._dispatch(update_diagram_cmd(blk.id, replace(spec, layout=layout)))

    def _apply_diagram_palette(self: Any, palette: tuple[str, ...]) -> None:
        blk = self._selected_diagram_block()
        if blk is None:
            return
        spec = self._diagram_spec_of(blk)
        self._dispatch(update_diagram_cmd(blk.id, replace(spec, palette=palette)))

    def _remove_selected_diagram(self: Any) -> None:
        blk = self._selected_diagram_block()
        if blk is not None:
            self._dispatch(remove_block_object(blk.id))

    def build_diagram_tab(self: Any, panel: QWidget) -> None:
        ctl: Any = self
        ctl.group(panel, "Create Graphic")
        ctl.big_btn(
            ICONS["bullets"],
            "Text Pane",
            "Edit diagram items and hierarchy",
            self._open_diagram_text_pane,
        )
        ctl.big_btn(
            ICONS["plus"],
            "Add Shape",
            "Append an item to the selected diagram",
            self._add_diagram_item,
        )
        prev_col = ctl.begin_col(spacing=2)
        ctl.small_btn(
            ICONS["indentDecrease"],
            "Promote",
            "Promote nested diagram item one level up",
            self._promote_diagram_item,
        )
        ctl.small_btn(
            ICONS["indentIncrease"],
            "Demote",
            "Demote last diagram item under previous item",
            self._demote_diagram_item,
        )
        ctl.end_col(prev_col)

        ctl.group(panel, "Layouts")

        def open_layout_menu() -> None:
            blk = self._selected_diagram_block()
            cur = self._diagram_spec_of(blk).layout if blk is not None else None
            ctl.open_pop(
                layout_btn,
                ctl.menu(
                    [
                        MenuItem(
                            label=label,
                            current=(cur == lay),
                            on_click=self._make_switch_layout_cb(lay),
                        )
                        for lay, label in DIAGRAM_LAYOUTS
                    ]
                ),
            )

        layout_btn = ctl.big_btn(
            ICONS["diagram"],
            "Layout",
            "Switch diagram layout",
            open_layout_menu,
            caret=True,
        )

        # Visual Layouts thumbnail strip (6 mini-diagram QPainter cards)
        gallery = QWidget(panel)
        gallery.setObjectName("sw-diagram-layout-gallery")
        g_lay = QHBoxLayout(gallery)
        g_lay.setContentsMargins(2, 2, 2, 2)
        g_lay.setSpacing(4)
        for lay_kind, lay_label in DIAGRAM_LAYOUTS[:6]:
            tb = QToolButton(gallery)
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            tb.setIcon(_diagram_layout_thumb(lay_kind))
            tb.setIconSize(QSize(44, 32))
            tb.setFixedSize(50, 38)
            tb.setToolTip(f"{lay_label} layout")
            tb.setAccessibleName(f"{lay_label} layout")
            tb.clicked.connect(
                lambda _c=False, k=lay_kind: self._switch_diagram_layout(k)
            )
            g_lay.addWidget(tb)
        ctl._append(gallery)

        ctl.group(panel, "Style")

        def open_palette_menu() -> None:
            ctl.open_pop(
                pal_btn,
                ctl.menu(
                    [
                        MenuItem(
                            label=name,
                            on_click=self._make_sa_palette_cb(pal),
                        )
                        for name, pal in CHART_PALETTES
                    ]
                ),
            )

        pal_btn = ctl.big_btn(
            ICONS["shapeFill"],
            "Colors",
            "Apply diagram color palette",
            open_palette_menu,
            caret=True,
        )
        ctl.big_btn(
            ICONS["settings"],
            "Format Pane",
            "Open the Format Diagram side pane",
            lambda: ctl.app.open_format_object_pane(None, "diagram"),
        )
        ctl.txt_btn(
            "Reset",
            "Reset diagram palette to default",
            lambda: ctl.app.reset_diagram_graphic(None),
            style="",
            caret=False,
        )
        ctl.txt_btn(
            "Remove",
            "Remove selected diagram",
            self._remove_selected_diagram,
            style="",
            caret=False,
        )
