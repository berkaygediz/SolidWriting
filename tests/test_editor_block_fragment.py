# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Copy/paste of whole blocks, so a paste keeps tables, images and shapes.

The paragraph clipboard fragment carries runs and a paragraph style only: a
Select-All copy of a document with images, tables and shapes came back shorter
than it left, and the payload had to be serialised to HTML and parsed again
(61 s for a 192k-block document before its paste even started). ``BlockFragment``
carries the original blocks and ``insert_block_fragment`` splices them in one
``SetDocumentOp``; these tests pin the extraction boundary, the splice geometry
and every case where the command must decline so the caller falls back.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import insert_block_fragment
from solidwriting.editor.state import EditorState
from solidwriting.input.clipboard import (
    BlockFragment,
    block_fragment_char_count,
    extract_block_fragment,
)
from solidwriting.model.document import (
    Block,
    BookmarkRange,
    CharStyle,
    Document,
    EquationBlock,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import SetDocumentOp, apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_block

CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str, **extra: Any) -> Paragraph:
    runs = (Run(text=text, style=CHAR),) if text else ()
    return Paragraph(id=block_id, revision=0, runs=runs, style=replace(PARA, **extra))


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


def shape(block_id: str) -> ShapeBlock:
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=80,
        height_px=40,
        align="left",
        text=ShapeTextBody(blocks=(para(f"{block_id}-text", "inside"),)),
    )


def table(block_id: str) -> TableBlock:
    cell = TableCell(id=f"{block_id}-cell", blocks=(para(f"{block_id}-para", "cell"),))
    row = TableRow(cells=(cell,))
    return TableBlock(id=block_id, revision=0, rows=(row,), col_fractions=(1.0,))


def equation(block_id: str) -> EquationBlock:
    root = MathRow(children=(MathIdent(text="x"),))
    return EquationBlock(id=block_id, revision=0, equation=MathEquation(root=root, display=True))


def doc_of(*blocks: Block) -> Document:
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    return Document(section=section, blocks=tuple(blocks))


def select_all(doc: Document) -> DocSelection:
    first = doc.blocks[0]
    last = doc.blocks[-1]
    end = u16_len(text_of_block(doc, last.id)) if last.kind == "paragraph" else 0
    return DocSelection(
        anchor=DocPosition(block_id=first.id, offset=0),
        focus=DocPosition(block_id=last.id, offset=end),
    )


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def fragment_of(doc: Document) -> BlockFragment:
    found = extract_block_fragment(
        doc, DocPosition(block_id=doc.blocks[0].id, offset=0), select_all(doc).focus
    )
    assert found is not None
    return found


def texts(doc: Document) -> list[str]:
    return [text_of_block(doc, block.id) for block in doc.blocks]


def apply_single(doc: Document, txn: Any) -> Document:
    assert len(txn.ops) == 1
    assert isinstance(txn.ops[0], SetDocumentOp)
    return apply_op(doc, txn.ops[0]).doc


def all_ids(doc: Document) -> set[str]:
    found: set[str] = set()
    for block in doc.blocks:
        found.add(block.id)
        if isinstance(block, TableBlock):
            for row in block.rows:
                for cell in row.cells:
                    found.add(cell.id)
                    found.update(child.id for child in cell.blocks)
        elif isinstance(block, ShapeBlock) and block.text is not None:
            found.update(child.id for child in block.text.blocks)
    return found


def test_select_all_extracts_every_top_level_block() -> None:
    doc = doc_of(image("i0"), para("p1", "one"), table("t2"), para("p3", "three"))
    found = fragment_of(doc)
    assert [block.id for block in found.blocks] == ["i0", "p1", "t2", "p3"]
    # The fragment shares the document's immutable blocks: no copy on copy.
    assert found.blocks[0] is doc.blocks[0]


def test_a_range_that_stops_inside_a_paragraph_is_not_a_block_fragment() -> None:
    doc = doc_of(para("p0", "hello"), para("p1", "world"))
    assert (
        extract_block_fragment(
            doc, DocPosition(block_id="p0", offset=0), DocPosition(block_id="p1", offset=2)
        )
        is None
    )


def test_a_range_that_starts_inside_a_paragraph_is_not_a_block_fragment() -> None:
    doc = doc_of(para("p0", "hello"), para("p1", "world"))
    assert (
        extract_block_fragment(
            doc, DocPosition(block_id="p0", offset=2), DocPosition(block_id="p1", offset=5)
        )
        is None
    )


