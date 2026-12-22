# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Live text and folder preferences inside category pages."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.i18n import tl
from solidwriting.ui.settings_support import (
    create_directory,
    open_directory,
    resolve_directory_path,
)


@dataclass(frozen=True, slots=True)
class TextPreference:
    key: str
    label: str
    directory: bool = False
    multiline: bool = False
    max_length: int | None = None
    folder_actions: bool = False


class SettingsFields(QWidget):
    def __init__(
        self,
        specs: tuple[TextPreference, ...],
        read: Callable[[str, str], str],
        write: Callable[[str, str], None],
        *,
        margins: tuple[int, int, int, int] | None = None,
    ) -> None:
        super().__init__()
        form = QFormLayout(self)
        if margins is not None:
            form.setContentsMargins(*margins)
        self._read = read
        self._write = write
        self._fields: dict[str, QLineEdit | QPlainTextEdit] = {}
        self._timers: dict[str, QTimer] = {}
        self._folder_controls: dict[str, tuple[QLabel, QPushButton, QPushButton]] = {}
        for spec in specs:
            editor: QLineEdit | QPlainTextEdit
            row = QWidget(self)
            if spec.multiline:
                editor = QPlainTextEdit(self)
                editor.setMaximumHeight(56)
                editor.setPlaceholderText(tl("One word per line or comma-separated"))
                self._fields[spec.key] = editor
                editor.setObjectName(spec.key)
                editor.setAccessibleName(spec.label)
                col = QVBoxLayout(row)
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(6)
                entry_bar = QHBoxLayout()
                entry_bar.setContentsMargins(0, 0, 0, 0)
                entry_bar.setSpacing(6)
                word_input = QLineEdit(row)
                word_input.setObjectName(f"{spec.key}-entry")
                word_input.setPlaceholderText(tl("Add word..."))
                word_input.setClearButtonEnabled(True)
                word_input.setFixedHeight(26)
                add_btn = QPushButton(tl("Add"), row)
                add_btn.setObjectName("sw-set-folder")
                add_btn.setProperty("swSettingsBtn", "true")
                add_btn.setFixedHeight(26)
                clear_btn = QPushButton(tl("Clear"), row)
                clear_btn.setObjectName("sw-set-folder")
                clear_btn.setProperty("swSettingsBtn", "true")
                clear_btn.setFixedHeight(26)

                def _add_word(
                    _checked: bool = False,
                    inp: QLineEdit = word_input,
                    ed: QPlainTextEdit = editor,
                    key: str = spec.key,
                ) -> None:
                    word = inp.text().strip()
                    if not word:
                        return
                    existing = [w.strip() for w in ed.toPlainText().splitlines() if w.strip()]
                    if word not in existing:
                        existing.append(word)
                        ed.setPlainText("\n".join(existing))
                        self._commit(key)
                    inp.clear()

                def _clear_words(
                    _checked: bool = False,
                    ed: QPlainTextEdit = editor,
                    key: str = spec.key,
                ) -> None:
                    ed.clear()
                    self._commit(key)

                word_input.returnPressed.connect(_add_word)
                add_btn.clicked.connect(_add_word)
                clear_btn.clicked.connect(_clear_words)
                entry_bar.addWidget(word_input, 1)
                entry_bar.addWidget(add_btn)
                entry_bar.addWidget(clear_btn)
                col.addLayout(entry_bar)
                col.addWidget(editor)
            elif spec.directory and spec.folder_actions:
                editor = QLineEdit(self)
                editor.setClearButtonEnabled(True)
                if spec.max_length is not None:
                    editor.setMaxLength(spec.max_length)
                editor.setMinimumWidth(0)
                self._fields[spec.key] = editor
                editor.setObjectName(spec.key)
                editor.setAccessibleName(spec.label)
                col = QVBoxLayout(row)
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(6)
                top_row = QHBoxLayout()
                top_row.setContentsMargins(0, 0, 0, 0)
                top_row.setSpacing(6)
                top_row.addWidget(editor, 1)
                browse = QPushButton(tl("Browse…"), row)
                browse.setObjectName("sw-set-folder")
                browse.setProperty("swSettingsBtn", "true")
                browse.setFixedHeight(28)
                browse.clicked.connect(
                    lambda _checked=False, field=spec.key: self._browse(field)
                )
                top_row.addWidget(browse)
                col.addLayout(top_row)
                action_row = QHBoxLayout()
                action_row.setContentsMargins(0, 0, 0, 0)
                action_row.setSpacing(6)
                action_row.setProperty("sw-keep-horizontal", True)
                resolved = QLabel(row)
                resolved.setObjectName(f"{spec.key}-resolved")
                resolved.setProperty("role", "folder-status")
                resolved.setWordWrap(True)
                resolved.setMinimumWidth(0)
                create_btn = QPushButton(tl("Create Folder"), row)
                create_btn.setObjectName(f"{spec.key}-create")
                create_btn.setProperty("swSettingsBtn", "true")
                create_btn.setFixedHeight(26)
                open_btn = QPushButton(tl("Open Folder"), row)
                open_btn.setObjectName(f"{spec.key}-open")
                open_btn.setProperty("swSettingsBtn", "true")
                open_btn.setFixedHeight(26)
                create_btn.clicked.connect(
                    lambda _checked=False, key=spec.key: self._create_folder(key)
                )
                open_btn.clicked.connect(
                    lambda _checked=False, key=spec.key: self._open_folder(key)
                )
                action_row.addWidget(resolved, 1)
                action_row.addWidget(create_btn)
                action_row.addWidget(open_btn)
                col.addLayout(action_row)
                self._folder_controls[spec.key] = (resolved, create_btn, open_btn)
                editor.textChanged.connect(
                    lambda *_, key=spec.key: self._sync_folder_actions(key)
                )
            else:
                editor = QLineEdit(self)
                editor.setClearButtonEnabled(True)
                if spec.max_length is not None:
                    editor.setMaxLength(spec.max_length)
                self._fields[spec.key] = editor
                editor.setObjectName(spec.key)
                editor.setAccessibleName(spec.label)
                layout = QHBoxLayout(row)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.addWidget(editor, 1)
                if spec.directory:
                    browse = QPushButton(tl("Browse…"), row)
                    browse.setObjectName("sw-set-folder")
                    browse.setProperty("swSettingsBtn", "true")
                    browse.setFixedHeight(28)
                    browse.clicked.connect(
                        lambda _checked=False, field=spec.key: self._browse(field)
                    )
                    layout.addWidget(browse)
            form.addRow(spec.label, row)
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(250)
            timer.timeout.connect(lambda key=spec.key: self._commit(key))
            self._timers[spec.key] = timer
            editor.textChanged.connect(lambda *_, clock=timer: clock.start())
            if isinstance(editor, QLineEdit):
                editor.editingFinished.connect(lambda key=spec.key: self._commit(key))
        self.refresh_values()

    def _text(self, key: str) -> str:
        field = self._fields[key]
        raw = field.text() if isinstance(field, QLineEdit) else field.toPlainText()
        return raw.strip()

    def _commit(self, key: str) -> None:
        self._timers[key].stop()
        self._write(key, self._text(key))
        if key in self._folder_controls:
            self._sync_folder_actions(key)

    def _browse(self, key: str) -> None:
        field = self._fields[key]
        if isinstance(field, QLineEdit):
            directory = QFileDialog.getExistingDirectory(self, field.accessibleName(), field.text())
            if directory:
                field.setText(directory)
                self._commit(key)

    def _sync_folder_actions(self, key: str, feedback: str | None = None) -> None:
        controls = self._folder_controls.get(key)
        if controls is None:
            return
        resolved, create_btn, open_btn = controls
        path = resolve_directory_path(self._text(key))
        if feedback is not None:
            resolved.setText(feedback)
        elif path is None:
            resolved.setText(tl("No folder selected."))
        elif path.exists():
            if path.is_dir():
                resolved.setText(f"{tl('Resolved folder')}: {path}")
            else:
                resolved.setText(f"{tl('Path is not a folder')}: {path}")
        else:
            resolved.setText(f"{tl('Folder not created yet')}: {path}")
        resolved.setToolTip(str(path) if path is not None else "")
        create_btn.setEnabled(path is not None and not path.exists())
        open_btn.setEnabled(path is not None and path.is_dir())

    def _create_folder(self, key: str) -> None:
        self._commit(key)
        path = resolve_directory_path(self._text(key))
        if path is None:
            return
        try:
            create_directory(path)
        except OSError as exc:
            self._sync_folder_actions(key, tl("Could not create folder: {error}").format(error=exc))
            return
        self._sync_folder_actions(key)

    def _open_folder(self, key: str) -> None:
        self._commit(key)
        path = resolve_directory_path(self._text(key))
        if path is None:
            return
        if not path.is_dir():
            try:
                create_directory(path)
            except OSError as exc:
                self._sync_folder_actions(
                    key, tl("Could not create folder: {error}").format(error=exc)
                )
                return
        if not open_directory(path):
            self._sync_folder_actions(key, tl("Could not open folder: {path}").format(path=path))
            return
        self._sync_folder_actions(key)

    def reset_defaults(self) -> None:
        for key in self._fields:
            self._timers[key].stop()
            self._write(key, "")
        self.refresh_values()

    def flush(self) -> None:
        for key, timer in self._timers.items():
            if timer.isActive():
                self._commit(key)

    def refresh_values(self) -> None:
        for key, field in self._fields.items():
            if self._timers[key].isActive():
                continue
            value = self._read(key, "")
            with QSignalBlocker(field):
                if isinstance(field, QLineEdit):
                    field.setText(value)
                else:
                    field.setPlainText(value)
            if key in self._folder_controls:
                self._sync_folder_actions(key)
