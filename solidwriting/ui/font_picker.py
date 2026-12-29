# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""WYSIWYG font family picker with Theme Fonts, typeface preview, script samples, and resize."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from PySide6.QtCore import QEvent, QModelIndex, QPersistentModelIndex, QPoint, QRect, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QMouseEvent,
    QPainter,
    QPen,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

__all__ = ["WysiwygFontComboBox", "script_sample_for_family"]

ROLE_KIND = Qt.ItemDataRole.UserRole + 41  # "header" | "separator" | "font"
ROLE_FAMILY = Qt.ItemDataRole.UserRole + 42
ROLE_BADGE = Qt.ItemDataRole.UserRole + 43  # e.g. "(Headings)" / "(Body)"
ROLE_SCRIPT = Qt.ItemDataRole.UserRole + 44  # e.g. "أبجد هوز" / "אבגד הוז"


_METRIC_PREVIEW_ALIASES: dict[str, tuple[str, ...]] = {
    "calibri": ("Carlito", "Liberation Sans"),
    "cambria": ("Caladea", "Liberation Serif"),
    "georgia": ("Gelasio", "Liberation Serif", "Noto Serif"),
    "arial": ("Arimo", "Liberation Sans", "DejaVu Sans"),
    "times new roman": ("Tinos", "Liberation Serif", "Noto Serif"),
    "times": ("Tinos", "Liberation Serif", "Noto Serif"),
    "verdana": ("DejaVu Sans", "Arimo", "Liberation Sans"),
    "consolas": ("Cousine", "Liberation Mono", "DejaVu Sans Mono"),
    "courier new": ("Cousine", "Liberation Mono", "DejaVu Sans Mono"),
    "courier": ("Cousine", "Liberation Mono", "DejaVu Sans Mono"),
    "segoe ui": ("Carlito", "Noto Sans", "Arimo"),
    "tahoma": ("Arimo", "DejaVu Sans"),
    "trebuchet ms": ("Arimo", "DejaVu Sans"),
    "garamond": ("EB Garamond", "Caladea", "Noto Serif"),
    "palatino linotype": ("TeX Gyre Pagella", "Caladea", "Noto Serif"),
    "comic sans ms": ("Comic Neue", "Carlito"),
}


def _resolve_preview_family(raw_family: str) -> str:
    """Resolve a CSS font stack or Office alias to a real installed QFont family."""
    if not raw_family:
        return ""
    try:
        installed = {f.lower(): f for f in QFontDatabase.families()}
    except Exception:
        installed = {}
    parts = [p.strip().strip("'\"") for p in raw_family.split(",")]
    generics = {"sans-serif", "serif", "monospace", "cursive", "fantasy"}
    for cand in parts:
        if not cand or cand.lower() in generics:
            continue
        match = installed.get(cand.lower())
        if match:
            return match
        for alias in _METRIC_PREVIEW_ALIASES.get(cand.lower(), ()):
            alias_match = installed.get(alias.lower())
            if alias_match:
                return alias_match
    for cand in parts:
        if cand and cand.lower() not in generics:
            return cand
    return parts[0] if parts else raw_family


@lru_cache(maxsize=2048)
def script_sample_for_family(family: str) -> str:
    """Return a short native-script preview badge for non-Latin script fonts."""
    family = _resolve_preview_family(family)
    if not family:
        return ""
    try:
        systems = QFontDatabase.writingSystems(family)
    except Exception:
        return ""
    has_latin = QFontDatabase.WritingSystem.Latin in systems
    hebrew_names = {"alef", "david", "frank ruhl", "miriam", "aharoni", "gisha", "rod"}
    if QFontDatabase.WritingSystem.Hebrew in systems and (
        not has_latin or "hebrew" in family.lower() or family.lower() in hebrew_names
    ):
        return "\u05d0\u05d1\u05d2\u05d3 \u05d4\u05d5\u05d6"
    arabic_keys = (
        "arab", "amiri", "naskh", "kufi", "andalus", "aldhabi", "scheherazade",
        "sakkal", "traditional", "simplified", "quran", "tajawal", "cairo",
    )
    if QFontDatabase.WritingSystem.Arabic in systems and (
        not has_latin or any(k in family.lower() for k in arabic_keys)
    ):
        return "\u0623\u0628\u062c\u062f \u0647\u0648\u0632"
    if not has_latin:
        zh_s = QFontDatabase.WritingSystem.SimplifiedChinese
        zh_t = QFontDatabase.WritingSystem.TraditionalChinese
        if zh_s in systems or zh_t in systems:
            return "\u4e2d\u6587\u793a\u4f8b"
        if QFontDatabase.WritingSystem.Japanese in systems:
            return "\u65e5\u672c\u8a9e"
        if QFontDatabase.WritingSystem.Korean in systems:
            return "\ud55c\uae00"
        if QFontDatabase.WritingSystem.Thai in systems:
            return "\u0e2d\u0e31\u0e01\u0e29\u0e23"
        if QFontDatabase.WritingSystem.Devanagari in systems:
            return "\u0928\u092e\u0938\u094d\u0924\u0947"
    return ""


