# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Settings animation wiring and preference audit fixes."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of, place_caret
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    reset_preference_store,
    set_preference_store,
)

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture(autouse=True)
def _isolated_preferences() -> Any:
    set_preference_store(MemoryPreferenceStore())
    yield
    reset_preference_store()


def _pump(qapp: Any, ms: float) -> None:
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.004)


def _wait_until(
    qapp: Any, predicate: Callable[[], bool], timeout: float = 2.0
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.004)
    qapp.processEvents()
    return predicate()


def _active_labels(row: Any) -> list[str]:
    out: list[str] = []
    for b in row.buttons:
        if b.objectName() == "sw-set-switch":
            out.append("On" if b.property("sw_value") == "on" else "Off")
        elif b.property("active") is True:
            out.append(b.text())
    return out


def test_animation_effects_preserves_smooth_zoom_pref_and_commits_animation(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("Animation effects test"), ribbon=True)
    editor.set_smooth_zoom_enabled(False)
    editor.set_editor_setting("sw-animation-effects", "off")
    assert preference_store().get_item("sw-smooth-zoom") == "0"
    editor.set_editor_setting("sw-animation-effects", "on")
    assert preference_store().get_item("sw-smooth-zoom") == "0"
    assert editor.smooth_zoom_enabled() is False

    editor.set_smooth_zoom_enabled(True)
    editor.set_editor_setting("sw-animation-effects", "off")
    assert preference_store().get_item("sw-smooth-zoom") == "1"
    assert editor.smooth_zoom_enabled() is True
    editor.set_editor_setting("sw-animation-effects", "on")
    assert editor.smooth_zoom_enabled() is True

    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.animate_zoom_to(1.5, duration_ms=300)
    assert editor._zoom_anim_target == pytest.approx(1.5)
    editor.set_editor_setting("sw-smooth-zoom", "off")
    assert editor._zoom_anim_target is None
    assert editor._zoom_anim is None
    assert editor.view.layer.get_zoom() == pytest.approx(1.5)
    assert editor.view.transform().m11() == pytest.approx(1.5)
    editor.set_smooth_zoom_enabled(True)
    editor.set_editor_setting("sw-smooth-zoom", "on")
    editor.animate_zoom_to(1.25, duration_ms=300)
    assert editor._zoom_anim_target == pytest.approx(1.25)
    editor.set_editor_setting("sw-animation-effects", "off")
    assert editor.smooth_zoom_enabled() is True
    editor.set_editor_setting("sw-smooth-zoom", "off")
    assert editor._zoom_anim_target is None
    assert editor._zoom_anim is None
    assert editor.view.layer.get_zoom() == pytest.approx(1.25)
    assert editor.view.transform().m11() == pytest.approx(1.25)


def test_settings_animation_rows_wire_to_runtime_preferences(build: Any) -> None:
    editor = build(doc=doc_of("Animation rows wiring"), ribbon=True)
    ctl = editor._ribbon_ctl
    ctl.open_settings()
    handle = ctl._settings_dlg
    try:
        zoom_row = handle.row("sw-smooth-zoom")
        assert zoom_row is not None
        assert _active_labels(zoom_row) == ["On"]
        zoom_row.buttons[0].click()  # Off
        assert preference_store().get_item("sw-smooth-zoom") == "off"
        assert editor.smooth_zoom_enabled() is False
        zoom_row.buttons[0].click()  # On
        assert editor.smooth_zoom_enabled() is True

        effects_row = handle.row("sw-animation-effects")
        assert effects_row is not None
        effects_row.buttons[0].click()  # Off
        assert preference_store().get_item("sw-animation-effects") == "off"
        assert editor.smooth_zoom_enabled() is True
        assert editor.smooth_caret_enabled() is True
        effects_row.buttons[0].click()  # On
        assert preference_store().get_item("sw-animation-effects") == "on"
        assert editor.smooth_zoom_enabled() is True

        blink_row = handle.row("sw-caret-blink")
        assert blink_row is not None
        blink_row.buttons[0].click()  # Off
        assert editor.view.layer._blink_enabled is False
        blink_row.buttons[0].click()  # On
        assert editor.view.layer._blink_enabled is True

        glide_row = handle.row("sw-smooth-caret")
        assert glide_row is not None
        assert _active_labels(glide_row) == ["On"]
        glide_row.buttons[0].click()  # Off
        assert preference_store().get_item("sw-smooth-caret") == "off"
        assert editor.smooth_caret_enabled() is False
        glide_row.buttons[0].click()  # On
        assert preference_store().get_item("sw-smooth-caret") == "on"
        assert editor.smooth_caret_enabled() is True
    finally:
        handle.close()


