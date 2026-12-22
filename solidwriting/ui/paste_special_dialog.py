# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Paste Special dialog: choose Formatted Content or Unformatted Plain Text."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QPushButton

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import style_primary_button

__all__ = [
    "PasteMode",
    "PasteSpecialDialogHandle",
    "PasteSpecialDialogOptions",
    "show_paste_special_dialog",
]

PasteMode = Literal["formatted", "plain"]


@dataclass(frozen=True, slots=True, kw_only=True)
class PasteSpecialDialogOptions:
    on_paste: Callable[[PasteMode], None]
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class PasteSpecialDialogHandle:
    shell: DialogShell
    mode_list: QListWidget


def show_paste_special_dialog(opts: PasteSpecialDialogOptions) -> PasteSpecialDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-paste-special",
            title="Paste Special",
            theme=opts.theme,
            min_width=380,
            body_gap=8,
            on_close=opts.on_close,
        )
    )
    body = shell.body_layout
    body.addWidget(QLabel("Paste as:"))

    mode_list = QListWidget()
    mode_list.setMinimumHeight(90)
    it_fmt = QListWidgetItem("Formatted Content (Keep source formatting)")
    it_fmt.setData(256, "formatted")
    it_plain = QListWidgetItem("Unformatted Text (Match destination style)")
    it_plain.setData(256, "plain")
    mode_list.addItem(it_fmt)
    mode_list.addItem(it_plain)
    mode_list.setCurrentRow(1)
    body.addWidget(mode_list)

    def _apply() -> None:
        cur = mode_list.currentItem()
        mode: PasteMode = "plain" if cur is None else cur.data(256)
        opts.on_paste(mode)
        shell.close()

    cancel_btn = QPushButton("Cancel")
    cancel_btn.clicked.connect(shell.close)
    paste_btn = QPushButton("Paste")
    paste_btn.setDefault(True)
    style_primary_button(paste_btn, opts.theme)
    paste_btn.clicked.connect(_apply)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(cancel_btn)
    shell.foot_layout.addWidget(paste_btn)

    mode_list.itemDoubleClicked.connect(lambda _it: _apply())

    pin_text_ink_deep(shell.dialog)
    shell.show()
    mode_list.setFocus()
    return PasteSpecialDialogHandle(shell=shell, mode_list=mode_list)
