# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Paket 6: popovers, dialogs, Read Aloud, and ribbon chrome."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QPixmap
from PySide6.QtWidgets import QGridLayout, QMainWindow, QPushButton

from solidwriting.ui.bookmarks_dialog import BookmarksDialogOptions, show_bookmarks_dialog
from solidwriting.ui.date_time_dialog import DateTimeDialogOptions, show_date_time_dialog
from solidwriting.ui.equation_editor import EquationEditorOptions, show_equation_editor
from solidwriting.ui.input_dialog import InputDialogOptions, show_input_dialog
from solidwriting.ui.phase3_dialogs import MailMergeDialog, ReadAloudBar
from solidwriting.ui.ribbon_commands import _RibbonDropButton
from solidwriting.ui.shortcuts_cheatsheet import keys_for
from solidwriting.ui.speech_engine import SpeechEngine, build_speech_command
from solidwriting.ui.style_manager import sample_spec
from solidwriting.ui.symbol_picker import SymbolPickerOptions, show_symbol_picker
from solidwriting.ui.word_count_dialog import (
    WordCountDialogOptions,
    WordCountStats,
    show_word_count_dialog,
)


class _FakeAndroidTts:
    def __init__(self) -> None:
        self.available = True
        self.speaking = False
        self.utterances: list[tuple[str, float]] = []
        self.stops = 0

    @property
    def is_speaking(self) -> bool:
        return self.speaking

    def speak(self, text: str, *, speed: float = 1.0) -> bool:
        self.speaking = True
        self.utterances.append((text, speed))
        return True

    def stop(self) -> None:
        self.speaking = False
        self.stops += 1


def test_shortcuts_cheatsheet_zoom_in_plus_keycap_is_clean() -> None:
    assert keys_for("Ctrl++") == ("Ctrl", "+")
    assert keys_for("Ctrl+Shift++") == ("Ctrl", "Shift", "+")
    assert keys_for("Ctrl+Alt+1") == ("Ctrl", "Alt", "1")


def test_style_manager_sample_spec_resolves_metric_compatible_font_on_any_platform(
    qapp: Any, monkeypatch: Any
) -> None:
    del qapp
    monkeypatch.setattr(
        QFontDatabase,
        "families",
        staticmethod(
            lambda: [
                "Carlito",
                "Caladea",
                "Liberation Serif",
                "Liberation Sans",
                "Liberation Mono",
            ]
        ),
    )
    spec_calibri = sample_spec({"font_family": "Calibri, sans-serif"}, text="AaBbCc")
    assert spec_calibri.family == "Carlito"

    spec_tnr = sample_spec({"font_family": "Times New Roman"}, text="AaBbCc")
    assert spec_tnr.family == "Liberation Serif"

    spec_arial = sample_spec({"font_family": "Arial"}, text="AaBbCc")
    assert spec_arial.family == "Liberation Sans"


def test_symbol_picker_mobile_width_fits_at_least_five_columns(qapp: Any) -> None:
    win = QMainWindow()
    win.resize(380, 720)
    win.move(0, 0)
    win.show()
    qapp.processEvents()
    handle = show_symbol_picker(
        SymbolPickerOptions(on_pick=lambda _font, _cp: None),
        theme="light",
    )
    try:
        qapp.processEvents()
        grid_widget = handle.grid.widget()
        assert grid_widget is not None
        lay = grid_widget.layout()
        assert isinstance(lay, QGridLayout)
        cols = lay.columnCount()
        assert cols >= 5, f"expected >= 5 columns on 380px mobile viewport, got {cols}"
        assert handle.shell.dialog.width() <= 380
    finally:
        handle.shell.close()
        win.close()
        qapp.processEvents()


def test_speech_engine_windows_utf8_and_android_tts_backend() -> None:
    cmd = build_speech_command(1.25, platform="win32")
    assert cmd is not None
    assert "[Console]::InputEncoding = [System.Text.Encoding]::UTF8" in cmd[-1]

    fake = _FakeAndroidTts()
    engine = SpeechEngine(platform="android", android_tts=fake)
    assert engine.available is True
    assert engine.is_speaking is False
    assert engine.speak("Merhaba dünya", speed=1.5) is True
    assert engine.is_speaking is True
    assert fake.utterances == [("Merhaba dünya", 1.5)]
    engine.stop()
    assert engine.is_speaking is False
    assert fake.stops >= 1


