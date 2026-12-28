# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contextual Diagram Design ribbon tab and Insert Diagram gallery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtWidgets import QDialog, QWidget
from unified_libs.ooxml.diagram import (
    DiagramLayoutKind,
    DiagramNode,
    DiagramSpec,
    parse_diagram_data_xml,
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
        if blk.diagram is not None and blk.diagram.data_xml:
            parsed = parse_diagram_data_xml(blk.diagram.data_xml)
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
            lambda: ctl.app.open_format_object_pane(None, "shape"),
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
