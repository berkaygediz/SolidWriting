# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Meshranium v2 bottom-left consent popup / mobile bottom-sheet overlay."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QFont, QMouseEvent, QTouchEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from solidwriting.ui.i18n import get_active_locale, tl
from solidwriting.ui.mobile_sheet import (
    SheetGrip,
    SwipeDownTracker,
    is_mobile_viewport,
    sheet_top_inset,
)
from solidwriting.ui.native_theme import ThemeName, build_palette
from solidwriting.ui.responsive import clamp_dialog_size
from solidwriting.ui.ui_tokens import RADIUS_LG, RADIUS_SM, style_primary_button, tokens_for

__all__ = ["MeshraniumConsentPopup", "MeshraniumConsentProposal"]

_APP_NAMES: dict[str, str] = {
    "connect": "Meshranium Connect",
    "llm": "Local LLM",
    "mobile": "Meshranium Mobile",
    "scheme": "Meshranium Links",
    "solidwriting": "SolidWriting",
    "ukick": "uKick",
}


@dataclass(slots=True)
class MeshraniumConsentProposal:
    """Staged incoming Meshranium payload awaiting user consent."""

    preview_token: str
    source_app: str
    action: str
    title: str
    preview_text: str
    targets: tuple[tuple[str, str], ...]
    default_target: str
    on_apply: Callable[[str], str]
    on_undo: Callable[[], bool] | None = None


