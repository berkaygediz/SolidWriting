# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Borders & Shading (Paragraph) dialog is readable in dark mode.

The dialog once assumed an always-white modal, so a dark window opened the
modal white while the dark theme's text painted over it - the reported
white-on-white. The dialog is now built native and every colour rides a
palette role chosen by ``theme``, light and dark alike.

These tests pin the palette roles AND the rendered pixels of the real dialog:
the dark theme grounds the modal dark with light headings, the light theme
keeps the white modal, and the Home-tab launcher in a dark app must pass the
theme through to the dialog it opens."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build  # the shared mount fixture (re-export)
from e2e_helpers import place_caret, press_caret
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QWidget

from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.paragraph_dialog import (
    ParagraphDialogCallbacks,
    ParagraphDialogHandle,
    ParagraphDialogInit,
    show_paragraph_dialog,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _init() -> ParagraphDialogInit:
    """A fully-default init (, nothing bordered)."""
    return ParagraphDialogInit(
        borders=None,
        shading=None,
        contextual_spacing=False,
        line_rule="auto",
        line_height=1.15,
        line_height_px=16.0,
        widow_control=True,
        text_alignment="baseline",
        mirror_indents=False,
        suppress_line_numbers=False,
        adjust_right_ind=False,
    )


def _open(theme: ThemeName) -> ParagraphDialogHandle:
    """Open."""
    return show_paragraph_dialog(
        _init(), ParagraphDialogCallbacks(apply=lambda _p: None), theme=theme
    )


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


def _title_strip_lightness(handle: ParagraphDialogHandle) -> tuple[int, int, int]:
    """(total, dark, bright) lightness counts over the dialog's top strip.

    NATIVE TITLE BAR: the inactive title label (inside ``head``) not
    exists, so the strip check samples the dialog's own top edge - the surface
    the theme grounds where the head would sit. The heading ink lives in
    the OS title bar, which an offscreen ``grab()`` never renders, so the
    strip reaches the body's first controls (the headless top rows are bare
    panel ground) for the ink half of the check.
    """
    top = QPoint(0, 0)
    geo = QRect(0, 0, handle.dialog.width(), min(64, handle.dialog.height()))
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


def test_the_dark_theme_puts_the_paragraph_modal_on_a_dark_ground() -> None:
    """In dark mode the palette re-grounds the modal behind the inactive ``#fff`` rule.

    NATIVE TITLE BAR: the inactive head ground + light title ink (the old
    white-on-white culprit) not exist - ``head``/``title_el`` are None
    and the dialog's own ``Window`` role carries the dark ground.
    """
    handle = _open("dark")
    assert handle.dialog.styleSheet() == "", "the dark dialog wears a sheet"
    assert _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    assert handle.shell.head is None, "the retired head is back"
    assert handle.shell.title_el is None, "the retired title label is back"
    assert handle.dialog.windowTitle() == "Paragraph"
    handle.close()
    assert not has_open_surface()


def test_the_dark_top_strip_renders_dark_on_the_dark_paragraph_modal() -> None:
    """Rendered top strip: dark ground is the majority (the inactive title
    strip's ground half - the heading glyphs now live in the OS title bar),
    and light ink still paints on it (the body's first rows)."""
    handle = _open("dark")
    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert dark > total // 2, f"ground not dark: {dark}/{total} below 80"
    assert bright >= 20, f"no light ink on the strip: only {bright} pixels above 200"
    handle.close()
    assert not has_open_surface()


def test_the_light_theme_keeps_the_white_paragraph_modal() -> None:
    """Light mode keeps the white modal ground: no dark ground at all, and the
    top-strip contrast inverts (bright ground majority, dark ink)."""
    handle = _open("light")
    assert handle.dialog.styleSheet() == "", "the light dialog wears a sheet"
    assert (
        _hex(handle.dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    ), "dark ground leaked into light"
    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert bright > total // 2, f"ground not white: {bright}/{total} above 200"
    assert dark >= 40, f"no dark ink on the strip: only {dark} pixels below 80"
    handle.close()
    assert not has_open_surface()


def test_the_dark_palette_covers_every_row_of_controls() -> None:
    """The dark theme re-paints the whole body, not just the title:
    rows, inputs/selects, edges, preview and the foot buttons."""
    handle = _open("dark")
    assert handle.dialog.styleSheet() == "", "the dark dialog wears a sheet"
    for widget in (
        handle.width_in,
        handle.mult_in,
        handle.px_in,
        handle.style_sel,
        handle.rule_sel,
        handle.va_sel,
    ):
        assert _hex(widget, QPalette.ColorRole.Base) == "#1e1f22"
        assert _hex(widget, QPalette.ColorRole.Text) == "#dfe1e5"
        assert _hex(widget, QPalette.ColorRole.Light) == "#8a93a2"
    for box in (*handle.edge_boxes.values(), *handle.flags.values()):
        assert _hex(box, QPalette.ColorRole.WindowText) == "#c4c9d2"
    assert handle.preview_box.border_spec == "1px solid #000000"
    assert _hex(handle.ok, QPalette.ColorRole.Button) == "#548af7"
    assert _hex(handle.ok, QPalette.ColorRole.ButtonText) == "#0b1220"
    assert _hex(handle.cancel, QPalette.ColorRole.Button) == "#30333b"
    assert _hex(handle.cancel, QPalette.ColorRole.ButtonText) == "#dfe1e5"
    handle.close()
    assert not has_open_surface()


def test_opening_the_paragraph_dialog_from_a_dark_app_passes_the_theme_through(
    build: Any,
) -> None:
    """Opening the paragraph dialog from a dark app passes the theme through."""
    editor = build(theme_name="dark")
    press_caret(editor)
    place_caret(editor, "p0", 5)  # ``if (!ps) return`` needs a caret
    node = editor._ribbon_ctl.items_by_id["home.paragraph.borders-shading"]
    node.run()
    handle = editor._ribbon_ctl._para_dlg
    assert handle is not None, "the launcher opened no Paragraph dialog"
    assert handle.dialog.isVisible(), "the Paragraph dialog is not on screen"
    assert handle.dialog.styleSheet() == "", "theme not passed through"
    assert (
        _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    ), "theme not passed through"
    # NATIVE TITLE BAR: the dark heading ink (the inactive title label) is
    # replaced by the native title bar - only the doctrine is checkable here.
    assert handle.shell.title_el is None, "the retired title label is back"
    assert handle.dialog.windowTitle() == "Paragraph"
    # The documented second-trigger path closes the OLD dialog and calls
    # ``show_paragraph_dialog`` to build a fresh one; exactly one surface
    # stays registered, none is leaked.
    first_dialog = handle.dialog
    node.run()
    handle2 = editor._ribbon_ctl._para_dlg
    assert handle2 is not None and handle2 is not handle, "the second trigger built no dialog"
    assert not first_dialog.isVisible(), "the second trigger did not close the first dialog"
    assert handle2.dialog.isVisible(), "the replacement dialog is not on screen"
    handle2.close()
    assert not has_open_surface()
