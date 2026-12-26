# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Table ▸ Formula - the Qt dialog."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QPushButton,
)

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, colors_for, palette_with
from solidwriting.ui.ui_tokens import accent_button_palette, tokens_for

__all__ = [
    "FORMULA_FUNCTIONS",
    "TableFormulaDialogHandle",
    "TableFormulaDialogOptions",
    "show_table_formula_dialog",
]

# The picker's six formula functions.
FORMULA_FUNCTIONS: tuple[str, ...] = ("AVERAGE", "COUNT", "MAX", "MIN", "PRODUCT", "SUM")


def _body_label_hex(theme: ThemeName) -> str:
    """Body-label text, per theme."""
    return colors_for(theme).placeholder_text


def _primary_hex(theme: ThemeName) -> str:
    """Primary button fill, per theme."""
    return tokens_for(theme).accent_fill


def _ready(text: str) -> bool:
    """OOXML's OK gate: an ``=`` and at least one character after it."""
    trimmed = text.strip()
    return trimmed.startswith("=") and len(trimmed) > 1


@dataclass(frozen=True, slots=True, kw_only=True)
class TableFormulaDialogOptions:

    title: str
    on_submit: Callable[[str], None]
    # What the box opens with - the caller's suggestion (see
    # ``solidwriting.editor.commands.suggested_formula``).
    formula: str = "=SUM(ABOVE)"
    ok_label: str = "OK"
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class TableFormulaDialogHandle:
    """The dialog's live widgets."""

    shell: DialogShell
    formula_edit: QLineEdit
    paste_combo: QComboBox
    cancel: QPushButton
    ok: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Idempotent close (``shell.close``)."""
        self.shell.close()


def show_table_formula_dialog(o: TableFormulaDialogOptions) -> TableFormulaDialogHandle:
    theme = o.theme
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-table-formula",
            title=o.title,
            width=420,
            min_width=340,
            head_gap=0,
            body_gap=6,
            theme=theme,
        )
    )

    window_text = palette_with(
        theme, {QPalette.ColorRole.WindowText: _body_label_hex(theme)}
    )

    formula_caption = QLabel("Formula:")
    formula_caption.setPalette(window_text)
    formula_edit = QLineEdit()
    formula_edit.setObjectName("sw-table-formula-edit")
    formula_edit.setText(o.formula)

    paste_caption = QLabel("Paste function:")
    paste_caption.setPalette(window_text)
    paste_combo = QComboBox()
    paste_combo.setObjectName("sw-table-formula-paste")
    for name in FORMULA_FUNCTIONS:
        paste_combo.addItem(name)
    paste_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)

    shell.body_layout.addWidget(formula_caption)
    shell.body_layout.addWidget(formula_edit)
    shell.body_layout.addWidget(paste_caption)
    shell.body_layout.addWidget(paste_combo)

    cancel = QPushButton("Cancel")
    ok = QPushButton(o.ok_label)
    ok.setProperty("primary", True)
    ok.setPalette(accent_button_palette(theme))
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(ok)

    ok.setEnabled(_ready(formula_edit.text()))

    def on_text_changed(text: str) -> None:
        """Gate OK by the readiness rule - a bare ``=`` never submits."""
        ok.setEnabled(_ready(text))

    def paste_function(index: int) -> None:
        """``paste(name)``: append ``NAME()`` to what is in the box."""
        if index < 0:
            return
        name = paste_combo.itemText(index)
        formula_edit.setText(f"{formula_edit.text()}{name}()")
        formula_edit.setFocus()
        paste_combo.setCurrentIndex(-1)

    def submit() -> None:
        """Close first, then hand the formula to the caller."""
        text = formula_edit.text().strip()
        if not _ready(text):
            return
        shell.close()
        o.on_submit(text)

    formula_edit.textChanged.connect(on_text_changed)
    paste_combo.currentIndexChanged.connect(paste_function)
    cancel.clicked.connect(shell.close)
    ok.clicked.connect(submit)

    shell.show()
    formula_edit.setFocus()
    return TableFormulaDialogHandle(
        shell=shell,
        formula_edit=formula_edit,
        paste_combo=paste_combo,
        cancel=cancel,
        ok=ok,
    )
