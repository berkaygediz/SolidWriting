# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Format Picture / Format Shape live side inspector & Selection Pane (Stage 2).

Both panels live as dockable/floating side drawers with Light/Dark theme sync
and instant canvas updates:
- ``FormatObjectInspector``: tabbed live inspector (``Fill & Line``, ``Effects``,
  ``Layout & Position``, ``Picture & Crop``, ``Alt Text``).
- ``SelectionPane``: lists every Image and Shape in the document with click-to-select,
  rename, visibility eye toggle, and Z-order Bring Forward / Send Backward controls.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from solidwriting.layout.alignment_guides import px_to_unit, unit_to_px
from solidwriting.ui.mobile_sheet import (
    apply_mobile_touch_targets,
    compact_mobile_typography,
    install_mobile_scroll_handlers,
    install_touch_scroll,
    is_mobile_viewport,
    polish_surface_buttons,
)
from solidwriting.ui.native_theme import resolve_theme_name, scrollbar_stylesheet
from solidwriting.ui.ui_tokens import tokens_for

__all__ = [
    "FormatObjectInspector",
    "SelectionPane",
    "SelectionPaneEntry",
]


@dataclass(frozen=True, slots=True)
class SelectionPaneEntry:
    """One row in the Selection Pane."""

    block_id: str
    kind: str  # "image" | "shape"
    name: str
    page_index: int
    visible: bool = True


