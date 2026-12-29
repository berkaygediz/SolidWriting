# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Insert-tab affordances - hyperlink enable/edit, bookmark manage, note edit/delete.

Every test drives a REAL mounted shell (``mount_editor``) so the affordance
is exercised end-to-end, not stubbed. Overlap-grepped every name across
``tests/*.py`` before writing - zero hits.

Qt: offscreen via ``tests/conftest.py`` ``qapp``. No measurement → no
``deterministic_measure`` fixture."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QListWidget, QPushButton

from solidwriting.editor.commands import (
    add_bookmark_cmd,
    insert_text,
    link_at_position,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_runs
from solidwriting.ui.context_menu import MenuItem
from solidwriting.ui.format_context_menu import context_menu_entries
from solidwriting.ui.main_window import ViewOptions, mount_editor

# ---------------------------------------------------------------------------
# Suite-standard fixtures (816x1056 page, Georgia 16px)
# ---------------------------------------------------------------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount a real ribbon shell and tear it down (no leaked surfaces)."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        kwargs.setdefault("ribbon", True)
        document = kwargs.pop("doc")
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor._ribbon_ctl.close_pop()  # never leave a popover up
        editor.destroy()
        editor.window.hide()
    from solidwriting.ui.surface_manager import has_open_surface

    assert not has_open_surface(), "a test leaked an open managed surface"


# --- document builders ------------------------------------------------------

LINKED = "https://x.dev"


def link_doc() -> Document:
    """see " · "here" (linked) · " now" - the caret inside ``here`` is offset 5-7."""
    para = Paragraph(
        id="lp",
        revision=0,
        runs=(
            Run(text="see ", style=_CHAR),
            Run(text="here", style=replace(_CHAR, link=LINKED)),
            Run(text=" now", style=_CHAR),
        ),
        style=_PARA,
    )
    return Document(section=_SECTION, blocks=(para,))


def heading_doc() -> Document:
    """First" (Heading 1) then "Second" (Heading 2) - no bookmarks."""
    h1 = Paragraph(
        id="h1",
        revision=0,
        runs=(Run(text="First", style=_CHAR),),
        style=replace(_PARA, named_style="Heading 1"),
    )
    h2 = Paragraph(
        id="h2",
        revision=0,
        runs=(Run(text="Second", style=_CHAR),),
        style=replace(_PARA, named_style="Heading 2"),
    )
    return Document(section=_SECTION, blocks=(h1, h2))


def _marker(text: str, ref_key: str, ref_id: str) -> Run:
    return Run(text=text, style=replace(_CHAR, vertical_align="super", **{ref_key: ref_id}))


def _note_para(block_id: str, text: str) -> Paragraph:
    """A note-body paragraph (12px, like the insert commands seed)."""
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=replace(_CHAR, font_size_px=12)),),
        style=_PARA,
    )


def footnote_doc(*, two: bool = False) -> Document:
    """One (or two) body paragraph(s) each carrying a footnote ref + note body."""
    p0 = Paragraph(
        id="b0",
        revision=0,
        runs=(Run(text="Alpha ", style=_CHAR), _marker("1", "footnote_ref", "fn_a")),
        style=_PARA,
    )
    blocks: tuple[Paragraph, ...] = (p0,)
    footnotes = {"fn_a": (_note_para("fnote_a", "first note"),)}
    if two:
        p1 = Paragraph(
            id="b1",
            revision=0,
            runs=(Run(text="Beta ", style=_CHAR), _marker("2", "footnote_ref", "fn_b")),
            style=_PARA,
        )
        blocks = (p0, p1)
        footnotes["fn_b"] = (_note_para("fnote_b", "second note"),)
    return Document(section=_SECTION, blocks=blocks, footnotes=footnotes)


def endnote_doc() -> Document:
    para = Paragraph(
        id="eb",
        revision=0,
        runs=(Run(text="Gamma ", style=_CHAR), _marker("1", "endnote_ref", "en_a")),
        style=_PARA,
    )
    return Document(
        section=_SECTION,
        blocks=(para,),
        endnotes={"en_a": (_note_para("enote_a", "end body"),)},
    )


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def range_sel(block_id: str, start: int, end: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=block_id, offset=start),
        focus=DocPosition(block_id=block_id, offset=end),
    )


def _entry(entries: list[Any], label: str) -> MenuItem:
    for e in entries:
        if isinstance(e, MenuItem) and e.label == label:
            return e
    seen = [getattr(e, "label", None) for e in entries]
    raise AssertionError(f"no context-menu entry {label!r} in {seen}")


def _link_button(editor: Any) -> Any:
    ctl = editor._ribbon_ctl
    node = next(n for n in ctl.items_by_id.values() if n.title == "Insert/remove hyperlink")
    return node.widget


# ===========================================================================
# Hyperlink enable-state, edit path and remove
# ===========================================================================


def test_ribbon_link_button_shows_pressed_state_when_the_caret_is_inside_a_hyperlink(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=link_doc())
    btn = _link_button(editor)
    ctl = editor._ribbon_ctl

    editor.set_selection(caret("lp", 5))  # inside "here" (the linked run)
    ctl.sync_toolbar()
    assert btn.property("active") is True

    editor.set_selection(caret("lp", 1))  # inside "see " (unlinked)
    ctl.sync_toolbar()
    assert btn.property("active") is not True


def test_ribbon_link_dialog_prefills_the_existing_url_when_editing_a_link(
    build: Callable[..., Any],
) -> None:
    """Ribbon link dialog prefills the existing url when editing a link."""
    editor = build(doc=link_doc())
    ctl = editor._ribbon_ctl
    node = next(n for n in ctl.items_by_id.values() if n.title == "Insert/remove hyperlink")

    editor.set_selection(caret("lp", 5))  # inside the link
    node.run()  # the ribbon button's own open_link closure
    pop = ctl.active_pop
    assert pop is not None
    address = pop.findChild(QLineEdit)
    assert address is not None and address.text() == LINKED
    ctl.close_pop()


def test_context_menu_remove_hyperlink_strips_the_link_from_the_run(
    build: Callable[..., Any],
) -> None:
    """Right-click → "Remove Hyperlink" clears the run's link ."""
    editor = build(doc=link_doc())
    editor.set_selection(range_sel("lp", 4, 8))  # select "here"
    assert editor.link_at_caret() == LINKED  # focus at 8 touches the link

    entries = context_menu_entries(editor)
    _entry(entries, "Remove Hyperlink").on_click()

    assert editor.link_at_caret() is None
    assert link_at_position(editor.runtime.doc, DocPosition(block_id="lp", offset=5)) is None
    para = editor.runtime.doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert all(r.style.link is None for r in para.runs)


def test_context_menu_offers_insert_hyperlink_when_the_caret_is_not_on_a_link(
    build: Callable[..., Any],
) -> None:
    """Context menu offers insert hyperlink when the caret is not on a link."""
    editor = build(doc=link_doc())
    editor.set_selection(caret("lp", 1))  # unlinked run
    entries = context_menu_entries(editor)
    labels = [e.label for e in entries if isinstance(e, MenuItem)]
    assert "Insert Hyperlink…" in labels
    assert "Remove Hyperlink" not in labels
    assert "Edit Hyperlink…" not in labels


def test_the_assembled_context_menu_puts_the_caret_group_before_the_format_group(
    build: Callable[..., Any],
) -> None:
    """The assembled context menu puts the caret group before the format group."""
    editor = build(doc=link_doc())
    editor.set_selection(caret("lp", 5))  # inside the linked run
    entries = context_menu_entries(editor)

    # The clipboard block leads (collapsed caret -> Cut/Copy greyed, Paste live).
    assert [e.label for e in entries[:3]] == ["Cut", "Copy", "Paste"]
    assert entries[3].kind == "sep"

    # The caret-context hyperlink group follows the clipboard block.
    assert [e.label for e in entries[4:8]] == [
        "Open Hyperlink",
        "Edit Hyperlink…",
        "Remove Hyperlink",
        "Copy Hyperlink",
    ]
    assert entries[8].kind == "sep"

    tail_labels = [getattr(e, "label", None) for e in entries[8:]]
    assert "Font\u2026" in tail_labels
    assert "Formatting" in tail_labels
    # Already inside a link: omit redundant Insert Hyperlink… row.
    assert "Insert Hyperlink\u2026" not in tail_labels
    assert tail_labels[-1] == "Comment"


# ===========================================================================
# Footnote / endnote edit, navigate and delete (no residue)
# ===========================================================================


def test_note_at_caret_reports_the_footnote_marker(build: Callable[..., Any]) -> None:
    """``note_at_caret`` surfaces the marker at the caret."""
    editor = build(doc=footnote_doc())
    editor.set_selection(caret("b0", 6))  # trailing edge of the "1" marker
    note = editor.note_at_caret()
    assert note is not None and note.kind == "footnote" and note.id == "fn_a"

    editor.set_selection(caret("b0", 2))  # plain text before the marker
    assert editor.note_at_caret() is None


def test_go_to_note_drops_the_caret_into_the_footnote_body(build: Callable[..., Any]) -> None:
    """Go to note drops the caret into the footnote body."""
    editor = build(doc=footnote_doc())
    editor.set_selection(caret("b0", 6))
    editor.go_to_note("footnote", "fn_a")
    focus = editor.runtime.selection.focus
    assert focus.block_id == "fnote_a" and focus.offset == 0


def test_editing_the_footnote_body_text_updates_the_note(build: Callable[..., Any]) -> None:
    """Typing with the caret inside the note body edits the note (the seam the
    'cannot edit an existing footnote' report said was broken)."""
    editor = build(doc=footnote_doc())
    editor.set_selection(caret("fnote_a", 0))
    editor.runtime.dispatch(insert_text("X"))
    note = editor.runtime.doc.footnotes["fn_a"]
    assert text_of_runs(note[0].runs).startswith("X")


def test_context_menu_delete_footnote_removes_marker_body_and_renumbers(
    build: Callable[..., Any],
) -> None:
    """Delete removes the marker + body and renumbers the later note - NO orphan
    marker or dangling body is left (the 'residue' complaint)."""
    editor = build(doc=footnote_doc(two=True))
    editor.set_selection(caret("b0", 6))  # on footnote 1's marker
    entries = context_menu_entries(editor)
    _entry(entries, "Delete this footnote").on_click()

    doc = editor.runtime.doc
    assert "fn_a" not in doc.footnotes  # body gone
    assert "fn_b" in doc.footnotes  # the second note survives
    # The first marker run is gone; the second renumbers to "1".
    p0 = doc.blocks[0]
    assert isinstance(p0, Paragraph)
    assert not any(r.style.footnote_ref for r in p0.runs)
    p1 = doc.blocks[1]
    assert isinstance(p1, Paragraph)
    markers = [r.text for r in p1.runs if r.style.footnote_ref]
    assert markers == ["1"]


def test_delete_endnote_removes_marker_and_body(build: Callable[..., Any]) -> None:
    """Endnote parity: Delete removes the endnote marker + body too."""
    editor = build(doc=endnote_doc())
    editor.set_selection(caret("eb", 6))  # on the endnote marker
    entries = context_menu_entries(editor)
    _entry(entries, "Delete this endnote").on_click()

    doc = editor.runtime.doc
    assert doc.endnotes == {} or "en_a" not in (doc.endnotes or {})
    para = doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert not any(r.style.endnote_ref for r in para.runs)


def test_go_to_note_works_for_endnotes_too(build: Callable[..., Any]) -> None:
    """``goToNote`` resolves the endnote registry as well."""
    editor = build(doc=endnote_doc())
    editor.set_selection(caret("eb", 6))
    editor.go_to_note("endnote", "en_a")
    focus = editor.runtime.selection.focus
    assert focus.block_id == "enote_a" and focus.offset == 0


# ===========================================================================
# Bookmarks: the "This document" list and the Marks panel flow
# ===========================================================================


def test_this_document_link_dialog_lists_document_places(build: Callable[..., Any]) -> None:
    """The link dialog's "This document" tab is a place list: the top of the
    document first, then the document's actual bookmarks (the user's 'which
    bookmark can I pick?' report)."""
    editor = build(doc=link_doc())
    editor.set_selection(caret("lp", 0))
    editor.runtime.dispatch(add_bookmark_cmd("intro"))

    editor.open_link_dialog("")
    pop = editor._ribbon_ctl.active_pop
    assert pop is not None
    places = pop.findChild(QListWidget)
    assert places is not None
    assert [places.item(i).text() for i in range(places.count())] == [
        "Top of the Document",
        "Bookmarks",
        "intro",
    ]
    # The section label is not a place, so it is not selectable. (PySide6's
    # ItemFlag is a plain Flag enum, so compare by truthiness, not ``== 0``.)
    assert not (places.item(1).flags() & Qt.ItemFlag.ItemIsSelectable)
    editor._ribbon_ctl.close_pop()


def test_this_document_link_dialog_lists_headings_under_their_label(
    build: Callable[..., Any],
) -> None:
    """Headings appear under their own label, indented by level, ahead of the
    bookmarks (the / OOXML 'Place in This Document' list)."""
    editor = build(doc=heading_doc())
    editor.open_link_dialog("")
    pop = editor._ribbon_ctl.active_pop
    assert pop is not None
    places = pop.findChild(QListWidget)
    assert places is not None
    texts = [places.item(i).text() for i in range(places.count())]
    assert texts == [
        "Top of the Document",
        "Headings",
        "First",
        "    Second",
    ]
    editor._ribbon_ctl.close_pop()


def test_picking_the_top_of_the_document_links_there(build: Callable[..., Any]) -> None:
    """Choosing "Top of the Document" + Apply puts a ``#_top`` link on the
    caret and leaves the caret after the inserted label."""
    editor = build(doc=heading_doc())
    editor.set_selection(caret("h1", 0))

    editor.open_link_dialog("")
    pop = editor._ribbon_ctl.active_pop
    # An empty URL opens on the Web address tab; pick the place tab first,
    # which is what the mode swap is for.
    next(b for b in pop.findChildren(QPushButton) if b.text() == "This document").click()
    places = pop.findChild(QListWidget)
    assert places is not None
    places.setCurrentRow(0)  # Top of the Document
    next(b for b in pop.findChildren(QPushButton) if b.text() == "Apply").click()

    run = editor.runtime.doc.blocks[0].runs[0]
    assert run.text == "Top of the Document"
    assert run.style.link == "#_top"
    assert editor.runtime.selection.focus.offset == len("Top of the Document")


def test_picking_a_heading_links_to_its_toc_bookmark(
    build: Callable[..., Any],
) -> None:
    """Choosing a heading + Apply synthesizes a hidden ``_Toc`` bookmark on
    that heading and links the caret to it."""
    editor = build(doc=heading_doc())
    editor.set_selection(caret("h2", 0))

    editor.open_link_dialog("")
    pop = editor._ribbon_ctl.active_pop
    next(b for b in pop.findChildren(QPushButton) if b.text() == "This document").click()
    places = pop.findChild(QListWidget)
    assert places is not None
    # row 0 = Top, 1 = "Headings" label, 2 = "First", 3 = "    Second"
    places.setCurrentRow(3)
    next(b for b in pop.findChildren(QPushButton) if b.text() == "Apply").click()

    bookmarks = editor.runtime.doc.bookmarks or {}
    assert [n for n in bookmarks if n.startswith("_Toc")] == ["_Toc000000001"]
    assert bookmarks["_Toc000000001"].start.block_id == "h2"
    run = editor.runtime.doc.blocks[1].runs[0]
    assert run.text == "Second"
    assert run.style.link == "#_Toc000000001"


def test_marks_panel_adds_lists_jumps_and_deletes_a_bookmark(build: Callable[..., Any]) -> None:
    """The Marks panel is a real manager: an added bookmark is listed, Go-to
    jumps to it, and Delete removes it from the document."""
    editor = build(doc=link_doc())
    editor.set_selection(caret("lp", 4))  # point bookmark at the caret
    editor.runtime.dispatch(add_bookmark_cmd("spot"))

    editor.toggle_bookmarks()
    nav = editor._navigator
    assert nav is not None
    editor.refresh_bookmarks()

    def has_button(text: str) -> bool:
        return any(b.text() == text for b in nav.marks_host.findChildren(QPushButton))

    assert has_button("spot")

    # Jump: reveal puts the selection on the bookmark's range.
    editor.reveal_bookmark("spot")
    assert editor.runtime.selection.focus.block_id == "lp"

    # Delete via the same command the panel's delete button dispatches.
    from solidwriting.editor.commands import remove_bookmark_cmd

    editor.runtime.dispatch(remove_bookmark_cmd("spot"))
    editor.refresh_bookmarks()
    assert not has_button("spot")
    assert "spot" not in (editor.runtime.doc.bookmarks or {})
