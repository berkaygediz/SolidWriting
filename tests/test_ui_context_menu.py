# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.context_menu - the contextual right-click menu.

- the ``MenuEntry`` union + ``ContextMenuHandle`` - ``buildPanel`` - header / separator / item
rows and their classes - shortcut label, ``sw-disabled`` / ``sw-danger``, fire on mouse-UP
submenu opens on hover; a ROOT row hover closes it - ``place_at`` - flip horizontally, clamp
vertically
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFont, QKeyEvent, QMouseEvent, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QWidget

from solidwriting.ui.context_menu import (
    ContextMenuHandle,
    MenuEntry,
    MenuHeader,
    MenuItem,
    MenuSeparator,
    MenuSubmenu,
    build_context_menu,
    place_at,
    show_context_menu,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    '<rect width="16" height="16"/></svg>'
)


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


def _name_of(widget: QWidget) -> str:
    """The ``objectName`` a role lookup compares against."""
    return str(widget.objectName())


def _panel_rows(menu: QWidget) -> list[QWidget]:
    """The header / separator / item rows of one panel, in build order."""
    heads = {"sw-menu-header", "sw-menu-sep", "sw-menu-item"}
    return [w for w in menu.findChildren(QWidget) if _name_of(w).split(" ", 1)[0] in heads]


def _item_rows(menu: QWidget) -> list[QWidget]:
    return [w for w in _panel_rows(menu) if _name_of(w).split(" ", 1)[0] == "sw-menu-item"]


def _menus() -> list[QMenu]:
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu)]


def _mouse(event_type: QEvent.Type) -> QMouseEvent:
    origin = QPointF(0, 0)
    return QMouseEvent(
        event_type,
        origin,
        origin,
        origin,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _press(row: QWidget) -> None:
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseButtonPress))


def _release(row: QWidget) -> None:
    QApplication.sendEvent(row, _mouse(QEvent.Type.MouseButtonRelease))


def _enter(widget: QWidget) -> None:
    QApplication.sendEvent(widget, QEvent(QEvent.Type.Enter))


def _leave(widget: QWidget) -> None:
    QApplication.sendEvent(widget, QEvent(QEvent.Type.Leave))


