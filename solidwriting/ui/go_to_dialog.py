# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Go To dialog (Ctrl+G): jump to Page, Heading, Bookmark, or Table."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.dialog_shell import DialogShell, DialogShellOptions, create_dialog_shell
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import CTRL_H, SPACE_SM, style_primary_button

__all__ = [
    "GoToDialogHandle",
    "GoToDialogOptions",
    "GoToTarget",
    "show_go_to_dialog",
]

GoToTarget = Literal["page", "heading", "bookmark", "table"]


@dataclass(frozen=True, slots=True, kw_only=True)
class GoToDialogOptions:
    page_count: int | None
    pages_are_final: bool = True
    current_page: int = 1
    headings: tuple[tuple[str, str], ...] = ()
    bookmarks: tuple[tuple[str, str], ...] = ()
    tables: tuple[tuple[str, str], ...] = ()
    on_go_page: Callable[[int], None] | None = None
    on_go_heading: Callable[[str], None] | None = None
    on_go_bookmark: Callable[[str], None] | None = None
    on_go_table: Callable[[str], None] | None = None
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class GoToDialogHandle:
    shell: DialogShell
    target_combo: QComboBox
    page_label: QLabel
    page_spin: QSpinBox
    heading_list: QListWidget
    bookmark_list: QListWidget
    table_list: QListWidget

    def set_page_count(
        self,
        page_count: int | None,
        current_page: int = 1,
        *,
        pages_are_final: bool = True,
    ) -> None:
        """Show the final page range, or disable page entry while preparing."""
        if page_count is None or not pages_are_final:
            self.page_label.setText("Preparing page numbers…")
            self.page_spin.setRange(1, 1)
            self.page_spin.setValue(1)
            self.page_spin.setEnabled(False)
            return
        total_pages = max(1, page_count)
        self.page_label.setText(f"Enter page number (1 to {total_pages}):")
        self.page_spin.setRange(1, total_pages)
        self.page_spin.setValue(max(1, min(total_pages, current_page)))
        self.page_spin.setEnabled(True)


def show_go_to_dialog(opts: GoToDialogOptions) -> GoToDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-goto",
            title="Go To",
            theme=opts.theme,
            min_width=400,
            body_gap=8,
            on_close=opts.on_close,
        )
    )
    body = shell.body_layout

    row = QHBoxLayout()
    row.setSpacing(SPACE_SM)
    row.addWidget(QLabel("Go to what:"))
    target_combo = QComboBox()
    target_combo.setFixedHeight(CTRL_H)
    target_combo.addItem("Page", "page")
    target_combo.addItem(f"Heading ({len(opts.headings)})", "heading")
    target_combo.addItem(f"Bookmark ({len(opts.bookmarks)})", "bookmark")
    target_combo.addItem(f"Table ({len(opts.tables)})", "table")
    row.addWidget(target_combo, 1)
    body.addLayout(row)

    stack = QStackedWidget()

    page_w = QWidget()
    page_l = QVBoxLayout(page_w)
    page_l.setContentsMargins(0, SPACE_SM, 0, 0)
    page_l.setSpacing(SPACE_SM)
    page_label = QLabel("Preparing page numbers…")
    page_l.addWidget(page_label)
    page_spin = QSpinBox()
    page_spin.setRange(1, 1)
    page_spin.setFixedHeight(CTRL_H)
    page_l.addWidget(page_spin)
    page_l.addStretch(1)
    stack.addWidget(page_w)

    heading_list = QListWidget()
    heading_list.setMinimumHeight(140)
    for bid, label in opts.headings:
        it = QListWidgetItem(label)
        it.setData(256, bid)
        heading_list.addItem(it)
    if heading_list.count() > 0:
        heading_list.setCurrentRow(0)
    stack.addWidget(heading_list)

    bookmark_list = QListWidget()
    bookmark_list.setMinimumHeight(140)
    for bname, label in opts.bookmarks:
        it = QListWidgetItem(label)
        it.setData(256, bname)
        bookmark_list.addItem(it)
    if bookmark_list.count() > 0:
        bookmark_list.setCurrentRow(0)
    stack.addWidget(bookmark_list)

    table_list = QListWidget()
    table_list.setMinimumHeight(140)
    for tid, label in opts.tables:
        it = QListWidgetItem(label)
        it.setData(256, tid)
        table_list.addItem(it)
    if table_list.count() > 0:
        table_list.setCurrentRow(0)
    stack.addWidget(table_list)

    body.addWidget(stack)
    target_combo.currentIndexChanged.connect(stack.setCurrentIndex)

    def _on_go() -> None:
        kind = target_combo.currentData()
        if kind == "page" and opts.on_go_page is not None:
            if not page_spin.isEnabled():
                return
            opts.on_go_page(int(page_spin.value()))
        elif kind == "heading" and opts.on_go_heading is not None:
            cur = heading_list.currentItem()
            if cur is not None:
                opts.on_go_heading(str(cur.data(256)))
        elif kind == "bookmark" and opts.on_go_bookmark is not None:
            cur = bookmark_list.currentItem()
            if cur is not None:
                opts.on_go_bookmark(str(cur.data(256)))
        elif kind == "table" and opts.on_go_table is not None:
            cur = table_list.currentItem()
            if cur is not None:
                opts.on_go_table(str(cur.data(256)))
        shell.close()

    close_btn = QPushButton("Close")
    close_btn.clicked.connect(shell.close)
    go_btn = QPushButton("Go To")
    go_btn.setDefault(True)
    style_primary_button(go_btn, opts.theme)
    go_btn.clicked.connect(_on_go)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(close_btn)
    shell.foot_layout.addWidget(go_btn)

    heading_list.itemDoubleClicked.connect(lambda _it: _on_go())
    bookmark_list.itemDoubleClicked.connect(lambda _it: _on_go())
    table_list.itemDoubleClicked.connect(lambda _it: _on_go())

    pin_text_ink_deep(shell.dialog)
    shell.show()
    handle = GoToDialogHandle(
        shell=shell,
        target_combo=target_combo,
        page_label=page_label,
        page_spin=page_spin,
        heading_list=heading_list,
        bookmark_list=bookmark_list,
        table_list=table_list,
    )
    handle.set_page_count(
        opts.page_count,
        opts.current_page,
        pages_are_final=opts.pages_are_final,
    )
    if page_spin.isEnabled():
        page_spin.setFocus()
        page_spin.selectAll()
    return handle
