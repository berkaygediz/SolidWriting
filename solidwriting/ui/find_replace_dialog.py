# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The native Find and Replace dialog (OOXML's Ctrl+H)."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from solidwriting.ui.mobile_sheet import AdaptiveDialog
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    pin_text_ink_deep,
    resolve_theme_name,
)
from solidwriting.ui.toggle_switch import checkbox_indicator_qss
from solidwriting.ui.ui_tokens import RADIUS_MD, RADIUS_SM, tokens_for

if TYPE_CHECKING:  # pragma: no cover - typing only
    from solidwriting.ui.main_window import EditorApp


def _dialog_stylesheet(theme: ThemeName) -> str:
    t = tokens_for(theme)
    return (
        f"QDialog#sw-find-replace {{ background: {t.surface_card}; color: {t.ink_primary}; }}"
        f"QDialog#sw-find-replace QLabel {{ color: {t.ink_primary}; background: transparent; }}"
        f"QDialog#sw-find-replace QLabel#sw-find-counter {{ color: {t.ink_muted}; }}"
        f"QDialog#sw-find-replace QLineEdit {{ background: {t.surface_window}; "
        f"color: {t.ink_primary}; border: 1px solid {t.border_strong}; "
        f"border-radius: {RADIUS_SM}px; padding: 5px 8px; "
        f"selection-background-color: {t.selection_fill}; "
        f"selection-color: {t.selection_ink}; }}"
        f"QDialog#sw-find-replace QLineEdit:focus {{ border: 1.5px solid {t.focus_ring}; }}"
        f"QDialog#sw-find-replace QCheckBox {{ color: {t.ink_primary}; "
        "background: transparent; spacing: 6px; padding: 2px 0; }"
        + checkbox_indicator_qss(theme, scope="QDialog#sw-find-replace", size=16, radius=4)
        + f"QDialog#sw-find-replace QPushButton {{ background: {t.surface_subtle}; "
        f"color: {t.ink_primary}; border: 1px solid {t.border_strong}; "
        f"border-radius: {RADIUS_SM}px; padding: 6px 12px; font-weight: 500; }}"
        f"QDialog#sw-find-replace QPushButton:hover {{ background: {t.surface_hover}; }}"
        f"QDialog#sw-find-replace QPushButton:disabled {{ background: {t.surface_subtle}; "
        f"color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
        f"QDialog#sw-find-replace QPushButton#sw-find-next {{ background: {t.accent_fill}; "
        f"color: {t.accent_ink}; border-color: {t.accent_fill}; font-weight: 600; }}"
        f"QDialog#sw-find-replace QPushButton#sw-find-next:hover {{ "
        f"background: {t.accent_hover_fill}; border-color: {t.accent_hover_fill}; }}"
        f"QDialog#sw-find-replace QFrame#sw-find-options-card {{ "
        f"background: {t.surface_subtle}; border: 1px solid {t.border_subtle}; "
        f"border-radius: {RADIUS_MD}px; }}"
    )