class _WysiwygFontDelegate(QStyledItemDelegate):
    """Paints section headers, thin separators, and real-typeface font rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bg = QColor("#252526")
        self._fg = QColor("#f0f0f0")
        self._muted = QColor("#a0a0a0")
        self._border = QColor("#454545")
        self._sel_bg = QColor("#3e3e42")
        self._sel_fg = QColor("#ffffff")
        self._touch_mode: bool = False
        self._font_cache: dict[str, QFont] = {}

    def set_palette_colors(
        self,
        *,
        bg: str,
        fg: str,
        muted: str,
        border: str,
        sel_bg: str,
        sel_fg: str,
    ) -> None:
        self._bg = QColor(bg)
        self._fg = QColor(fg)
        self._muted = QColor(muted)
        self._border = QColor(border)
        self._sel_bg = QColor(sel_bg)
        self._sel_fg = QColor(sel_fg)

    def _preview_font(self, family: str) -> QFont:
        resolved = _resolve_preview_family(family)
        cached = self._font_cache.get(resolved)
        if cached is not None:
            return cached
        f = QFont(resolved, 11)
        f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        self._font_cache[resolved] = f
        return f

    def sizeHint(
        self,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> QSize:  # noqa: N802
        kind = index.data(ROLE_KIND)
        width = max(240, option.rect.width())
        touch = bool(getattr(self, "_touch_mode", False))
        if kind == "header":
            return QSize(width, 40 if touch else 26)
        if kind == "separator":
            return QSize(width, 9)
        return QSize(width, 42 if touch else 28)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        painter.save()
        rect = option.rect
        kind = index.data(ROLE_KIND) or "font"

        if kind == "separator":
            painter.fillRect(rect, self._bg)
            y = rect.center().y()
            painter.setPen(QPen(self._border, 1))
            painter.drawLine(rect.left() + 6, y, rect.right() - 6, y)
            painter.restore()
            return

        if kind == "header":
            painter.fillRect(rect, self._bg)
            hdr_font = QFont(option.font)
            hdr_font.setBold(True)
            hdr_font.setPointSizeF(9.5)
            painter.setFont(hdr_font)
            painter.setPen(self._fg)
            painter.drawText(
                rect.adjusted(10, 2, -10, 0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                str(index.data(Qt.ItemDataRole.DisplayRole) or ""),
            )
            painter.restore()
            return

        selected = bool(
            option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        )
        painter.fillRect(rect, self._sel_bg if selected else self._bg)

        family = str(index.data(ROLE_FAMILY) or index.data(Qt.ItemDataRole.DisplayRole) or "")
        display = str(index.data(Qt.ItemDataRole.DisplayRole) or family)
        badge = str(index.data(ROLE_BADGE) or "")
        sample = str(index.data(ROLE_SCRIPT) or "")
        right_text = badge or sample

        right_width = 0
        if right_text:
            if badge:
                badge_font = QFont(option.font)
                badge_font.setPointSizeF(9.0)
                fm_r = QFontMetrics(badge_font)
                right_width = fm_r.horizontalAdvance(right_text) + 14
                painter.setFont(badge_font)
                painter.setPen(self._sel_fg if selected else self._muted)
            else:
                sample_font = self._preview_font(family)
                fm_r = QFontMetrics(sample_font)
                right_width = min(96, fm_r.horizontalAdvance(right_text) + 12)
                painter.setFont(sample_font)
                painter.setPen(self._sel_fg if selected else self._fg)
            r_rect = QRect(rect.right() - right_width - 6, rect.top(), right_width, rect.height())
            painter.drawText(
                r_rect,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                right_text,
            )

        text_rect = rect.adjusted(16, 0, -(right_width + 12), 0)
        preview_font = self._preview_font(family)
        painter.setFont(preview_font)
        painter.setPen(self._sel_fg if selected else self._fg)
        fm = QFontMetrics(preview_font)
        elided = fm.elidedText(display, Qt.TextElideMode.ElideRight, max(20, text_rect.width()))
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided,
        )
        painter.restore()


class _PopupResizeGrip(QWidget):
    """Centered dotted grip at the bottom of the font dropdown for live resizing."""

    def __init__(self, popup: QWidget, dot_color: str = "#888888") -> None:
        super().__init__(popup)
        self._popup = popup
        self._dot_color = QColor(dot_color)
        self._dragging = False
        self._start_global = QPoint()
        self._start_size = QSize()
        self.setFixedHeight(12)
        self.setCursor(Qt.CursorShape.SizeVerCursor)

    def set_dot_color(self, color: str) -> None:
        self._dot_color = QColor(color)
        self.update()

    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._dot_color)
        cx = self.width() // 2
        cy = self.height() // 2
        for dx in (-9, -3, 3, 9):
            p.drawRect(cx + dx, cy - 1, 2, 2)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_global = event.globalPosition().toPoint()
            self._start_size = self._popup.size()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            delta = event.globalPosition().toPoint() - self._start_global
            new_w = max(250, min(520, self._start_size.width() + delta.x()))
            new_h = max(220, min(720, self._start_size.height() + delta.y()))
            self._popup.resize(new_w, new_h)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class WysiwygFontComboBox(QComboBox):
    """Editable QComboBox with a WYSIWYG Theme Fonts + All Fonts dropdown and resize grip."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        heading_font: str = "Carlito",
        body_font: str = "Carlito",
        theme_header: str = "Theme Fonts",
        all_header: str = "All Fonts",
        headings_badge: str = "(Headings)",
        body_badge: str = "(Body)",
    ) -> None:
        super().__init__(parent)
        self._heading_font = heading_font
        self._body_font = body_font
        self._theme_header = theme_header
        self._all_header = all_header
        self._headings_badge = headings_badge
        self._body_badge = body_badge
        self._popup_size = QSize(286, 440)
        self._families: list[tuple[str, str]] = []  # (value, label)

        self._model = QStandardItemModel(self)
        self.setModel(self._model)

        self._list_view = QListView(self)
        self._list_view.setMouseTracking(True)
        self._list_view.setUniformItemSizes(False)
        self._list_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._delegate = _WysiwygFontDelegate(self._list_view)
        self._list_view.setItemDelegate(self._delegate)
        self.setProperty("_swPreserveDelegate", True)
        self.setView(self._list_view)

        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMaxVisibleItems(18)

        self._grip: _PopupResizeGrip | None = None
        self._install_popup_grip()

        line = self.lineEdit()
        if line is not None:
            line.textEdited.connect(self._on_filter_typed)

        self.apply_theme(
            bg="#252526",
            fg="#f0f0f0",
            muted="#a0a0a0",
            border="#454545",
            sel_bg="#3e3e42",
            sel_fg="#ffffff",
            scroll_track="#1e1e1e",
            scroll_thumb="#7a7a7a",
        )

    def _install_popup_grip(self) -> None:
        popup = self._list_view.parentWidget()
        if popup is None:
            return
        layout = popup.layout()
        if layout is None:
            layout = QVBoxLayout(popup)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
        self._grip = _PopupResizeGrip(popup)
        layout.addWidget(self._grip)
        popup.installEventFilter(self)

    def eventFilter(self, obj: Any, event: QEvent) -> bool:  # noqa: N802
        popup = self._list_view.parentWidget()
        if popup is not None and obj is popup and event.type() == QEvent.Type.Resize:
            self._popup_size = popup.size()
        return super().eventFilter(obj, event)

    def set_labels(
        self,
        *,
        theme_header: str,
        all_header: str,
        headings_badge: str,
        body_badge: str,
    ) -> None:
        self._theme_header = theme_header
        self._all_header = all_header
        self._headings_badge = headings_badge
        self._body_badge = body_badge
        if self._families:
            self.set_font_entries(
                self._families,
                heading_font=self._heading_font,
                body_font=self._body_font,
            )

    def set_theme_fonts(self, heading_font: str, body_font: str) -> None:
        if heading_font == self._heading_font and body_font == self._body_font:
            return
        self._heading_font = heading_font or self._heading_font
        self._body_font = body_font or self._body_font
        if self._families:
            self.set_font_entries(
                self._families,
                heading_font=self._heading_font,
                body_font=self._body_font,
            )

    def set_font_entries(
        self,
        entries: list[tuple[str, str]],
        *,
        heading_font: str | None = None,
        body_font: str | None = None,
    ) -> None:
        """Populate Theme Fonts + All Fonts sections while preserving current selection."""
        cur_text = self.currentText()
        if heading_font:
            self._heading_font = heading_font
        if body_font:
            self._body_font = body_font
        self._families = list(entries)

        self.blockSignals(True)
        self._model.clear()

        self._append_header(self._theme_header)
        self._append_font_item(self._heading_font, self._heading_font, badge=self._headings_badge)
        self._append_font_item(self._body_font, self._body_font, badge=self._body_badge)
        self._append_separator()
        self._append_header(self._all_header)

        seen: set[str] = set()
        for value, label in entries:
            key = (value or label).strip()
            if not key or key.lower() in seen:
                continue
            seen.add(key.lower())
            self._append_font_item(key, label or key, badge="")

        edit = self.lineEdit()
        if cur_text:
            idx = self.find_font_index(cur_text)
            if idx >= 0:
                self.setCurrentIndex(idx)
            elif edit is not None:
                edit.setText(cur_text)
        else:
            idx = self.find_font_index(self._body_font)
            if idx >= 0:
                self.setCurrentIndex(idx)
        self.blockSignals(False)

    def _append_header(self, title: str) -> None:
        item = QStandardItem(title)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setSelectable(False)
        item.setData("header", ROLE_KIND)
        self._model.appendRow(item)

    def _append_separator(self) -> None:
        item = QStandardItem("")
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setSelectable(False)
        item.setData("separator", ROLE_KIND)
        self._model.appendRow(item)

    def _append_font_item(self, value: str, label: str, *, badge: str = "") -> None:
        item = QStandardItem(label)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        item.setData(value, Qt.ItemDataRole.UserRole)
        item.setData("font", ROLE_KIND)
        item.setData(value, ROLE_FAMILY)
        item.setData(badge, ROLE_BADGE)
        if not badge:
            item.setData(script_sample_for_family(value), ROLE_SCRIPT)
        self._model.appendRow(item)

    def find_font_index(self, family: str) -> int:
        wanted = (family or "").strip().lower()
        if not wanted:
            return -1
        for row in range(self._model.rowCount()):
            item = self._model.item(row)
            if item is None or item.data(ROLE_KIND) != "font":
                continue
            val = str(item.data(ROLE_FAMILY) or "").strip().lower()
            lbl = item.text().strip().lower()
            if val == wanted or lbl == wanted:
                return row
        return -1

    def _on_filter_typed(self, text: str) -> None:
        query = text.strip().lower()
        for row in range(self._model.rowCount()):
            item = self._model.item(row)
            if item is None:
                continue
            kind = item.data(ROLE_KIND)
            if not query:
                self._list_view.setRowHidden(row, False)
            elif kind in ("header", "separator"):
                self._list_view.setRowHidden(row, True)
            else:
                val = str(item.data(ROLE_FAMILY) or "").lower()
                lbl = item.text().lower()
                self._list_view.setRowHidden(row, query not in val and query not in lbl)

    def showPopup(self) -> None:  # noqa: N802
        for row in range(self._model.rowCount()):
            self._list_view.setRowHidden(row, False)
        win = self.window()
        win_w = win.width() if win is not None and win.width() > 0 else 1280
        win_h = win.height() if win is not None and win.height() > 0 else 800
        mobile = win_w < 640
        self._delegate._touch_mode = mobile
        super().showPopup()
        popup = self._list_view.parentWidget()
        if popup is not None:
            if mobile:
                w = max(240, min(330, win_w - 20))
                h = max(260, min(480, int(win_h * 0.56)))
            else:
                w = max(self.width(), self._popup_size.width(), 296)
                h = max(320, min(580, self._popup_size.height(), int(win_h * 0.72)))
            popup.resize(w, h)
            # Keep popup inside window horizontal bounds on narrow screens.
            if win is not None and mobile:
                win_left = win.mapToGlobal(QPoint(10, 0)).x()
                win_right = win.mapToGlobal(QPoint(win_w - 10, 0)).x()
                px = popup.x()
                if px + w > win_right:
                    px = max(win_left, win_right - w)
                popup.move(px, popup.y())
            idx = self.currentIndex()
            if idx <= 10:
                self._list_view.scrollToTop()
            elif idx >= 0:
                self._list_view.scrollTo(
                    self._model.index(idx, 0),
                    QAbstractItemView.ScrollHint.PositionAtCenter,
                )

    def apply_theme(
        self,
        *,
        bg: str,
        fg: str,
        muted: str,
        border: str,
        sel_bg: str,
        sel_fg: str,
        scroll_track: str,
        scroll_thumb: str,
    ) -> None:
        self._delegate.set_palette_colors(
            bg=bg, fg=fg, muted=muted, border=border, sel_bg=sel_bg, sel_fg=sel_fg
        )
        if self._grip is not None:
            self._grip.set_dot_color(muted)
        popup = self._list_view.parentWidget()
        if isinstance(popup, QFrame):
            popup.setStyleSheet(
                f"QFrame {{ background: {bg}; border: 1px solid {border}; border-radius: 4px; }}"
            )
        self._list_view.setStyleSheet(
            f"""
            QListView {{
                background: {bg};
                color: {fg};
                border: none;
                outline: none;
            }}
            QScrollBar:vertical {{
                background: {scroll_track};
                width: 14px;
                margin: 0px;
                border-left: 1px solid {border};
            }}
            QScrollBar::handle:vertical {{
                background: {scroll_thumb};
                min-height: 28px;
                border-radius: 3px;
                margin: 2px 3px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {fg};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: {scroll_track};
                height: 12px;
                subcontrol-origin: margin;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
            """
        )
        self._list_view.viewport().update()
