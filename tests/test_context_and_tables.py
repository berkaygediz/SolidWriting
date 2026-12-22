# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 1 regressions: lean context menus, Mini-Toolbar, table popup, Table Design/Layout."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import Qt

from solidwriting.editor.commands import insert_table
from solidwriting.editor.state import CellCoord, CellSelection
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.context_menu import MenuEntry
from solidwriting.ui.context_overlay_bars import OverlayActionToolbar
from solidwriting.ui.format_context_menu import context_menu_entries, open_format_context_menu
from solidwriting.ui.icons import ICONS
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.mini_toolbar import FloatingMiniToolbar
from solidwriting.ui.table_context_toolbar import TableContextToolbar

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _para(block_id: str, text: str) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def _top_labels(entries: list[MenuEntry]) -> list[str]:
    return [e.label for e in entries if e.kind in ("item", "submenu")]


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(doc: Document | None = None) -> Any:
        d = doc or Document(section=_SECTION, blocks=(_para("p0", "hello world"),))
        ed = mount_editor(d, view=ViewOptions(zoom=1.0))
        ed.build_ribbon()
        created.append(ed)
        return ed

    yield factory
    for ed in created:
        ed.destroy()
    assert not has_open_surface()


def test_phase1_lean_context_menus_stay_strictly_scoped(build: Any) -> None:
    """Prose, table, and shape right-click menus stay lean (<=12 top-level rows) and scoped."""
    shape = ShapeBlock(
        id="s0",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=60,
        align="left",
        fill="#ddeeff",
    )
    doc = Document(section=_SECTION, blocks=(_para("p0", "hello world"), shape))
    ed = build(doc)

    # 1. Plain prose: <= 10 top-level rows, no flat Bold/Italic/Insert Field dump.
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    prose = _top_labels(context_menu_entries(ed))
    assert len(prose) <= 10
    assert "Font\u2026" in prose and "Paragraph\u2026" in prose
    assert "Bold" not in prose
    assert "Insert Field\u2026" not in prose

    # 2. Selected shape: strictly clipboard + object actions (no prose formatting).
    ed.select_object("s0")
    obj_labels = _top_labels(context_menu_entries(ed))
    assert len(obj_labels) <= 8
    assert "Wrap Text" in obj_labels
    assert "Font\u2026" not in obj_labels
    assert "Styles\u2026" not in obj_labels
    ed.select_object(None)
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )

    # 3. Table cell: strictly clipboard + table actions (no prose formatting dump).
    ed.runtime.dispatch(insert_table(2, 2))
    tbl = next(b for b in ed.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    cell_p = tbl.rows[0].cells[0].blocks[0].id
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id=cell_p, offset=0),
            focus=DocPosition(block_id=cell_p, offset=0),
        )
    )
    tbl_labels = _top_labels(context_menu_entries(ed))
    assert len(tbl_labels) <= 11
    assert "Insert" in tbl_labels and "Table Properties\u2026" in tbl_labels
    assert "Font\u2026" not in tbl_labels
    assert "Bold" not in tbl_labels


def test_phase1_mini_toolbar_is_focus_safe_viewport_child_and_toggles_style(build: Any) -> None:
    """Right-clicking prose shows a focus-safe viewport child Mini-Toolbar that closes with menu.
    """
    ed = build()
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    handle = open_format_context_menu(ed, 140, 180)
    assert handle is not None
    mini = getattr(ed, "_mini_toolbar", None)
    assert isinstance(mini, FloatingMiniToolbar)
    assert mini.parentWidget() is ed.view.viewport()
    assert mini.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert not mini.isHidden()

    mini.buttons["italic"].click()
    assert ed.current_format().italic is True

    handle.close()
    assert mini.isHidden()


