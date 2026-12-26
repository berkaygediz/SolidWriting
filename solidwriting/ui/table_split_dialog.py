# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table ▸ Split Cells - the Qt dialog.

OOXML's "Split Cells" modal: two spin boxes - ``Number of columns`` and ``Number of rows`` -
between OK and Cancel. ``split_cells_cmd`` keeps a dialog-less default (2 columns, 1 row) for
programmatic callers; this module is the full form, built on the same ``DialogShell`` scaffold
as :mod:`solidwriting.ui.table_sort_dialog` (palette-stamped body labels, ``primary`` OK
button, Cancel beside it, close-first submit). Both the context menu row and the Table tab's
Split Cells button open it through ``show_table_split_dialog``.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QSpinBox

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, colors_for, palette_with
from solidwriting.ui.ui_tokens import accent_button_palette, tokens_for

__all__ = [
    "TableSplitDialogHandle",
    "TableSplitDialogOptions",
    "show_table_split_dialog",
]


def _body_label_hex(theme: ThemeName) -> str:
    """Body-label text, per theme."""
    return colors_for(theme).placeholder_text


def _primary_hex(theme: ThemeName) -> str:
    """Primary button fill, per theme."""
    return tokens_for(theme).accent_fill


@dataclass(frozen=True, slots=True, kw_only=True)
class TableSplitDialogOptions:

    title: str
    on_submit: Callable[[int, int], None]
    # OOXML's own dialog defaults (2 columns x 1 row - the split the bare row
    # would dispatch); a caller that can see the pick's rectangle seeds it.
    initial_columns: int = 2
    initial_rows: int = 1
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class TableSplitDialogHandle:
    """The dialog's live widgets (the sort handle's shape)."""

    shell: DialogShell
    columns_caption: QLabel
    columns_spin: QSpinBox
    rows_caption: QLabel
    rows_spin: QSpinBox
    cancel: QPushButton
    ok: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (``shell.close``)."""
        self.shell.close()


def show_table_split_dialog(o: TableSplitDialogOptions) -> TableSplitDialogHandle:
    theme = o.theme
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-table-split",
            title=o.title,
            width=320,
            min_width=280,
            head_gap=0,
            body_gap=6,
            theme=theme,
        )
    )

    window_text = palette_with(
        theme, {QPalette.ColorRole.WindowText: _body_label_hex(theme)}
    )

    columns_caption = QLabel("Number of columns:")
    columns_caption.setPalette(window_text)
    columns_spin = QSpinBox()
    columns_spin.setObjectName("sw-table-split-columns")
    columns_spin.setRange(1, 63)
    columns_spin.setValue(min(max(1, o.initial_columns), 63))

    rows_caption = QLabel("Number of rows:")
    rows_caption.setPalette(window_text)
    rows_spin = QSpinBox()
    rows_spin.setObjectName("sw-table-split-rows")
    rows_spin.setRange(1, 63)
    rows_spin.setValue(min(max(1, o.initial_rows), 63))

    shell.body_layout.addWidget(columns_caption)
    shell.body_layout.addWidget(columns_spin)
    shell.body_layout.addWidget(rows_caption)
    shell.body_layout.addWidget(rows_spin)

    cancel = QPushButton("Cancel")
    ok = QPushButton("OK")
    ok.setProperty("primary", True)
    ok.setPalette(accent_button_palette(theme))
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(ok)

    def submit() -> None:
        """Close first, then hand the values to the caller."""
        cols = columns_spin.value()
        rows = rows_spin.value()
        shell.close()
        o.on_submit(cols, rows)

    cancel.clicked.connect(shell.close)
    ok.clicked.connect(submit)

    shell.show()
    columns_spin.setFocus()
    return TableSplitDialogHandle(
        shell=shell,
        columns_caption=columns_caption,
        columns_spin=columns_spin,
        rows_caption=rows_caption,
        rows_spin=rows_spin,
        cancel=cancel,
        ok=ok,
    )
