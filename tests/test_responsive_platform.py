# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for platform detection vs responsive layout sizing and mobile shell chrome."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.platform_profile import (
    ANDROID_PROFILE,
    DESKTOP_PROFILE,
    HYBRID_LAPTOP_PROFILE,
    _classify_pointing_device,
    _detect_input_environment,
    detect_platform_profile,
)
from solidwriting.ui.responsive import classify_viewport


def _flush() -> None:
    app = QApplication.instance()
    if app is not None:
        for _ in range(2):
            app.processEvents()


def test_platform_profile_detects_desktop_hybrid_touch_tablet_and_android() -> None:
    desktop = detect_platform_profile(
        sys_platform="win32",
        env={},
        qt_platform_name="windows",
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        ),
        pointer="fine",
        has_hover=True,
    )
    assert desktop.is_desktop is True
    assert desktop.is_mobile is False
    assert desktop.shell == "desktop"
    assert desktop.pointer == "fine"
    assert desktop.has_hover is True
    assert desktop.input_mode == "mouse"

    # Hybrid touchscreen laptop: fine primary pointer + hover stays desktop primary.
    hybrid = detect_platform_profile(
        sys_platform="win32",
        env={},
        qt_platform_name="windows",
        pointer="fine",
        has_hover=True,
        touch_available=True,
    )
    assert hybrid.is_desktop_primary is True
    assert hybrid.is_mobile is False
    assert hybrid.input_mode == "mouse"
    assert hybrid.touch_available is True
    assert (hybrid.platform, hybrid.pointer, hybrid.has_hover) == (
        HYBRID_LAPTOP_PROFILE.platform,
        HYBRID_LAPTOP_PROFILE.pointer,
        HYBRID_LAPTOP_PROFILE.has_hover,
    )

    # Pure touch tablet: coarse pointer with no hover selects the mobile touch shell.
    touch_tablet = detect_platform_profile(
        sys_platform="win32",
        env={},
        qt_platform_name="windows",
        pointer="coarse",
        has_hover=False,
        touch_available=True,
    )
    assert touch_tablet.is_mobile is True
    assert touch_tablet.touch_primary is True
    assert touch_tablet.input_mode == "touch"
    assert touch_tablet.shell == "touch_tablet"
    assert touch_tablet.is_desktop_primary is False

    # Native Android runtime signals (sys.platform, env or Qt platform).
    for kwargs in (
        {"sys_platform": "android", "env": {}},
        {"sys_platform": "linux", "env": {"ANDROID_ROOT": "/system"}},
        {"sys_platform": "linux", "env": {"ANDROID_ARGUMENT": "/data/app"}},
        {"sys_platform": "win32", "env": {}, "qt_platform_name": "android"},
    ):
        android = detect_platform_profile(
            qt_platform_name=kwargs.get("qt_platform_name", "android"),
            **{k: v for k, v in kwargs.items() if k != "qt_platform_name"},
        )
        assert android.is_mobile is True
        assert android.platform == "android"
        assert android.is_android is True
        assert android.input_mode == "touch"

    # Wide Android tablet and landscape phone User-Agents stay mobile/touch.
    for ua in (
        (
            "Mozilla/5.0 (Linux; Android 14; Pixel Tablet) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
        ),
        (
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36"
        ),
        (
            "Mozilla/5.0 (iPad; CPU OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
        ),
    ):
        web_mobile = detect_platform_profile(
            sys_platform="emscripten",
            env={},
            qt_platform_name="wasm",
            user_agent=ua,
        )
        assert web_mobile.is_mobile is True
        assert web_mobile.platform in ("mobile_web", "android", "ios")
        assert web_mobile.input_mode == "touch"

    # A deterministic env override hook selects the profile explicitly.
    override = detect_platform_profile(
        sys_platform="win32",
        env={"SOLIDWRITING_PLATFORM_PROFILE": "android"},
        qt_platform_name="windows",
        pointer="fine",
        has_hover=True,
    )
    assert override.is_mobile is True
    assert override.source == "env"
    assert detect_platform_profile(
        platform="linux", env={"ANDROID_ARGUMENT": "1"}, qt_platform_name="offscreen"
    ).is_android is True
    assert classify_viewport(1280, 800, platform="android").is_mobile_platform is True


