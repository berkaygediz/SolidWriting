# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Floating Chart controls (Layout, Elements +, Styles & Colors, Filters) and popovers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Literal

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from unified_libs.ooxml.charts import ChartAxis, ChartSpec

from solidwriting.ui.chart_data_dialog import CHART_PALETTES, apply_dialog_theme
from solidwriting.ui.native_theme import ThemeName, resolve_theme_name

__all__ = [
    "ChartElementsPopover",
    "ChartFiltersPopover",
    "ChartFloatingToolbar",
    "ChartLayoutPopover",
    "ChartStyleColorPopover",
]

WrapAction = Literal["block", "square", "front", "behind"]


class _OverlayPopover(QFrame):
    """Base themed popup anchored next to a floating chart button."""

    def __init__(self, theme: ThemeName, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("sw-chart-popover")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._theme = resolve_theme_name(theme)
        apply_dialog_theme(self, self._theme)

    def show_beside(self, anchor: QWidget) -> None:
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0))
        self.move(pos)
        self.show()
        self.raise_()


class ChartLayoutPopover(_OverlayPopover):
    """Layout Options popover: In Line with Text + With Text Wrapping buttons."""

    def __init__(
        self,
        theme: ThemeName,
        *,
        on_wrap: Callable[[WrapAction], None],
        on_more: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(theme, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        hdr = QLabel("Layout Options", self)
        hf = hdr.font()
        hf.setBold(True)
        hdr.setFont(hf)
        lay.addWidget(hdr)

        lay.addWidget(QLabel("In Line with Text", self))
        inline_btn = QPushButton("In Line with Text", self)

        def _click_inline() -> None:
            on_wrap("block")
            self.close()

        inline_btn.clicked.connect(_click_inline)
        lay.addWidget(inline_btn)

        lay.addWidget(QLabel("With Text Wrapping", self))
        grid = QGridLayout()
        grid.setSpacing(4)
        wrap_modes: tuple[tuple[str, WrapAction], ...] = (
            ("Square", "square"),
            ("In Front", "front"),
            ("Behind Text", "behind"),
        )
        for idx, (label, mode) in enumerate(wrap_modes):
            btn = QPushButton(label, self)

            def _click_wrap(_checked: bool = False, m: WrapAction = mode) -> None:
                on_wrap(m)
                self.close()

            btn.clicked.connect(_click_wrap)
            grid.addWidget(btn, 0, idx)
        lay.addLayout(grid)

        if on_more is not None:
            more_btn = QPushButton("See more...", self)

            def _click_more() -> None:
                self.close()
                on_more()

            more_btn.clicked.connect(_click_more)
            lay.addWidget(more_btn)


class ChartElementsPopover(_OverlayPopover):
    """Chart Elements (+) popover with live checkboxes for every chart element."""

    def __init__(
        self,
        spec: ChartSpec,
        theme: ThemeName,
        *,
        on_change: Callable[[ChartSpec], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(theme, parent)
        self._spec = spec
        self._on_change = on_change
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(5)

        hdr = QLabel("Chart Elements", self)
        hf = hdr.font()
        hf.setBold(True)
        hdr.setFont(hf)
        lay.addWidget(hdr)

        has_grid = spec.val_axis.show_gridlines if spec.val_axis is not None else True
        has_axes = (
            spec.cat_axis.has_line if spec.cat_axis is not None else True
        ) or (spec.val_axis.has_line if spec.val_axis is not None else True)
        has_axis_titles = bool(
            (spec.cat_axis and spec.cat_axis.title)
            or (spec.val_axis and spec.val_axis.title)
        )

        self._chk_axes = QCheckBox("Axes", self)
        self._chk_axes.setChecked(has_axes)
        self._chk_axis_titles = QCheckBox("Axis Titles", self)
        self._chk_axis_titles.setChecked(has_axis_titles)
        self._chk_title = QCheckBox("Chart Title", self)
        self._chk_title.setChecked(bool(spec.title))
        self._chk_labels = QCheckBox("Data Labels", self)
        self._chk_labels.setChecked(spec.show_data_labels)
        self._chk_grid = QCheckBox("Gridlines", self)
        self._chk_grid.setChecked(has_grid)
        self._chk_legend = QCheckBox("Legend", self)
        self._chk_legend.setChecked(spec.legend_pos != "none")

        for chk in (
            self._chk_axes,
            self._chk_axis_titles,
            self._chk_title,
            self._chk_labels,
            self._chk_grid,
            self._chk_legend,
        ):
            chk.toggled.connect(self._emit_update)
            lay.addWidget(chk)

    def _emit_update(self) -> None:
        spec = self._spec
        cat_ax = spec.cat_axis or ChartAxis(kind="cat", position="b")
        val_ax = spec.val_axis or ChartAxis(kind="val", position="l", show_gridlines=True)
        cat_ax = replace(
            cat_ax,
            has_line=self._chk_axes.isChecked(),
            title=(cat_ax.title or "Category") if self._chk_axis_titles.isChecked() else None,
        )
        val_ax = replace(
            val_ax,
            has_line=self._chk_axes.isChecked(),
            show_gridlines=self._chk_grid.isChecked(),
            title=(val_ax.title or "Value") if self._chk_axis_titles.isChecked() else None,
        )
        updated = replace(
            spec,
            title=(spec.title or "Chart Title") if self._chk_title.isChecked() else None,
            show_data_labels=self._chk_labels.isChecked(),
            legend_pos=("b" if spec.legend_pos == "none" else spec.legend_pos)
            if self._chk_legend.isChecked()
            else "none",
            cat_axis=cat_ax,
            val_axis=val_ax,
        )
        self._spec = updated
        self._on_change(updated)


class ChartStyleColorPopover(_OverlayPopover):
    """Chart Styles & Colors (Brush) popover with Style and Color tabs."""

    def __init__(
        self,
        spec: ChartSpec,
        theme: ThemeName,
        *,
        on_change: Callable[[ChartSpec], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(theme, parent)
        self._spec = spec
        self._on_change = on_change
        self.setMinimumWidth(260)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)

        tabs = QTabWidget(self)
        lay.addWidget(tabs)

        # Style presets tab
        style_w = QWidget(tabs)
        s_lay = QVBoxLayout(style_w)
        s_lay.setSpacing(6)
        presets: tuple[tuple[str, bool, bool, Literal["b", "t", "r", "l", "none"]], ...] = (
            ("Classic (Bottom Legend)", False, True, "b"),
            ("Data Labels (Top Legend)", True, True, "t"),
            ("Clean Minimal (No Grid)", False, False, "b"),
            ("Executive (Right Legend + Labels)", True, True, "r"),
            ("Compact (No Legend)", True, False, "none"),
        )
        for label, show_lbl, show_grid, leg_pos in presets:
            btn = QPushButton(label, style_w)
            btn.clicked.connect(
                lambda _c=False, sl=show_lbl, sg=show_grid, lp=leg_pos: self._apply_style(
                    sl, sg, lp
                )
            )
            s_lay.addWidget(btn)
        s_lay.addStretch(1)
        tabs.addTab(style_w, "Style")

        # Color palettes tab
        col_w = QWidget(tabs)
        c_lay = QVBoxLayout(col_w)
        c_lay.setSpacing(6)
        for name, pal in CHART_PALETTES:
            btn = QPushButton(name, col_w)
            btn.clicked.connect(
                lambda _c=False, p=pal: self._apply_palette(p)
            )
            c_lay.addWidget(btn)
        c_lay.addStretch(1)
        tabs.addTab(col_w, "Color")

    def _apply_style(
        self,
        show_labels: bool,
        show_grid: bool,
        legend_pos: Literal["b", "t", "r", "l", "none"],
    ) -> None:
        val_ax = replace(
            self._spec.val_axis or ChartAxis(kind="val", position="l"),
            show_gridlines=show_grid,
        )
        updated = replace(
            self._spec,
            show_data_labels=show_labels,
            legend_pos=legend_pos,
            val_axis=val_ax,
        )
        self._spec = updated
        self._on_change(updated)

    def _apply_palette(self, palette: tuple[str, ...]) -> None:
        updated_series = tuple(
            replace(s, fill_color=palette[i % len(palette)])
            for i, s in enumerate(self._spec.series)
        )
        updated = replace(self._spec, series=updated_series)
        self._spec = updated
        self._on_change(updated)


class ChartFiltersPopover(_OverlayPopover):
    """Chart Filters (Funnel) popover allowing series/category filtering + Select Data."""

    def __init__(
        self,
        spec: ChartSpec,
        theme: ThemeName,
        *,
        on_apply: Callable[[ChartSpec], None],
        on_select_data: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(theme, parent)
        self._spec = spec
        self._on_apply = on_apply
        self.setMinimumWidth(240)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        hdr = QLabel("Chart Filters", self)
        hf = hdr.font()
        hf.setBold(True)
        hdr.setFont(hf)
        lay.addWidget(hdr)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(220)
        inner = QWidget(scroll)
        i_lay = QVBoxLayout(inner)
        i_lay.setSpacing(4)

        i_lay.addWidget(QLabel("Series", inner))
        self._series_checks: list[QCheckBox] = []
        for idx, s in enumerate(spec.series):
            chk = QCheckBox(s.name or f"Series {idx + 1}", inner)
            chk.setChecked(True)
            self._series_checks.append(chk)
            i_lay.addWidget(chk)

        i_lay.addWidget(QLabel("Categories", inner))
        self._cat_checks: list[QCheckBox] = []
        cats = self._spec.categories
        for idx, cat in enumerate(cats):
            chk = QCheckBox(str(cat) or f"Category {idx + 1}", inner)
            chk.setChecked(True)
            self._cat_checks.append(chk)
            i_lay.addWidget(chk)

        i_lay.addStretch(1)
        scroll.setWidget(inner)
        lay.addWidget(scroll)

        foot = QHBoxLayout()
        apply_btn = QPushButton("Apply", self)
        apply_btn.clicked.connect(self._apply_filter)
        foot.addWidget(apply_btn)
        foot.addStretch(1)
        if on_select_data is not None:
            sel_btn = QPushButton("Select Data...", self)

            def _click_select_data() -> None:
                self.close()
                on_select_data()

            sel_btn.clicked.connect(_click_select_data)
            foot.addWidget(sel_btn)
        lay.addLayout(foot)

    def _apply_filter(self) -> None:
        kept_series_idx = [i for i, c in enumerate(self._series_checks) if c.isChecked()]
        if not kept_series_idx:
            return
        kept_cat_idx = [i for i, c in enumerate(self._cat_checks) if c.isChecked()]
        orig_cats = self._spec.categories
        new_cats = (
            tuple(orig_cats[ci] for ci in kept_cat_idx if ci < len(orig_cats))
            if kept_cat_idx and orig_cats
            else orig_cats
        )
        new_series = []
        for si in kept_series_idx:
            s = self._spec.series[si]
            if kept_cat_idx and self._spec.categories:
                vals = tuple(s.values[ci] for ci in kept_cat_idx if ci < len(s.values))
                new_series.append(replace(s, values=vals))
            else:
                new_series.append(s)
        updated = replace(self._spec, categories=new_cats, series=tuple(new_series))
        self._on_apply(updated)
        self.close()


class ChartFloatingToolbar(QFrame):
    """4 vertical floating buttons beside a selected chart: Layout, Elements +, Styles, Filters."""

    def __init__(
        self,
        parent: QWidget,
        *,
        on_layout: Callable[[QWidget], None],
        on_elements: Callable[[QWidget], None],
        on_styles: Callable[[QWidget], None],
        on_filters: Callable[[QWidget], None],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-chart-floating-toolbar")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(4)

        self.layout_btn = self._make_btn("Layout", "Layout Options", on_layout)
        self.elements_btn = self._make_btn("+", "Chart Elements", on_elements)
        self.styles_btn = self._make_btn("Style", "Chart Styles & Colors", on_styles)
        self.filters_btn = self._make_btn("Filter", "Chart Filters", on_filters)
        for btn in (self.layout_btn, self.elements_btn, self.styles_btn, self.filters_btn):
            lay.addWidget(btn)
        self.adjustSize()
        self.hide()

    def _make_btn(
        self,
        text: str,
        tooltip: str,
        cb: Callable[[QWidget], None],
    ) -> QToolButton:
        btn = QToolButton(self)
        btn.setText(text)
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
        btn.setFixedSize(34, 28)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(lambda _c=False, b=btn: cb(b))
        return btn

    def apply_theme(self, theme: ThemeName | str) -> None:
        apply_dialog_theme(self, theme)
