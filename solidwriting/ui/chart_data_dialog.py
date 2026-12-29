# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Lightweight built-in Chart Data Editor and Diagram Text Pane dialogs."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Literal, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from unified_libs.ooxml.charts import (
    DEFAULT_CHART_PALETTE,
    ChartAxis,
    ChartKind,
    ChartSeries,
    ChartSpec,
    LegendPosition,
)
from unified_libs.ooxml.diagrams import (
    DEFAULT_DIAGRAM_PALETTE,
    DiagramLayoutKind,
    DiagramNode,
    DiagramSpec,
)

from solidwriting.ui.mobile_sheet import infer_theme_name
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    pin_text_ink_deep,
    resolve_theme_name,
    scrollbar_stylesheet,
)
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "CHART_KINDS",
    "CHART_PALETTES",
    "DIAGRAM_LAYOUTS",
    "ChartDataDialog",
    "DiagramEditorDialog",
    "apply_dialog_theme",
    "chart_spec_from_table_grid",
    "outline_from_diagram_spec",
    "diagram_spec_from_outline",
    "table_grid_from_chart_spec",
]


def apply_dialog_theme(widget: QWidget, theme: ThemeName | str) -> ThemeName:
    """Apply active SolidWriting theme palette and QSS to a dialog or pane."""
    from solidwriting.ui.toggle_switch import checkbox_indicator_qss

    resolved = resolve_theme_name(theme)
    tok = tokens_for(resolved)
    widget.setPalette(build_palette(resolved))
    widget.setProperty("sw_theme", resolved)
    widget.setStyleSheet(
        f"QDialog, QFrame {{ background-color: {tok.surface_window}; color: {tok.ink_primary}; }}"
        f"QLabel, QCheckBox, QRadioButton {{ color: {tok.ink_primary}; background: transparent; }}"
        f"QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled {{ color: {tok.ink_muted}; }}"
        + checkbox_indicator_qss(resolved, size=14, radius=3)
        + f"QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 7px;"
        f"  border: 1.5px solid {tok.border_strong}; background-color: {tok.surface_card}; }}"
        f"QRadioButton::indicator:checked {{ background-color: {tok.accent_fill};"
        f"  border: 3px solid {tok.surface_card}; outline: 1px solid {tok.accent_fill}; }}"
        f"QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit,"
        f" QListWidget, QTableWidget, QTreeWidget {{"
        f"  background-color: {tok.surface_card}; color: {tok.ink_primary};"
        f"  border: 1px solid {tok.border_strong}; border-radius: 4px; padding: 3px 6px;"
        f"  selection-background-color: {tok.accent_subtle}; selection-color: {tok.ink_primary};"
        f"}}"
        f"QComboBox QAbstractItemView {{"
        f"  background-color: {tok.surface_card}; color: {tok.ink_primary};"
        f"  border: 1px solid {tok.border_strong};"
        f"  selection-background-color: {tok.accent_subtle}; selection-color: {tok.ink_primary};"
        f"}}"
        f"QTabWidget::pane {{ border: 1px solid {tok.border_subtle};"
        f"  background-color: {tok.surface_window}; }}"
        f"QTabBar::tab {{ background-color: {tok.surface_subtle}; color: {tok.ink_muted};"
        f"  border: 1px solid {tok.border_subtle}; padding: 5px 10px; border-top-left-radius: 4px;"
        f"  border-top-right-radius: 4px; }}"
        f"QTabBar::tab:selected {{ background-color: {tok.surface_card}; color: {tok.ink_primary};"
        f"  border-bottom-color: {tok.accent_fill}; font-weight: 600; }}"
        f"QHeaderView::section, QTableCornerButton::section {{"
        f"  background-color: {tok.surface_subtle}; color: {tok.ink_primary};"
        f"  border: 1px solid {tok.border_subtle}; padding: 4px 6px; font-weight: 600;"
        f"}}"
        f"QPushButton, QToolButton {{"
        f"  background-color: {tok.surface_subtle}; color: {tok.ink_primary};"
        f"  border: 1px solid {tok.border_strong}; border-radius: 4px; padding: 4px 10px;"
        f"}}"
        f"QPushButton:hover, QToolButton:hover {{ background-color: {tok.surface_hover}; }}"
        f"QPushButton:pressed, QPushButton:checked, QToolButton:checked {{"
        f"  background-color: {tok.accent_subtle}; color: {tok.ink_primary};"
        f"  border-color: {tok.accent_fill};"
        f"}}"
        + scrollbar_stylesheet(resolved)
    )
    pin_text_ink_deep(widget, theme=resolved)
    return resolved