def test_linux_touchpad_finger_pointer_stays_desktop_fine_pointer() -> None:
    from PySide6.QtGui import QPointingDevice

    result = _classify_pointing_device(
        QPointingDevice.DeviceType.TouchPad,
        QPointingDevice.PointerType.Finger,
        hover_capable=False,
        touch_available=True,
        device_type=QPointingDevice.DeviceType,
        pointer_type=QPointingDevice.PointerType,
    )
    assert result == ("fine", True, True)

    touchscreen = _classify_pointing_device(
        QPointingDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        hover_capable=False,
        touch_available=True,
        device_type=QPointingDevice.DeviceType,
        pointer_type=QPointingDevice.PointerType,
    )
    assert touchscreen == ("coarse", False, True)

    linux_desktop = detect_platform_profile(
        sys_platform="linux",
        os_name="Linux",
        env={},
        qt_platform_name="xcb",
        pointer="fine",
        has_hover=True,
        touch_available=True,
    )
    assert linux_desktop.platform == "desktop"
    assert linux_desktop.is_mobile is False
    assert linux_desktop.input_mode == "mouse"


def test_detect_input_environment_touchpad_hybrid_and_touchscreen(
    qapp: QApplication, monkeypatch: Any
) -> None:
    del qapp
    from PySide6.QtGui import QPointingDevice

    class _FakeDevice:
        def __init__(self, dev_type: object, ptr_type: object) -> None:
            self._dev_type = dev_type
            self._ptr_type = ptr_type

        def type(self) -> object:
            return self._dev_type

        def pointerType(self) -> object:
            return self._ptr_type

        def hasCapability(self, _cap: object) -> bool:
            return False

    touchpad = _FakeDevice(
        QPointingDevice.DeviceType.TouchPad,
        QPointingDevice.PointerType.Finger,
    )
    touchscreen = _FakeDevice(
        QPointingDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
    )

    # Touchpad-only Linux laptop stays desktop fine pointer without touch_available.
    monkeypatch.setattr(QPointingDevice, "devices", staticmethod(lambda: [touchpad]))
    monkeypatch.setattr(
        QPointingDevice, "primaryPointingDevice", staticmethod(lambda: touchpad)
    )
    assert _detect_input_environment() == ("fine", True, False)

    # Hybrid laptop with TouchScreen reported first stays desktop primary.
    monkeypatch.setattr(
        QPointingDevice, "devices", staticmethod(lambda: [touchscreen, touchpad])
    )
    monkeypatch.setattr(
        QPointingDevice, "primaryPointingDevice", staticmethod(lambda: touchscreen)
    )
    assert _detect_input_environment() == ("fine", True, True)

    # Pure touchscreen tablet without mouse or touchpad stays mobile touch.
    monkeypatch.setattr(QPointingDevice, "devices", staticmethod(lambda: [touchscreen]))
    monkeypatch.setattr(
        QPointingDevice, "primaryPointingDevice", staticmethod(lambda: touchscreen)
    )
    assert _detect_input_environment() == ("coarse", False, True)


def test_desktop_narrow_and_landscape_stay_desktop_platform() -> None:
    for w, h in ((360, 740), (384, 832), (640, 360), (768, 1024)):
        state = classify_viewport(w, h, platform_profile=DESKTOP_PROFILE)
        assert state.is_desktop_platform is True
        assert state.is_mobile_platform is False
        assert state.is_mobile is False
        assert state.touch_mode is False
        assert state.input_mode == "mouse"
        assert state.min_hit_px < 44
        assert state.status_bar_compact is False
        assert state.ribbon_mode not in ("bottom_sheet", "ultra_slim")
        assert state.is_phone is False and state.is_tablet is False
        # Layout sizing still reflects viewport dimensions/orientation.
        assert state.orientation == ("portrait" if h >= w else "landscape")
    narrow = classify_viewport(360, 740, platform_profile=DESKTOP_PROFILE)
    assert narrow.viewport_class == "phone_portrait_narrow"
    assert narrow.show_vruler is False
    assert narrow.ribbon_mode == "compact"
    landscape = classify_viewport(640, 360, platform_profile=DESKTOP_PROFILE)
    assert landscape.viewport_class == "phone_landscape"
    assert landscape.ribbon_mode == "compact"
    assert landscape.platform_profile == DESKTOP_PROFILE


