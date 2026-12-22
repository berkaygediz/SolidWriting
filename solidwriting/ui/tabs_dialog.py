# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Tabs dialog for managing paragraph tab stops (position, alignment, leader)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
)

from solidwriting.model.document import TabAlign, TabLeader, TabStop
from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.mobile_sheet import is_mobile_viewport
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import accent_button_palette

__all__ = [
    "TabsDialogHandle",
    "TabsDialogOptions",
    "show_tabs_dialog",
]

_ALIGN_OPTIONS: tuple[tuple[TabAlign, str], ...] = (
    ("left", "Left"),
    ("center", "Center"),
    ("right", "Right"),
    ("decimal", "Decimal"),
)
_LEADER_OPTIONS: tuple[tuple[TabLeader, str], ...] = (
    ("none", "None"),
    ("dot", "Dots (....)"),
    ("dash", "Dashes (----)"),
    ("underscore", "Underline (____)"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TabsDialogOptions:
    initial_stops: tuple[TabStop, ...]
    on_apply: Callable[[tuple[TabStop, ...]], None]
    unit: Literal["in", "cm", "mm", "pt"] = "in"
    select_index: int | None = None
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class TabsDialogHandle:
    shell: DialogShell
    stops_list: QListWidget
    pos_spin: QDoubleSpinBox
    align_combo: QComboBox
    leader_combo: QComboBox
    add_btn: QPushButton
    remove_btn: QPushButton
    clear_btn: QPushButton
    ok_btn: QPushButton
    cancel_btn: QPushButton

    @property
    def dialog(self) -> QDialog:
        return self.shell.dialog

    def close(self) -> None:
        self.shell.close()


def _px_per_unit(unit: str) -> float:
    if unit == "cm":
        return 96.0 / 2.54
    if unit == "mm":
        return 96.0 / 25.4
    if unit == "pt":
        return 96.0 / 72.0
    return 96.0


def _format_stop(stop: TabStop, unit: str) -> str:
    val = stop.pos_px / _px_per_unit(unit)
    align_label = dict(_ALIGN_OPTIONS).get(stop.align or "left", "Left")
    leader_label = dict(_LEADER_OPTIONS).get(stop.leader or "none", "None")
    if stop.leader and stop.leader != "none":
        return f"{val:.2f} {unit}  ({align_label}, {leader_label})"
    return f"{val:.2f} {unit}  ({align_label})"


def show_tabs_dialog(o: TabsDialogOptions) -> TabsDialogHandle:
    """Open the native Tabs dialog for editing paragraph tab stops."""
    theme = o.theme
    unit = o.unit
    px_scale = _px_per_unit(unit)
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-tabs",
            title="Tabs",
            width=430,
            body_gap=10,
            on_close=o.on_close,
            theme=theme,
        )
    )
    view_w, view_h = dialog_viewport_size(shell.dialog)
    compact = is_mobile_viewport(view_w, view_h, shell.dialog) or 0 < view_w < 480
    shell.body_layout.setContentsMargins(16, 14, 16, 12)

    stops: list[TabStop] = sorted(
        [s for s in o.initial_stops if not s.cleared],
        key=lambda s: s.pos_px,
    )

    pos_row = QHBoxLayout()
    pos_row.setContentsMargins(0, 0, 0, 0)
    pos_row.setSpacing(8)
    if compact:
        pos_row.setDirection(QBoxLayout.Direction.TopToBottom)
    pos_label = QLabel(f"Tab stop position ({unit}):")
    pos_label.setWordWrap(True)
    pos_spin = QDoubleSpinBox()
    pos_spin.setObjectName("sw-tabs-pos")
    pos_spin.setDecimals(2)
    pos_spin.setRange(0.05, 500.0)
    pos_spin.setSingleStep(0.25 if unit == "in" else 1.0)
    pos_spin.setValue(0.5 if unit == "in" else round(48.0 / px_scale, 2))
    pos_spin.setMinimumWidth(96)
    if compact:
        pos_spin.setMinimumWidth(0)
        pos_spin.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    pos_row.addWidget(pos_label)
    pos_row.addWidget(pos_spin, 1)
    shell.body_layout.addLayout(pos_row)

    opt_row = QHBoxLayout()
    opt_row.setContentsMargins(0, 0, 0, 0)
    opt_row.setSpacing(10)
    align_combo = QComboBox()
    align_combo.setObjectName("sw-tabs-align")
    for a_val, a_lbl in _ALIGN_OPTIONS:
        align_combo.addItem(a_lbl, a_val)
    leader_combo = QComboBox()
    leader_combo.setObjectName("sw-tabs-leader")
    for l_val, l_lbl in _LEADER_OPTIONS:
        leader_combo.addItem(l_lbl, l_val)
    if compact:
        opt_row.setDirection(QBoxLayout.Direction.TopToBottom)
        for combo in (align_combo, leader_combo):
            combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(8)
    opt_row.addWidget(QLabel("Alignment:"))
    opt_row.addWidget(align_combo, 1)
    opt_row.addWidget(QLabel("Leader:"))
    opt_row.addWidget(leader_combo, 1)
    shell.body_layout.addLayout(opt_row)

    stops_list = QListWidget()
    stops_list.setObjectName("sw-tabs-list")
    stops_list.setMinimumHeight(130)
    shell.body_layout.addWidget(stops_list, 1)

    act_row = QHBoxLayout()
    act_row.setContentsMargins(0, 0, 0, 0)
    act_row.setSpacing(8)
    add_btn = QPushButton("Set")
    add_btn.setObjectName("sw-tabs-set")
    remove_btn = QPushButton("Clear")
    remove_btn.setObjectName("sw-tabs-clear")
    clear_btn = QPushButton("Clear All")
    clear_btn.setObjectName("sw-tabs-clear-all")
    act_row.addWidget(add_btn)
    act_row.addWidget(remove_btn)
    act_row.addWidget(clear_btn)
    act_row.addStretch(1)
    shell.body_layout.addLayout(act_row)

    def _rebuild_list() -> None:
        stops.sort(key=lambda s: s.pos_px)
        stops_list.clear()
        if not stops:
            empty = QListWidgetItem("No custom tab stops.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            stops_list.addItem(empty)
            return
        for idx, stop in enumerate(stops):
            item = QListWidgetItem(_format_stop(stop, unit))
            item.setData(Qt.ItemDataRole.UserRole, idx)
            stops_list.addItem(item)

    def _on_select(row: int) -> None:
        if 0 <= row < len(stops):
            st = stops[row]
            pos_spin.setValue(round(st.pos_px / px_scale, 2))
            ai = align_combo.findData(st.align or "left")
            if ai >= 0:
                align_combo.setCurrentIndex(ai)
            li = leader_combo.findData(st.leader or "none")
            if li >= 0:
                leader_combo.setCurrentIndex(li)

    def _on_set() -> None:
        pos_px = round(pos_spin.value() * px_scale, 2)
        align = cast(TabAlign, align_combo.currentData() or "left")
        leader = cast(TabLeader, leader_combo.currentData() or "none")
        new_stop = TabStop(
            pos_px=pos_px,
            align=align,
            leader=None if leader == "none" else leader,
        )
        # Replace an existing stop at the same position (within 1px), or add new.
        replaced = False
        for i, existing in enumerate(stops):
            if abs(existing.pos_px - pos_px) < 1.0:
                stops[i] = new_stop
                replaced = True
                break
        if not replaced:
            stops.append(new_stop)
        _rebuild_list()

    def _on_remove() -> None:
        row = stops_list.currentRow()
        if 0 <= row < len(stops):
            stops.pop(row)
            _rebuild_list()

    def _on_clear_all() -> None:
        stops.clear()
        _rebuild_list()

    stops_list.currentRowChanged.connect(_on_select)
    add_btn.clicked.connect(lambda _c=False: _on_set())
    remove_btn.clicked.connect(lambda _c=False: _on_remove())
    clear_btn.clicked.connect(lambda _c=False: _on_clear_all())
    _rebuild_list()
    if o.select_index is not None and 0 <= o.select_index < len(stops):
        stops_list.setCurrentRow(o.select_index)

    cancel_btn = QPushButton("Cancel")
    cancel_btn.setObjectName("sw-tabs-cancel")
    ok_btn = QPushButton("OK")
    ok_btn.setObjectName("sw-tabs-ok")
    ok_btn.setAutoFillBackground(True)
    ok_btn.setPalette(accent_button_palette(theme))

    def _on_ok() -> None:
        o.on_apply(tuple(stops))
        shell.close()

    cancel_btn.clicked.connect(shell.close)
    ok_btn.clicked.connect(lambda _c=False: _on_ok())
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(cancel_btn)
    shell.foot_layout.addWidget(ok_btn)

    pin_text_ink_deep(shell.dialog, theme=theme)
    shell.show()
    pos_spin.setFocus()
    return TabsDialogHandle(
        shell=shell,
        stops_list=stops_list,
        pos_spin=pos_spin,
        align_combo=align_combo,
        leader_combo=leader_combo,
        add_btn=add_btn,
        remove_btn=remove_btn,
        clear_btn=clear_btn,
        ok_btn=ok_btn,
        cancel_btn=cancel_btn,
    )
