# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for insertEndnoteCmd.

``insertEndnoteCmd`` inserts a superscript numbered marker at a collapsed body
caret, seeds ``Document.endnotes[noteId]`` with an empty paragraph, renumbers
later refs and drops inherited note-marker style from the new runs."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import insert_endnote_cmd
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import Op, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders ------------------------

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = 0


def p(*runs: Run) -> Paragraph:
    global _n
    pid = f"p{_n}"
    _n += 1
    return Paragraph(id=pid, revision=0, runs=runs, style=PARA)


def run(text: str, style: dict[str, object] | None = None) -> Run:
    return Run(text=text, style=replace(CHAR, **(style or {})))  # type: ignore[arg-type]


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(ps))


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def sel_range(block_id: str, start: int, end: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=block_id, offset=start),
        focus=DocPosition(block_id=block_id, offset=end),
    )


def run_cmd(state: EditorState, cmd: object) -> tuple[Document, list[Op]]:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "no transaction"
    doc = state.doc
    inverses: list[Op] = []
    for op in trn.ops:
        res = apply_op(doc, op)
        inverses.insert(0, res.inverse)
        doc = res.doc
    return doc, inverses


def undo(doc: Document, inverses: list[Op]) -> Document:
    for inv in inverses:
        doc = apply_op(doc, inv).doc
    return doc


def ref_run(doc: Document) -> Run | None:
    for block in doc.blocks:
        if isinstance(block, Paragraph):
            for r in block.runs:
                if r.style.endnote_ref is not None:
                    return r
    return None




def test_inserts_a_superscript_reference_at_the_caret_and_creates_the_endnote_body() -> None:
    """inserts a superscript reference at the caret and creates the endnote body"""
    a = p(run("hello"))
    state = EditorState(doc=doc_of(a), selection=caret(a.id, 5))
    doc, _ = run_cmd(state, insert_endnote_cmd())

    ref = ref_run(doc)
    assert ref is not None
    assert ref.text == "1"
    assert ref.style.vertical_align == "super"
    note_id = ref.style.endnote_ref
    assert note_id is not None
    assert doc.endnotes is not None
    assert note_id in doc.endnotes
    assert len(doc.endnotes[note_id]) == 1
    # The body is empty and ready for typing; footnotes are untouched.
    assert "".join(r.text for r in doc.endnotes[note_id][0].runs) == ""
    assert doc.footnotes is None


def test_is_a_no_op_without_a_collapsed_body_selection() -> None:
    """is a no-op without a collapsed body selection"""
    a = p(run("x"))
    assert insert_endnote_cmd()(EditorState(doc=doc_of(a), selection=None)) is None
    # Non-collapsed range → no insert.
    assert insert_endnote_cmd()(EditorState(doc=doc_of(a), selection=sel_range(a.id, 0, 1))) is None


def test_renumbers_a_later_endnote_reference_when_one_is_inserted_before_it() -> None:
    """renumbers a later endnote reference when one is inserted before it"""
    # Paragraph already carries an endnote ref "1" after the word "tail".
    a = p(
        run("head "),
        run("tail"),
        run("1", {"vertical_align": "super", "endnote_ref": "en_existing"}),
    )
    before = replace(
        doc_of(a), endnotes={"en_existing": (p(run("old note", {"font_size_px": 12})),)}
    )
    # Caret sits at offset 0 - before the existing ref.
    state = EditorState(doc=before, selection=caret(a.id, 0))
    doc, _ = run_cmd(state, insert_endnote_cmd())

    para = doc.blocks[0]
    assert isinstance(para, Paragraph)
    refs = [r for r in para.runs if r.style.endnote_ref]
    # new ref is 1, the pre-existing one bumps to 2
    assert [r.text for r in refs] == ["1", "2"]


def test_does_not_inherit_a_preceding_footnote_marker_s_ref_flag() -> None:
    """does not inherit a preceding footnote marker's ref flag"""
    # Caret sits right after a footnote marker run, so style_at_runs echoes its
    # style (footnoteRef + super). The new endnote runs must drop that.
    a = p(run("body"), run("1", {"vertical_align": "super", "footnote_ref": "fn_x"}))
    state = EditorState(
        doc=replace(doc_of(a), footnotes={"fn_x": (p(run("a note")),)}),
        selection=caret(a.id, 5),
    )
    doc, _ = run_cmd(state, insert_endnote_cmd())

    ref = ref_run(doc)
    assert ref is not None
    assert ref.style.footnote_ref is None
    assert ref.style.endnote_ref is not None
    assert doc.endnotes is not None
    note_run = doc.endnotes[ref.style.endnote_ref][0].runs[0]
    assert note_run.style.footnote_ref is None
    assert note_run.style.endnote_ref is None
    assert note_run.style.vertical_align is None


def test_undoes_cleanly_restoring_the_document_to_its_prior_state() -> None:
    """undoes cleanly, restoring the document to its prior state"""
    a = p(run("hello"))
    base = doc_of(a)
    state = EditorState(doc=base, selection=caret(a.id, 5))
    doc, inverses = run_cmd(state, insert_endnote_cmd())
    assert ref_run(doc) is not None

    undone = undo(doc, inverses)
    assert ref_run(undone) is None
    assert (undone.endnotes or {}) == {}
    first = undone.blocks[0]
    assert isinstance(first, Paragraph)
    assert "".join(r.text for r in first.runs) == "hello"
