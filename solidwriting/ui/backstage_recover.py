# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Backstage page for reviewing and restoring local recovery drafts."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import uuid4

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPalette,
    QPen,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.formats.export_images import collect_image_srcs
from solidwriting.model.document import Document
from solidwriting.model.recovery import RecoveryStore
from solidwriting.model.review_model import ReviewLayer
from solidwriting.ui.i18n import tl
from solidwriting.ui.mobile_sheet import install_touch_scroll
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    palette_with,
    pin_text_ink_deep,
    scrollbar_stylesheet,
)
from solidwriting.ui.ui_tokens import RADIUS_SM, style_primary_button, tokens_for


class RecoverySession(QObject):
    """Capture changed documents on the GUI thread and serialize on a worker."""

    def __init__(
        self,
        store: RecoveryStore,
        document: Callable[[], Document],
        title: Callable[[], str],
        images: Callable[[], Mapping[str, bytes]],
        parent: QObject,
        review: Callable[[], ReviewLayer] | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._document = document
        self._title = title
        self._images = images
        self._review = review
        self._id = uuid4().hex
        self._clean = document()
        self._clean_review: ReviewLayer | None = review() if review is not None else None
        self._scheduled: Document | None = None
        self._scheduled_review: ReviewLayer | None = None
        self._closed = False
        self._job: Future[None] | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="recovery")
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self.capture)

    def set_enabled(self, enabled: bool) -> None:
        if enabled:
            self._timer.start()
        else:
            self._timer.stop()

    def capture(self) -> None:
        doc = self._document()
        review = self._review() if self._review is not None else None
        review_clean = True if self._review is None else review is self._clean_review
        if (
            self._closed
            or not self._timer.isActive()
            or (doc is self._clean and review_clean)
        ):
            return
        if (
            doc is self._scheduled
            and review is self._scheduled_review
            and self._job is not None
        ):
            if not self._job.done() or self._job.exception() is None:
                return
        self._scheduled = doc
        self._scheduled_review = review
        self._job = self._executor.submit(
            self._save,
            self._id,
            self._title(),
            doc,
            review,
            dict(self._images()),
        )

    def _save(
        self,
        draft_id: str,
        title: str,
        doc: Document,
        review: ReviewLayer | None,
        media: dict[str, bytes],
    ) -> None:
        used = {src: media[src] for src in collect_image_srcs(doc) if src in media}
        self.store.save(
            draft_id, title or "Recovered document", doc, used, review=review
        )

    def capture_now(self) -> Path | None:
        """Synchronously save the current document (used before Android pause).

        The regular minute timer saves on a worker thread; Android may suspend
        or kill the process immediately after ``onPause``, so pause capture
        writes through the same encrypted store on the calling thread. Returns
        ``None`` when AutoRecovery is disabled or the session is closed.
        """
        if self._closed or not self._timer.isActive():
            return None
        pending = self._job
        if pending is not None and not pending.done():
            try:
                pending.result(timeout=5.0)
            except Exception:  # noqa: BLE001 - previous capture error must not block pause
                pass
        doc = self._document()
        review = self._review() if self._review is not None else None
        self._save(self._id, self._title(), doc, review, dict(self._images()))
        self._clean = doc
        self._clean_review = review
        self._scheduled = None
        self._scheduled_review = None
        out_path = self.store.directory / f"{self._id}.sw-recovery"
        return out_path if out_path.is_file() else None

    def reset_document(
        self, doc: Document, review: ReviewLayer | None = None
    ) -> None:
        self.capture()
        self._id = uuid4().hex
        self._clean = doc
        self._clean_review = (
            review
            if review is not None
            else (self._review() if self._review is not None else None)
        )
        self._scheduled = None
        self._scheduled_review = None

    def reset_review(self, review: ReviewLayer) -> None:
        self._clean_review = review
        self._scheduled_review = None

    def set_clean_state(
        self, doc: Document, review: ReviewLayer | None = None
    ) -> None:
        """Align the capture baseline with the editor's saved state."""
        self._clean = doc
        self._clean_review = review
        self._scheduled = None
        self._scheduled_review = None

    def mark_saved(
        self, doc: Document, review: ReviewLayer | None = None
    ) -> None:
        self._clean = doc
        if review is not None:
            self._clean_review = review
        self._scheduled = None
        self._scheduled_review = None
        self._executor.submit(self.store.discard, self._id)

    def shutdown(self) -> None:
        if not self._closed:
            self.capture()
            self._timer.stop()
            self._closed = True
            self._executor.shutdown(wait=True)