def test_touch_simulation_stays_desktop_platform_chrome() -> None:
    state = classify_viewport(
        360, 740, touch_sim=True, platform_profile=DESKTOP_PROFILE
    )
    assert state.touch_mode is True
    assert state.input_mode == "hybrid"
    assert state.min_hit_px >= 44
    assert state.is_desktop_platform is True
    assert state.is_mobile_platform is False
    assert state.ribbon_mode == "compact"
    assert state.status_bar_compact is False


def test_mobile_tablets_and_wide_landscape_stay_mobile_touch() -> None:
    for w, h in (
        (360, 740),
        (480, 854),
        (640, 360),
        (844, 390),
        (768, 1024),
        (1024, 768),
        (1280, 800),
        (1440, 900),
        (2560, 1080),
        (1200, 1600),
    ):
        state = classify_viewport(w, h, platform_profile=ANDROID_PROFILE)
        assert state.is_mobile_platform is True
        assert state.is_desktop_platform is False
        assert state.touch_mode is True
        assert state.input_mode == "touch"
        assert state.min_hit_px >= 44
        assert not state.viewport_class.startswith("desktop_")
        assert state.overlay_panes is True
        assert state.max_open_side_panes == 1
        assert state.side_pane_mode in ("drawer", "bottom_sheet")
        assert state.platform_profile.is_android is True
    wide = classify_viewport(1280, 800, platform_profile=ANDROID_PROFILE)
    assert wide.viewport_class == "tablet_landscape"
    assert wide.ribbon_mode == "compact"
    assert wide.is_tablet is True
    wide_portrait = classify_viewport(1200, 1600, platform_profile=ANDROID_PROFILE)
    assert wide_portrait.viewport_class == "tablet_portrait"
    phone_landscape = classify_viewport(640, 360, platform_profile=ANDROID_PROFILE)
    assert phone_landscape.ribbon_mode == "ultra_slim"
    assert phone_landscape.is_phone is True

    coarse = detect_platform_profile(
        sys_platform="win32",
        env={},
        qt_platform_name="windows",
        pointer="coarse",
        has_hover=False,
    )
    asserted_tablet = classify_viewport(1440, 900, platform_profile=coarse)
    assert asserted_tablet.is_mobile_platform is True
    assert asserted_tablet.touch_mode is True
    assert asserted_tablet.viewport_class == "tablet_landscape"


