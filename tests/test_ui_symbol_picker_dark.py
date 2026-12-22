# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Symbol panel must stay readable in dark mode - and its grid must not look broken.

Two faces of one report:"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

import pytest
from e2e_helpers import build as build  # the shared mount fixture (re-export; ruff-safe)
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPalette
from PySide6.QtWidgets import QLabel, QPushButton

from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface
from solidwriting.ui.symbol_picker import (
    CATEGORIES,
    FIRST_CP,
    FONTS,
    LAST_CP,
    SymbolPickerOptions,
    show_symbol_picker,
    symbol_entries,
)

_BUNDLED_FONTS = {"STIX Two Math", "Arimo", "Carlito", "Tinos", "Cousine", "Gelasio"}


def _open(theme: ThemeName = "light") -> Any:
    """Show the panel directly with ``show_symbol_picker`` in ``theme``."""
    return show_symbol_picker(SymbolPickerOptions(on_pick=lambda _f, _c: None), theme=theme)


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


def _hex(palette: QPalette, role: QPalette.ColorRole) -> str:
    """One role's hex in the Active group (what a live widget paints with)."""
    return palette.color(QPalette.ColorGroup.Active, role).name()


def _title_strip_lightness(handle: Any) -> tuple[int, int, int]:
    """(total, dark, bright) lightness counts over the panel's top strip.

    NATIVE TITLE BAR: the inactive in-dialog title strip (``title_el`` inside
    ``head``) not exists, so the strip check samples the dialog's own
    top edge - the surface the theme grounds where the head would sit. The
    heading ink lives in the OS title bar, which an offscreen ``grab()`` never
    renders, so only the ground half of the old check survives here."""
    top = QPoint(0, 0)
    geo = QRect(0, 0, handle.dialog.width(), min(32, handle.dialog.height()))
    image = handle.dialog.grab().toImage()
    total = dark = bright = 0
    for y in range(top.y(), top.y() + geo.height()):
        for x in range(top.x(), top.x() + geo.width()):
            if 0 <= x < image.width() and 0 <= y < image.height():
                value = image.pixelColor(x, y).lightness()
                total += 1
                if value < 80:
                    dark += 1
                elif value > 200:
                    bright += 1
    return (total, dark, bright)


def _corner_lightness(button: QPushButton) -> list[int]:
    """The four inset corner pixels - the cell GROUND, away from any glyph."""
    image = button.grab().toImage()
    w, h = image.width(), image.height()
    return [
        image.pixelColor(x, y).lightness()
        for x, y in ((6, 6), (w - 7, 6), (6, h - 7), (w - 7, h - 7))
        if 0 <= x < w and 0 <= y < h
    ]


def _glyph_pixels(button: QPushButton, *, lighter: bool) -> int:
    """Pixels well away from the cell ground - the glyph itself."""
    image = button.grab().toImage()
    n = 0
    for y in range(image.height()):
        for x in range(image.width()):
            value = image.pixelColor(x, y).lightness()
            if (value > 150) if lighter else (value < 80):
                n += 1
    return n


def _paint_ink(family: str, cp: int) -> int:
    """Ink ``cp`` with ``family`` directly (no widget) and count opaque pixels."""
    image = QImage(24, 24, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(255, 255, 255, 0))
    painter = QPainter(image)
    font = QFont(family)
    font.setPixelSize(18)  # reference ``font-size:18px``
    painter.setFont(font)
    painter.setPen(QColor(0, 0, 0))
    painter.drawText(2, 20, chr(cp))
    painter.end()
    return sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixel(x, y) >> 24 > 60
    )


# --- the dark ground ------------------------------------------------------------


def test_the_dark_theme_puts_the_symbol_panel_on_a_dark_ground() -> None:
    """The dark palette re-grounds the panel.

    The ground rides palette roles on the dialog itself, which is what the
    reported white-on-white came from. The dialog has no separate head or
    title strip: the theme covers its own top edge (checked below), and the
    window name and close button live in the OS title bar."""
    handle = _open("dark")
    assert handle.shell.head is None, "the retired head is back"
    assert handle.shell.title_el is None, "the retired title label is back"
    assert handle.shell.close_btn is None, "the retired in-dialog × is back"
    assert _hex(handle.dialog.palette(), QPalette.ColorRole.Window) == "#1e1f22"

    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert dark > total // 2, f"panel ground not dark: {dark}/{total} below 80"
    assert bright >= 15, f"strip carries no light ink: only {bright} pixels above 200"
    handle.close()
    assert not has_open_surface()


def test_the_dark_grid_cells_render_light_glyphs_on_a_dark_cell() -> None:
    """The dark grid cells render light glyphs on a dark cell."""
    light_handle = _open("light")
    light_cells = light_handle.grid_buttons()
    inked = next(
        (i for i, b in enumerate(light_cells) if _glyph_pixels(b, lighter=False) > 30),
        None,
    )
    assert inked is not None, "no grid cell painted a glyph at all"
    assert min(_corner_lightness(light_cells[inked])) > 200, "light cell ground is not white"
    light_handle.close()
    _drain()

    dark_handle = _open("dark")
    dark_cells = dark_handle.grid_buttons()
    assert len(dark_cells) == len(light_cells) == len(symbol_entries(CATEGORIES[0]))
    ground = _corner_lightness(dark_cells[inked])
    assert max(ground) < 80, f"dark cell ground is not dark: corners {ground}"
    glyphs = _glyph_pixels(dark_cells[inked], lighter=True)
    assert glyphs >= 10, f"the dark cell renders no light glyph: {glyphs} pixels above 150"
    dark_handle.close()
    assert not has_open_surface()


