# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The shared single-line input dialog and its error state."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, colors_for, palette_with, pin_text_ink_deep
from solidwriting.ui.ui_tokens import accent_button_palette, style_primary_button, tokens_for

__all__ = ["InputDialogHandle", "InputDialogOptions", "show_input_dialog"]

_next_field_id = 0


def _label_hex(theme: ThemeName) -> str:
    """Body-label text, per theme."""
    return colors_for(theme).placeholder_text


def _primary_hex(theme: ThemeName) -> str:
    """Primary button fill, per theme."""
    return tokens_for(theme).accent_fill


@dataclass(frozen=True, slots=True, kw_only=True)
class InputDialogOptions:

    title: str
    label: str
    on_submit: Callable[[str], None]
    initial: str = ""
    placeholder: str | None = None
    ok_label: str = "OK"
    validate: Callable[[str], str | None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class InputDialogHandle:

    shell: DialogShell
    label: QLabel
    input: QLineEdit
    err: QLabel
    cancel: QPushButton
    ok: QPushButton

    @property
    def dialog(self) -> QDialog:
        """The modal dialog (``shell.dialog``)."""
        return self.shell.dialog

    def close(self) -> None:
        """Close the dialog once; repeated calls are no-ops."""
        self.shell.close()


def show_input_dialog(o: InputDialogOptions) -> InputDialogHandle:
    global _next_field_id

    theme = o.theme
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-input",
            title=o.title,
            width=420,
            min_width=320,
            head_gap=0,
            body_gap=5,
            theme=theme,
        )
    )

    label = QLabel(o.label)
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: _label_hex(theme)}))
    line_edit = QLineEdit(o.initial)
    line_edit.setObjectName(f"sw-input-field-{_next_field_id}")
    _next_field_id += 1
    if o.placeholder:
        line_edit.setPlaceholderText(o.placeholder)
    err = QLabel()
    err.setObjectName("sw-input-err")
    err.setMinimumHeight(15)  # min-height rule of the dialog design
    err.setPalette(
        palette_with(theme, {QPalette.ColorRole.WindowText: tokens_for(theme).danger_ink})
    )
    err.setText("")
    shell.body_layout.addWidget(label)
    shell.body_layout.addWidget(line_edit)
    shell.body_layout.addWidget(err)

    tok = tokens_for(theme)
    line_edit.setStyleSheet(
        f"QLineEdit {{ background: {tok.surface_card}; color: {tok.ink_primary}; "
        f"border: 1px solid {tok.border_strong}; border-radius: 6px; padding: 6px 10px; }}"
        f"QLineEdit:focus {{ border-color: {tok.accent_fill}; }}"
    )
    cancel = QPushButton("Cancel")
    cancel.setCursor(Qt.CursorShape.PointingHandCursor)
    cancel.setStyleSheet(
        f"QPushButton {{ background: {tok.surface_card}; color: {tok.ink_primary}; "
        f"border: 1px solid {tok.border_strong}; border-radius: 6px; padding: 5px 14px; }}"
        f"QPushButton:hover {{ background: {tok.surface_hover}; border-color: {tok.accent_fill}; }}"
    )
    ok = QPushButton(o.ok_label)
    ok.setProperty("primary", True)
    ok.setCursor(Qt.CursorShape.PointingHandCursor)
    ok.setPalette(accent_button_palette(theme))
    style_primary_button(ok, theme)
    shell.foot_layout.addWidget(cancel)
    shell.foot_layout.addWidget(ok)

    def validate_now() -> str | None:
        """Validate the field, show the error, and gate the OK button."""
        msg = o.validate(line_edit.text()) if o.validate else None
        err.setText(msg or "")
        # The flag stays a structural marker: the dialog design's red border
        # (``input.invalid``) has no palette role, so it paints nothing now.
        if msg:
            line_edit.setProperty("invalid", True)
        else:
            line_edit.setProperty("invalid", False)
        ok.setEnabled(msg is None)
        return msg

    def submit() -> None:
        """Close first, then hand the value to the caller."""
        if validate_now() is not None:
            return
        value = line_edit.text()
        shell.close()
        o.on_submit(value)

    line_edit.textChanged.connect(lambda _text: validate_now())
    line_edit.returnPressed.connect(submit)
    cancel.clicked.connect(shell.close)
    ok.clicked.connect(submit)
    validate_now()

    pin_text_ink_deep(shell.dialog, theme=theme)
    shell.show()
    line_edit.setFocus()  
    line_edit.selectAll()
    return InputDialogHandle(
        shell=shell, label=label, input=line_edit, err=err, cancel=cancel, ok=ok
    )
