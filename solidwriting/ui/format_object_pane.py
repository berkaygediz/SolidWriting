# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Right-hand dockable Format Object task pane for Charts, Diagrams, and Shapes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Literal, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from unified_libs.ooxml.charts import ChartAxis, ChartSpec, LegendPosition

from solidwriting.ui.chart_data_dialog import (
    CHART_KINDS,
    CHART_PALETTES,
    apply_dialog_theme,
)
from solidwriting.ui.native_theme import ThemeName, resolve_theme_name

__all__ = ["FormatObjectPane", "FormatSection"]

FormatSection = Literal[
    "chart_area",
    "plot_area",
    "legend",
    "title",
    "axis",
    "series",
    "shape",
    "image",
    "diagram",
    "textbox",
]

_SECTION_TITLES: dict[FormatSection, str] = {
    "chart_area": "Format Chart Area",
    "plot_area": "Format Plot Area",
    "legend": "Format Legend",
    "title": "Format Chart Title",
    "axis": "Format Axis",
    "series": "Format Data Series",
    "shape": "Format Shape",
    "image": "Format Picture",
    "diagram": "Format Diagram",
    "textbox": "Format Text Box",
}

_PX_PER_CM = 96.0 / 2.54


class FormatObjectPane(QFrame):
    """Right-side Format task pane supporting Chart elements, Diagrams, and Shapes."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_update_chart: Callable[[str, ChartSpec], None] | None = None,
        on_resize_object: Callable[[str, float, float], None] | None = None,
        on_set_alt_text: Callable[[str, str], None] | None = None,
        on_set_fill_stroke: Callable[[str, str | None, str | None], None] | None = None,
        on_set_effects: Callable[[str, bool, bool, bool], None] | None = None,
        on_section_changed: Callable[[FormatSection], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("sw-format-object-pane")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(250)
        self._theme: ThemeName = "light"
        self._block_id: str | None = None
        self._chart_spec: ChartSpec | None = None
        self._section: FormatSection = "chart_area"
        self._syncing = False
        self._embedded = False
        self._on_update_chart = on_update_chart
        self._on_resize_object = on_resize_object
        self._on_set_alt_text = on_set_alt_text
        self._on_set_fill_stroke = on_set_fill_stroke
        self._on_set_effects = on_set_effects
        self._on_section_changed = on_section_changed

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)
        self._root_layout = root

        # Header row (hidden when natively embedded inside InspectorPane)
        self._header_widget = QWidget(self)
        hdr = QHBoxLayout(self._header_widget)
        hdr.setContentsMargins(0, 0, 0, 0)
        self._heading = QLabel("Format Chart Area", self._header_widget)
        hf = self._heading.font()
        hf.setBold(True)
        hf.setPixelSize(15)
        self._heading.setFont(hf)
        hdr.addWidget(self._heading, 1)
        self._close_btn = QPushButton("x", self._header_widget)
        self._close_btn.setFixedSize(24, 24)
        self._close_btn.setAccessibleName("Close format pane")
        self._close_btn.clicked.connect(self.hide)
        hdr.addWidget(self._close_btn)
        root.addWidget(self._header_widget)

        # Element selector dropdown (Chart Area / Plot Area / Legend / Title / Axis / Series)
        self._element_combo = QComboBox(self)
        for sec_key, label in (
            ("chart_area", "Chart Area Options"),
            ("plot_area", "Plot Area Options"),
            ("legend", "Legend Options"),
            ("title", "Title Options"),
            ("axis", "Axis Options"),
            ("series", "Series Options"),
            ("shape", "Shape Options"),
            ("image", "Picture Options"),
            ("diagram", "Diagram Options"),
            ("textbox", "Text Box Options"),
        ):
            self._element_combo.addItem(label, sec_key)
        self._element_combo.currentIndexChanged.connect(self._on_element_changed)
        root.addWidget(self._element_combo)

        # Icon/category strip (Fill & Line | Effects | Size & Props | Element Options)
        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        self._tab_buttons: list[QPushButton] = []
        for idx, tab_label in enumerate(("Fill", "Effects", "Size", "Options")):
            btn = QPushButton(tab_label, self)
            btn.setCheckable(True)
            btn.setChecked(idx == 3)
            btn.clicked.connect(lambda _c=False, i=idx: self._select_tab(i))
            tab_row.addWidget(btn)
            self._tab_buttons.append(btn)
        root.addLayout(tab_row)

        # Scrollable stacked body
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._stack = QStackedWidget(scroll)
        scroll.setWidget(self._stack)
        self._scroll = scroll
        root.addWidget(scroll, 1)

        self._stack.addWidget(self._build_fill_page())
        self._stack.addWidget(self._build_effects_page())
        self._stack.addWidget(self._build_size_page())
        self._stack.addWidget(self._build_options_page())
        self._stack.setCurrentIndex(3)

        self.apply_theme("light")

    def _build_fill_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 4, 2, 4)
        lay.setSpacing(8)
        lay.addWidget(QLabel("Color Palette / Fill", page))
        self._palette_combo = QComboBox(page)
        for name, pal in CHART_PALETTES:
            self._palette_combo.addItem(name, pal)
        self._palette_combo.currentIndexChanged.connect(self._apply_palette_from_pane)
        lay.addWidget(self._palette_combo)

        lay.addWidget(QLabel("Custom Fill Color (Hex):", page))
        fill_row = QHBoxLayout()
        self._fill_edit = QLineEdit(page)
        self._fill_edit.setPlaceholderText("#2563eb or empty")
        pick_fill_btn = QPushButton("Pick...", page)
        pick_fill_btn.clicked.connect(lambda: self._pick_color_into(self._fill_edit))
        apply_fill_btn = QPushButton("Apply", page)
        apply_fill_btn.clicked.connect(self._apply_fill_stroke)
        fill_row.addWidget(self._fill_edit, 1)
        fill_row.addWidget(pick_fill_btn)
        fill_row.addWidget(apply_fill_btn)
        lay.addLayout(fill_row)

        lay.addWidget(QLabel("Outline / Border Color (Hex):", page))
        stroke_row = QHBoxLayout()
        self._stroke_edit = QLineEdit(page)
        self._stroke_edit.setPlaceholderText("#1e293b or empty")
        pick_stroke_btn = QPushButton("Pick...", page)
        pick_stroke_btn.clicked.connect(lambda: self._pick_color_into(self._stroke_edit))
        apply_stroke_btn = QPushButton("Apply", page)
        apply_stroke_btn.clicked.connect(self._apply_fill_stroke)
        stroke_row.addWidget(self._stroke_edit, 1)
        stroke_row.addWidget(pick_stroke_btn)
        stroke_row.addWidget(apply_stroke_btn)
        lay.addLayout(stroke_row)
        lay.addStretch(1)
        return page

    def _build_effects_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 4, 2, 4)
        lay.setSpacing(8)
        self._shadow_chk = QCheckBox("Drop Shadow", page)
        self._glow_chk = QCheckBox("Soft Glow", page)
        self._soft_edges_chk = QCheckBox("Soft Edges", page)
        for chk in (self._shadow_chk, self._glow_chk, self._soft_edges_chk):
            chk.toggled.connect(self._apply_effects)
            lay.addWidget(chk)
        lay.addWidget(QLabel("Alt Text (Accessibility):", page))
        alt_row = QHBoxLayout()
        self._alt_edit = QLineEdit(page)
        self._alt_edit.setPlaceholderText("Describe this object...")
        alt_btn = QPushButton("Save", page)
        alt_btn.clicked.connect(self._apply_alt_text)
        alt_row.addWidget(self._alt_edit, 1)
        alt_row.addWidget(alt_btn)
        lay.addLayout(alt_row)
        lay.addStretch(1)
        return page

    def _build_size_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 4, 2, 4)
        lay.setSpacing(8)
        h_row = QHBoxLayout()
        h_row.addWidget(QLabel("Height (cm):", page))
        self._height_spin = QDoubleSpinBox(page)
        self._height_spin.setRange(1.0, 40.0)
        self._height_spin.setSingleStep(0.5)
        self._height_spin.setDecimals(2)
        h_row.addWidget(self._height_spin, 1)
        lay.addLayout(h_row)

        w_row = QHBoxLayout()
        w_row.addWidget(QLabel("Width (cm):", page))
        self._width_spin = QDoubleSpinBox(page)
        self._width_spin.setRange(1.0, 40.0)
        self._width_spin.setSingleStep(0.5)
        self._width_spin.setDecimals(2)
        w_row.addWidget(self._width_spin, 1)
        lay.addLayout(w_row)

        resize_btn = QPushButton("Apply Size", page)
        resize_btn.clicked.connect(self._apply_size)
        lay.addWidget(resize_btn)
        lay.addStretch(1)
        return page

    def _build_options_page(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 4, 2, 4)
        lay.setSpacing(8)

        # Chart Title input
        lay.addWidget(QLabel("Chart Title:", page))
        t_row = QHBoxLayout()
        self._title_edit = QLineEdit(page)
        t_btn = QPushButton("Set", page)
        t_btn.clicked.connect(self._apply_chart_options)
        t_row.addWidget(self._title_edit, 1)
        t_row.addWidget(t_btn)
        lay.addLayout(t_row)

        # Chart Type quick switch
        lay.addWidget(QLabel("Chart Type:", page))
        self._type_combo = QComboBox(page)
        for kind, label in CHART_KINDS:
            self._type_combo.addItem(label, kind)
        self._type_combo.currentIndexChanged.connect(self._apply_chart_options)
        lay.addWidget(self._type_combo)

        # Legend position radios (Top / Bottom / Left / Right / None)
        lay.addWidget(QLabel("Legend Position:", page))
        self._legend_group = QButtonGroup(page)
        self._legend_radios: dict[LegendPosition, QRadioButton] = {}
        legend_items: tuple[tuple[LegendPosition, str], ...] = (
            ("t", "Top"),
            ("b", "Bottom"),
            ("l", "Left"),
            ("r", "Right"),
            ("none", "Hidden"),
        )
        for pos, label in legend_items:
            rb = QRadioButton(label, page)
            self._legend_group.addButton(rb)
            self._legend_radios[pos] = rb
            rb.toggled.connect(self._apply_chart_options)
            lay.addWidget(rb)

        # Element visibility checkboxes
        self._show_labels_chk = QCheckBox("Show Data Labels", page)
        self._show_labels_chk.toggled.connect(self._apply_chart_options)
        lay.addWidget(self._show_labels_chk)

        self._show_grid_chk = QCheckBox("Show Major Gridlines", page)
        self._show_grid_chk.toggled.connect(self._apply_chart_options)
        lay.addWidget(self._show_grid_chk)

        lay.addStretch(1)
        return page

    def _select_tab(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)
        for i, btn in enumerate(self._tab_buttons):
            btn.setChecked(i == idx)

    def set_embedded_mode(self, embedded: bool) -> None:
        """Toggle compact embedded presentation when hosted inside InspectorPane."""
        self._embedded = bool(embedded)
        self._header_widget.setVisible(not self._embedded)
        self.setMinimumWidth(0 if self._embedded else 250)
        self.setFrameShape(
            QFrame.Shape.NoFrame if self._embedded else QFrame.Shape.StyledPanel
        )
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._root_layout.setContentsMargins(
            0 if self._embedded else 10,
            4 if self._embedded else 10,
            0 if self._embedded else 10,
            4 if self._embedded else 10,
        )

    def current_section_title(self) -> str:
        return _SECTION_TITLES.get(self._section, "Format Object")

    def _on_element_changed(self) -> None:
        sec = cast(FormatSection, self._element_combo.currentData() or "chart_area")
        self._section = sec
        self._heading.setText(_SECTION_TITLES.get(sec, "Format Object"))
        if sec in ("legend", "title", "axis", "series"):
            self._select_tab(3)
        elif sec == "plot_area":
            self._select_tab(1)
        elif sec == "shape":
            self._select_tab(0)
        if not self._syncing and self._on_section_changed is not None:
            self._on_section_changed(sec)

    def apply_theme(self, theme: ThemeName | str) -> None:
        self._theme = resolve_theme_name(theme)
        apply_dialog_theme(self, self._theme)

    def load_object(
        self,
        block_id: str,
        *,
        section: FormatSection = "chart_area",
        chart_spec: ChartSpec | None = None,
        width_px: float = 480.0,
        height_px: float = 288.0,
        alt_text: str = "",
        fill_color: str | None = None,
        stroke_color: str | None = None,
    ) -> None:
        """Populate the Format pane for the selected chart, diagram, or shape."""
        self._syncing = True
        try:
            self._block_id = block_id
            self._chart_spec = chart_spec
            self._section = section
            self._heading.setText(_SECTION_TITLES.get(section, "Format Object"))
            self._element_combo.setVisible(chart_spec is not None)
            self._tab_buttons[3].setVisible(chart_spec is not None)
            sec_idx = self._element_combo.findData(section)
            if sec_idx >= 0:
                self._element_combo.setCurrentIndex(sec_idx)
            self._width_spin.setValue(max(1.0, width_px / _PX_PER_CM))
            self._height_spin.setValue(max(1.0, height_px / _PX_PER_CM))
            self._alt_edit.setText(alt_text)
            self._fill_edit.setText(fill_color or "")
            self._stroke_edit.setText(stroke_color or "")
            self._shadow_chk.setChecked(False)
            self._glow_chk.setChecked(False)
            self._soft_edges_chk.setChecked(False)

            if chart_spec is not None:
                self._title_edit.setText(chart_spec.title or "")
                t_idx = self._type_combo.findData(chart_spec.kind)
                if t_idx >= 0:
                    self._type_combo.setCurrentIndex(t_idx)
                rb = self._legend_radios.get(chart_spec.legend_pos)
                if rb is not None:
                    rb.setChecked(True)
                self._show_labels_chk.setChecked(chart_spec.show_data_labels)
                self._show_grid_chk.setChecked(
                    chart_spec.val_axis.show_gridlines
                    if chart_spec.val_axis is not None
                    else True
                )
                self._select_tab(3 if section in ("legend", "title", "axis", "series") else 0)
            elif section == "image":
                self._select_tab(2)
            else:
                self._select_tab(0)
        finally:
            self._syncing = False

    def _apply_chart_options(self) -> None:
        if self._syncing or self._block_id is None or self._chart_spec is None:
            return
        if self._on_update_chart is None:
            return
        spec = self._chart_spec
        legend_pos: LegendPosition = spec.legend_pos
        for pos, rb in self._legend_radios.items():
            if rb.isChecked():
                legend_pos = pos
                break
        kind = self._type_combo.currentData() or spec.kind
        val_axis = (
            replace(spec.val_axis, show_gridlines=self._show_grid_chk.isChecked())
            if spec.val_axis is not None
            else ChartAxis(
                kind="val", position="l", show_gridlines=self._show_grid_chk.isChecked()
            )
        )
        updated = replace(
            spec,
            title=self._title_edit.text().strip() or None,
            kind=kind,
            legend_pos=legend_pos,
            show_data_labels=self._show_labels_chk.isChecked(),
            val_axis=val_axis,
        )
        if updated != spec:
            self._chart_spec = updated
            self._on_update_chart(self._block_id, updated)

    def _pick_color_into(self, edit: QLineEdit) -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog

        initial = QColor(edit.text().strip()) if edit.text().strip() else QColor("#2563eb")
        picked = QColorDialog.getColor(initial, self, "Select Color")
        if picked.isValid():
            edit.setText(picked.name())
            self._apply_fill_stroke()

    def _apply_effects(self) -> None:
        if self._syncing or self._block_id is None:
            return
        shadow = self._shadow_chk.isChecked()
        glow = self._glow_chk.isChecked()
        soft = self._soft_edges_chk.isChecked()
        if self._on_set_effects is not None:
            self._on_set_effects(self._block_id, shadow, glow, soft)
        elif self._on_set_fill_stroke is not None:
            fill = self._fill_edit.text().strip() or None
            stroke = self._stroke_edit.text().strip() or ("#64748b" if (shadow or glow) else None)
            self._on_set_fill_stroke(self._block_id, fill, stroke)

    def _apply_palette_from_pane(self) -> None:
        if self._syncing or self._block_id is None:
            return
        pal = self._palette_combo.currentData()
        if not pal:
            return
        if self._chart_spec is not None and self._on_update_chart is not None:
            is_pie = self._chart_spec.kind in ("pie", "doughnut")
            updated_series = tuple(
                replace(
                    s,
                    fill_color=pal[i % len(pal)],
                    stroke_color=pal[i % len(pal)],
                    point_colors=(
                        tuple(pal[j % len(pal)] for j in range(max(len(s.values), len(pal))))
                        if is_pie
                        else s.point_colors
                    ),
                )
                for i, s in enumerate(self._chart_spec.series)
            )
            updated = replace(self._chart_spec, series=updated_series)
            self._chart_spec = updated
            self._on_update_chart(self._block_id, updated)
            return
        if self._on_set_fill_stroke is not None and len(pal) >= 1:
            fill = pal[0]
            stroke = pal[1] if len(pal) > 1 else pal[0]
            self._fill_edit.setText(fill)
            self._stroke_edit.setText(stroke)
            self._on_set_fill_stroke(self._block_id, fill, stroke)

    def _apply_size(self) -> None:
        if self._syncing or self._block_id is None or self._on_resize_object is None:
            return
        w_px = round(self._width_spin.value() * _PX_PER_CM, 2)
        h_px = round(self._height_spin.value() * _PX_PER_CM, 2)
        self._on_resize_object(self._block_id, w_px, h_px)

    def _apply_alt_text(self) -> None:
        if self._syncing or self._block_id is None or self._on_set_alt_text is None:
            return
        self._on_set_alt_text(self._block_id, self._alt_edit.text().strip())

    def _apply_fill_stroke(self) -> None:
        if self._syncing or self._block_id is None or self._on_set_fill_stroke is None:
            return
        fill = self._fill_edit.text().strip() or None
        stroke = self._stroke_edit.text().strip() or None
        self._on_set_fill_stroke(self._block_id, fill, stroke)