def test_phase1_table_popup_triggers_on_cell_selection_as_viewport_child(build: Any) -> None:
    """Selecting table cells immediately triggers the focus-safe viewport TableContextToolbar."""
    ed = build()
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    ed.runtime.dispatch(insert_table(2, 2))
    tbl = next(b for b in ed.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    cell_p = tbl.rows[0].cells[0].blocks[0].id
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id=cell_p, offset=0),
            focus=DocPosition(block_id=cell_p, offset=0),
        )
    )
    mgr = ed._context_toolbars
    assert mgr is not None

    # Multi-cell selection must schedule context toolbars and enable Merge Cells.
    ed._set_cell_selection(
        CellSelection(
            table_id=tbl.id,
            anchor=CellCoord(row=0, col=0),
            focus=CellCoord(row=0, col=1),
        )
    )
    assert mgr.refresh_pending is True
    mgr.refresh()
    assert isinstance(mgr.active, TableContextToolbar)
    assert mgr.active.bar.parentWidget() is ed.view.viewport()
    assert mgr.active.bar.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert mgr.active.buttons["merge_cells"].isEnabled() is True
    assert "split_cells" in mgr.active.buttons
    assert "repeat_header" in mgr.active.buttons
    assert "table_properties" in mgr.active.buttons

    # Single-cell caret still resolves the table overlay bar with Merge disabled.
    ed._set_cell_selection(None)
    mgr.refresh()
    assert isinstance(mgr.active, TableContextToolbar)
    assert mgr.active.buttons["merge_cells"].isEnabled() is False


def test_phase1_overlay_bars_replace_all_staged_placeholders(build: Any) -> None:
    """All 8 earlier staged bars are real OverlayActionToolbars and object bars resolve live."""
    shape = ShapeBlock(
        id="s0",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=60,
        align="left",
        fill="#ddeeff",
    )
    ed = build(Document(section=_SECTION, blocks=(_para("p0", "hello"), shape)))
    mgr = ed._context_toolbars
    assert mgr is not None
    by_id = {bar.id: bar for bar in mgr.toolbars}
    for bar_id in (
        "shape",
        "image",
        "equation",
        "review",
        "hyperlink",
        "note",
        "toc",
        "list",
        "insert-menu",
    ):
        bar = by_id[bar_id]
        assert isinstance(bar, OverlayActionToolbar), f"{bar_id} must be real OverlayActionToolbar"
        assert bar.bar.parentWidget() is ed.view.viewport()
        assert bar.bar.focusPolicy() == Qt.FocusPolicy.NoFocus

    # Selecting a real shape resolves a non-None anchor and activates the shape overlay bar!
    ed.select_object("s0")
    mgr.refresh()
    assert mgr.active is by_id["shape"]
    assert not by_id["shape"].bar.isHidden()


