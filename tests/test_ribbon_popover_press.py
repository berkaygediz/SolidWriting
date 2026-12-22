# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Insert tab's press and hover feedback.

Three seams, each one a behaviour that needs pinning:

Harness: session ``qapp`` (tests/conftest.py), the shared ``build`` fixture,
``QEnterEvent`` for the hover (the ``test_ui_organize_pages`` idiom), no event
loop, no dialogs. ``_open_grid`` flushes the queue first - a predecessor that
closes surfaces with ``deleteLater()`` pending would otherwise have those
deletions (and the popup close they cause) land mid-assertion, see
:func:`_flush_predecessor_events`."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import new_top_levels, press_caret, sweep_top_levels
from PySide6.QtCore import QPointF
from PySide6.QtGui import QEnterEvent, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

#: The 8x10 grid's cell count (: TABLE_GRID_ROWS x TABLE_GRID_COLS).
GRID_CELLS = 80


def _flush_predecessor_events(qapp: Any) -> None:
    """Run whatever an EARLIER test left queued - before this one opens a popup.

    ``test_no_enabled_ribbon_button_is_a_dead_end`` (the every-enabled-button sweep) closes
    every surface it opened with ``deleteLater()`` still pending, and nothing drains the queue
    until someone calls ``processEvents()``. Here that lands in the middle of the grid-hover
    assertions: Qt destroys a top-level window while our ``Qt::Popup`` is up, which closes the
    popup (reproduced standalone: ``file.settings.settings`` → close it → open one dropdown →
    open another → ``processEvents()`` kills the second), and ``close_pop`` then
    """
    for _ in range(10):
        qapp.processEvents()


def _open_grid(editor: Any, qapp: Any) -> tuple[Any, Any, set[Any]]:
    """Insert ▸ ``Insert table`` → the visible 8x10 grid popover.

    Returns ``(controller, popover, baseline)`` - the baseline is what
    :func:`e2e_helpers.new_top_levels` diffs against. The event queue is
    drained first, see :func:`_flush_predecessor_events`.
    """
    _flush_predecessor_events(qapp)
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    press_caret(editor)
    baseline = set(QApplication.topLevelWidgets())
    editor.ribbon.button("insert").click()
    assert editor.ribbon.active_tab == "insert"
    controller.items_by_id["insert.tables.insert-table"].widget.click()
    opened = [w for w in new_top_levels(baseline) if type(w).__name__ == "_Popover"]
    assert len(opened) == 1 and opened[0].isVisible(), [type(w).__name__ for w in opened]
    return controller, opened[0], baseline


def _no_leftovers(baseline: set[Any]) -> None:
    """The popover is closed and no top level it opened is still visible."""
    assert not [w for w in new_top_levels(baseline) if w.isVisible()]
    sweep_top_levels(baseline)


def test_open_popover_marks_its_anchor_active(build: Any, qapp: Any) -> None:
    """Open popover marks its anchor active."""
    controller, pop, baseline = _open_grid(build(), qapp)
    anchor = controller.items_by_id["insert.tables.insert-table"].widget
    assert anchor.property("active") is True

    controller.close_pop()
    assert anchor.property("active") is not True
    assert not pop.isVisible()
    _no_leftovers(baseline)


def test_table_grid_cells_get_the_cell_class(build: Any, qapp: Any) -> None:
    """Table grid cells get the cell class."""
    controller, pop, baseline = _open_grid(build(), qapp)

    cells = pop.findChildren(QPushButton)
    assert len(cells) == GRID_CELLS, f"the grid has {len(cells)} cells, not 8x10"
    assert all(cell.objectName() == "cell" for cell in cells)

    labels = [w for w in pop.findChildren(QLabel) if w.objectName() == "sw-grid-label"]
    assert len(labels) == 1, [type(w).__name__ for w in pop.findChildren(QLabel)]

    controller.close_pop()
    _no_leftovers(baseline)


def test_grid_cell_hover_fills_the_cell(build: Any, qapp: Any) -> None:
    """Grid cell hover fills the cell."""
    controller, pop, baseline = _open_grid(build(), qapp)
    cells = pop.findChildren(QPushButton)
    assert len(cells) == GRID_CELLS

    target = cells[1 * 10 + 2]  # row 2, column 3
    target.enterEvent(QEnterEvent(QPointF(0, 0), QPointF(0, 0), QPointF(0, 0)))
    for _ in range(5):
        qapp.processEvents()

    for index, cell in enumerate(cells):
        row, col = divmod(index, 10)
        assert (cell.property("on") is True) == (row <= 1 and col <= 2), index

    labels = [w for w in pop.findChildren(QLabel) if w.objectName() == "sw-grid-label"]
    assert labels and labels[0].text() == "3 \u00d7 2 table"

    def fill(widget: QPushButton) -> str:
        image = widget.grab().toImage()
        return image.pixelColor(image.width() // 2, image.height() // 2).name()

    assert fill(target) == "#e8f0fe"  # ``.sw-grid .cell.on { background: #cfe3fb }``
    assert fill(cells[7 * 10 + 9]) == "#ffffff"  # ``.sw-grid .cell { background: #fff }``

    controller.close_pop()
    _no_leftovers(baseline)


def test_the_grid_popover_themes_from_the_palette_not_a_sheet(
    build: Any, qapp: Any
) -> None:
    for theme, ground in (("light", "#f7f7f5"), ("dark", "#1e1f22")):
        controller, pop, baseline = _open_grid(build(theme_name=theme), qapp)
        anchor = controller.items_by_id["insert.tables.insert-table"].widget

        assert pop.styleSheet() == "", f"{theme} panel must wear no sheet"
        assert pop.autoFillBackground() is True, theme
        assert pop.palette().color(QPalette.ColorRole.Window).name() == ground, theme
        assert anchor.styleSheet() == "", f"{theme} anchor must wear no sheet"
        assert anchor.property("active") is True

        controller.close_pop()
        _no_leftovers(baseline)