class _DraftRowDelegate(QStyledItemDelegate):
    """Paint recovery drafts as recent-style cards with title, time and snippet."""

    def __init__(self, owner: RecoverPage) -> None:
        super().__init__(owner)
        self._owner = owner

    def sizeHint(self, option: QStyleOptionViewItem, index: Any) -> QSize:
        del option, index
        return QSize(0, 56)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: Any) -> None:
        t = tokens_for(self._owner._theme)
        rect = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if selected:
            background = QColor(t.selection_fill)
        elif hovered:
            background = QColor(t.surface_hover)
        else:
            background = QColor(t.surface_card)
        card_rect = QRectF(rect).adjusted(2.0, 2.0, -2.0, -2.0)
        painter.setPen(
            QPen(QColor(t.accent_fill if selected else t.border_subtle), 1.0)
        )
        painter.setBrush(background)
        painter.drawRoundedRect(card_rect, float(RADIUS_SM), float(RADIUS_SM))
        title = str(index.data(Qt.ItemDataRole.UserRole + 1) or "")
        when = str(index.data(Qt.ItemDataRole.UserRole + 2) or "")
        preview = str(index.data(Qt.ItemDataRole.UserRole + 3) or "")
        badge = str(index.data(Qt.ItemDataRole.UserRole + 4) or "DRAFT")
        ink = t.ink_primary
        muted = t.ink_secondary if selected else t.ink_muted
        detail = t.ink_secondary if selected else t.ink_muted
        pill_bg = QColor(t.accent_fill if selected else t.accent_subtle)
        pill_fg = QColor(t.accent_ink if selected else t.accent_text)
        left = rect.left() + 12
        right = rect.right() - 12
        badge_font = QFont(option.font)
        badge_font.setPixelSize(10)
        badge_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(badge_font)
        badge_text = badge.upper()
        badge_text_w = QFontMetrics(badge_font).horizontalAdvance(badge_text)
        badge_w = badge_text_w + 12
        badge_rect = QRectF(right - badge_w, rect.top() + 8, badge_w, 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pill_bg)
        painter.drawRoundedRect(badge_rect, 4.0, 4.0)
        painter.setPen(pill_fg)
        painter.drawText(
            badge_rect,
            int(Qt.AlignmentFlag.AlignCenter),
            badge_text,
        )

        title_font = QFont(option.font)
        title_font.setPixelSize(13)
        title_font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        painter.setFont(title_font)
        title_width = max(20, int(right - left - badge_w - 10))
        painter.setPen(QColor(ink))
        painter.drawText(
            QRectF(left, rect.top() + 8, title_width, 19),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            QFontMetrics(title_font).elidedText(
                title or tl("Recovered document"),
                Qt.TextElideMode.ElideRight,
                title_width,
            ),
        )
        time_font = QFont(option.font)
        time_font.setPixelSize(11)
        painter.setFont(time_font)
        when_width = QFontMetrics(time_font).horizontalAdvance(when) if when else 0
        if when:
            painter.setPen(QColor(muted))
            painter.drawText(
                QRectF(right - when_width, rect.top() + 30, when_width, 16),
                int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                when,
            )
        if preview:
            preview_font = QFont(option.font)
            preview_font.setPixelSize(11)
            painter.setFont(preview_font)
            painter.setPen(QColor(detail))
            prev_w = max(20, int(right - left - (when_width + 10 if when_width else 0)))
            painter.drawText(
                QRectF(left, rect.top() + 30, prev_w, 16),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                QFontMetrics(preview_font).elidedText(
                    preview, Qt.TextElideMode.ElideRight, prev_w
                ),
            )
        painter.restore()


def _style_recover_button(button: QPushButton, theme: ThemeName, *, danger: bool = False) -> None:
    """Give secondary Recover actions a visible face, hover and disabled state."""
    t = tokens_for(theme)
    if danger:
        qss = (
            f"QPushButton {{ background: {t.surface_card}; color: {t.danger_ink}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 5px 12px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {t.danger_fill}; "
            f"border-color: {t.danger_ink}; }}"
            f"QPushButton:disabled {{ background: {t.surface_subtle}; "
            f"color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
        )
    else:
        qss = (
            f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            "padding: 5px 12px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {t.surface_hover}; }}"
            f"QPushButton:disabled {{ background: {t.surface_subtle}; "
            f"color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
        )
    button.setStyleSheet(qss)
    button.setCursor(Qt.CursorShape.PointingHandCursor)


