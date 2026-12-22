# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The References tab's TOC buttons now SAY what happened.

The recalc's presence test is ``solidwriting.formats.recalc.recalc_toc.toc_entry_candidates``
and NOT ``_toc_entries``: an IMPORTED ``label<tab>number`` row carries a page
number to rewrite but no ``tocEntry`` style, so keying on the style alone
reported "no table of contents" for a document that clearly had one.

Harness: session ``qapp`` (tests/conftest.py), the shared ``build`` fixture
from ``e2e_helpers``; no event loop, no dialogs (both buttons dispatch directly)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import CHAR, PARA, SECTION
from e2e_helpers import build as build

from solidwriting.model.document import BookmarkRange, Document, Paragraph, Run
from solidwriting.model.position import DocPosition
from solidwriting.model.text import text_of_runs

#: the group re-homed onto the References
#: tab; the slugs come from the same titles, so only the prefix differs.
TOC_ID = "references.table-of-contents.insert-update-table-of-contents"
RECALC_ID = "references.table-of-contents.recalculate-toc-page-numbers-from-the-cu"

_HEADING = replace(PARA, named_style="heading1")


def _para(block_id: str, text: str, style: Any = PARA) -> Paragraph:
    """A one-run paragraph on the suite-standard page (``e2e_helpers.CHAR``)."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=style)


def _heading_doc() -> Document:
    """Two ``Heading 1`` paragraphs plus a body - a TOC has 2 rows to list."""
    return Document(
        section=SECTION,
        blocks=(
            _para("h1", "Chapter One", _HEADING),
            _para("p0", "body text"),
            _para("h2", "Chapter Two", _HEADING),
        ),
    )


def _plain_doc() -> Document:
    """No heading anywhere: ``insert_toc_cmd`` previews to ``None``."""
    return Document(section=SECTION, blocks=(_para("p0", "plain body only"),))


def _imported_doc(*, page: str) -> Document:
    """An IMPORTED ``label<tab>number`` row (no ``tocEntry`` style) + its heading.

    ``page`` is the cached number in the entry; the heading really lands on
    page 1, so ``page="9"`` is stale and ``page="1"`` is already current.
    """
    entry = Paragraph(
        id="toc1",
        revision=0,
        runs=(
            Run(text="Chapter One", style=replace(CHAR, link="#_Toc1")),
            Run(text=f"\t{page}", style=CHAR),
        ),
        style=PARA,
    )
    return Document(
        section=SECTION,
        blocks=(entry, _para("h1", "Chapter One", _HEADING)),
        bookmarks={
            "_Toc1": BookmarkRange(
                start=DocPosition(block_id="h1", offset=0),
                end=DocPosition(block_id="h1", offset=len("Chapter One")),
            )
        },
    )


def _button(editor: Any, item_id: str) -> Any:
    """The registered ribbon node (the route a user's click takes)."""
    editor.ribbon.button("insert").click()
    controller = editor._ribbon_ctl
    controller.sync_toolbar()
    return controller.items_by_id[item_id]


def _entry_text(editor: Any) -> str:
    block = next(
        b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph) and b.id == "toc1"
    )
    return text_of_runs(block.runs)


# ===========================================================================
# Insert / update table of contents
# ===========================================================================


def test_inserting_a_table_of_contents_reports_the_heading_count_it_listed(
    build: Any,
) -> None:
    """Inserting a table of contents reports the heading count it listed."""
    editor = build(doc=_heading_doc())
    before = len(editor.runtime.doc.blocks)

    _button(editor, TOC_ID).run()

    assert len(editor.runtime.doc.blocks) > before  # the TOC really landed
    message = editor.flash_item.text()
    assert message.startswith("Table of contents added"), message
    assert "2 headings listed" in message
    assert "Ctrl+click an entry" in message
    assert editor._flash_timer.isActive()  # the slot clears itself (4000 ms)


def test_inserting_a_table_of_contents_says_so_when_no_heading_exists(
    build: Any,
) -> None:
    """The blocked case: ``insert_toc_cmd`` previews to ``None``, which
    ``Runtime.dispatch`` would drop in silence - the click names the fix and
    the document is untouched."""
    editor = build(doc=_plain_doc())
    before = [b.id for b in editor.runtime.doc.blocks]

    _button(editor, TOC_ID).run()

    assert [b.id for b in editor.runtime.doc.blocks] == before  # no dispatch
    message = editor.flash_item.text()
    assert message.startswith("Table of contents not added"), message
    assert "Heading 1" in message
    assert editor._flash_timer.isActive()


# ===========================================================================
# Recalculate TOC page numbers
# ===========================================================================


def test_recalculating_toc_reports_the_page_numbers_it_rewrote(build: Any) -> None:
    """The stale-import case: the entry's ``9`` becomes the heading's real
    page, and the status slot says HOW MANY numbers were rewritten."""
    editor = build(doc=_imported_doc(page="9"))
    assert _entry_text(editor) == "Chapter One\t9"  # stale, heading is on page 1

    _button(editor, RECALC_ID).run()

    assert _entry_text(editor) == "Chapter One\t1"
    message = editor.flash_item.text()
    assert message.startswith("Table of contents updated"), message
    assert "1 page number rewritten from the current layout" in message
    assert editor._flash_timer.isActive()


def test_recalculating_toc_says_so_when_there_is_no_contents_page(
    build: Any,
) -> None:
    """No ``label<tab>number`` row and no ``tocEntry`` paragraph at all - the
    button points at Insert ▸ Table of contents instead of staying silent."""
    editor = build(doc=_plain_doc())

    _button(editor, RECALC_ID).run()

    message = editor.flash_item.text()
    assert message.startswith("No table of contents to update"), message
    assert "Insert > Table of contents" in message
    assert editor._flash_timer.isActive()


def test_recalculating_toc_reports_when_the_numbers_are_already_current(
    build: Any,
) -> None:
    """Recalculating toc reports when the numbers are already current."""
    editor = build(doc=_imported_doc(page="1"))

    _button(editor, RECALC_ID).run()

    assert _entry_text(editor) == "Chapter One\t1"  # untouched
    message = editor.flash_item.text()
    assert message.startswith("Table of contents already lists"), message
    assert "1 entry with no page number to rewrite" in message
    assert editor._flash_timer.isActive()


# ===========================================================================
# The tips (the other half: "what does this button even do?")
# ===========================================================================


def test_both_table_of_contents_buttons_grow_a_second_tip_line(build: Any) -> None:
    """Each tip keeps its ``register`` base as the FIRST line - so the item id
    and the tooltip head stay byte-identical across ``sync_toolbar`` - and
    grows one line saying what the command does."""
    editor = build(doc=_heading_doc())
    controller = editor._ribbon_ctl
    controller.sync_toolbar()

    toc = controller.items_by_id[TOC_ID]
    head, _, detail = toc.widget.toolTip().partition("\n")
    assert head == toc.title == (
        "Insert / update table of contents (Ctrl+click an entry jumps to it)"
    )
    assert detail, "the TOC tip grew no second line"
    assert "Heading 1-3" in detail and "Needs at least one heading" in detail

    recalc = controller.items_by_id[RECALC_ID]
    head2, _, detail2 = recalc.widget.toolTip().partition("\n")
    assert head2 == recalc.title == (
        "Recalculate TOC page numbers from the current layout"
    )
    assert detail2, "the recalc tip grew no second line"
    assert "page number" in detail2 and "paint it live" in detail2
