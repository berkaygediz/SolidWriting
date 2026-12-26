# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The copy payload keeps whole blocks and names them for an in-process paste.

A paragraph-only ``text/html`` round trip loses tables, images, shapes and
equations and re-parses a whole large document (61 s for the 13k-page fixture).
The payload therefore carries the copied blocks themselves behind a token, and
the two external flavors only within a size that another application could
usefully accept.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtCore import QMimeData

from solidwriting.editor.commands import insert_block_fragment
from solidwriting.editor.state import EditorState
from solidwriting.input import clipboard as clipboard_module
from solidwriting.input.clipboard import (
    CONTENT_MIME,
    ClipboardContent,
    ClipboardFlavors,
    clear_content,
    clipboard_payload_for,
    content_for_token,
    register_content,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    InlineImage,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_block
from solidwriting.ui.clipboard_adapter import attach_content, content_from_mime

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
_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


@pytest.fixture(autouse=True)
def _forget_the_last_copy() -> None:
    clear_content()
    yield
    clear_content()


def para(block_id: str, text: str) -> Paragraph:
    runs = (Run(text=text, style=_CHAR),) if text else ()
    return Paragraph(id=block_id, revision=0, runs=runs, style=_PARA)


def image(block_id: str) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:abc",
        width_px=40,
        height_px=30,
        align="left",
        media_id="abc",
    )


def table(block_id: str) -> TableBlock:
    cell = TableCell(id=f"{block_id}-cell", blocks=(para(f"{block_id}-para", "cell"),))
    return TableBlock(
        id=block_id,
        revision=0,
        rows=(TableRow(cells=(cell,)),),
        col_fractions=(1.0,),
    )


def doc_of(*blocks: object) -> Document:
    return Document(section=_SECTION, blocks=tuple(blocks))  # type: ignore[arg-type]


def select_all(doc: Document) -> DocSelection:
    first = doc.blocks[0]
    last = doc.blocks[-1]
    end = len(text_of_block(doc, last.id))
    return DocSelection(
        anchor=DocPosition(first.id, 0),
        focus=DocPosition(last.id, end),
    )


def test_a_local_copy_is_named_on_the_payload() -> None:
    content = ClipboardContent(blocks=None, fragment=None)
    mime = QMimeData()
    attach_content(mime, content)

    assert mime.hasFormat(CONTENT_MIME)
    assert content_from_mime(mime) is content


def test_a_foreign_payload_has_no_in_process_content() -> None:
    mime = QMimeData()
    mime.setHtml("<p>x</p>")
    mime.setText("x")
    assert content_from_mime(mime) is None


def test_mime_from_flavors_names_its_own_content_only() -> None:
    foreign = QMimeData()
    foreign.setHtml("x")
    assert content_from_mime(foreign) is None

    payload = ClipboardFlavors(
        html="<p>x</p>",
        text="x",
        content=ClipboardContent(fragment=None, blocks=None),
    )
    from solidwriting.ui.clipboard_adapter import mime_from_flavors

    local = mime_from_flavors(payload)
    assert content_from_mime(local) is not None


def test_an_older_token_no_longer_resolves() -> None:
    older = register_content(ClipboardContent(fragment=None, blocks=None))
    mime = QMimeData()
    attach_content(mime, ClipboardContent(fragment=None, blocks=None))

    # A newer copy replaces the single live slot.
    register_content(ClipboardContent(fragment=None, blocks=None))
    assert content_for_token(older) is None
    assert content_from_mime(mime) is None


def test_the_payload_of_a_select_all_copy_carries_whole_blocks() -> None:
    doc = doc_of(image("i0"), para("p1", "one"), table("t2"))
    payload = clipboard_payload_for(doc, DocPosition("i0", 0), DocPosition("t2", 0))

    assert payload is not None
    assert payload.content is not None
    assert payload.content.blocks is not None
    assert [block.id for block in payload.content.blocks.blocks] == ["i0", "p1", "t2"]
    # The block payload keeps the image and the table; the external flavors can
    # only carry the text those formats understand.
    assert payload.html != ""
    assert payload.text == "one"


def test_a_range_starting_on_an_image_still_makes_a_payload() -> None:
    # `extract_fragment` needs paragraph endpoints and would raise here; the
    # block payload describes the range and the external flavors keep the text.
    doc = doc_of(image("i0"), para("p1", "one"))
    payload = clipboard_payload_for(doc, DocPosition("i0", 0), DocPosition("p1", 3))

    assert payload is not None
    assert payload.content is not None
    assert payload.content.blocks is not None
    assert payload.content.fragment is not None
    assert payload.text == "one"


def test_a_huge_selection_skips_the_external_html_flavor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(clipboard_module, "EXTERNAL_HTML_MAX_CHARS", 4)
    doc = doc_of(para("p1", "a much longer paragraph"))
    payload = clipboard_payload_for(doc, DocPosition("p1", 0), DocPosition("p1", 23))

    assert payload is not None
    assert payload.html == ""
    assert payload.text == "a much longer paragraph"
    assert payload.content is not None
    assert payload.content.blocks is not None


def test_a_huge_copy_keeps_only_the_block_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(clipboard_module, "EXTERNAL_FRAGMENT_MAX_CHARS", 4)
    doc = doc_of(para("p1", "a much longer paragraph"))
    payload = clipboard_payload_for(doc, DocPosition("p1", 0), DocPosition("p1", 23))

    assert payload is not None
    assert payload.content is not None
    assert payload.content.blocks is not None
    assert payload.content.fragment is None
    assert payload.html == ""
    assert payload.text == ""


def test_an_inline_image_drops_the_html_flavor_instead_of_the_copy(
) -> None:
    # ``_run_to_html`` cannot express an inline image, and refusing the copy
    # made a Select-All on a document with one pasted image fail outright.
    # The block payload carries the image, so only the foreign flavor goes.
    image_style = replace(_CHAR, inline_image=InlineImage(
        src="session-local", media_id="abc", width_px=20, height_px=30,
    ))
    picture = Paragraph(
        id="p1",
        revision=0,
        runs=(Run(text="before", style=_CHAR), Run(text="\ufffc", style=image_style)),
        style=_PARA,
    )
    doc = doc_of(picture)
    payload = clipboard_payload_for(doc, DocPosition("p1", 0), DocPosition("p1", 7))

    assert payload is not None and payload.content is not None
    assert payload.content.blocks is not None
    assert payload.html == ""
    # The plain flavor keeps the object-replacement character the run holds.
    assert payload.text.replace("\ufffc", "") == "before"


def test_a_copied_table_survives_into_the_pasted_document() -> None:
    source = doc_of(image("i0"), para("p1", "one"), table("t2"))
    payload = clipboard_payload_for(
        source, DocPosition("i0", 0), DocPosition("t2", 0)
    )
    assert payload is not None and payload.content is not None
    blocks = payload.content.blocks
    assert blocks is not None

    target = doc_of(para("t1", "seed"))
    selection = DocSelection(anchor=DocPosition("t1", 0), focus=DocPosition("t1", 4))
    txn = insert_block_fragment(blocks)(EditorState(doc=target, selection=selection))
    assert txn is not None
    after = txn.ops[0].doc  # type: ignore[union-attr]

    # OOXML's trailing-paragraph rule adds one after the table.
    assert [block.kind for block in after.blocks] == [
        "image",
        "paragraph",
        "table",
        "paragraph",
    ]
    assert after.blocks[2].id != "t2"
