# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Native Word Count & Statistics dialog (Document + Selection metrics)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from solidwriting.ui.dialog_shell import (
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
    dialog_viewport_size,
)
from solidwriting.ui.native_theme import ThemeName, pin_text_ink_deep
from solidwriting.ui.ui_tokens import (
    SPACE_MD,
    SPACE_SM,
    style_primary_button,
    style_section_heading,
    tokens_for,
)

__all__ = [
    "WordCountDialogHandle",
    "WordCountDialogOptions",
    "WordCountStats",
    "show_word_count_dialog",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class WordCountStats:
    pages: int | None
    words: int
    chars_no_spaces: int
    chars_with_spaces: int
    paragraphs: int
    lines: int
    tables: int = 0
    pages_are_final: bool = True
    lines_are_final: bool = True


def _stat_text(value: int | None, final: bool) -> str:
    if value is None or not final:
        return "Preparing…"
    return f"{value:,}"


class _ElidedHeaderLabel(QLabel):
    """Right-aligned column heading that ellipsizes instead of clipping."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        del event
        painter = QPainter(self)
        elided = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, max(0, self.contentsRect().width())
        )
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.setFont(self.font())
        painter.drawText(self.contentsRect(), int(self.alignment()), elided)
        painter.end()


@dataclass(frozen=True, slots=True, kw_only=True)
class WordCountDialogOptions:
    document: WordCountStats
    selection: WordCountStats | None = None
    on_close: Callable[[], None] | None = None
    theme: ThemeName = "light"


@dataclass(frozen=True, slots=True)
class WordCountDialogHandle:
    shell: DialogShell
    grid: QGridLayout
    document_labels: dict[str, QLabel]

    def update_document(self, stats: WordCountStats) -> None:
        """Refresh the document column after the layout state changes."""
        values = (
            ("pages", stats.pages, stats.pages_are_final),
            ("words", stats.words, True),
            ("chars_no_spaces", stats.chars_no_spaces, True),
            ("chars_with_spaces", stats.chars_with_spaces, True),
            ("paragraphs", stats.paragraphs, True),
            ("lines", stats.lines, stats.lines_are_final),
            ("tables", stats.tables, True),
        )
        for key, value, final in values:
            label = self.document_labels.get(key)
            if label is not None:
                label.setText(_stat_text(value, final))


def show_word_count_dialog(opts: WordCountDialogOptions) -> WordCountDialogHandle:
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="sw-wc",
            title="Word Count",
            theme=opts.theme,
            min_width=360,
            body_gap=8,
            on_close=opts.on_close,
        )
    )
    body = shell.body_layout

    viewport_w, _viewport_h = dialog_viewport_size(shell.dialog)
    narrow = 0 < viewport_w < 480

    heading = QLabel("Statistics")
    style_section_heading(heading, opts.theme)
    body.addWidget(heading)

    tok = tokens_for(opts.theme)
    card = QFrame()
    card.setObjectName("sw-wc-card")
    card.setStyleSheet(
        f"QFrame#sw-wc-card {{ background: {tok.surface_card}; "
        f"border: 1px solid {tok.border_subtle}; border-radius: 8px; }}"
        f"QFrame#sw-wc-card QLabel {{ background: transparent; color: {tok.ink_primary}; }}"
    )
    card_lay = QVBoxLayout(card)
    card_lay.setContentsMargins(12, 10, 12, 10)
    card_lay.setSpacing(6)

    grid = QGridLayout()
    grid.setHorizontalSpacing(4 if narrow else SPACE_MD)
    grid.setVerticalSpacing(SPACE_SM)

    def _header_label(text: str) -> QLabel:
        label = _ElidedHeaderLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setMinimumWidth(0)
        font = label.font()
        font.setWeight(QFont.Weight.DemiBold)
        if narrow:
            font.setPixelSize(11)
        label.setFont(font)
        if narrow:
            header_w = min(
                max(48, label.fontMetrics().horizontalAdvance(text) + 4), 72
            )
            label.setFixedWidth(header_w)
        return label

    has_sel = opts.selection is not None
    col_doc = _header_label("Document")
    grid.addWidget(col_doc, 0, 1)
    if has_sel:
        col_sel = _header_label("Selection")
        grid.addWidget(col_sel, 0, 2)

    sel = opts.selection
    doc = opts.document
    rows: list[tuple[str, str, int | None, int | None, bool]] = [
        (
            "Pages",
            "pages",
            doc.pages,
            None if sel is None else sel.pages,
            doc.pages_are_final,
        ),
        ("Words", "words", doc.words, None if sel is None else sel.words, True),
        (
            "Characters (no spaces)",
            "chars_no_spaces",
            doc.chars_no_spaces,
            None if sel is None else sel.chars_no_spaces,
            True,
        ),
        (
            "Characters (with spaces)",
            "chars_with_spaces",
            doc.chars_with_spaces,
            None if sel is None else sel.chars_with_spaces,
            True,
        ),
        (
            "Paragraphs",
            "paragraphs",
            doc.paragraphs,
            None if sel is None else sel.paragraphs,
            True,
        ),
        (
            "Lines",
            "lines",
            doc.lines,
            None if sel is None else sel.lines,
            doc.lines_are_final,
        ),
        ("Tables", "tables", doc.tables, None if sel is None else sel.tables, True),
    ]

    document_labels: dict[str, QLabel] = {}
    for idx, (label, key, doc_val, sel_val, doc_final) in enumerate(rows, start=1):
        name_lbl = QLabel(label)
        name_lbl.setWordWrap(True)
        name_lbl.setMinimumWidth(0)
        name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        grid.addWidget(name_lbl, idx, 0)
        d_lbl = QLabel(_stat_text(doc_val, doc_final))
        d_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        d_lbl.setMinimumWidth(0)
        grid.addWidget(d_lbl, idx, 1)
        document_labels[key] = d_lbl
        if has_sel and sel_val is not None:
            s_lbl = QLabel(f"{sel_val:,}")
            s_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            s_lbl.setMinimumWidth(0)
            grid.addWidget(s_lbl, idx, 2)

    grid.setColumnStretch(0, 1)
    card_lay.addLayout(grid)
    body.addWidget(card)

    close_btn = QPushButton("Close")
    close_btn.setDefault(True)
    close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    style_primary_button(close_btn, opts.theme)
    close_btn.clicked.connect(shell.close)
    shell.foot_layout.addStretch(1)
    shell.foot_layout.addWidget(close_btn)

    pin_text_ink_deep(shell.dialog, theme=opts.theme)
    shell.show()
    return WordCountDialogHandle(
        shell=shell, grid=grid, document_labels=document_labels
    )