def test_the_menu_wears_no_stylesheet_and_paints_its_colours_from_the_palettes() -> None:
    """The menu wears no stylesheet and paints its colours from the palettes."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    assert menu.styleSheet() == ""
    # `.sw-menu` (inactive): #fff fill, #2b2f33 text, 13px font.
    panel_pal = menu.palette()
    assert panel_pal.color(QPalette.ColorRole.Window).name() == "#f7f7f5"
    assert panel_pal.color(QPalette.ColorRole.WindowText).name() == "#18181b"
    assert menu.autoFillBackground() is True
    assert menu.font().pixelSize() == 13
    assert all(w.styleSheet() == "" for w in _panel_rows(menu))

    rows = _item_rows(menu)
    # `.sw-menu-item` (inactive): no fill of its own, #2b2f33 text.
    assert rows[0].autoFillBackground() is False
    assert rows[0].palette().color(QPalette.ColorRole.WindowText).name() == "#18181b"
    # `.sw-menu-item.sw-disabled` (inactive): #6f6e6d text in every color group.
    disabled_pal = rows[1].palette()

    def _disabled_hex(group: QPalette.ColorGroup) -> str:
        return disabled_pal.color(group, QPalette.ColorRole.WindowText).name()

    assert _disabled_hex(QPalette.ColorGroup.Active) == "#5e5e67"
    assert _disabled_hex(QPalette.ColorGroup.Disabled) == "#5e5e67"
    # `.sw-menu-ico` (inactive): #52525b glyph.
    ico = next(w for w in rows[0].findChildren(QLabel) if w.objectName() == "sw-menu-ico")
    assert ico.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
    # `.sw-menu-acc` (inactive): accent text at 12px.
    acc = next(w for w in rows[0].findChildren(QLabel) if w.objectName() == "sw-menu-acc")
    assert acc.palette().color(QPalette.ColorRole.WindowText).name() == "#1e3a8a"
    assert acc.font().pixelSize() == 12
    # `.sw-menu-arrow` (inactive): accent text.
    arrow = next(
        w for w in rows[3].findChildren(QLabel) if w.objectName() == "sw-menu-arrow"
    )
    assert arrow.palette().color(QPalette.ColorRole.WindowText).name() == "#1e3a8a"
    # `.sw-menu-sep` (inactive): the #d4d4d8 hairline is the line's own fill.
    sep = next(
        w for w in menu.findChildren(QWidget) if w.objectName() == "sw-menu-sep"
    )
    assert sep.palette().color(QPalette.ColorRole.Window).name() == "#d4d4d8"
    assert sep.autoFillBackground() is True
    # `.sw-menu-header` (inactive): #1e3a8a at 11px, upper case with 4% spacing.
    header = _panel_rows(menu)[0].findChild(QLabel)
    assert header.palette().color(QPalette.ColorRole.WindowText).name() == "#1e3a8a"
    assert header.font().pixelSize() == 11
    assert header.font().capitalization() == QFont.Capitalization.AllUppercase
    menu.close()


def test_hovering_a_row_fills_it_with_the_retired_hover_hex_and_restores_it() -> None:
    """``.sw-menu-item:hover`` (inactive): #e8eef9 on Enter, none on Leave."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    row = _item_rows(menu)[0]
    _enter(row)
    assert row.palette().color(QPalette.ColorRole.Window).name() == "#ecece8"
    assert row.autoFillBackground() is True
    _leave(row)
    assert row.autoFillBackground() is False
    assert hits == []  # hovering never runs an item
    menu.close()


def test_a_disabled_row_never_fills_on_hover() -> None:
    """``.sw-menu-item:hover:not(.sw-disabled)`` (inactive) - disabled rows skip it."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    row = _item_rows(menu)[1]  # Paste - ``sw-disabled``
    _enter(row)
    assert row.autoFillBackground() is False
    menu.close()


def test_a_danger_row_hovers_in_the_retired_danger_hexes() -> None:
    """``.sw-menu-item.sw-danger:hover`` (inactive): #fce8e6 fill, #c5221f text."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    row = _item_rows(menu)[2]  # Delete - ``sw-danger``
    _enter(row)
    row_pal = row.palette()
    assert row_pal.color(QPalette.ColorRole.Window).name() == "#fdecea"
    assert row_pal.color(QPalette.ColorRole.WindowText).name() == "#b23b34"
    _leave(row)
    assert row.autoFillBackground() is False
    menu.close()


def test_the_dark_theme_paints_only_the_panel_surface_dark() -> None:
    """The dark twin of ``.sw-menu``; the sheet names no other dark colour."""
    menu = build_context_menu(_entries([]), theme="dark")
    assert menu.styleSheet() == ""
    panel_pal = menu.palette()
    assert panel_pal.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert panel_pal.color(QPalette.ColorRole.WindowText).name() == "#dfe1e5"
    rows = _item_rows(menu)
    assert rows[0].palette().color(QPalette.ColorRole.WindowText).name() == "#dfe1e5"
    # Hover, disabled, icon, accent, separator and header colours are
    # theme-independent in the inactive sheet - they stay put.
    _enter(rows[0])
    assert rows[0].palette().color(QPalette.ColorRole.Window).name() == "#3b3f49"
    assert rows[1].palette().color(QPalette.ColorRole.WindowText).name() == "#b0b7c3"
    menu.close()


