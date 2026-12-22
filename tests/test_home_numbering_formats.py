# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The numbered-list caret menu and its number formats.

The caret menu lets a list's item numbers be formatted along with its
bullets."""

from __future__ import annotations

from typing import Any

from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export)
)
from e2e_helpers import (
    doc_of,
    place_caret,
    press_caret,
)
from PySide6.QtWidgets import QAbstractButton, QApplication, QPushButton

from solidwriting.model.lists import marker_text
from solidwriting.ui.surface_manager import has_open_surface

NUMBER_FORMATS = (
    "1.   Decimal",
    "1)   Decimal, parenthesis",
    "a.   Lower letter",
    "A.   Upper letter",
    "i.   Lower roman",
    "I.   Upper roman",
)

BULLET_GLYPHS = (
    "\u2022   Filled circle",
    "\u25e6   Hollow circle",
    "\u25aa   Filled square",
    "\u2013   Dash",
    "\u27a4   Arrow",
)

NUMBERING_TITLE = "Numbered list"
BULLETS_TITLE = "Bulleted list"


# --- helpers ----------------------------------------------------------------


def _split_button(
    editor: Any, title_prefix: str, qapp: Any
) -> tuple[Any, list[QPushButton]]:
    """Open a ``listSplit`` caret picker and return (its node, the row buttons).

    The caret is the 14px "… - choose style" button inside the registered
    wrapper (``ribbon_commands.py`` - ``list_split``); clicking it opens the
    shared ``_Popover`` menu.
    """
    editor.ribbon.button("home").click()
    node = next(
        n
        for n in editor._ribbon_ctl.items_by_id.values()
        if (n.title or "").startswith(title_prefix)
    )
    caret = next(
        b
        for b in node.widget.findChildren(QAbstractButton)
        if "choose style" in (b.toolTip() or "")
    )
    caret.click()
    qapp.processEvents()
    rows = _menu_rows()
    assert rows, "the caret opened no menu"
    return node, rows


def _visible_popover() -> Any | None:
    """The currently visible ``_Popover`` (ribbon caret menu), if any.

    ``_Popover`` instances come from ``ribbon_commands.open_pop`` and are
    deliberately NOT managed surfaces - ``surface_manager.has_open_surface()``
    stays False while one is on screen - so visibility is checked directly.
    """
    for top in reversed(QApplication.topLevelWidgets()):
        if type(top).__name__ == "_Popover" and top.isVisible():
            return top
    return None


def _menu_rows() -> list[QPushButton]:
    """Every row button of the visible ``_Popover`` menu (newest first)."""
    pop = _visible_popover()
    return [] if pop is None else pop.findChildren(QPushButton)


def _labels(rows: list[QPushButton]) -> tuple[str, ...]:
    """Row labels with the menu's check-mark/indent prefix stripped off."""
    return tuple(row.text().strip() for row in rows)


def _click(rows: list[QPushButton], label: str, qapp: Any) -> None:
    """Click the row carrying ``label`` (the row closes the popover itself)."""
    for row in rows:
        if row.text().strip() == label:
            row.click()
            qapp.processEvents()
            return
    raise AssertionError(f"no menu row for {label!r}: {_labels(rows)}")


def _list_ref(editor: Any) -> tuple[str, int] | None:
    ref = editor.runtime.doc.blocks[0].style.list
    return None if ref is None else (ref.list_id, ref.level)


def _face_click(editor: Any, title_prefix: str) -> Any:
    """Face click."""
    editor.ribbon.button("home").click()
    node = next(
        n
        for n in editor._ribbon_ctl.items_by_id.values()
        if (n.title or "").startswith(title_prefix)
    )
    node.run()
    return node


# --- tests ------------------------------------------------------------------


def test_the_numbering_caret_menu_lists_every_number_format(
    build: Any, qapp: Any
) -> None:
    """The numbering caret menu lists every number format."""
    editor = build(doc=doc_of("first item", "second"))
    press_caret(editor)
    place_caret(editor, "p0", 0)

    _, rows = _split_button(editor, NUMBERING_TITLE, qapp)
    assert len(rows) == len(NUMBER_FORMATS), _labels(rows)
    assert _labels(rows) == NUMBER_FORMATS, _labels(rows)
    # A ribbon caret menu is a ``_Popover`` from ``open_pop`` - NOT a managed
    # surface - so it is asserted visible directly (see ``_visible_popover``).
    assert _visible_popover() is not None, "the picker is not on screen"
    editor._ribbon_ctl.close_pop()
    assert _visible_popover() is None, "the picker leaked a popover"
    editor.destroy()
    editor.window.hide()


def test_picking_lower_roman_from_the_numbering_menu_renumbers_the_paragraph(
    build: Any, qapp: Any
) -> None:
    """Picking lower roman from the numbering menu renumbers the paragraph."""
    editor = build(doc=doc_of("first item", "second"))
    press_caret(editor)
    place_caret(editor, "p0", 0)

    _face_click(editor, NUMBERING_TITLE)
    assert _list_ref(editor) == ("numbers", 0), "the face did not apply decimal numbering"

    _, rows = _split_button(editor, NUMBERING_TITLE, qapp)
    _click(rows, "i.   Lower roman", qapp)
    assert has_open_surface() is False, "the pick left the popover open"

    assert _list_ref(editor) == ("numbers-lroman", 0), "the pick changed no list ref"
    definition = (editor.runtime.doc.lists or {}).get("numbers-lroman")
    assert definition is not None, "the picked format created no definition"
    assert definition.levels[0].format == "lowerRoman", definition.levels[0]
    assert marker_text(definition, 0, (1,)) == "i."
    assert marker_text(definition, 0, (4,)) == "iv."
    editor.destroy()
    editor.window.hide()


def test_the_bullets_caret_menu_lists_the_five_bullet_glyphs(build: Any, qapp: Any) -> None:
    """The bullets caret menu lists the five bullet glyphs."""
    editor = build(doc=doc_of("first item", "second"))
    press_caret(editor)
    place_caret(editor, "p0", 0)

    _, rows = _split_button(editor, BULLETS_TITLE, qapp)
    assert _labels(rows) == BULLET_GLYPHS, _labels(rows)
    editor._ribbon_ctl.close_pop()
    assert has_open_surface() is False, "the picker leaked a surface"
    editor.destroy()
    editor.window.hide()


def test_the_numbered_list_face_button_applies_the_default_numbering(
    build: Any,
) -> None:
    """The numbered list face button applies the default numbering."""
    editor = build(doc=doc_of("first item", "second"))
    press_caret(editor)
    place_caret(editor, "p0", 0)

    node = _face_click(editor, NUMBERING_TITLE)
    assert _list_ref(editor) == ("numbers", 0), "the face applied nothing"
    assert (editor.runtime.doc.lists or {}).get("numbers") is not None, "no definition"

    editor._ribbon_ctl.sync_toolbar()
    face = node.widget.findChildren(QAbstractButton)[0]
    # ``listSplit`` faces are never checkable: their pressed state rides the
    # ``active`` boolean property that ``sync_toolbar`` toggles.
    active = face.property("active") is True
    assert active, "the numbered-list face did not light up (active=False)"
    editor.destroy()
    editor.window.hide()
