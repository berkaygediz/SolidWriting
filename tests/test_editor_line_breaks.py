# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Line and Page Breaks toggles - ``Home | Paragraph``.

The four paragraph switches form a param schema (a truthy value sets, a
missing value flips it). solidwriting's model and DOCX layer have carried
``keep_with_next`` / ``keep_lines_together`` / ``page_break_before`` /
``widow_control`` for a long time; what was missing was a way to reach them,
so the gap was: capability complete, UI absent."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.editor.commands import (
    covered_paragraphs,
    para_break_value,
    set_para_props,
    toggle_para_flag,
)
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
    line_height=1.5,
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


def p(text: str) -> Paragraph:
    global _n
    pid = f"p{_n}"
    _n += 1
    return Paragraph(
        id=pid, revision=0, runs=(Run(text=text, style=replace(CHAR)),), style=replace(PARA)
    )


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=SECTION, blocks=tuple(ps))


def run(state: EditorState, cmd: object) -> tuple[Document, list[Op]]:
    trn = cmd(state)  # type: ignore[operator]
    assert trn is not None, "command produced no transaction"
    doc = state.doc
    inverses: list[Op] = []
    for op in trn.ops:
        res = apply_op(doc, op)
        doc = res.doc
        inverses.append(res.inverse)
    return doc, inverses


def undo(res: tuple[Document, list[Op]]) -> Document:
    doc, inverses = res
    for i in range(len(inverses) - 1, -1, -1):
        doc = apply_op(doc, inverses[i]).doc
    return doc


def sel(b: Paragraph, end: Paragraph | None = None) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=b.id, offset=0),
        focus=DocPosition(block_id=(end or b).id, offset=1),
    )


def para(d: Document, block_id: str) -> Paragraph:
    for b in d.blocks:
        if b.id == block_id:
            assert isinstance(b, Paragraph)
            return b
    raise AssertionError(f"paragraph {block_id} not found")


def state_of(*ps: Paragraph, selection: DocSelection | None = None) -> EditorState:
    doc = doc_of(*ps)
    return EditorState(doc=doc, selection=selection if selection is not None else sel(ps[0]))


def test_a_switch_that_is_off_turns_on_for_every_covered_paragraph() -> None:
    """toggling an unset flag turns it on across the whole selection span."""
    a, b = p("first"), p("second")
    state = state_of(a, b, selection=sel(a, b))

    doc, _ = run(state, toggle_para_flag("keep_with_next"))

    assert para(doc, a.id).style.keep_with_next is True
    assert para(doc, b.id).style.keep_with_next is True


def test_a_switch_that_is_already_on_turns_off() -> None:
    """the toggle reads its own last value - on becomes off in one click."""
    a = p("only")
    state = state_of(a)
    doc, _ = run(state, toggle_para_flag("keep_lines_together"))
    assert para(doc, a.id).style.keep_lines_together is True

    again, _ = run(EditorState(doc=doc, selection=sel(a)), toggle_para_flag("keep_lines_together"))
    assert para(again, a.id).style.keep_lines_together is False


def test_undo_puts_every_paragraph_back_how_it_was() -> None:
    """each flag is its own SetParaStyleOp, so undo restores the whole span."""
    a, b = p("first"), p("second")
    state = state_of(a, b, selection=sel(a, b))

    doc, inverses = run(state, toggle_para_flag("page_break_before"))
    assert para(doc, a.id).style.page_break_before is True
    assert para(doc, b.id).style.page_break_before is True

    restored = undo((doc, inverses))
    assert para(restored, a.id).style.page_break_before is None
    assert para(restored, b.id).style.page_break_before is None


def test_a_mixed_selection_reads_off_so_one_click_brings_the_span_on() -> None:
    """OOXML reports a half-on range as off; one click then turns all of it on."""
    a, b = p("first"), p("second")
    base = state_of(a, b, selection=sel(a, b))
    doc, _ = run(base, set_para_props({"keep_with_next": True}))
    doc, _ = run(
        EditorState(doc=doc, selection=sel(b)), set_para_props({"keep_with_next": False})
    )

    mixed = EditorState(doc=doc, selection=sel(a, b))
    assert para_break_value(mixed.doc, mixed.selection, "keep_with_next") is False

    out, _ = run(mixed, toggle_para_flag("keep_with_next"))
    assert para(out, a.id).style.keep_with_next is True
    assert para(out, b.id).style.keep_with_next is True


def test_widow_control_is_on_unless_the_file_turned_it_off() -> None:
    """OOXML's default is an ON widow control, so an absent flag reads on."""
    a = p("only")
    state = state_of(a)

    assert para_break_value(state.doc, state.selection, "widow_control") is True
    off, _ = run(state, toggle_para_flag("widow_control"))
    assert para(off, a.id).style.widow_control is False
    assert para_break_value(off, state.selection, "widow_control") is False


def test_the_toggle_reaches_every_flag_the_line_and_page_group_offers() -> None:
    """the four flags of Line and Page Breaks group, one by one."""
    a = p("only")
    for flag in ("keep_with_next", "keep_lines_together", "page_break_before"):
        state = state_of(a)
        doc, _ = run(state, toggle_para_flag(flag))
        assert para(doc, a.id).style.__getattribute__(flag) is True


def test_a_document_with_no_selection_changes_nothing() -> None:
    """no selection at all -> the command produces no transaction."""
    a = p("only")
    state = EditorState(doc=doc_of(a), selection=None)
    assert toggle_para_flag("keep_with_next")(state) is None
    assert covered_paragraphs(state.doc, state.selection) == ()


def test_an_unknown_flag_is_rejected() -> None:
    """typos fail loudly instead of silently patching an unknown field."""
    a = p("only")
    state = state_of(a)
    with pytest.raises(ValueError):
        toggle_para_flag("no_such_flag")(state)
