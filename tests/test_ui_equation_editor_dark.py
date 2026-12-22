# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""The Equation dialog must stay readable in dark mode.

The panel once shipped one stylesheet written for an always-white modal:
opened from a dark window, light text landed on a light ground. The panel is
native now, so every colour rides a palette role chosen by ``theme`` and the
preview keeps its own dark ink pair (``PREVIEW_INK_DARK``), so the typeset
preview is not ``#1a1a2e`` on the darkened well. The dialog receives ``theme``
from the ribbon launcher.

Selecting and deleting an inserted equation is pinned in
``tests/test_object_host.py``."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build  # the shared mount fixture (re-export; ruff-safe)
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QWidget

from solidwriting.ui.equation_editor import (
    PREVIEW_INK,
    PREVIEW_INK_DARK,
    EquationEditorOptions,
    show_equation_editor,
)
from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _open(theme: ThemeName = "light") -> Any:
    """Show the panel directly ( ``showEquationEditor``) in ``theme``."""
    return show_equation_editor(EquationEditorOptions(on_apply=lambda _e: None), theme=theme)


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


def _title_strip_lightness(handle: Any) -> tuple[int, int, int]:
    """(total, dark, bright) lightness counts over the panel's top strip.

    NATIVE TITLE BAR: the inactive in-dialog title strip (``title_el`` inside
    ``head``) is gone, so the strip check samples the dialog's own top edge -
    the surface the theme now grounds where the head would sit. The heading
    ink itself lives in the OS title bar, which an offscreen ``grab()`` never
    renders, so only the ground half of the old check survives here.
    """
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


def test_the_dark_theme_puts_the_equation_modal_on_a_dark_ground() -> None:
    """The dark palette re-grounds the panel where the light rules sat.

    The dark ``Window`` role grounds the dialog, and the preview well,
    textarea and foot repaint dark - the surfaces the reported white-on-white
    was read from. NATIVE TITLE BAR: the inactive head strip (dark ground +
    light title ink) not exists - ``head``/``title_el`` are None, and
    the dark ground is now the dialog's own top edge (the strip check below).
    """
    handle = _open("dark")
    assert handle.dialog.styleSheet() == "", "the dark panel wears a sheet"
    assert _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    assert handle.shell.head is None, "the retired head is back"
    assert handle.shell.title_el is None, "the retired title label is back"
    assert handle.shell.close_btn is None, "the retired in-dialog × is back"
    assert _hex(handle.prev_wrap, QPalette.ColorRole.Window) == "#18191c"
    assert _hex(handle.ta, QPalette.ColorRole.Base) == "#1e1f22"
    assert _hex(handle.ta, QPalette.ColorRole.Text) == "#dfe1e5"
    assert _hex(handle.shell.foot, QPalette.ColorRole.Window) == "#25272c"

    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert dark > total // 2, f"dialog ground not dark: {dark}/{total} below 80"
    assert bright >= 20, f"strip carries no light ink: only {bright} pixels above 200"
    handle.close()
    assert not has_open_surface()


def test_the_dark_preview_ink_is_light_on_the_dark_ground() -> None:
    """The preview is painted, not styled - so it needs its own dark ink.

    ``PREVIEW_INK`` (``#1a1a2e``) on the dark ``#1e1f22`` preview well is
    invisible; the dark dialog must render with ``PREVIEW_INK_DARK`` instead.
    """
    handle = _open("dark")
    assert handle.preview.text_color == PREVIEW_INK_DARK
    handle.ta.setPlainText("x")
    handle.update()
    image = handle.preview.image
    assert image is not None and image.width() > 0, "the preview never rendered"

    light = dark = 0
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() > 128:
                if pixel.lightness() > 200:
                    light += 1
                elif pixel.lightness() < 80:
                    dark += 1
    assert light >= 20, f"preview ink is not light: only {light} pixels above 200"
    assert dark == 0, f"preview ink still carries the light-theme ink: {dark} dark pixels"
    handle.close()
    assert not has_open_surface()


def test_the_light_theme_keeps_the_white_equation_modal() -> None:
    """Light mode keeps the white panel ground: no dark ground at all, the dark
    preview ink stays out, and the top-strip contrast inverts (native title
    bar - the inactive head strip is the dialog's own top edge now)."""
    handle = _open("light")
    assert handle.dialog.styleSheet() == "", "the light panel wears a sheet"
    assert (
        _hex(handle.dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    ), "dark ground leaked into the light panel"
    assert handle.preview.text_color == PREVIEW_INK

    total, dark, bright = _title_strip_lightness(handle)
    assert total > 0, "the top strip rendered no pixels"
    assert bright > total // 2, f"dialog ground not white: {bright}/{total} above 200"
    assert dark >= 40, f"strip carries no dark ink: only {dark} pixels below 80"
    handle.close()
    assert not has_open_surface()


def test_opening_the_equation_editor_from_a_dark_app_passes_the_theme_through(
    build: Any,
) -> None:
    """Opening the equation editor from a dark app passes the theme through."""
    editor = build(theme_name="dark")
    node = editor._ribbon_ctl.items_by_id["insert.equation.insert-equation"]
    node.run()
    handle = editor._ribbon_ctl._equation_dlg
    assert handle is not None, "the launcher opened no Equation editor"
    assert handle.dialog.isVisible(), "the Equation editor is not on screen"
    assert handle.dialog.styleSheet() == "", "theme not passed through"
    assert (
        _hex(handle.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    ), "theme not passed through"
    assert handle.shell.head is None, "the retired head is back"
    assert handle.preview.text_color == PREVIEW_INK_DARK, "preview ink not themed"
    handle.close()
    assert not has_open_surface()
