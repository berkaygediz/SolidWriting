# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The content-control chooser popup actually drives the control."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, SECTION, send
from e2e_helpers import build as build
from PySide6.QtCore import QDate, QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QPalette
from PySide6.QtWidgets import QDateEdit, QLabel, QListWidget

from solidwriting.layout.geometry import caret_rect
from solidwriting.model.document import Document, Paragraph, Run
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.model.text import text_of_runs

_TICK = replace(CHAR, sdt_path=("cb",))
_DROP = replace(CHAR, sdt_path=("dd",))
_DATE = replace(CHAR, sdt_path=("dt",))
_EMPTY = replace(CHAR, sdt_path=("de",))

_LEFT = Qt.MouseButton.LeftButton


# ---------------------------------------------------------------------------
# the document: one plain run, then one control of each chooser-relevant type
# ---------------------------------------------------------------------------


def chooser_doc(*, empty_list: bool = False) -> Document:
    """``"tick ☐ drop Yes/No on 2024-05-06"`` with a check box, a drop-down and
    a date picker tagged on their runs (``empty_list`` swaps the drop-down's
    items for none - the ``(no list items)`` branch)."""
    drop = _EMPTY if empty_list else _DROP
    sdts: dict[str, SdtProps] = {
        "cb": SdtProps(type="checkbox", checked=False),
        "dt": SdtProps(type="date", date_format="yyyy-MM-dd"),
    }
    if empty_list:
        sdts["de"] = SdtProps(type="dropDown", list_items=())
    else:
        sdts["dd"] = SdtProps(
            type="dropDown",
            list_items=(
                SdtListItem(display="Yes", value="Yes"),
                SdtListItem(display="No", value="No"),
            ),
        )
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(
                    Run(text="tick ", style=CHAR),
                    Run(text="\N{BALLOT BOX}", style=_TICK),
                    Run(text=" drop ", style=CHAR),
                    Run(text="Yes/No" if not empty_list else "-", style=drop),
                    Run(text=" on ", style=CHAR),
                    Run(text="2024-05-06", style=_DATE),
                ),
                style=PARA,
            ),
        ),
        sdts=sdts,
    )


def _text(editor: Any) -> str:
    return text_of_runs(editor.runtime.doc.blocks[0].runs)


def _client_of(editor: Any, block_id: str, offset: int) -> tuple[float, float]:
    """Viewport-local px of a doc position - what a user would click on."""
    rect = caret_rect(editor.tree, DocPosition(block_id=block_id, offset=offset), None)
    assert rect is not None, f"no caret rect for {block_id}:{offset}"
    left, top = editor.view.layer.caret_to_container(rect)
    return (left, top)


def _qmouse(
    etype: QEvent.Type,
    x: float,
    y: float,
    button: Qt.MouseButton = Qt.MouseButton.NoButton,
    buttons: Qt.MouseButton = Qt.MouseButton.NoButton,
) -> QMouseEvent:
    return QMouseEvent(
        etype,
        QPointF(x, y),
        QPointF(x, y),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def press_at(editor: Any, qapp: Any, block_id: str, offset: int) -> None:
    """A real left click at a document position (move, press, release).

    ``press_caret`` is deliberately NOT used first: it presses at a fixed
    canvas point that can land inside a CONTROL, whose deferred ``open`` would
    then fire after this click's own handling and re-open a chooser this test
    never asked for. ``on_mouse_down`` calls ``focus_proxy()`` itself, so the
    focus precondition comes from the click.
    """
    x, y = _client_of(editor, block_id, offset)
    send(editor, _qmouse(QEvent.Type.MouseMove, x, y))
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, _LEFT, _LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, _LEFT))
    qapp.processEvents()  # the deferred open (QTimer.singleShot(0, …)) lands


# ===========================================================================
# check box - the press IS the toggle
# ===========================================================================


def test_pressing_a_check_box_control_toggles_it_and_consumes_the_press(
    build: Any, qapp: Any
) -> None:
    """Pressing a check box control toggles it and consumes the press."""
    editor = build(doc=chooser_doc())
    assert _text(editor) == "tick \N{BALLOT BOX} drop Yes/No on 2024-05-06"

    press_at(editor, qapp, "p0", 5)  # the glyph starts at offset 5

    assert _text(editor) == "tick \N{BALLOT BOX WITH CHECK} drop Yes/No on 2024-05-06"
    assert editor.runtime.doc.sdts["cb"].checked is True
    focus = editor.runtime.selection.focus
    assert focus.block_id == "p0"
    assert focus.offset == 6, "a consumed press must keep set_sdt_content's caret"
    assert not editor._sdt_popup.is_open  # a checkbox has no chooser


# ===========================================================================
# drop-down - deferred open, then a pick writes the item
# ===========================================================================


def test_pressing_a_drop_down_control_opens_the_chooser_and_a_pick_writes_the_item(
    build: Any, qapp: Any
) -> None:
    """Pressing a drop down control opens the chooser and a pick writes the item."""
    editor = build(doc=chooser_doc())

    press_at(editor, qapp, "p0", 14)  # inside "Yes/No" (offsets 12-18)

    assert editor._sdt_popup.is_open, "the chooser never opened"
    panel = editor._sdt_popup.panel
    assert panel is not None
    listing = panel.findChild(QListWidget)
    assert listing is not None
    assert [listing.item(i).text() for i in range(listing.count())] == ["Yes", "No"]

    listing.itemClicked.emit(listing.item(1))  # pick "No"

    assert _text(editor) == "tick \N{BALLOT BOX} drop No on 2024-05-06"
    assert not editor._sdt_popup.is_open, "the picker stayed up after a pick"


