# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the Home-tab Font group: the typed family and the size box.

Both controls were originally limited:

Harness: session ``qapp`` (tests/conftest.py), offscreen, no event loop, no
clipboard; the one focus-guard test shows the shell (the fixture hides it again
on teardown)."""

from __future__ import annotations

import warnings
from typing import Any

from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export; ruff-safe)
)
from e2e_helpers import place_caret, press_caret
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QComboBox

from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import style_at_runs
from solidwriting.model.units import pt_to_px
from solidwriting.ui.ribbon_commands import SIZE_PRESETS

TS_FONT_LABELS = (
    "Calibri (Carlito)",
    "Cambria (Caladea)",
    "Georgia (Gelasio)",
    "Arial (Arimo)",
    "Times New Roman",
    "Verdana (DejaVu Sans)",
    "Consolas (Cousine)",
    "Courier New (Cousine)",
)


TS_SIZE_PRESETS = (8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 36, 48, 72)


def _font_combo(editor: Any) -> QComboBox:
    """The registered ``home.font.font-family`` widget."""
    node = editor._ribbon_ctl.items_by_id["home.font.font-family"]
    widget = node.widget
    assert isinstance(widget, QComboBox)
    return widget


def _size_combo(editor: Any) -> QComboBox:
    """The registered ``home.font.font-size`` widget is a real editor, not a caret."""
    node = editor._ribbon_ctl.items_by_id["home.font.font-size"]
    widget = node.widget
    assert isinstance(widget, QComboBox)
    return widget


def _type_family(editor: Any, text: str) -> None:
    """Put text in the family field and finish the edit (a typed entry)."""
    edit = _font_combo(editor).lineEdit()
    assert edit is not None
    edit.setText(text)
    edit.editingFinished.emit()


# --------------------------------------------------------------------------- #
# Registration ( / / )
# --------------------------------------------------------------------------- #


def test_the_font_group_registers_the_expected_font_ids(build: Any) -> None:
    """``ribSlug`` derives the ids from the titles, so a rename here would break
    the command table and the palette - the titles are pinned as-is."""
    items = build()._ribbon_ctl.items_by_id
    family = items["home.font.font-family"]
    size = items["home.font.font-size"]
    grow = items["home.font.grow-font"]
    shrink = items["home.font.shrink-font"]

    assert family.title == "Font family" and family.is_button is False
    assert size.title == "Font size (pt)" and size.is_button is False
    assert grow.title == "Grow font" and grow.is_button is True
    assert shrink.title == "Shrink font" and shrink.is_button is True
    # Both selects are controls a user can drive, not dead registrations.
    assert family.widget is not None and size.widget is not None
    assert isinstance(family.widget, QComboBox)
    assert isinstance(size.widget, QComboBox)


# --------------------------------------------------------------------------- #
# The family field
# --------------------------------------------------------------------------- #


def test_the_font_family_combo_is_editable_so_any_family_can_be_typed(
    build: Any,
) -> None:
    """The combo accepts free text (``InsertPolicy.NoInsert`` keeps the
    bundled list intact while a typed family rides in the line edit)."""
    combo = _font_combo(build())

    assert combo.isEditable() is True
    assert combo.insertPolicy() == QComboBox.InsertPolicy.NoInsert
    assert combo.lineEdit() is not None
    assert combo.lineEdit().placeholderText() == "Font family"
    labels = tuple(combo.itemText(i) for i in range(combo.count()))
    # First 5 rows are the Theme Fonts section (header, Headings, Body, sep, All Fonts header).
    offset = 5
    assert labels[0] == "Theme Fonts"
    assert labels[4] == "All Fonts"
    assert labels[offset : offset + len(TS_FONT_LABELS)] == TS_FONT_LABELS
    # The tail is the installed system families (OOXML's own behaviour).
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        _system = QFontDatabase().families()
    system = tuple(f for f in _system if f and f not in TS_FONT_LABELS)
    assert labels[offset + len(TS_FONT_LABELS) :] == system
    for i in range(offset, offset + len(TS_FONT_LABELS)):
        assert combo.itemData(i) != combo.itemText(i)  # stack vs label
        assert str(combo.itemData(i)).endswith(("sans-serif", "serif", "monospace"))


def test_typing_an_unknown_font_family_applies_it_verbatim(build: Any) -> None:
    """A family absent from the drop-down reaches ``set_char_style``."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)

    _type_family(editor, "Optima, serif")

    assert editor.runtime.pending_style == {"font_family": "Optima, serif"}
    assert editor.current_format().font_family == "Optima, serif"
    combo = _font_combo(editor)
    assert combo.currentText() == "Optima, serif"
    assert "Optima, serif" not in [
        combo.itemText(i) for i in range(combo.count())
    ], "NoInsert let a typed item in"