def test_place_at_flips_horizontally_and_clamps_vertically() -> None:
    """Flip on overflow with a minimum-6 clamp."""
    # - a panel that fits is placed exactly where it was asked for.
    assert place_at(10, 20, width=100, height=50, viewport_width=1000, viewport_height=800) == (
        10,
        20,
    )
    # - no ``avoid`` rect ⇒ park it against the right edge minus 6px.
    assert place_at(950, 20, width=100, height=50, viewport_width=1000, viewport_height=800) == (
        894,
        20,
    )
    # - a submenu flips to the left of its parent row's rect.
    assert place_at(
        950,
        20,
        width=100,
        height=50,
        viewport_width=1000,
        viewport_height=800,
        avoid_left=300,
    ) == (204, 20)
    # - overflow at the bottom ⇒ ``max(6, vh - h - 6)``.
    assert place_at(10, 760, width=100, height=50, viewport_width=1000, viewport_height=800) == (
        10,
        744,
    )
    # A panel taller than the viewport keeps its top at 6px (a minimum clamp).
    assert place_at(10, 760, width=100, height=1000, viewport_width=1000, viewport_height=800) == (
        10,
        6,
    )
    # - negative coordinates are clamped to the 6px inset.
    assert place_at(-40, -40, width=100, height=50, viewport_width=1000, viewport_height=800) == (
        6,
        6,
    )
    # A flip that would land off the left edge is clamped too.
    assert place_at(
        950,
        20,
        width=100,
        height=50,
        viewport_width=1000,
        viewport_height=800,
        avoid_left=50,
    ) == (6, 20)
    # Both overflows at once.
    assert place_at(
        950,
        760,
        width=100,
        height=50,
        viewport_width=1000,
        viewport_height=800,
        avoid_left=300,
    ) == (204, 744)


def _entries(hits: list[str]) -> list[MenuEntry]:
    """one of every ``MenuEntry`` kind the renderer supports."""
    return [
        MenuHeader(kind="header", label="Clipboard"),
        MenuSeparator(kind="sep"),
        MenuItem(
            kind="item", label="Copy", shortcut="Ctrl+C", on_click=lambda: hits.append("copy")
        ),
        MenuItem(kind="item", label="Paste", disabled=True, on_click=lambda: hits.append("paste")),
        MenuItem(kind="item", label="Delete", danger=True, on_click=lambda: hits.append("delete")),
        MenuSubmenu(
            kind="submenu",
            label="Styles",
            items=(
                MenuItem(kind="item", label="Bold", on_click=lambda: hits.append("bold")),
            ),
        ),
    ]


