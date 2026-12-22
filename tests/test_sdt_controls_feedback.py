# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Insert ▸ Controls buttons now SAY what they did (and did not do).

to a bare ``dispatch(...)`` (the drop-down first asking for its items, ). A click whose caret
could not take a control, a Remove on a locked control, and a Properties click with no control
under the caret all did NOTHING visible - and the buttons themselves never said what they
insert or how the control is driven afterwards .
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, SECTION, place_caret, press_caret
from e2e_helpers import build as build
from PySide6.QtWidgets import QLabel

from solidwriting.model.document import Document, Paragraph, Run
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.sdt import SdtProps
from solidwriting.model.text import text_of_runs
from solidwriting.ui.ribbon_commands import SDT_INSERT_FLASH
from solidwriting.ui.surface_manager import has_open_surface

CONTROL_IDS = (
    "insert.controls.rich-text-content-control",
    "insert.controls.check-box-content-control",
    "insert.controls.drop-down-list-content-control",
    "insert.controls.date-picker-content-control",
    "insert.controls.content-control-properties-content",
    "insert.controls.remove-the-content-control-at-the-caret-",
)

CHECK_ID = "insert.controls.check-box-content-control"
PROPS_ID = "insert.controls.content-control-properties-content"
REMOVE_ID = "insert.controls.remove-the-content-control-at-the-caret-"


def _para(block_id: str, text: str) -> Paragraph:
    """A one-run paragraph on the suite-standard page (``e2e_helpers.CHAR``)."""
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA
    )


def _doc_with_control() -> Document:
    """``"tick ☐ done"`` - a real check-box control tagged on its run."""
    tagged = replace(CHAR, sdt_path=("cb",))
    return Document(
        section=SECTION,
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(
                    Run(text="tick ", style=CHAR),
                    Run(text="\N{BALLOT BOX}", style=tagged),
                    Run(text=" done", style=CHAR),
                ),
                style=PARA,
            ),
        ),
        sdts={"cb": SdtProps(type="checkbox", checked=False, alias="Tick me")},
    )


def _two_para_doc() -> Document:
    """Two paragraphs - a selection spanning BOTH cannot be wrapped inline."""
    return Document(
        section=SECTION,
        blocks=(
            _para("p0", "first paragraph"),
            _para("p1", "second paragraph"),
        ),
    )


def _button(editor: Any, item_id: str) -> Any:
    editor.ribbon.button("insert").click()
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    return controller.items_by_id[item_id]


def _text(editor: Any) -> str:
    return text_of_runs(editor.runtime.doc.blocks[0].runs)


# ===========================================================================
# insert
# ===========================================================================


def test_inserting_a_check_box_reports_what_landed_in_the_status_slot(
    build: Any,
) -> None:
    """Inserting a check box reports what landed in the status slot."""
    editor = build(doc=_doc_with_control())
    press_caret(editor)
    place_caret(editor, "p0", 5)
    before = len(editor.runtime.doc.sdts)

    _button(editor, CHECK_ID).run()

    assert len(editor.runtime.doc.sdts) == before + 1  # the control really landed
    message = editor.flash_item.text()
    assert message == SDT_INSERT_FLASH["checkbox"], message
    assert "click the box in the document" in message
    assert editor._flash_timer.isActive()


def test_inserting_a_content_control_says_why_it_could_not_be_inserted(
    build: Any,
) -> None:
    """The blocked case: a selection spanning two paragraphs previews to
    ``None`` (``insert_content_control``: "inline controls only"), which
    ``Runtime.dispatch`` would drop in silence - the click says why, and the
    document is untouched."""
    editor = build(doc=_two_para_doc())
    press_caret(editor)
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p1", offset=6),
        )
    )
    before = len(editor.runtime.doc.sdts or {})

    _button(editor, "insert.controls.rich-text-content-control").run()

    assert len(editor.runtime.doc.sdts or {}) == before  # no dispatch
    message = editor.flash_item.text()
    assert message.startswith("Content control not inserted"), message
    assert "place the caret in the text" in message
    assert editor._flash_timer.isActive()


# ===========================================================================
# remove
# ===========================================================================