CHART_KINDS: tuple[tuple[ChartKind, str], ...] = (
    ("col", "Column"),
    ("bar", "Bar"),
    ("line", "Line"),
    ("area", "Area"),
    ("pie", "Pie"),
    ("doughnut", "Doughnut"),
    ("scatter", "Scatter"),
    ("radar", "Radar"),
)

DIAGRAM_LAYOUTS: tuple[tuple[DiagramLayoutKind, str], ...] = (
    ("list", "List"),
    ("process", "Process"),
    ("cycle", "Cycle"),
    ("hierarchy", "Hierarchy"),
    ("pyramid", "Pyramid"),
    ("radial", "Radial"),
    ("matrix", "Matrix"),
    ("venn", "Venn"),
)

CHART_PALETTES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Classic Blue", DEFAULT_CHART_PALETTE),
    (
        "Forest & Amber",
        ("#2b7a4b", "#d97706", "#0284c7", "#dc2626", "#7c3aed", "#475569"),
    ),
    (
        "Oceanic",
        ("#0f4c81", "#1d8a99", "#48bfe3", "#5e60ce", "#7400b8", "#64748b"),
    ),
    (
        "Warm Earth",
        ("#b45309", "#d97706", "#65a30d", "#0d9488", "#9f1239", "#78716c"),
    ),
    (
        "Monochrome Slate",
        ("#1e293b", "#334155", "#475569", "#64748b", "#94a3b8", "#cbd5e1"),
    ),
)

_LEGEND_OPTIONS: tuple[tuple[LegendPosition, str], ...] = (
    ("b", "Bottom"),
    ("t", "Top"),
    ("r", "Right"),
    ("l", "Left"),
    ("none", "None"),
)


def _parse_float(raw: str) -> float | None:
    text = raw.strip().replace(",", ".")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def table_grid_from_chart_spec(spec: ChartSpec) -> tuple[list[str], list[list[str]]]:
    """Convert a :class:`ChartSpec` into editable column headers and row cells."""
    series = spec.series or (ChartSeries(name="Series 1", values=(1.0, 2.0, 3.0)),)
    headers = ["Category"] + [s.name or f"Series {i + 1}" for i, s in enumerate(series)]
    n_rows = max(len(spec.categories), max((len(s.values) for s in series), default=0), 1)
    rows: list[list[str]] = []
    for r in range(n_rows):
        cat = spec.categories[r] if r < len(spec.categories) else f"Item {r + 1}"
        row = [cat]
        for s in series:
            val = s.values[r] if r < len(s.values) else None
            if val is None:
                row.append("")
            elif abs(val - round(val)) < 1e-9:
                row.append(str(int(round(val))))
            else:
                row.append(f"{val:g}")
        rows.append(row)
    return headers, rows


