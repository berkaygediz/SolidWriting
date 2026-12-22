# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for mobile-native bottom sheets, dialogs, settings and panels."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from solidwriting.ui import command_palette as command_palette_mod
from solidwriting.ui import dialog_shell, floating_dialog
from solidwriting.ui.command_palette import PaletteCommand, show_command_palette
from solidwriting.ui.diagnostics_dialog import open_diagnostics_preview_dialog
from solidwriting.ui.dialog_shell import DialogShellOptions, create_dialog_shell
from solidwriting.ui.first_run_notice import (
    FirstRunNoticeDialog,
    mark_first_run_notice_seen,
    should_show_first_run_notice,
)
from solidwriting.ui.floating_dialog import FloatingDialogOptions, make_floating_dialog
from solidwriting.ui.meshranium_consent_popup import (
    MeshraniumConsentPopup,
    MeshraniumConsentProposal,
)
from solidwriting.ui.mobile_sheet import (
    SwipeDownTracker,
    apply_mobile_touch_targets,
    bottom_sheet_geometry,
    is_mobile_viewport,
)
from solidwriting.ui.native_theme import build_palette
from solidwriting.ui.phase3_dialogs import (
    CustomizeShortcutsDialog,
    MailMergeDialog,
    WatermarkDialog,
)
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.settings_window import SETTINGS_WINDOW_WIDTH
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface
from solidwriting.ui.ui_tokens import tokens_for


def _drain() -> None:
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_surfaces() -> Iterator[None]:
    _drain()
    yield
    _drain()


@pytest.fixture()
def mobile_profile(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    yield


@pytest.fixture()
def phone_viewport(monkeypatch: pytest.MonkeyPatch, mobile_profile: None) -> Iterator[None]:
    del mobile_profile
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 390, 700))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (390, 700))
    yield


@pytest.fixture()
def desktop_viewport(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "desktop")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 1200, 800))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (1200, 800))
    yield


def _send_mouse(
    widget: QWidget,
    etype: QEvent.Type,
    gx: int,
    gy: int,
    *,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> None:
    local = widget.mapFromGlobal(QPoint(gx, gy))
    button = Qt.MouseButton.LeftButton if etype == QEvent.Type.MouseButtonPress else (
        Qt.MouseButton.NoButton
    )
    event = QMouseEvent(
        etype,
        QPointF(local),
        QPointF(gx, gy),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def _drag_widget(
    widget: QWidget,
    *,
    start: tuple[int, int],
    dx: int,
    dy: int,
    clock: list[float] | None = None,
    t0: float = 0.0,
) -> None:
    def time_at(delta: float) -> None:
        if clock is not None:
            clock[0] = t0 + delta

    time_at(0.0)
    _send_mouse(widget, QEvent.Type.MouseButtonPress, start[0], start[1])
    time_at(50.0)
    _send_mouse(
        widget,
        QEvent.Type.MouseMove,
        start[0] + dx // 2,
        start[1] + dy // 2,
    )
    time_at(100.0)
    _send_mouse(widget, QEvent.Type.MouseMove, start[0] + dx, start[1] + dy)
    time_at(150.0)
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonRelease,
        start[0] + dx,
        start[1] + dy,
        buttons=Qt.MouseButton.NoButton,
    )


def _mouse_drag_sequence(
    widget: QWidget,
    *,
    gx: int,
    gy: int,
    points: list[tuple[int, int]],
    clock: list[float] | None = None,
    times: list[float] | None = None,
) -> None:
    times = times or [float(i * 16) for i in range(len(points) + 1)]
    if clock is not None:
        clock[0] = times[0]
    _send_mouse(widget, QEvent.Type.MouseButtonPress, gx, gy)
    for index, (x, y) in enumerate(points):
        if clock is not None:
            clock[0] = times[index + 1]
        _send_mouse(widget, QEvent.Type.MouseMove, x, y)
    if clock is not None:
        clock[0] = times[-1]
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonRelease,
        points[-1][0] if points else gx,
        points[-1][1] if points else gy,
        buttons=Qt.MouseButton.NoButton,
    )


def test_mobile_viewport_classification_follows_platform_profile() -> None:
    assert is_mobile_viewport(360, 740, platform_profile=ANDROID_PROFILE) is True
    assert is_mobile_viewport(640, 360, platform_profile=ANDROID_PROFILE) is True
    assert is_mobile_viewport(1280, 800, platform_profile=ANDROID_PROFILE) is True
    assert is_mobile_viewport(360, 740, platform_profile=DESKTOP_PROFILE) is False
    assert is_mobile_viewport(800, 800, platform_profile=DESKTOP_PROFILE) is False
    assert is_mobile_viewport(1200, 800, platform_profile=DESKTOP_PROFILE) is False