def test_the_light_theme_keeps_the_expected_white_symbol_panel() -> None:
    """The light theme keeps the white symbol panel."""
    handle = _open("light")
    assert handle.dialog.styleSheet() == ""
    assert _hex(handle.dialog.palette(), QPalette.ColorRole.Window) == "#f7f7f5"
    assert handle.shell.head is None, "the retired head is back"

    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert bright > total // 2, f"panel ground not white: {bright}/{total} above 200"
    # The inactive heading ink lived in this strip; with the native title bar
    # the strip is the font row instead - its dark combo text must still render
    # (proves the strip is painted content, not a blank white band).
    assert dark >= 10, f"strip carries no dark ink: only {dark} pixels below 80"
    handle.close()
    assert not has_open_surface()


def test_the_dark_theme_paints_the_symbol_panel_with_the_dark_hexes() -> None:
    """The inactive dark twin, role by role: the panel, the select and a cell."""
    handle = _open("dark")
    assert handle.dialog.styleSheet() == ""  # no sheet to cascade
    labels = {lab.text(): lab for lab in handle.dialog.findChildren(QLabel)}
    assert (  # ``.sw-symp-row label`` (the light twin keeps #8a9099)
        _hex(labels["Category"].palette(), QPalette.ColorRole.WindowText) == "#c4c9d2"
    )
    for name in ("Recently used", "Symbols"):  # ``.sw-symp-label``
        assert _hex(labels[name].palette(), QPalette.ColorRole.WindowText) == "#b0b7c3"
    assert _hex(handle.font_sel.palette(), QPalette.ColorRole.Base) == "#1e1f22"
    assert _hex(handle.font_sel.palette(), QPalette.ColorRole.Text) == "#dfe1e5"
    cell = handle.grid_buttons()[0]
    assert _hex(cell.palette(), QPalette.ColorRole.Button) == "#1e1f22"
    assert _hex(cell.palette(), QPalette.ColorRole.ButtonText) == "#dfe1e5"
    assert _hex(cell.palette(), QPalette.ColorRole.Light) == "#8a93a2"  # ``border``
    handle.close()


def test_opening_the_symbol_picker_from_a_dark_app_passes_the_theme_through(
    build: Any,
) -> None:
    """Opening the symbol picker from a dark app passes the theme through."""
    editor = build(theme_name="dark")
    node = editor._ribbon_ctl.items_by_id[
        "insert.symbols.insert-symbol-or-special-character"
    ]
    node.run()
    handle = editor._ribbon_ctl._symbol_picker
    assert handle is not None, "the launcher opened no Symbol panel"
    assert handle.dialog.isVisible(), "the Symbol panel is not on screen"
    assert handle.dialog.styleSheet() == ""  # the palette carries it
    assert (  # ``ribbon_commands.py`` passes ``theme=self.app.theme_name``
        _hex(handle.dialog.palette(), QPalette.ColorRole.Window) == "#1e1f22"
    )
    cell = handle.grid_buttons()[0]
    assert _hex(cell.palette(), QPalette.ColorRole.Button) == "#1e1f22", "dark cell missing"
    handle.close()
    assert not has_open_surface()


# --- the "empty boxes" verdict ----------------------------------------------------


def test_the_grid_offers_every_available_symbol_of_each_category() -> None:
    """The grid offers every available Unicode symbol of each category."""
    handle = _open()
    for category in FONTS:
        handle.font_sel.setCurrentIndex(handle.font_sel.findData(category))
        entries = symbol_entries(category)
        buttons: Sequence[QPushButton] = handle.grid_buttons()
        assert entries and len(buttons) == len(entries)
        assert [b.text() for b in buttons] == [entry.glyph for entry in entries]
        assert all(b.font().families()[0] in _BUNDLED_FONTS for b in buttons[::17])
        assert not any(0xE000 <= ord(b.text()) <= 0xF8FF for b in buttons)
    handle.close()
    assert not has_open_surface()


def test_the_expected_render_grid_loop_bounds_match_the_constants() -> None:
    """The legacy PUA constants stay exported for compatibility."""
    assert FIRST_CP == 0xF020
    assert LAST_CP == 0xF0FF
    assert LAST_CP - FIRST_CP + 1 == 224


def test_every_offered_symbol_paints_ink_in_its_bundled_font() -> None:
    """No offered Unicode glyph is a tofu/blank cell in its bundled font."""
    for category in CATEGORIES:
        for entry in symbol_entries(category):
            cp = ord(entry.glyph)
            assert not (0xE000 <= cp <= 0xF8FF), f"PUA glyph offered: {entry}"
            assert _paint_ink(entry.font, cp) > 0, (
                f"{entry.font} painted no ink for {entry.tooltip}"
            )
