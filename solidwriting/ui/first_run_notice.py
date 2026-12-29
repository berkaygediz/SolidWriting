# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Non-blocking first-launch information card (A46)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from solidwriting.ui.i18n import tl
from solidwriting.ui.mobile_sheet import AdaptiveDialog, infer_theme_name
from solidwriting.ui.native_theme import build_palette, pin_text_ink_deep
from solidwriting.ui.preference_store import preference_store

FIRST_RUN_NOTICE_SEEN_KEY = "sw-first-run-notice-seen"

PRIVACY_URL = "https://github.com/berkaygediz/SolidWriting/blob/main/PRIVACY.md"
SUPPORT_URL = "https://github.com/berkaygediz/solidwriting/issues"


def should_show_first_run_notice() -> bool:
    """Return True until the user has dismissed the first-launch card once."""
    return preference_store().get_item(FIRST_RUN_NOTICE_SEEN_KEY) != "1"


def mark_first_run_notice_seen() -> None:
    """Persist that the first-launch card has been shown and dismissed."""
    preference_store().set_item(FIRST_RUN_NOTICE_SEEN_KEY, "1")


class FirstRunNoticeDialog(AdaptiveDialog):
    """Short, dismissible local-processing notice; never blocks editing."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        theme = infer_theme_name(parent)
        self.setObjectName("sw-first-run-notice")
        self.setWindowTitle(tl("Welcome to SolidWriting"))
        self.setAccessibleName(tl("Welcome to SolidWriting"))
        self.setModal(False)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(theme))
        if parent is None or parent.width() >= 520:
            self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)
        heading = QLabel(tl("SolidWriting is ready"))
        heading.setObjectName("sw-first-run-heading")
        heading.setWordWrap(True)
        heading_font = heading.font()
        heading_font.setPixelSize(15)
        heading_font.setWeight(QFont.Weight.DemiBold)
        heading.setFont(heading_font)
        layout.addWidget(heading)

        body = QLabel(
            tl(
                "Documents are processed locally on this device. SolidWriting has zero "
                "telemetry and makes no automatic network requests. Recovery drafts stay "
                "encrypted on your device, and the application source is Apache-2.0 licensed."
            )
        )
        body.setObjectName("sw-first-run-body")
        body.setWordWrap(True)
        layout.addWidget(body)

        links = QLabel(
            f'<a href="{PRIVACY_URL}">{tl("Privacy")}</a> &nbsp;·&nbsp; '
            f'<a href="{SUPPORT_URL}">{tl("Support")}</a>'
        )
        links.setObjectName("sw-first-run-links")
        links.setOpenExternalLinks(True)
        links.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(links)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        dismiss = QPushButton(tl("Got it"))
        dismiss.setObjectName("sw-first-run-notice-dismiss")
        dismiss.setAccessibleName(tl("Got it"))
        dismiss.clicked.connect(self.accept)
        buttons.addWidget(dismiss)
        layout.addLayout(buttons)
        pin_text_ink_deep(self, theme=theme)
        self.configure_mobile_sheet(
            prefix="sw-first-run",
            title=tl("Welcome to SolidWriting"),
            theme=theme,
            on_dismiss=self.reject,
            full_screen=None,
        )

    def accept(self) -> None:
        mark_first_run_notice_seen()
        super().accept()

    def reject(self) -> None:
        mark_first_run_notice_seen()
        super().reject()

    def closeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        mark_first_run_notice_seen()
        super().closeEvent(event)


def maybe_show_first_run_notice(parent: QWidget | None = None) -> FirstRunNoticeDialog | None:
    """Show the card non-modally once; return None after it has been seen."""
    if not should_show_first_run_notice():
        return None
    dialog = FirstRunNoticeDialog(parent)
    dialog.show()
    return dialog


__all__ = [
    "FIRST_RUN_NOTICE_SEEN_KEY",
    "FirstRunNoticeDialog",
    "PRIVACY_URL",
    "SUPPORT_URL",
    "mark_first_run_notice_seen",
    "maybe_show_first_run_notice",
    "should_show_first_run_notice",
]
