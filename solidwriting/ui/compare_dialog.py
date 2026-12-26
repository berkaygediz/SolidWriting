# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Compare Documents dialog: structural diff preview and Track Changes open."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import (
    QLabel,
    QPlainTextEdit,
    QPushButton,
)

from solidwriting.model.diff import DocumentDiff
from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import style_primary_button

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
        )
    )
    body = shell.body_layout
    s = opts.diff.summary
    summary_text = (
        f"{opts.base_label}  ->  {opts.revised_label}\n"
        f"Blocks: +{s.inserted_blocks} / -{s.deleted_blocks} / ~{s.modified_blocks} "
        f"({s.equal_blocks} equal)   |   "
        f"Words: +{s.word_insertions} / -{s.word_deletions}   |   "
        f"Format: {s.format_changes}   |   Tables: {s.table_cell_changes}"
    )
    summary_label = QLabel(summary_text)
    summary_label.setWordWrap(True)
    body.addWidget(summary_label)

    preview_box = QPlainTextEdit()
    preview_box.setReadOnly(True)
    preview_box.setMinimumHeight(240)
    preview_box.setPlainText(opts.diff.to_markdown())
    body.addWidget(preview_box)

    close_btn = QPushButton("Close")
    close_btn.clicked.connect(shell.close)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(close_btn)

    if opts.on_save_tracked is not None and not opts.diff.identical:
        save_btn = QPushButton("Save Track Changes DOCX\u2026")

        def _save() -> None:
            assert opts.on_save_tracked is not None
            opts.on_save_tracked()

        save_btn.clicked.connect(_save)
        shell.foot_layout.addWidget(save_btn)

    if opts.on_open_tracked is not None and not opts.diff.identical:
        open_btn = QPushButton("Open with Track Changes")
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
