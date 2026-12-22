# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.field_constructor - the insert/edit field modal.

- ``TYPES`` / ``NUM_FMTS`` / ``IF_OPS`` / preset tables - the inactive stylesheet, now carried
by widget palettes - shell options, ``editing`` → "Edit field"/"Insert field" - type picker,
form host, the preview column - the four per-type form builders (numFmt / date / if / ref) -
``rebuildForm`` - ``resultRuns`` samples - ``refresh`` - preview text, the per-type note, the
no-target Apply - wiring: type picker disabled while editing, Cancel/Insert/Apply
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import pytest
from PySide6.QtGui import QFont, QPalette
from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QPushButton, QWidget

from solidwriting.model.document import (
    CharStyle,
    FieldSpecDate,
    FieldSpecIf,
    FieldSpecNumPages,
    FieldSpecPage,
    FieldSpecPageRef,
    FieldSpecRef,
    FieldSpecTime,
    Run,
)
from solidwriting.ui.field_constructor import (
    FIELD_TYPES,
    IF_OPS,
    NUM_FMTS,
    TIME_PRESETS,
    FieldConstructorHandle,
    FieldConstructorOptions,
    show_field_constructor,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

#: ``now?: Date`` - Tuesday 2026-06-16 14:09:07 (test_field_eval's NOW).
_NOW = datetime(2026, 6, 16, 14, 9, 7)

#: ``baseStyle`` - the style the preview runs carry.
_BASE = CharStyle(
    font_family="Arial",
    font_size_px=13.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)

_BOOKMARKS = ("Alpha", "Beta")


# --- test scaffolding --------------------------------------------------------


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


def _open(
    *,
    initial: Any = None,
    bookmarks: tuple[str, ...] = _BOOKMARKS,
    render_result: Callable[[QWidget, tuple[Run, ...]], None] | None = None,
    on_close: Callable[[], None] | None = None,
) -> tuple[FieldConstructorHandle, list[Any]]:
    """Open the dialog with a recorded ``on_apply`` and a fixed clock."""
    applied: list[Any] = []
    handle = show_field_constructor(
        FieldConstructorOptions(
            base_style=_BASE,
            on_apply=applied.append,
            initial=initial,
            bookmarks=bookmarks,
            now=_NOW,
            render_result=render_result,
            on_close=on_close,
        )
    )
    return handle, applied


def _find(handle: FieldConstructorHandle, name: str) -> QWidget:
    """Find a widget by its object name."""
    for w in handle.dialog.findChildren(QWidget):
        if w.objectName() == name:
            return w
    raise AssertionError(f"{name} not built")


def _switch(handle: FieldConstructorHandle, value: str) -> None:
    """Pick a field type in the type picker ( ``typeSel.value``)."""
    idx = handle.type_sel.findData(value)
    assert idx >= 0, f"{value} not offered"
    handle.type_sel.setCurrentIndex(idx)


# --- constants & palette -----------------------------------------------------


def test_the_dialog_wears_no_stylesheet_and_paints_its_colours_from_the_palette() -> None:
    """The dialog wears no stylesheet and paints its colours from the palette."""
    handle, _applied = _open()
    assert handle.dialog.styleSheet() == ""
    # `.sw-fc-field>label` / `.sw-fc-prev-title` (inactive): #5f6670 light.
    labels = [
        lab
        for lab in handle.dialog.findChildren(QLabel)
        if lab.text() in ("Field type", "Preview")
    ]
    assert labels  # the type field's label and the preview column's heading
    for lab in labels:
        assert lab.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
        assert lab.styleSheet() == ""
    # `.sw-fc-right` (inactive): #fbfbfc fill.
    right = _find(handle, "sw-fc-right")
    assert right.palette().color(QPalette.ColorRole.Window).name() == "#fbfbfc"
    assert right.autoFillBackground() is True
    # `.sw-fc-prev` (inactive): #ffffff page on a #dadce0 border.
    prev = handle.preview
    assert isinstance(prev, QFrame)  # the inactive border needs a frame
    assert prev.palette().color(QPalette.ColorRole.Window).name() == "#ffffff"
    assert prev.palette().color(QPalette.ColorRole.Light).name() == "#dadce0"
    assert prev.palette().color(QPalette.ColorRole.Dark).name() == "#dadce0"
    assert prev.autoFillBackground() is True
    # `.sw-fc-note` (inactive): #5f6670 text.
    assert handle.note.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
    # `.sw-fc-btn.primary`: neutral slate fill, #fff text.
    assert handle.apply.palette().color(QPalette.ColorRole.Button).name() == "#1d4ed8"
    assert handle.apply.palette().color(QPalette.ColorRole.ButtonText).name() == "#ffffff"
    handle.close()


def test_the_dark_theme_paints_the_same_roles_with_the_dark_hexes() -> None:
    """The inactive sheet had no dark rule: the labels take the dark muted twin."""
    handle = show_field_constructor(
        FieldConstructorOptions(
            base_style=_BASE,
            on_apply=lambda _spec: None,
            bookmarks=(),
            now=_NOW,
        ),
        theme="dark",
    )
    assert handle.dialog.styleSheet() == ""
    labels = [
        lab
        for lab in handle.dialog.findChildren(QLabel)
        if lab.text() in ("Field type", "Preview")
    ]
    assert labels
    for lab in labels:
        assert lab.palette().color(QPalette.ColorRole.WindowText).name() == "#b0b7c3"
    # `.sw-fc-right` in the dark half: the theme's dark Base.
    assert (
        _find(handle, "sw-fc-right").palette().color(QPalette.ColorRole.Window).name()
        == "#1e1f22"
    )
    # The page fill and its border do not flip with the theme.
    prev = handle.preview
    assert isinstance(prev, QFrame)
    assert prev.palette().color(QPalette.ColorRole.Window).name() == "#ffffff"
    handle.close()


def test_the_type_table_matches_the_expected_types_literal() -> None:
    """``TYPES`` (value/label pairs, verbatim)."""
    assert [v for v, _ in FIELD_TYPES] == [
        "PAGE",
        "NUMPAGES",
        "DATE",
        "TIME",
        "IF",
        "REF",
        "PAGEREF",
    ]


# --- shell, foot, type picker ------------------------------------------------


def test_the_insert_dialog_starts_on_page_with_the_number_format_form() -> None:
    """Insert mode defaults."""
    handle, _applied = _open()
    # NATIVE TITLE BAR: the window name rides the native title bar now.
    assert handle.shell.title_el is None
    assert handle.dialog.windowTitle() == "Insert field"  
    assert handle.apply.text() == "Insert"  # "Apply" while editing, otherwise "Insert"
    assert handle.cancel.text() == "Cancel"  
    labels = [handle.type_sel.itemText(i) for i in range(handle.type_sel.count())]
    assert labels == [label for _value, label in FIELD_TYPES]  # one option per field type
    assert handle.type_sel.currentData() == "PAGE"  # default is PAGE
    assert handle.type_sel.isEnabled() is True  # - only editing locks it
    assert handle.read() == FieldSpecPage(num_fmt="arabic")  # default number format is arabic
    form = handle.form()
    assert form.num_fmt is not None and form.date_input is None  # mounted
    assert [form.num_fmt.itemText(i) for i in range(form.num_fmt.count())] == [
        label for _value, label in NUM_FMTS
    ]  
    handle.close()


def test_editing_relabels_the_dialog_and_disables_the_type_picker() -> None:
    """``editing`` keeps the field's type."""
    handle, _applied = _open(initial=FieldSpecTime(format="HH:mm"))
    # NATIVE TITLE BAR: the window name rides the native title bar now.
    assert handle.shell.title_el is None
    assert handle.dialog.windowTitle() == "Edit field"  
    assert handle.apply.text() == "Apply"  
    assert handle.type_sel.isEnabled() is False  # ``typeSel.disabled = editing``
    assert handle.type_sel.currentData() == "TIME"  # seeded initial type
    assert handle.read() == FieldSpecTime(format="HH:mm")  # ``format: input.value``
    assert handle.form().date_input is not None  # mounted for DATE/TIME
    handle.close()


def test_the_body_columns_match_the_column_layout() -> None:
    """The left/right columns."""
    handle, _applied = _open()
    assert _find(handle, "sw-fc-left").objectName() == "sw-fc-left"  
    assert _find(handle, "sw-fc-right").objectName() == "sw-fc-right"  
    assert handle.preview.objectName() == "sw-fc-prev"  
    assert handle.preview.minimumHeight() >= 48  # reference ``min-height:48px`` (floor)
    assert _find(handle, "sw-fc-prev-title").objectName() == "sw-fc-prev-title"  
    assert handle.preview_label is not None  # no renderResult
    handle.close()


def test_the_foot_is_cancel_then_apply_inside_the_shell_stretch() -> None:
    """Spacer, Cancel, then the primary button."""
    handle, _applied = _open()
    lay = handle.shell.foot_layout
    widgets = [lay.itemAt(i).widget() for i in range(lay.count())]
    assert len(widgets) == 3  # ``spacer`` + +
    assert widgets[0] is None  
    assert widgets[1] is handle.cancel and widgets[2] is handle.apply
    assert isinstance(handle.cancel, QPushButton) and handle.cancel.text() == "Cancel"  
    assert handle.apply.text() in ("Insert", "Apply")  
    assert handle.apply.property("primary") is True  # primary button
    handle.close()


# --- rebuildForm + the per-type readSpec closures ----------------------------


def test_switching_the_type_rebuilds_the_form_and_the_read_spec() -> None:
    """``rebuildForm`` picks the builder by type."""
    handle, _applied = _open()
    assert handle.read() == FieldSpecPage(num_fmt="arabic")  # PAGE

    _switch(handle, "NUMPAGES")  
    assert handle.read() == FieldSpecNumPages(num_fmt="arabic")
    assert handle.form().num_fmt is not None

    _switch(handle, "DATE")  
    assert handle.read() == FieldSpecDate(format="M/d/yyyy")  # default date format
    assert handle.form().date_input is not None

    _switch(handle, "IF")  # otherwise the IF form
    spec = handle.read()
    assert isinstance(spec, FieldSpecIf) and spec.type == "IF"  
    assert (spec.operand_a, spec.op, spec.operand_b) == ("", "=", "")
    assert spec.true_runs == (Run(text="", style=_BASE),)  # ``{...baseStyle }``
    assert handle.form().if_op is not None

    _switch(handle, "REF")  
    assert handle.read() == FieldSpecRef(bookmark="Alpha")  # - first option
    assert handle.form().bookmark is not None

    _switch(handle, "PAGEREF")
    assert handle.read() == FieldSpecPageRef(bookmark="Alpha")
    handle.close()


def test_rebuild_retires_the_previous_form_widgets() -> None:
    """``replaceChildren``."""
    handle, _applied = _open()
    old_combo = handle.form().num_fmt
    assert old_combo is not None
    _switch(handle, "DATE")
    # ``replaceChildren`` - the old field wrapper leaves the dialog tree …
    assert old_combo not in handle.dialog.findChildren(QComboBox)
    # … and stays alive.
    assert old_combo.count() == len(NUM_FMTS)
    form = handle.form()
    assert form.num_fmt is None and form.date_input is not None
    handle.close()


def test_the_number_format_carries_over_when_the_type_changes() -> None:
    """The seed comes from ``opts.initial``, not the UI."""
    handle, _applied = _open(initial=FieldSpecPage(num_fmt="Roman"))
    assert handle.form().num_fmt is not None
    assert handle.form().num_fmt.currentData() == "Roman"  # ``init.numFmt``
    _switch(handle, "NUMPAGES")
    assert handle.read() == FieldSpecNumPages(num_fmt="Roman")  # still reads ``initial``
    _switch(handle, "DATE")  # the number format not applies …
    _switch(handle, "PAGE")
    assert handle.read() == FieldSpecPage(num_fmt="Roman")  # … but ``initial`` survives
    handle.close()


def test_the_num_fmt_select_reads_back_the_chosen_format() -> None:
    """``readSpec`` returns ``{ type, numFmt: sel.value }``."""
    handle, _applied = _open()
    form = handle.form()
    assert form.num_fmt is not None
    form.num_fmt.setCurrentIndex(form.num_fmt.findData("alpha"))
    assert handle.read() == FieldSpecPage(num_fmt="alpha")  # ``change → refresh``
    _switch(handle, "NUMPAGES")
    assert handle.read() == FieldSpecNumPages(num_fmt="arabic")  # no ``initial``
    handle.close()


# --- dateForm -----------------------------------------------------


def test_the_time_form_defaults_to_a_12_hour_clock_picture() -> None:
    """The time form defaults to a 12 hour clock picture."""
    handle, _applied = _open()
    _switch(handle, "TIME")
    form = handle.form()
    assert form.date_input is not None and form.date_input.text() == "h:mm AM/PM"
    assert [c.text() for c in form.chips] == list(TIME_PRESETS)  
    assert handle.read() == FieldSpecTime(format="h:mm AM/PM")  
    handle.close()


def test_a_date_preset_chip_writes_the_picture_and_refreshes_once() -> None:
    """Chip click sets ``input.value`` then ``refresh``."""
    rendered: list[tuple[str, ...]] = []

    def render(host: QWidget, runs: tuple[Run, ...]) -> None:
        rendered.append(tuple(r.text for r in runs))

    handle, _applied = _open(render_result=render)
    _switch(handle, "DATE")  # - mount the date form
    form = handle.form()
    assert form.date_input is not None
    assert [c.text() for c in form.chips] == [
        "M/d/yyyy",
        "MMMM d, yyyy",
        "dddd, MMMM d, yyyy",
        "yyyy-MM-dd",
    ]  # ``DATE_PRESETS``
    before = len(rendered)  # one render per refresh so far

    # the chip blocks ``textChanged`` and calls ``refresh`` exactly
    # once (assigning ``input.value = p`` fires no input event), so the
    # render count must not double.
    form.chips[3].click()
    assert form.date_input.text() == "yyyy-MM-dd"  # ``input.value = p``
    assert handle.read() == FieldSpecDate(format="yyyy-MM-dd")
    assert rendered[-1] == ("2026-06-16",)  # ``formatFieldDate(now, …)``
    assert len(rendered) == before + 1  # exactly one more render
    handle.close()


def test_typing_a_date_picture_refreshes_the_preview_and_the_note() -> None:
    """``input`` → refresh → preview + note."""
    handle, _applied = _open()
    _switch(handle, "DATE")  # - mount the date form
    form = handle.form()
    assert form.date_input is not None
    form.date_input.setText("dddd, MMMM d, yyyy")
    assert handle.preview_label is not None
    assert handle.preview_label.text() == "Tuesday, June 16, 2026"  
    assert handle.note.text() == "Materialized now; refresh with Update Field."  

    form.date_input.setText("")  # an empty format falls back to a placeholder
    assert handle.preview_label.text() == "(empty format)"
    handle.close()


def test_the_preview_falls_back_to_empty_when_the_result_has_no_text() -> None:
    """The preview falls back to "(empty)" when the result has no text."""
    handle, _applied = _open()
    _switch(handle, "IF")
    form = handle.form()
    assert form.if_a is not None and form.if_false is not None
    # ``"" = ""`` is true, so the chosen branch is a single empty-text run.
    assert handle.preview_label is not None
    assert handle.preview_label.text() == "(empty)"  
    handle.close()


# --- ifForm -------------------------------------------------------


def _labels_of(handle: FieldConstructorHandle, *wanted: str) -> list[QLabel]:
    """Field labels."""
    out: list[QLabel] = []
    for lab in handle.dialog.findChildren(QLabel):
        if lab.text() in wanted:
            out.append(lab)
    assert len(out) == len(wanted), f"labels {wanted} not all found"
    return out


def test_the_if_form_placeholders_and_operators_match_the_the_reference() -> None:
    """Placeholders and the ``IF_OPS`` option list."""
    handle, _applied = _open()
    _switch(handle, "IF")
    form = handle.form()
    assert form.if_a is not None and form.if_b is not None
    assert form.if_a.placeholderText() == "e.g. 1"  
    assert form.if_b.placeholderText() == "e.g. 1"  
    assert form.if_true is not None and form.if_false is not None
    assert form.if_true.placeholderText() == "shown when true"  
    assert form.if_false.placeholderText() == "shown when false"  
    assert form.if_op is not None
    assert [form.if_op.itemText(i) for i in range(form.if_op.count())] == list(IF_OPS)  
    labels = _labels_of(handle, "If", "Is", "Than")
    assert [lab.text() for lab in labels] == ["If", "Is", "Than"]  # verbatim
    assert [lab.font().capitalization() for lab in labels] == [
        QFont.Capitalization.AllUppercase
    ] * 3  # reference
    handle.close()


def test_typing_the_if_operands_refreshes_the_comparison_preview() -> None:
    """``input``/``change`` → refresh → evaluateIf."""
    handle, _applied = _open()
    _switch(handle, "IF")
    form = handle.form()
    assert form.if_a is not None and form.if_op is not None and form.if_b is not None
    assert form.if_true is not None and form.if_false is not None

    form.if_a.setText("2")
    form.if_b.setText("1")
    form.if_op.setCurrentIndex(form.if_op.findData(">"))  # ``change``
    form.if_true.setText("yes")
    form.if_false.setText("no")
    assert handle.preview_label is not None
    assert handle.preview_label.text() == "yes"  # ``evaluateIf(spec)``
    assert handle.note.text() == "Materialized from the comparison; refresh with Update Field."

    spec = handle.read()
    assert isinstance(spec, FieldSpecIf)
    assert (spec.operand_a, spec.op, spec.operand_b) == ("2", ">", "1")  
    assert spec.true_runs == (Run(text="yes", style=_BASE),)  
    assert spec.false_runs == (Run(text="no", style=_BASE),)  

    form.if_a.setText("0")  # ``0 > 1`` is false → the else branch ( → )
    assert handle.preview_label.text() == "no"
    handle.close()


def test_editing_an_if_field_prefills_every_operand() -> None:
    """``init`` → the five controls."""
    initial = FieldSpecIf(
        operand_a="7",
        op="<=",
        operand_b="9",
        true_runs=(Run(text="low", style=_BASE),),
        false_runs=(Run(text="high", style=_BASE),),
    )
    handle, _applied = _open(initial=initial)
    form = handle.form()
    assert form.if_a is not None and form.if_b is not None
    assert form.if_a.text() == "7"  # ``a.value = init.operandA``
    assert form.if_b.text() == "9"  
    assert form.if_op is not None and form.if_op.currentData() == "<="  
    assert form.if_true is not None and form.if_true.text() == "low"  
    assert form.if_false is not None and form.if_false.text() == "high"  
    assert handle.read() == initial  # round-trips
    handle.close()


# --- refForm ------------------------------------------------------


def test_the_ref_form_selects_the_prior_bookmark() -> None:
    """``bookmarks.includes(prior)`` → ``sel.value``."""
    handle, _applied = _open(initial=FieldSpecPageRef(bookmark="Beta"))
    form = handle.form()
    assert form.bookmark is not None
    assert form.bookmark.currentData() == "Beta"  
    assert form.bookmark.isEnabled() is True  # disabled when the length is zero
    assert handle.read() == FieldSpecPageRef(bookmark="Beta")  
    assert handle.apply.isEnabled() is True  # - a real target
    assert form.bookmark_hint is None  # - only when there are none
    handle.close()


def test_a_deleted_target_becomes_a_placeholder_that_disables_apply() -> None:
    """The miss is surfaced, never retargeted."""
    handle, _applied = _open(initial=FieldSpecRef(bookmark="Deleted"))
    form = handle.form()
    assert form.bookmark is not None
    assert form.bookmark.itemText(0) == "Deleted (missing)"  # ``${prior} (missing)``
    assert form.bookmark.itemData(0) == ""  # ``option("", …)``
    assert form.bookmark.currentIndex() == 0  # ``sel.value = ""``
    assert handle.read() == FieldSpecRef(bookmark="")  # - no silent retarget
    assert handle.apply.isEnabled() is False  # ``apply.disabled = noTarget``
    handle.close()


def test_an_unresolved_field_is_the_no_target_placeholder() -> None:
    """An unresolved field is the no target placeholder."""
    handle, _applied = _open(initial=FieldSpecPageRef(bookmark=""))
    form = handle.form()
    assert form.bookmark is not None
    assert form.bookmark.itemText(0) == "(no target)"  
    assert handle.apply.isEnabled() is False  
    assert handle.preview_label is not None
    assert handle.preview_label.text() == "(no bookmark)"  
    handle.close()


def test_picking_a_real_bookmark_re_enables_apply() -> None:
    """``change`` → refresh → the no-target check."""
    handle, _applied = _open(initial=FieldSpecRef(bookmark="Deleted"))
    form = handle.form()
    assert form.bookmark is not None and not handle.apply.isEnabled()
    form.bookmark.setCurrentIndex(form.bookmark.findData("Alpha"))
    assert handle.apply.isEnabled() is True  # ``noTarget`` is now false
    assert handle.read() == FieldSpecRef(bookmark="Alpha")
    handle.close()


def test_without_bookmarks_the_select_is_disabled_and_the_hint_appears() -> None:
    """The empty-bookmarks explanation."""
    handle, _applied = _open(initial=FieldSpecRef(bookmark=""), bookmarks=())
    form = handle.form()
    assert form.bookmark is not None
    assert form.bookmark.isEnabled() is False  
    assert form.bookmark_hint is not None
    assert form.bookmark_hint.text().startswith(  # a note container
        "No bookmarks in this document yet."
    )
    assert form.bookmark_hint.objectName() == "sw-fc-note"
    assert handle.apply.isEnabled() is False  
    assert handle.preview_label is not None
    assert handle.preview_label.text() == "(no bookmark)"  # fallback when no bookmark is selected
    handle.close()


# --- resultRuns + refresh ------------------------------


def test_the_preview_samples_match_the_expected_result_runs() -> None:
    """PAGE ``"1"``, NUMPAGES ``"12"``, REF/PAGEREF."""
    handle, _applied = _open()
    assert handle.preview_label is not None
    assert handle.preview_label.text() == "1"  
    _switch(handle, "NUMPAGES")
    assert handle.preview_label.text() == "12"  
    _switch(handle, "REF")
    assert handle.preview_label.text() == "Alpha"  # ``spec.bookmark``
    _switch(handle, "PAGEREF")
    assert handle.preview_label.text() == "1"  # ``spec.bookmark`` maps to "1" otherwise empty
    handle.close()


def test_the_notes_match_the_expected_table_for_every_type() -> None:
    """The per-type note table, verbatim."""
    notes = {
        "PAGE": "Live: resolves to the current page per page (i, I, a, A per format).",
        "NUMPAGES": "Live: resolves to the document's total page count.",
        "DATE": "Materialized now; refresh with Update Field.",
        "TIME": "Materialized now; refresh with Update Field.",
        "IF": "Materialized from the comparison; refresh with Update Field.",
        "REF": "Shows the bookmarked text; refresh with Update Field.",
        "PAGEREF": "Shows the bookmark's page number; refresh with Update Field.",
    }
    handle, _applied = _open()
    for value, text in notes.items():
        _switch(handle, value)
        assert handle.note.text() == text, value
    handle.close()


def test_render_result_receives_the_runs_on_the_reused_host() -> None:
    """``opts.renderResult(prev, runs)`` reuses ``prev``."""
    calls: list[tuple[QWidget, tuple[str, ...]]] = []

    def render(host: QWidget, runs: tuple[Run, ...]) -> None:
        calls.append((host, tuple(r.text for r in runs)))

    handle, _applied = _open(render_result=render)
    assert handle.preview_label is None  # the callback paints it
    assert calls[0][0] is handle.preview  # ``prev`` is the host
    assert calls[0][1] == ("1",)  
    _switch(handle, "NUMPAGES")
    assert calls[-1][0] is handle.preview  # the SAME host across refreshes
    assert calls[-1][1] == ("12",)
    assert len(calls) == 2  # one render per refresh (initial + switch)
    handle.close()


# --- foot wiring --------------------------------------------------


def test_apply_sends_the_spec_and_closes() -> None:
    """Apply sends the read spec and closes the dialog."""
    handle, applied = _open()
    _switch(handle, "DATE")
    handle.apply.click()
    assert applied == [FieldSpecDate(format="M/d/yyyy")]  # the read spec
    assert handle.dialog.isVisible() is False  # closed
    assert not has_open_surface()  # closing releases the surface


def test_cancel_closes_without_applying() -> None:
    """Cancel closes without applying."""
    handle, applied = _open()
    handle.cancel.click()
    assert applied == []
    assert handle.dialog.isVisible() is False
    assert not has_open_surface()


def test_on_close_runs_when_the_dialog_closes() -> None:
    """The close callback tears down the child document."""
    closed: list[str] = []
    handle, _applied = _open(on_close=lambda: closed.append("closed"))
    assert closed == []
    handle.close()  # closes through the shell
    assert closed == ["closed"]
    handle.close()  # close is idempotent
    assert closed == ["closed"]
    assert not has_open_surface()


def test_the_dialog_registers_one_surface_until_it_closes() -> None:
    """The modal is a surface, close releases it."""
    handle, _applied = _open(initial=FieldSpecDate(format="yyyy-MM-dd"))
    assert has_open_surface()  # the modal registers a surface
    assert handle.type_sel.isEnabled() is False  # - the type is locked
    form = handle.form()
    assert form.date_input is not None
    handle.close()
    assert handle.dialog.isVisible() is False
    assert not has_open_surface()  # the surface is released
