# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Compare Documents dialog: structural diff preview and Track Changes open."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from solidwriting.model.diff import DocumentDiff
from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep, scrollbar_stylesheet
from solidwriting.ui.ui_tokens import RADIUS_SM, style_primary_button, tokens_for

__all__ = [
    "CompareDialogHandle",
    "CompareDialogOptions",
    "show_compare_dialog",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class CompareDialogOptions:
    base_label: str
    revised_label: str
    diff: DocumentDiff
    on_open_tracked: Callable[[], None] | None = None
    on_save_tracked: Callable[[], None] | None = None
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class CompareDialogHandle:
    shell: DialogShell
    summary_label: QLabel
    preview_box: QPlainTextEdit


def show_compare_dialog(opts: CompareDialogOptions) -> CompareDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-compare",
            title="Compare Documents",
            theme=opts.theme,
            min_width=520,
            body_gap=8,
            on_close=opts.on_close,
            mobile_fullscreen=True,
        )
    )
    t = tokens_for(opts.theme)
    body = shell.body_layout
    s = opts.diff.summary
    summary_text = (
        f"{opts.base_label}  ->  {opts.revised_label}\n"
        f"Blocks: +{s.inserted_blocks} / -{s.deleted_blocks} / ~{s.modified_blocks} "
        f"({s.equal_blocks} equal)   |   "
        f"Words: +{s.word_insertions} / -{s.word_deletions}   |   "
        f"Format: {s.format_changes}   |   Tables: {s.table_cell_changes}"
    )
    card = QFrame()
    card.setObjectName("sw-compare-summary-card")
    card.setStyleSheet(
        f"QFrame#sw-compare-summary-card {{ background: {t.surface_card}; "
        f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
    )
    clay = QVBoxLayout(card)
    clay.setContentsMargins(10, 8, 10, 8)
    summary_label = QLabel(summary_text, card)
    summary_label.setWordWrap(True)
    clay.addWidget(summary_label)
    body.addWidget(card)

    preview_box = QPlainTextEdit()
    preview_box.setReadOnly(True)
    preview_box.setMinimumHeight(240)
    mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    mono.setPixelSize(12)
    preview_box.setFont(mono)
    preview_box.setStyleSheet(
        f"QPlainTextEdit {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
        f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; padding: 8px; }}"
    )
    preview_box.verticalScrollBar().setStyleSheet(scrollbar_stylesheet(opts.theme))
    install_touch_scroll(preview_box, vertical=True, horizontal=False)
    preview_box.setPlainText(opts.diff.to_markdown())
    body.addWidget(preview_box, 1)

    close_btn = QPushButton("Close")
    close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    close_btn.clicked.connect(shell.close)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(close_btn)

    if opts.on_save_tracked is not None and not opts.diff.identical:
        save_btn = QPushButton("Save Track Changes DOCX\u2026")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        def _save() -> None:
            assert opts.on_save_tracked is not None
            opts.on_save_tracked()

        save_btn.clicked.connect(_save)
        shell.foot_layout.addWidget(save_btn)

    if opts.on_open_tracked is not None and not opts.diff.identical:
        open_btn = QPushButton("Open with Track Changes")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setDefault(True)
        style_primary_button(open_btn, opts.theme)

        def _open() -> None:
            assert opts.on_open_tracked is not None
            opts.on_open_tracked()
            shell.close()

        open_btn.clicked.connect(_open)
        shell.foot_layout.addWidget(open_btn)

    pin_text_ink_deep(shell.dialog)
    shell.show()
    return CompareDialogHandle(
        shell=shell,
        summary_label=summary_label,
        preview_box=preview_box,
    )
