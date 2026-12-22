# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: the ribbon bodies live in a QScrollArea host.

Pre-fix the ribbon's ``rib-bodies`` row was a plain widget in the main
window's layout, so its combined group-hint minimum (~1386px) propagated into
the window's minimum track width: at 150% DPI the frame minimum (2095px) beat
the 1920px screen and ``showMaximized``/``resize`` emitted
``QWindowsWindow::setGeometry: Unable to set geometry … mintrack=…``.

A QScrollArea's own minimum is frame + scrollbar, so the window may now be
narrower than the ribbon (the horizontal bar takes over) - which is also what
a flex row does, where it contributes no min-track size to the window."""
from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea


def test_the_ribbon_bodies_live_in_a_scroll_area_so_the_window_can_be_narrower(
    build: Any,
) -> None:
    """The window's minimum must be STRICTLY smaller than the ribbon content's
    own minimum - pre-fix the two were equal (the propagation bug)."""
    editor = build()
    host = editor.ribbon
    every_scroll = host.findChildren(QScrollArea)
    scrolls = [w for w in every_scroll if w.widget() is host._bodies]
    assert len(scrolls) == 1, f"expected one bodies scroll host, got {scrolls}"
    assert len(every_scroll) == 4, f"unexpected scroll areas: {every_scroll}"
    scroll = scrolls[0]
    assert scroll.widget() is host._bodies
    assert scroll.widgetResizable() is True
    assert scroll.frameShape() == QFrame.Shape.NoFrame
    assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

    bodies_min = host._bodies.minimumSizeHint().width()
    assert bodies_min > 0
    win = editor.window
    win.show()
    win.minimumSizeHint()  # computed with the layout active
    win_min = win.minimumSizeHint().width()
    assert win_min < bodies_min, (
        f"window minimum {win_min} must stay below the ribbon content's "
        f"{bodies_min} — the min-track propagates again"
    )


def test_collapse_and_minimal_chrome_hide_the_scroll_host_itself(build: Any) -> None:
    """``set_collapsed``/``set_chrome_minimal`` toggle the HOST visibility
    (the content widget stays parented inside the scroll area)."""
    editor = build()
    host = editor.ribbon
    scroll = host._bodies_scroll
    bodies = host._bodies

    assert not scroll.isHidden()
    host.set_collapsed(True)
    assert host.collapsed is True
    assert scroll.isHidden()
    assert not bodies.isHidden()  # only the host hides
    host.set_collapsed(False)
    assert not scroll.isHidden()

    host.set_chrome_minimal(True)
    assert scroll.isHidden()
    assert host._tabs_bar.isHidden()
    host.set_chrome_minimal(False)
    assert not scroll.isHidden()
    assert not host._tabs_bar.isHidden()
