# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: the ribbon's geometry must not track the window width.

The layout pins each group to its content width
(``QSizePolicy.Maximum`` in ``RibbonController._begin_group``) and gives
the panel and the tab strip a trailing filler (``_append_before_fill`` and
``RibbonHost.__init__``), so at any window width that fits the ribbon's own
hint the geometry is bit-identical."""
from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QAbstractButton

from solidwriting.ui.main_window import PANE_WIDTHS

# Both widths are above every panel's hint (the widest is Home, ~1480px), so
# the pair compares PACKED layouts - no panel may squeeze below its content.
_NARROW_MARGIN_PX = 40
_WIDE_MARGIN_PX = 240


def _snapshot(
    editor: Any, tabs: list[str], qapp: Any
) -> dict[str, dict[str, tuple[int, int]]]:
    """Geometry of the tab strip, every group and every button inside one."""
    ctl = editor.ribbon_controller
    assert ctl is not None, "the ribbon controller must exist on a ribbon build"
    out: dict[str, dict[str, tuple[int, int]]] = {}
    editor.ribbon.show_tab("home")
    qapp.processEvents()
    strip: dict[str, tuple[int, int]] = {}
    row = editor.ribbon.tab_scroll_layout()
    for i in range(row.count()):
        item = row.itemAt(i)
        widget = item.widget()
        if widget is not None and not widget.isHidden():
            strip[f"tab:{i}"] = (widget.x(), widget.width())
    out["tab-strip"] = strip
    for tab_id in tabs:
        editor.ribbon.show_tab(tab_id)
        qapp.processEvents()
        snap: dict[str, tuple[int, int]] = {}
        for gid, node in ctl.groups_by_id.items():
            if node.tab_id != tab_id:
                continue
            el = node.group_el
            snap[f"group:{gid}"] = (el.x(), el.width())
            for index, button in enumerate(el.findChildren(QAbstractButton)):
                origin = button.mapTo(el, QPoint(0, 0))
                snap[f"button:{gid}:{index}"] = (origin.x(), button.width())
        out[tab_id] = snap
    return out


def test_ribbon_geometry_does_not_track_the_window_width(
    build: Any, qapp: Any
) -> None:
    """Groups, their buttons and the tab strip sit at identical coordinates
    at two window widths that both fit the ribbon."""
    editor = build()
    editor.window.show()
    qapp.processEvents()
    tabs = list(editor.ribbon.tabs())
    widest = max(editor.ribbon.panel(tab).sizeHint().width() for tab in tabs)

    # overlays the drawer on the page instead. The comparison widths must
    # therefore clear the ribbon hint AND that dock, or "narrow" squeezes the
    # groups (which would be a different bug from the one this pins).
    narrow = widest + _NARROW_MARGIN_PX + PANE_WIDTHS["outline"][0]
    wide = max(1920, narrow + _WIDE_MARGIN_PX)

    editor.window.resize(wide, 900)
    qapp.processEvents()
    at_wide = _snapshot(editor, tabs, qapp)
    editor.window.resize(narrow, 900)
    qapp.processEvents()
    at_narrow = _snapshot(editor, tabs, qapp)

    diffs: dict[str, tuple[Any, Any]] = {}
    for key, value in at_wide["tab-strip"].items():
        if at_narrow["tab-strip"].get(key) != value:
            diffs[f"tab-strip:{key}"] = (value, at_narrow["tab-strip"].get(key))
    for tab_id in tabs:
        for key, value in at_wide[tab_id].items():
            if at_narrow[tab_id].get(key) != value:
                diffs[f"{tab_id}:{key}"] = (value, at_narrow[tab_id].get(key))
    assert not diffs, (
        f"ribbon geometry moved between {wide}px and {narrow}px: {diffs}"
    )


def test_the_window_minimum_track_stays_within_a_1920px_screen(
    build: Any, qapp: Any
) -> None:
    """A 1920px screen must hold the window.

    The scroll-host test already isolates the ribbon inside the bodies QScrollArea
    (``test_ribbon_bodies_scroll_host``); this pins the user-visible
    consequence at the window level: neither the explicit minimum nor the
    layout's ``minimumSizeHint`` may reach the screen width, or
    ``showMaximized`` hits ``QWindowsWindow::setGeometry … mintrack``.
    """
    editor = build()
    win = editor.window
    win.show()
    qapp.processEvents()
    win.minimumSizeHint()  # computed with the layout active
    assert win.minimumWidth() <= 1920, "the window's own minimum exceeds the screen"
    hint = win.minimumSizeHint().width()
    assert hint <= 1920, f"minimumSizeHint {hint}px reaches the 1920px screen"