def test_the_panel_builds_the_expected_row_kinds_with_their_object_names() -> None:
    """Header, separator, item rows and their object names."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    assert _name_of(menu) == "sw-menu"  
    assert menu.minimumWidth() == 200  # reference minimum width 200px
    assert menu.maximumWidth() == 320  # reference maximum width 320px

    assert [_name_of(w) for w in _panel_rows(menu)] == [
        "sw-menu-header",  
        "sw-menu-sep",  
        "sw-menu-item",  # Copy
        "sw-menu-item",  # - ``entry.disabled`` (not enabled; widget state conveys it)
        "sw-menu-item",  # - ``entry.danger`` (``sw_danger`` property conveys it)
        "sw-menu-item",  # the submenu row
    ]
    rows = _item_rows(menu)
    assert len(rows) == 4

    header = _panel_rows(menu)[0]
    assert header.findChild(QLabel).text() == "Clipboard"

    # the shortcut is a displayed label, never a QAction shortcut.
    copy_labels = {w.objectName(): w.text() for w in rows[0].findChildren(QLabel)}
    assert copy_labels["sw-menu-acc"] == "Ctrl+C"
    assert copy_labels["sw-menu-lbl"] == "Copy"
    assert rows[0].property("sw_icon") is None  # - no icon given

    # - the submenu row carries the ``›`` arrow instead of an accelerator.
    sub_labels = {w.objectName(): w.text() for w in rows[3].findChildren(QLabel)}
    assert sub_labels["sw-menu-arrow"] == "›"
    assert "sw-menu-acc" not in sub_labels

    # the disabled row is inert to the mouse.
    assert rows[1].isEnabled() is False
    assert rows[2].isEnabled() is True  # danger stays enabled
    assert rows[2].property("sw_danger") is True  # danger is a data property, not a class
    menu.close()


def test_an_icon_string_is_rasterised_and_kept_on_the_row() -> None:
    """An icon string is rasterised and kept on the row."""
    menu = build_context_menu(
        [MenuItem(kind="item", label="Bold", icon=_SVG, on_click=lambda: None)]
    )
    row = _item_rows(menu)[0]
    assert row.property("sw_icon") == _SVG  # the source string is preserved
    icon_label = next(w for w in row.findChildren(QLabel) if _name_of(w) == "sw-menu-ico")
    pixmap = icon_label.pixmap()
    assert pixmap is not None and not pixmap.isNull()  # 16×16 rasterisation

    # An unparseable glyph simply renders nothing (no pixmap, source still kept).
    broken = build_context_menu(
        [MenuItem(kind="item", label="Bold", icon="not-svg", on_click=lambda: None)]
    )
    broken_row = _item_rows(broken)[0]
    assert broken_row.property("sw_icon") == "not-svg"
    broken_icon = next(
        w for w in broken_row.findChildren(QLabel) if _name_of(w) == "sw-menu-ico"
    )
    broken_pixmap = broken_icon.pixmap()
    assert broken_pixmap is None or broken_pixmap.isNull()  # nothing was rasterised
    menu.close()
    broken.close()


def test_a_release_runs_a_row_once_and_a_disabled_row_never_runs() -> None:
    """Items fire on ``mouseup``; disabled rows have no listener."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    rows = _item_rows(menu)

    _release(rows[0])  # Copy
    _release(rows[0])  
    assert hits == ["copy", "copy"]  # fires exactly once per release

    _release(rows[1])  # Paste - ``entry.disabled`` ⇒ no listener at all
    assert hits == ["copy", "copy"]

    _release(rows[2])  # Delete - ``sw-danger`` is styling only, it still runs
    assert hits == ["copy", "copy", "delete"]
    menu.close()


def test_a_press_never_runs_the_row_and_no_row_takes_focus() -> None:
    """Press suppressed, items fire on mouse-up."""
    hits: list[str] = []
    menu = build_context_menu(
        [MenuItem(kind="item", label="Copy", on_click=lambda: hits.append("copy"))]
    )
    row = _item_rows(menu)[0]
    assert row.focusPolicy() == Qt.FocusPolicy.NoFocus  # rows never focus

    before = QApplication.focusWidget()
    _press(row)
    assert hits == []  
    _release(row)
    assert hits == ["copy"]  # exactly one activation
    assert QApplication.focusWidget() is before  # no focus steal behind the editor
    menu.close()


