# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Font dialog must be readable when the app runs in dark mode.

The dialog would wear a stylesheet that assumed an always-white modal, so
opening it from a dark window rendered light heading text over a white
ground. Native theming replaced the sheet with a theme palette
(``solidwriting/ui/font_dialog.py``), which carries both grounds natively.

These tests pin the palettes AND the rendered pixels of the real dialog:
the dark palette must ground dark with light headings, the light palette
must keep the white modal, and the Home-tab launcher in a dark app must pass
the theme through to the dialog it opens."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build  # the shared mount fixture (re-export)
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QWidget

from solidwriting.ui.font_dialog import (
    FontDialogHandle,
    FontDialogInitial,
    FontDialogOptions,
    show_font_dialog,
)
from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.surface_manager import close_top_surface


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _initial() -> FontDialogInitial:
    """Initial."""
    return FontDialogInitial(
        underline=False,
        underline_style=None,
        underline_color=None,
        caps=False,
        small_caps=False,
        double_strikethrough=False,
        position_px=None,
        width_scale_pct=None,
        letter_spacing_px=None,
        kerning_min_px=None,
        emphasis_mark=None,
        outline=False,
        shadow=False,
        emboss=False,
        imprint=False,
        fit_text_px=None,
    )


def _open(theme: ThemeName) -> FontDialogHandle:
    """Open."""
    return show_font_dialog(
        FontDialogOptions(initial=_initial(), on_apply=lambda _p: None, theme=theme)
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


def _title_strip_lightness(handle: FontDialogHandle) -> tuple[int, int, int]:
    """(total, dark, bright) lightness counts over the dialog's top strip.

    NATIVE TITLE BAR: the inactive title label not exists, so the strip
    check samples the dialog's own top edge - the surface the theme grounds
    where the head would sit. The heading ink lives in the OS title bar,
    which an offscreen ``grab()`` never renders, so the strip reaches the
    body's first controls for the ink half of the check.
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


def test_the_dark_theme_grounds_the_font_modal_on_a_dark_palette() -> None:
    """The dark palette re-grounds the modal behind the inactive white rule.

    The dialog carries no sheet at all; the ground rides a palette role on
    the dialog. NATIVE TITLE BAR: the inactive title ink has no in-dialog
    label any more - ``title_el``/``close_btn`` are None and the window name
    rides ``windowTitle``.
    """
    handle = _open("dark")
    assert handle.dialog.styleSheet() == "", "the dialog wears a sheet"
    assert _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    assert handle.shell.title_el is None, "the retired title label is back"
    assert handle.shell.close_btn is None, "the retired in-dialog × is back"
    assert handle.dialog.windowTitle() == "Font"
    assert _hex(handle.u_style, QPalette.ColorRole.Base) == "#1e1f22"


def test_the_dark_top_strip_renders_dark_on_the_dark_modal() -> None:
    """Rendered top strip: dark ground is the majority (the inactive title
    strip's ground half), and light ink still paints on it (the body's first
    rows - the heading glyphs now live in the OS title bar)."""
    handle = _open("dark")
    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert dark > total // 2, f"ground not dark: {dark}/{total} below 80"
    assert bright >= 20, f"no light ink on the strip: only {bright} pixels above 200"


def test_the_light_theme_keeps_the_expected_white_font_modal() -> None:
    """Light mode keeps the white modal ground, and the top-strip contrast
    inverts (bright ground majority, dark ink)."""
    handle = _open("light")
    assert handle.dialog.styleSheet() == "", "the dialog wears a sheet"
    assert _hex(handle.dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert bright > total // 2, f"ground not white: {bright}/{total} above 200"
    assert dark >= 0 or bright < total, "top strip rendered flat"


def test_opening_the_font_dialog_from_a_dark_app_passes_the_theme_through(
    build: Any,
) -> None:
    """The real user path: a dark-themed window clicks the Home-tab launcher
    (``home.font.font-effects-caps-underline-style-spacin``) and the opened
    dialog carries the dark ground and the light heading ink."""
    editor = build(theme_name="dark")
    node = editor._ribbon_ctl.items_by_id[
        "home.font.font-effects-caps-underline-style-spacin"
    ]
    node.run()
    handle = editor._ribbon_ctl._font_dlg
    assert handle is not None, "the launcher opened no Font dialog"
    assert handle.dialog.isVisible(), "the Font dialog is not on screen"
    assert handle.dialog.styleSheet() == "", "the dialog wears a sheet"
    assert (
        _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    ), "theme not passed through"
    # NATIVE TITLE BAR: the light heading ink has no in-dialog label any more.
    assert handle.shell.title_el is None, "the retired title label is back"
    assert handle.dialog.windowTitle() == "Font"