def test_removing_a_content_control_keeps_its_text_and_reports_it(
    build: Any,
) -> None:
    """Removing a content control keeps its text and reports it."""
    editor = build(doc=_doc_with_control())
    press_caret(editor)
    place_caret(editor, "p0", 6)  # inside the check box (offsets 5-6)

    _button(editor, REMOVE_ID).run()

    assert sorted(editor.runtime.doc.sdts) == []  # the control is gone
    assert _text(editor) == "tick \N{BALLOT BOX} done"  # …but its content stays
    message = editor.flash_item.text()
    assert message == "Content control removed. Its content was kept.", message
    assert editor._flash_timer.isActive()


def test_removing_without_a_control_under_the_caret_says_so(build: Any) -> None:
    """Removing without a control under the caret says so."""
    editor = build(doc=_doc_with_control())
    press_caret(editor)
    place_caret(editor, "p0", 1)  # plain text before the control

    _button(editor, REMOVE_ID).run()

    assert sorted(editor.runtime.doc.sdts) == ["cb"]  # nothing removed
    message = editor.flash_item.text()
    assert message.startswith("No content control to remove"), message
    assert "click inside one first" in message
    assert editor._flash_timer.isActive()


# ===========================================================================
# the tips + the Properties button
# ===========================================================================


def test_every_controls_button_explains_itself_in_a_second_tip_line(
    build: Any,
) -> None:
    """All six tips grow a second line saying what the control is for - while
    the first line (the ``register`` base, hence the item id) stays
    byte-identical across ``sync_toolbar``, gated or not."""
    editor = build(doc=_doc_with_control())
    controller = editor._ribbon_ctl
    controller.sync_toolbar()

    expected = {
        "insert.controls.rich-text-content-control": ("restyle and refill",),
        "insert.controls.check-box-content-control": ("no dialog and no keystroke",),
        "insert.controls.drop-down-list-content-control": ("asked for the items",),
        "insert.controls.date-picker-content-control": ("opens a calendar",),
        PROPS_ID: ("type, title, locks and content",),
        REMOVE_ID: ("leave its text exactly as it is",),
    }
    for item_id, keywords in expected.items():
        node = controller.items_by_id[item_id]
        head, _, detail = node.widget.toolTip().partition("\n")
        assert head == node.title, f"{item_id}: tip head drifted from its register base"
        assert detail, f"{item_id}: the tip grew no second line"
        for keyword in keywords:
            assert keyword in detail, f"{item_id}: {keyword!r} missing from {detail!r}"


def test_the_properties_button_opens_the_inspector_marked_active_until_it_closes(
    build: Any,
) -> None:
    """The properties button opens the inspector marked active until it closes."""
    editor = build(doc=_doc_with_control())
    press_caret(editor)
    place_caret(editor, "p0", 6)  # inside the check box
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    assert controller.items_by_id[PROPS_ID].widget.isEnabled()

    controller.items_by_id[PROPS_ID].run()

    handle = controller._sdt_inspector
    assert handle is not None, "the Properties button opened no inspector"
    # NATIVE TITLE BAR: the alias title rides the window title now.
    assert handle.dialog.windowTitle() == "Tick me"
    assert handle.badge.text() == "Check Box"
    assert controller.items_by_id[PROPS_ID].widget.property("active") is True

    layout = handle.preview.layout()
    assert layout is not None
    painted = [
        layout.itemAt(i).widget() for i in range(layout.count())
    ]  # 's child renderer is staged; the host carries the TEXT
    labels = [w for w in painted if isinstance(w, QLabel)]
    assert labels, "render_preview painted nothing into the Content pane"
    assert labels[0].text() == "\N{BALLOT BOX}"

    handle.close()
    assert controller.items_by_id[PROPS_ID].widget.property("active") is not True
    assert not has_open_surface()


def test_the_properties_button_reports_that_the_caret_needs_a_control(
    build: Any,
) -> None:
    """The properties button reports that the caret needs a control."""
    notices: list[str] = []

    def on_event(name: str, payload: Any) -> None:
        if name == "notice":
            notices.append(str((payload or {}).get("message", "")))

    editor = build(doc=_doc_with_control(), on_event=on_event)
    press_caret(editor)
    place_caret(editor, "p0", 1)  # plain text, no control
    editor.ribbon.button("insert").click()
    controller = editor._ribbon_ctl
    controller.sync_toolbar()

    controller.items_by_id[PROPS_ID].run()

    assert notices == ["Place the caret inside a content control first."]
    assert controller._sdt_inspector is None