class RecoverPage(QWidget):
    def __init__(
        self,
        store: RecoveryStore,
        restore: Callable[[str], Any],
        *,
        theme: ThemeName = "light",
        continue_without_restoring: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("sw-backstage-recover")
        self.setAutoFillBackground(True)
        self.setMinimumWidth(0)
        self.store = store
        self._restore = restore
        self._continue = continue_without_restoring
        self._theme: ThemeName = theme
        self._compact = False
        self._responsive_ready = False
        self._busy = False
        self._status_error = False
        self._storage_available = True
        root = QVBoxLayout(self)
        self._root_layout = root
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(12)
        self._title = QLabel(tl("Recover Documents"))
        self._title.setObjectName("sw-recover-title")
        self._title.setWordWrap(True)
        self._title.setMinimumWidth(0)
        self._title.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        font = self._title.font()
        font.setPixelSize(20)
        font.setWeight(QFont.Weight.Bold)
        self._title.setFont(font)
        header.addWidget(self._title, 1)
        root.addLayout(header)

        self._subtitle = QLabel(tl("AutoRecovery saves unsaved edits every minute."))
        self._subtitle.setObjectName("sw-recover-subtitle")
        self._subtitle.setWordWrap(True)
        self._subtitle.setMinimumWidth(0)
        self._subtitle.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        root.addWidget(self._subtitle)
        self._restore_note = QLabel(
            tl("Restore opens an unsaved copy. Your original file stays unchanged.")
        )
        self._restore_note.setObjectName("sw-recover-restore-note")
        self._restore_note.setWordWrap(True)
        self._restore_note.setMinimumWidth(0)
        self._restore_note.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        root.addWidget(self._restore_note)
        self.security_warning = QLabel(self)
        self.security_warning.setObjectName("sw-recover-encryption-warning")
        self.security_warning.setWordWrap(True)
        self.security_warning.setMinimumWidth(0)
        self.security_warning.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.security_warning.setVisible(False)
        root.addWidget(self.security_warning)

        self._card = QFrame(self)
        self._card.setObjectName("sw-recover-card")
        self._card.setMinimumWidth(0)
        card_lay = QVBoxLayout(self._card)
        card_lay.setContentsMargins(10, 10, 10, 10)
        card_lay.setSpacing(8)

        self._card_heading = QLabel(tl("Recovery drafts"), self._card)
        self._card_heading.setObjectName("sw-recover-card-heading")
        chf = self._card_heading.font()
        chf.setPixelSize(13)
        chf.setWeight(QFont.Weight.Bold)
        self._card_heading.setFont(chf)
        card_lay.addWidget(self._card_heading)

        self._actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._actions.setContentsMargins(0, 0, 0, 0)
        self._actions.setSpacing(6)
        self.restore_button = QPushButton(tl("Restore Draft"), self._card)
        self.restore_button.setObjectName("sw-recover-restore")
        self.restore_button.setAccessibleName(tl("Restore Draft"))
        self.restore_button.setToolTip(
            tl("Open the selected recovery draft as an unsaved copy. "
               "Your original file stays unchanged.")
        )
        self.restore_button.setMinimumHeight(30)
        self.restore_button.clicked.connect(self._restore_selected)
        self.discard_button = QPushButton(tl("Delete Local Copy"), self._card)
        self.discard_button.setObjectName("sw-recover-discard")
        self.discard_button.setAccessibleName(tl("Delete Local Copy"))
        self.discard_button.setToolTip(
            tl("Remove this local recovery copy from this device. "
               "Original files are unaffected.")
        )
        self.discard_button.setMinimumHeight(30)
        self.discard_button.clicked.connect(self._discard_selected)
        self.continue_button: QPushButton | None = None
        if continue_without_restoring is not None:
            self.continue_button = QPushButton(tl("Continue Without Restoring"), self._card)
            self.continue_button.setObjectName("sw-recover-continue")
            self.continue_button.setAccessibleName(tl("Continue Without Restoring"))
            self.continue_button.setToolTip(
                tl("Return to the document without opening a recovery draft.")
            )
            self.continue_button.setMinimumHeight(30)
            self.continue_button.clicked.connect(
                lambda _c=False: self._continue_without_restoring()
            )
        self.refresh_button = QPushButton(tl("Refresh"), self._card)
        self.refresh_button.setObjectName("sw-recover-refresh")
        self.refresh_button.setAccessibleName(tl("Refresh recovery drafts"))
        self.refresh_button.setToolTip(tl("Reload the local recovery drafts list."))
        self.refresh_button.setMinimumHeight(30)
        self.refresh_button.setMinimumWidth(0)
        self.refresh_button.clicked.connect(lambda _c=False: self.refresh())
        self._rebuild_actions_bar(compact=False)
        card_lay.addLayout(self._actions)

        self.list = QListWidget(self._card)
        self.list.setObjectName("sw-recover-list")
        self.list.setAccessibleName(tl("Recovery drafts"))
        self.list.setMinimumWidth(0)
        self.list.setSpacing(0)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.currentItemChanged.connect(self._update_actions)
        self.list.itemActivated.connect(self._restore_selected)
        self._draft_delegate = _DraftRowDelegate(self)
        self.list.setItemDelegate(self._draft_delegate)
        self.list.setMouseTracking(True)
        self._list_scroller = install_touch_scroll(
            self.list, horizontal=False, vertical=True
        )
        card_lay.addWidget(self.list, 1)

        self.status = QLabel(self._card)
        self.status.setObjectName("sw-recover-status")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.status.setMinimumWidth(0)
        card_lay.addWidget(self.status)
        root.addWidget(self._card, 1)

        self.apply_theme(theme)
        self.refresh()
        self._apply_responsive_layout()

    def _rebuild_actions_bar(self, *, compact: bool) -> None:
        while self._actions.count():
            self._actions.takeAt(0)
        if compact:
            self._actions.setDirection(QBoxLayout.Direction.TopToBottom)
            self._actions.addWidget(self.restore_button)
            self._actions.addWidget(self.discard_button)
            if self.continue_button is not None:
                self._actions.addWidget(self.continue_button)
            self._actions.addWidget(self.refresh_button)
        else:
            self._actions.setDirection(QBoxLayout.Direction.LeftToRight)
            self._actions.addWidget(self.discard_button)
            if self.continue_button is not None:
                self._actions.addWidget(self.continue_button)
            self._actions.addWidget(self.refresh_button)
            self._actions.addStretch(1)
            self._actions.addWidget(self.restore_button)

    def _apply_responsive_layout(self, *, force: bool = False) -> None:
        compact = 0 < self.width() <= 640
        if not force and self._responsive_ready and compact == self._compact:
            return
        self._responsive_ready = True
        self._compact = compact
        self._rebuild_actions_bar(compact=compact)
        buttons = [self.restore_button, self.discard_button, self.refresh_button]
        if self.continue_button is not None:
            buttons.append(self.continue_button)
        if compact:
            self._root_layout.setContentsMargins(14, 12, 14, 12)
            self._root_layout.setSpacing(10)
            for button in buttons:
                button.setMinimumHeight(44)
                button.setMinimumWidth(0)
                button.setSizePolicy(
                    QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
                )
        else:
            self._root_layout.setContentsMargins(24, 20, 24, 20)
            self._root_layout.setSpacing(12)
            for button in buttons:
                button.setMinimumHeight(30)
                button.setMinimumWidth(0)
                button.setSizePolicy(
                    QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
                )

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._apply_responsive_layout()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def finish_scroll_animation(self) -> None:
        """Jump the recovery list's active smooth-scroll animation to its end."""
        if self._list_scroller is not None:
            self._list_scroller.finish_animation()

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        self.setPalette(build_palette(theme))
        t = tokens_for(theme)
        self._title.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        self._subtitle.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_muted})
        )
        self._restore_note.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_secondary})
        )
        self.security_warning.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.danger_ink})
        )
        self._card_heading.setPalette(
            palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_primary})
        )
        self._sync_status_palette()
        self._card.setStyleSheet(
            f"QFrame#sw-recover-card {{ background: {t.surface_subtle}; "
            f"border: 1px solid {t.border_subtle}; border-radius: {RADIUS_SM}px; }}"
        )
        self.list.setStyleSheet(
            f"QListWidget#sw-recover-list {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; border: 1px solid {t.border_subtle}; "
            f"border-radius: {RADIUS_SM}px; padding: 0px; outline: 0; }}"
            f"QListWidget#sw-recover-list::item {{ border: 0; padding: 0; }}"
            f"QListWidget#sw-recover-list::item:selected {{ background: transparent; }}"
        )
        bar_qss = scrollbar_stylesheet(theme)
        self.list.verticalScrollBar().setStyleSheet(bar_qss)
        self.list.horizontalScrollBar().setStyleSheet(bar_qss)
        _style_recover_button(self.refresh_button, theme)
        _style_recover_button(self.discard_button, theme)
        if self.continue_button is not None:
            _style_recover_button(self.continue_button, theme)
        style_primary_button(self.restore_button, theme)
        self.restore_button.setStyleSheet(
            f"QPushButton {{ background: {t.accent_fill}; color: {t.accent_ink}; "
            f"border: 1px solid {t.accent_fill}; border-radius: {RADIUS_SM}px; "
            "padding: 5px 14px; font-weight: 600; }"
            f"QPushButton:hover {{ background: {t.accent_hover_fill}; "
            f"border-color: {t.accent_hover_fill}; }}"
            f"QPushButton:disabled {{ background: {t.accent_subtle}; "
            f"color: {t.ink_muted}; border: 1px solid {t.border_subtle}; }}"
        )
        self.restore_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list.viewport().update()
        self._apply_responsive_layout(force=True)
        pin_text_ink_deep(self, theme=theme)

    def _sync_status_palette(self) -> None:
        t = tokens_for(self._theme)
        self.status.setPalette(
            palette_with(
                self._theme,
                {
                    QPalette.ColorRole.WindowText: (
                        t.danger_ink if self._status_error else t.ink_muted
                    )
                },
            )
        )

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status.setText(text)
        if error != self._status_error:
            self._status_error = error
            self._sync_status_palette()

    def refresh(self) -> None:
        self.list.clear()
        security = self.store.security_status()
        if security.warning:
            self.security_warning.setText(security.warning)
            self.security_warning.setVisible(True)
        else:
            self.security_warning.setText("")
            self.security_warning.setVisible(False)
        self._storage_available = bool(security.encrypted)
        if not self._storage_available:
            drafts: tuple[Any, ...] = ()
        else:
            drafts = self.store.drafts()
        for draft in drafts:
            local_dt = draft.modified.astimezone()
            when = local_dt.strftime("%d-%m-%Y %H:%M")
            when_full = local_dt.strftime("%d-%m-%Y %H:%M:%S")
            details = f"{draft.title}  -  {when}"
            text = f"{details}\n{draft.preview}" if draft.preview else details
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, draft.id)
            item.setData(Qt.ItemDataRole.UserRole + 1, draft.title)
            item.setData(Qt.ItemDataRole.UserRole + 2, when)
            item.setData(Qt.ItemDataRole.UserRole + 3, draft.preview or "")
            item.setData(Qt.ItemDataRole.UserRole + 4, tl("DRAFT"))
            item.setToolTip(tl("Saved snapshot from {when}").format(when=when_full))
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
            self.list.setVisible(True)
            count = self.list.count()
            if count == 1:
                self._set_status(tl("1 recovery draft ready."))
            else:
                self._set_status(
                    tl("{count} recovery drafts ready.").format(count=count)
                )
        else:
            self.list.setVisible(False)
            if self._storage_available:
                self._set_status(
                    tl("No recovery drafts yet. "
                       "AutoRecovery saves unsaved edits every minute.")
                )
            else:
                self._set_status(tl("Recovery storage is unavailable on this device."))
        self._update_actions()

    def _update_actions(self) -> None:
        selected = (
            self.list.currentItem() is not None
            and not self._busy
            and self._storage_available
        )
        self.restore_button.setEnabled(selected)
        self.discard_button.setEnabled(selected)
        self.refresh_button.setEnabled(not self._busy)
        if self.continue_button is not None:
            self.continue_button.setEnabled(True)

    def _continue_without_restoring(self) -> None:
        if self._continue is not None:
            self._continue()

    def _restore_selected(self) -> None:
        if self._busy or not self._storage_available:
            return
        item = self.list.currentItem()
        if item is None:
            return
        self._busy = True
        self._update_actions()
        try:
            self._restore(item.data(Qt.ItemDataRole.UserRole))
        except (OSError, ValueError, TypeError, KeyError) as error:
            self._set_status(str(error), error=True)
        finally:
            self._busy = False
            self._update_actions()

    def _discard_selected(self) -> None:
        if self._busy or not self._storage_available:
            return
        item = self.list.currentItem()
        if item is None:
            return
        response = QMessageBox.question(
            self,
            tl("Delete Local Copy"),
            tl("Delete the selected local recovery copy?\n"
               "Your original files are unaffected."),
        )
        if response != QMessageBox.StandardButton.Yes:
            return
        self._busy = True
        self._update_actions()
        try:
            self.store.discard(item.data(Qt.ItemDataRole.UserRole))
        except OSError as error:
            self._busy = False
            self._set_status(str(error), error=True)
            self._update_actions()
        else:
            self._busy = False
            self.refresh()
