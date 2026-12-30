# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Floating Chart controls (Layout, Elements +, Styles & Colors, Filters) and popovers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Literal

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from unified_libs.ooxml.charts import ChartAxis, ChartSpec

from solidwriting.ui.chart_data_dialog import (
    CHART_PALETTES,
    apply_dialog_theme,
    chart_spec_from_table_grid,
    table_grid_from_chart_spec,
)
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import ThemeName, resolve_theme_name, scrollbar_stylesheet
from solidwriting.ui.ribbon_widgets import set_control_icon

__all__ = [
    "ChartElementsPopover",
    "ChartFiltersPopover",
    "ChartFloatingToolbar",
    "ChartInlineDataOverlay",
    "ChartLayoutPopover",
    "ChartStyleColorPopover",
    "ObjectDetailOverlay",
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
        from PySide6.QtGui import QGuiApplication

        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0))
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = pos.x()
            if x + self.width() > avail.right() - 4:
                x = anchor.mapToGlobal(QPoint(-self.width() - 6, 0)).x()
            x = max(avail.left() + 4, min(x, avail.right() - self.width() - 4))
            y = max(avail.top() + 4, min(pos.y(), avail.bottom() - self.height() - 4))
            pos = QPoint(x, y)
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
        is_pie = self._spec.kind in ("pie", "doughnut")
        updated_series = tuple(
            replace(
                s,
                fill_color=palette[i % len(palette)],
                stroke_color=palette[i % len(palette)],
                point_colors=(
                    tuple(
                        palette[j % len(palette)]
                        for j in range(max(len(s.values), len(palette)))
                    )
                    if is_pie
                    else s.point_colors
                ),
            )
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


def _chart_btn_icon(kind: str, ink_hex: str, accent_hex: str, bg_hex: str = "#ffffff") -> QIcon:
    """Render a crisp 20x20 vector icon for the 4 floating chart buttons."""
    pix = QPixmap(20, 20)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    ink = QColor(ink_hex)
    accent = QColor(accent_hex)
    if kind == "layout":
        # Text-wrap arch + horizontal text lines
        p.setPen(QPen(accent, 1.5))
        for y in (4, 8, 12, 16):
            p.drawLine(3, y, 17, y)
        p.setBrush(QColor(bg_hex))
        p.setPen(QPen(ink, 1.8))
        p.drawArc(QRectF(6, 7, 8, 8), 0, 180 * 16)
    elif kind == "elements":
        # Crisp '+' sign
        p.setPen(QPen(QColor("#16a34a"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(10, 4, 10, 16)
        p.drawLine(4, 10, 16, 10)
    elif kind == "styles":
        # Paintbrush icon
        p.setPen(QPen(ink, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(15.5, 4.5), QPointF(9.0, 11.0))
        path = QPainterPath()
        path.moveTo(9.0, 11.0)
        path.quadTo(6.0, 12.0, 4.5, 15.5)
        path.quadTo(8.5, 15.0, 10.0, 12.0)
        path.closeSubpath()
        p.setBrush(accent)
        p.setPen(QPen(accent, 1.1))
        p.drawPath(path)
    else:
        # Funnel filter icon
        path = QPainterPath()
        path.moveTo(3.5, 4.5)
        path.lineTo(16.5, 4.5)
        path.lineTo(11.5, 10.5)
        path.lineTo(11.5, 16.0)
        path.lineTo(8.5, 14.5)
        path.lineTo(8.5, 10.5)
        path.closeSubpath()
        p.setPen(
            QPen(
                ink,
                1.5,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        p.drawPath(path)
    p.end()
    return QIcon(pix)


class ChartFloatingToolbar(QFrame):
    """Vertical icon buttons beside a selected chart: Layout, Elements, Styles, Filters, Data."""

    def __init__(
        self,
        parent: QWidget,
        *,
        on_layout: Callable[[QWidget], None],
        on_elements: Callable[[QWidget], None],
        on_styles: Callable[[QWidget], None],
        on_filters: Callable[[QWidget], None],
        on_edit_data: Callable[[QWidget], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-chart-floating-toolbar")
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(4)

        self.layout_btn = self._make_btn("Layout Options", on_layout)
        self.elements_btn = self._make_btn("Chart Elements", on_elements)
        self.styles_btn = self._make_btn("Chart Styles & Colors", on_styles)
        self.filters_btn = self._make_btn("Chart Filters", on_filters)
        self.edit_data_btn: QToolButton | None = (
            self._make_btn("Edit Chart Data", on_edit_data)
            if on_edit_data is not None
            else None
        )
        self._all_btns: list[QToolButton] = [
            self.layout_btn,
            self.elements_btn,
            self.styles_btn,
            self.filters_btn,
        ]
        if self.edit_data_btn is not None:
            self.edit_data_btn.setObjectName("sw-chart-btn-edit-data")
            self._all_btns.append(self.edit_data_btn)
        for btn in self._all_btns:
            lay.addWidget(btn)
        self.apply_theme("light")
        self.adjustSize()
        self.hide()

    def _make_btn(
        self,
        tooltip: str,
        cb: Callable[[QWidget], None],
    ) -> QToolButton:
        btn = QToolButton(self)
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setIconSize(QSize(18, 18))
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        btn.setFixedSize(28, 28)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(lambda _c=False, b=btn: cb(b))
        return btn

    def apply_touch_metrics(self, mobile: bool) -> None:
        sz = 44 if mobile else 28
        ic = 20 if mobile else 18
        for btn in self._all_btns:
            btn.setFixedSize(sz, sz)
            btn.setIconSize(QSize(ic, ic))
        self.adjustSize()

    def apply_theme(self, theme: ThemeName | str) -> None:
        from solidwriting.ui.ui_tokens import tokens_for

        resolved = resolve_theme_name(theme)
        tok = tokens_for(resolved)
        self.setProperty("sw_theme", resolved)
        self.setStyleSheet(
            "QFrame#sw-chart-floating-toolbar { background: transparent; border: none; }"
            f"QToolButton {{ background-color: {tok.surface_card}; color: {tok.ink_primary};"
            f"  border: 1px solid {tok.border_strong}; border-radius: 4px; padding: 0px; }}"
            f"QToolButton:hover {{ background-color: {tok.surface_hover};"
            f"  border-color: {tok.accent_fill}; }}"
            f"QToolButton:pressed {{ background-color: {tok.accent_subtle};"
            f"  border-color: {tok.accent_fill}; }}"
        )
        self.layout_btn.setIcon(
            _chart_btn_icon("layout", tok.ink_primary, tok.accent_fill, tok.surface_card)
        )
        self.elements_btn.setIcon(
            _chart_btn_icon("elements", tok.ink_primary, tok.accent_fill, tok.surface_card)
        )
        self.styles_btn.setIcon(
            _chart_btn_icon("styles", tok.ink_primary, tok.accent_fill, tok.surface_card)
        )
        self.filters_btn.setIcon(
            _chart_btn_icon("filters", tok.ink_primary, tok.accent_fill, tok.surface_card)
        )
        if self.edit_data_btn is not None:
            set_control_icon(self.edit_data_btn, ICONS["table"], 16, ink=tok.ink_primary)


class ChartInlineDataOverlay(QFrame):
    """Compact live mini-spreadsheet anchored beneath a selected chart."""

    def __init__(
        self,
        parent: QWidget,
        *,
        on_update_chart: Callable[[str, ChartSpec], None],
        on_open_in_solidsheets: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-chart-inline-data")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.setMinimumSize(220, 152)
        self.resize(430, 180)
        self._block_id: str | None = None
        self._spec: ChartSpec | None = None
        self._syncing = False
        self._on_update_chart = on_update_chart
        self._on_open_in_solidsheets = on_open_in_solidsheets
        self._on_close = on_close
        self._theme: ThemeName = "light"

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(5)

        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self._title_lbl = QLabel("Chart Data", self)
        tf = self._title_lbl.font()
        tf.setBold(True)
        self._title_lbl.setFont(tf)
        hdr.addWidget(self._title_lbl, 1)

        self._action_btns: list[QPushButton] = []
        add_row_btn = QPushButton("+ Row", self)
        add_row_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_row_btn.setFixedHeight(24)
        add_row_btn.clicked.connect(self._add_row)
        hdr.addWidget(add_row_btn)
        self._action_btns.append(add_row_btn)

        add_col_btn = QPushButton("+ Series", self)
        add_col_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_col_btn.setFixedHeight(24)
        add_col_btn.clicked.connect(self._add_col)
        hdr.addWidget(add_col_btn)
        self._action_btns.append(add_col_btn)

        if on_open_in_solidsheets is not None:
            ss_btn = QPushButton("SolidSheets", self)
            ss_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            ss_btn.setFixedHeight(24)
            ss_btn.setToolTip("Edit chart data in SolidSheets")
            ss_btn.clicked.connect(self._open_in_sheets)
            hdr.addWidget(ss_btn)
            self._action_btns.append(ss_btn)

        close_btn = QToolButton(self)
        close_btn.setObjectName("sw-chart-data-close")
        close_btn.setFixedSize(26, 26)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        close_btn.setToolTip("Close inline chart data sheet")
        close_btn.setAccessibleName("Close inline chart data sheet")

        def _handle_close() -> None:
            self.hide()
            if self._on_close is not None:
                self._on_close()

        close_btn.clicked.connect(_handle_close)
        self._close_btn = close_btn
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        self._table = QTableWidget(self)
        self._table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self._table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table.verticalHeader().setDefaultSectionSize(24)
        self._table.itemChanged.connect(self._on_cell_changed)
        self._table.viewport().installEventFilter(self)
        install_touch_scroll(self._table, vertical=True, horizontal=True)
        root.addWidget(self._table, 1)

        self.apply_theme("light")
        self.hide()

    def is_editing(self) -> bool:
        """True while the user is actively editing a table cell."""
        return self._table.state() == QTableWidget.State.EditingState

    def apply_touch_metrics(self, mobile: bool) -> None:
        btn_h = 38 if mobile else 24
        for btn in self._action_btns:
            btn.setFixedHeight(btn_h)
        self._close_btn.setFixedSize(40 if mobile else 26, 40 if mobile else 26)
        self._table.verticalHeader().setDefaultSectionSize(36 if mobile else 24)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        event.accept()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if obj is self._table.viewport() and event.type() == QEvent.Type.Wheel:
            self._table.wheelEvent(event)  # type: ignore[arg-type]
            event.accept()
            return True
        return super().eventFilter(obj, event)

    def apply_theme(self, theme: ThemeName | str) -> None:
        from solidwriting.ui.ui_tokens import tokens_for

        self._theme = apply_dialog_theme(self, theme)
        tok = tokens_for(self._theme)
        sb_qss = scrollbar_stylesheet(self._theme)
        self._table.verticalScrollBar().setStyleSheet(sb_qss)
        self._table.horizontalScrollBar().setStyleSheet(sb_qss)
        self._close_btn.setStyleSheet(
            f"QToolButton {{ background: {tok.surface_subtle}; color: {tok.ink_primary}; "
            f"border: 1px solid {tok.border_subtle}; border-radius: 4px; padding: 0px; }}"
            f"QToolButton:hover {{ background: {tok.surface_hover}; "
            f"border-color: {tok.border_strong}; }}"
        )
        set_control_icon(self._close_btn, ICONS["close"], 14, ink=tok.ink_primary)

    def load_chart(self, block_id: str, spec: ChartSpec) -> None:
        self._syncing = True
        try:
            self._block_id = block_id
            self._spec = spec
            headers, rows = table_grid_from_chart_spec(spec)
            n_cols = max(2, len(headers))
            n_rows = max(2, len(rows) + 1)
            self._table.setColumnCount(n_cols)
            self._table.setRowCount(n_rows)
            self._table.setHorizontalHeaderLabels(
                [chr(ord("A") + i) for i in range(n_cols)]
            )
            for ci, h in enumerate(headers):
                self._table.setItem(0, ci, QTableWidgetItem("" if ci == 0 else h))
            for ri, row in enumerate(rows):
                for ci in range(n_cols):
                    val = row[ci] if ci < len(row) else ""
                    self._table.setItem(ri + 1, ci, QTableWidgetItem(val))
        finally:
            self._syncing = False

    def _add_row(self) -> None:
        self._syncing = True
        try:
            r = self._table.rowCount()
            self._table.insertRow(r)
            self._table.setItem(r, 0, QTableWidgetItem(f"Category {r}"))
            for c in range(1, self._table.columnCount()):
                self._table.setItem(r, c, QTableWidgetItem("1"))
        finally:
            self._syncing = False
        self._emit_live_update()

    def _add_col(self) -> None:
        self._syncing = True
        try:
            c = self._table.columnCount()
            self._table.insertColumn(c)
            self._table.setHorizontalHeaderItem(
                c, QTableWidgetItem(chr(ord("A") + min(25, c)))
            )
            self._table.setItem(0, c, QTableWidgetItem(f"Series {c}"))
            for r in range(1, self._table.rowCount()):
                self._table.setItem(r, c, QTableWidgetItem("1"))
        finally:
            self._syncing = False
        self._emit_live_update()

    def _open_in_sheets(self) -> None:
        if self._block_id and self._on_open_in_solidsheets is not None:
            self._on_open_in_solidsheets(self._block_id)

    def _on_cell_changed(self, _item: QTableWidgetItem) -> None:
        if not self._syncing:
            self._emit_live_update()

    def _emit_live_update(self) -> None:
        if self._block_id is None or self._spec is None:
            return
        n_cols = self._table.columnCount()
        n_rows = self._table.rowCount()
        headers = ["Category"]
        for c in range(1, n_cols):
            it = self._table.item(0, c)
            headers.append((it.text().strip() if it else "") or f"Series {c}")
        rows: list[list[str]] = []
        for r in range(1, n_rows):
            row: list[str] = []
            for c in range(n_cols):
                it = self._table.item(r, c)
                row.append(it.text().strip() if it else "")
            rows.append(row)
        has_grid = (
            self._spec.val_axis.show_gridlines
            if self._spec.val_axis is not None
            else True
        )
        updated = chart_spec_from_table_grid(
            self._spec,
            title=self._spec.title or "",
            kind=self._spec.kind,
            legend_pos=self._spec.legend_pos,
            show_data_labels=self._spec.show_data_labels,
            show_gridlines=has_grid,
            headers=headers,
            rows=rows,
            palette=None,
        )
        self._spec = updated
        self._on_update_chart(self._block_id, updated)


class ObjectDetailOverlay(QWidget):
    """Viewport overlay painting edit-only diagram placeholders and sub-element frames.

    Does not touch the canvas painting pipeline and never leaks placeholder text
    into PDF or DOCX exports.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("sw-object-detail-overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._placeholders: list[tuple[QRectF, str, str]] = []
        self._sub_rect: QRectF | None = None
        self._sub_dashed: bool = False
        self._sub_rotate: bool = False
        self._accent: str = "#1d4ed8"
        self.hide()

    def set_state(
        self,
        *,
        placeholders: list[tuple[QRectF, str, str]] | None = None,
        sub_rect: QRectF | None = None,
        sub_dashed: bool = False,
        sub_rotate: bool = False,
        accent: str = "#1d4ed8",
    ) -> None:
        self._placeholders = list(placeholders or ())
        self._sub_rect = sub_rect
        self._sub_dashed = sub_dashed
        self._sub_rotate = sub_rotate
        self._accent = accent
        if self._placeholders or self._sub_rect is not None:
            pw = self.parentWidget()
            if pw is not None:
                self.setGeometry(pw.rect())
            self.show()
            self.raise_()
            self.update()
        else:
            self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for rect, label, ink_hex in self._placeholders:
            if rect.width() < 18 or rect.height() < 12:
                continue
            font = QFont("Calibri")
            px = max(10, min(22, int(rect.height() * 0.28)))
            font.setPixelSize(px)
            p.setFont(font)
            p.setPen(QColor(ink_hex))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

        sub = self._sub_rect
        if sub is not None and sub.width() > 4 and sub.height() > 4:
            r = sub
            pen = QPen(
                QColor("#595959" if not self._sub_dashed else "#475569"),
                1.2,
                Qt.PenStyle.DashLine if self._sub_dashed else Qt.PenStyle.SolidLine,
            )
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)

            # 8 hollow white handles matching standard object sub-selection chrome.
            handle_r = 3.5
            pts = (
                QPointF(r.left(), r.top()),
                QPointF(r.center().x(), r.top()),
                QPointF(r.right(), r.top()),
                QPointF(r.right(), r.center().y()),
                QPointF(r.right(), r.bottom()),
                QPointF(r.center().x(), r.bottom()),
                QPointF(r.left(), r.bottom()),
                QPointF(r.left(), r.center().y()),
            )
            p.setPen(QPen(QColor("#4b5563"), 1.3))
            p.setBrush(QColor("#ffffff"))
            for pt in pts:
                p.drawEllipse(pt, handle_r, handle_r)
            if self._sub_rotate:
                top_mid = QPointF(r.center().x(), r.top())
                rot_pt = QPointF(r.center().x(), r.top() - 16.0)
                p.drawLine(top_mid, rot_pt)
                p.drawEllipse(rot_pt, 4.5, 4.5)
        p.end()
