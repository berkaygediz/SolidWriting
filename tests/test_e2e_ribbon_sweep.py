# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 2 - the ribbon, clicked the way a user clicks it.

One sweep of every ENABLED ribbon button, tab by tab, quarantined (no event loop, no blocking
dialog ever runs), reported as a per-tab tally: how many buttons are enabled, how many reach
``Runtime.dispatch``, how many are greyed out. That tally is the suite's ribbon inventory for
the final report.
"""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import (
    dialog_watch,
    doc_of,
    mount_editor,
    new_top_levels,
    place_caret,
    press_caret,
    sweep_ribbon,
    sweep_top_levels,
)
from PySide6.QtCore import QCoreApplication, QEvent, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QPushButton

from solidwriting.model.document import TableBlock
from solidwriting.ui.main_window import ViewOptions
from solidwriting.ui.surface_manager import has_open_surface

#: The measured tally (enabled / reaching ``Runtime.dispatch`` / greyed out), one row per tab,
#: in ``RibbonController.tabs()`` order. Picture and Shape are contextual: with no picture or
#: shape selected every button is disabled (``sync_toolbar`` ), which is what makes their rows
#: ``0``. ``home`` dispatches 24, not 23 - ``current_format`` now reports ``"Normal"`` for a
#: block with no explicit ``named_style`` (the block style name, defaulting to "Normal" when
#: fallback), so ``Update current style to match selection`` finally has a style id to pass to
#: ``updateStyleToSelection`` and reaches ``Runtime.dispatch``. Pre-fix the id was ``None``,
#: the ``if style_id`` guard skipped the command and the sweep counted one fewer. ``insert``
EXPECTED_TALLY: dict[str, dict[str, int]] = {
    "file": {"enabled": 8, "dispatched": 0, "disabled": 0},
    # the four Line and Page Breaks
    # toggles 
    # are four more live buttons on Home - each one dispatches SetParaStyle
    # over the covered paragraphs (see EXPECTED_TALLY below).
    "home": {"enabled": 41, "dispatched": 28, "disabled": 0},
    # the four Insert ▸ References buttons (TOC, recalculate TOC, footnote, endnote) moved to
    # the References tab, which takes their dispatches with them - Insert keeps the other six.
    # the Header & Footer group adds three buttons to Insert (13 -> 16 enabled, 6 -> 8
    # dispatched, disabled unchanged at 1). MEASURED, not predicted: Close counts as ENABLED
    # even though it is gated off at build time, because set_band_story() calls sync_toolbar()
    # the moment Edit the header runs - so by the time the sweep reaches Close it has lit up
    # and dispatches the exit path. insert dispatched 8 -> 9 - Close's exit path now reaches
    # Runtime.dispatch a SECOND time, because leaving a band that this session only seeded and
    "insert": {"enabled": 24, "dispatched": 12, "disabled": 1},
    # Picture Tools grows the Crop toggle
    #; the sweep seeds no image, so it arrives
    # greyed beside the two wrap buttons and disabled goes 2 -> 3.
    "picture": {"enabled": 0, "dispatched": 0, "disabled": 11},
    "shape": {"enabled": 0, "dispatched": 0, "disabled": 19},
    "draw": {"enabled": 7, "dispatched": 4, "disabled": 4},
    # Watermark opens a modal. Colour, borders and paragraph spacing are selects.
    "design": {"enabled": 2, "dispatched": 0, "disabled": 0},
    # layout gains the column-break button
    # next to the geometry selects (the five selects are registered
    # ``is_button=False``, so they move the item count but not this tally).
    "layout": {"enabled": 6, "dispatched": 1, "disabled": 2},
    # the References tab re-homes the four
    # Insert ▸ References buttons (two of them no-op on a heading-less fixture,
    # so only footnote/endnote dispatch) and adds the field group - Insert field
    # opens a modal and dispatches nothing, Edit/Update field are gated off
    # until the caret sits on a field.
    "references": {"enabled": 6, "dispatched": 2, "disabled": 2},
    # the Review tab is a project extension - three mode
    # buttons, New Comment, the pane toggle, Accept/Reject All and Word Count;
    # all eight are live and none of them routes through Runtime.dispatch (the
    # mode buttons drive the header combo, the rest call runtime seams directly).
    "review": {"enabled": 9, "dispatched": 0, "disabled": 0},
    # the contextual Table tab's Data group adds the Sort button - enabled goes 10 -> 11. It
    # does NOT dispatch in the sweep: the sweep clicks with a seeded range selection, and
    # ``open_sort`` returns without opening a dialog when ``table_at_selection`` finds no
    # caret cell (matching how the AutoFit button behaves), so dispatched stays at 9. the
    # Formula button joins the same Data group - enabled goes 11 -> 12, and it behaves exactly
    # like Sort (``open_formula`` returns without opening a dialog when ``table_at_selection``
    # finds no caret cell), so dispatched stays at 9. the Merge group's Split Cells button
    # (OOXML's Split Cells rebuilt Python-side, ``split_cells_cmd``) not runs the fixed 2x1
    "table-design": {"enabled": 9, "dispatched": 6, "disabled": 0},
    "table": {"enabled": 21, "dispatched": 13, "disabled": 0},
    "equation": {"enabled": 5, "dispatched": 0, "disabled": 0},
    "chart-design": {"enabled": 10, "dispatched": 0, "disabled": 0},
    "diagram-design": {"enabled": 7, "dispatched": 0, "disabled": 0},
    "view": {"enabled": 19, "dispatched": 0, "disabled": 0},
    "help": {"enabled": 5, "dispatched": 0, "disabled": 0},
}

#: now that the clipboard group is wired for real: Paste/Cut/Copy/Format
#: painter all run, so none of them records an unavailable action.
EXPECTED_UNAVAILABLE: list[tuple[str, str]] = []

#: The ribbon buttons that put a NON-blocking dialog on screen (ids from
#: ``RibbonItemNode``; each opens a ``_ShellDialog`` top level) - nine since
#: the Table tab's Split Cells button opened its own form (G2).
DIALOG_ITEMS = [
    "home.font.font-effects-caps-underline-style-spacin",
    "home.paragraph.borders-shading",
    "layout.page-setup.page-layout",
    "home.styles.manage-styles",
    "insert.symbols.insert-symbol-or-special-character",
    "insert.equation.insert-equation",
    "file.settings.settings",
    # project extension (ribbon_tab_references.py): the field dialog had no
    # production caller at all before this - ``show_field_constructor`` was
    # reachable only from its own test file.
    "references.fields.insert-a-field",
    # project extension (G2, ribbon_tab_misc.py): the Table tab's Split Cells
    # button opens ``show_table_split_dialog`` instead of dispatching the
    # fixed 2x1 split - it now belongs to this list too.
    "table.merge.split-cells",
]


def test_every_ribbon_tab_can_be_activated_by_a_click(build: Any) -> None:
    """clicking a tab button shows that tab and only that tab.

