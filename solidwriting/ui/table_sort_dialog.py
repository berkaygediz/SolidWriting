# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Table ▸ Sort - the Qt dialog."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
)

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, colors_for, palette_with
from solidwriting.ui.ui_tokens import accent_button_palette, tokens_for

__all__ = [
    "TableSortDialogHandle",
    "TableSortDialogOptions",
    "column_label",
    "show_table_sort_dialog",
]


def column_label(index: int) -> str:
    """OOXML's grid letters: ``0`` → ``A``, ``25`` → ``Z``, ``26`` → ``AA``."""
    n = index
    label = ""
    while True:
        label = chr(ord("A") + (n % 26)) + label
        n = n // 26 - 1
        if n < 0:
            return label


def _body_label_hex(theme: ThemeName) -> str:
    """Body-label text, per theme."""
    return colors_for(theme).placeholder_text


def _primary_hex(theme: ThemeName) -> str:
    """Primary button fill, per theme."""
    return tokens_for(theme).accent_fill


@dataclass(frozen=True, slots=True, kw_only=True)
class TableSortDialogOptions:

    title: str
    # How many columns the table has; the picker is built from this.
    column_count: int
    on_submit: Callable[[int, bool, bool], None]
    initial_column: int = 0
    descending: bool = False
    header: bool = False
    ok_label: str = "Sort"
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class TableSortDialogHandle:
    """The dialog's live widgets."""

    shell: DialogShell
    column_label: QLabel
    column_combo: QComboBox
    ascending: QRadioButton
    descending: QRadioButton
    header: QCheckBox
    cancel: QPushButton
    ok: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (``shell.close``)."""
        self.shell.close()


def show_table_sort_dialog(o: TableSortDialogOptions) -> TableSortDialogHandle:
    theme = o.theme
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-table-sort",
            title=o.title,
            width=380,
            min_width=320,
            head_gap=0,
            body_gap=6,
            theme=theme,
        )
    )

    window_text = palette_with(
        theme, {QPalette.ColorRole.WindowText: _body_label_hex(theme)}
    )

    column_caption = QLabel("Sort by")
    column_caption.setPalette(window_text)
    column_combo = QComboBox()
    column_combo.setObjectName("sw-table-sort-column")
    count = max(1, o.column_count)
    for i in range(count):
        column_combo.addItem(f"Column {column_label(i)}")
    column_combo.setCurrentIndex(min(max(0, o.initial_column), count - 1))

    order_caption = QLabel("Order")
    order_caption.setPalette(window_text)
    ascending = QRadioButton("Ascending (A to Z)")
    descending = QRadioButton("Descending (Z to A)")
    ascending.setChecked(not o.descending)
    descending.setChecked(o.descending)
    order_row = QHBoxLayout()
    order_row.addWidget(ascending)
    order_row.addWidget(descending)

    header = QCheckBox("My table has a header row")
    header.setObjectName("sw-table-sort-header")
    header.setChecked(o.header)

    shell.body_layout.addWidget(column_caption)
    shell.body_layout.addWidget(column_combo)
    shell.body_layout.addWidget(order_caption)
    shell.body_layout.addLayout(order_row)
    shell.body_layout.addWidget(header)

    cancel = QPushButton("Cancel")
    ok = QPushButton(o.ok_label)
    ok.setProperty("primary", True)
    ok.setPalette(accent_button_palette(theme))
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(ok)

    def submit() -> None:
        """Close first, then hand the values to the caller."""
        column = column_combo.currentIndex()
        if column < 0:
            return
        is_descending = descending.isChecked()
        has_header = header.isChecked()
        shell.close()
        o.on_submit(column, is_descending, has_header)

    cancel.clicked.connect(shell.close)
    ok.clicked.connect(submit)

    shell.show()
    column_combo.setFocus()
    return TableSortDialogHandle(
        shell=shell,
        column_label=column_caption,
        column_combo=column_combo,
        ascending=ascending,
        descending=descending,
        header=header,
        cancel=cancel,
        ok=ok,
    )
