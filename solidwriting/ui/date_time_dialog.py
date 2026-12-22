# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Date & Time dialog: insert formatted date/time as static text or live field."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from PySide6.QtWidgets import QCheckBox, QLabel, QListWidget, QListWidgetItem, QPushButton

from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    WrappingCheckBox,
    create_dialog_shell,
)
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import style_primary_button

__all__ = [
    "DateTimeDialogHandle",
    "DateTimeDialogOptions",
    "show_date_time_dialog",
]

_FORMAT_SPECS: tuple[tuple[str, str], ...] = (
    ("%Y-%m-%d", "yyyy-MM-dd"),
    ("%B %d, %Y", "MMMM d, yyyy"),
    ("%d %B %Y", "d MMMM yyyy"),
    ("%m/%d/%Y", "MM/dd/yyyy"),
    ("%d.%m.%Y", "dd.MM.yyyy"),
    ("%A, %B %d, %Y", "dddd, MMMM d, yyyy"),
    ("%Y-%m-%d %H:%M", "yyyy-MM-dd HH:mm"),
    ("%H:%M", "HH:mm"),
    ("%I:%M %p", "h:mm AM/PM"),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class DateTimeDialogOptions:
    on_insert: Callable[[str, str, bool], None]
    on_close: Callable[[], None] | None = None
    now: datetime | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class DateTimeDialogHandle:
    shell: DialogShell
    format_list: QListWidget
    update_check: QCheckBox


def show_date_time_dialog(opts: DateTimeDialogOptions) -> DateTimeDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-datetime",
            title="Date & Time",
            theme=opts.theme,
            min_width=380,
            body_gap=8,
            on_close=opts.on_close,
        )
    )
    body = shell.body_layout
    body.addWidget(QLabel("Available formats:"))

    now = opts.now or datetime.now()
    format_list = QListWidget()
    format_list.setMinimumHeight(180)
    for py_fmt, ooxml_fmt in _FORMAT_SPECS:
        rendered = now.strftime(py_fmt)
        it = QListWidgetItem(rendered)
        it.setData(256, (rendered, ooxml_fmt))
        format_list.addItem(it)
    format_list.setCurrentRow(0)
    body.addWidget(format_list)

    update_check = WrappingCheckBox("Update automatically (insert as DATE field)")
    body.addWidget(update_check)

    def _apply() -> None:
        cur = format_list.currentItem()
        if cur is None:
            return
        rendered, ooxml_fmt = cur.data(256)
        opts.on_insert(str(rendered), str(ooxml_fmt), bool(update_check.isChecked()))
        shell.close()

    cancel_btn = QPushButton("Cancel")
    cancel_btn.clicked.connect(shell.close)
    insert_btn = QPushButton("Insert")
    insert_btn.setDefault(True)
    style_primary_button(insert_btn, opts.theme)
    insert_btn.clicked.connect(_apply)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(cancel_btn)
    shell.foot_layout.addWidget(insert_btn)

    format_list.itemDoubleClicked.connect(lambda _it: _apply())

    pin_text_ink_deep(shell.dialog)
    shell.show()
    format_list.setFocus()
    return DateTimeDialogHandle(
        shell=shell,
        format_list=format_list,
        update_check=update_check,
    )
