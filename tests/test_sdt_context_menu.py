# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The caret context menu carries the content-control group."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, SECTION, place_caret, press_caret
from e2e_helpers import build as build

from solidwriting.model.document import Document, Paragraph, Run
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.model.text import text_of_runs
from solidwriting.ui.context_menu import MenuItem, MenuSubmenu
from solidwriting.ui.format_context_menu import (
    caret_context_entries,
    context_menu_entries,
)

_CHECK = replace(CHAR, sdt_path=("cb",))
_DROP = replace(CHAR, sdt_path=("dd",))
_LOCK = replace(CHAR, sdt_path=("lk",))


def menu_doc() -> Document:
    """``"b"·plain·"d"·"g"·"f"·"z"`` - a check box at 0-1, a drop-down at 6-7 and
    a LOCKED plain-text control at 8-9, with plain text between them."""
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(
                    Run(text="b", style=_CHECK),
                    Run(text="plain", style=CHAR),
                    Run(text="d", style=_DROP),
                    Run(text="g", style=CHAR),
                    Run(text="f", style=_LOCK),
                    Run(text="z", style=CHAR),
                ),
                style=PARA,
            ),
        ),
        sdts={
            "cb": SdtProps(type="checkbox", checked=False),
            "dd": SdtProps(
                type="dropDown",
                list_items=(
                    SdtListItem(display="Yes", value="Yes"),
                    SdtListItem(display="No", value="No"),
                ),
            ),
            "lk": SdtProps(type="plainText", lock_control=True),
        },
    )


def _at(editor: Any, offset: int) -> list[Any]:
    place_caret(editor, "p0", offset)
    return caret_context_entries(editor)


def _labels(entries: list[Any]) -> list[str]:
    return [getattr(e, "label", "sep") for e in entries]


def _entry(entries: list[Any], label: str) -> MenuItem:
    for e in entries:
        if isinstance(e, MenuItem) and e.label == label:
            return e
    raise AssertionError(f"no row {label!r} in {_labels(entries)}")


def _content(editor: Any) -> str:
    return text_of_runs(editor.runtime.doc.blocks[0].runs)


# ===========================================================================
# the rows themselves
# ===========================================================================


def test_the_caret_menu_offers_toggle_properties_and_remove_inside_a_control(
    build: Any,
) -> None:
    """The caret menu offers toggle properties and remove inside a control."""
    editor = build(doc=menu_doc())
    press_caret(editor)

    entries = _at(editor, 1)  # the check box occupies offsets 0-1

    assert [e.kind for e in entries] == ["sep", "item", "item", "item"]
    assert _labels(entries)[1:] == [
        "Toggle Check Box",
        "Properties & Edit Content…",
        "Remove Content Control",
    ]
    assert "Choose Item" not in _labels(entries)  #: checkbox only


def test_the_caret_menu_offers_a_choose_item_submenu_for_a_drop_down(
    build: Any,
) -> None:
    """The caret menu offers a choose item submenu for a drop down."""
    editor = build(doc=menu_doc())
    press_caret(editor)

    entries = _at(editor, 7)  # just past the drop-down run (6-7)
    labels = _labels(entries)

    assert "Toggle Check Box" not in labels
    chooser = next(e for e in entries if isinstance(e, MenuSubmenu))
    assert chooser.label == "Choose Item"
    assert [item.label for item in chooser.items] == ["Yes", "No"]
    assert "Properties & Edit Content…" in labels
    assert "Remove Content Control" in labels


def test_a_locked_control_keeps_properties_but_drops_remove(build: Any) -> None:
    """A locked control keeps properties but drops remove."""
    editor = build(doc=menu_doc())
    press_caret(editor)

    entries = _at(editor, 9)  # the locked control occupies offsets 8-9
    labels = _labels(entries)

    assert "Remove Content Control" not in labels
    assert "Properties & Edit Content…" in labels


def test_a_plain_caret_never_advertises_content_control_actions(
    build: Any,
) -> None:
    """A plain caret never advertises content control actions."""
    editor = build(doc=menu_doc())
    press_caret(editor)

    assert _at(editor, 3) == []  # between the controls: no group at all
    assembled = context_menu_entries(editor)
    labels = [getattr(e, "label", None) for e in assembled]
    assert "Toggle Check Box" not in labels
    assert "Remove Content Control" not in labels
    assert "Choose Item" not in labels
    assert "Insert Hyperlink\u2026" in labels
    assert labels[-1] == "Comment"


# ===========================================================================
# ordering + the toggle row's effect
# ===========================================================================


def test_the_content_control_group_sits_before_the_format_group(
    build: Any,
) -> None:
    """The content control group sits before the format group."""
    editor = build(doc=menu_doc())
    press_caret(editor)
    place_caret(editor, "p0", 1)

    entries = context_menu_entries(editor)

    assert _labels(entries)[0:3] == ["Cut", "Copy", "Paste"]
    assert entries[3].kind == "sep"  # the clipboard group separator
    assert entries[4].kind == "sep"  # the caret group's own separator
    assert _labels(entries)[5:8] == [
        "Toggle Check Box",
        "Properties & Edit Content…",
        "Remove Content Control",
    ]
    assert entries[8].kind == "sep"  # the group separator context_menu_entries adds
    tail_labels = [getattr(e, "label", None) for e in entries[9:]]
    assert "Font\u2026" in tail_labels
    assert "Formatting" in tail_labels
    assert "Insert Hyperlink\u2026" in tail_labels
    assert tail_labels[-1] == "Comment"


def test_the_toggle_row_really_toggles_the_check_box(build: Any) -> None:
    """The row is wired to ``toggle_sdt_checkbox`` - pressing it flips the
    document's own ``checked`` flag and swaps the glyph, no dialog in between."""
    editor = build(doc=menu_doc())
    press_caret(editor)
    place_caret(editor, "p0", 1)
    assert editor.runtime.doc.sdts["cb"].checked is False

    entries = caret_context_entries(editor)
    _entry(entries, "Toggle Check Box").on_click()

    assert editor.runtime.doc.sdts["cb"].checked is True
    assert _content(editor).startswith("\N{BALLOT BOX WITH CHECK}")
