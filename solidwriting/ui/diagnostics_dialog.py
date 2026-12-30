# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""User-initiated diagnostics preview and local redacted zip export (A48)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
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
    install_touch_scroll,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import (
    build_palette,
    colors_for,
    pin_text_ink_deep,
    resolve_theme_name,
    scrollbar_stylesheet,
)
from solidwriting.ui.responsive import clamp_dialog_size
from solidwriting.ui.ui_tokens import (
    FONT_BODY,
    FONT_CAPTION,
    FONT_HEADING,
    RADIUS_SM,
    style_primary_button,
    tokens_for,
)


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
        theme = resolve_theme_name(infer_theme_name(parent))
        self._theme = theme
        t = tokens_for(theme)
        self.setObjectName("sw-diagnostics-preview")
        self.setWindowTitle(tl("Export Diagnostics"))
        self.setAccessibleName(tl("Export Diagnostics"))
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(theme))
        bounds = dialog_viewport_bounds(self)
        mobile = is_mobile_viewport(bounds[2], bounds[3], self)
        if not mobile:
            cw, ch = clamp_dialog_size(740, 520, bounds[2], bounds[3])
            self.setMinimumSize(320, 340)
            self.resize(cw, ch)
        else:
            self.setMinimumSize(240, 200)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body_host = QWidget(self)
        body_host.setObjectName("sw-diagnostics-body")
        body_layout = QVBoxLayout(body_host)
        body_layout.setContentsMargins(16 if not mobile else 12, 12, 16 if not mobile else 12, 10)
        body_layout.setSpacing(10)

        summary_card = QFrame(body_host)
        summary_card.setObjectName("sw-diagnostics-summary-card")
        summary_card.setStyleSheet(
            f"QFrame#sw-diagnostics-summary-card {{ background: {t.surface_card}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        )
        sc_lay = QVBoxLayout(summary_card)
        sc_lay.setContentsMargins(12, 10, 12, 10)
        sc_lay.setSpacing(4)

        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(8)
        heading = QLabel(tl("Redacted Diagnostics Package"), summary_card)
        hf = heading.font()
        hf.setPixelSize(FONT_HEADING)
        hf.setWeight(QFont.Weight.DemiBold)
        heading.setFont(hf)
        heading.setWordWrap(True)
        heading.setMinimumWidth(0)
        head_row.addWidget(heading, 1)

        total_bytes = sum(len(entry.sanitized_text.encode("utf-8")) for entry in preview.entries)
        badge_text = (
            tl("{count} log file(s) · {kb:.1f} KB").format(
                count=len(preview.entries), kb=max(0.1, total_bytes / 1024.0)
            )
            if preview.entries
            else tl("System summary only")
        )
        badge = QLabel(badge_text, summary_card)
        badge.setObjectName("sw-diagnostics-badge")
        badge.setStyleSheet(
            f"QLabel#sw-diagnostics-badge {{ background: {t.accent_subtle}; "
            f"color: {t.accent_text}; border-radius: 4px; padding: 2px 8px; "
            f"font-size: {FONT_CAPTION}px; font-weight: 600; }}"
        )
        head_row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        sc_lay.addLayout(head_row)

        note = QLabel(
            tl(
                "Review the redacted diagnostics below. Personal paths, usernames, emails "
                "and private IPs are stripped automatically. The zip is written locally and "
                "is never uploaded."
            ),
            summary_card,
        )
        note.setObjectName("sw-diagnostics-preview-note")
        note.setWordWrap(True)
        note.setMinimumWidth(0)
        note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        nf = note.font()
        nf.setPixelSize(FONT_BODY)
        note.setFont(nf)
        sc_lay.addWidget(note)

        if not preview.entries:
            empty_hint = QLabel(
                tl(
                    "No diagnostic log files were captured yet. "
                    "Set SW_DIAG=1 before launching to record detailed runtime logs."
                ),
                summary_card,
            )
            empty_hint.setObjectName("sw-diagnostics-empty-hint")
            empty_hint.setWordWrap(True)
            empty_hint.setMinimumWidth(0)
            empty_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            empty_hint.setStyleSheet(
                f"color: {t.ink_muted}; font-size: {FONT_CAPTION}px;"
            )
            sc_lay.addWidget(empty_hint)
        body_layout.addWidget(summary_card)

        self.text_edit = QPlainTextEdit(body_host)
        self.text_edit.setObjectName("sw-diagnostics-preview-text")
        self.text_edit.setReadOnly(True)
        self.text_edit.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if mobile
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        mono.setPixelSize(FONT_CAPTION)
        self.text_edit.setFont(mono)
        self.text_edit.setMinimumHeight(180)
        self.text_edit.setPlainText(self.preview.summary_text())
        self.text_edit.setPalette(build_palette(theme))
        base_bg = colors_for(theme).base
        self.text_edit.setStyleSheet(
            f"QPlainTextEdit#sw-diagnostics-preview-text {{ background: {base_bg}; "
            f"color: {t.ink_primary}; border: 1px solid {t.border_subtle}; "
            f"border-radius: {RADIUS_SM}px; padding: 10px; }}"
        )
        sb = scrollbar_stylesheet(theme)
        self.text_edit.verticalScrollBar().setStyleSheet(sb)
        self.text_edit.horizontalScrollBar().setStyleSheet(sb)
        install_touch_scroll(self.text_edit, horizontal=not mobile, vertical=True)
        body_layout.addWidget(self.text_edit, 1)

        self._status = QLabel("", body_host)
        self._status.setObjectName("sw-diagnostics-status")
        self._status.setWordWrap(True)
        self._status.setVisible(False)
        body_layout.addWidget(self._status)
        root.addWidget(body_host, 1)

        footer = QFrame(self)
        footer.setObjectName("sw-diagnostics-footer")
        footer.setStyleSheet(
            f"QFrame#sw-diagnostics-footer {{ background: {t.surface_window}; "
            f"border-top: 1px solid {t.border_subtle}; }}"
        )
        foot_lay = QHBoxLayout(footer)
        foot_lay.setContentsMargins(16 if not mobile else 12, 8, 16 if not mobile else 12, 10)
        foot_lay.setSpacing(8)

        sec_qss = (
            f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 6px 12px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {t.surface_hover}; }}"
        )
        btn_h = 44 if mobile else 34

        self.copy_button = QPushButton(tl("Copy"), footer)
        self.copy_button.setObjectName("sw-diagnostics-copy")
        self.copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_button.setMinimumHeight(btn_h)
        self.copy_button.setStyleSheet(sec_qss)
        self.copy_button.clicked.connect(self._copy_preview)
        foot_lay.addWidget(self.copy_button)

        if not mobile:
            foot_lay.addStretch(1)

        cancel = QPushButton(tl("Cancel"), footer)
        cancel.setObjectName("sw-diagnostics-cancel")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setMinimumHeight(btn_h)
        cancel.setStyleSheet(sec_qss)
        cancel.clicked.connect(self.reject)
        foot_lay.addWidget(cancel)

        save = QPushButton(tl("Save Redacted Zip..."), footer)
        save.setObjectName("sw-diagnostics-save-zip")
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.setMinimumHeight(btn_h)
        save.clicked.connect(self.choose_and_save)
        foot_lay.addWidget(save, 1 if mobile else 0)

        root.addWidget(footer, 0)
        pin_text_ink_deep(self, theme=theme)
        style_primary_button(save, theme)
        self.configure_mobile_sheet(
            prefix="sw-diagnostics",
            title=tl("Export Diagnostics"),
            theme=theme,
            on_dismiss=self.reject,
            full_screen=True,
            root_layout=body_layout,
        )

    def _set_status(self, message: str, *, error: bool = False) -> None:
        t = tokens_for(self._theme)
        self._status.setStyleSheet(
            f"color: {t.danger_ink if error else t.accent_text}; "
            f"font-size: {FONT_CAPTION}px; font-weight: 600;"
        )
        self._status.setText(message)
        self._status.setVisible(bool(message))

    def _copy_preview(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.text_edit.toPlainText())
            self._set_status(tl("Diagnostics preview copied to clipboard."))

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
            self._set_status(str(error), error=True)
            return
        self._set_status(tl("Saved redacted diagnostics to {path}").format(path=path))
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