def test_bottom_sheet_geometry_respects_margins_and_max_height() -> None:
    x, y, w, h = bottom_sheet_geometry((0, 0, 360, 740), full_screen=True)
    assert x == 8
    assert w == 344 <= 360 - 8
    assert y + h == 732 <= 740 - 8
    assert h <= 740 - 32

    x, y, w, h = bottom_sheet_geometry((10, 20, 640, 360), full_screen=False, desired_height=120)
    assert x == 18
    assert w == 624 <= 640 - 8
    assert y + h == 20 + 360 - 8
    assert h >= 160


def test_swipe_tracker_distance_velocity_tap_and_horizontal() -> None:
    tracker = SwipeDownTracker()
    tracker.press(0, 0, 0)
    assert tracker.release(0, 0, 100) is False  # tap never dismisses

    tracker.press(0, 0, 0)
    tracker.move(120, 4, 50)
    assert tracker.release(120, 4, 100) is False  # sideways swipe is ignored

    tracker.press(0, 0, 0)
    tracker.move(0, 40, 100)
    assert tracker.release(0, 40, 200) is False  # below both thresholds

    tracker.press(0, 0, 0)
    tracker.move(0, 70, 20)
    assert tracker.release(0, 70, 30) is True  # fast flick clears the velocity gate

    tracker.press(0, 0, 0)
    tracker.move(0, 70, 500)
    assert tracker.release(0, 70, 600) is False  # slow drag below distance threshold

    tracker.press(0, 0, 0)
    tracker.move(0, 110, 800)
    assert tracker.release(0, 110, 900) is True  # distance threshold


def test_dialog_shell_mobile_bottom_sheet_geometry_chrome_and_scroll(
    qapp: Any,
    phone_viewport: None,
) -> None:
    shell = create_dialog_shell(
        DialogShellOptions(prefix="mob", title="Mobile Sheet", width=620)
    )
    try:
        for index in range(12):
            shell.body_layout.addWidget(QLabel(f"row {index}", shell.body))
        last = QPushButton("Last body control", shell.body)
        shell.body_layout.addWidget(last)
        done = QPushButton("Done", shell.foot)
        shell.foot_layout.addWidget(done)
        shell.show()
        qapp.processEvents()
        dialog = shell.dialog
        assert dialog.isVisible()
        assert dialog.width() <= 390 - 8
        assert dialog.height() <= 700 - 24
        assert dialog.pos().y() + dialog.height() <= 700 - 8 + 2
        assert dialog.pos().y() > 200  # anchored to the bottom, not centered
        assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert bool(dialog.property("_swMobileSheet")) is True

        chrome = dialog.findChild(QWidget, "mob-sheet-chrome")
        assert chrome is not None and chrome.isVisible()
        grip = dialog.findChild(QWidget, "mob-sheet-handle")
        assert grip is not None and grip.isVisible()
        assert grip.height() >= 44
        close_btn = dialog.findChild(QPushButton, "mob-sheet-close")
        assert close_btn is not None and close_btn.isVisible()
        assert close_btn.width() >= 44 and close_btn.height() >= 44
        assert close_btn.accessibleName() == "Close"
        title = dialog.findChild(QLabel, "mob-sheet-title")
        assert title is not None and title.text() == "Mobile Sheet"

        scroll = dialog.findChild(QScrollArea, "mob-scroll")
        assert scroll is not None and scroll.isVisible()
        assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert scroll.horizontalScrollBar().maximum() == 0
        assert scroll.widget() is not None
        assert scroll.widget().width() <= scroll.viewport().width() + 1
        assert scroll.verticalScrollBar().maximum() > 0
        assert scroll.property("_swMobileTouchScroll") is True
        assert done.height() >= 44
        assert last.height() >= 44
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        qapp.processEvents()
        last_pos = last.mapTo(scroll.viewport(), QPoint(0, 0))
        assert 0 <= last_pos.y()
        assert last_pos.y() + last.height() <= scroll.viewport().height() + 1
    finally:
        shell.close()