# ===========================================================================
# date picker - seeded from the control's own text, written in its own format
# ===========================================================================


def test_pressing_a_date_control_seeds_the_editor_from_the_controls_own_text(
    build: Any, qapp: Any
) -> None:
    """Pressing a date control seeds the editor from the controls own text."""
    editor = build(doc=chooser_doc())

    press_at(editor, qapp, "p0", 30)  # inside "2024-05-06" (offsets 22-32)

    panel = editor._sdt_popup.panel
    assert panel is not None, "the date chooser never opened"
    edit = panel.findChild(QDateEdit)
    assert edit is not None
    assert edit.date().toString("yyyy-MM-dd") == "2024-05-06"  # seeded, not today

    edit.setDate(QDate(2025, 1, 2))

    assert _text(editor) == (
        "tick \N{BALLOT BOX} drop Yes/No on 2025-01-02"  # the control's own format
    )
    # 1c. Qt raises ``dateChanged`` for every segment the user
    # completes, so closing on that signal tore the panel away under the first
    # digit typed and the control could not be filled in at all. Typing now
    # applies the value live and the panel stays up; the confirm is what
    # closes it.
    assert editor._sdt_popup.is_open

    calendar = edit.calendarWidget()
    assert calendar is not None
    calendar.clicked.emit(QDate(2025, 1, 2))

    assert not editor._sdt_popup.is_open


# ===========================================================================
# the empty list + the outside press
# ===========================================================================


def test_a_drop_down_with_no_items_shows_the_empty_note(build: Any, qapp: Any) -> None:
    """A drop down with no items shows the empty note."""
    editor = build(doc=chooser_doc(empty_list=True))

    press_at(editor, qapp, "p0", 12)  # the lone "-" run (offsets 12-13)

    assert editor._sdt_popup.is_open
    panel = editor._sdt_popup.panel
    assert panel is not None
    assert panel.findChild(QListWidget) is None  # no rows to pick
    note = panel.findChild(QLabel)
    assert note is not None
    assert note.text() == "(no list items)"
    assert note.objectName() == "sw-sdt-pop-empty"


def test_pressing_outside_a_control_leaves_the_chooser_closed(
    build: Any, qapp: Any
) -> None:
    """Pressing outside a control leaves the chooser closed."""
    editor = build(doc=chooser_doc())

    press_at(editor, qapp, "p0", 1)  # inside "tick " - plain text

    assert not editor._sdt_popup.is_open
    assert editor._sdt_popup.panel is None
    assert _text(editor) == "tick \N{BALLOT BOX} drop Yes/No on 2024-05-06"


# ===========================================================================

# ===========================================================================


def test_the_chooser_panel_wears_no_stylesheet_and_paints_from_the_palette(
    build: Any, qapp: Any
) -> None:
    """No ``SDT_POPUP_QSS`` ships; the inactive hexes live on palettes.

    Light: ``#fff`` ground, ``#202124`` text, ``#80868b`` empty note, 13px
    panel font, ``min-width:160px``/``max-height:240px`` as code.
    """
    editor = build(doc=chooser_doc())

    press_at(editor, qapp, "p0", 14)  # inside "Yes/No"

    panel = editor._sdt_popup.panel
    assert panel is not None
    assert panel.styleSheet() == ""
    palette = panel.palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#f7f7f5"
    assert palette.color(QPalette.ColorRole.WindowText).name() == "#18181b"
    assert palette.color(QPalette.ColorRole.Light).name() == "#6e6e78"  # the border hex
    assert panel.autoFillBackground() is True
    assert panel.font().pixelSize() == 13
    assert panel.minimumWidth() == 160  # ``min-width:160px``
    assert panel.maximumHeight() == 240  # ``max-height:240px``
    listing = panel.findChild(QListWidget)
    assert listing is not None
    assert listing.styleSheet() == ""
    assert listing.palette().color(QPalette.ColorRole.Base).name() == "#f7f7f5"
    editor._sdt_popup.close()


def test_the_item_hover_fill_follows_the_retired_hexes(build: Any, qapp: Any) -> None:
    """``QListWidget::item:hover`` (inactive): #e8eaed light, #34373c dark."""
    editor = build(doc=chooser_doc())

    press_at(editor, qapp, "p0", 14)

    listing = editor._sdt_popup.panel.findChild(QListWidget)
    assert listing is not None
    item = listing.item(0)
    listing.itemEntered.emit(item)  # the pointer arriving on the row
    assert item.background().color().name() == "#ecece8"
    listing.itemEntered.emit(listing.item(1))  # the fill moves, never stacks
    assert item.background().style() == Qt.BrushStyle.NoBrush
    assert listing.item(1).background().color().name() == "#ecece8"
    editor._sdt_popup.close()


def test_the_dark_theme_paints_the_chooser_ground_and_note_dark(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=chooser_doc(empty_list=True))
    editor._sdt_popup._deps = replace(editor._sdt_popup._deps, theme="dark")

    press_at(editor, qapp, "p0", 12)  # the lone "-" run

    panel = editor._sdt_popup.panel
    assert panel is not None
    assert panel.styleSheet() == ""
    palette = panel.palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert palette.color(QPalette.ColorRole.WindowText).name() == "#dfe1e5"
    assert palette.color(QPalette.ColorRole.Light).name() == "#8a93a2"
    note = panel.findChild(QLabel)
    assert note is not None
    assert note.palette().color(QPalette.ColorRole.WindowText).name() == "#b0b7c3"
    editor._sdt_popup.close()