def test_desktop_narrow_resize_preserves_features_shortcuts_and_window_controls() -> None:
    doc = DocumentBuilder.create().paragraph("Desktop narrow regression").build()
    app = mount_editor(doc, ribbon=True, platform_profile=DESKTOP_PROFILE)
    try:
        app.window.resize(1440, 900)
        app.window.show()
        _flush()
        flags_before = app.window.windowFlags()
        shortcuts_before = {
            key: shortcut.isEnabled() for key, shortcut in app._app_shortcuts.items()
        }
        assert app._shortcut_f.isEnabled() is True

        app.window.resize(360, 740)
        _flush()
        state = app.apply_responsive_layout(
            360, 740, platform_profile=DESKTOP_PROFILE
        )
        _flush()
        assert state.is_desktop_platform is True
        assert state.touch_mode is False
        assert state.input_mode == "mouse"
        assert app._touch_controller.state.enabled is False
        assert app.root.property("touch-mode") is False
        assert app.root.property("mobile-shell") is False
        assert app.root.property("platform") == "desktop"
        # No mobile window/ribbon chrome appears on desktop resize.
        assert app.toolbar._title_bar.isVisibleTo(app.window) is False
        assert app.toolbar.mobile_back_btn.isVisibleTo(app.window) is False
        assert app.toolbar.mobile_focus_btn.isVisibleTo(app.window) is False
        assert app.toolbar.mobile_documents_btn.isVisibleTo(app.window) is False
        assert app.toolbar.mobile_background_btn.isVisibleTo(app.window) is False
        assert state.ribbon_mode == "compact"
        assert state.status_bar_compact is False
        # Desktop features remain present.
        for control in (
            app.unit_item,
            app.print_layout_btn,
            app.multi_page_btn,
            app.focus_view_btn,
            app.zoom_slider,
            app.zoom_out_btn,
            app.zoom_in_btn,
        ):
            assert control.isHidden() is False
        # Desktop shortcuts remain enabled and window frame hints are untouched.
        assert {k: s.isEnabled() for k, s in app._app_shortcuts.items()} == shortcuts_before
        assert app._shortcut_f.isEnabled() is True
        assert app.window.windowFlags() == flags_before
        assert not bool(app.window.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert app.window.isFullScreen() is False

        # Touch simulation on a narrow desktop keeps desktop platform chrome too.
        touch_sim_state = app.apply_responsive_layout(
            360, 740, touch_sim=True, platform_profile=DESKTOP_PROFILE
        )
        _flush()
        assert touch_sim_state.is_desktop_platform is True
        assert touch_sim_state.touch_mode is True
        assert touch_sim_state.input_mode == "hybrid"
        assert touch_sim_state.ribbon_mode == "compact"
        assert app.toolbar._title_bar.isVisibleTo(app.window) is False
        assert app.toolbar.mobile_back_btn.isVisibleTo(app.window) is False
        assert app.focus_view_btn.isHidden() is False
        assert app.zoom_slider.isHidden() is False
        assert app.window.windowFlags() == flags_before
        app._touch_sim = False

        # Short landscape desktop resizes compact the ribbon, never mobile chrome.
        app.window.resize(640, 360)
        _flush()
        landscape = app.apply_responsive_layout(
            640, 360, platform_profile=DESKTOP_PROFILE
        )
        _flush()
        assert landscape.is_desktop_platform is True
        assert landscape.touch_mode is False
        assert landscape.ribbon_mode == "compact"
        assert landscape.status_bar_compact is False
        assert app.toolbar._title_bar.isVisibleTo(app.window) is False
        assert app.focus_view_btn.isHidden() is False
        assert app.statusbar.isHidden() is False
        assert app.window.windowFlags() == flags_before

        # Returning to desktop standard restores the full ribbon.
        app.window.resize(1440, 900)
        _flush()
        restored = app.apply_responsive_layout(
            1440, 900, platform_profile=DESKTOP_PROFILE
        )
        assert restored.ribbon_mode == "full"
        assert restored.touch_mode is False
        assert app.window.windowFlags() == flags_before
    finally:
        app.destroy()


def test_mobile_wide_tablet_shows_mobile_shell_controls_and_actions() -> None:
    doc = DocumentBuilder.create().paragraph("Mobile shell regression").build()
    app = mount_editor(doc, ribbon=True, platform_profile="android")
    try:
        app.window.resize(1280, 800)
        app.window.show()
        _flush()
        state = app.apply_responsive_layout(1280, 800, platform_profile=ANDROID_PROFILE)
        _flush()
        assert state.is_mobile_platform is True
        assert state.touch_mode is True
        assert state.viewport_class == "tablet_landscape"
        assert app._touch_controller.state.enabled is True
        assert app.root.property("touch-mode") is True
        assert app.root.property("mobile-shell") is True
        assert app.toolbar._title_bar.isVisibleTo(app.window) is True
        mobile_controls = (
            app.toolbar.mobile_home_btn,
            app.toolbar.mobile_commands_btn,
        )
        for button in mobile_controls:
            assert button.isVisibleTo(app.window) is True
            assert button.width() >= 36 and button.height() >= 36
            assert button.accessibleName().strip() != ""
            assert button.toolTip().strip() != ""
        for hidden in (
            app.toolbar.mobile_back_btn,
            app.toolbar.mobile_focus_btn,
            app.toolbar.mobile_documents_btn,
            app.toolbar.mobile_background_btn,
        ):
            assert hidden.isVisibleTo(app.window) is False

        # Focus/fullscreen toggle keeps the mobile shell controls reachable.
        app.toolbar.mobile_focus_btn.click()
        _flush()
        assert app._focus_view is True
        assert app.toolbar.mobile_focus_btn.isChecked() is True
        assert app.toolbar._title_bar.isVisibleTo(app.window) is True
        assert app.toolbar.mobile_commands_btn.isVisibleTo(app.window) is True
        app.toolbar.mobile_focus_btn.click()
        _flush()
        assert app._focus_view is False
        assert app.toolbar.mobile_focus_btn.isChecked() is False

        # Document/tab switcher drawer opens the in-window Backstage and back exits.
        app.toolbar.mobile_documents_btn.click()
        _flush()
        assert app._backstage is not None
        assert app.root_stack.currentWidget() is app._backstage
        assert app.root.property("mobile-drawer-open") is True
        assert app.mobile_back_action() == "backstage"
        _flush()
        assert app.root_stack.currentWidget() is app.editor_shell
        assert app.root.property("mobile-drawer-open") is False

        # Side drawer back action closes the outline; read mode closes too.
        app.set_outline_open(True)
        assert app.outline_open() is True
        assert app.mobile_back_action() == "drawer"
        assert app.outline_open() is False
        assert app.toggle_read_mode(True) is True
        assert app.toolbar._title_bar.isVisibleTo(app.window) is True
        assert app.mobile_back_action() == "read_mode"
        assert app._read_mode_active is False

        # Minimize/background alternative minimizes with a documented fallback.
        assert app.mobile_background_or_minimize() == "background"
        _flush()
        assert app.window.isMinimized() is True
        app.window.showNormal()
        _flush()
        assert app.mobile_toggle_focus_fullscreen() is True
        assert app._focus_view is True
        assert app.mobile_toggle_focus_fullscreen() is False

        # Mobile shell survives orientation/width changes (landscape phone and
        # portrait tablet) without falling back to desktop chrome.
        for w, h, expected in (
            (640, 360, "phone_landscape"),
            (360, 740, "phone_portrait_narrow"),
            (1200, 1600, "tablet_portrait"),
        ):
            app.window.resize(w, h)
            _flush()
            next_state = app.apply_responsive_layout(
                w, h, platform_profile=ANDROID_PROFILE
            )
            _flush()
            assert next_state.is_mobile_platform is True
            assert next_state.touch_mode is True
            assert next_state.viewport_class == expected
            assert app.toolbar._title_bar.isVisibleTo(app.window) is True
            assert app.toolbar.mobile_home_btn.isVisibleTo(app.window) is True
            assert app.toolbar.mobile_commands_btn.isVisibleTo(app.window) is True
            assert app.toolbar.mobile_back_btn.isVisibleTo(app.window) is False
            assert app.toolbar.mobile_focus_btn.isVisibleTo(app.window) is False
        phone_landscape = app.responsive_state
        assert phone_landscape is not None
        app.apply_responsive_layout(640, 360, platform_profile=ANDROID_PROFILE)
        _flush()
        canvas_ratio = app.view.viewport().height() / max(1, app.window.height())
        assert canvas_ratio >= 0.65
    finally:
        app.destroy()


def test_mobile_shell_switching_does_not_depend_on_viewport_size(build: Any) -> None:
    editor = build(doc=doc_of("Profile switch regression"), ribbon=True)
    try:
        editor.window.resize(1280, 800)
        editor.window.show()
        _flush()
        editor.set_platform_profile(DESKTOP_PROFILE)
        _flush()
        assert editor.responsive_state.is_desktop_platform is True
        assert editor.toolbar.mobile_back_btn.isVisibleTo(editor.window) is False
        assert editor.toolbar.mobile_home_btn.isVisibleTo(editor.window) is False

        editor.set_platform_profile(ANDROID_PROFILE)
        _flush()
        assert editor.responsive_state.is_desktop_platform is False
        assert editor.responsive_state.touch_mode is True
        assert editor.toolbar._title_bar.isVisibleTo(editor.window) is True
        assert editor.toolbar.mobile_home_btn.isVisibleTo(editor.window) is True
        assert editor.toolbar.mobile_commands_btn.isVisibleTo(editor.window) is True
        assert editor.toolbar.mobile_back_btn.isVisibleTo(editor.window) is False

        editor.set_platform_profile(DESKTOP_PROFILE)
        _flush()
        assert editor.responsive_state.is_desktop_platform is True
        assert editor.responsive_state.touch_mode is False
        assert editor.toolbar._title_bar.isVisibleTo(editor.window) is False
        assert editor.toolbar.mobile_back_btn.isVisibleTo(editor.window) is False
        assert editor.toolbar.mobile_home_btn.isVisibleTo(editor.window) is False

        # Back/close at root closes the shell window cleanly on mobile shells.
        editor.set_outline_open(False)
        editor.set_inspector_open(False)
        editor.set_review_open(False)
        editor.set_platform_profile(ANDROID_PROFILE)
        _flush()
        assert editor.mobile_back_action() == "close"
        _flush()
        assert editor.window.isVisible() is False
    finally:
        editor.destroy()