def chart_spec_from_table_grid(
    base: ChartSpec,
    *,
    title: str,
    kind: ChartKind,
    legend_pos: LegendPosition,
    show_data_labels: bool,
    show_gridlines: bool,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    palette: tuple[str, ...] | None = None,
) -> ChartSpec:
    """Build an updated :class:`ChartSpec` from an edited data grid."""
    active_palette = palette or DEFAULT_CHART_PALETTE
    series_names = [
        (h.strip() or f"Series {i + 1}") for i, h in enumerate(headers[1:])
    ]
    if not series_names:
        series_names = ["Series 1"]
    cats: list[str] = []
    cols: list[list[float | None]] = [[] for _ in series_names]
    for r_idx, row in enumerate(rows):
        cat_text = row[0].strip() if row else ""
        vals = [
            _parse_float(row[c + 1]) if (c + 1) < len(row) else None
            for c in range(len(series_names))
        ]
        if not cat_text and all(v is None for v in vals):
            continue
        cats.append(cat_text or f"Item {r_idx + 1}")
        for c, v in enumerate(vals):
            cols[c].append(v)
    if not cats:
        cats = ["Item 1"]
        cols = [[0.0] for _ in series_names]

    new_series: list[ChartSeries] = []
    for si, name in enumerate(series_names):
        prev = base.series[si] if si < len(base.series) else None
        col_hex = (
            active_palette[si % len(active_palette)]
            if palette is not None
            else (
                (prev.fill_color if prev else None)
                or (prev.stroke_color if prev else None)
                or active_palette[si % len(active_palette)]
            )
        )
        x_vals: tuple[float | None, ...] = ()
        if kind == "scatter":
            if prev is not None and len(prev.x_values) == len(cols[si]):
                x_vals = prev.x_values
            else:
                x_vals = tuple(float(i + 1) for i in range(len(cols[si])))
        new_series.append(
            ChartSeries(
                name=name,
                values=tuple(cols[si]),
                x_values=x_vals,
                fill_color=col_hex,
                stroke_color=col_hex,
                point_colors=(
                    prev.point_colors
                    if (prev is not None and palette is None)
                    else ()
                ),
            )
        )
    val_axis = (
        replace(base.val_axis, show_gridlines=show_gridlines)
        if base.val_axis is not None
        else ChartAxis(kind="val", position="l", show_gridlines=show_gridlines)
    )
    return replace(
        base,
        kind=kind,
        title=title.strip() or None,
        categories=tuple(cats),
        series=tuple(new_series),
        legend_pos=legend_pos,
        val_axis=val_axis,
        show_data_labels=show_data_labels,
    )


def outline_from_diagram_spec(spec: DiagramSpec) -> list[tuple[int, str]]:
    """Flatten a :class:`DiagramSpec` tree into ``(level, text)`` outline items."""
    out: list[tuple[int, str]] = []

    def _walk(nodes: Sequence[DiagramNode], level: int) -> None:
        for node in nodes:
            out.append((level, node.text))
            if node.children:
                _walk(node.children, level + 1)

    _walk(spec.nodes, 0)
    return out


def diagram_spec_from_outline(
    layout: DiagramLayoutKind,
    items: Sequence[tuple[int, str]],
    palette: tuple[str, ...] = DEFAULT_DIAGRAM_PALETTE,
) -> DiagramSpec:
    """Convert ``(level, text)`` outline entries back into a :class:`DiagramSpec`."""
    counter = [0]

    def _build(
        idx: int, min_level: int
    ) -> tuple[list[DiagramNode], int]:
        siblings: list[DiagramNode] = []
        n = len(items)
        while idx < n:
            lvl = max(0, min(items[idx][0], 3))
            if lvl < min_level:
                break
            counter[0] += 1
            nid = f"n{counter[0]}"
            text = items[idx][1].strip()
            idx += 1
            children: list[DiagramNode] = []
            if idx < n and max(0, min(items[idx][0], 3)) > lvl:
                children, idx = _build(idx, lvl + 1)
            siblings.append(DiagramNode(id=nid, text=text, children=tuple(children)))
        return siblings, idx

    roots, _ = _build(0, 0)
    if not roots:
        roots = [DiagramNode(id="n1", text="Item 1")]
    return DiagramSpec(layout=layout, nodes=tuple(roots), palette=palette)


