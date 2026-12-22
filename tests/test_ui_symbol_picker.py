# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.symbol_picker - the floating symbol panel.

- ``FONTS`` / ``FIRST_CP`` / ``LAST_CP`` / ``RECENT_KEY`` / ``RECENT_MAX``
- the panel colours live on as palette roles, pinned below on the widgets
  that paint them
- ``read_recent`` / ``write_recent`` / ``glyph_of``
- the panel scaffold: head, font row, recent wrap, glyph grid
- picking a glyph and rebuilding the recent and grid rows
- lifecycle: × close, Escape, ``FloatingDialog``"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFont, QKeyEvent, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea, QWidget

from solidwriting.ui.preference_store import (
    preference_store,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface
from solidwriting.ui.symbol_picker import (
    CATEGORIES,
    FIRST_CP,
    FONTS,
    LAST_CP,
    RECENT_KEY,
    RECENT_MAX,
    RecentSymbol,
    SymbolPickerHandle,
    SymbolPickerOptions,
    glyph_of,
    read_recent,
    show_symbol_picker,
    symbol_entries,
    write_recent,
)

_BUNDLED_FONTS = {"STIX Two Math", "Arimo", "Carlito", "Tinos", "Cousine", "Gelasio"}

# --- storage doubles + fixtures ---------------------------------------------


class _MapStorage:
    """Minimal in-memory preference store."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get_item(self, key: str) -> str | None:
        return self.store.get(key)

    def set_item(self, key: str, value: str) -> None:
        self.store[key] = value


class _DeniedStorage:

    def get_item(self, key: str) -> str | None:
        raise RuntimeError("blocked")

    def set_item(self, key: str, value: str) -> None:
        raise RuntimeError("blocked")


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_state() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack + fresh storage."""
    _drain()
    set_preference_store(_MapStorage())
    yield
    _drain()
    reset_preference_store()


def _open(
    picks: list[tuple[str, str]] | None = None,
    closes: list[str] | None = None,
) -> SymbolPickerHandle:
    """Open the panel with ``show_symbol_picker`` and a pick callback."""
    pick_list = picks if picks is not None else []

    def _record(font: str, char: str) -> None:
        pick_list.append((font, char))

    if closes is None:
        return show_symbol_picker(SymbolPickerOptions(on_pick=_record))
    return show_symbol_picker(
        SymbolPickerOptions(on_pick=_record, on_close=lambda: closes.append("closed"))
    )


# --- constants and styling ---------------------------------------------------------


# --- the native palette (the old colours, role by role) -----------------------


def _hex(palette: QPalette, role: QPalette.ColorRole) -> str:
    """One role's hex in the Active group (what a live widget paints with)."""
    return palette.color(QPalette.ColorGroup.Active, role).name()


def test_the_panel_wears_no_stylesheet_and_paints_from_the_theme_palette() -> None:
    """The panel wears no stylesheet and paints from the theme palette.
    palette roles on the widgets that would wear the rules."""
    handle = _open()
    assert handle.dialog.styleSheet() == ""  # no ``sw-symbol-picker`` entry at all
    assert handle.dialog.font().pixelSize() == 13  # reference ``font:13px``

    # NATIVE TITLE BAR: the old head/title/× chrome is inactive - no
    # head ground, no title ink, no × ink to paint; the window name + close
    # control belong to the OS title bar now.
    assert handle.shell.head is None
    assert handle.shell.title_el is None
    assert handle.shell.close_btn is None
    assert handle.dialog.windowTitle() == "Insert symbol"

    labels = {lab.text(): lab for lab in handle.dialog.findChildren(QLabel)}
    row_label = labels["Category"]
    assert _hex(row_label.palette(), QPalette.ColorRole.WindowText) == "#52525b"
    assert row_label.font().pixelSize() == 11  # reference ``font-size:11px``
    assert row_label.font().weight() == QFont.Weight.DemiBold  # ``font-weight:600``
    for name in ("Recently used", "Symbols"):  # reference ``.sw-symp-label``
        assert _hex(labels[name].palette(), QPalette.ColorRole.WindowText) == "#52525b"
        assert labels[name].font().pixelSize() == 11

    assert _hex(handle.font_sel.palette(), QPalette.ColorRole.Base) == "#ffffff"  
    assert _hex(handle.font_sel.palette(), QPalette.ColorRole.Text) == "#18181b"
    assert handle.font_sel.font().pixelSize() == 13  # reference ``font:13px``
    handle.close()


def test_the_glyph_cells_carry_the_retired_cell_hexes_as_palette_roles() -> None:
    """The glyph cells carry the inactive cell hexes as palette roles."""
    handle = _open()
    cell = handle.grid_buttons()[0]
    assert cell.autoFillBackground() is True  # the inactive ``background:#fff``
    assert _hex(cell.palette(), QPalette.ColorRole.Window) == "#ffffff"
    assert _hex(cell.palette(), QPalette.ColorRole.Button) == "#ffffff"
    assert _hex(cell.palette(), QPalette.ColorRole.WindowText) == "#18181b"
    assert _hex(cell.palette(), QPalette.ColorRole.ButtonText) == "#18181b"
    assert _hex(cell.palette(), QPalette.ColorRole.Light) == "#6e6e78"  # ``border``
    assert _hex(cell.palette(), QPalette.ColorRole.Dark) == "#6e6e78"
    assert cell.font().pixelSize() == 18  # reference ``font-size:18px``

    handle.grid_buttons()[0].click()  # ``pick`` seeds the recent row
    recent = handle.recent_buttons()[0]
    assert _hex(recent.palette(), QPalette.ColorRole.Window) == "#f1f1ee"  # styling
    assert recent.font().pixelSize() == 18  # reference ``font-size:18px``
    handle.close()


def test_hovering_a_glyph_cell_swaps_in_the_retired_hover_hexes() -> None:
    """Hovering a glyph cell swaps in the inactive hover hexes."""
    handle = _open()
    cell = handle.grid_buttons()[0]
    rest = cell.palette()
    cell.grab()  # the cell is on screen, so Enter/Leave are meaningful
    assert QApplication.sendEvent(cell, QEvent(QEvent.Type.Enter))
    assert _hex(cell.palette(), QPalette.ColorRole.Window) == "#ecece8"  # ``background``
    assert _hex(cell.palette(), QPalette.ColorRole.Button) == "#ecece8"
    assert _hex(cell.palette(), QPalette.ColorRole.Light) == "#6e6e78"  # ``border-color``
    assert _hex(cell.palette(), QPalette.ColorRole.Dark) == "#6e6e78"
    assert QApplication.sendEvent(cell, QEvent(QEvent.Type.Leave))
    assert cell.palette() == rest  # Leave restores the rest palette
    handle.close()


def test_the_font_list_matches_the_expected_constant() -> None:
    """``CATEGORIES`` (``FONTS`` alias), offered verbatim in the dropdown."""
    handle = _open()
    assert handle.font_sel.count() == len(FONTS) == len(CATEGORIES)
    assert [handle.font_sel.itemText(i) for i in range(handle.font_sel.count())] == list(
        CATEGORIES
    )
    assert handle.font_sel.currentData() == "Arrows"  # - the first category
    handle.close()


def test_the_code_point_constants_match_the_expected_source() -> None:
    """``FIRST_CP``/``LAST_CP``/``RECENT_MAX``."""
    assert FIRST_CP == 0xF020
    assert LAST_CP == 0xF0FF
    assert RECENT_MAX == 16
    assert RECENT_KEY == "sw-symbol-recent"  


# --- renderGrid ---------------------------------------------------


def test_the_grid_renders_the_whole_private_use_range_in_eight_columns() -> None:
    """Each category offers its available Unicode entries, 8 per row."""
    handle = _open()
    for category in CATEGORIES:
        handle.font_sel.setCurrentIndex(handle.font_sel.findData(category))
        entries = symbol_entries(category)
        buttons = handle.grid_buttons()
        assert entries and len(buttons) == len(entries)
        assert [b.text() for b in buttons] == [entry.glyph for entry in entries]
        assert not any(0xE000 <= ord(b.text()) <= 0xF8FF for b in buttons)
        lay = buttons[0].parentWidget().layout()
        assert lay is not None and lay.count() == len(entries)
        assert lay.getItemPosition(0) == (0, 0, 1, 1)  # reference ``repeat(8,1fr)``
        if len(entries) > 8:
            assert lay.getItemPosition(7) == (0, 7, 1, 1)
            assert lay.getItemPosition(8) == (1, 0, 1, 1)
        last = len(entries) - 1
        assert lay.getItemPosition(last) == (last // 8, last % 8, 1, 1)
    handle.close()


def test_every_grid_button_titles_the_font_and_upper_case_hex() -> None:
    """Human label + UPPER-CASE code point in every tooltip."""
    handle = _open()
    titles = {b.toolTip() for b in handle.grid_buttons()}
    entries = symbol_entries("Arrows")
    assert titles == {entry.tooltip for entry in entries}
    assert all(" (U+" in title and title.endswith(")") for title in titles)
    handle.close()


def test_every_grid_button_carries_the_selected_font_family() -> None:
    """Every grid button carries its bundled Unicode font family."""
    handle = _open()
    for b in handle.grid_buttons()[::9]:
        families = b.font().families()
        assert families[0] in _BUNDLED_FONTS
        assert families[1] == "sans-serif"
    handle.close()


def test_changing_the_font_rebuilds_the_grid_with_that_family() -> None:
    """``change`` → ``renderGrid`` (fresh titles too)."""
    handle = _open()
    handle.font_sel.setCurrentIndex(handle.font_sel.findData("Shapes"))
    buttons = handle.grid_buttons()
    entries = symbol_entries("Shapes")
    assert len(buttons) == len(entries)  # rebuilt, not re-tagged
    assert all(b.font().families()[0] in _BUNDLED_FONTS for b in buttons[::11])
    assert [b.toolTip() for b in buttons] == [entry.tooltip for entry in entries]
    assert [b.text() for b in buttons] == [entry.glyph for entry in entries]
    handle.close()


def test_the_grid_is_a_scroll_area_capped_at_the_max_height() -> None:
    """The grid is a scroll area capped at the style max height."""
    handle = _open()
    assert isinstance(handle.grid, QScrollArea)
    assert handle.grid.objectName() == "sw-symp-grid"
    # Qt's box model adds the rule's own ``padding:2px``: 264 = 260 + 2 + 2.
    assert handle.grid.maximumHeight() == 264
    assert handle.grid.height() <= handle.grid.maximumHeight()
    assert handle.grid.verticalScrollBar().maximum() >= 0
    assert handle.grid.widgetResizable() is True
    handle.close()


# --- recent list + preference store ----------------------


def test_the_recent_row_is_hidden_until_a_symbol_is_picked() -> None:
    """The recent row is hidden until a symbol is picked."""
    handle = _open()
    assert handle.shown_recent() == ()  # empty preference store
    assert handle.recent_buttons() == ()
    assert handle.recent_wrap.isVisible() is False  # styling
    handle.grid_buttons()[3].click()  # ``pick``
    assert handle.recent_wrap.isVisible() is True
    assert handle.shown_recent() == (RecentSymbol(font="STIX Two Math", char="2193"),)
    handle.close()


def test_picking_a_glyph_calls_on_pick_then_records_the_recent() -> None:
    """``on_pick(font, char)`` first, then the recent list is written."""
    picks: list[tuple[str, str]] = []
    handle = _open(picks)
    handle.grid_buttons()[0].click()  # U+2190 Left arrow
    assert picks == [("STIX Two Math", "2190")]  # ``opts.onPick(font, char)``
    assert handle.shown_recent() == (
        RecentSymbol(font="STIX Two Math", char="2190"),
    )
    assert handle.stored_recent() == (
        RecentSymbol(font="STIX Two Math", char="2190"),
    )
    handle.close()


def test_a_recent_pick_moves_to_the_front_without_duplicating() -> None:
    """A recent pick moves to the front without duplicating."""
    picks: list[tuple[str, str]] = []
    handle = _open(picks)
    grid = handle.grid_buttons()
    grid[0].click()  # U+2190
    grid[1].click()  # U+2191
    assert [s.char for s in handle.shown_recent()] == ["2191", "2190"]

    recent = handle.recent_buttons()
    entries = symbol_entries("Arrows")
    assert [b.toolTip() for b in recent] == [entries[1].tooltip, entries[0].tooltip]
    recent[0].click()  # re-pick U+2191 - rebuilds the row from inside its handler
    assert picks == [
        ("STIX Two Math", "2190"),
        ("STIX Two Math", "2191"),
        ("STIX Two Math", "2191"),
    ]
    assert [s.char for s in handle.shown_recent()] == ["2191", "2190"]  # no duplicate
    assert [b.toolTip() for b in handle.recent_buttons()] == [
        entries[1].tooltip,
        entries[0].tooltip,
    ]
    assert recent[0].toolTip() == entries[1].tooltip  # the sender survives
    handle.close()


def test_the_recent_row_is_capped_at_the_expected_max() -> None:
    """The recent row is capped at the expected maximum."""
    picks: list[tuple[str, str]] = []
    handle = _open(picks)
    entries = symbol_entries("Arrows")
    for index in range(RECENT_MAX + 1):
        handle.grid_buttons()[index].click()
    assert len(handle.shown_recent()) == RECENT_MAX == 16
    assert handle.shown_recent()[0].char == entries[RECENT_MAX].char  # newest first
    assert handle.shown_recent()[-1].char == entries[1].char  # oldest dropped
    assert len(handle.recent_buttons()) == RECENT_MAX
    assert len(handle.stored_recent()) == RECENT_MAX
    handle.close()


def test_recents_are_persisted_under_the_expected_key_in_compact_json() -> None:
    """Recents are persisted under the preference key in compact JSON."""
    picks: list[tuple[str, str]] = []
    handle = _open(picks)
    handle.grid_buttons()[0].click()
    payload = preference_store().get_item(RECENT_KEY)
    assert payload == '[{"font":"STIX Two Math","char":"2190"}]'
    assert json.loads(payload or "[]") == [
        {"font": "STIX Two Math", "char": "2190"}
    ]
    handle.close()


def test_recents_stored_before_opening_are_rendered_on_open() -> None:
    """The recent list reads the preference store and seeds the row."""
    write_recent("STIX Two Math", "2192")
    write_recent("STIX Two Math", "2190")
    handle = _open()
    assert handle.shown_recent() == (
        RecentSymbol(font="STIX Two Math", char="2190"),
        RecentSymbol(font="STIX Two Math", char="2192"),
    )
    buttons = handle.recent_buttons()
    assert [b.toolTip() for b in buttons] == [
        "Left arrow (U+2190)",
        "Right arrow (U+2192)",
    ]
    assert [b.text() for b in buttons] == [glyph_of("2190"), glyph_of("2192")]
    assert buttons[0].font().families() == ["STIX Two Math", "sans-serif"]
    assert (buttons[0].width(), buttons[0].height()) == (34, 34)  # styling
    handle.close()


def test_stored_recents_that_are_not_pairs_are_dropped() -> None:
    """Stored recents that are not pairs or are legacy PUA are dropped."""
    store = _MapStorage()
    set_preference_store(store)
    junk = [1, "x", None, {"font": "Symbol"}, {"font": 1, "char": "2"}]
    store.set_item(RECENT_KEY, json.dumps(junk))
    assert read_recent() == ()
    pairs = [
        {"font": "Symbol", "char": "F020"},
        7,
        {"font": "STIX Two Math", "char": "2192"},
        {"font": "STIX Two Math", "char": "E000"},
    ]
    store.set_item(RECENT_KEY, json.dumps(pairs))
    assert read_recent() == (RecentSymbol(font="STIX Two Math", char="2192"),)
    handle = _open()
    assert handle.recent_wrap.isVisible() is True  # at least one valid pair
    handle.close()


def test_malformed_or_foreign_storage_contents_fall_back_to_empty() -> None:
    """``catch``/``Array.isArray`` → ``[]``."""
    store = _MapStorage()
    set_preference_store(store)
    for raw in ("not json", '{"font":"Symbol"}', "[[[1]]", "17", ""):
        store.set_item(RECENT_KEY, raw)
        assert read_recent() == (), raw
    handle = _open()
    assert handle.recent_buttons() == ()
    assert handle.recent_wrap.isVisible() is False
    handle.close()


def test_a_thrown_storage_never_breaks_opening_or_picking() -> None:
    """Every storage error is swallowed."""
    set_preference_store(_DeniedStorage())
    picks: list[tuple[str, str]] = []
    handle = _open(picks)
    assert handle.shown_recent() == ()  # read failed → []
    handle.grid_buttons()[0].click()
    assert picks == [("STIX Two Math", "2190")]  # still fires
    assert handle.shown_recent() == (
        RecentSymbol(font="STIX Two Math", char="2190"),
    )  # returns
    assert handle.recent_wrap.isVisible() is True
    handle.close()


# --- glyphOf --------------------------------------------------------


def test_glyph_of_parses_int_then_from_code_point() -> None:
    """Glyph of parses int then from code point."""
    assert glyph_of("F0E0") == chr(0xF0E0)
    assert glyph_of("f0e0") == chr(0xF0E0)  # integer parsing accepts lower case
    assert glyph_of("0xF020") == chr(0xF020)  # the ``0x`` prefix is allowed
    assert glyph_of(" 2603") == chr(0x2603)  # leading whitespace is skipped
    assert glyph_of("F0E0junk") == chr(0xF0E0)  # parsing stops at ``j``
    assert glyph_of("0") == "�"  # ``cp > 0``
    assert glyph_of("") == "�"  # unparseable text → no number
    assert glyph_of("zz") == "�"
    assert glyph_of("-1") == "�"  # ``cp > 0``
    assert glyph_of("110000") == "�"  # ``cp <= 0x10ffff``


def test_write_recent_returns_the_list_even_when_the_write_throws() -> None:
    """The array is returned outside the ``try``."""
    set_preference_store(_DeniedStorage())
    assert write_recent("STIX Two Math", "2190") == (
        RecentSymbol(font="STIX Two Math", char="2190"),
    )
    set_preference_store(_MapStorage())
    assert write_recent("STIX Two Math", "2192") == (
        RecentSymbol(font="STIX Two Math", char="2192"),
    )
    write_recent("STIX Two Math", "2191")
    assert write_recent("STIX Two Math", "2192") == (
        RecentSymbol(font="STIX Two Math", char="2192"),
        RecentSymbol(font="STIX Two Math", char="2191"),
    )


# --- scaffold + lifecycle --------------------------------


def test_the_body_children_are_in_the_expected_append_order() -> None:
    """The body appends the font row, recent wrap, grid label, and grid."""
    handle = _open()
    lay = handle.shell.body_layout
    children = [lay.itemAt(i).widget() for i in range(lay.count())]
    assert len(children) == 4
    assert all(c is not None for c in children)
    first, second, third, fourth = children
    assert first is not None and first.objectName() == "sw-symp-row"  
    assert second is handle.recent_wrap  
    assert handle.recent_wrap.objectName() == "sw-symp-recent-wrap"
    assert handle.recent_row.objectName() == "sw-symp-recent"  
    assert isinstance(third, QLabel) and third.text() == "Symbols"  
    assert third.objectName() == "sw-symp-label"  
    assert fourth is handle.grid  
    labels = [lab.text() for lab in handle.dialog.findChildren(QLabel)]
    assert "Category" in labels and "Recently used" in labels and "Symbols" in labels
    handle.close()


def test_the_panel_wears_the_native_title_bar_not_the_retired_head() -> None:
    handle = _open()
    assert handle.shell.head is None
    assert handle.shell.title_el is None
    assert handle.shell.close_btn is None
    assert handle.dialog.windowTitle() == "Insert symbol"
    assert handle.shell.foot.isHidden() is True  # no foot at
    handle.close()


def test_the_os_window_close_fires_on_close_exactly_once() -> None:
    """The os window close fires on close exactly once.

Close paths: the in-dialog × is inactive, so the once-only release
    is verified through the OS title-bar × route (``closeEvent`` →
    ``on_window_close``); a second close never re-fires the hook."""
    closes: list[str] = []
    handle = _open([], closes)
    assert closes == []
    handle.dialog.close()  # the native × → the shell's close-once closure
    assert closes == ["closed"]
    assert handle.dialog.isVisible() is False
    assert not has_open_surface()
    handle.close()  # already closed
    assert closes == ["closed"]


def test_escape_closes_the_picker_and_fires_on_close() -> None:
    """``keydown Escape → close``."""
    closes: list[str] = []
    handle = _open([], closes)
    assert has_open_surface()
    handle.dialog.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert handle.dialog.isVisible() is False
    assert closes == ["closed"]  # the close callback fires
    assert not has_open_surface()


def test_the_picker_is_an_overlay_surface_not_a_dialog() -> None:
    """The picker is an overlay surface, not a dialog.

    Registering as ``kind="overlay"`` keeps the panel out of the dialog
    exclusivity rule: two pickers coexist like two independent floating panels.
    """
    first = _open()
    second = _open()
    assert has_open_surface()
    assert first.dialog.isVisible() is True  # a ``kind="dialog"`` shell would evict it
    assert second.dialog.isVisible() is True
    assert close_top_surface() is True  # Escape closes the topmost only
    assert second.dialog.isVisible() is False
    assert first.dialog.isVisible() is True
    first.close()
    assert not has_open_surface()


def test_the_widget_seams_expose_the_live_grid_and_recent_rows() -> None:
    """The widget seams expose the live grid and recent rows."""
    handle: SymbolPickerHandle = _open()
    assert handle.dialog is handle.shell.dialog
    assert isinstance(handle.font_sel, QWidget)
    assert isinstance(handle.recent_row, QWidget)
    assert callable(handle.grid_buttons) and callable(handle.recent_buttons)
    assert callable(handle.shown_recent) and callable(handle.stored_recent)
    assert handle.stored_recent() == read_recent()  # the live storage view
    handle.close()
    assert not has_open_surface()