def test_picking_a_family_from_the_dropdown_applies_its_stored_value(
    build: Any,
) -> None:
    """the drop-down path writes ``itemData``, never the label.

The user sees ``Arial (Arimo)``; the document must get ``Arial, sans-
    serif``, or the run would be styled with a display name no font matches."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    combo = _font_combo(editor)

    combo.setCurrentIndex(combo.findText("Arial (Arimo)"))  # fires currentIndexChanged

    assert editor.runtime.pending_style == {"font_family": "Arial, sans-serif"}
    assert editor.current_format().font_family == "Arial, sans-serif"
    assert combo.currentText() == "Arial (Arimo)"  # the label stays visible


def test_re_entering_the_family_already_in_force_is_a_noop(build: Any) -> None:
    """Re-applying the family in force dispatches NOTHING (no
    ``pending_style``, no announce) - re-typing the name you see must not add
    an undo step or steal focus. A DIFFERENT family in the same breath does
    apply, which is what keeps the no-op from passing vacuously.
    """
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)  # the suite doc's run is Georgia
    assert editor.current_format().font_family == "Georgia"

    _type_family(editor, "Georgia")
    assert editor.runtime.pending_style is None, "the in-force family staged a patch"
    assert _font_combo(editor).currentText() == "Georgia"

    _type_family(editor, "Verdana, sans-serif")
    assert editor.runtime.pending_style == {"font_family": "Verdana, sans-serif"}


def test_sync_toolbar_seeds_a_family_the_dropdown_does_not_list(build: Any) -> None:
    """The field always shows what the caret is set to."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    combo = _font_combo(editor)
    combo.lineEdit().setText("STALE")

    editor.set_char_style({"font_family": "Optima, serif"})
    editor._ribbon_ctl.sync_toolbar()
    assert combo.currentText() == "Optima, serif"  # seeded, not left stale
    assert "Optima, serif" not in [
        combo.itemText(i) for i in range(combo.count())
    ], "sync must not insert the seeded family"

    editor.set_char_style({"font_family": "Arial, sans-serif"})
    editor._ribbon_ctl.sync_toolbar()
    assert combo.currentIndex() == combo.findData("Arial, sans-serif")  
    assert combo.currentText() == "Arial (Arimo)"


def test_sync_toolbar_leaves_a_font_field_the_user_is_typing_alone(
    build: Any, qapp: Any
) -> None:
    """A focused font field is left alone by ``sync_toolbar``.

    First the control: with the field unfocused ``sync_toolbar`` DOES write
    the caret's family over whatever is in the box (so the assertion below is
    about focus, not about sync being inert). Then, with the field focused, a
    half-typed family survives a sync triggered from elsewhere in the shell."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    combo = _font_combo(editor)
    edit = combo.lineEdit()
    assert edit is not None

    # Control - unfocused: sync overwrites the box.
    edit.setText("STALE")
    editor._ribbon_ctl.sync_toolbar()
    assert edit.text() == "Georgia"

    # The guard: focused ⇒ sync keeps the half-typed text.
    editor.window.show()
    editor.window.activateWindow()
    qapp.processEvents()
    edit.setFocus()
    qapp.processEvents()
    assert edit.hasFocus() is True  # offscreen focus needs the shell up

    edit.setText("Optima")
    editor._ribbon_ctl.sync_toolbar()
    assert edit.text() == "Optima", "sync clobbered the field being typed into"

    # Hand focus back without firing ``editingFinished`` into a dying shell.
    edit.blockSignals(True)
    edit.clearFocus()
    edit.blockSignals(False)


# --------------------------------------------------------------------------- #
# The size box
# --------------------------------------------------------------------------- #


def test_the_size_box_lists_the_expected_preset_scale(build: Any) -> None:
    """The size box lists the preset scale."""
    editor = build()
    combo = _size_combo(editor)
    node = editor._ribbon_ctl.items_by_id["home.font.font-size"]

    assert node.is_button is False
    assert combo.isEditable() is True
    assert combo.insertPolicy() == QComboBox.InsertPolicy.NoInsert
    assert combo.count() == len(TS_SIZE_PRESETS) == len(SIZE_PRESETS)
    assert tuple(combo.itemText(i) for i in range(combo.count())) == tuple(
        str(p) for p in TS_SIZE_PRESETS
    )
    assert combo.toolTip() == "Font size (pt)"  


def test_typing_a_point_size_commits_it_in_points(build: Any) -> None:
    """1939/ - the field speaks POINTS, the model is px.

