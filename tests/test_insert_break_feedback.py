# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Insert-tab break buttons report what happened."""

from __future__ import annotations

from typing import Any

from e2e_helpers import CHAR, PARA, SECTION, place_caret, press_caret
from e2e_helpers import build as build

from solidwriting.model.document import (
    Document,
    Paragraph,
    Run,
    TableBlock,
    TableCell,
    TableRow,
)


def _para(block_id: str, text: str) -> Paragraph:
    """A one-run paragraph on the suite-standard page (``e2e_helpers.CHAR``)."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def _table_doc() -> Document:
    """One body paragraph + a one-cell table - the caret can sit in EITHER.

    The cell paragraph is the blocked context for both breaks: ``is_in_cell``
    rejects the page break, ``container_of`` reports no ``body`` container for
    the section break.
    """
    table = TableBlock(
        id="t1",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="t1-r0c0", blocks=(_para("t1-r0c0-p", "cell text"),)),
                )
            ),
        ),
    )
    return Document(section=SECTION, blocks=(_para("p0", "body text"), table))


def _click(controller: Any, item_id: str) -> None:
    """Click the registered ribbon button (the route a user takes)."""
    controller.items_by_id[item_id].widget.click()


def test_page_break_click_flashes_confirmation(build: Any) -> None:
    """Page break click flashes confirmation."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 5)
    before = len(editor.runtime.doc.blocks)

    editor.ribbon.button("insert").click()
    assert editor.ribbon.active_tab == "insert"
    _click(editor._ribbon_ctl, "insert.pages.page-break")

    assert len(editor.runtime.doc.blocks) == before + 1  # the split really ran
    message = editor.flash_item.text()
    assert message.startswith("Page break inserted"), message
    assert "new page" in message
    assert editor._flash_timer.isActive()  # the slot clears itself (4000 ms)


def test_section_break_click_flashes_confirmation(build: Any) -> None:
    """The section break reports too, and ends the section after the caret's paragraph."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 5)

    editor.ribbon.button("insert").click()
    _click(editor._ribbon_ctl, "insert.pages.section-break-next-page")

    head = editor.runtime.doc.blocks[0]
    assert isinstance(head, Paragraph)
    assert head.style.section_break is not None
    assert head.style.section_break.type == "nextPage"
    message = editor.flash_item.text()
    assert message.startswith("Section break inserted"), message
    assert editor._flash_timer.isActive()


def test_break_flash_reports_blocked(build: Any) -> None:
    """Inside a table cell both commands preview to ``None``; the click reports
    the block instead of dropping silently, and the document is untouched."""
    editor = build(doc=_table_doc())
    press_caret(editor)
    place_caret(editor, "t1-r0c0-p", 3)
    before = [b.id for b in editor.runtime.doc.blocks]

    editor.ribbon.button("insert").click()
    controller = editor._ribbon_ctl
    _click(controller, "insert.pages.page-break")
    page_message = editor.flash_item.text()
    assert page_message.startswith("Page break not inserted"), page_message
    assert "table cell" in page_message

    _click(controller, "insert.pages.section-break-next-page")
    section_message = editor.flash_item.text()
    assert section_message.startswith("Section break not inserted"), section_message
    assert "main text" in section_message

    assert [b.id for b in editor.runtime.doc.blocks] == before  # no dispatch


def test_break_tooltips_cite_the_available_break_types(build: Any) -> None:
    """The second half of the affordance: both tips grow a second line that
    says what the command does and where it cannot apply - while the first
    line (the ``register`` base, hence the item id) stays byte-identical and
    survives ``sync_toolbar``."""
    editor = build()
    controller = editor._ribbon_ctl
    controller.sync_toolbar()

    page = controller.items_by_id["insert.pages.page-break"]
    head, _, detail = page.widget.toolTip().partition("\n")
    assert head == page.title == "Page break (Ctrl+Enter)"
    assert detail, "the tip grew no second line"
    assert "new page" in detail and "cannot go inside a table cell" in detail

    section = controller.items_by_id["insert.pages.section-break-next-page"]
    head2, _, detail2 = section.widget.toolTip().partition("\n")
    assert head2 == section.title == "Section break - next page"
    assert detail2, "the tip grew no second line"
    assert "headers and footers" in detail2 and "Main text only" in detail2