class ChartDataDialog(QDialog):
    """Lightweight built-in editor for live chart title, type, options, and data table."""

    def __init__(
        self,
        spec: ChartSpec,
        parent: QWidget | None = None,
        *,
        on_open_in_solidsheets: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Chart Data")
        self.resize(620, 440)
        self._base = spec
        self._on_open_in_solidsheets = on_open_in_solidsheets

        root = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Title:"))
        self._title_edit = QLineEdit(spec.title or "")
        top.addWidget(self._title_edit, 2)
        top.addWidget(QLabel("Type:"))
        self._kind_combo = QComboBox()
        for kind_key, label in CHART_KINDS:
            self._kind_combo.addItem(label, kind_key)
        idx = self._kind_combo.findData(spec.kind)
        if idx >= 0:
            self._kind_combo.setCurrentIndex(idx)
        top.addWidget(self._kind_combo, 1)
        root.addLayout(top)

        opts = QHBoxLayout()
        opts.addWidget(QLabel("Legend:"))
        self._legend_combo = QComboBox()
        for leg_key, label in _LEGEND_OPTIONS:
            self._legend_combo.addItem(label, leg_key)
        l_idx = self._legend_combo.findData(spec.legend_pos)
        if l_idx >= 0:
            self._legend_combo.setCurrentIndex(l_idx)
        opts.addWidget(self._legend_combo)
        self._labels_chk = QCheckBox("Data Labels")
        self._labels_chk.setChecked(spec.show_data_labels)
        opts.addWidget(self._labels_chk)
        self._grid_chk = QCheckBox("Gridlines")
        self._grid_chk.setChecked(
            spec.val_axis.show_gridlines if spec.val_axis is not None else True
        )
        opts.addWidget(self._grid_chk)
        opts.addStretch(1)
        if on_open_in_solidsheets is not None:
            ss_btn = QPushButton("Edit in SolidSheets")
            ss_btn.clicked.connect(self._trigger_solidsheets)
            opts.addWidget(ss_btn)
        root.addLayout(opts)

        headers, rows = table_grid_from_chart_spec(spec)
        self._table = QTableWidget(len(rows), len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                self._table.setItem(r, c, QTableWidgetItem(text))
        root.addWidget(self._table, 1)

        row_bar = QHBoxLayout()
        add_row = QPushButton("+ Category")
        del_row = QPushButton("- Category")
        add_col = QPushButton("+ Series")
        del_col = QPushButton("- Series")
        add_row.clicked.connect(self._add_row)
        del_row.clicked.connect(self._remove_row)
        add_col.clicked.connect(self._add_series)
        del_col.clicked.connect(self._remove_series)
        for b in (add_row, del_row, add_col, del_col):
            row_bar.addWidget(b)
        row_bar.addStretch(1)
        root.addLayout(row_bar)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._theme = apply_dialog_theme(self, infer_theme_name(parent))

    def _trigger_solidsheets(self) -> None:
        if self._on_open_in_solidsheets is not None:
            self._on_open_in_solidsheets()

    def _add_row(self) -> None:
        r = self._table.rowCount()
        self._table.insertRow(r)
        self._table.setItem(r, 0, QTableWidgetItem(f"Item {r + 1}"))
        for c in range(1, self._table.columnCount()):
            self._table.setItem(r, c, QTableWidgetItem("1"))

    def _remove_row(self) -> None:
        if self._table.rowCount() <= 1:
            return
        row = self._table.currentRow()
        if row < 0:
            row = self._table.rowCount() - 1
        self._table.removeRow(row)

    def _add_series(self) -> None:
        c = self._table.columnCount()
        self._table.insertColumn(c)
        self._table.setHorizontalHeaderItem(c, QTableWidgetItem(f"Series {c}"))
        for r in range(self._table.rowCount()):
            self._table.setItem(r, c, QTableWidgetItem("1"))

    def _remove_series(self) -> None:
        if self._table.columnCount() <= 2:
            return
        col = self._table.currentColumn()
        if col < 1:
            col = self._table.columnCount() - 1
        self._table.removeColumn(col)

    def result_spec(self) -> ChartSpec:
        """Build the updated :class:`ChartSpec` from the dialog inputs."""
        headers: list[str] = []
        for c in range(self._table.columnCount()):
            item = self._table.horizontalHeaderItem(c)
            headers.append(item.text() if item is not None else f"Series {c}")
        rows: list[list[str]] = []
        for r in range(self._table.rowCount()):
            row_vals: list[str] = []
            for c in range(self._table.columnCount()):
                cell = self._table.item(r, c)
                row_vals.append(cell.text() if cell is not None else "")
            rows.append(row_vals)
        kind = cast(ChartKind, self._kind_combo.currentData() or self._base.kind)
        legend = cast(
            LegendPosition, self._legend_combo.currentData() or self._base.legend_pos
        )
        return chart_spec_from_table_grid(
            self._base,
            title=self._title_edit.text(),
            kind=kind,
            legend_pos=legend,
            show_data_labels=self._labels_chk.isChecked(),
            show_gridlines=self._grid_chk.isChecked(),
            headers=headers,
            rows=rows,
        )


class DiagramEditorDialog(QDialog):
    """Diagram Text Pane dialog for editing diagram nodes, hierarchy, layout, and colors."""

    def __init__(self, spec: DiagramSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Diagram Text Pane")
        self.resize(520, 400)
        self._palette = spec.palette or DEFAULT_DIAGRAM_PALETTE
        self._items: list[tuple[int, str]] = outline_from_diagram_spec(spec) or [
            (0, "Item 1")
        ]

        root = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Layout:"))
        self._layout_combo = QComboBox()
        for key, label in DIAGRAM_LAYOUTS:
            self._layout_combo.addItem(label, key)
        idx = self._layout_combo.findData(spec.layout)
        if idx >= 0:
            self._layout_combo.setCurrentIndex(idx)
        top.addWidget(self._layout_combo, 1)

        top.addWidget(QLabel("Palette:"))
        self._palette_combo = QComboBox()
        for name, pal in CHART_PALETTES:
            self._palette_combo.addItem(name, pal)
        top.addWidget(self._palette_combo, 1)
        root.addLayout(top)

        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._sync_editor)
        root.addWidget(self._list, 1)

        edit_row = QHBoxLayout()
        edit_row.addWidget(QLabel("Text:"))
        self._text_edit = QLineEdit()
        self._text_edit.textEdited.connect(self._on_text_edited)
        edit_row.addWidget(self._text_edit, 1)
        root.addLayout(edit_row)

        actions = QHBoxLayout()
        for label, handler in (
            ("+ Add", self._add_item),
            ("- Remove", self._remove_item),
            ("Promote", lambda: self._shift_level(-1)),
            ("Demote", lambda: self._shift_level(1)),
            ("Up", lambda: self._move(-1)),
            ("Down", lambda: self._move(1)),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            actions.addWidget(btn)
        root.addLayout(actions)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._theme = apply_dialog_theme(self, infer_theme_name(parent))

        self._refresh_list(select_row=0)

    def _refresh_list(self, *, select_row: int = 0) -> None:
        self._list.blockSignals(True)
        self._list.clear()
        for lvl, text in self._items:
            prefix = ("    " * lvl) + ("• " if lvl > 0 else "")
            item = QListWidgetItem(f"{prefix}{text or '(empty)'}")
            item.setData(Qt.ItemDataRole.UserRole, lvl)
            self._list.addItem(item)
        self._list.blockSignals(False)
        if self._items:
            clamped = max(0, min(select_row, len(self._items) - 1))
            self._list.setCurrentRow(clamped)
            self._sync_editor(clamped)

    def _sync_editor(self, row: int) -> None:
        if 0 <= row < len(self._items):
            self._text_edit.blockSignals(True)
            self._text_edit.setText(self._items[row][1])
            self._text_edit.blockSignals(False)

    def _on_text_edited(self, text: str) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._items):
            lvl = self._items[row][0]
            self._items[row] = (lvl, text)
            prefix = ("    " * lvl) + ("• " if lvl > 0 else "")
            item = self._list.item(row)
            if item is not None:
                item.setText(f"{prefix}{text or '(empty)'}")

    def _add_item(self) -> None:
        row = self._list.currentRow()
        insert_at = (row + 1) if row >= 0 else len(self._items)
        lvl = self._items[row][0] if 0 <= row < len(self._items) else 0
        self._items.insert(insert_at, (lvl, f"Item {len(self._items) + 1}"))
        self._refresh_list(select_row=insert_at)

    def _remove_item(self) -> None:
        if len(self._items) <= 1:
            return
        row = self._list.currentRow()
        if 0 <= row < len(self._items):
            del self._items[row]
            self._refresh_list(select_row=min(row, len(self._items) - 1))

    def _shift_level(self, delta: Literal[-1, 1]) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._items):
            lvl, txt = self._items[row]
            new_lvl = max(0, min(3, lvl + delta))
            self._items[row] = (new_lvl, txt)
            self._refresh_list(select_row=row)

    def _move(self, delta: Literal[-1, 1]) -> None:
        row = self._list.currentRow()
        target = row + delta
        if 0 <= row < len(self._items) and 0 <= target < len(self._items):
            self._items[row], self._items[target] = self._items[target], self._items[row]
            self._refresh_list(select_row=target)

    def result_spec(self) -> DiagramSpec:
        """Build the updated :class:`DiagramSpec` from the dialog inputs."""
        layout = cast(
            DiagramLayoutKind, self._layout_combo.currentData() or "process"
        )
        pal_data = self._palette_combo.currentData()
        palette = (
            tuple(pal_data)
            if isinstance(pal_data, (tuple, list)) and pal_data
            else self._palette
        )
        return diagram_spec_from_outline(layout, self._items, palette=palette)
