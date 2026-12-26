# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Hyphenation dialog: configure automatic hyphenation document settings."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import (
    QCheckBox,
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
    "HyphenationDialogHandle",
    "HyphenationDialogOptions",
    "show_hyphenation_dialog",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class HyphenationDialogOptions:
    auto_hyphenation: bool = False
    do_not_hyphenate_caps: bool = False
    hyphenation_zone_px: float | None = None
    consecutive_hyphen_limit: int | None = None
    on_apply: Callable[[bool, bool, float | None, int | None], None]
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class HyphenationDialogHandle:
    shell: DialogShell
    auto_check: QCheckBox
    skip_caps_check: QCheckBox
    zone_spin: QDoubleSpinBox
    limit_spin: QSpinBox


def show_hyphenation_dialog(opts: HyphenationDialogOptions) -> HyphenationDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-hyphenation",
            title="Hyphenation",
            theme=opts.theme,
            min_width=400,
            body_gap=10,
            on_close=opts.on_close,
        )
    )
    body = shell.body_layout

    auto_check = QCheckBox("Automatically hyphenate document")
    auto_check.setChecked(bool(opts.auto_hyphenation))
    body.addWidget(auto_check)

    skip_caps_check = QCheckBox("Do not hyphenate words in CAPS")
    skip_caps_check.setChecked(bool(opts.do_not_hyphenate_caps))
    body.addWidget(skip_caps_check)

    zone_row = QHBoxLayout()
    zone_row.setSpacing(SPACE_SM)
    zone_row.addWidget(QLabel("Hyphenation zone (pt, 0 = default):"))
    zone_spin = QDoubleSpinBox()
    zone_spin.setRange(0.0, 288.0)
    zone_spin.setDecimals(1)
    zone_spin.setSingleStep(2.0)
    zone_pt = (
        round(opts.hyphenation_zone_px * 72.0 / 96.0, 1)
        if opts.hyphenation_zone_px is not None and opts.hyphenation_zone_px > 0
        else 0.0
    )
    zone_spin.setValue(zone_pt)
    zone_spin.setFixedHeight(CTRL_H)
    zone_row.addWidget(zone_spin)
    body.addLayout(zone_row)

    limit_row = QHBoxLayout()
    limit_row.setSpacing(SPACE_SM)
    limit_row.addWidget(QLabel("Limit consecutive hyphens (0 = unlimited):"))
    limit_spin = QSpinBox()
    limit_spin.setRange(0, 20)
    limit_spin.setValue(
        max(0, int(opts.consecutive_hyphen_limit))
        if opts.consecutive_hyphen_limit is not None
        else 0
    )
    limit_spin.setFixedHeight(CTRL_H)
    limit_row.addWidget(limit_spin)
    body.addLayout(limit_row)

    def _sync_enabled(enabled: bool) -> None:
        skip_caps_check.setEnabled(enabled)
        zone_spin.setEnabled(enabled)
        limit_spin.setEnabled(enabled)

    auto_check.toggled.connect(_sync_enabled)
    _sync_enabled(auto_check.isChecked())

    def _apply() -> None:
        zone_val = float(zone_spin.value())
        zone_px = round(zone_val * 96.0 / 72.0, 2) if zone_val > 0 else None
        limit_val = int(limit_spin.value())
        limit = limit_val if limit_val > 0 else None
        opts.on_apply(
            auto_check.isChecked(),
            skip_caps_check.isChecked(),
            zone_px,
            limit,
        )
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
    return HyphenationDialogHandle(
        shell=shell,
        auto_check=auto_check,
        skip_caps_check=skip_caps_check,
        zone_spin=zone_spin,
        limit_spin=limit_spin,
    )
