# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""User-initiated diagnostics preview and local redacted zip export (A48)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.diagnostics_export import (
    DiagnosticPreview,
    build_preview,
    write_preview_zip,
)
from solidwriting.ui.i18n import tl
from solidwriting.ui.mobile_sheet import (
    AdaptiveDialog,
    dialog_viewport_bounds,
    infer_theme_name,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import build_palette, pin_text_ink_deep
from solidwriting.ui.responsive import clamp_dialog_size


class DiagnosticsPreviewDialog(AdaptiveDialog):
    """Show a redacted preview before the user writes a local diagnostics zip."""

    def __init__(
        self,
        preview: DiagnosticPreview,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.preview = preview
        self.exported_path: Path | None = None
        theme = infer_theme_name(parent)
        self.setObjectName("sw-diagnostics-preview")
        self.setWindowTitle(tl("Export Diagnostics"))
        self.setAccessibleName(tl("Export Diagnostics"))
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(theme))
        bounds = dialog_viewport_bounds(self)
        mobile = is_mobile_viewport(bounds[2], bounds[3], self)
        if not mobile:
            cw, ch = clamp_dialog_size(720, 480, bounds[2], bounds[3])
            self.setMinimumSize(cw, ch)
        else:
            self.setMinimumSize(240, 180)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        note = QLabel(
            tl(
                "Review the redacted diagnostics below. The zip is created locally and is "
                "never uploaded automatically."
            )
        )
        note.setObjectName("sw-diagnostics-preview-note")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.text_edit = QPlainTextEdit(self)
        self.text_edit.setObjectName("sw-diagnostics-preview-text")
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if mobile
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.text_edit.setMinimumHeight(160)
        self.text_edit.setPlainText(self.preview.summary_text())
        self.text_edit.setPalette(build_palette(theme))
        layout.addWidget(self.text_edit, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(tl("Cancel"))
        cancel.setObjectName("sw-diagnostics-cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QPushButton(tl("Save Redacted Zip..."))
        save.setObjectName("sw-diagnostics-save-zip")
        save.clicked.connect(self.choose_and_save)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        pin_text_ink_deep(self, theme=theme)
        self.configure_mobile_sheet(
            prefix="sw-diagnostics",
            title=tl("Export Diagnostics"),
            theme=theme,
            on_dismiss=self.reject,
            full_screen=True,
        )

    def save_to(self, destination: Path) -> Path:
        self.exported_path = write_preview_zip(self.preview, destination)
        return self.exported_path

    def choose_and_save(self) -> None:
        selected, _filter = QFileDialog.getSaveFileName(
            self,
            tl("Save Redacted Diagnostics Zip"),
            "solidwriting-diagnostics.zip",
            "Zip archives (*.zip)",
        )
        if not selected:
            return
        try:
            path = self.save_to(Path(selected))
        except OSError as error:
            QMessageBox.warning(self, tl("Export Diagnostics"), str(error))
            return
        QMessageBox.information(
            self,
            tl("Export Diagnostics"),
            tl("Saved redacted diagnostics to {path}").format(path=path),
        )
        self.accept()


def open_diagnostics_preview_dialog(
    parent: QWidget | None = None,
    *,
    paths: list[Path] | None = None,
) -> DiagnosticsPreviewDialog:
    """Build the redacted preview and show it for user review/export."""
    dialog = DiagnosticsPreviewDialog(build_preview(paths), parent)
    return dialog


__all__ = ["DiagnosticsPreviewDialog", "open_diagnostics_preview_dialog"]
