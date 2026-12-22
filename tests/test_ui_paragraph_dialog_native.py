# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Paragraph (Borders & Shading) dialog closes for good, native.

The dialog must release its surface and return focus to the editor after
every close route."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build  # the shared mount fixture (re-export)
from e2e_helpers import place_caret, plain_text, press_caret, type_chars
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QKeyEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGroupBox,
    QLineEdit,
    QPushButton,
    QWidget,
)

from solidwriting.ui.dialog_shell import ColorButton
from solidwriting.ui.native_theme import ThemeName
from solidwriting.ui.paragraph_dialog import (
    EDGES,
    STYLES,
    ParagraphDialogCallbacks,
    ParagraphDialogHandle,
    ParagraphDialogInit,
    show_paragraph_dialog,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

#: The section titles.
SECTION_TITLES = ("Borders", "Shading (fill)", "Spacing && line breaks")


FLAG_KEYS = (
    "contextual_spacing",
    "widow_control",
    "mirror_indents",
    "suppress_line_numbers",
    "adjust_right_ind",
)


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


def _open(theme: ThemeName = "light") -> ParagraphDialogHandle:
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


def _escape(handle: ParagraphDialogHandle) -> None:
    """One Escape keypress to the dialog."""
    QApplication.sendEvent(
        handle.dialog,
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
    )


def test_every_documented_close_path_releases_the_surface() -> None:
    """Esc, ×, Cancel, OK and a second trigger all close AND release (L-6b).

    Each path is a fresh dialog: the surface stack must be empty afterwards,
    which is exactly what "the app stops accepting input" looked like when a
    path leaked its registration.
    """
    # Esc → surface_manager.handle_escape
    h = _open()
    h.dialog.show()
    _escape(h)
    assert not has_open_surface(), "Esc leaked the surface"
    assert not h.dialog.isVisible(), "Esc left the dialog on screen"

    # × runs the native title-bar close, which calls the window-close
    # callback; the in-dialog × button is inactive
    h = _open()
    h.dialog.show()
    h.dialog.close()
    assert not has_open_surface(), "× leaked the surface"

    # Cancel closes through the shell
    h = _open()
    h.dialog.show()
    h.cancel.click()
    assert not has_open_surface(), "Cancel leaked the surface"

    # OK → cb.apply then handle.close
    h = _open()
    h.dialog.show()
    h.ok.click()
    assert not has_open_surface(), "OK leaked the surface"

    # Repeated closes are idempotent.
    h = _open()
    h.dialog.show()
    h.close()
    h.close()
    assert not has_open_surface(), "a repeated close broke the stack"


def test_a_raw_window_close_releases_the_surface_too() -> None:
    """L-6b - the taskbar-style kill the user resorted to must clean up.

    ``QWidget.close()`` (Alt+F4, taskbar, ``destroy``) bypassed the shell's
    ``close()`` closure entirely, so the managed surface stayed registered and
    the next Escape/exclusivity check hit a dead entry. ``_ShellDialog.
    closeEvent`` now forwards to that closure.
    """
    handle = _open()
    handle.dialog.show()
    assert has_open_surface()
    handle.dialog.close()  # the raw OS close, NOT shell.close()
    assert not has_open_surface(), "the raw window close leaked the surface"
    assert not handle.dialog.isVisible()

    # …and a follow-up shell close stays a no-op rather than double-releasing.
    handle.close()
    assert not has_open_surface()


def test_the_dialog_keeps_the_native_frame_shell_contract() -> None:
    """L-6b - a native window frame, still not a modal ``exec``.

    The OS owns the window chrome (minimize/maximize/close); the shell stays
    modeless and Escape-wired (``dialog_watch`` quarantine pins the ``exec``
    paths).
    """
    handle = _open()
    assert not (handle.dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert handle.dialog.property("role") == "dialog"
    # NATIVE TITLE BAR: the window name rides the native title bar now.
    assert handle.shell.title_el is None
    assert handle.dialog.windowTitle() == "Paragraph"
    assert handle.dialog.isModal() is False
    handle.close()
    assert not has_open_surface()


def test_the_editor_accepts_typing_after_the_paragraph_dialog_closes(
    build: Any,
) -> None:
    """L-6b - NO post-close inertness, verified with real interaction.

    Open from the ribbon, close through the path the user gave up on (the raw
    window close), then type into the document and run a second ribbon command:
    both must land, which is the exact "cannot click, cannot type" symptom.
    """
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 5)
    ribbon = editor._ribbon_ctl

    ribbon.items_by_id["home.paragraph.borders-shading"].run()
    handle = ribbon._para_dlg
    assert handle is not None and handle.dialog.isVisible(), "the dialog did not open"

    handle.dialog.close()  # the raw close the user fell back on
    assert not has_open_surface(), "the raw close leaked the surface"

    before = plain_text(editor)
    type_chars(editor, "XY")
    assert plain_text(editor) == before[:5] + "XY" + before[5:], "typing is dead after close"

    # A second ribbon command must still dispatch (no inert ribbon either).
    ribbon.items_by_id["home.paragraph.borders-shading"].run()
    handle2 = ribbon._para_dlg
    assert handle2 is not None and handle2.dialog.isVisible(), "the ribbon is inert"
    handle2.close()
    assert not has_open_surface()


def test_the_sections_are_native_qgroupboxes_carrying_the_expected_titles() -> None:
    """The sections are native qgroupboxes carrying the titles."""
    handle = _open()
    groups = handle.dialog.findChildren(QGroupBox)
    assert [g.title() for g in groups] == list(SECTION_TITLES)
    # The group boxes ARE the body children (still exactly three sections).
    assert handle.shell.body_layout.count() == 3
    assert [handle.shell.body_layout.itemAt(i).widget() for i in range(3)] == groups
    handle.close()


def test_every_reference_option_is_still_exposed_in_native_widgets() -> None:
    """Every option is still exposed in native widgets."""
    handle = _open()

    # - colour / width / style / preview.
    assert isinstance(handle.color_btn, ColorButton)  # <input type=color> stand-in
    assert isinstance(handle.width_in, QLineEdit)
    assert isinstance(handle.style_sel, QComboBox)
    assert [handle.style_sel.itemText(i) for i in range(handle.style_sel.count())] == [
        s[0].upper() + s[1:] for s in STYLES
    ]
    assert isinstance(handle.preview_box, QFrame)

    # - the five per-edge toggles.
    assert set(handle.edge_boxes) == set(EDGES)
    assert all(isinstance(box, QCheckBox) for box in handle.edge_boxes.values())

    # - Fill toggle + its own swatch.
    assert isinstance(handle.fill_toggle, QCheckBox)
    assert isinstance(handle.fill_btn, ColorButton)

    # - rule select + the two numeric fields (one visible at a time).
    assert isinstance(handle.rule_sel, QComboBox)
    assert [handle.rule_sel.itemData(i) for i in range(handle.rule_sel.count())] == [
        "auto",
        "atLeast",
        "exact",
    ]
    assert isinstance(handle.mult_in, QLineEdit)
    assert isinstance(handle.px_in, QLineEdit)

    # - vertical alignment.
    assert isinstance(handle.va_sel, QComboBox)
    assert [handle.va_sel.itemData(i) for i in range(handle.va_sel.count())] == [
        "baseline",
        "top",
        "center",
        "bottom",
    ]


    assert set(handle.flags) == set(FLAG_KEYS)
    assert all(isinstance(box, QCheckBox) for box in handle.flags.values())

    # - Cancel / OK.
    assert isinstance(handle.cancel, QPushButton)
    assert isinstance(handle.ok, QPushButton)
    assert (handle.cancel.text(), handle.ok.text()) == ("Cancel", "OK")

    handle.close()
    assert not has_open_surface()


def test_the_group_box_chrome_is_themed_for_both_theme_names() -> None:
    """L-6c - the native section frames carry light AND dark chrome.
    A palette role carries the section-title ink (``WindowText``) and the
    frame border (``Light``/``Mid``/``Dark``), chosen per theme - a
    widget-level stylesheet is not involved."""
    for theme, title_ink, border in (
        ("light", "#52525b", "#d4d4d8"),
        ("dark", "#b0b7c3", "#3c4049"),
    ):
        handle = _open(theme)
        boxes = handle.dialog.findChildren(QGroupBox)
        assert [g.title() for g in boxes] == list(SECTION_TITLES)
        assert boxes, "no group boxes in the dialog"
        for box in boxes:
            assert box.styleSheet() == "", f"{theme}: a section wears a sheet"
            assert _hex(box, QPalette.ColorRole.WindowText) == title_ink
            assert _hex(box, QPalette.ColorRole.Light) == border
            assert _hex(box, QPalette.ColorRole.Mid) == border
            assert _hex(box, QPalette.ColorRole.Dark) == border
        handle.close()


def test_the_group_box_title_renders_on_a_ground_matching_the_theme() -> None:
    """L-6c - rendered pixels: the native section frame follows the theme.

    The 200×22 title strip of the first group box must be bright-on-light in
    light mode and dark-on-dark in dark mode, with the title glyphs present in
    the opposite half (probe baselines: light mid≈196, dark mid≈196).
    """
    for theme, ground_is_dark in (("light", False), ("dark", True)):
        handle = _open(theme)
        box = handle.dialog.findChildren(QGroupBox)[0]
        top = box.mapTo(handle.dialog, QPoint(0, 0))
        image = handle.dialog.grab().toImage()
        total = dark = bright = mid = 0
        for y in range(top.y(), top.y() + 22):
            for x in range(top.x(), top.x() + min(200, box.width())):
                if 0 <= x < image.width() and 0 <= y < image.height():
                    value = image.pixelColor(x, y).lightness()
                    total += 1
                    if value < 80:
                        dark += 1
                    elif value > 200:
                        bright += 1
                    else:
                        mid += 1
        assert total > 0, f"{theme}: the group title strip rendered no pixels"
        ground = dark if ground_is_dark else bright
        other = bright if ground_is_dark else dark
        assert ground > total // 2, f"{theme}: ground not as themed ({dark}/{bright}/{mid})"
        assert other == 0, f"{theme}: unexpected opposite-ground pixels ({other})"
        assert mid > 50, f"{theme}: title glyphs missing ({mid} mid pixels)"
        handle.close()


def test_dialog_exclusivity_still_applies_to_the_native_dialog() -> None:
    """L-6b - opening a second dialog evicts this one (surfaceManager )."""
    first = _open()
    first.dialog.show()
    second = _open()
    second.dialog.show()
    assert not first.dialog.isVisible(), "dialog exclusivity lost"
    assert has_open_surface()
    second.close()
    assert not has_open_surface()