class MeshraniumConsentPopup(QFrame):
    """Non-blocking consent popup: bottom-left on desktop, bottom sheet on mobile."""

    def __init__(self, parent: QWidget, *, theme: ThemeName = "light") -> None:
        super().__init__(parent)
        self.setObjectName("sw-meshranium-consent-popup")
        self._theme: ThemeName = theme
        self._locale = get_active_locale()
        self._proposal: MeshraniumConsentProposal | None = None
        self._applied = False
        self._mobile = False
        self._swipe = SwipeDownTracker()
        self._swipe_pressed = False
        self._swipe_origin = self.pos()
        self._drag_widget: QWidget | None = None
        self._key_window: QWidget | None = None

        root = QVBoxLayout(self)
        self._root = root
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        self._handle = SheetGrip(self)
        self._handle.setObjectName("sw-mesh-consent-handle")
        self._handle.setAccessibleName("Drag down to dismiss")
        self._handle.hide()
        self._handle.installEventFilter(self)
        root.addWidget(self._handle)

        head = QHBoxLayout()
        head.setSpacing(8)
        self._source_badge = QLabel(tl("Meshranium request"), self)
        self._source_badge.setObjectName("sw-mesh-consent-badge")
        bf = self._source_badge.font()
        bf.setPixelSize(10)
        bf.setWeight(QFont.Weight.Bold)
        self._source_badge.setFont(bf)
        self._title_lbl = QLabel("", self)
        self._title_lbl.setObjectName("sw-mesh-consent-title")
        tf = self._title_lbl.font()
        tf.setPixelSize(13)
        tf.setWeight(QFont.Weight.DemiBold)
        self._title_lbl.setFont(tf)
        self._title_lbl.setWordWrap(True)
        head.addWidget(self._source_badge, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self._title_lbl, 1)
        root.addLayout(head)
        self._title_lbl.installEventFilter(self)

        self._hint_lbl = QLabel("", self)
        self._hint_lbl.setObjectName("sw-mesh-consent-hint")
        self._hint_lbl.setWordWrap(True)
        root.addWidget(self._hint_lbl)

        self._preview_lbl = QLabel("", self)
        self._preview_lbl.setObjectName("sw-mesh-consent-preview")
        self._preview_lbl.setWordWrap(True)
        self._preview_lbl.setMaximumHeight(92)
        root.addWidget(self._preview_lbl)

        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        self._target_lbl = QLabel(tl("Target:"), self)
        self._target_combo = QComboBox(self)
        self._target_combo.setObjectName("sw-mesh-consent-target")
        self._target_combo.setAccessibleName(tl("Target"))
        target_row.addWidget(self._target_lbl)
        target_row.addWidget(self._target_combo, 1)
        root.addLayout(target_row)

        self._status_lbl = QLabel("", self)
        self._status_lbl.setObjectName("sw-mesh-consent-status")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.hide()
        root.addWidget(self._status_lbl)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        self.apply_btn = QPushButton(tl("Apply"), self)
        self.apply_btn.setObjectName("sw-mesh-consent-apply")
        self.apply_btn.clicked.connect(self._apply)
        self.undo_btn = QPushButton(tl("Undo"), self)
        self.undo_btn.setObjectName("sw-mesh-consent-undo")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._undo)
        self.cancel_btn = QPushButton(tl("Cancel"), self)
        self.cancel_btn.setObjectName("sw-mesh-consent-cancel")
        self.cancel_btn.clicked.connect(self._cancel)
        btns.addWidget(self.apply_btn)
        btns.addWidget(self.undo_btn)
        btns.addStretch(1)
        btns.addWidget(self.cancel_btn)
        root.addLayout(btns)

        self.apply_theme(theme)
        self.hide()

    def apply_theme(self, theme: ThemeName) -> None:
        self._theme = theme
        self.setPalette(build_palette(theme))
        self._handle.setPalette(build_palette(theme))
        t = tokens_for(theme)
        self.setStyleSheet(
            f"QFrame#sw-meshranium-consent-popup {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; border: 1px solid {t.border_strong}; "
            f"border-radius: {RADIUS_LG}px; }}"
            f"QLabel#sw-mesh-consent-badge {{ background: {t.accent_subtle}; "
            f"color: {t.accent_text}; border-radius: {RADIUS_SM}px; padding: 2px 6px; }}"
            f"QLabel#sw-mesh-consent-hint {{ color: {t.ink_secondary}; }}"
            f"QLabel#sw-mesh-consent-status {{ color: {t.ink_secondary}; }}"
            f"QLabel#sw-mesh-consent-preview {{ background: {t.surface_subtle}; "
            f"color: {t.ink_secondary}; border: 1px solid {t.border_subtle}; "
            f"border-radius: {RADIUS_SM}px; padding: 6px 8px; }}"
            f"QComboBox#sw-mesh-consent-target {{ background: {t.surface_window}; "
            f"color: {t.ink_primary}; border: 1px solid {t.border_strong}; "
            f"border-radius: {RADIUS_SM}px; padding: 3px 8px; }}"
            f"QPushButton#sw-mesh-consent-undo, QPushButton#sw-mesh-consent-cancel {{ "
            f"background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: {RADIUS_SM}px; "
            f"padding: 5px 10px; min-height: 28px; }}"
            f"QPushButton#sw-mesh-consent-undo:hover, QPushButton#sw-mesh-consent-cancel:hover {{ "
            f"background: {t.surface_hover}; }}"
        )
        style_primary_button(self.apply_btn, theme)

    def present(self, proposal: MeshraniumConsentProposal) -> None:
        self._locale = get_active_locale()
        self._proposal = proposal
        self._applied = False
        source_key = proposal.source_app.strip().lower()
        source_label = _APP_NAMES.get(source_key, proposal.source_app.strip() or "Meshranium")
        self._source_badge.setText(f"{source_label} · {tl('Meshranium')}")
        self._source_badge.setAccessibleName(
            tl("Request from {app}").format(app=source_label)
        )
        self._title_lbl.setText(
            proposal.title.strip() or tl("Incoming Meshranium content")
        )
        self._hint_lbl.setText(
            tl("Review before applying. Nothing changes until you choose Apply.")
        )
        preview = proposal.preview_text.strip() or tl("No preview available.")
        self._preview_lbl.setText(preview[:360] + ("..." if len(preview) > 360 else ""))
        self._preview_lbl.setAccessibleName(tl("Content preview"))
        self._target_lbl.setText(tl("Target:"))
        self._target_combo.setAccessibleName(tl("Target"))
        self._target_combo.clear()
        for tid, label in proposal.targets:
            self._target_combo.addItem(label, tid)
        idx = self._target_combo.findData(proposal.default_target)
        if idx >= 0:
            self._target_combo.setCurrentIndex(idx)
        self.apply_btn.setText(tl("Apply"))
        self.apply_btn.setAccessibleName(tl("Apply"))
        self.apply_btn.setEnabled(True)
        self.undo_btn.setText(tl("Undo"))
        self.undo_btn.setAccessibleName(tl("Undo"))
        self.undo_btn.setEnabled(False)
        self.cancel_btn.setText(tl("Cancel"))
        self.cancel_btn.setAccessibleName(tl("Cancel"))
        self._status_lbl.hide()
        self.reposition()
        parent = self.parentWidget()
        parent_window = parent.window() if parent is not None else None
        if parent_window is not None and parent_window is not self._key_window:
            if self._key_window is not None:
                self._key_window.removeEventFilter(self)
            self._key_window = parent_window
            parent_window.installEventFilter(self)
        self.show()
        self.raise_()

    def _set_mobile_metrics(self, mobile: bool) -> None:
        if self._mobile == mobile and self._handle.isHidden() != mobile:
            return
        self._mobile = mobile
        self._handle.setVisible(mobile)
        margin = 4 if mobile else 12
        self._root.setContentsMargins(
            10 if mobile else 14,
            margin,
            10 if mobile else 14,
            10 if mobile else 12,
        )
        if mobile:
            self.apply_btn.setFixedHeight(44)
            self.undo_btn.setFixedHeight(44)
            self.cancel_btn.setFixedHeight(44)
            self._target_combo.setFixedHeight(44)
            self._preview_lbl.setMaximumHeight(92)
        else:
            for widget in (
                self.apply_btn,
                self.undo_btn,
                self.cancel_btn,
                self._target_combo,
            ):
                widget.setMinimumHeight(0)
                widget.setMaximumHeight(16777215)
            self._preview_lbl.setMaximumHeight(92)

    def reposition(self, *, bottom_clearance: int = 34) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        pw = max(320, parent.width())
        ph = max(240, parent.height())
        mobile = is_mobile_viewport(pw, ph, parent)
        self._set_mobile_metrics(mobile)
        if mobile:
            margin = 8
            top_inset = sheet_top_inset(ph)
            clearance = max(margin, bottom_clearance)
            max_w = max(1, pw - 2 * margin)
            max_h = max(180, ph - top_inset - clearance)
            self.setMinimumHeight(0)
            self.setMaximumHeight(max_h)
            self._preview_lbl.setMaximumHeight(92 if max_h >= 360 else 48)
            self.adjustSize()
            desired_h = min(max_h, max(180, self.sizeHint().height()))
            w, h = clamp_dialog_size(max_w, desired_h, pw, ph, margin=2 * margin)
            w = min(w, max_w)
            h = min(h, max_h)
            self.setFixedWidth(w)
            self.resize(w, h)
            self.move(margin, max(top_inset, ph - h - clearance))
        else:
            w = min(380, pw - 28)
            self.setFixedWidth(w)
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.adjustSize()
            h = min(ph - 32, max(180, self.sizeHint().height()))
            self.resize(w, h)
            self.move(14, max(12, ph - h - max(14, bottom_clearance)))

    # -- mobile swipe-down dismiss -----------------------------------------

    def _event_pos(self, event: QEvent) -> QPointF | None:
        if isinstance(event, QMouseEvent):
            return event.globalPosition()
        if isinstance(event, QTouchEvent):
            points = list(event.points())
            if points:
                return QPointF(points[0].globalPosition())
        return None

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if obj is self._key_window:
            if event.type() == QEvent.Type.KeyPress and self.isVisible():
                key = getattr(event, "key", lambda: None)()
                if key in (Qt.Key.Key_Escape, Qt.Key.Key_Back):
                    event.accept()
                    self._cancel()
                    return True
            return False
        if not self._mobile or obj not in (self._handle, self._title_lbl):
            return False
        etype = event.type()
        if etype == QEvent.Type.MouseButtonPress:
            mouse = event
            if not isinstance(mouse, QMouseEvent) or mouse.button() != Qt.MouseButton.LeftButton:
                return False
            pos = mouse.globalPosition()
            self._begin_drag(obj, pos, float(mouse.timestamp() or 0))
            return False
        if etype == QEvent.Type.MouseMove and self._swipe_pressed:
            gpos = self._event_pos(event)
            if gpos is not None:
                return self._move_drag(
                    gpos, float(getattr(event, "timestamp", lambda: 0)() or 0)
                )
            return False
        if etype == QEvent.Type.MouseButtonRelease and self._swipe_pressed:
            gpos = self._event_pos(event)
            if gpos is not None:
                return self._end_drag(
                    gpos, float(getattr(event, "timestamp", lambda: 0)() or 0)
                )
            return False
        if etype == QEvent.Type.TouchBegin:
            gpos = self._event_pos(event)
            if gpos is not None:
                self._begin_drag(obj, gpos, 0.0)
            return False
        if etype == QEvent.Type.TouchUpdate and self._swipe_pressed:
            gpos = self._event_pos(event)
            if gpos is not None:
                return self._move_drag(gpos, 0.0)
            return False
        if etype == QEvent.Type.TouchEnd and self._swipe_pressed:
            gpos = self._event_pos(event)
            if gpos is not None:
                return self._end_drag(gpos, 0.0)
            return False
        if etype == QEvent.Type.TouchCancel and self._swipe_pressed:
            self._cancel_drag()
        return False

    def _now_ms(self, event_ts: float) -> float:
        import time

        if event_ts > 0:
            return event_ts
        return time.monotonic() * 1000.0

    def _begin_drag(self, obj: QObject, pos: QPointF, timestamp: float) -> None:
        if not isinstance(obj, QWidget):
            return
        self._swipe_pressed = True
        self._drag_widget = obj
        self._swipe_origin = self.pos()
        self._swipe.press(pos.x(), pos.y(), self._now_ms(timestamp))

    def _move_drag(self, pos: QPointF, timestamp: float) -> bool:
        if not self._swipe.move(pos.x(), pos.y(), self._now_ms(timestamp)):
            return False
        self.move(self._swipe_origin.x(), self._swipe_origin.y() + int(round(self._swipe.distance)))
        return True

    def _end_drag(self, pos: QPointF, timestamp: float) -> bool:
        was_active = self._swipe.active
        dismiss = self._swipe.release(pos.x(), pos.y(), self._now_ms(timestamp))
        self._swipe_pressed = False
        self._drag_widget = None
        if dismiss:
            self._cancel()
            return True
        if was_active:
            self.move(self._swipe_origin)
            return True
        return False

    def _cancel_drag(self) -> None:
        self._swipe.cancel()
        self._swipe_pressed = False
        self._drag_widget = None
        self.move(self._swipe_origin)

    def _apply(self) -> None:
        prop = self._proposal
        if prop is None or self._applied:
            return
        target = str(self._target_combo.currentData() or prop.default_target)
        summary = prop.on_apply(target) or tl("Applied.")
        self._applied = True
        self.apply_btn.setEnabled(False)
        self.undo_btn.setEnabled(prop.on_undo is not None)
        self.cancel_btn.setText(tl("Dismiss"))
        self.cancel_btn.setAccessibleName(tl("Dismiss"))
        self._status_lbl.setText(summary)
        self._status_lbl.setAccessibleName(summary)
        self._status_lbl.show()
        self.reposition()

    def _undo(self) -> None:
        prop = self._proposal
        if prop is None or not self._applied or prop.on_undo is None:
            return
        if prop.on_undo():
            self._applied = False
            self.apply_btn.setEnabled(True)
            self.undo_btn.setEnabled(False)
            self.cancel_btn.setText(tl("Cancel"))
            self.cancel_btn.setAccessibleName(tl("Cancel"))
            self._status_lbl.setText(tl("Undone."))
            self._status_lbl.setAccessibleName(tl("Undone."))
            self._status_lbl.show()
            self.reposition()

    def _cancel(self) -> None:
        self._proposal = None
        if self._key_window is not None:
            self._key_window.removeEventFilter(self)
            self._key_window = None
        self.hide()
