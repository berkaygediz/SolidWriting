# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for display-native 60-1000 Hz motion and smooth side-pane slides."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QApplication

from solidwriting.ui.smooth_motion import (
    DisplayClockAnimation,
    display_frame_interval_ms,
    display_refresh_hz,
)


class _StubScreen:
    def __init__(self, hz: float) -> None:
        self._hz = hz

    def refreshRate(self) -> float:  # noqa: N802 - Qt API
        return self._hz


class _StubWidget:
    def __init__(self, hz: float) -> None:
        self._screen = _StubScreen(hz)

    def screen(self) -> _StubScreen:
        return self._screen


def test_display_frame_interval_scales_across_60_to_1000_hz() -> None:
    expected = (
        (60.0, 8),
        (120.0, 8),
        (144.0, 6),
        (165.0, 6),
        (240.0, 4),
        (250.0, 4),
        (360.0, 2),
        (500.0, 2),
        (1000.0, 1),
    )
    for hz, want_ms in expected:
        w: Any = _StubWidget(hz)
        assert display_refresh_hz(w) == hz
        assert display_frame_interval_ms(w) == want_ms
    # Above 1000 Hz clamps safely to 1000 Hz / 1 ms, invalid/zero keeps the 8 ms VRR floor.
    assert display_frame_interval_ms(_StubWidget(1440.0)) == 1  # type: ignore[arg-type]
    assert display_frame_interval_ms(_StubWidget(0.0)) == 8  # type: ignore[arg-type]


def test_display_clock_animation_tracks_wall_clock_at_high_refresh_rate(
    qapp: Any, monkeypatch: Any
) -> None:
    del qapp
    now = [10.0]
    monkeypatch.setattr("solidwriting.ui.smooth_motion.perf_counter", lambda: now[0])

    seen: list[float] = []
    done = [False]
    anim = DisplayClockAnimation(target=_StubWidget(250.0), easing="out_quart")  # type: ignore[arg-type]
    anim.setStartValue(0.0)
    anim.setEndValue(300.0)
    anim.setDuration(200)
    anim.valueChanged.connect(seen.append)
    anim.finished.connect(lambda: done.__setitem__(0, True))
    anim.start()

    assert anim.is_running is True
    assert anim.interval_ms == 4  # 250 Hz -> 4 ms frame pacing

    now[0] = 10.05  # 25% elapsed
    anim._tick()
    assert seen and 0.0 < seen[-1] < 300.0

    now[0] = 10.10  # 50% elapsed
    anim._tick()
    assert seen[-1] > seen[-2] and seen[-1] < 300.0

    now[0] = 10.21  # 100% elapsed
    anim._tick()
    assert seen[-1] == 300.0
    assert done[0] is True
    assert anim.is_running is False


def test_side_pane_clip_reveal_drives_real_intermediate_widths_without_snapping(
    build: Any, qapp: Any, monkeypatch: Any
) -> None:
    editor = build(doc=doc_of("Heading 1", "Body paragraph"))
    editor.window.resize(1280, 760)
    editor.window.show()
    qapp.processEvents()

    # Enable animations in offscreen test by simulating a live 240 Hz platform.
    monkeypatch.setattr(QApplication, "platformName", staticmethod(lambda: "windows"))
    now = [5.0]
    monkeypatch.setattr("solidwriting.ui.smooth_motion.perf_counter", lambda: now[0])
    monkeypatch.setattr(
        "solidwriting.ui.smooth_motion.display_frame_interval_ms",
        lambda _w=None: 4,
    )

    for token, open_fn, dock in (
        ("outline", editor.set_outline_open, editor.outline),
        ("inspector", editor.set_inspector_open, editor.inspector),
        ("review", editor.set_review_open, editor.review),
    ):
        editor._set_pane_open(dock, False, immediate=True)
        qapp.processEvents()
        assert dock.isHidden()

        open_fn(True)
        qapp.processEvents()  # fires deferred _begin_clock
        anim = editor._pane_anims.get(token)
        assert anim is not None and isinstance(anim, DisplayClockAnimation)
        assert anim.interval_ms == 4  # 240 Hz
        assert editor._pane_animating is True

        target_w = editor._pane_target_widths[token]
        inner = editor._dock_inner_pane(dock)
        assert inner is not None
        # Inner pane is pinned to target_w so content never squishes/reflows mid-slide.
        assert inner.minimumWidth() == target_w
        assert inner.maximumWidth() == target_w

        # Advance to ~20% of 210 ms -> dock must sit cleanly at an intermediate width.
        now[0] += 0.042
        anim._tick()
        qapp.processEvents()
        mid_w = dock.maximumWidth()
        assert 1 < mid_w < target_w, f"{token} snapped instead of sliding: mid_w={mid_w}"
        assert dock.minimumWidth() == mid_w

        # Complete the slide -> unpins inner & restores splitter resize bounds.
        now[0] += 0.25
        anim._tick()
        qapp.processEvents()
        assert token not in editor._pane_anims
        assert editor._pane_animating is False
        assert dock.isVisible()
        assert inner.minimumWidth() == 0
        assert inner.maximumWidth() == 16777215
        assert editor._pane_target_widths[token] == target_w

        # Closing also glides smoothly through intermediate widths before hiding.
        open_fn(False)
        close_anim = editor._pane_anims.get(token)
        assert close_anim is not None and close_anim.interval_ms == 4
        now[0] += 0.04
        close_anim._tick()
        qapp.processEvents()
        close_mid_w = dock.maximumWidth()
        assert 0 < close_mid_w < target_w
        now[0] += 0.25
        close_anim._tick()
        qapp.processEvents()
        assert dock.isHidden()
        assert editor._pane_target_widths[token] == target_w