class FindReplaceDialog(AdaptiveDialog):
    """A centered, native-framed, modeless find/replace window."""

    def __init__(self, app: EditorApp, *, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(parent)
        self._app = app
        theme = resolve_theme_name(str(getattr(app, "theme_name", "light")))
        self.setObjectName("sw-find-replace")
        self.setWindowTitle("Find and Replace")
        self.setAccessibleName("Find and Replace")
        self.setMinimumWidth(360)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        find_label = QLabel("Find what:", self)
        self.find_label = find_label
        lf = find_label.font()
        lf.setWeight(QFont.Weight.DemiBold)
        find_label.setFont(lf)
        find_label.setMinimumWidth(92)
        find_row = QHBoxLayout()
        find_row.setSpacing(8)
        find_row.addWidget(find_label)
        self.find_input = QLineEdit(self)
        self.find_input.setObjectName("sw-find-input")
        self.find_input.setAccessibleName("Find what")
        self.find_input.setPlaceholderText("Find in document")
        self.find_input.setMinimumHeight(32)
        find_row.addWidget(self.find_input, 1)
        root.addLayout(find_row)

        replace_label = QLabel("Replace with:", self)
        self.replace_label = replace_label
        replace_label.setFont(lf)
        replace_label.setMinimumWidth(92)
        replace_row = QHBoxLayout()
        replace_row.setSpacing(8)
        replace_row.addWidget(replace_label)
        self.replace_input = QLineEdit(self)
        self.replace_input.setObjectName("sw-replace-input")
        self.replace_input.setAccessibleName("Replace with")
        self.replace_input.setPlaceholderText("Replace with")
        self.replace_input.setMinimumHeight(32)
        replace_row.addWidget(self.replace_input, 1)
        root.addLayout(replace_row)

        self.match_case_cb = QCheckBox("Match case", self)
        self.match_case_cb.setObjectName("sw-find-match-case")
        self.whole_word_cb = QCheckBox("Find whole words only", self)
        self.whole_word_cb.setObjectName("sw-find-whole-word")
        self.regex_cb = QCheckBox("Use regular expressions", self)
        self.regex_cb.setObjectName("sw-find-regex")
        root.addWidget(self.match_case_cb)
        root.addWidget(self.whole_word_cb)
        root.addWidget(self.regex_cb)

        self.counter = QLabel("", self)
        self.counter.setObjectName("sw-find-counter")
        self.counter.setAccessibleName("Match count")
        self.counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(self.counter)

        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.find_next_btn = QPushButton("Find Next", self)
        self.find_next_btn.setObjectName("sw-find-next")
        self.replace_btn = QPushButton("Replace", self)
        self.replace_btn.setObjectName("sw-find-replace")
        self.replace_all_btn = QPushButton("Replace All", self)
        self.replace_all_btn.setObjectName("sw-find-replace-all")
        self.close_btn = QPushButton("Close", self)
        self.close_btn.setObjectName("sw-find-close")
        for b in (self.find_next_btn, self.replace_btn, self.replace_all_btn, self.close_btn):
            b.setMinimumHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(b)
        root.addLayout(buttons)

        self.find_input.textChanged.connect(self._re_search)
        for cb in (self.match_case_cb, self.whole_word_cb, self.regex_cb):
            cb.toggled.connect(self._re_search)
        self.find_next_btn.clicked.connect(self._find_next)
        self.replace_btn.clicked.connect(self._replace_current)
        self.replace_all_btn.clicked.connect(self._replace_all)
        self.close_btn.clicked.connect(self.close)

        if app.readonly:
            self.replace_btn.setEnabled(False)
            self.replace_all_btn.setEnabled(False)
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(theme))
        pin_text_ink_deep(self, theme=theme)
        self.setStyleSheet(_dialog_stylesheet(theme))

        def dismiss() -> None:
            self.close()

        self.configure_mobile_sheet(
            prefix="sw-find",
            title="Find and Replace",
            theme=theme,
            on_dismiss=dismiss,
            full_screen=True,
        )

    # --- engine plumbing ----------------------------------------------------

    def _re_search(self, *_args: object) -> None:
        query = self.find_input.text()
        if not query:
            self._set_counter("")
            return
        result = self._app._search.search(
            query,
            match_case=self.match_case_cb.isChecked(),
            whole_word=self.whole_word_cb.isChecked(),
            regex=self.regex_cb.isChecked(),
        )
        self._show_result(result)

    def _find_next(self, *_args: object) -> None:
        self._show_result(self._app._search.search_nav(1))

    def _replace_current(self, *_args: object) -> None:
        result = self._app._search.search_replace_current(self.replace_input.text())
        engine: Any = self._app._search  # rerun is on LiveSearchBackend, not the protocol
        engine.rerun()
        self._show_result(result)

    def _replace_all(self, *_args: object) -> None:
        replaced = self._app._search.search_replace_all(self.replace_input.text())
        engine: Any = self._app._search
        engine.rerun()
        self._set_counter(f"{self.counter.text()} ({replaced} replaced)")

    def _show_result(self, result: object) -> None:
        total = getattr(result, "total", 0)
        index = getattr(result, "index", 0)
        if total > 0:
            self._set_counter(f"{index}/{total}")
        elif self.find_input.text():
            self._set_counter("No matches")
        else:
            self._set_counter("")

    def _set_counter(self, text: str) -> None:
        self.counter.setText(text)
