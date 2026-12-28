# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Contextual Chart Design ribbon tab and Insert Chart gallery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QToolButton, QWidget
from unified_libs.ooxml.charts import (
    ChartAxis,
    ChartKind,
    ChartSeries,
    ChartSpec,
    LegendPosition,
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


def _chart_style_thumb(preset_idx: int) -> QIcon:
    """Paint a 46x34 mini-chart preview icon for the Chart Styles ribbon gallery."""
    pix = QPixmap(46, 34)
    pix.fill(QColor("#ffffff"))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor("#cbd5e1"), 1.0))
    p.drawRect(0, 0, 45, 33)
    if preset_idx in (0, 1, 3):
        p.setPen(QPen(QColor("#e2e8f0"), 1.0))
        for y in (9, 16, 23):
            p.drawLine(4, y, 42, y)
    bars = (
        (7, 13, "#156082"),
        (13, 19, "#e97132"),
        (19, 10, "#196b24"),
        (27, 16, "#156082"),
        (33, 12, "#e97132"),
    )
    for x, h, col in bars:
        p.fillRect(x, 26 - h, 5, h, QColor(col))
        if preset_idx in (1, 3):
            p.fillRect(x + 1, 26 - h - 3, 3, 2, QColor("#334155"))
    if preset_idx == 0:
        # Bottom legend bar
        p.fillRect(12, 29, 6, 2, QColor("#156082"))
        p.fillRect(20, 29, 6, 2, QColor("#e97132"))
        p.fillRect(28, 29, 6, 2, QColor("#196b24"))
    elif preset_idx == 1:
        # Top legend bar
        p.fillRect(12, 3, 6, 2, QColor("#156082"))
        p.fillRect(20, 3, 6, 2, QColor("#e97132"))
    elif preset_idx == 3:
        # Right legend dots
        p.fillRect(40, 8, 3, 3, QColor("#156082"))
        p.fillRect(40, 13, 3, 3, QColor("#e97132"))
        p.fillRect(40, 18, 3, 3, QColor("#196b24"))
    p.end()
    return QIcon(pix)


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
        from solidwriting.formats.docx._parser.charts import chart_spec_for_payload

        return chart_spec_for_payload(blk.chart)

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
        opener = getattr(self.app, "open_chart_inline_data_editor", None)
        if callable(opener):
            opener(blk.id)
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

    def _switch_chart_row_col(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None or not spec.series:
            return
        old_cats = list(spec.categories)
        n_cats = max(len(old_cats), max((len(s.values) for s in spec.series), default=0))
        if n_cats == 0:
            return
        while len(old_cats) < n_cats:
            old_cats.append(f"Category {len(old_cats) + 1}")
        new_cats = tuple(s.name or f"Series {i + 1}" for i, s in enumerate(spec.series))
        new_series = tuple(
            ChartSeries(
                name=old_cats[ci],
                values=tuple(
                    s.values[ci] if ci < len(s.values) else None for s in spec.series
                ),
                fill_color=(
                    spec.series[ci % len(spec.series)].fill_color
                    if spec.series
                    else None
                ),
                stroke_color=(
                    spec.series[ci % len(spec.series)].stroke_color
                    if spec.series
                    else None
                ),
            )
            for ci in range(n_cats)
        )
        self._dispatch(
            update_chart_cmd(blk.id, replace(spec, categories=new_cats, series=new_series))
        )

    def _apply_chart_style_preset(
        self: Any,
        show_labels: bool,
        show_grid: bool,
        legend_pos: LegendPosition,
    ) -> None:
        blk = self._selected_chart_block()
        if blk is None:
            return
        spec = self._chart_spec_of(blk)
        if spec is None:
            return
        val_ax = replace(
            spec.val_axis or ChartAxis(kind="val", position="l"),
            show_gridlines=show_grid,
        )
        self._dispatch(
            update_chart_cmd(
                blk.id,
                replace(
                    spec,
                    show_data_labels=show_labels,
                    legend_pos=legend_pos,
                    val_axis=val_ax,
                ),
            )
        )

    def _open_chart_in_solidsheets(self: Any) -> None:
        blk = self._selected_chart_block()
        if blk is None or blk.chart is None:
            return
        opener = getattr(self._app, "open_chart_in_solidsheets", None)
        if callable(opener):
            opener(blk.id)
            return
        from solidwriting.integrations.meshranium.client import (
            send_edit_embedded_chart_or_launch,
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
        resp = send_edit_embedded_chart_or_launch(
            block_id=blk.id,
            xlsx_bytes=xlsx,
            title=blk.alt_text or "Chart Data",
        )
        if resp is not None and resp.status == "ok":
            self._flash("Opened chart data in SolidSheets.")
            return
        self._flash("SolidSheets unavailable; opening inline Chart Data sheet.")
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
            "Edit chart categories, series, and values inline",
            self._open_chart_data_dialog,
        )
        ctl.big_btn(
            ICONS["externalLink"],
            "SolidSheets",
            "Open embedded chart workbook live in SolidSheets",
            self._open_chart_in_solidsheets,
        )
        ctl.small_btn(
            ICONS["columns"],
            "Switch Row/Col",
            "Swap chart categories and series",
            self._switch_chart_row_col,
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

        # Visual Chart Styles thumbnail strip (4 mini-chart QPainter cards)
        gallery = QWidget(panel)
        gallery.setObjectName("sw-chart-style-gallery")
        g_lay = QHBoxLayout(gallery)
        g_lay.setContentsMargins(2, 2, 2, 2)
        g_lay.setSpacing(4)
        presets: tuple[tuple[str, bool, bool, LegendPosition], ...] = (
            ("Classic (Bottom Legend)", False, True, "b"),
            ("Data Labels (Top Legend)", True, True, "t"),
            ("Clean Minimal (No Grid)", False, False, "b"),
            ("Executive (Right Legend + Labels)", True, True, "r"),
        )
        for p_idx, (tip, sl, sg, lp) in enumerate(presets):
            tb = QToolButton(gallery)
            tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            tb.setIcon(_chart_style_thumb(p_idx))
            tb.setIconSize(QSize(46, 34))
            tb.setFixedSize(52, 40)
            tb.setToolTip(tip)
            tb.setAccessibleName(tip)
            tb.clicked.connect(
                lambda _c=False, a=sl, b=sg, c=lp: self._apply_chart_style_preset(a, b, c)
            )
            g_lay.addWidget(tb)
        ctl._append(gallery)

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
