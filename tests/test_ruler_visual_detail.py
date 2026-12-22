# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The ruler widgets expose readable subdivisions without changing their scale."""

from typing import Any

from test_main_window_shell import RULER_THEME

from solidwriting.ui.main_window import HRuler, HRulerGeom, VRuler, VRulerGeom
from solidwriting.ui.preference_store import preference_store, reset_preference_store


def test_ruler_widgets_show_quarter_inch_ticks(qapp: Any) -> None:
    preference_store().set_item("sw-ruler-unit", "in")
    horizontal = HRuler(RULER_THEME, interactive=True, on_commit=lambda *_: None)
    vertical = VRuler(RULER_THEME, interactive=True, on_commit=lambda *_: None)
    try:
        horizontal.resize(800, horizontal.height())
        vertical.resize(vertical.width(), 800)
        horizontal.set_geom(
            HRulerGeom(page_left=0, page_width=800, content_left=96, content_right=720, zoom=1.0)
        )
        vertical.set_geom(
            VRulerGeom(page_top=0, page_height=800, content_top=96, content_bottom=720, zoom=1.0)
        )
        horizontal.show()
        vertical.show()
        qapp.processEvents()
        h_image = horizontal.grab().toImage()
        v_image = vertical.grab().toImage()
        assert h_image.pixelColor(120, 5) != h_image.pixelColor(119, 5)
        assert v_image.pixelColor(5, 120) != v_image.pixelColor(5, 119)
    finally:
        horizontal.close()
        vertical.close()
        reset_preference_store()


def test_ruler_widgets_expose_accessible_names(qapp: Any) -> None:
    horizontal = HRuler(RULER_THEME, interactive=True, on_commit=lambda *_: None)
    vertical = VRuler(RULER_THEME, interactive=True, on_commit=lambda *_: None)
    assert horizontal.accessibleName()
    assert vertical.accessibleName()
    assert horizontal.toolTip()
    assert vertical.toolTip()