A user starts every ribbon interaction this way, and the three contextual
    tabs (Picture / Shape / Table) are in the bar from the start even though
    their contents are gated."""
    editor = build()
    host = editor.ribbon
    for tab_id in editor._ribbon_ctl.tabs():
        button = host.button(tab_id)
        assert button is not None, tab_id
        button.click()
        assert host.active_tab == tab_id, f"{tab_id} did not activate"
        visible = [
            t for t in editor._ribbon_ctl.tabs() if not host.panel(t).isHidden()
        ]
        assert visible == [tab_id], f"{tab_id} left {visible} visible"


def test_the_contextual_tab_buttons_start_hidden_for_a_plain_text_document(
    build: Any,
) -> None:
    """The contextual tab buttons start hidden for a plain text document."""
    editor = build()
    host = editor.ribbon
    hidden = {t for t in editor._ribbon_ctl.tabs() if host.button(t).isHidden()}
    assert hidden == {
        "chart-design",
        "equation",
        "picture",
        "shape",
        "diagram-design",
        "table",
        "table-design",
    }
    for tab_id in ("file", "home", "insert", "layout", "view"):
        assert not host.button(tab_id).isHidden(), tab_id


@pytest.fixture(scope="module")
def _ribbon_sweep_data(qapp: Any) -> tuple[Any, list[tuple[int, str]]]:
    """Run one full ribbon sweep under ``qInstallMessageHandler`` for read-only assertions."""
    captured: list[tuple[int, str]] = []

    def _capture(mode: int, _context: object, message: str) -> None:
        captured.append((int(mode), message))

    previous = qInstallMessageHandler(_capture)
    editor = mount_editor(
        doc_of("hello world"),
        view=ViewOptions(zoom=1.0),
        ribbon=True,
    )
    try:
        result = sweep_ribbon(editor)
    finally:
        editor.destroy()
        editor.window.hide()
        assert not has_open_surface(), "ribbon sweep left an open managed surface"
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qInstallMessageHandler(previous)
    return result, captured


def test_a_full_sweep_of_every_enabled_ribbon_button_raises_nothing(
    _ribbon_sweep_data: tuple[Any, list[tuple[int, str]]],
) -> None:
    """The user's "click all the buttons" pass - nothing may raise, and the
    per-tab tally must match the inventory (the suite's ribbon report).

    The sweep seeds a range selection plus one edit first so the format,
    clipboard and undo/redo commands have something to act on, restores the
    document and the selection after every button, and closes every surface a
    button opened."""
    result, _captured = _ribbon_sweep_data
    assert result.raised == [], result.raised
    assert result.per_tab == EXPECTED_TALLY, result.per_tab
    # 76 -> 77 enabled, 20 -> 19 disabled - the Insert picture button turned live (see
    # EXPECTED_TALLY above). 77 -> 80 enabled, 19 -> 16 disabled - the three File-tab storage
    # buttons (Open / Export PDF / Export DOCX) turned live. 80 -> 87 enabled, disabled
    # unchanged at 16 - the seven Review-tab items of the project extension (see
    # EXPECTED_TALLY above). 87 -> 88 enabled, 41 -> 42 dispatched - the Layout tab's
    # column-break button (see EXPECTED_TALLY above). 88 -> 89 enabled, 16 -> 18 disabled,
    # dispatched unchanged at 42 - the References tab takes the four Insert buttons across
    # (net +1 live) and gates Edit/Update field off until the caret sits on a field (see
    assert result.enabled == 179 and result.disabled == 39
    # 42 -> 41 - the TOC insert previews before it dispatches now (see EXPECTED_TALLY above),
    # so one blocked click not reaches Runtime.dispatch. 42 -> 44 - Edit the header and Edit
    # the footer both seed a band paragraph on the heading-less sweep fixture (see
    # EXPECTED_TALLY above). 44 -> 45 - Close now also dispatches the removal of the band it
    # seeded and found empty on the way out (see EXPECTED_TALLY above). 45 -> 49 - the four
    # Line and Page Breaks toggles dispatch one SetParaStyle transaction each (see
    # EXPECTED_TALLY above). 49 -> 50 - the Table tab's Split Cells button dispatches one
    # setTableStructure transaction (see EXPECTED_TALLY above). 50 -> 49 - that same button
    assert result.dispatched == 66
    # The command-shaped majority routes through Runtime.dispatch; the rest
    # are the shell's own direct handlers (rulers, zoom, dialogs, undo/redo).
    assert "home.font.bold" in result.dispatched_ids
    assert "home.styles.update-current-style-to-match-selection" in result.dispatched_ids
    assert "insert.pages.page-break" in result.dispatched_ids
    assert "layout.page-setup.column-break" in result.dispatched_ids


def test_the_ribbon_sweep_quarantines_dialogs_without_leaks(
    _ribbon_sweep_data: tuple[Any, list[tuple[int, str]]],
) -> None:
    """The sweep records the dialogs in ribbon order and closes its windows."""
    result, _captured = _ribbon_sweep_data
    assert result.dialogs == [
        "QFileDialog.getOpenFileName",
        "QFileDialog.getSaveFileName",
        "QFileDialog.getSaveFileName",
        "QFileDialog.getOpenFileName",
        "show_input_dialog",
        "show_input_dialog",
        "QFileDialog.getOpenFileName",
    ], (
        result.dialogs
    )
    assert result.left_open == [], f"left visible: {result.left_open}"


def test_the_sweep_records_exactly_the_documented_unavailable_actions(
    _ribbon_sweep_data: tuple[Any, list[tuple[int, str]]],
) -> None:
    """``RibbonController.unavailable`` is the ledger of actions that are not
    wired yet. After a full pass it must hold nothing: Paste, Cut, Copy and the
    format painter are all live."""
    result, _captured = _ribbon_sweep_data
    assert result.unavailable == EXPECTED_UNAVAILABLE, result.unavailable


def test_a_click_on_the_ribbon_page_break_button_adds_a_second_page(
    build: Any,
) -> None:
    """One concrete ribbon action end to end: switch to Insert, click
    ``Page break``, and the document AND the page list both change.

    ``insert_page_break`` splits the paragraph at the caret and flags the new
    one (``test_editor_commands.test_insert_page_break_splits_and_flags_the_
    new_paragraph`` pins the command; this pins the WIDGET route a user takes)."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", len("hello world"))
    assert len(editor.tree.pages) == 1

    editor.ribbon.button("insert").click()
    assert editor.ribbon.active_tab == "insert"
    editor._ribbon_ctl.items_by_id["insert.pages.page-break"].widget.click()

    texts = [b for b in editor.runtime.doc.blocks if hasattr(b, "runs")]
    assert len(texts) == 2
    assert texts[1].style.page_break_before is True
    assert len(editor.tree.pages) >= 2, "the page break produced no second page"


