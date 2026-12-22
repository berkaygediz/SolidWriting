# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 4 automated 9-Orientation Responsive Matrix & Touch Simulation tests."""

from __future__ import annotations

from typing import Any

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.responsive import (
    CANONICAL_9_PROFILES,
    clamp_dialog_size,
    classify_viewport,
)
from solidwriting.ui.touch_input import (
    KineticScroller,
    LongPressDetector,
    PinchZoomTracker,
    SelectionGrabHandle,
    TouchSimulationState,
)


def _doc() -> Document:
    return Document(
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
        ),
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(
                    Run(
                        text="Responsive matrix verification across 9 orientations.",
                        style=CharStyle(
                            font_family="Calibri",
                            font_size_px=15.0,
                            bold=False,
                            italic=False,
                            underline=False,
                            strikethrough=False,
                            color="#000000",
                        ),
                    ),
                ),
                style=ParaStyle(
                    align="left",
                    line_height=1.15,
                    space_before_px=0.0,
                    space_after_px=6.0,
                    indent_first_line_px=0.0,
                    indent_left_px=0.0,
                ),
            ),
        ),
    )


def test_responsive_all_9_canonical_profiles_and_dialog_clamping() -> None:
    seen_profiles = set()
    for expected_p9, w, h in CANONICAL_9_PROFILES:
        mobile_expected = expected_p9.startswith(("phone_", "tablet_"))
        profile = ANDROID_PROFILE if mobile_expected else DESKTOP_PROFILE
        st = classify_viewport(w, h, platform_profile=profile)
        assert st.profile_9 == expected_p9, f"{w}x{h} -> {st.profile_9} != {expected_p9}"
        seen_profiles.add(st.profile_9)
        cw, ch = clamp_dialog_size(720, 620, w, h)
        assert cw <= max(240, w - 16)
        assert ch <= max(200, h - 16)
        if st.is_phone:
            assert st.min_hit_px >= 44
            assert st.show_vruler is False
        if mobile_expected:
            assert st.touch_mode is True and st.is_mobile_platform is True
        else:
            assert st.touch_mode is False and st.is_desktop_platform is True
        if expected_p9.startswith("phone_landscape") and mobile_expected:
            assert st.ribbon_mode == "ultra_slim"
            assert st.header_height_px <= 36
    assert len(seen_profiles) == 9

    # Touch simulation on desktop promotes hit targets to >=44px & InputMode='hybrid'
    hybrid = classify_viewport(
        1440, 900, touch_sim=True, platform_profile=DESKTOP_PROFILE
    )
    assert hybrid.touch_mode is True
    assert hybrid.input_mode == "hybrid"
    assert hybrid.min_hit_px >= 44
    assert hybrid.is_desktop_platform is True


def test_responsive_touch_simulation_gestures_and_grab_handles(qapp: Any) -> None:
    cfg = TouchSimulationState(enabled=True)
    assert cfg.min_target_px == 44 and cfg.long_press_ms == 450

    # Kinetic scroll inertia
    scroller = KineticScroller()
    scroller.begin_drag()
    scroller.push_delta(0.0, 24.0, 16.0)
    assert scroller.release() is True
    dx, dy = scroller.step_frame()
    assert dx == 0.0 and dy > 10.0

    # Pinch-to-zoom clamping
    pinch = PinchZoomTracker()
    pinch.begin(1.0, 100.0)
    assert abs(pinch.update(150.0) - 1.5) < 1e-6
    assert pinch.update(1000.0) == 4.0
    assert pinch.update(5.0) == 0.25
    pinch.end()

    # Long press 450ms detection & slop cancel
    lp = LongPressDetector()
    lp.press(100.0, 100.0, 1000)
    assert lp.check(1300) is False
    assert lp.check(1450) is True
    lp.release()
    lp.press(100.0, 100.0, 2000)
    lp.move(120.0, 100.0)  # exceeds 8px slop -> cancels
    assert lp.check(2600) is False

    # Teardrop SelectionGrabHandle >= 44x44px touch hit target
    handle = SelectionGrabHandle()
    assert handle.width() >= 44 and handle.height() >= 44


def test_responsive_main_window_responsive_matrix_and_phone_landscape_canvas_ratio(
    qapp: Any,
) -> None:
    app = mount_editor(_doc(), view=ViewOptions(zoom=1.0))
    app.build_ribbon()
    try:
        app.window.show()
        for expected_p9, w, h in CANONICAL_9_PROFILES:
            mobile_expected = expected_p9.startswith(("phone_", "tablet_"))
            profile = ANDROID_PROFILE if mobile_expected else DESKTOP_PROFILE
            app.window.resize(w, h)
            st = app.apply_responsive_layout(w, h, platform_profile=profile)
            qapp.processEvents()
            assert st.profile_9 == expected_p9
            if expected_p9.startswith("phone_landscape"):
                # Document canvas must keep >= 65% of vertical height in Phone Landscape!
                canvas_ratio = app.view.viewport().height() / max(1, app.window.height())
                assert canvas_ratio >= 0.65, (
                    f"{expected_p9} ({w}x{h}) canvas_ratio={canvas_ratio:.2f} < 0.65"
                )
                assert app.vruler.isHidden() is True
                assert app.ruler_row.isHidden() is True
            elif expected_p9 == "desktop_standard":
                assert app.vruler.isHidden() is False
                assert app.ruler_row.isHidden() is False

        # Touch simulation toggle works cleanly on desktop
        app.apply_responsive_layout(1440, 900, platform_profile=DESKTOP_PROFILE)
        app.set_touch_simulation(True)
        st_touch = app.apply_responsive_layout(1440, 900, platform_profile=DESKTOP_PROFILE)
        assert st_touch.touch_mode is True and st_touch.min_hit_px >= 44
        app.set_touch_simulation(False)
    finally:
        app.destroy()
