# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 3 native Qt dialogs, side panes, and overlays.

Includes:
- ``WatermarkConfig`` & ``WatermarkDialog`` (Design tab)
- ``ReadAloudBar`` (Review tab, focus-safe viewport playback bar)
- ``AccessibilityIssue``, ``audit_document_accessibility`` & ``AccessibilityCheckerPane``
- ``DocumentTreeInspectorPane`` (working Developer tab AST browser + Builder `.py` export)
- ``MailMergeEngine`` & ``MailMergeDialog`` (Mailings tab)
- ``ReadingModeToolbar`` & ``MarkdownSourceOverlay`` (View tab modes)
- ``KeyTipsOverlay`` & ``CustomizeShortcutsDialog`` (KeyTips & Shortcut customizer)
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from solidwriting.editor.paragraph_tools import export_builder_python_code
from solidwriting.model.document import Document, ImageBlock, Paragraph, ShapeBlock, TableBlock
from solidwriting.ui.icons import ICONS
from solidwriting.ui.mobile_sheet import (
    AdaptiveDialog,
    apply_mobile_touch_targets,
    dialog_viewport_bounds,
    infer_theme_name,
    install_touch_scroll,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import (
    ThemeName,
    build_palette,
    pin_text_ink_deep,
    resolve_theme_name,
    scrollbar_stylesheet,
)
from solidwriting.ui.responsive import clamp_dialog_size
from solidwriting.ui.ribbon_widgets import set_control_icon
from solidwriting.ui.speech_engine import SpeechEngine
from solidwriting.ui.ui_tokens import style_primary_button, tokens_for

__all__ = [
    "AccessibilityCheckerPane",
    "AccessibilityIssue",
    "CustomizeShortcutsDialog",
    "DocumentTreeInspectorPane",
    "KeyTipsOverlay",
    "MailMergeDialog",
    "MailMergeEngine",
    "MarkdownSourceOverlay",
    "ReadAloudBar",
    "ReadingModeToolbar",
    "WATERMARK_PRESETS",
    "WatermarkConfig",
    "WatermarkDialog",
    "audit_document_accessibility",
]


def _clamp_dialog_to_viewport(dialog: QDialog, ideal_w: int, ideal_h: int) -> None:
    """Clamp a modal dialog inside its parent window or active screen bounds."""
    parent = dialog.parentWidget()
    if parent is not None and parent.width() > 0 and parent.height() > 0:
        vw, vh = parent.width(), parent.height()
    else:
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            vw, vh = avail.width(), avail.height()
        else:
            vw, vh = ideal_w + 32, ideal_h + 32
    cw, ch = clamp_dialog_size(ideal_w, ideal_h, vw, vh)
    dialog.setMinimumSize(min(cw, dialog.minimumWidth()), min(ch, dialog.minimumHeight()))
    dialog.resize(cw, ch)

WATERMARK_PRESETS: Final[tuple[str, ...]] = (
    "DRAFT",
    "CONFIDENTIAL",
    "DO NOT COPY",
    "SAMPLE",
    "ASAP",
    "URGENT",
)


@dataclass(frozen=True, slots=True)
class WatermarkConfig:
    """Document watermark settings."""

    text: str
    diagonal: bool = True
    opacity: float = 0.25
    color: str = "#888888"


class WatermarkDialog(AdaptiveDialog):
    """Native dialog to configure or remove a page text watermark."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        initial: WatermarkConfig | None = None,
    ) -> None:
        super().__init__(parent)
        theme = infer_theme_name(parent)
        self.setWindowTitle("Watermark")
        self.setAccessibleName("Watermark")
        self.setMinimumWidth(280)
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(theme))
        self.result_config: WatermarkConfig | None = initial
        self.removed: bool = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        form = QFormLayout()

        self._preset = QComboBox(self)
        self._preset.addItem("(Custom)")
        self._preset.addItems(list(WATERMARK_PRESETS))
        self._preset.currentTextChanged.connect(self._on_preset_changed)
        form.addRow("Preset:", self._preset)

        self._text = QLineEdit(self)
        self._text.setPlaceholderText("CONFIDENTIAL")
        if initial is not None:
            self._text.setText(initial.text)
        form.addRow("Text:", self._text)

        self._diag = QCheckBox("Diagonal layout", self)
        self._diag.setChecked(True if initial is None else initial.diagonal)
        form.addRow("", self._diag)

        self._opacity = QSlider(Qt.Orientation.Horizontal, self)
        self._opacity.setRange(5, 80)
        self._opacity.setValue(int((initial.opacity if initial else 0.25) * 100))
        form.addRow("Opacity:", self._opacity)

        layout.addLayout(form)

        row = QHBoxLayout()
        remove_btn = QPushButton("Remove Watermark", self)
        remove_btn.clicked.connect(self._on_remove)
        row.addWidget(remove_btn)
        row.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        layout.addLayout(row)
        pin_text_ink_deep(self, theme=theme)
        _clamp_dialog_to_viewport(self, 380, 220)
        self.configure_mobile_sheet(
            prefix="sw-watermark",
            title="Watermark",
            theme=theme,
            on_dismiss=self.reject,
            full_screen=None,
        )

    def _on_preset_changed(self, text: str) -> None:
        if text in WATERMARK_PRESETS:
            self._text.setText(text)

    def _on_remove(self) -> None:
        self.removed = True
        self.result_config = None
        self.accept()

    def _on_accept(self) -> None:
        txt = self._text.text().strip()
        if not txt:
            self.removed = True
            self.result_config = None
        else:
            self.removed = False
            self.result_config = WatermarkConfig(
                text=txt,
                diagonal=self._diag.isChecked(),
                opacity=self._opacity.value() / 100.0,
            )
        self.accept()


class ReadAloudBar(QFrame):
    """Focus-safe viewport playback bar for Read Aloud (Play/Pause, Prev/Next, Speed)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_step: Callable[[int], str] | None = None,
        on_close: Callable[[], None] | None = None,
        speech_engine: SpeechEngine | None = None,
        progress_fn: Callable[[], tuple[int, int]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("read-aloud-bar")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._on_step = on_step
        self._on_close = on_close
        self._progress_fn = progress_fn
        self._speech = speech_engine if speech_engine is not None else SpeechEngine()
        self._playing = False
        self._speed = 1.0
        self._last_text = ""
        self._compact: bool | None = None
        self._theme: ThemeName = infer_theme_name(parent)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(250)
        self._poll_timer.timeout.connect(self._on_poll_speech)

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(10, 6, 10, 6)
        self._grid.setHorizontalSpacing(6)
        self._grid.setVerticalSpacing(6)

        self._prev_btn = QPushButton(self)
        self._prev_btn.setObjectName("sw-ra-prev")
        self._prev_btn.setAccessibleName("Previous sentence")
        self._prev_btn.setToolTip("Previous sentence")
        self._play_btn = QPushButton("Play", self)
        self._play_btn.setObjectName("sw-ra-play")
        self._play_btn.setAccessibleName("Play or pause Read Aloud")
        self._play_btn.setToolTip("Play / Pause")
        self._next_btn = QPushButton(self)
        self._next_btn.setObjectName("sw-ra-next")
        self._next_btn.setAccessibleName("Next sentence")
        self._next_btn.setToolTip("Next sentence")
        for b in (self._prev_btn, self._play_btn, self._next_btn):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prev_btn.clicked.connect(lambda: self._step(-1))
        self._play_btn.clicked.connect(self.toggle_play)
        self._next_btn.clicked.connect(lambda: self._step(+1))

        self._speed_combo = QComboBox(self)
        self._speed_combo.setObjectName("sw-ra-speed")
        self._speed_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._speed_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._speed_combo.addItems(["0.75x", "1.0x", "1.25x", "1.5x", "2.0x"])
        self._speed_combo.setCurrentText("1.0x")
        self._speed_combo.currentTextChanged.connect(self._on_speed_changed)

        self._skip_citations = QCheckBox("Skip citations", self)
        self._skip_citations.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._skip_citations.setCursor(Qt.CursorShape.PointingHandCursor)
        self._skip_citations.setChecked(True)

        self._progress_lbl = QLabel("", self)
        self._progress_lbl.setObjectName("sw-ra-progress")

        self._status = QLabel("Ready to read", self)
        self._status.setObjectName("sw-ra-status")
        self._status.setMaximumWidth(240)

        self._close_btn = QPushButton(self)
        self._close_btn.setObjectName("sw-ra-close")
        self._close_btn.setAccessibleName("Close Read Aloud")
        self._close_btn.setToolTip("Close Read Aloud")
        self._close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.clicked.connect(self._handle_close)

        self.set_compact(False)
        self.apply_theme(self._theme)
        self.hide()

    def set_compact(self, compact: bool) -> None:
        """Reflow playback controls into two touch-friendly rows on mobile."""
        compact = bool(compact)
        if self._compact == compact:
            return
        self._compact = compact
        widgets = (
            self._prev_btn,
            self._play_btn,
            self._next_btn,
            self._speed_combo,
            self._skip_citations,
            self._progress_lbl,
            self._status,
            self._close_btn,
        )
        for w in widgets:
            self._grid.removeWidget(w)
        for col in range(8):
            self._grid.setColumnStretch(col, 0)
        if compact:
            self._grid.addWidget(self._prev_btn, 0, 0)
            self._grid.addWidget(self._play_btn, 0, 1)
            self._grid.addWidget(self._next_btn, 0, 2)
            self._grid.addWidget(self._speed_combo, 0, 3)
            self._grid.addWidget(self._progress_lbl, 0, 4)
            self._grid.addWidget(
                self._close_btn,
                0,
                5,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            )
            self._grid.addWidget(self._status, 1, 0, 1, 4)
            self._grid.addWidget(
                self._skip_citations,
                1,
                4,
                1,
                2,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            )
            self._grid.setColumnStretch(4, 1)
            self._status.setMaximumWidth(16777215)
            self._prev_btn.setFixedSize(44, 44)
            self._play_btn.setMinimumHeight(44)
            self._next_btn.setFixedSize(44, 44)
            self._speed_combo.setMinimumHeight(40)
            self._close_btn.setFixedSize(44, 44)
        else:
            self._grid.addWidget(self._prev_btn, 0, 0)
            self._grid.addWidget(self._play_btn, 0, 1)
            self._grid.addWidget(self._next_btn, 0, 2)
            self._grid.addWidget(self._speed_combo, 0, 3)
            self._grid.addWidget(self._skip_citations, 0, 4)
            self._grid.addWidget(self._progress_lbl, 0, 5)
            self._grid.addWidget(self._status, 0, 6)
            self._grid.addWidget(self._close_btn, 0, 7)
            self._grid.setColumnStretch(6, 1)
            self._status.setMaximumWidth(240)
            self._prev_btn.setFixedSize(30, 30)
            self._play_btn.setMinimumHeight(30)
            self._next_btn.setFixedSize(30, 30)
            self._speed_combo.setMinimumHeight(28)
            self._close_btn.setFixedSize(28, 28)
        self._grid.activate()
        self.updateGeometry()

    def _refresh_icons(self) -> None:
        t = tokens_for(self._theme)
        ink = t.ink_primary
        set_control_icon(
            self._prev_btn, ICONS["skipPrev"].replace("currentColor", ink), 14, resize=False
        )
        set_control_icon(
            self._next_btn, ICONS["skipNext"].replace("currentColor", ink), 14, resize=False
        )
        play_icon = ICONS["pause"] if self._playing else ICONS["play"]
        set_control_icon(
            self._play_btn,
            play_icon.replace("currentColor", t.accent_ink),
            13,
            resize=False,
        )
        set_control_icon(
            self._close_btn, ICONS["close"].replace("currentColor", ink), 14, resize=False
        )

    def apply_theme(self, mode: str = "light") -> None:
        resolved = resolve_theme_name(mode)
        self._theme = resolved
        t = tokens_for(resolved)
        self.setPalette(build_palette(resolved))
        self.setStyleSheet(
            f"QFrame#read-aloud-bar {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 10px; }}"
            f"QLabel, QCheckBox {{ color: {t.ink_primary}; background: transparent; }}"
            f"QLabel#sw-ra-progress {{ color: {t.ink_muted}; font-size: 11px; "
            "font-weight: 600; padding: 0 4px; }"
            f"QPushButton {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; padding: 2px 8px; }}"
            f"QPushButton:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
            f"QPushButton#sw-ra-prev, QPushButton#sw-ra-next, QPushButton#sw-ra-close {{"
            " padding: 0px; }"
            f"QComboBox {{ background: {t.surface_window}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 6px; padding: 2px 8px; }}"
            f"QComboBox:hover {{ border-color: {t.accent_fill}; }}"
            f"QComboBox QAbstractItemView {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; selection-background-color: {t.accent_subtle}; "
            f"selection-color: {t.accent_text}; }}"
        )
        pin_text_ink_deep(self, theme=resolved)
        style_primary_button(self._play_btn, resolved)
        self._refresh_icons()

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def speed(self) -> float:
        return self._speed

    def set_preferences(self, speed: str, skip_citations: bool) -> None:
        index = self._speed_combo.findText(speed)
        if index >= 0:
            self._speed_combo.setCurrentIndex(index)
        self._skip_citations.setChecked(skip_citations)

    def _update_progress_label(self) -> None:
        if self._progress_fn is None:
            self._progress_lbl.setText("")
            return
        idx, total = self._progress_fn()
        self._progress_lbl.setText(f"{idx + 1} / {total}" if total > 0 else "")

    def toggle_play(self) -> None:
        self._playing = not self._playing
        self._play_btn.setText("Pause" if self._playing else "Play")
        self._refresh_icons()
        if self._playing:
            txt = self._on_step(0) if self._on_step is not None else self._last_text
            clean = self._set_preview_text(txt)
            self._update_progress_label()
            if clean:
                started = self._speech.speak(clean, speed=self._speed)
                if started:
                    self._poll_timer.start()
                elif not self._speech.available:
                    self._status.setText("Speech synthesis unavailable on this device")
        else:
            self._poll_timer.stop()
            self._speech.stop()

    def _on_poll_speech(self) -> None:
        if not self._playing:
            self._poll_timer.stop()
            return
        if not self._speech.available or self._speech.is_speaking:
            return
        if self._progress_fn is not None:
            idx, total = self._progress_fn()
            if total <= 0 or idx + 1 >= total:
                self.stop_speech()
                return
        prev_text = self._last_text
        self._step(+1)
        if not self._last_text or (self._progress_fn is None and self._last_text == prev_text):
            self.stop_speech()

    def _step(self, delta: int) -> None:
        if self._on_step is not None:
            clean = self._set_preview_text(self._on_step(delta))
            self._update_progress_label()
            if self._playing:
                if clean:
                    started = self._speech.speak(clean, speed=self._speed)
                    if started:
                        self._poll_timer.start()
                    elif not self._speech.available:
                        self._status.setText("Speech synthesis unavailable on this device")
                else:
                    self._poll_timer.stop()
                    self._speech.stop()

    def _set_preview_text(self, text: str) -> str:
        clean = text.strip()
        if self._skip_citations.isChecked():
            clean = re.sub(r"\([^)]*\d{4}[^)]*\)|\[\d+\]", "", clean).strip()
        self._last_text = clean
        self._status.setText((clean[:48] + "...") if len(clean) > 48 else (clean or "(Empty)"))
        return clean

    def _on_speed_changed(self, text: str) -> None:
        try:
            self._speed = float(text.rstrip("x"))
        except ValueError:
            self._speed = 1.0
        if self._playing and self._last_text:
            self._speech.speak(self._last_text, speed=self._speed)

    def stop_speech(self) -> None:
        """Stop active OS speech playback and reset Play button state."""
        self._poll_timer.stop()
        self._playing = False
        self._play_btn.setText("Play")
        self._refresh_icons()
        self._speech.stop()

    def hideEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        self._poll_timer.stop()
        super().hideEvent(event)  # type: ignore[arg-type]

    def _handle_close(self) -> None:
        self.stop_speech()
        self.hide()
        if self._on_close is not None:
            self._on_close()


@dataclass(frozen=True, slots=True)
class AccessibilityIssue:
    """One diagnosed accessibility finding in a document."""

    severity: str  # "error" | "warning" | "tip"
    code: str
    message: str
    block_id: str


def audit_document_accessibility(
    doc: Document,
    *,
    alt_texts: dict[str, str] | None = None,
) -> tuple[AccessibilityIssue, ...]:
    """Scan ``doc`` for missing Alt Text, skipped heading levels, and headerless tables."""
    issues: list[AccessibilityIssue] = []
    alts = alt_texts or {}
    last_heading_level = 0
    consecutive_blanks = 0

    for blk in doc.blocks:
        if isinstance(blk, ImageBlock):
            consecutive_blanks = 0
            alt = (blk.alt_text or alts.get(blk.id, "")).strip()
            if not alt:
                issues.append(
                    AccessibilityIssue(
                        severity="error",
                        code="missing-alt-text",
                        message=f"Picture ({blk.id}) is missing alternative text.",
                        block_id=blk.id,
                    )
                )
        elif isinstance(blk, TableBlock):
            consecutive_blanks = 0
            has_header = any(
                bool(r.props is not None and r.props.repeat_header) for r in blk.rows
            )
            if blk.rows and not has_header:
                issues.append(
                    AccessibilityIssue(
                        severity="warning",
                        code="table-missing-header",
                        message=f"Table ({blk.id}) has no header row marked.",
                        block_id=blk.id,
                    )
                )
        elif isinstance(blk, Paragraph):
            txt = "".join(r.text for r in blk.runs).strip()
            if not txt:
                consecutive_blanks += 1
                if consecutive_blanks == 2:
                    issues.append(
                        AccessibilityIssue(
                            severity="tip",
                            code="repeated-blank-paragraphs",
                            message="Repeated blank paragraphs used for spacing.",
                            block_id=blk.id,
                        )
                    )
            else:
                consecutive_blanks = 0
            lvl = getattr(blk.style, "outline_level", None)
            if isinstance(lvl, int) and lvl > 0:
                if last_heading_level > 0 and lvl > last_heading_level + 1:
                    issues.append(
                        AccessibilityIssue(
                            severity="warning",
                            code="skipped-heading-level",
                            message=f"Heading level jumped from H{last_heading_level} to H{lvl}.",
                            block_id=blk.id,
                        )
                    )
                last_heading_level = lvl
    return tuple(issues)


def _sync_pane_mobile_controls(
    pane: QWidget,
    close_btn: QPushButton,
    scroll_areas: tuple[QWidget, ...],
) -> None:
    """Raise pane touch targets and scroll gestures on compact host windows."""
    host = pane.parentWidget()
    width = host.width() if host is not None and host.width() > 0 else pane.width()
    height = host.height() if host is not None and host.height() > 0 else pane.height()
    mobile = is_mobile_viewport(width, height, pane)
    if mobile:
        close_btn.setFixedSize(44, 44)
        close_btn.setAccessibleName("Close panel")
        close_btn.setToolTip("Close")
        for area in scroll_areas:
            if hasattr(area, "viewport"):
                install_touch_scroll(area)  # type: ignore[arg-type]
        apply_mobile_touch_targets(pane, 44)
    else:
        close_btn.setFixedSize(28, 28)
        close_btn.setAccessibleName("Close panel")
        close_btn.setToolTip("Close")


class AccessibilityCheckerPane(QFrame):
    """Side pane listing accessibility findings with click-to-jump navigation."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_jump: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("accessibility-checker-pane")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(260)
        self._on_jump = on_jump
        self._on_close = on_close

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Accessibility Checker", self)
        tf = title.font()
        tf.setBold(True)
        title.setFont(tf)
        hdr.addWidget(title)
        hdr.addStretch(1)
        close_btn = QPushButton(self)
        close_btn.setObjectName("sw-pane-close")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setAccessibleName("Close panel")
        close_btn.setToolTip("Close")
        set_control_icon(close_btn, ICONS["close"], 14, resize=False)
        close_btn.clicked.connect(self._handle_close)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)
        self._close_btn = close_btn

        self._summary = QLabel("No issues found.", self)
        self._summary.setWordWrap(True)
        root.addWidget(self._summary)

        self._list = QListWidget(self)
        self._list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.setWordWrap(True)
        self._list.itemClicked.connect(self._on_item_clicked)
        root.addWidget(self._list, 1)

        self.apply_theme(infer_theme_name(parent))

    def _handle_close(self) -> None:
        if self._on_close is not None:
            self._on_close()
        else:
            self.hide()

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        _sync_pane_mobile_controls(self, self._close_btn, (self._list,))

    def apply_theme(self, mode: str = "light") -> None:
        resolved = resolve_theme_name(mode)
        t = tokens_for(resolved)
        self.setPalette(build_palette(resolved))
        self.setStyleSheet(
            f"QFrame#accessibility-checker-pane {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; border-left: 1px solid {t.border_subtle}; }}"
            f"QLabel {{ color: {t.ink_primary}; background: transparent; }}"
            f"QListWidget {{ background: {t.surface_window}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-radius: 4px; }}"
            f"QListWidget::item:hover {{ background: {t.surface_hover}; }}"
            f"QListWidget::item:selected {{ background: {t.accent_subtle}; "
            f"color: {t.accent_text}; }}"
            f"QPushButton#sw-pane-close {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 5px; padding: 0px; }}"
            f"QPushButton#sw-pane-close:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
        )
        set_control_icon(
            self._close_btn, ICONS["close"].replace("currentColor", t.ink_primary), 14, resize=False
        )
        sb = scrollbar_stylesheet(resolved)
        self._list.verticalScrollBar().setStyleSheet(sb)
        self._list.horizontalScrollBar().setStyleSheet(sb)
        pin_text_ink_deep(self, theme=resolved)

    def load_issues(self, issues: tuple[AccessibilityIssue, ...]) -> None:
        self._list.clear()
        if not issues:
            self._summary.setText("No accessibility issues found.")
            return
        self._summary.setText(f"{len(issues)} issue(s) found:")
        for issue in issues:
            item = QListWidgetItem(f"[{issue.severity.upper()}] {issue.message}")
            item.setData(Qt.ItemDataRole.UserRole, issue.block_id)
            self._list.addItem(item)

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        bid = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(bid, str) and self._on_jump is not None:
            self._on_jump(bid)


class DocumentTreeInspectorPane(QFrame):
    """Working Developer tab AST tree inspector + Python Builder code exporter."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_select_block: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("document-tree-inspector")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(300)
        self._on_select_block = on_select_block

        root = QVBoxLayout(self)
        hdr = QHBoxLayout()
        title = QLabel("Document Tree Inspector", self)
        tf = title.font()
        tf.setBold(True)
        title.setFont(tf)
        hdr.addWidget(title)
        hdr.addStretch(1)
        close_btn = QPushButton(self)
        close_btn.setObjectName("sw-pane-close")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setAccessibleName("Close panel")
        close_btn.setToolTip("Close")
        set_control_icon(close_btn, ICONS["close"], 14, resize=False)
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)
        self._close_btn = close_btn

        self._tree = QTreeWidget(self)
        self._tree.setHeaderLabels(["Block", "Summary"])
        self._tree.itemClicked.connect(self._on_item_clicked)
        root.addWidget(self._tree, 2)

        root.addWidget(QLabel("Builder Python Code:", self))
        self._code_view = QPlainTextEdit(self)
        self._code_view.setReadOnly(True)
        root.addWidget(self._code_view, 1)

        self.apply_theme(infer_theme_name(parent))

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        _sync_pane_mobile_controls(
            self, self._close_btn, (self._tree, self._code_view)
        )

    def apply_theme(self, mode: str = "light") -> None:
        resolved = resolve_theme_name(mode)
        t = tokens_for(resolved)
        self.setPalette(build_palette(resolved))
        self.setStyleSheet(
            f"QFrame#document-tree-inspector {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; border-left: 1px solid {t.border_subtle}; }}"
            f"QLabel {{ color: {t.ink_primary}; background: transparent; }}"
            f"QTreeWidget, QPlainTextEdit {{"
            f" background: {t.surface_window}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; }}"
            f"QPushButton#sw-pane-close {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 5px; padding: 0px; }}"
            f"QPushButton#sw-pane-close:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
        )
        set_control_icon(
            self._close_btn, ICONS["close"].replace("currentColor", t.ink_primary), 14, resize=False
        )
        sb = scrollbar_stylesheet(resolved)
        self._tree.verticalScrollBar().setStyleSheet(sb)
        self._code_view.verticalScrollBar().setStyleSheet(sb)
        pin_text_ink_deep(self, theme=resolved)

    def load_document(self, doc: Document) -> None:
        self._tree.clear()
        for idx, blk in enumerate(doc.blocks):
            if isinstance(blk, Paragraph):
                txt = "".join(r.text for r in blk.runs).strip()
                summary = (txt[:36] + "...") if len(txt) > 36 else (txt or "(empty)")
                item = QTreeWidgetItem([f"Paragraph #{idx} ({blk.id})", summary])
            elif isinstance(blk, TableBlock):
                rows = len(blk.rows)
                cols = len(blk.rows[0].cells) if blk.rows else 0
                item = QTreeWidgetItem([f"Table #{idx} ({blk.id})", f"{rows}x{cols}"])
            elif isinstance(blk, ImageBlock):
                item = QTreeWidgetItem(
                    [f"Image #{idx} ({blk.id})", f"{blk.width_px:.0f}x{blk.height_px:.0f}px"]
                )
            elif isinstance(blk, ShapeBlock):
                item = QTreeWidgetItem(
                    [
                        f"Shape #{idx} ({blk.id})",
                        f"{blk.geometry.preset} {blk.width_px:.0f}x{blk.height_px:.0f}",
                    ]
                )
            else:
                item = QTreeWidgetItem([f"Block #{idx} ({blk.id})", getattr(blk, "kind", "block")])
            item.setData(0, Qt.ItemDataRole.UserRole, blk.id)
            self._tree.addTopLevelItem(item)
        self._code_view.setPlainText(export_builder_python_code(doc))

    @property
    def builder_code(self) -> str:
        return self._code_view.toPlainText()

    def _on_item_clicked(self, item: QTreeWidgetItem) -> None:
        bid = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(bid, str) and self._on_select_block is not None:
            self._on_select_block(bid)


class MailMergeEngine:
    """CSV/JSON recipient loader and ``{{field}}`` template substitution engine."""

    def __init__(self) -> None:
        self.fields: tuple[str, ...] = ()
        self.records: list[dict[str, str]] = []
        self.current_index: int = 0

    def load_csv_bytes(self, data: bytes) -> int:
        text = self._decode_bytes(data)
        reader = csv.DictReader(io.StringIO(text))
        self.fields = tuple(reader.fieldnames or ())
        self.records = [
            {str(k): str(v or "") for k, v in row.items() if k is not None}
            for row in reader
        ]
        self.current_index = 0
        return len(self.records)

    def load_json_bytes(self, data: bytes) -> int:
        raw: Any = json.loads(self._decode_bytes(data))
        if not isinstance(raw, list):
            return 0
        recs: list[dict[str, str]] = []
        field_order: list[str] = []
        for entry in raw:
            if isinstance(entry, dict):
                rec = {str(k): str(v) for k, v in entry.items()}
                for k in rec:
                    if k not in field_order:
                        field_order.append(k)
                recs.append(rec)
        self.fields = tuple(field_order)
        self.records = recs
        self.current_index = 0
        return len(self.records)

    @staticmethod
    def _decode_bytes(data: bytes) -> str:
        for enc in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    def render_template(self, template: str, record_index: int | None = None) -> str:
        if not self.records:
            return template
        idx = self.current_index if record_index is None else record_index
        idx = max(0, min(idx, len(self.records) - 1))
        rec = self.records[idx]
        return re.sub(
            r"\{\{\s*([A-Za-z0-9_.\- ]+?)\s*\}\}",
            lambda m: rec.get(m.group(1).strip(), m.group(0)),
            template,
        )

    def render_all(self, template: str) -> list[str]:
        return [self.render_template(template, i) for i in range(len(self.records))]


class MailMergeDialog(AdaptiveDialog):
    """Interactive Mail Merge dialog for previewing & inserting merge fields."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        engine: MailMergeEngine | None = None,
        sample_template: str = "",
        on_insert_field: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        theme = infer_theme_name(parent)
        self.setWindowTitle("Mail Merge")
        self.setAccessibleName("Mail Merge")
        bounds = dialog_viewport_bounds(self)
        mobile = is_mobile_viewport(bounds[2], bounds[3], self)
        if mobile:
            self.setMinimumSize(240, 180)
        else:
            self.setMinimumSize(460, 340)
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(theme))
        self.engine = engine or MailMergeEngine()
        self._template = sample_template
        self._on_insert_field = on_insert_field
        self._loaded_path: Path | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        nav = QHBoxLayout()
        self._rec_lbl = QLabel("No recipients loaded", self)
        rec_font = self._rec_lbl.font()
        rec_font.setBold(True)
        self._rec_lbl.setFont(rec_font)
        nav.addWidget(self._rec_lbl, 1)
        prev_btn = QPushButton("Prev", self)
        next_btn = QPushButton("Next", self)
        prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        prev_btn.clicked.connect(lambda: self._move(-1))
        next_btn.clicked.connect(lambda: self._move(+1))
        nav.addWidget(prev_btn)
        nav.addWidget(next_btn)
        root.addLayout(nav)

        load_row = QHBoxLayout()
        self._load_btn = QPushButton("Load Recipients...", self)
        self._load_btn.setObjectName("sw-mail-merge-load")
        self._load_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._load_btn.clicked.connect(self._choose_recipients_file)
        self._reload_btn = QPushButton("Reload", self)
        self._reload_btn.setObjectName("sw-mail-merge-reload")
        self._reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reload_btn.setEnabled(False)
        self._reload_btn.clicked.connect(self._reload_recipients)
        load_row.addWidget(self._load_btn)
        load_row.addWidget(self._reload_btn)
        load_row.addStretch(1)
        root.addLayout(load_row)

        self._error_lbl = QLabel("", self)
        self._error_lbl.setObjectName("sw-mail-merge-error")
        self._error_lbl.setWordWrap(True)
        self._error_lbl.hide()
        root.addWidget(self._error_lbl)

        field_row = QHBoxLayout()
        self._field_combo = QComboBox(self)
        self._field_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        insert_btn = QPushButton("Insert Merge Field", self)
        insert_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        insert_btn.clicked.connect(self._insert_selected_field)
        field_row.addWidget(self._field_combo, 1)
        field_row.addWidget(insert_btn)
        root.addLayout(field_row)

        self._preview = QPlainTextEdit(self)
        self._preview.setReadOnly(True)
        install_touch_scroll(self._preview)
        root.addWidget(self._preview, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        for btn in buttons.buttons():
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        root.addWidget(buttons)
        t = tokens_for(resolve_theme_name(theme))
        self.setStyleSheet(
            f"QDialog {{ background: {t.surface_window}; color: {t.ink_primary}; }}"
            f"QLabel {{ color: {t.ink_primary}; background: transparent; }}"
            f"QLabel#sw-mail-merge-error {{ color: {t.danger_ink}; }}"
            f"QPushButton {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 6px; padding: 5px 12px; }}"
            f"QPushButton:hover {{ background: {t.surface_hover}; border-color: {t.accent_fill}; }}"
            f"QPushButton:disabled {{ color: {t.disabled_ink}; border-color: {t.border_subtle}; }}"
            f"QComboBox {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 6px; padding: 4px 10px; }}"
            f"QPlainTextEdit {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; padding: 8px; }}"
        )
        sb = scrollbar_stylesheet(resolve_theme_name(theme))
        self._preview.verticalScrollBar().setStyleSheet(sb)
        self._preview.horizontalScrollBar().setStyleSheet(sb)
        self.refresh_ui()
        pin_text_ink_deep(self, theme=theme)
        style_primary_button(insert_btn, resolve_theme_name(theme))
        _clamp_dialog_to_viewport(self, 520, 380)
        self.configure_mobile_sheet(
            prefix="sw-mail-merge",
            title="Mail Merge",
            theme=theme,
            on_dismiss=self.reject,
            full_screen=True,
        )

    def refresh_ui(self) -> None:
        self._field_combo.clear()
        self._field_combo.addItems(list(self.engine.fields))
        n = len(self.engine.records)
        if n == 0:
            self._rec_lbl.setText("No recipients loaded")
            self._preview.setPlainText(self._template)
        else:
            self._rec_lbl.setText(f"Record {self.engine.current_index + 1} of {n}")
            self._preview.setPlainText(self.engine.render_template(self._template))

    def _move(self, delta: int) -> None:
        if not self.engine.records:
            return
        self.engine.current_index = max(
            0, min(len(self.engine.records) - 1, self.engine.current_index + delta)
        )
        self.refresh_ui()

    def _insert_selected_field(self) -> None:
        field = self._field_combo.currentText().strip()
        if field and self._on_insert_field is not None:
            self._on_insert_field(f"{{{{{field}}}}}")

    def _choose_recipients_file(self) -> None:
        start_dir = str(self._loaded_path.parent) if self._loaded_path is not None else ""
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Load Recipients",
            start_dir,
            "Recipient files (*.csv *.json);;CSV (*.csv);;JSON (*.json)",
        )
        if path:
            self._load_recipients_file(Path(path))

    def _reload_recipients(self) -> None:
        if self._loaded_path is not None:
            self._load_recipients_file(self._loaded_path)

    def _load_recipients_file(self, path: Path) -> bool:
        try:
            data = path.read_bytes()
            if path.suffix.lower() == ".json":
                self.engine.load_json_bytes(data)
            else:
                self.engine.load_csv_bytes(data)
        except Exception as exc:  # noqa: BLE001 - surface loader errors in the dialog
            self._error_lbl.setText(f"Could not load recipients: {exc}")
            self._error_lbl.show()
            return False
        self._loaded_path = path
        self._reload_btn.setEnabled(True)
        self._error_lbl.clear()
        self._error_lbl.hide()
        self.refresh_ui()
        return True


class ReadingModeToolbar(QFrame):
    """Dedicated toolbar shown in Read Mode (Column Width, Text Size, Paper Color, Exit)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_paper_color: Callable[[str], None] | None = None,
        on_zoom_scale: Callable[[float], None] | None = None,
        on_exit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("reading-mode-toolbar")
        self._on_paper_color = on_paper_color
        self._on_zoom_scale = on_zoom_scale
        self._on_exit = on_exit
        self._compact: bool | None = None

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(8, 4, 8, 4)
        self._grid.setHorizontalSpacing(6)
        self._grid.setVerticalSpacing(4)

        self._title = QLabel("Read Mode", self)
        title_font = self._title.font()
        title_font.setBold(True)
        self._title.setFont(title_font)
        self._paper_lbl = QLabel("Page Color:", self)
        self._scale_lbl = QLabel("Text Size:", self)

        self._paper = QComboBox(self)
        self._paper.setObjectName("sw-read-paper")
        self._paper.addItems(["None", "Sepia", "Inverse"])
        self._paper.setMinimumHeight(30)
        self._paper.setCursor(Qt.CursorShape.PointingHandCursor)
        self._paper.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._paper.currentTextChanged.connect(
            lambda t: self._on_paper_color(t) if self._on_paper_color else None
        )

        self._scale = QComboBox(self)
        self._scale.setObjectName("sw-read-scale")
        self._scale.addItems(["90%", "100%", "115%", "130%", "150%"])
        self._scale.setCurrentText("115%")
        self._scale.setMinimumHeight(30)
        self._scale.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scale.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scale.currentTextChanged.connect(self._emit_scale)

        self._exit_btn = QPushButton("Edit Document", self)
        self._exit_btn.setObjectName("sw-read-exit")
        self._exit_btn.setMinimumHeight(32)
        self._exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._exit_btn.setAccessibleName("Exit Read Mode")
        self._exit_btn.setToolTip("Exit Read Mode and return to editing (Esc)")
        self._exit_btn.clicked.connect(lambda: self._on_exit() if self._on_exit else self.hide())

        self.set_compact(False)
        self.apply_theme("light")
        self.hide()

    def set_compact(self, compact: bool) -> None:
        """Reflow controls into two rows on narrow viewports, one row on wide ones."""
        compact = bool(compact)
        if self._compact == compact:
            return
        self._compact = compact
        widgets = (
            self._title,
            self._paper_lbl,
            self._paper,
            self._scale_lbl,
            self._scale,
            self._exit_btn,
        )
        for widget in widgets:
            self._grid.removeWidget(widget)
        for column in range(7):
            self._grid.setColumnStretch(column, 0)
        if compact:
            self._grid.addWidget(self._title, 0, 0, 1, 2)
            self._grid.addWidget(
                self._exit_btn,
                0,
                2,
                1,
                2,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            )
            self._grid.addWidget(self._paper_lbl, 1, 0)
            self._grid.addWidget(self._paper, 1, 1)
            self._grid.addWidget(self._scale_lbl, 1, 2)
            self._grid.addWidget(self._scale, 1, 3)
            self._grid.setColumnStretch(3, 1)
        else:
            self._grid.addWidget(self._title, 0, 0)
            self._grid.addWidget(self._paper_lbl, 0, 1)
            self._grid.addWidget(self._paper, 0, 2)
            self._grid.addWidget(self._scale_lbl, 0, 3)
            self._grid.addWidget(self._scale, 0, 4)
            self._grid.addWidget(
                self._exit_btn,
                0,
                6,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            )
            self._grid.setColumnStretch(5, 1)
        ctrl_h = 40 if compact else 30
        self._paper.setMinimumHeight(ctrl_h)
        self._scale.setMinimumHeight(ctrl_h)
        self._exit_btn.setMinimumHeight(44 if compact else 32)
        self._grid.activate()
        self.updateGeometry()

    def preferred_height(self) -> int:
        self._grid.activate()
        hint = self.sizeHint().height()
        return max(96 if self._compact else 48, hint)

    def reset_paper_choice(self) -> None:
        self._paper.blockSignals(True)
        self._paper.setCurrentText("None")
        self._paper.blockSignals(False)

    def _emit_scale(self, text: str) -> None:
        if self._on_zoom_scale is not None:
            try:
                self._on_zoom_scale(float(text.rstrip("%")) / 100.0)
            except ValueError:
                pass

    def apply_theme(self, mode: str = "light") -> None:
        resolved = resolve_theme_name(mode)
        t = tokens_for(resolved)
        self.setPalette(build_palette(resolved))
        self.setStyleSheet(
            f"QFrame#reading-mode-toolbar {{ background: {t.surface_window}; "
            f"color: {t.ink_primary}; border-bottom: 1px solid {t.border_strong}; }}"
            f"QLabel {{ color: {t.ink_primary}; background: transparent; }}"
            f"QComboBox {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; border-radius: 5px; padding: 3px 10px; }}"
            f"QComboBox:hover {{ background: {t.surface_hover}; border-color: {t.accent_fill}; }}"
            f"QComboBox QAbstractItemView {{ background: {t.surface_card}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_strong}; selection-background-color: {t.accent_subtle}; "
            f"selection-color: {t.accent_text}; }}"
            f"QPushButton#sw-read-exit {{ background: {t.accent_fill}; color: {t.accent_ink}; "
            f"border: 1px solid {t.accent_fill}; border-radius: 6px; padding: 4px 14px; "
            "font-weight: 600; }"
            f"QPushButton#sw-read-exit:hover {{ background: {t.accent_hover_fill}; "
            f"border-color: {t.accent_hover_fill}; }}"
        )
        pin_text_ink_deep(self, theme=resolved)
        style_primary_button(self._exit_btn, resolved)


class MarkdownSourceOverlay(QFrame):
    """Live Markdown source editor panel synced with SolidWriting's Markdown package."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_apply_markdown: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("markdown-source-overlay")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._on_apply_markdown = on_apply_markdown
        self._on_close = on_close

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)
        title = QLabel("Markdown Source", self)
        tf = title.font()
        tf.setBold(True)
        title.setFont(tf)
        hdr.addWidget(title)
        hdr.addStretch(1)
        apply_btn = QPushButton("Apply to Document", self)
        apply_btn.setObjectName("sw-md-apply")
        apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        apply_btn.setAccessibleName("Apply to Document")
        apply_btn.clicked.connect(self._apply)
        close_btn = QPushButton(self)
        close_btn.setObjectName("sw-pane-close")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setAccessibleName("Close")
        close_btn.setToolTip("Close Markdown Source")
        set_control_icon(close_btn, ICONS["close"], 14, resize=False)
        close_btn.clicked.connect(self._handle_close)
        hdr.addWidget(apply_btn)
        hdr.addWidget(close_btn)
        root.addLayout(hdr)
        self._apply_btn = apply_btn
        self._close_btn = close_btn

        self._editor = QPlainTextEdit(self)
        root.addWidget(self._editor, 1)
        self.apply_theme(infer_theme_name(parent))
        self.hide()

    def _handle_close(self) -> None:
        if self._on_close is not None:
            self._on_close()
        else:
            self.hide()

    def apply_theme(self, mode: str = "light") -> None:
        resolved = resolve_theme_name(mode)
        t = tokens_for(resolved)
        self.setPalette(build_palette(resolved))
        self.setStyleSheet(
            f"QFrame#markdown-source-overlay {{ background: {t.surface_card}; "
            f"color: {t.ink_primary}; border-left: 1px solid {t.border_subtle}; }}"
            f"QLabel {{ color: {t.ink_primary}; background: transparent; }}"
            f"QPlainTextEdit {{ background: {t.surface_window}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 6px; padding: 6px; }}"
            f"QPushButton#sw-pane-close {{ background: {t.surface_subtle}; color: {t.ink_primary}; "
            f"border: 1px solid {t.border_subtle}; border-radius: 5px; padding: 0px; }}"
            f"QPushButton#sw-pane-close:hover {{ background: {t.surface_hover}; "
            f"border-color: {t.border_strong}; }}"
        )
        set_control_icon(
            self._close_btn, ICONS["close"].replace("currentColor", t.ink_primary), 14, resize=False
        )
        sb = scrollbar_stylesheet(resolved)
        self._editor.verticalScrollBar().setStyleSheet(sb)
        self._editor.horizontalScrollBar().setStyleSheet(sb)
        pin_text_ink_deep(self, theme=resolved)
        style_primary_button(self._apply_btn, resolved)

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(event)  # type: ignore[arg-type]
        host = self.parentWidget()
        width = host.width() if host is not None and host.width() > 0 else self.width()
        height = host.height() if host is not None and host.height() > 0 else self.height()
        if is_mobile_viewport(width, height, self):
            install_touch_scroll(self._editor)
            apply_mobile_touch_targets(self, 44)
        else:
            self._apply_btn.setMinimumHeight(28)
            self._apply_btn.setMaximumHeight(16777215)
            self._close_btn.setFixedSize(28, 28)

    def set_markdown(self, text: str) -> None:
        self._editor.setPlainText(text)

    @property
    def markdown_text(self) -> str:
        return self._editor.toPlainText()

    def _apply(self) -> None:
        if self._on_apply_markdown is not None:
            self._on_apply_markdown(self._editor.toPlainText())


class KeyTipsOverlay(QWidget):
    """Displays Alt KeyTips badges over Ribbon tab buttons."""

    TAB_KEYS: Final[dict[str, str]] = {
        "file": "F",
        "home": "H",
        "insert": "N",
        "design": "G",
        "layout": "P",
        "references": "S",
        "review": "R",
        "view": "W",
        "developer": "L",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("keytips-overlay")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._badges: list[QLabel] = []
        self.hide()

    def show_for_tabs(self, tab_buttons: dict[str, QWidget]) -> None:
        for b in self._badges:
            b.deleteLater()
        self._badges.clear()
        parent = self.parentWidget()
        if parent is None:
            return
        self.setGeometry(parent.rect())
        for tab_id, btn in tab_buttons.items():
            key = self.TAB_KEYS.get(tab_id)
            if not key or btn.isHidden():
                continue
            pos = btn.mapTo(parent, btn.rect().bottomLeft())
            badge = QLabel(key, self)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(18, 16)
            badge.setStyleSheet(
                "background: #202124; color: #ffffff; border: 1px solid #ffffff; "
                "border-radius: 3px; font-size: 10px; font-weight: 700;"
            )
            badge.move(max(2, pos.x() + 4), max(2, pos.y() - 10))
            badge.show()
            self._badges.append(badge)
        self.show()
        self.raise_()

    def hide_keytips(self) -> None:
        self.hide()


class CustomizeShortcutsDialog(AdaptiveDialog):
    """Native dialog to inspect & rebind keyboard shortcuts."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        bindings: dict[str, str] | None = None,
        theme: ThemeName | None = None,
    ) -> None:
        super().__init__(parent)
        resolved_theme = theme if theme is not None else infer_theme_name(parent)
        self.setWindowTitle("Customize Keyboard Shortcuts")
        self.setAccessibleName("Customize Keyboard Shortcuts")
        bounds = dialog_viewport_bounds(self)
        mobile = is_mobile_viewport(bounds[2], bounds[3], self)
        if mobile:
            self.setMinimumSize(240, 180)
        else:
            self.setMinimumSize(300, 320)
        self.setAutoFillBackground(True)
        self.setPalette(build_palette(resolved_theme))
        self.updated_bindings: dict[str, str] = dict(bindings or {})

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        self._filter = QLineEdit(self)
        self._filter.setObjectName("sw-custom-keys-filter")
        self._filter.setPlaceholderText("Filter commands or shortcuts...")
        self._filter.setClearButtonEnabled(True)
        self._filter.textChanged.connect(self._populate_list)
        root.addWidget(self._filter)

        self._list = QListWidget(self)
        root.addWidget(self._list, 1)
        self._populate_list("")

        edit_row = QHBoxLayout()
        self._seq_edit = QLineEdit(self)
        self._seq_edit.setPlaceholderText("e.g. Ctrl+Shift+K")
        assign_btn = QPushButton("Assign", self)
        assign_btn.clicked.connect(self._assign)
        edit_row.addWidget(self._seq_edit, 1)
        edit_row.addWidget(assign_btn)
        root.addLayout(edit_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        pin_text_ink_deep(self, theme=resolved_theme)
        _clamp_dialog_to_viewport(self, 480, 420)
        self.configure_mobile_sheet(
            prefix="sw-custom-keys",
            title="Customize Keyboard Shortcuts",
            theme=resolved_theme,
            on_dismiss=self.reject,
            full_screen=None,
        )

    def _populate_list(self, query: str) -> None:
        needle = query.strip().lower()
        self._list.clear()
        for cmd, seq in sorted(self.updated_bindings.items()):
            if needle and needle not in cmd.lower() and needle not in seq.lower():
                continue
            item = QListWidgetItem(f"{cmd}  [{seq}]")
            item.setData(Qt.ItemDataRole.UserRole, cmd)
            self._list.addItem(item)

    def _assign(self) -> None:
        item = self._list.currentItem()
        seq = self._seq_edit.text().strip()
        if item is None or not seq:
            return
        cmd = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(cmd, str):
            self.updated_bindings[cmd] = seq
            item.setText(f"{cmd}  [{seq}]")