def test_a_full_sweep_emits_no_qt_warnings_about_fonts_or_layout(
    _ribbon_sweep_data: tuple[Any, list[tuple[int, str]]],
) -> None:
    """Clicking every button must not spook Qt: the whole sweep (mount
    included) runs under ``qInstallMessageHandler`` and every message it
    captures has to be offscreen-platform chatter - no font substitution, no
    ``None`` family, no paint-engine noise.

    The verbatim messages are printed for the report; the two allowed
    prefixes are the ones this platform emits for every offscreen window
    (``raise()`` / ``grabbing the keyboard``). One former allowance,
    ``align-content``, is now a required absence: the style translator drops
    every Qt-unknown property (``_DROP_PROPS``)."""
    _result, captured = _ribbon_sweep_data

    unique = sorted({message for _mode, message in captured})
    assert unique, "the handler caught nothing — it never got installed"
    assert {mode for mode, _message in captured} <= {0, 1}, (
        "a critical/fatal Qt message escaped the sweep:",
        captured,
    )
    offscreen_chatter = (
        "This plugin does not support raise()",
        "This plugin does not support grabbing the keyboard",
        "This plugin does not support propagateSizeHints()",
    )
    stray = [m for m in unique if not m.startswith(offscreen_chatter)]
    assert stray == [], f"the sweep produced unexpected Qt warnings: {stray}"
    assert not [m for m in unique if "font" in m.lower()], f"font warning: {unique}"

    print("sweep Qt warnings (verbatim):")
    for message in unique:
        count = sum(1 for _m, text in captured if text == message)
        print(f"  - {message} (x{count})")