def test_phase1_table_design_and_layout_tabs_both_wire_live_commands(build: Any) -> None:
    """Caret in a table reveals both Table Design and Table Layout tabs with live commands."""
    ed = build()
    ctl = ed.ribbon_controller
    assert ctl is not None
    assert "table-design" in ctl.tabs()
    assert "table" in ctl.tabs()
    assert "splitCells" in ICONS

    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    ed.runtime.dispatch(insert_table(2, 2))
    tbl = next(b for b in ed.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    cell_p = tbl.rows[0].cells[0].blocks[0].id
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id=cell_p, offset=0),
            focus=DocPosition(block_id=cell_p, offset=0),
        )
    )
    ctl.sync_toolbar()
    assert not ctl.tabs_by_id["table-design"].button.isHidden()
    assert not ctl.tabs_by_id["table"].button.isHidden()

    # Toggle Header Row on Table Design updates TableBlock.cond_overrides.first_row.
    header_btn_id = next(
        iid for iid in ctl.items_by_id if iid.startswith("table-design.") and "header-row" in iid
    )
    ctl.items_by_id[header_btn_id].run()
    tbl_after = next(b for b in ed.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    assert tbl_after.cond_overrides is not None
    assert tbl_after.cond_overrides.first_row is True


def test_phase1_mini_toolbar_hides_after_gc_and_selection_clear(build: Any) -> None:
    """Mini-Toolbar must hide on menu close (even after GC) or selection clear."""
    import gc

    ed = build()
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    handle = open_format_context_menu(ed, 120, 120)
    assert handle is not None
    menu = handle.menu
    mini = getattr(ed, "_mini_toolbar", None)
    assert isinstance(mini, FloatingMiniToolbar)
    assert not mini.isHidden()

    # Drop the Python wrapper handle and force GC before hiding the menu
    del handle
    gc.collect()
    menu.hide()
    assert mini.isHidden(), "Mini-Toolbar must hide when context menu closes after handle GC"

    # Also hides when selection collapses/changes with no active popup menu
    mini.show()
    assert not mini.isHidden()
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    ed.schedule_context_toolbars()
    assert mini.isHidden(), "Mini-Toolbar must hide when selection is cleared"


def test_phase1_context_menu_submenu_does_not_trap_popup_grab(qapp: Any) -> None:
    """Opening a submenu keeps root hover free AND clicking a submenu item fires on_click."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    from solidwriting.ui.context_menu import (
        MenuItem,
        MenuSubmenu,
        show_context_menu,
    )

    clicked: list[str] = []
    entries = [
        MenuSubmenu(
            kind="submenu",
            label="Formatting",
            items=(
                MenuItem(
                    kind="item",
                    label="Bold",
                    on_click=lambda: clicked.append("bold"),
                ),
            ),
        ),
        MenuItem(kind="item", label="Copy", on_click=lambda: clicked.append("copy")),
    ]
    handle = show_context_menu(100, 100, entries)
    try:
        actions = handle.menu.actions()
        sub_row = actions[0].defaultWidget()  # type: ignore[attr-defined]
        copy_row = actions[1].defaultWidget()  # type: ignore[attr-defined]
        assert sub_row is not None and copy_row is not None
        QApplication.sendEvent(sub_row, QEvent(QEvent.Type.Enter))
        host = getattr(handle.menu, "_sw_host", None)
        assert host is not None and host.current is not None
        sub_menu = host.current
        assert sub_menu.windowType() == Qt.WindowType.ToolTip
        assert sub_menu.windowType() != Qt.WindowType.Popup

        # Clicking an item inside the ToolTip submenu through the grabbing root menu fires
        # on_click!
        bold_row = sub_menu.actions()[0].defaultWidget()  # type: ignore[attr-defined]
        assert bold_row is not None
        bold_global = bold_row.mapToGlobal(bold_row.rect().center())
        release_ev = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(0.0, 0.0),
            QPointF(bold_global),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(handle.menu, release_ev)
        assert clicked == ["bold"]

        # Re-open and verify moving to sibling root row cleanly closes the submenu
        handle2 = show_context_menu(100, 100, entries)
        try:
            a2 = handle2.menu.actions()
            QApplication.sendEvent(a2[0].defaultWidget(), QEvent(QEvent.Type.Enter))  # type: ignore[attr-defined]
            host2 = getattr(handle2.menu, "_sw_host", None)
            assert host2 is not None and host2.current is not None
            QApplication.sendEvent(a2[1].defaultWidget(), QEvent(QEvent.Type.Enter))  # type: ignore[attr-defined]
            assert host2.current is None
        finally:
            handle2.close()
    finally:
        handle.close()


def test_phase1_mini_toolbar_clicks_forward_past_menu_popup_grab(build: Any) -> None:
    """Clicks on Mini-Toolbar buttons work even while QMenu holds the popup grab."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    ed = build()
    ed.window.resize(1100, 720)
    ed.window.show()
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    anchor_g = ed.view.viewport().mapToGlobal(ed.view.viewport().rect().center())
    handle = open_format_context_menu(ed, anchor_g.x(), anchor_g.y())
    assert handle is not None
    try:
        mini = getattr(ed, "_mini_toolbar", None)
        assert isinstance(mini, FloatingMiniToolbar)
        bold_btn = mini._buttons["bold"]
        btn_global = bold_btn.mapToGlobal(bold_btn.rect().center())
        ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(0.0, 0.0),
            QPointF(btn_global),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert ed.current_format().bold is False
        QApplication.sendEvent(handle.menu, ev)
        assert ed.current_format().bold is True
    finally:
        handle.close()


def test_phase1_link_hover_card_maps_viewport_coords_to_global(qapp: Any) -> None:
    """LinkHoverCard (top-level ToolTip) must position via parent.mapToGlobal, not raw local xy."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget

    from solidwriting.ui.link_hover_card import LinkHoverCard

    host = QWidget()
    host.setGeometry(200, 180, 600, 400)
    host.show()
    card = LinkHoverCard(host, delay_ms=0)
    try:
        card.set_link("https://example.com", 100.0, 120.0)
        expected = host.mapToGlobal(QPoint(116, 142))
        assert card.pos() == expected
    finally:
        card.clear()
        host.close()