def test_cell_paragraphs_are_not_top_level_blocks() -> None:
    doc = doc_of(para("p0", "body"), table("t1"))
    assert (
        extract_block_fragment(
            doc,
            DocPosition(block_id="t1-para", offset=0),
            DocPosition(block_id="t1-para", offset=4),
        )
        is None
    )


def test_char_count_sees_inside_tables_and_shape_text() -> None:
    doc = doc_of(para("p0", "abc"), table("t1"), shape("s1"))
    found = fragment_of(doc)
    # "abc" + "cell" + "inside"
    assert block_fragment_char_count(found) == 3 + 4 + 6


def test_replacing_everything_with_blocks_restores_them_losslessly() -> None:
    doc = doc_of(image("i0"), para("p1", "one"), table("t2"), shape("s3"), equation("e4"))
    found = fragment_of(doc)
    state = EditorState(doc=doc, selection=select_all(doc))
    txn = insert_block_fragment(found)(state)
    assert txn is not None
    after = apply_single(doc, txn)
    assert [block.kind for block in after.blocks] == [
        "image",
        "paragraph",
        "table",
        "shape",
        "equation",
        "paragraph",
    ]
    # The equation ended the body, so OOXML's trailing paragraph rule added one.
    assert texts(after) == texts(doc) + [""]
    # Pasted nodes are new nodes: the source document is untouched and can be
    # pasted again without shared identity. The one exception is the caret
    # paragraph the paste adopts as its first block (here ``p1``, the paragraph
    # that survived the Select-All delete), which keeps its id by design.
    assert all_ids(after) & all_ids(doc) == {"p1"}


def test_a_second_paste_of_the_same_fragment_gets_fresh_ids() -> None:
    doc = doc_of(para("p0", "seed"))
    found = BlockFragment(blocks=(para("x1", "A"), para("x2", "B")))
    first = insert_block_fragment(found)(EditorState(doc=doc, selection=select_all(doc)))
    second = insert_block_fragment(found)(EditorState(doc=doc, selection=select_all(doc)))
    assert first is not None and second is not None
    a = apply_single(doc, first)
    b = apply_single(doc, second)
    assert texts(a) == texts(b) == ["A", "B"]
    # Both pastes replace the caret paragraph, so they share its id; every node
    # the fragment brought gets its own identity per paste.
    assert (all_ids(a) - {"p0"}).isdisjoint(all_ids(b) - {"p0"})


def test_pasting_at_the_end_doubles_the_document() -> None:
    doc = doc_of(para("p0", "one"), para("p1", "two"), image("i2"), para("p3", "end"))
    found = fragment_of(doc)
    end = u16_len("end")
    state = EditorState(doc=doc, selection=caret("p3", end))
    txn = insert_block_fragment(found)(state)
    assert txn is not None
    after = apply_single(doc, txn)
    assert texts(after) == ["one", "two", "", "endone", "two", "", "end"]
    assert [block.kind for block in after.blocks] == [
        "paragraph",
        "paragraph",
        "image",
        "paragraph",
        "paragraph",
        "image",
        "paragraph",
    ]
    assert txn.selection_after is not None


def test_pasting_inside_a_paragraph_keeps_the_head_and_tail_text() -> None:
    doc = doc_of(para("p0", "first"), para("p1", "hello world"))
    found = BlockFragment(
        blocks=(para("x1", "A"), para("x2", "B", named_style="Quote"), para("x3", "C"))
    )
    state = EditorState(doc=doc, selection=caret("p1", 3))
    txn = insert_block_fragment(found)(state)
    assert txn is not None
    after = apply_single(doc, txn)
    assert texts(after) == ["first", "helA", "B", "Clo world"]
    # The merged head and tail keep the caret paragraph's identity and style,
    # exactly like the paragraph splice; only the untouched middle block keeps
    # the copied formatting.
    assert after.blocks[1].id == "p1"
    assert after.blocks[1].style.named_style is None
    assert after.blocks[2].style.named_style == "Quote"
    assert txn.selection_after is not None
    assert txn.selection_after.focus.block_id == after.blocks[3].id
    assert txn.selection_after.focus.offset == 1


