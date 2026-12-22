# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Overlapping ruler markers remain independently draggable."""

from typing import Any

from test_main_window_shell import RULER_THEME, move, press, release

from solidwriting.ui.main_window import HRuler, HRulerGeom


def test_ruler_overlapping_markers_choose_by_vertical_position(qapp: Any) -> None:
    commits: list[tuple[str, float]] = []
    ruler = HRuler(RULER_THEME, interactive=True, on_commit=lambda k, v: commits.append((k, v)))
    ruler.resize(816, ruler.height())
    ruler.set_geom(
        HRulerGeom(
            page_left=0,
            page_width=816,
            content_left=96,
            content_right=720,
            zoom=1.0,
            para_id="p0",
            indent_left=0.0,
            indent_first=0.0,
            markers_visible=True,
        )
    )
    ruler.show()
    qapp.processEvents()
    press(ruler, 96, 2)
    assert ruler.dragging == "first"
    move(ruler, 116, 2)
    release(ruler, 116, 2)
    assert commits == [("first", 20.0)]

    press(ruler, 96, 20)
    assert ruler.dragging == "left"
    move(ruler, 111, 20)
    release(ruler, 111, 20)
    assert commits[-1] == ("left", 15.0)
    ruler.close()
