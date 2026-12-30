# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Bookmarks dialog: add, jump to, and delete document bookmarks."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
)

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import (
    ThemeName,
    palette_with,
    pin_text_ink_deep,
    scrollbar_stylesheet,
)
from solidwriting.ui.ui_tokens import CTRL_H, RADIUS_SM, SPACE_SM, style_primary_button, tokens_for

__all__ = [
    "BookmarksDialogHandle",
    "BookmarksDialogOptions",
    "show_bookmarks_dialog",
]

_VALID_BOOKMARK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,39}$")


@dataclass(frozen=True, slots=True, kw_only=True)
class BookmarksDialogOptions:
    bookmarks: tuple[str, ...]
    on_add: Callable[[str], None]
    on_go_to: Callable[[str], None]
    on_delete: Callable[[str], None]
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class BookmarksDialogHandle:
    shell: DialogShell
    name_input: QLineEdit
    bookmark_list: QListWidget
    add_btn: QPushButton
    goto_btn: QPushButton
    delete_btn: QPushButton


def show_bookmarks_dialog(opts: BookmarksDialogOptions) -> BookmarksDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-bookmarks",
            title="Bookmarks",
            theme=opts.theme,
            min_width=400,
            body_gap=8,
            on_close=opts.on_close,
            mobile_fullscreen=True,
        )
    )
    body = shell.body_layout

    name_caption = QLabel("Bookmark name (letters, digits, underscores):")
    name_caption.setWordWrap(True)
    body.addWidget(name_caption)
    add_row = QHBoxLayout()
    add_row.setSpacing(SPACE_SM)
    name_input = QLineEdit()
    name_input.setPlaceholderText("e.g. Executive_Summary")
    name_input.setFixedHeight(CTRL_H)
    add_btn = QPushButton("Add")
    add_btn.setFixedHeight(CTRL_H)
    add_row.addWidget(name_input, 1)
    add_row.addWidget(add_btn)
    body.addLayout(add_row)

    error_label = QLabel("")
    error_label.setWordWrap(True)
    t = tokens_for(opts.theme)
    error_font = error_label.font()
    error_font.setPixelSize(11)
    error_label.setFont(error_font)
    error_label.setPalette(
        palette_with(opts.theme, {QPalette.ColorRole.WindowText: t.danger_ink})
    )
    error_label.setVisible(False)
    body.addWidget(error_label)

    bookmark_list = QListWidget()
    bookmark_list.setMinimumHeight(160)
    bookmark_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
    bookmark_list.setStyleSheet(
        f"QListWidget {{ background: {t.surface_card}; color: {t.ink_primary}; "
        f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        f"QListWidget::item:selected {{ background: {t.accent_subtle}; color: {t.ink_primary}; }}"
    )
    bookmark_list.verticalScrollBar().setStyleSheet(scrollbar_stylesheet(opts.theme))
    install_touch_scroll(bookmark_list, vertical=True, horizontal=False)
    for name in opts.bookmarks:
        bookmark_list.addItem(name)
    if bookmark_list.count() > 0:
        bookmark_list.setCurrentRow(0)
    body.addWidget(bookmark_list)

    act_row = QHBoxLayout()
    act_row.setSpacing(SPACE_SM)
    add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    goto_btn = QPushButton("Go To")
    goto_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    goto_btn.setFixedHeight(CTRL_H)
    delete_btn = QPushButton("Delete")
    delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    delete_btn.setFixedHeight(CTRL_H)
    act_row.addWidget(goto_btn)
    act_row.addWidget(delete_btn)
    act_row.addStretch(1)
    body.addLayout(act_row)

    def _sync_buttons() -> None:
        has_sel = bookmark_list.currentItem() is not None
        goto_btn.setEnabled(has_sel)
        delete_btn.setEnabled(has_sel)

    def _do_add() -> None:
        raw = name_input.text().strip()
        if not _VALID_BOOKMARK.match(raw):
            error_label.setText("Start with a letter or underscore; use letters, digits, or _.")
            error_label.setVisible(True)
            return
        error_label.setVisible(False)
        opts.on_add(raw)
        existing = [bookmark_list.item(i).text() for i in range(bookmark_list.count())]
        if raw not in existing:
            bookmark_list.addItem(raw)
            bookmark_list.setCurrentRow(bookmark_list.count() - 1)
        name_input.clear()
        _sync_buttons()

    def _do_goto() -> None:
        cur = bookmark_list.currentItem()
        if cur is not None:
            opts.on_go_to(cur.text())
            shell.close()

    def _do_delete() -> None:
        row = bookmark_list.currentRow()
        cur = bookmark_list.currentItem()
        if cur is not None and row >= 0:
            opts.on_delete(cur.text())
            bookmark_list.takeItem(row)
            _sync_buttons()

    add_btn.clicked.connect(_do_add)
    name_input.returnPressed.connect(_do_add)
    goto_btn.clicked.connect(_do_goto)
    delete_btn.clicked.connect(_do_delete)
    bookmark_list.itemSelectionChanged.connect(_sync_buttons)
    bookmark_list.itemDoubleClicked.connect(lambda _it: _do_goto())
    _sync_buttons()

    close_btn = QPushButton("Close")
    close_btn.setDefault(True)
    style_primary_button(close_btn, opts.theme)
    close_btn.clicked.connect(shell.close)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(close_btn)

    pin_text_ink_deep(shell.dialog)
    shell.show()
    name_input.setFocus()
    return BookmarksDialogHandle(
        shell=shell,
        name_input=name_input,
        bookmark_list=bookmark_list,
        add_btn=add_btn,
        goto_btn=goto_btn,
        delete_btn=delete_btn,
    )