def test_dialog_shell_narrow_desktop_stays_native_and_framed(
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "desktop")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 360, 700))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (360, 700))
    shell = create_dialog_shell(
        DialogShellOptions(prefix="narrowdesk", title="Narrow desktop", width=720)
    )
    try:
        shell.body_layout.addWidget(QLabel("desktop body", shell.body))
        shell.show()
        qapp.processEvents()
        dialog = shell.dialog
        assert dialog.width() <= 360 - 8
        assert dialog.height() <= 700 - 24
        assert not (dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert dialog.findChild(QWidget, "narrowdesk-sheet-chrome") is None
        assert not bool(dialog.property("_swMobileSheet"))
    finally:
        shell.close()


def test_mobile_platform_wide_viewport_still_gets_bottom_sheet(
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 1280, 800))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (1280, 800))
    shell = create_dialog_shell(
        DialogShellOptions(prefix="wider", title="Wide mobile", width=620)
    )
    try:
        shell.body_layout.addWidget(QLabel("tablet body", shell.body))
        shell.show()
        qapp.processEvents()
        dialog = shell.dialog
        assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert dialog.findChild(QWidget, "wider-sheet-chrome") is not None
        assert dialog.width() <= 1280 - 8
        assert dialog.pos().y() + dialog.height() <= 800 - 8 + 2
    finally:
        shell.close()