def test_the_dialog_buttons_open_a_real_dialog_and_close_again(build: Any) -> None:
    """Click a dialog button, get a dialog - and no dialog ever BLOCKS."""
    editor = build()
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    press_caret(editor)
    place_caret(editor, "p0", 5)
    started = set(QApplication.topLevelWidgets())

    with dialog_watch() as watch:
        borders = controller.items_by_id["home.paragraph.borders-shading"]
        borders.run()
        opened = [w for w in new_top_levels(started) if w.isVisible()]
        assert opened, "Borders & shading opened no dialog"
        borders.run()
        assert not [w for w in opened if w.isVisible()], (
            "the second trigger did not close the dialog ()"
        )
        baseline = set(QApplication.topLevelWidgets())

        for item_id in DIALOG_ITEMS:
            node = controller.items_by_id[item_id]
            assert node.widget.isEnabled(), item_id
            node.run()
            visible = [w for w in new_top_levels(baseline) if w.isVisible()]
            assert visible, f"{item_id} put no dialog on screen"
            baseline = set(QApplication.topLevelWidgets())  # measure only ITS dialog

        assert watch.opened == [], f"a blocking dialog ran: {watch.opened}"

    swept = sweep_top_levels(started)
    assert len(swept) >= len(DIALOG_ITEMS), swept
    assert [w for w in new_top_levels(started) if w.isVisible()] == [], (
        "a dialog was left visible on screen"
    )


