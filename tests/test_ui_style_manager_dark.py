# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Manage Styles dialog must be readable when the app runs in dark mode."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from PySide6.QtCore import QPoint
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QWidget

from solidwriting.ui.surface_manager import has_open_surface


def _open(build: Any, theme: str) -> Any:
    """Mount a ``theme`` app, open the Manage Styles dialog and return its handle."""
    editor = build(theme_name=theme)
    editor._ribbon_ctl.open_style_manager()
    mgr = editor._ribbon_ctl._style_mgr
    assert mgr is not None, "the launcher opened no Style manager"
    assert mgr.shell.dialog.isVisible(), "the dialog is not on screen"
    assert has_open_surface()
    return mgr


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def test_the_dark_style_manager_paints_the_modal_head_and_buttons_from_the_palette(
    build: Any,
) -> None:
    """The dark modal, head, rail and primary button all read dark roles.

    The inactive sheet reached this dialog through a cascade, so a dark half
    had to be appended after the light rules to win. A palette has no order to
    win: every probe below reads the widget's own live palette, and the dialog
    must carry no stylesheet at all - the ground, the rail column, the section
    captions and both footer button families. NATIVE TITLE BAR: the inactive
    head ground + title ink probes are gone with the head row.
    """
    mgr = _open(build, "dark")
    assert mgr.shell.dialog.styleSheet() == "", "the dark dialog wears a sheet"
    assert _hex(mgr.shell.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    assert mgr.shell.head is None, "the retired head is back"
    assert mgr.shell.title_el is None, "the retired title label is back"
    assert mgr.shell.close_btn is None, "the retired in-dialog × is back"
    assert mgr.shell.dialog.windowTitle() == "Manage Styles"
    assert _hex(mgr.widgets.list_host, QPalette.ColorRole.Window) == "#1e1f22"
    assert _hex(mgr.widgets.preview_col, QPalette.ColorRole.Window) == "#1e1f22"
    headings = [
        lab for lab in mgr.widgets.list_host.findChildren(QLabel)
        if lab.objectName() == "h4"
    ]
    assert len(headings) == 4, "the four section captions"
    for lab in headings:
        assert _hex(lab, QPalette.ColorRole.WindowText) == "#b0b7c3"
    assert _hex(mgr.widgets.apply_btn, QPalette.ColorRole.Button) == "#548af7"
    assert _hex(mgr.widgets.apply_btn, QPalette.ColorRole.ButtonText) == "#0b1220"
    for button in (mgr.widgets.new_btn, mgr.widgets.merge_btn, mgr.widgets.close_btn):
        assert _hex(button, QPalette.ColorRole.Button) == "#25272c"
        assert _hex(button, QPalette.ColorRole.ButtonText) == "#dfe1e5"
        assert _hex(button, QPalette.ColorRole.Light) == "#8a93a2"
    mgr.close()


def test_the_dark_style_manager_renders_a_dark_head_and_modal(build: Any) -> None:
    """Rendered pixels: dark rail band at the top + dark modal ground, not white.

    Sampled off the dialog's own grab: ``(8, 8)`` sits at the top-left of the
    scaffold - the inactive head band's slot, now the rail column's top (probe
    baseline ``#1e1f22``), the centre sits on the modal body (probe baseline
    ``#26282c``). The light twins read ``#fbfbfc`` / ``#ffffff`` and are
    asserted in the light test as the control.
    """
    mgr = _open(build, "dark")
    dialog = mgr.shell.dialog
    image = dialog.grab().toImage()
    assert mgr.shell.head is None, "the retired head is back"
    rail_point = mgr.widgets.list_host.mapTo(dialog, QPoint(8, 8))
    assert image.pixelColor(rail_point).name() == "#1e1f22", "the top-left band is not dark"
    # The modal body ground, sampled inside the editor column's empty margin
    # (the inactive head shifts everything up, so the dialog's geometric centre
    # not lands on bare body).
    body_point = mgr.widgets.editor_host.mapTo(dialog, QPoint(8, 8))
    ground = image.pixelColor(body_point).name()
    assert ground == "#1e1f22", f"the modal ground is not dark: {ground}"
    mgr.close()


def test_the_light_style_manager_paints_the_white_modal_from_its_palette(
    build: Any,
) -> None:
    """Light mode ships the light roles only: white pixels, no dark hex anywhere.

    The control for the two tests above - the same sampling points invert, and
    the modal and head read their light palette hexes.
    """
    mgr = _open(build, "light")
    assert mgr.shell.dialog.styleSheet() == "", "the light dialog wears a sheet"
    assert _hex(mgr.shell.dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    # NATIVE TITLE BAR: the inactive head ground + title ink are gone.
    assert mgr.shell.head is None, "the retired head is back"
    assert mgr.shell.title_el is None, "the retired title label is back"
    assert _hex(mgr.widgets.list_host, QPalette.ColorRole.Window) == "#f7f7f5"
    dialog = mgr.shell.dialog
    image = dialog.grab().toImage()
    # The rail's top-left corner stays the light rail ground.
    rail_point = mgr.widgets.list_host.mapTo(dialog, QPoint(8, 8))
    assert image.pixelColor(rail_point).name() == "#f7f7f5", "the rail top is not light"
    # The modal body ground, sampled inside the editor column's empty margin
    # (the inactive head shifts everything up, so the dialog's geometric centre
    # not lands on bare body).
    body_point = mgr.widgets.editor_host.mapTo(dialog, QPoint(8, 8))
    ground = image.pixelColor(body_point).name()
    assert ground == "#f7f7f5", f"the modal ground is not white: {ground}"
    mgr.close()


def test_the_dark_style_manager_keeps_the_document_samples_on_white(build: Any) -> None:
    """The preview host and the rail swatches are DOCUMENT paper (stay white).

    They are the one thing the dark half must not touch: the sample text is
    laid out on white in both themes, so a dark ground behind it would lie
    about what the style looks like on the page. Neither widget may wear a
    sheet; the swatch fills its white from a palette role and the preview host
    paints its own paper.
    """
    mgr = _open(build, "dark")
    card = next(c for c in mgr.ctl.rail if c.id == mgr.ctl.sheet().default_style_id)
    assert mgr.widgets.prev_host.styleSheet() == "", "the paper host wears a sheet"
    assert card.swatch.styleSheet() == "", "the rail swatch wears a sheet"
    assert _hex(card.swatch, QPalette.ColorRole.Window) == "#ffffff"

    dialog = mgr.shell.dialog
    image = dialog.grab().toImage()
    point = card.swatch.mapTo(dialog, QPoint(2, 2))
    assert image.pixelColor(point).name() == "#ffffff", "the rail swatch is not white"

    preview = mgr.widgets.prev_host.grab().toImage()
    centre = preview.pixelColor(preview.width() // 2, preview.height() // 2).name()
    assert centre == "#ffffff", f"the preview host is not white: {centre}"
    mgr.close()


def test_opening_the_style_manager_from_a_dark_app_passes_the_theme_through(
    build: Any,
) -> None:
    """The real user path: a dark window clicks the Home-tab launcher.

    ``RibbonController.open_style_manager`` hands its theme to
    ``StyleManagerOptions.theme``; the dark modal ground reads back from the
    palette and proves the theme travelled the whole way. NATIVE TITLE BAR:
    the inactive head band + title ink probes are gone with the head row.
    """
    editor = build(theme_name="dark")
    node = editor._ribbon_ctl.items_by_id["home.styles.manage-styles"]
    assert node.title == "Manage styles…"
    node.run()
    mgr = editor._ribbon_ctl._style_mgr
    assert mgr is not None, "the launcher opened no Style manager"
    assert mgr.shell.dialog.isVisible(), "the Style manager is not on screen"
    assert mgr.shell.dialog.styleSheet() == "", "the dialog wears a sheet"
    assert _hex(mgr.shell.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    assert mgr.shell.head is None, "the retired head is back"
    assert mgr.shell.title_el is None, "the retired title label is back"
    mgr.close()