def test_dialog_shell_desktop_keeps_native_centered_window(
    qapp: Any,
    desktop_viewport: None,
) -> None:
    shell = create_dialog_shell(
        DialogShellOptions(prefix="desk", title="Desktop", width=320)
    )
    try:
        shell.body_layout.addWidget(QLabel("desktop body", shell.body))
        shell.show()
        qapp.processEvents()
        dialog = shell.dialog
        assert dialog.width() == 320
        assert not (dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert not bool(dialog.property("_swMobileSheet"))
        assert dialog.findChild(QWidget, "desk-sheet-chrome") is None
        assert abs((dialog.x() + dialog.width() // 2) - 600) <= 3
        assert abs((dialog.y() + dialog.height() // 2) - 400) <= 3
    finally:
        shell.close()


def test_dialog_shell_swipe_down_dismisses_only_after_drag_threshold(
    qapp: Any,
    phone_viewport: None,
) -> None:
    closed: list[str] = []
    shell = create_dialog_shell(
        DialogShellOptions(
            prefix="swipe",
            title="Swipe",
            width=500,
            on_close=lambda: closed.append("closed"),
        )
    )
    shell.body_layout.addWidget(QLabel("body", shell.body))
    shell.show()
    qapp.processEvents()
    dialog = shell.dialog
    controller = dialog._sw_bottom_sheet_controller  # type: ignore[attr-defined]
    clock = [0.0]
    controller.set_clock(lambda: clock[0])
    grip = dialog.findChild(QWidget, "swipe-sheet-handle")
    assert grip is not None
    origin = dialog.pos()

    # A tap on the handle does not dismiss.
    _mouse_drag_sequence(
        grip,
        gx=100,
        gy=origin.y() + 20,
        points=[(100, origin.y() + 20)],
        clock=clock,
        times=[0.0, 10.0, 20.0],
    )
    qapp.processEvents()
    assert dialog.isVisible()
    assert dialog.pos() == origin

    # A short drag snaps back instead of closing.
    _mouse_drag_sequence(
        grip,
        gx=100,
        gy=origin.y() + 20,
        points=[(100, origin.y() + 35), (100, origin.y() + 50)],
        clock=clock,
        times=[100.0, 150.0, 200.0, 250.0],
    )
    qapp.processEvents()
    assert dialog.isVisible()
    assert dialog.pos() == origin

    # A sideways drag is not a dismiss gesture.
    _mouse_drag_sequence(
        grip,
        gx=100,
        gy=origin.y() + 20,
        points=[(160, origin.y() + 24), (240, origin.y() + 28)],
        clock=clock,
        times=[300.0, 316.0, 332.0, 348.0],
    )
    qapp.processEvents()
    assert dialog.isVisible()
    assert dialog.pos() == origin

    # A fast flick crosses the velocity gate and closes.
    _mouse_drag_sequence(
        grip,
        gx=100,
        gy=origin.y() + 20,
        points=[(100, origin.y() + 50), (100, origin.y() + 85)],
        clock=clock,
        times=[400.0, 410.0, 420.0, 430.0],
    )
    qapp.processEvents()
    assert closed == ["closed"]
    assert not has_open_surface()


def test_dialog_shell_back_key_dismisses_mobile_sheet_and_releases_surface(
    qapp: Any,
    phone_viewport: None,
) -> None:
    closed: list[str] = []
    shell = create_dialog_shell(
        DialogShellOptions(prefix="back", title="Back", on_close=lambda: closed.append("x"))
    )
    shell.body_layout.addWidget(QLabel("body", shell.body))
    shell.show()
    qapp.processEvents()
    assert has_open_surface()
    back = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_Back, Qt.KeyboardModifier.NoModifier
    )
    QApplication.sendEvent(shell.dialog, back)
    assert back.isAccepted()
    assert closed == ["x"]
    assert not has_open_surface()


def test_settings_mobile_is_full_height_sheet_with_swipe_content_and_close(
    build: Any,
    qapp: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    set_preference_store(MemoryPreferenceStore())
    editor = build(doc=doc_of("phone settings"))
    try:
        ctl = editor._ribbon_ctl
        assert ctl is not None
        editor.set_platform_profile(ANDROID_PROFILE)
        editor.window.resize(360, 740)
        editor.window.show()
        if hasattr(editor, "apply_responsive_layout"):
            editor.apply_responsive_layout(
                360, 740, touch_sim=True, platform_profile=ANDROID_PROFILE
            )
        qapp.processEvents()
        ctl.open_settings()
        handle = ctl._settings_dlg
        assert handle is not None
        window = handle.window
        try:
            qapp.processEvents()
            assert window.width() <= 360
            assert window.height() <= 740
            assert bool(window.windowFlags() & Qt.WindowType.FramelessWindowHint)
            chrome = window.findChild(QWidget, "sw-set-sheet-chrome")
            assert chrome is not None and chrome.isVisible()
            grip = window.findChild(QWidget, "sw-set-sheet-handle")
            close_btn = window.findChild(QPushButton, "sw-set-sheet-close")
            assert grip is not None and grip.height() >= 44
            assert close_btn is not None and close_btn.height() >= 44
            assert close_btn.width() >= 44
            assert window._mobile_sheet is True
            assert window._rail_scroll.isHidden()
            assert window._compact_strip.isVisible()
            assert window._compact_strip.height() >= 54
            assert window.search_input.height() >= 44
            assert window.done_button.height() >= 44
            assert all(button.height() >= 44 for button in window._compact_buttons)

            index_before = window._content.currentIndex()
            scroll = window._content.currentWidget()
            assert isinstance(scroll, QScrollArea)
            assert scroll.property("_swMobileTouchScroll") is True
            page = scroll.widget()
            assert isinstance(page, QWidget)
            # Horizontal swipe on the content page moves to the next category.
            _mouse_drag_sequence(
                page,
                gx=180,
                gy=300,
                points=[(150, 300), (90, 302)],
            )
            qapp.processEvents()
            assert window._content.currentIndex() == index_before + 1
            # Swiping back returns to the previous category.
            _mouse_drag_sequence(
                page,
                gx=90,
                gy=300,
                points=[(140, 300), (230, 302)],
            )
            qapp.processEvents()
            assert window._content.currentIndex() == index_before

            # Vertical drags scroll the page body instead of changing tabs.
            vertical = scroll.verticalScrollBar()
            vertical.setValue(0)
            _mouse_drag_sequence(
                page,
                gx=180,
                gy=500,
                points=[(181, 430), (181, 340)],
            )
            qapp.processEvents()
            assert vertical.value() > 0
            assert window._content.currentIndex() == index_before

            # The close action releases the managed surface once.
            close_btn.click()
            qapp.processEvents()
            assert not window.isVisible()
            assert not has_open_surface()
        finally:
            handle.close()

        # Swipe-down on the handle dismisses a freshly opened settings sheet.
        ctl.open_settings()
        handle2 = ctl._settings_dlg
        assert handle2 is not None
        window2 = handle2.window
        try:
            qapp.processEvents()
            controller = window2._sheet_controller
            assert controller is not None
            clock = [0.0]
            controller.set_clock(lambda: clock[0])
            grip2 = window2.findChild(QWidget, "sw-set-sheet-handle")
            assert grip2 is not None
            origin = window2.pos()
            _mouse_drag_sequence(
                grip2,
                gx=120,
                gy=origin.y() + 20,
                points=[(120, origin.y() + 70), (120, origin.y() + 140)],
                clock=clock,
                times=[0.0, 30.0, 60.0, 90.0],
            )
            qapp.processEvents()
            assert not window2.isVisible()
            assert not has_open_surface()
        finally:
            handle2.close()
    finally:
        reset_preference_store()


def test_floating_dialog_panel_gets_mobile_sheet_swipe_dismiss(
    qapp: Any,
    monkeypatch: Any,
) -> None:
    from PySide6.QtWidgets import QDialog, QFrame

    monkeypatch.setattr(
        floating_dialog, "dialog_viewport_bounds", lambda _w=None: (0, 0, 360, 740)
    )
    monkeypatch.setattr(floating_dialog, "is_mobile_viewport", lambda *_a, **_k: True)
    dismissed: list[str] = []
    dialog = QDialog()
    dialog.setWindowTitle("Floating panel")
    head = QFrame(dialog)
    head.setGeometry(0, 0, 300, 44)
    dialog.resize(300, 200)
    make_floating_dialog(
        FloatingDialogOptions(
            dialog=dialog,
            handle=head,
            title="Floating panel",
            prefix="tst",
            on_dismiss=lambda: dismissed.append("dismissed"),
        )
    )
    dialog.show()
    qapp.processEvents()
    assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert bool(dialog.property("_swMobileSheet")) is True
    origin = dialog.pos()
    _mouse_drag_sequence(
        head,
        gx=120,
        gy=origin.y() + 20,
        points=[(120, origin.y() + 80), (120, origin.y() + 150)],
    )
    qapp.processEvents()
    assert dismissed == ["dismissed"]
    dialog.close()
    dialog.deleteLater()


def test_settings_desktop_keeps_native_frame_and_no_mobile_chrome(
    build: Any,
    qapp: Any,
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "desktop")
    set_preference_store(MemoryPreferenceStore())
    editor = build(platform_profile=DESKTOP_PROFILE)
    try:
        ctl = editor._ribbon_ctl
        assert ctl is not None
        ctl.open_settings()
        handle = ctl._settings_dlg
        assert handle is not None
        window = handle.window
        try:
            qapp.processEvents()
            assert window.width() <= SETTINGS_WINDOW_WIDTH
            assert not (window.windowFlags() & Qt.WindowType.FramelessWindowHint)
            assert window.findChild(QWidget, "sw-set-sheet-chrome") is None
            assert window._mobile_sheet is False
        finally:
            handle.close()
    finally:
        reset_preference_store()


def test_first_run_notice_mobile_dark_theme_swipe_and_back(
    qapp: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    set_preference_store(MemoryPreferenceStore())
    parent = QWidget()
    parent.resize(360, 740)
    parent.setPalette(build_palette("dark"))
    parent.show()
    qapp.processEvents()
    try:
        dialog = FirstRunNoticeDialog(parent)
        dialog.show()
        qapp.processEvents()
        assert dialog.isModal() is False
        assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert dialog.width() <= 360 - 8
        assert dialog.height() <= 740 - 24
        assert dialog.findChild(QWidget, "sw-first-run-sheet-chrome") is not None
        close_btn = dialog.findChild(QPushButton, "sw-first-run-sheet-close")
        assert close_btn is not None and close_btn.isVisible()
        assert close_btn.height() >= 44
        # The dark parent theme flows through to readable chrome/body ink.
        assert dialog.palette().color(QPalette.ColorRole.Window).lightness() < 128
        body = dialog.findChild(QLabel, "sw-first-run-body")
        assert body is not None
        assert body.palette().color(QPalette.ColorRole.WindowText).lightness() > 128

        controller = dialog._sheet_controller  # type: ignore[attr-defined]
        assert controller is not None
        clock = [0.0]
        controller.set_clock(lambda: clock[0])
        grip = dialog.findChild(QWidget, "sw-first-run-sheet-handle")
        assert grip is not None
        origin = dialog.pos()
        _mouse_drag_sequence(
            grip,
            gx=100,
            gy=origin.y() + 20,
            points=[(100, origin.y() + 80), (100, origin.y() + 160)],
            clock=clock,
            times=[0.0, 30.0, 60.0, 90.0],
        )
        qapp.processEvents()
        assert not dialog.isVisible()
        assert should_show_first_run_notice() is False

        # Back key also closes and marks the notice seen.
        mark_first_run_notice_seen()
        set_preference_store(MemoryPreferenceStore())
        dialog2 = FirstRunNoticeDialog(parent)
        dialog2.show()
        qapp.processEvents()
        assert should_show_first_run_notice() is True
        back = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Back, Qt.KeyboardModifier.NoModifier
        )
        QApplication.sendEvent(dialog2, back)
        assert back.isAccepted()
        assert not dialog2.isVisible()
        assert should_show_first_run_notice() is False
    finally:
        parent.close()
        reset_preference_store()


def test_diagnostics_dialog_mobile_is_clamped_readable_and_scrollable(
    qapp: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    parent = QWidget()
    parent.resize(360, 740)
    parent.setPalette(build_palette("dark"))
    parent.show()
    qapp.processEvents()
    try:
        dialog = open_diagnostics_preview_dialog(parent, paths=[])
        dialog.show()
        qapp.processEvents()
        assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert dialog.width() <= 360 - 8
        assert dialog.height() <= 740 - 24
        assert dialog.findChild(QWidget, "sw-diagnostics-sheet-chrome") is not None
        close_btn = dialog.findChild(QPushButton, "sw-diagnostics-sheet-close")
        assert close_btn is not None and close_btn.isVisible()
        scroll = dialog.findChild(QScrollArea, "sw-diagnostics-scroll")
        assert scroll is not None
        assert scroll.horizontalScrollBar().maximum() == 0
        assert scroll.property("_swMobileTouchScroll") is True
        assert dialog.text_edit.isVisible()
        assert dialog.text_edit.height() >= 120
        save = dialog.findChild(QPushButton, "sw-diagnostics-save-zip")
        cancel = dialog.findChild(QPushButton, "sw-diagnostics-cancel")
        assert save is not None and save.height() >= 44
        assert cancel is not None and cancel.height() >= 44
        assert dialog.palette().color(QPalette.ColorRole.Window).lightness() < 128
        assert dialog.text_edit.palette().color(QPalette.ColorRole.Text).lightness() > 128
        close_btn.click()
        qapp.processEvents()
        assert not dialog.isVisible()
    finally:
        parent.close()


def test_find_replace_mobile_focus_sheet_and_back_dismiss(
    build: Any,
    qapp: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    editor = build(doc=doc_of("cat cot cut"), platform_profile=ANDROID_PROFILE)
    try:
        editor.set_platform_profile(ANDROID_PROFILE)
        editor.window.resize(360, 740)
        editor.window.show()
        qapp.processEvents()
        editor._app_shortcuts["Ctrl+H"].activated.emit()
        qapp.processEvents()
        dialog = editor._fr_dialog
        assert dialog is not None and dialog.isVisible()
        assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert dialog.width() <= 360
        assert dialog.height() <= 740 - 24
        assert dialog.findChild(QWidget, "sw-find-sheet-chrome") is not None
        assert dialog.findChild(QScrollArea, "sw-find-scroll") is not None
        for button in (
            dialog.find_next_btn,
            dialog.replace_btn,
            dialog.replace_all_btn,
            dialog.close_btn,
        ):
            assert button.height() >= 44
        assert dialog.find_input.height() >= 44
        back = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Back, Qt.KeyboardModifier.NoModifier
        )
        QApplication.sendEvent(dialog, back)
        assert back.isAccepted()
        assert not dialog.isVisible()
    finally:
        if editor._fr_dialog is not None:
            editor._fr_dialog.close()


def test_meshranium_consent_popup_mobile_sheet_swipe_and_theme(
    qapp: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    parent = QWidget()
    parent.resize(360, 740)
    parent.show()
    qapp.processEvents()
    try:
        popup = MeshraniumConsentPopup(parent, theme="dark")
        applied: list[str] = []
        proposal = MeshraniumConsentProposal(
            preview_token="tok",
            source_app="ukick",
            action="prepare",
            title="Incoming draft",
            preview_text="Preview text",
            targets=(("append_end", "At end"),),
            default_target="append_end",
            on_apply=lambda target: applied.append(target) or "Applied",
        )
        popup.present(proposal)
        qapp.processEvents()
        assert popup.isVisible()
        assert popup.width() <= 360 - 8
        assert popup.x() >= 8
        assert popup.y() + popup.height() <= 740 - 8
        handle = popup.findChild(QWidget, "sw-mesh-consent-handle")
        assert handle is not None and handle.isVisible() and handle.height() >= 44
        for button in (popup.apply_btn, popup.undo_btn, popup.cancel_btn):
            assert button.height() >= 44
        assert popup._target_combo.height() >= 44
        assert popup.palette().color(QPalette.ColorRole.Window).lightness() < 128
        assert tokens_for("dark").surface_card in popup.styleSheet()

        origin = popup.pos()
        _drag_widget(handle, start=(100, origin.y() + 20), dx=0, dy=25)
        qapp.processEvents()
        assert popup.isVisible()
        assert popup.pos() == origin

        _drag_widget(handle, start=(100, origin.y() + 20), dx=0, dy=130)
        qapp.processEvents()
        assert not popup.isVisible()
        assert popup._proposal is None
        assert applied == []

        # Back/Escape on the host dismisses a re-presented sheet too.
        popup.present(proposal)
        qapp.processEvents()
        back = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Back, Qt.KeyboardModifier.NoModifier
        )
        QApplication.sendEvent(parent, back)
        assert back.isAccepted()
        assert not popup.isVisible()
        assert popup._proposal is None
    finally:
        parent.close()


def test_command_palette_mobile_bottom_sheet_and_close(
    qapp: Any,
    monkeypatch: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(
        command_palette_mod, "_viewport_bounds", lambda _w=None: (0, 0, 360, 740)
    )
    ran: list[str] = []
    handle = show_command_palette(
        (
            PaletteCommand(id="bold", label="Bold", hint="Home", run=lambda: ran.append("bold")),
            PaletteCommand(id="undo", label="Undo", run=lambda: ran.append("undo")),
        )
    )
    try:
        qapp.processEvents()
        window = handle.dialog
        box = window.findChild(QWidget, "sw-palette")
        assert box is not None
        assert box.width() <= 360 - 8
        chrome = window.findChild(QWidget, "sw-palette-sheet-chrome")
        assert chrome is not None and chrome.isVisible()
        close_btn = window.findChild(QPushButton, "sw-palette-sheet-close")
        assert close_btn is not None and close_btn.isVisible()
        assert close_btn.height() >= 44
        assert handle.input.height() >= 44
        assert all(row.height() >= 44 for row in handle.rows())
        assert handle.list_area.property("_swMobileTouchScroll") is True
        close_btn.click()
        qapp.processEvents()
        assert not has_open_surface()
        assert ran == []
    finally:
        handle.close()


@pytest.mark.parametrize("factory", [WatermarkDialog, MailMergeDialog, CustomizeShortcutsDialog])
def test_direct_dialogs_use_mobile_sheet_on_phone_parent(
    factory: Any,
    qapp: Any,
    mobile_profile: None,
) -> None:
    del mobile_profile
    parent = QWidget()
    parent.resize(360, 740)
    parent.show()
    qapp.processEvents()
    try:
        dialog = factory(parent)
        dialog.show()
        qapp.processEvents()
        assert bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert dialog.width() <= 360 - 8
        assert dialog.height() <= 740 - 24
        assert dialog.findChild(QScrollArea) is not None
        close_btn = dialog.findChild(QPushButton)
        assert close_btn is not None
        dialog.close()
    finally:
        parent.close()


def test_touch_target_helper_raises_buttons_and_inputs_without_hardcoded_theme(
    qapp: Any,
) -> None:
    host = QWidget()
    btn = QPushButton("Tap", host)
    edit = QLineEdit(host)
    changed = apply_mobile_touch_targets(host, 44)
    assert changed >= 2
    assert btn.minimumHeight() >= 44
    assert edit.minimumHeight() >= 44
    host.deleteLater()


@pytest.mark.parametrize(
    ("width", "height"),
    [(360, 740), (640, 360)],
)
def test_settings_bottom_sheet_geometry_all_phone_orientations(
    width: int,
    height: int,
) -> None:
    x, y, w, h = bottom_sheet_geometry((0, 0, width, height), full_screen=True)
    assert w <= width - 8
    assert h <= height - 24
    assert x >= 8
    assert y + h <= height - 8


@pytest.mark.parametrize(
    ("width", "height"),
    [(360, 640), (390, 844)],
)
def test_word_count_mobile_rows_fit_above_footer_and_right_edge(
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
) -> None:
    from solidwriting.ui.word_count_dialog import (
        WordCountDialogOptions,
        WordCountStats,
        show_word_count_dialog,
    )

    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(
        dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, width, height)
    )
    monkeypatch.setattr(
        dialog_shell, "_viewport_size", lambda _w=None: (width, height)
    )
    document = WordCountStats(
        pages=2,
        words=69,
        chars_no_spaces=370,
        chars_with_spaces=432,
        paragraphs=7,
        lines=9,
        tables=0,
    )
    selection = WordCountStats(
        pages=1,
        words=10,
        chars_no_spaces=50,
        chars_with_spaces=60,
        paragraphs=1,
        lines=2,
        tables=0,
    )
    handle = show_word_count_dialog(
        WordCountDialogOptions(document=document, selection=selection, theme="dark")
    )
    try:
        qapp.processEvents()
        dialog = handle.shell.dialog
        assert dialog.width() <= width - 8
        assert dialog.pos().x() >= 8
        assert dialog.pos().y() + dialog.height() <= height - 8 + 2
        scroll = dialog.findChild(QScrollArea, "sw-wc-scroll")
        foot = dialog.findChild(QWidget, "sw-wc-foot")
        assert scroll is not None and foot is not None
        body = scroll.widget()
        assert body is not None
        assert scroll.horizontalScrollBar().maximum() == 0
        assert body.width() <= scroll.viewport().width() + 1
        for label in body.findChildren(QLabel):
            pos = label.mapTo(body, QPoint(0, 0))
            assert pos.x() >= 0
            assert pos.x() + label.width() <= body.width() + 1
            assert pos.y() + label.height() <= scroll.viewport().height() + 1
        scroll_top = scroll.mapTo(dialog, QPoint(0, 0))
        foot_top = foot.mapTo(dialog, QPoint(0, 0))
        assert scroll_top.y() + scroll.height() <= foot_top.y() + 1
        close_btn = next(
            button
            for button in dialog.findChildren(QPushButton)
            if button.text() == "Close"
            and button.objectName() != "sw-wc-sheet-close"
        )
        close_pos = close_btn.mapTo(dialog, QPoint(0, 0))
        assert close_pos.x() + close_btn.width() <= dialog.width() - 8
        assert close_pos.y() + close_btn.height() <= dialog.height() - 8
        assert close_pos.y() >= foot_top.y()
    finally:
        handle.shell.close()
        qapp.processEvents()


def test_embedded_settings_mobile_tabs_padding_and_scroll_affordance(
    build: Any, qapp: Any
) -> None:
    from solidwriting.ui.settings_window import SettingsWindow

    set_preference_store(MemoryPreferenceStore())
    editor = build(doc=doc_of("Phone options layout"), platform_profile=ANDROID_PROFILE)
    try:
        editor.set_platform_profile(ANDROID_PROFILE)
        editor.window.resize(360, 640)
        editor.window.show()
        qapp.processEvents()
        editor.apply_responsive_layout(360, 640, platform_profile=ANDROID_PROFILE)
        qapp.processEvents()
        handle = editor.open_start_screen(page="options")
        qapp.processEvents()
        try:
            options = handle.dialog._options_page
            assert isinstance(options, SettingsWindow)
            assert options._mobile_presentation is True
            strip = options._compact_strip
            bar = strip.horizontalScrollBar()
            assert strip.height() >= 60
            assert all(button.height() >= 44 for button in options._compact_buttons)
            assert strip.horizontalScrollBarPolicy() == (
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            assert bar.maximum() > 0
            assert bar.isVisible()
            assert tokens_for(options.theme).border_strong in bar.styleSheet()

            last_index = len(options._compact_buttons) - 1
            options._select_group(last_index)
            qapp.processEvents()
            last_pill = options._compact_buttons[last_index]
            pill_pos = last_pill.mapTo(strip.viewport(), QPoint(0, 0))
            assert pill_pos.x() >= 0
            assert pill_pos.x() + last_pill.width() <= strip.viewport().width() + 1

            scroll = options._content.currentWidget()
            assert isinstance(scroll, QScrollArea)
            page = scroll.widget()
            assert page is not None
            page_layout = page.layout()
            assert page_layout is not None
            assert page_layout.contentsMargins().bottom() >= 12
            vertical = scroll.verticalScrollBar()
            vertical.setValue(vertical.maximum())
            qapp.processEvents()
            visible_children = [
                child
                for child in page.findChildren(QWidget)
                if child.isVisibleTo(page) and child.height() > 0
            ]
            assert visible_children
            last_child = max(
                visible_children,
                key=lambda child: (
                    child.mapTo(page, QPoint(0, 0)).y() + child.height()
                ),
            )
            child_pos = last_child.mapTo(scroll.viewport(), QPoint(0, 0))
            assert child_pos.y() >= 0
            assert child_pos.y() + last_child.height() <= scroll.viewport().height() + 1
            scroll_geom = scroll.mapTo(options, QPoint(0, 0))
            done_pos = options.done_button.mapTo(options, QPoint(0, 0))
            assert scroll_geom.y() + scroll.height() <= done_pos.y() + 1
            assert done_pos.y() + options.done_button.height() <= options.height() + 1

            shortcuts = options.shortcuts_button
            assert shortcuts is not None
            assert shortcuts.text() == "Shortcuts"
            shortcut_text_width = shortcuts.fontMetrics().horizontalAdvance(
                shortcuts.text()
            )
            assert shortcuts.minimumWidth() >= shortcut_text_width + 36
            shortcut_pos = shortcuts.mapTo(options, QPoint(0, 0))
            assert shortcut_pos.x() >= 0
            assert shortcut_pos.x() + shortcuts.width() <= done_pos.x() + 1
            assert shortcuts.width() >= shortcut_text_width + 20
        finally:
            handle.close()
            qapp.processEvents()
    finally:
        reset_preference_store()