def test_the_file_tab_lists_six_live_commands_with_no_unavailable_tip(
    build: Any,
) -> None:
    """The file tab exposes six live commands and no unavailable tooltip.

    The Open identity assertion follows the flow to ``EditorApp.open_docx``.
    The Export buttons became Save/Save As, so the id list and the identity
    assertions follow them."""
    editor = build()
    controller = editor._ribbon_ctl
    file_items = {
        item_id: node
        for item_id, node in controller.items_by_id.items()
        if item_id.startswith("file.")
    }
    assert sorted(file_items) == [
        "file.document.create-a-new-blank-document",
        "file.open.open-a-word-document",
        "file.save.open-print-preview",
        "file.save.save-as-a-docx-or-pdf",
        "file.save.save-the-document",
        "file.settings.settings",
        "file.undo.redo",
        "file.undo.undo",
    ]

    for item_id, node in sorted(file_items.items()):
        widget = node.widget
        tip = widget.toolTip() or ""
        assert widget.isEnabled() is True, f"{item_id} is not live"
        assert "NOT AVAILABLE" not in tip, (item_id, tip)

    # The Open button is bound to the handler itself (the Save pair goes
    # straight to the bound methods too - the inactive Export pair was the
    # only ``_defer`` binding here). The flow lives on the app, so the
    # bound method is ``EditorApp.open_docx`` - the very method Ctrl+O fires.
    assert (
        file_items["file.open.open-a-word-document"].run == editor.open_docx
    ), file_items["file.open.open-a-word-document"].run
    assert (
        file_items["file.save.save-the-document"].run == editor.save_docx
    ), file_items["file.save.save-the-document"].run
    assert (
        file_items["file.save.save-as-a-docx-or-pdf"].run == editor.save_docx_as
    ), file_items["file.save.save-as-a-docx-or-pdf"].run
    assert controller.unavailable == [], controller.unavailable  # nothing was clicked


def test_the_insert_table_grid_inserts_a_real_table_and_closes_itself(
    build: Any,
) -> None:
    """The insert table grid inserts a real table and closes itself."""
    editor = build()
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    press_caret(editor)
    baseline = set(QApplication.topLevelWidgets())

    with dialog_watch():
        editor.ribbon.button("insert").click()
        assert editor.ribbon.active_tab == "insert"
        controller.items_by_id["insert.tables.insert-table"].widget.click()
        opened = [w for w in new_top_levels(baseline) if w.isVisible()]
        assert len(opened) == 1 and type(opened[0]).__name__ == "_Popover", [
            type(w).__name__ for w in opened
        ]
        cells = opened[0].findChildren(QPushButton)
        assert len(cells) == 80, f"the grid has {len(cells)} cells, not 8x10"
        cells[1 * 10 + 2].click()  # row 2, column 3 → insertTable(2, 3)

    assert [w for w in new_top_levels(baseline) if w.isVisible()] == [], (
        "the popover stayed open after the pick"
    )
    assert has_open_surface() is False
    tables = [b for b in editor.runtime.doc.blocks if isinstance(b, TableBlock)]
    assert len(tables) == 1, f"expected one table, got {len(tables)}"
    assert len(tables[0].rows) == 2, len(tables[0].rows)
    assert all(len(row.cells) == 3 for row in tables[0].rows)