24 pt at 96 dpi is 32 px; the patch reaches ``pending_style`` at a caret
    exactly as the family field's does."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    size = _size_combo(editor)
    line = size.lineEdit()
    assert line is not None

    line.setText("24")
    line.editingFinished.emit()

    assert editor.runtime.pending_style == {"font_size_px": pt_to_px(24)}
    assert pt_to_px(24) == 32.0
    assert editor.current_format().font_size_px == 32.0


def test_picking_a_preset_from_the_size_list_commits_it(build: Any) -> None:
    """a preset click writes the picked point size.

Qt emits ``activated`` only for a real user pick (a programmatic
    ``setCurrentIndex`` does NOT - probe-verified), so the explicit
    ``activated.emit`` stands in for the click on the popup item."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    size = _size_combo(editor)

    index = size.findText("18")
    assert index >= 0
    size.setCurrentIndex(index)
    size.activated.emit(index)

    assert editor.runtime.pending_style == {"font_size_px": pt_to_px(18)}
    assert pt_to_px(18) == 24.0


def test_the_grow_and_shrink_buttons_read_a_plus_and_a_minus(build: Any) -> None:
    """The grow and shrink buttons read a plus and a minus."""
    items = build()._ribbon_ctl.items_by_id
    grow = items["home.font.grow-font"]
    shrink = items["home.font.shrink-font"]

    assert grow.widget is not None and shrink.widget is not None
    assert grow.widget.text() == "A+"  # type: ignore[attr-defined]
    assert shrink.widget.text() == "A−"  # U+2212 MINUS SIGN, as in
    assert grow.widget.toolTip() == "Grow font"  # type: ignore[attr-defined]
    assert shrink.widget.toolTip() == "Shrink font"  # type: ignore[attr-defined]
    assert grow.widget.accessibleName() == "Grow font"  # type: ignore[attr-defined]
    assert shrink.widget.accessibleName() == "Shrink font"  # type: ignore[attr-defined]


def test_grow_font_adds_one_point_and_shrink_takes_one_away(build: Any) -> None:
    """``setSizePt(curPt ± 1)`` around the SELECTION's size.

16 px is 12 pt: grow lands on 13 pt (17.333… px, the model's unrounded
    4/3 scale) and shrink walks straight back to 16 px. The size box follows
because the dispatch re-notifies the ribbon (``sync_toolbar`` )."""
    editor = build()
    press_caret(editor)
    # A RANGE so the runs actually change, not just the typing style.
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    runs = editor.runtime.doc.blocks[0].runs
    assert style_at_runs(runs, 0).font_size_px == 16

    items = editor._ribbon_ctl.items_by_id
    items["home.font.grow-font"].run()
    runs = editor.runtime.doc.blocks[0].runs  # the dispatch swapped the block in
    assert style_at_runs(runs, 0).font_size_px == pt_to_px(13)
    assert _size_combo(editor).currentText() == "13"

    items["home.font.shrink-font"].run()
    runs = editor.runtime.doc.blocks[0].runs
    assert style_at_runs(runs, 0).font_size_px == 16
    assert _size_combo(editor).currentText() == "12"


def test_a_size_typo_is_ignored_and_an_out_of_range_size_is_clamped(
    build: Any,
) -> None:
    """The clamp is the MODEL's: 6 px floor, 96 px ceiling - so a typed 9999 pt
    becomes 96 px (72 pt) and a typed 1 pt becomes 6 px (4.5 pt)."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 2)
    line = _size_combo(editor).lineEdit()
    assert line is not None

    def commit(text: str) -> None:
        line.setText(text)
        line.editingFinished.emit()

    commit("")
    assert editor.runtime.pending_style is None, "a blank size dispatched"

    commit("abc")
    assert editor.runtime.pending_style is None, "a NaN size dispatched"

    commit("9999")
    assert editor.current_format().font_size_px == 96.0

    commit("1")
    assert editor.current_format().font_size_px == 6.0
