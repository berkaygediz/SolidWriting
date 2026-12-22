# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for noteAtPosition + deleteNoteCmd.

``noteAtPosition`` detects the footnote/endnote marker run under the caret;
``deleteNoteCmd`` removes the marker run, drops the note body and renumbers the
remaining refs of the same kind - one undoable transaction."""

from __future__ import annotations

from dataclasses import replace
from typing import Literal

from solidwriting.editor.commands import NoteAt, delete_note_cmd, note_at_position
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

# --- builders ---------------------------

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


def ref_texts(doc: Document, key: Literal["footnote_ref", "endnote_ref"]) -> list[str]:
    out: list[str] = []
    for block in doc.blocks:
        if isinstance(block, Paragraph):
            for r in block.runs:
                if getattr(r.style, key):
                    out.append(r.text)
    return out




def test_detects_a_footnote_marker_under_the_caret_and_reports_its_kind_id() -> None:
    """detects a footnote marker under the caret and reports its kind + id"""
    a = p(run("body"), run("1", {"vertical_align": "super", "footnote_ref": "fn_a"}))
    doc = replace(doc_of(a), footnotes={"fn_a": (p(run("note body")),)})
    # Caret right after the marker run.
    assert note_at_position(doc, DocPosition(block_id=a.id, offset=5)) == NoteAt(
        kind="footnote", id="fn_a"
    )
    # Caret in the plain text before the marker → no note.
    assert note_at_position(doc, DocPosition(block_id=a.id, offset=2)) is None


def test_detects_an_endnote_marker_and_returns_none_for_a_non_paragraph_missing_block() -> None:
    """Detects an endnote marker and returns None for a non-paragraph / missing block."""
    a = p(run("x"), run("1", {"vertical_align": "super", "endnote_ref": "en_a"}))
    doc = replace(doc_of(a), endnotes={"en_a": (p(run("note")),)})
    assert note_at_position(doc, DocPosition(block_id=a.id, offset=2)) == NoteAt(
        kind="endnote", id="en_a"
    )
    assert note_at_position(doc, DocPosition(block_id="nope", offset=0)) is None




def test_removes_the_marker_run_deletes_the_body_and_renumbers_later_footnotes() -> None:
    """removes the marker run, deletes the body, and renumbers later footnotes"""
    # Two footnotes: "1" (fn_a) then "2" (fn_b). Delete the first.
    a = p(run("alpha"), run("1", {"vertical_align": "super", "footnote_ref": "fn_a"}))
    b = p(run("beta"), run("2", {"vertical_align": "super", "footnote_ref": "fn_b"}))
    doc = replace(
        doc_of(a, b),
        footnotes={
            "fn_a": (p(run("first note", {"font_size_px": 12})),),
            "fn_b": (p(run("second note", {"font_size_px": 12})),),
        },
    )
    state = EditorState(doc=doc, selection=caret(a.id, 6))

    after, _ = run_cmd(state, delete_note_cmd("footnote", "fn_a"))
    # fn_a body gone, fn_b remains and renumbers to "1".
    assert after.footnotes is not None
    assert "fn_a" not in after.footnotes
    assert "fn_b" in after.footnotes
    assert ref_texts(after, "footnote_ref") == ["1"]
    # The deleted marker run is gone from paragraph a; its text ("alpha") stays.
    pa = after.blocks[0]
    assert isinstance(pa, Paragraph)
    assert not any(r.style.footnote_ref for r in pa.runs)
    assert "".join(r.text for r in pa.runs) == "alpha"


def test_keeps_an_empty_run_when_the_marker_was_the_paragraph_s_only_run() -> None:
    """keeps an empty run when the marker was the paragraph's only run"""
    a = p(run("1", {"vertical_align": "super", "footnote_ref": "fn_only"}))
    doc = replace(doc_of(a), footnotes={"fn_only": (p(run("body")),)})
    state = EditorState(doc=doc, selection=caret(a.id, 1))
    after, _ = run_cmd(state, delete_note_cmd("footnote", "fn_only"))
    pa = after.blocks[0]
    assert isinstance(pa, Paragraph)
    assert len(pa.runs) == 1
    assert pa.runs[0].text == ""
    assert pa.runs[0].style.footnote_ref is None
    assert pa.runs[0].style.vertical_align is None


def test_is_a_no_op_for_an_unknown_note_id() -> None:
    """is a no-op for an unknown note id"""
    a = p(run("x"))
    cmd = delete_note_cmd("footnote", "missing")
    assert cmd(EditorState(doc=doc_of(a), selection=None)) is None


def test_undoes_cleanly_restoring_marker_numbering_and_body() -> None:
    """undoes cleanly, restoring marker, numbering and body"""
    a = p(run("one"), run("1", {"vertical_align": "super", "endnote_ref": "en_a"}))
    b = p(run("two"), run("2", {"vertical_align": "super", "endnote_ref": "en_b"}))
    base = replace(doc_of(a, b), endnotes={"en_a": (p(run("A")),), "en_b": (p(run("B")),)})
    state = EditorState(doc=base, selection=caret(a.id, 4))
    after, inverses = run_cmd(state, delete_note_cmd("endnote", "en_a"))
    assert ref_texts(after, "endnote_ref") == ["1"]

    undone = undo(after, inverses)
    assert ref_texts(undone, "endnote_ref") == ["1", "2"]
    assert undone.endnotes is not None
    assert "en_a" in undone.endnotes
    assert "en_b" in undone.endnotes


def test_typing_after_a_note_number_is_not_superscript() -> None:
    r""""Text typed after a footnote or endnote number is not superscript".

    The note marker's char style (footnote_ref / endnote_ref + vertical_align
    "super") marks the NUMBER itself. Typing right after it with no pending
    style inherits the char to the left, so without the guard the new text
    stays raised - another superscript number instead of body text. The
    inherited typing style drops the marker flags (and the superscript they
    carry) so the text is plain body text again."""
    from solidwriting.model.ops import insert_text_in_runs  # noqa: PLC0415

    for ref_key in ("footnote_ref", "endnote_ref"):
        marker = run("1", {"vertical_align": "super", ref_key: "fn_x"})
        base = (marker,)
        typed = insert_text_in_runs(base, 1, " after", None)
        # The typed text lands in the last run (normalize_runs may merge it
        # with the marker, so match on content, not index).
        added = typed[-1]
        assert "after" in added.text
        assert added.style.footnote_ref is None
        assert added.style.endnote_ref is None
        assert added.style.vertical_align is None