def test_ui_zoom_controls_animate_intermediate_frames_and_settle(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("Zoom animation UI"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_smooth_zoom_enabled(True)
    editor.set_editor_setting("sw-animation-effects", "on")
    ctl = editor._ribbon_ctl
    assert ctl is not None
    step = editor.config.behavior.zoom_step
    expected = step
    assert editor.view.layer.get_zoom() == pytest.approx(1.0)

    ctl._zoom_in_btn.click()
    assert editor._zoom_anim_target == pytest.approx(expected)
    assert editor.view.layer.get_zoom() == pytest.approx(1.0)
    intermediates: list[float] = []
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        scale = editor.view.transform().m11()
        if 1.0 < scale < expected:
            intermediates.append(scale)
        if editor._zoom_anim_target is None:
            break
        time.sleep(0.004)
    assert intermediates, "zoom-in click produced no intermediate transform frames"
    assert editor._zoom_anim_target is None
    assert editor.view.layer.get_zoom() == pytest.approx(expected)
    assert editor.view.transform().m11() == pytest.approx(expected)
    assert editor.zoom_label.text() == f"{round(expected * 100)}%"

    # Zoom select and status-bar slider share the animated UI route.
    ctl._zoom_sel.setCurrentIndex(ctl._zoom_sel.findText("150%"))
    assert editor._zoom_anim_target == pytest.approx(1.5)
    editor.finish_zoom_animation()
    assert editor.view.layer.get_zoom() == pytest.approx(1.5)
    editor.zoom_slider.setValue(80)
    assert editor._zoom_anim_target == pytest.approx(0.8)
    editor.finish_zoom_animation()
    assert editor.view.layer.get_zoom() == pytest.approx(0.8)

    # With Smooth Zoom off directly the same UI route jumps immediately.
    editor.set_editor_setting("sw-smooth-zoom", "off")
    ctl._zoom_in_btn.click()
    assert editor._zoom_anim_target is None
    assert editor.view.layer.get_zoom() == pytest.approx(0.8 * step)


def test_caret_blink_animation_toggles_and_holds_static_when_disabled(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("Blink test text"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    place_caret(editor, "p0", 2)
    qapp.processEvents()
    layer = editor.view.layer
    assert layer._blink_enabled is True
    states: list[bool] = []
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        visible = layer._blink_visible
        if not states or states[-1] != visible:
            states.append(visible)
        if states[-2:] == [False, True]:
            break
        time.sleep(0.004)
    assert states[-2:] == [False, True], f"caret never completed a blink cycle: {states}"
    assert layer._blink_timer is not None and layer._blink_timer.isActive()

    page = layer._caret_page
    surface = layer._placeholders[page] if page is not None else None
    assert surface is not None

    editor.set_editor_setting("sw-caret-blink", "off")
    qapp.processEvents()
    assert layer._blink_enabled is False
    assert layer._blink_visible is True
    assert surface._blink_visible is True
    assert layer._blink_timer is not None and not layer._blink_timer.isActive()
    _pump(qapp, 700)
    assert layer._blink_visible is True
    assert surface._blink_visible is True

    editor.set_editor_setting("sw-caret-blink", "on")
    assert layer._blink_timer is not None and layer._blink_timer.isActive()
    assert _wait_until(qapp, lambda: layer._blink_visible is False, 1.3)


def test_saved_caret_blink_preference_applies_on_mount(
    build: Any, qapp: Any
) -> None:
    preference_store().set_item("sw-caret-blink", "off")
    editor = build(doc=doc_of("Saved blink preference"), ribbon=True)
    qapp.processEvents()
    layer = editor.view.layer
    assert layer._blink_enabled is False
    place_caret(editor, "p0", 1)
    qapp.processEvents()
    assert layer._blink_visible is True
    assert layer._blink_timer is not None and not layer._blink_timer.isActive()


def test_smooth_caret_glide_animates_frames_and_restores_base_caret(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("hello world"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_editor_setting("sw-animation-effects", "on")
    editor.set_editor_setting("sw-smooth-caret", "on")
    assert editor.smooth_caret_enabled() is True

    place_caret(editor, "p0", 0)
    qapp.processEvents()
    _pump(qapp, 30)
    glide = editor._caret_glide
    layer = editor.view.layer
    assert glide.isHidden() is True
    assert glide.tracker.current is not None
    start_caret = layer._caret
    assert start_caret is not None
    start_x = glide.tracker.current[0]

    place_caret(editor, "p0", 7)
    assert glide.isHidden() is False
    assert glide.tracker.active is True
    assert editor._caret_glide_target is not None
    assert layer._caret is None

    intermediates: list[float] = []
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        qapp.processEvents()
        current = glide.tracker.current
        if current is not None and glide.tracker.active and current[0] != start_x:
            intermediates.append(current[0])
        if not glide.tracker.active and glide.isHidden():
            break
        time.sleep(0.004)
    assert intermediates, "smooth caret glide produced no intermediate frames"
    assert glide.isHidden() is True
    assert glide.tracker.active is False
    assert editor._caret_glide_target is None
    final_tracker = glide.tracker.current
    assert final_tracker is not None
    assert final_tracker[0] > start_x
    assert all(start_x < x <= final_tracker[0] for x in intermediates)
    final_caret = layer._caret
    assert final_caret is not None
    expected = editor._last_caret_rect
    assert expected is not None
    assert final_caret == expected

    # Turning glide off jumps immediately; turning effects off cancels an active glide.
    editor.set_editor_setting("sw-smooth-caret", "off")
    place_caret(editor, "p0", 2)
    qapp.processEvents()
    assert glide.isHidden() is True
    assert layer._caret == editor._last_caret_rect

    editor.set_editor_setting("sw-smooth-caret", "on")
    place_caret(editor, "p0", 0)
    assert glide.isHidden() is False
    assert editor._caret_glide_target is not None
    assert layer._caret is None
    qapp.processEvents()
    _pump(qapp, 20)
    place_caret(editor, "p0", 9)
    assert glide.isHidden() is False
    assert layer._caret is None
    assert editor._caret_glide_target is not None
    editor.set_editor_setting("sw-smooth-caret", "off")
    assert glide.isHidden() is True
    assert editor._caret_glide_target is None
    restored = layer._caret
    assert restored is not None
    target = editor._last_caret_rect
    assert target is not None and restored == target


def test_saved_touch_mode_preference_applies_to_mounted_editor(
    build: Any, qapp: Any
) -> None:
    preference_store().set_item("sw-touch-sim", "1")
    editor = build(doc=doc_of("Touch mode persistence"), ribbon=True)
    assert editor.touch_simulation_enabled() is True
    assert editor._touch_sim is True
    assert editor.responsive_state is not None
    assert editor.responsive_state.touch_mode is True
    assert editor._touch_controller.state.enabled is True
    editor.apply_responsive_layout(1000, 700)
    assert editor.responsive_state.touch_mode is True
    editor._ribbon_ctl.open_settings()
    handle = editor._ribbon_ctl._settings_dlg
    try:
        row = handle.row("sw-touch-sim")
        assert row is not None
        assert _active_labels(row) == ["On"]
    finally:
        handle.close()


@pytest.mark.skipif(sys.platform == "darwin", reason="Alt KeyTips only on Windows/Linux")
def test_keytips_alt_setting_works_with_always_visible_menubar(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("KeyTips Alt"), ribbon=True)
    editor.set_menubar_always_visible(True)
    editor.set_editor_setting("sw-keytips-on-alt", "on")
    editor.window.show()
    qapp.processEvents()
    released = QKeyEvent(
        QEvent.Type.KeyRelease, Qt.Key.Key_Alt, Qt.KeyboardModifier.NoModifier
    )
    assert editor.eventFilter(editor._viewport, released) is True
    assert editor._keytips_overlay is not None
    assert editor._keytips_overlay.isVisible() is True
    editor.toggle_keytips(False)


def test_settings_theme_row_and_ruler_default_agree_with_runtime_state(
    build: Any
) -> None:
    editor = build(doc=doc_of("Settings audit"), ribbon=True)
    ctl = editor._ribbon_ctl
    options = ctl._settings_options()
    rows = {row.id: row for group in options.groups for row in group.rows}
    theme_row = rows["appearance.theme"]
    assert theme_row.get() == "light"
    assert "appearance.palette" not in rows
    ctl.set_theme_row_pref("warm_paper")
    assert editor.theme_name == "light"
    assert theme_row.get() == "light"
    assert preference_store().get_item("sw-theme") == "light"
    ctl.set_theme_row_pref("slate")
    assert editor.theme_name == "dark"
    assert theme_row.get() == "dark"
    assert preference_store().get_item("sw-theme") == "dark"

    assert options.defaults["view.ruler-unit"] == "cm"
    unit_row = rows["view.ruler-unit"]
    assert unit_row.get() == "cm"
    unit_row.set("in")
    assert editor.unit_item.text() == "in"
    unit_row.set(options.defaults["view.ruler-unit"])
    assert editor.unit_item.text() == "cm"


def test_startup_theme_resolution_restores_saved_palettes() -> None:
    from solidwriting.__main__ import _preferred_theme_name
    from solidwriting.ui.native_theme import THEME_NAMES

    assert _preferred_theme_name(None, None) == "light"
    assert _preferred_theme_name("dark", None) == "dark"
    for palette in THEME_NAMES:
        assert _preferred_theme_name(palette, None) == palette
    assert _preferred_theme_name("warm_paper", None) == "light"
    assert _preferred_theme_name("slate", None) == "dark"
    assert _preferred_theme_name("slate", "light") == "light"
    assert _preferred_theme_name("unknown-palette", None) == "light"


def test_mouse_wheel_scroll_speed_applies_without_smooth_scrolling(
    build: Any, qapp: Any
) -> None:
    long_doc = doc_of("\n".join(f"Scroll line {i}" for i in range(80)))
    editor = build(doc=long_doc, ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    qapp.processEvents()
    editor.set_smooth_scroll(False)
    editor.set_editor_setting("sw-scroll-speed", "slow")
    vsb = editor.view.verticalScrollBar()
    vsb.setValue(0)

    def wheel_event() -> QWheelEvent:
        return QWheelEvent(
            QPointF(200.0, 200.0),
            QPointF(200.0, 200.0),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )

    assert editor._handle_wheel_event(wheel_event()) is True
    assert vsb.value() == 64
    editor.set_editor_setting("sw-scroll-speed", "fast")
    vsb.setValue(0)
    assert editor._handle_wheel_event(wheel_event()) is True
    assert vsb.value() == 168
    editor.set_smooth_scroll(True)
    assert QApplication.instance() is not None


def test_mobile_density_setting_persists_and_keeps_page_area_visible(
    build: Any, qapp: Any
) -> None:
    from solidwriting.ui.platform_profile import ANDROID_PROFILE
    from solidwriting.ui.responsive import classify_viewport

    compact_phone = classify_viewport(
        390, 844, platform_profile=ANDROID_PROFILE, mobile_density="compact"
    )
    normal_phone = classify_viewport(
        390, 844, platform_profile=ANDROID_PROFILE, mobile_density="normal"
    )
    auto_phone = classify_viewport(
        390, 844, platform_profile=ANDROID_PROFILE, mobile_density="auto"
    )
    assert compact_phone.effective_mobile_density == "compact"
    assert normal_phone.effective_mobile_density == "normal"
    assert auto_phone.effective_mobile_density == "compact"
    assert compact_phone.header_height_px < normal_phone.header_height_px

    editor = build(doc=doc_of("Mobile density"), ribbon=True)
    try:
        editor.window.resize(390, 844)
        editor.window.show()
        editor.set_platform_profile(ANDROID_PROFILE)
        editor.set_editor_setting("sw-mobile-density", "compact")
        qapp.processEvents()
        assert editor.mobile_density_setting() == "compact"
        assert editor.root.property("mobile-density") == "compact"
        assert editor.view.isVisible() is True
        assert editor.view.height() > 100

        editor.set_editor_setting("sw-mobile-density", "normal")
        qapp.processEvents()
        assert editor.mobile_density_setting() == "normal"
        assert editor.root.property("mobile-density") == "normal"
        assert editor.view.isVisible() is True
        assert editor.view.height() > 100
    finally:
        editor.destroy()


def test_five_motion_settings_are_independent_and_stay_enabled_on_large_documents(
    build: Any,
) -> None:
    editor = build(doc=doc_of("Motion independence"), ribbon=True)
    try:
        for key in (
            "sw-smooth-scroll",
            "sw-caret-blink",
            "sw-smooth-caret",
            "sw-animation-effects",
            "sw-smooth-zoom",
        ):
            editor.set_editor_setting(key, "on")

        # Turning each motion setting off never disables any other setting.
        editor.set_editor_setting("sw-animation-effects", "off")
        assert editor.smooth_scroll_enabled() is True
        assert editor.view.layer._blink_enabled is True
        assert editor.smooth_caret_enabled() is True
        assert editor.smooth_zoom_enabled() is True

        editor.set_editor_setting("sw-smooth-scroll", "off")
        assert editor.smooth_caret_enabled() is True
        assert editor.smooth_zoom_enabled() is True
        assert editor.view.layer._blink_enabled is True
        editor.set_editor_setting("sw-smooth-scroll", "on")

        editor.set_editor_setting("sw-caret-blink", "off")
        assert editor.smooth_caret_enabled() is True
        assert editor.smooth_zoom_enabled() is True
        editor.set_editor_setting("sw-caret-blink", "on")

        editor.set_editor_setting("sw-smooth-caret", "off")
        assert editor.smooth_zoom_enabled() is True
        assert editor.smooth_scroll_enabled() is True
        editor.set_editor_setting("sw-smooth-caret", "on")

        editor.set_editor_setting("sw-smooth-zoom", "off")
        assert editor.smooth_caret_enabled() is True
        assert editor.smooth_scroll_enabled() is True
        editor.set_editor_setting("sw-smooth-zoom", "on")

        editor.set_editor_setting("sw-animation-effects", "on")

        # Simulated 64k and 100k page counts never auto-disable motion settings.
        from unittest.mock import PropertyMock, patch

        for simulated_pages in (64_000, 100_000):
            with patch.object(
                type(editor.view.layer),
                "page_box_count",
                new_callable=PropertyMock,
                return_value=simulated_pages,
            ):
                assert editor.smooth_scroll_enabled() is True
                assert editor.view.layer._blink_enabled is True
                assert editor.smooth_caret_enabled() is True
                assert editor.smooth_zoom_enabled() is True
                assert editor.setting_value("sw-animation-effects", "on") == "on"
    finally:
        editor.destroy()