def test_read_aloud_bar_sentence_follow_auto_advance_and_mobile_compact(
    build: Any, qapp: Any
) -> None:
    editor = build(
        doc=doc_of(
            "First sentence here. Second sentence follows!",
            "Third paragraph sentence.",
        )
    )
    editor.window.resize(960, 640)
    editor.window.show()
    qapp.processEvents()

    fake = _FakeAndroidTts()
    bar = editor.open_read_aloud_bar()
    bar._speech = SpeechEngine(platform="android", android_tts=fake)
    qapp.processEvents()

    assert isinstance(bar, ReadAloudBar)
    assert bar._close_btn.text() == ""
    assert not bar._close_btn.icon().isNull()
    assert bar._prev_btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert bar._play_btn.cursor().shape() == Qt.CursorShape.PointingHandCursor

    bar.toggle_play()
    assert bar.is_playing is True
    assert fake.utterances[-1][0] == "First sentence here."
    assert bar._progress_lbl.text() == "1 / 3"
    sel1 = editor.runtime.selection
    assert sel1 is not None and sel1.anchor != sel1.focus

    # Simulate utterance completion and poll auto-advance
    fake.speaking = False
    bar._on_poll_speech()
    assert fake.utterances[-1][0] == "Second sentence follows!"
    assert bar._progress_lbl.text() == "2 / 3"

    fake.speaking = False
    bar._on_poll_speech()
    assert fake.utterances[-1][0] == "Third paragraph sentence."
    assert bar._progress_lbl.text() == "3 / 3"

    # At final sentence, completing playback stops cleanly
    fake.speaking = False
    bar._on_poll_speech()
    assert bar.is_playing is False

    # Mobile compact layout exposes 44px touch targets
    bar.set_compact(True)
    assert bar._prev_btn.height() >= 44
    assert bar._close_btn.height() >= 44
    assert bar._play_btn.minimumHeight() >= 44
    bar._handle_close()


def test_dialog_shell_centers_over_offset_desktop_main_window(qapp: Any) -> None:
    win = QMainWindow()
    win.resize(900, 620)
    win.move(260, 120)
    win.show()
    qapp.processEvents()

    wc = show_word_count_dialog(
        WordCountDialogOptions(
            document=WordCountStats(
                pages=2,
                words=120,
                chars_no_spaces=600,
                chars_with_spaces=720,
                paragraphs=5,
                lines=18,
                tables=1,
            ),
            theme="light",
        )
    )
    try:
        qapp.processEvents()
        dlg = wc.shell.dialog
        win_cx = win.x() + win.width() // 2
        dlg_cx = dlg.x() + dlg.width() // 2
        # Centered inside the offset desktop window (not snapped near primary screen x=0).
        assert abs(dlg_cx - win_cx) <= 120
    finally:
        wc.shell.close()
        win.close()
        qapp.processEvents()


def test_link_popover_input_date_bookmarks_equation_and_mail_merge_modernized(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("Hello world"))
    editor.window.resize(1100, 720)
    editor.window.show()
    qapp.processEvents()

    # 1. Link popover uses 3 segmented tab buttons with pointing hand cursors
    ctl = editor.ribbon_controller
    assert ctl is not None
    ctl.link_dialog(ctl.controls)
    pop = ctl.active_pop
    assert pop is not None
    btns = pop.findChildren(QPushButton)
    labels = {b.text() for b in btns}
    assert {"Web address", "Email", "This document"}.issubset(labels)
    for btn in btns:
        assert btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
    ctl.close_pop()

    # 2. Input dialog (New Comment) uses pointing hand cursors and primary style
    inp = show_input_dialog(
        InputDialogOptions(
            title="New Comment",
            label="Comment",
            ok_label="Comment",
            on_submit=lambda _v: None,
            theme="light",
        )
    )
    try:
        assert inp.ok.cursor().shape() == Qt.CursorShape.PointingHandCursor
        assert inp.cancel.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        inp.close()

    # 3. Date & Time dialog has custom format line edit
    dt = show_date_time_dialog(
        DateTimeDialogOptions(on_insert=lambda _r, _f, _u: None, theme="light")
    )
    try:
        assert dt.format_list.count() >= 5
    finally:
        dt.shell.close()

    # 4. Bookmarks dialog opens cleanly in Light theme
    bm = show_bookmarks_dialog(
        BookmarksDialogOptions(
            bookmarks=("intro",),
            on_add=lambda _n: None,
            on_go_to=lambda _n: None,
            on_delete=lambda _n: None,
            theme="light",
        )
    )
    try:
        assert bm.bookmark_list.count() == 1
    finally:
        bm.shell.close()

    # 5. Equation editor has pointing hand cursors on palette buttons
    eq = show_equation_editor(
        EquationEditorOptions(on_apply=lambda _e: None),
        theme="light",
    )
    try:
        assert eq.apply.cursor().shape() == Qt.CursorShape.PointingHandCursor
        assert all(
            b.cursor().shape() == Qt.CursorShape.PointingHandCursor
            for b in eq.template_buttons
        )
    finally:
        eq.shell.close()

    # 6. Mail Merge dialog builds cleanly with themed preview and cursors
    mm = MailMergeDialog(editor.window, sample_template="Hi {{name}}")
    try:
        assert mm._load_btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
    finally:
        mm.close()
        mm.deleteLater()


def test_ribbon_drop_button_paints_unified_rounded_chrome(qapp: Any) -> None:
    del qapp
    btn = _RibbonDropButton()
    btn.setText("Format")
    btn.set_drop_caret(True)
    btn.resize(72, 48)
    assert btn.cursor().shape() == Qt.CursorShape.PointingHandCursor

    pix = QPixmap(btn.size())
    btn.render(pix)
    btn.setProperty("active", True)
    btn.render(pix)
    assert not pix.isNull()
