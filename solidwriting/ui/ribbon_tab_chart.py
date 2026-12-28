# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contextual Chart Design ribbon tab and Insert Chart gallery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtWidgets import QDialog, QWidget
from unified_libs.ooxml.chart_writer import parse_chartex_xml
from unified_libs.ooxml.charts import (
    ChartAxis,
    ChartKind,
    ChartSpec,
    LegendPosition,
    parse_chart_xml,
)

from solidwriting.editor.commands import (
    default_chart_spec,
    fresh_block_id,
    insert_chart_cmd,
    remove_block_object,
    update_chart_cmd,
)
from solidwriting.model.document import ShapeBlock
from solidwriting.model.query import get_block_by_id
from solidwriting.ui.chart_data_dialog import (
    CHART_KINDS,
    CHART_PALETTES,
    ChartDataDialog,
)
from solidwriting.ui.icons import ICONS
from solidwriting.ui.ribbon_widgets import MenuItem

__all__ = ["ChartTabMixin"]


class ChartTabMixin:
    """Insert Chart gallery and contextual Chart Design ribbon tab."""

    def _selected_chart_block(self: Any) -> ShapeBlock | None:
        selected_id = self.app.selected_object_id()
        if not selected_id:
            return None
        blk = get_block_by_id(self.app.runtime.doc, selected_id)
        if isinstance(blk, ShapeBlock) and blk.chart is not None:
            return blk
        return None

    def _chart_spec_of(self: Any, blk: ShapeBlock) -> ChartSpec | None:
        if blk.chart is None:
            return None
        spec = parse_chart_xml(blk.chart.chart_xml)
        if spec is None:
            spec = parse_chartex_xml(blk.chart.chart_xml)
        return spec

    def _insert_chart(self: Any, kind: ChartKind) -> None:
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
        self._dispatch(insert_chart_cmd(default_chart_spec(kind), block_id=bid))
        select_fn = getattr(self.app, "select_object", None)
        if callable(select_fn):
            select_fn(bid)
        self.focus_editor()

    def _make_insert_chart_cb(self: Any, kind: ChartKind) -> Callable[[], None]:
        def _cb() -> None:
            self._insert_chart(kind)

        return _cb

    def _make_change_type_cb(self: Any, kind: ChartKind) -> Callable[[], None]:
        def _cb() -> None:
            self._change_chart_type(kind)

        return _cb

    def _make_palette_cb(self: Any, palette: tuple[str, ...]) -> Callable[[], None]:
        def _cb() -> None:
            self._apply_chart_palette(palette)

        return _cb

    def chart_insert_popover(self: Any, anchor: QWidget) -> None:
        items = [
            MenuItem(
                label=label,
                on_click=self._make_insert_chart_cb(kind),
            )
            for kind, label in CHART_KINDS
        ]
        self.open_pop(anchor, self.menu(items))

    def _change_chart_type(self: Any, kind: ChartKind) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        self._dispatch(update_chart_cmd(blk.id, replace(spec, kind=kind)))

    def _toggle_chart_title(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        new_title = None if spec.title else "Chart Title"
        self._dispatch(update_chart_cmd(blk.id, replace(spec, title=new_title)))

    def _cycle_chart_legend(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        order: tuple[LegendPosition, ...] = ("b", "r", "t", "l", "none")
        idx = order.index(spec.legend_pos) if spec.legend_pos in order else 0
        nxt = order[(idx + 1) % len(order)]
        self._dispatch(update_chart_cmd(blk.id, replace(spec, legend_pos=nxt)))

    def _toggle_chart_data_labels(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        self._dispatch(
            update_chart_cmd(blk.id, replace(spec, show_data_labels=not spec.show_data_labels))
        )

    def _toggle_chart_gridlines(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        cur = spec.val_axis.show_gridlines if spec.val_axis is not None else True
        val_axis = (
            replace(spec.val_axis, show_gridlines=not cur)
            if spec.val_axis is not None
            else ChartAxis(kind="val", position="l", show_gridlines=not cur)
        )
        self._dispatch(update_chart_cmd(blk.id, replace(spec, val_axis=val_axis)))

    def _apply_chart_palette(self: Any, palette: tuple[str, ...]) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        updated = tuple(
            replace(
                s,
                fill_color=palette[i % len(palette)],
                stroke_color=palette[i % len(palette)],
            )
            for i, s in enumerate(spec.series)
        )
        self._dispatch(update_chart_cmd(blk.id, replace(spec, series=updated)))

    def _open_chart_data_dialog(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        dlg = ChartDataDialog(
            spec,
            self.app.window,
            on_open_in_solidsheets=self._open_chart_in_solidsheets,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._dispatch(update_chart_cmd(blk.id, dlg.result_spec()))

    def _open_chart_in_solidsheets(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None or blk.chart is None:
            return
        from solidwriting.integrations.meshranium.client import (
            send_edit_embedded_chart,
        )

        xlsx = blk.chart.xlsx_bytes
        if not xlsx:
            spec = self._chart_spec_of(blk)
            if spec is not None:
                from unified_libs.ooxml.chart_writer import build_embedded_chart_xlsx

                xlsx = build_embedded_chart_xlsx(spec)
        if not xlsx:
            self._flash("No workbook data available for this chart.")
            return
        try:
            resp = send_edit_embedded_chart(
                block_id=blk.id,
                xlsx_bytes=xlsx,
                title=blk.alt_text or "Chart Data",
            )
            if resp.status == "ok":
                self._flash("Opened chart data in SolidSheets.")
                return
            self._flash(
                resp.message or "SolidSheets could not open the chart; using built-in editor."
            )
        except OSError:
            self._flash("SolidSheets is not running; opening built-in Chart Data Editor.")
        self._open_chart_data_dialog()

    def _remove_selected_chart(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is not None:
            self._dispatch(remove_block_object(blk.id))

    def build_chart_tab(self: Any, panel: QWidget) -> None:
        ctl: Any = self
        ctl.group(panel, "Data")
        ctl.big_btn(
            ICONS["table"],
            "Edit Data",
            "Edit chart categories, series, and values",
            self._open_chart_data_dialog,
        )
        ctl.big_btn(
            ICONS["externalLink"],
            "SolidSheets",
            "Open embedded chart workbook live in SolidSheets",
            self._open_chart_in_solidsheets,
        )

        ctl.group(panel, "Type")

        def open_type_menu() -> None:
            blk = self._selected_chart_block()
            spec = self._chart_spec_of(blk) if blk is not None else None
            cur = spec.kind if spec is not None else None
            ctl.open_pop(
                type_btn,
                ctl.menu(
                    [
                        MenuItem(
                            label=label,
                            current=(cur == kind),
                            on_click=self._make_change_type_cb(kind),
                        )
                        for kind, label in CHART_KINDS
                    ]
                ),
            )

        type_btn = ctl.big_btn(
            ICONS["chart"],
            "Type",
            "Switch chart type",
            open_type_menu,
            caret=True,
        )

        ctl.group(panel, "Chart Elements")
        prev = ctl.begin_col()
        ctl.small_btn(
            ICONS["textEffects"],
            "Title",
            "Toggle chart title",
            self._toggle_chart_title,
        )
        ctl.small_btn(
            ICONS["bullets"],
            "Legend",
            "Cycle legend position",
            self._cycle_chart_legend,
        )
        ctl.end_col(prev)
        prev = ctl.begin_col()
        ctl.small_btn(
            ICONS["numbering"],
            "Data Labels",
            "Toggle series data labels",
            self._toggle_chart_data_labels,
        )
        ctl.small_btn(
            ICONS["grid"],
            "Gridlines",
            "Toggle value-axis gridlines",
            self._toggle_chart_gridlines,
        )
        ctl.end_col(prev)

        ctl.group(panel, "Style")

        def open_palette_menu() -> None:
            ctl.open_pop(
                pal_btn,
                ctl.menu(
                    [
                        MenuItem(
                            label=name,
                            on_click=self._make_palette_cb(pal),
                        )
                        for name, pal in CHART_PALETTES
                    ]
                ),
            )

        pal_btn = ctl.big_btn(
            ICONS["shapeFill"],
            "Colors",
            "Apply chart color palette",
            open_palette_menu,
            caret=True,
        )
        ctl.big_btn(
            ICONS["settings"],
            "Format Pane",
            "Open the Format Chart side pane",
            lambda: ctl.app.open_format_object_pane(None, "chart_area"),
        )
        ctl.txt_btn(
            "Remove",
            "Remove selected chart",
            self._remove_selected_chart,
            style="",
            caret=False,
        )