class FormatObjectInspector(QFrame):
    """Live tabbed side inspector for Format Picture & Format Shape."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_apply_size: Callable[[float, float, float], None] | None = None,
        on_apply_position: Callable[[float, float, str, bool], None] | None = None,
        on_apply_fill: Callable[[str | None], None] | None = None,
        on_apply_outline: Callable[[str | None, float, str], None] | None = None,
        on_apply_crop: Callable[[float, float, float, float], None] | None = None,
        on_apply_alt_text: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("format-object-inspector")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(260)
        self.setMaximumWidth(340)

        self._on_apply_size = on_apply_size
        self._on_apply_position = on_apply_position
        self._on_apply_fill = on_apply_fill
        self._on_apply_outline = on_apply_outline
        self._on_apply_crop = on_apply_crop
        self._on_apply_alt_text = on_apply_alt_text
        self._on_close = on_close

        self._block_id: str | None = None
        self._kind: str = "shape"
        self._unit: str = "cm"
        self._aspect_ratio: float = 1.0
        self._syncing: bool = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)

        # Header
        hdr_row = QHBoxLayout()
        self._title_lbl = QLabel("Format Object", self)
        title_font = self._title_lbl.font()
        title_font.setBold(True)
        self._title_lbl.setFont(title_font)
        hdr_row.addWidget(self._title_lbl)
        hdr_row.addStretch(1)
        close_btn = QPushButton("×", self)
        close_btn.setObjectName("inspector-close-btn")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("Close Format Inspector")
        close_btn.setAccessibleName("Close Format Inspector")
        close_btn.clicked.connect(self._handle_close)
        self._close_btn = close_btn
        hdr_row.addWidget(close_btn)
        root.addLayout(hdr_row)

        self._tabs = QTabWidget(self)
        self._tabs.setObjectName("format-inspector-tabs")
        self._tabs.setAccessibleName("Format object tabs")
        self._tabs.setUsesScrollButtons(True)
        self._tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self._tab_scrolls: list[QScrollArea] = []
        root.addWidget(self._tabs, 1)

        def _add_scroll_tab(page: QWidget, title: str) -> None:
            scroll = QScrollArea(self._tabs)
            scroll.setObjectName("format-inspector-tab-scroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setWidget(page)
            install_touch_scroll(scroll)
            self._tab_scrolls.append(scroll)
            self._tabs.addTab(scroll, title)

        # Tab 1: Layout & Position
        pos_tab = QWidget()
        pos_form = QFormLayout(pos_tab)
        pos_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        pos_form.setSpacing(6)

        self._w_spin = QDoubleSpinBox(pos_tab)
        self._w_spin.setRange(0.1, 2000.0)
        self._w_spin.setDecimals(2)
        self._w_spin.setKeyboardTracking(False)
        self._w_spin.editingFinished.connect(self._on_w_changed)
        pos_form.addRow("Width:", self._w_spin)

        self._h_spin = QDoubleSpinBox(pos_tab)
        self._h_spin.setRange(0.1, 2000.0)
        self._h_spin.setDecimals(2)
        self._h_spin.setKeyboardTracking(False)
        self._h_spin.editingFinished.connect(self._on_h_changed)
        pos_form.addRow("Height:", self._h_spin)

        self._lock_aspect = QCheckBox("Lock aspect ratio", pos_tab)
        self._lock_aspect.setChecked(True)
        pos_form.addRow("", self._lock_aspect)

        self._rot_spin = QDoubleSpinBox(pos_tab)
        self._rot_spin.setRange(-360.0, 360.0)
        self._rot_spin.setDecimals(1)
        self._rot_spin.setSuffix("°")
        self._rot_spin.setKeyboardTracking(False)
        self._rot_spin.editingFinished.connect(self._emit_size)
        pos_form.addRow("Rotation:", self._rot_spin)

        self._x_spin = QDoubleSpinBox(pos_tab)
        self._x_spin.setRange(-500.0, 2000.0)
        self._x_spin.setDecimals(2)
        self._x_spin.setKeyboardTracking(False)
        self._x_spin.editingFinished.connect(self._emit_position)
        pos_form.addRow("Horizontal (X):", self._x_spin)

        self._y_spin = QDoubleSpinBox(pos_tab)
        self._y_spin.setRange(-500.0, 2000.0)
        self._y_spin.setDecimals(2)
        self._y_spin.setKeyboardTracking(False)
        self._y_spin.editingFinished.connect(self._emit_position)
        pos_form.addRow("Vertical (Y):", self._y_spin)

        self._wrap_combo = QComboBox(pos_tab)
        self._wrap_combo.setAccessibleName("Wrap text")
        self._wrap_combo.addItems(
            [
                "In Line with Text",
                "Square",
                "Tight",
                "Through",
                "Top and Bottom",
                "Behind Text",
                "In Front of Text",
            ]
        )
        self._wrap_combo.currentIndexChanged.connect(self._emit_position)
        pos_form.addRow("Wrap Text:", self._wrap_combo)

        self._fix_pos_cb = QCheckBox("Fix position on page", pos_tab)
        self._fix_pos_cb.toggled.connect(self._emit_position)
        pos_form.addRow("", self._fix_pos_cb)

        _add_scroll_tab(pos_tab, "Position")

        # Tab 2: Fill & Line
        fill_tab = QWidget()
        fill_form = QFormLayout(fill_tab)
        fill_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        fill_form.setSpacing(6)

        self._fill_edit = QLineEdit(fill_tab)
        self._fill_edit.setPlaceholderText("#4472c4 or blank")
        self._fill_edit.setAccessibleName("Fill color")
        self._fill_edit.editingFinished.connect(self._emit_fill)
        fill_form.addRow("Fill Color:", self._fill_edit)

        self._outline_edit = QLineEdit(fill_tab)
        self._outline_edit.setPlaceholderText("#1f2937 or blank")
        self._outline_edit.setAccessibleName("Outline color")
        self._outline_edit.editingFinished.connect(self._emit_outline)
        fill_form.addRow("Outline Color:", self._outline_edit)

        self._outline_w = QDoubleSpinBox(fill_tab)
        self._outline_w.setRange(0.25, 24.0)
        self._outline_w.setSingleStep(0.5)
        self._outline_w.setValue(1.5)
        self._outline_w.setSuffix(" pt")
        self._outline_w.setKeyboardTracking(False)
        self._outline_w.editingFinished.connect(self._emit_outline)
        fill_form.addRow("Outline Weight:", self._outline_w)

        self._dash_combo = QComboBox(fill_tab)
        self._dash_combo.addItems(["solid", "dash", "dot", "dashDot", "lgDash"])
        self._dash_combo.currentIndexChanged.connect(self._emit_outline)
        fill_form.addRow("Dash Style:", self._dash_combo)

        _add_scroll_tab(fill_tab, "Fill && Line")

        # Tab 3: Picture & Crop
        pic_tab = QWidget()
        pic_form = QFormLayout(pic_tab)
        pic_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        pic_form.setSpacing(6)

        self._crop_l = self._make_pct_spin(pic_tab)
        self._crop_t = self._make_pct_spin(pic_tab)
        self._crop_r = self._make_pct_spin(pic_tab)
        self._crop_b = self._make_pct_spin(pic_tab)
        pic_form.addRow("Crop Left:", self._crop_l)
        pic_form.addRow("Crop Top:", self._crop_t)
        pic_form.addRow("Crop Right:", self._crop_r)
        pic_form.addRow("Crop Bottom:", self._crop_b)

        reset_crop_btn = QPushButton("Reset Crop", pic_tab)
        reset_crop_btn.setAccessibleName("Reset crop")
        reset_crop_btn.clicked.connect(self._reset_crop)
        pic_form.addRow("", reset_crop_btn)

        _add_scroll_tab(pic_tab, "Picture")

        # Tab 4: Alt Text
        alt_tab = QWidget()
        alt_layout = QVBoxLayout(alt_tab)
        alt_layout.setSpacing(6)
        alt_label = QLabel("Alt text", alt_tab)
        alt_label.setAccessibleName("Alternative text")
        alt_layout.addWidget(alt_label)
        self._alt_edit = QTextEdit(alt_tab)
        self._alt_edit.setAccessibleName("Alt text")
        self._alt_edit.setPlaceholderText("Describe the image or shape")
        self._alt_edit.setMaximumHeight(110)
        alt_layout.addWidget(self._alt_edit)
        save_alt = QPushButton("Apply", alt_tab)
        save_alt.setAccessibleName("Apply alt text")
        save_alt.clicked.connect(self._emit_alt_text)
        alt_layout.addWidget(save_alt)
        alt_layout.addStretch(1)
        _add_scroll_tab(alt_tab, "Alt Text")

        install_mobile_scroll_handlers(self)
        polish_surface_buttons(self)
        self.apply_theme("light")

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        window = self.window()
        mobile = is_mobile_viewport(
            max(1, window.width() or self.width()),
            max(1, window.height() or self.height()),
            self,
        )
        if mobile:
            compact_mobile_typography(self)
            apply_mobile_touch_targets(self, 44)
            self._close_btn.setFixedSize(44, 44)
            install_mobile_scroll_handlers(self)
        polish_surface_buttons(self)

    def _make_pct_spin(self, parent: QWidget) -> QDoubleSpinBox:
        sp = QDoubleSpinBox(parent)
        sp.setRange(0.0, 90.0)
        sp.setDecimals(1)
        sp.setSuffix("%")
        sp.setKeyboardTracking(False)
        sp.editingFinished.connect(self._emit_crop)
        return sp

    def apply_theme(self, mode: str = "light") -> None:
        theme_name = resolve_theme_name(mode)
        theme = tokens_for(theme_name)
        self.setStyleSheet(
            f"QFrame#format-object-inspector {{ background: {theme.surface_card}; "
            f"color: {theme.ink_primary}; border-left: 1px solid {theme.border_subtle}; }}"
            f"QLabel, QCheckBox {{ color: {theme.ink_primary}; background: transparent; }}"
            f"QTabBar::tab {{ color: {theme.ink_secondary}; background: transparent; "
            f"padding: 6px 10px; border-bottom: 2px solid transparent; }}"
            f"QTabBar::tab:selected {{ color: {theme.ink_primary}; "
            f"border-bottom: 2px solid {theme.accent_fill}; font-weight: 600; }}"
            f"QTabBar::tab:disabled {{ color: {theme.ink_muted}; }}"
            f"QDoubleSpinBox, QComboBox, QLineEdit, QTextEdit {{ "
            f"background: {theme.surface_subtle}; color: {theme.ink_primary}; "
            f"border: 1px solid {theme.border_subtle}; border-radius: 4px; padding: 3px 6px; }}"
            f"QPushButton {{ background: {theme.surface_subtle}; color: {theme.ink_primary}; "
            f"border: 1px solid {theme.border_subtle}; border-radius: 4px; padding: 4px 10px; }}"
            f"QPushButton:hover {{ background: {theme.surface_hover}; }}"
            f"QPushButton#inspector-close-btn {{ background: transparent; border: none; "
            f"border-radius: 4px; font-size: 14px; font-weight: 600; padding: 0; }}"
            f"QPushButton#inspector-close-btn:hover {{ background: {theme.surface_hover}; }}"
            + scrollbar_stylesheet(theme_name)
        )

    def load_object(
        self,
        *,
        block_id: str,
        kind: str,
        width_px: float,
        height_px: float,
        x_px: float,
        y_px: float,
        rotation_deg: float = 0.0,
        wrap_mode: str = "square",
        fixed_position: bool = False,
        fill_hex: str = "",
        outline_hex: str = "",
        outline_width_pt: float = 1.5,
        dash: str = "solid",
        crop: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
        alt_text: str = "",
        unit: str = "cm",
    ) -> None:
        self._syncing = True
        try:
            self._block_id = block_id
            self._kind = kind
            self._unit = unit
            self._aspect_ratio = max(1e-3, width_px / max(1.0, height_px))
            self._title_lbl.setText(
                "Format Picture" if kind == "image" else "Format Shape"
            )
            was_tab = self._tabs.currentIndex()
            self._tabs.setTabEnabled(1, kind == "shape")
            self._tabs.setTabEnabled(2, kind == "image")
            if was_tab >= 0 and not self._tabs.isTabEnabled(was_tab):
                self._tabs.setCurrentIndex(0)
            suffix = f" {unit}"
            for sp in (self._w_spin, self._h_spin, self._x_spin, self._y_spin):
                sp.setSuffix(suffix)
            self._w_spin.setValue(px_to_unit(width_px, unit))
            self._h_spin.setValue(px_to_unit(height_px, unit))
            self._x_spin.setValue(px_to_unit(x_px, unit))
            self._y_spin.setValue(px_to_unit(y_px, unit))
            self._rot_spin.setValue(rotation_deg)
            wrap_map = {
                "inline": 0,
                "block": 0,
                "square": 1,
                "tight": 2,
                "through": 3,
                "topBottom": 4,
                "behind": 5,
                "inFront": 6,
            }
            self._wrap_combo.setCurrentIndex(wrap_map.get(wrap_mode, 1))
            self._fix_pos_cb.setChecked(fixed_position)
            self._fill_edit.setText(fill_hex)
            self._outline_edit.setText(outline_hex)
            self._outline_w.setValue(outline_width_pt)
            dash_idx = self._dash_combo.findText(dash)
            if dash_idx >= 0:
                self._dash_combo.setCurrentIndex(dash_idx)
            self._crop_l.setValue(crop[0] * 100.0)
            self._crop_t.setValue(crop[1] * 100.0)
            self._crop_r.setValue(crop[2] * 100.0)
            self._crop_b.setValue(crop[3] * 100.0)
            self._alt_edit.setPlainText(alt_text)
        finally:
            self._syncing = False

    def _on_w_changed(self, value: float | None = None) -> None:
        if self._syncing:
            return
        w_val = self._w_spin.value() if value is None else float(value)
        if self._lock_aspect.isChecked() and self._aspect_ratio > 0:
            self._syncing = True
            self._h_spin.setValue(max(0.1, w_val / self._aspect_ratio))
            self._syncing = False
        self._emit_size()

    def _on_h_changed(self, value: float | None = None) -> None:
        if self._syncing:
            return
        h_val = self._h_spin.value() if value is None else float(value)
        if self._lock_aspect.isChecked() and self._aspect_ratio > 0:
            self._syncing = True
            self._w_spin.setValue(max(0.1, h_val * self._aspect_ratio))
            self._syncing = False
        self._emit_size()

    def _emit_size(self) -> None:
        if self._syncing or self._on_apply_size is None:
            return
        w_px = unit_to_px(self._w_spin.value(), self._unit)
        h_px = unit_to_px(self._h_spin.value(), self._unit)
        self._on_apply_size(w_px, h_px, self._rot_spin.value())

    def _emit_position(self) -> None:
        if self._syncing or self._on_apply_position is None:
            return
        x_px = unit_to_px(self._x_spin.value(), self._unit)
        y_px = unit_to_px(self._y_spin.value(), self._unit)
        idx_to_mode = (
            "inline",
            "square",
            "tight",
            "through",
            "topBottom",
            "behind",
            "inFront",
        )
        mode = idx_to_mode[max(0, min(self._wrap_combo.currentIndex(), len(idx_to_mode) - 1))]
        self._on_apply_position(x_px, y_px, mode, self._fix_pos_cb.isChecked())

    def _emit_fill(self) -> None:
        if self._syncing or self._on_apply_fill is None:
            return
        raw = self._fill_edit.text().strip()
        self._on_apply_fill(raw or None)

    def _emit_outline(self) -> None:
        if self._syncing or self._on_apply_outline is None:
            return
        raw = self._outline_edit.text().strip()
        self._on_apply_outline(raw or None, self._outline_w.value(), self._dash_combo.currentText())

    def _emit_crop(self) -> None:
        if self._syncing or self._on_apply_crop is None:
            return
        self._on_apply_crop(
            self._crop_l.value() / 100.0,
            self._crop_t.value() / 100.0,
            self._crop_r.value() / 100.0,
            self._crop_b.value() / 100.0,
        )

    def _reset_crop(self) -> None:
        self._syncing = True
        for sp in (self._crop_l, self._crop_t, self._crop_r, self._crop_b):
            sp.setValue(0.0)
        self._syncing = False
        self._emit_crop()

    def _emit_alt_text(self) -> None:
        if self._on_apply_alt_text is not None:
            self._on_apply_alt_text(self._alt_edit.toPlainText().strip())

    def _handle_close(self) -> None:
        self.hide()
        if self._on_close is not None:
            self._on_close()


class SelectionPane(QFrame):
    """Lists every Image and Shape in the document with select, visibility, rename, and Z-order."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_select: Callable[[str], None] | None = None,
        on_toggle_visibility: Callable[[str, bool], None] | None = None,
        on_reorder: Callable[[str, bool], None] | None = None,
        on_rename: Callable[[str, str], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("selection-pane")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(240)
        self.setMaximumWidth(320)

        self._on_select = on_select
        self._on_toggle_visibility = on_toggle_visibility
        self._on_reorder = on_reorder
        self._on_rename = on_rename
        self._on_close = on_close
        self._entries: list[SelectionPaneEntry] = []
        self._hidden_ids: set[str] = set()
        self._custom_names: dict[str, str] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        lbl = QLabel("Selection Pane", self)
        lbl_font = lbl.font()
        lbl_font.setBold(True)
        lbl.setFont(lbl_font)
        hdr.addWidget(lbl)
        hdr.addStretch(1)
        close_btn = QPushButton("×", self)
        close_btn.setObjectName("selection-close-btn")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("Close Selection Pane")
        close_btn.setAccessibleName("Close Selection Pane")
        close_btn.clicked.connect(self._handle_close)
        self._close_btn = close_btn
        hdr.addWidget(close_btn)
        root.addLayout(hdr)

        bar = QHBoxLayout()
        self._up_btn = QPushButton("Bring Forward", self)
        self._up_btn.clicked.connect(lambda: self._emit_reorder(True))
        self._down_btn = QPushButton("Send Backward", self)
        self._down_btn.clicked.connect(lambda: self._emit_reorder(False))
        for b in (self._up_btn, self._down_btn):
            bar.addWidget(b)
        root.addLayout(bar)

        self._list = QListWidget(self)
        self._list.setObjectName("selection-pane-list")
        self._list.itemClicked.connect(self._handle_item_clicked)
        install_touch_scroll(self._list)
        root.addWidget(self._list, 1)

        rename_row = QHBoxLayout()
        self._rename_edit = QLineEdit(self)
        self._rename_edit.setPlaceholderText("Object name")
        self._rename_btn = QPushButton("Rename", self)
        self._rename_btn.clicked.connect(self._handle_rename)
        rename_row.addWidget(self._rename_edit, 1)
        rename_row.addWidget(self._rename_btn)
        root.addLayout(rename_row)

        install_mobile_scroll_handlers(self)
        polish_surface_buttons(self)
        self.apply_theme("light")

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        window = self.window()
        mobile = is_mobile_viewport(
            max(1, window.width() or self.width()),
            max(1, window.height() or self.height()),
            self,
        )
        if mobile:
            compact_mobile_typography(self)
            apply_mobile_touch_targets(self, 44)
            self._close_btn.setFixedSize(44, 44)
            install_mobile_scroll_handlers(self)
        polish_surface_buttons(self)

    def apply_theme(self, mode: str = "light") -> None:
        theme_name = resolve_theme_name(mode)
        theme = tokens_for(theme_name)
        self.setStyleSheet(
            f"QFrame#selection-pane {{ background: {theme.surface_card}; "
            f"color: {theme.ink_primary}; border-left: 1px solid {theme.border_subtle}; }}"
            f"QLabel {{ color: {theme.ink_primary}; background: transparent; }}"
            f"QPushButton {{ background: {theme.surface_subtle}; color: {theme.ink_primary}; "
            f"border: 1px solid {theme.border_subtle}; border-radius: 4px; padding: 4px 8px; }}"
            f"QPushButton:hover {{ background: {theme.surface_hover}; }}"
            f"QPushButton#selection-close-btn {{ background: transparent; border: none; "
            f"font-size: 14px; font-weight: 600; padding: 0; }}"
            f"QListWidget, QLineEdit {{ background: {theme.surface_subtle}; "
            f"color: {theme.ink_primary}; border: 1px solid {theme.border_subtle}; "
            f"border-radius: 4px; }}"
            + scrollbar_stylesheet(theme_name)
        )

    def set_entries(
        self, entries: list[SelectionPaneEntry], selected_id: str | None = None
    ) -> None:
        self._entries = list(entries)
        self._list.clear()
        for entry in self._entries:
            name = self._custom_names.get(entry.block_id, entry.name)
            item = QListWidgetItem(f"{name} (p.{entry.page_index + 1})")
            item.setData(Qt.ItemDataRole.UserRole, entry.block_id)
            self._list.addItem(item)
            if entry.block_id == selected_id:
                self._list.setCurrentItem(item)
                self._rename_edit.setText(name)

    def current_block_id(self) -> str | None:
        item = self._list.currentItem()
        if item is None:
            return None
        val: Any = item.data(Qt.ItemDataRole.UserRole)
        return val if isinstance(val, str) else None

    def show_all_objects(self) -> None:
        self._hidden_ids.clear()
        for entry in self._entries:
            if self._on_toggle_visibility is not None:
                self._on_toggle_visibility(entry.block_id, True)
        self.set_entries(self._entries, self.current_block_id())

    def hide_all_objects(self) -> None:
        for entry in self._entries:
            self._hidden_ids.add(entry.block_id)
            if self._on_toggle_visibility is not None:
                self._on_toggle_visibility(entry.block_id, False)
        self.set_entries(self._entries, self.current_block_id())

    def _handle_item_clicked(self, item: QListWidgetItem) -> None:
        bid = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(bid, str):
            for entry in self._entries:
                if entry.block_id == bid:
                    self._rename_edit.setText(self._custom_names.get(bid, entry.name))
                    break
            if self._on_select is not None:
                self._on_select(bid)

    def _handle_toggle_eye(self) -> None:
        bid = self.current_block_id()
        if bid is None:
            return
        now_visible = bid in self._hidden_ids
        if now_visible:
            self._hidden_ids.discard(bid)
        else:
            self._hidden_ids.add(bid)
        if self._on_toggle_visibility is not None:
            self._on_toggle_visibility(bid, now_visible)
        self.set_entries(self._entries, bid)

    def _handle_rename(self) -> None:
        bid = self.current_block_id()
        name = self._rename_edit.text().strip()
        if bid is None or not name:
            return
        self._custom_names[bid] = name
        if self._on_rename is not None:
            self._on_rename(bid, name)
        self.set_entries(self._entries, bid)

    def _emit_reorder(self, front: bool) -> None:
        bid = self.current_block_id()
        if bid is not None and self._on_reorder is not None:
            self._on_reorder(bid, front)

    def _handle_close(self) -> None:
        self.hide()
        if self._on_close is not None:
            self._on_close()