def test_enter_opens_a_submenu_and_a_root_hover_closes_it() -> None:
    """(open) + (root rows close it, submenu rows must not)."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    rows = _item_rows(menu)

    # Held by reference, not by ``id()``: ``_menus`` walks topLevelWidgets, so
    # panels an earlier test merely hid are still in the list. Under the full
    # suite one of those can be collected, its ``id`` recycled, and the fresh
    # submenu then compared against a dead number. Identity cannot drift.
    before = _menus()
    _enter(rows[3])  # the submenu row - ``mouseenter``
    created = [w for w in _menus() if all(w is not b for b in before)]
    assert len(created) == 1
    sub = created[0]
    assert sub.isVisible()  # - appended (shown) immediately
    assert [_name_of(w) for w in _item_rows(sub)] == ["sw-menu-item"]
    assert [w.text() for w in sub.findChildren(QLabel) if _name_of(w) == "sw-menu-lbl"] == [
        "Bold"
    ]  # - the submenu panel is built from ``entry.items``

    # - a ROOT row that is not a submenu closes the open submenu on hover…
    _enter(rows[0])
    assert sub.isVisible() is False
    # …and re-hovering a submenu row opens a fresh panel, never the closed one.
    before = _menus()
    _enter(rows[3])
    reopened = [w for w in _menus() if all(w is not b for b in before)]
    assert len(reopened) == 1
    assert reopened[0] is not sub
    assert reopened[0].isVisible()
    assert sub.isVisible() is False  # - one ``submenuEl`` slot at a time
    reopened[0].hide()
    menu.close()
    assert hits == []  # hovering never runs an item


def test_a_mouse_move_and_a_press_also_open_the_submenu_panel() -> None:
    """Windows: the panel can OPEN with the cursor already inside the submenu
    row, so the Enter crossing never fires until the pointer leaves and comes
    back - a Move inside the row (mouse tracking) and a press must open it too,
    never click-only."""
    hits: list[str] = []
    menu = build_context_menu(_entries(hits))
    rows = _item_rows(menu)
    submenu_row = rows[3]

    before = _menus()
    # A REAL QMouseEvent: QWidget::event downcasts MouseMove to QMouseEvent, so
    # a bare QEvent with that type is an access violation waiting to happen.
    # No processEvents between the send and the asserts - the filter runs
    # SYNCHRONOUSLY inside sendEvent (same as _enter), and processing the full
    # suite's queued events right after a popup can hide the fresh panel.
    QApplication.sendEvent(
        submenu_row,
        QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(5, 5),
            QPointF(5, 5),
            QPointF(45, 45),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    moved = [w for w in _menus() if all(w is not b for b in before)]
    assert len(moved) == 1, "a hover move opened no panel"
    assert moved[0].isVisible()

    moved[0].hide()
    before = _menus()
    _press(submenu_row)
    pressed = [w for w in _menus() if all(w is not b for b in before)]
    assert len(pressed) == 1, "a press opened no panel"
    assert pressed[0].isVisible()
    _release(submenu_row)
    assert hits == []  # a press on a submenu row never runs an item
    pressed[0].hide()
    menu.close()


def test_show_context_menu_never_registers_a_surface_and_caps_its_height() -> None:
    """Show context menu never registers a surface and caps its height."""
    hits: list[str] = []
    handle = show_context_menu(100, 100, _entries(hits))
    assert has_open_surface() is False  # the menu is not a managed surface
    assert handle.menu.isVisible()
    assert (handle.menu.pos().x(), handle.menu.pos().y()) == (100, 100)  # ``place_at``

    geometry = QApplication.primaryScreen().availableGeometry()
    assert handle.menu.maximumHeight() == geometry.height() - 12  # ``vh - 12``
    handle.close()
    assert handle.menu.isVisible() is False
    assert hits == []


def test_escape_closes_the_popup() -> None:
    """Escape dismisses."""
    handle = show_context_menu(40, 40, [MenuItem(kind="item", label="Copy", on_click=lambda: None)])
    assert handle.menu.isVisible()
    QApplication.sendEvent(
        handle.menu,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
    )
    assert handle.menu.isVisible() is False


def test_closing_the_root_hides_an_open_submenu() -> None:
    """``close`` removes the submenu before the root panel."""
    handle = show_context_menu(120, 120, _entries([]))
    rows = _item_rows(handle.menu)

    # Held by reference, not by ``id()`` - see the note in the test above.
    before = _menus()
    _enter(rows[3])
    created = [w for w in _menus() if all(w is not b for b in before)]
    assert len(created) == 1
    sub = created[0]
    assert sub.isVisible()

    handle.close()  
    assert handle.menu.isVisible() is False
    assert sub.isVisible() is False  # the submenu is removed first
    assert has_open_surface() is False


def test_the_handle_is_frozen() -> None:
    """``{close}`` plus the built menu."""
    handle = show_context_menu(60, 60, [MenuItem(kind="item", label="Copy", on_click=lambda: None)])
    assert dataclasses.is_dataclass(ContextMenuHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.menu = handle.menu  # type: ignore[misc]
    assert isinstance(handle.menu, QMenu)
    handle.close()