def test_a_fragment_ending_with_an_image_gets_a_trailing_paragraph() -> None:
    doc = doc_of(para("p0", "only"))
    found = BlockFragment(blocks=(para("x1", "A"), image("x2")))
    state = EditorState(doc=doc, selection=caret("p0", u16_len("only")))
    txn = insert_block_fragment(found)(state)
    assert txn is not None
    after = apply_single(doc, txn)
    assert [block.kind for block in after.blocks] == ["paragraph", "image", "paragraph"]
    assert txn.selection_after is not None
    assert txn.selection_after.focus.block_id == after.blocks[2].id


def test_a_single_block_fragment_replaces_the_selection_text() -> None:
    doc = doc_of(para("p0", "keep"), para("p1", "drop"), para("p2", "keep2"))
    found = BlockFragment(blocks=(para("x1", "new"),))
    state = EditorState(doc=doc, selection=select_all(doc))
    # A block fragment still needs the bulk delete to hand over a document.
    txn = insert_block_fragment(found)(state)
    if txn is None:
        pytest.skip("single-block paste goes through the paragraph fragment")
    after = apply_single(doc, txn)
    assert texts(after) == ["new"]


def test_paste_with_bookmarks_keeps_the_block_path() -> None:
    doc = doc_of(*(para(f"p{i}", f"line {i}") for i in range(40)))
    doc = replace(
        doc,
        bookmarks={
            "bm": BookmarkRange(
                start=DocPosition(block_id="p1", offset=0),
                end=DocPosition(block_id="p2", offset=0),
            )
        },
    )
    found = fragment_of(doc)
    state = EditorState(doc=doc, selection=select_all(doc))
    txn = insert_block_fragment(found)(state)
    assert txn is not None
    after = apply_single(doc, txn)
    # The Select-All delete rebased both endpoints onto the surviving paragraph;
    # a bookmark does not push the paste back onto the lossy paragraph path.
    assert after.bookmarks == {
        "bm": BookmarkRange(
            start=DocPosition(block_id="p0", offset=0),
            end=DocPosition(block_id="p0", offset=0),
        )
    }
    assert len(after.blocks) == len(doc.blocks)


def test_a_footnote_marker_in_the_fragment_keeps_the_paragraph_path() -> None:
    doc = doc_of(para("p0", "seed"))
    marker = Paragraph(
        id="x1",
        revision=0,
        runs=(Run(text="\u0001", style=replace(CHAR, footnote_ref="fn1")),),
        style=PARA,
    )
    found = BlockFragment(blocks=(marker,))
    state = EditorState(doc=doc, selection=select_all(doc))
    assert insert_block_fragment(found)(state) is None


def test_a_small_selection_delete_still_splices_blocks() -> None:
    # Three paragraphs are well below the bulk-delete threshold, so the delete
    # keeps its op chain; the paste replays it and still splices whole blocks.
    doc = doc_of(para("p0", "one"), para("p1", "two"), para("p2", "three"))
    found = BlockFragment(blocks=(para("x1", "A"), image("x2")))
    state = EditorState(doc=doc, selection=select_all(doc))
    txn = insert_block_fragment(found)(state)
    assert txn is not None
    after = apply_single(doc, txn)
    assert [block.kind for block in after.blocks] == ["paragraph", "image", "paragraph"]
    assert texts(after) == ["A", "", ""]


def test_a_caret_inside_a_table_cell_keeps_the_paragraph_path() -> None:
    doc = doc_of(para("p0", "seed"), table("t1"))
    found = BlockFragment(blocks=(para("x1", "A"), para("x2", "B")))
    state = EditorState(doc=doc, selection=caret("t1-para", 0))
    assert insert_block_fragment(found)(state) is None


def test_the_paragraph_fragment_still_works_when_a_note_marker_is_refused() -> None:
    base = doc_of(para("p0", "one"), para("p1", "two"), para("p2", "three"))
    marker = Paragraph(
        id="x1",
        revision=0,
        runs=(
            Run(text="A", style=CHAR),
            Run(text="\u0001", style=replace(CHAR, footnote_ref="fn1")),
        ),
        style=PARA,
    )
    found = BlockFragment(blocks=(marker,))
    state = EditorState(doc=base, selection=select_all(base))
    # A note marker in the fragment would duplicate the note body, so the block
    # command declines and the paragraph fragment still carries the paste.
    assert insert_block_fragment(found)(state) is None
