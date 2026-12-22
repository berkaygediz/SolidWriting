# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Columns dialog: configure multi-column section layout (count + spacing)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
)

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import CTRL_H, SPACE_SM, style_primary_button

__all__ = [
    "ColumnsDialogHandle",
    "ColumnsDialogOptions",
    "show_columns_dialog",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class ColumnsDialogOptions:
    initial_count: int = 1
    initial_spacing_px: float = 48.0
    on_apply: Callable[[int, float], None]
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class ColumnsDialogHandle:
    shell: DialogShell
    count_spin: QSpinBox
    spacing_spin: QDoubleSpinBox
    preset_buttons: tuple[QPushButton, QPushButton, QPushButton]


def show_columns_dialog(opts: ColumnsDialogOptions) -> ColumnsDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-columns",
            title="Columns",
            theme=opts.theme,
            min_width=380,
            body_gap=8,
            on_close=opts.on_close,
        )
    )
    body = shell.body_layout
    body.addWidget(QLabel("Presets:"))

    preset_row = QHBoxLayout()
    preset_row.setSpacing(SPACE_SM)
    btns: list[QPushButton] = []
    for n, title in ((1, "One"), (2, "Two"), (3, "Three")):
        btn = QPushButton(f"{title} ({n})")
        btn.setCheckable(True)
        btn.setFixedHeight(36)
        preset_row.addWidget(btn, 1)
        btns.append(btn)
    body.addLayout(preset_row)

    count_row = QHBoxLayout()
    count_row.setSpacing(SPACE_SM)
    count_row.addWidget(QLabel("Number of columns:"))
    count_spin = QSpinBox()
    count_spin.setRange(1, 6)
    count_spin.setValue(max(1, min(6, opts.initial_count)))
    count_spin.setFixedHeight(CTRL_H)
    count_row.addWidget(count_spin)
    body.addLayout(count_row)

    space_row = QHBoxLayout()
    space_row.setSpacing(SPACE_SM)
    space_row.addWidget(QLabel("Spacing between columns (pt):"))
    spacing_spin = QDoubleSpinBox()
    spacing_spin.setRange(0.0, 144.0)
    spacing_spin.setDecimals(1)
    spacing_spin.setSingleStep(3.0)
    spacing_spin.setValue(round(opts.initial_spacing_px * 72.0 / 96.0, 1))
    spacing_spin.setFixedHeight(CTRL_H)
    space_row.addWidget(spacing_spin)
    body.addLayout(space_row)

    def _sync_presets(val: int) -> None:
        for i, btn in enumerate(btns, start=1):
            btn.setChecked(val == i)
        spacing_spin.setEnabled(val > 1)

    for i, btn in enumerate(btns, start=1):
        btn.clicked.connect(lambda _checked=False, n=i: count_spin.setValue(n))
    count_spin.valueChanged.connect(_sync_presets)
    _sync_presets(count_spin.value())

    def _apply() -> None:
        spacing_px = float(spacing_spin.value()) * 96.0 / 72.0
        opts.on_apply(int(count_spin.value()), spacing_px)
        shell.close()

    cancel_btn = QPushButton("Cancel")
    cancel_btn.clicked.connect(shell.close)
    apply_btn = QPushButton("Apply")
    apply_btn.setDefault(True)
    style_primary_button(apply_btn, opts.theme)
    apply_btn.clicked.connect(_apply)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(cancel_btn)
    shell.foot_layout.addWidget(apply_btn)

    pin_text_ink_deep(shell.dialog)
    shell.show()
    return ColumnsDialogHandle(
        shell=shell,
        count_spin=count_spin,
        spacing_spin=spacing_spin,
        preset_buttons=(btns[0], btns[1], btns[2]),
    )
