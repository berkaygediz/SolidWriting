# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the Paragraph dialog command.

Exercises the command the Paragraph dialog dispatches: ``set_para_props``
applying the paragraph-level fields (borders, shading, line-spacing rule, widow
control, vertical alignment, mirror indents, …) over the selection, and undoing
cleanly."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import set_para_props
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CellBorder,
    CharStyle,
    Document,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import Op, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders -----------------------------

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


def sel(b: Paragraph) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=b.id, offset=0),
        focus=DocPosition(block_id=b.id, offset=1),
    )


def para(d: Document, block_id: str) -> Paragraph:
    for b in d.blocks:
        if b.id == block_id:
            assert isinstance(b, Paragraph)
            return b
    raise AssertionError(f"paragraph {block_id} not found")




def test_applies_borders_shading_flags_and_restores_them_on_undo() -> None:
    """applies borders + shading + flags and restores them on undo"""
    a = p("hello")
    state = EditorState(doc=doc_of(a), selection=sel(a))
    edge = CellBorder(color="#e8710a", width_px=3, style="double")
    borders = ParaBorders(top=edge, left=edge)
    patch: dict[str, object] = {
        "borders": borders,
        "shading": "#eef4ff",
        "contextual_spacing": True,
        "widow_control": False,
        "mirror_indents": True,
        "suppress_line_numbers": True,
        "adjust_right_ind": True,
        "text_alignment": "center",
    }
    doc, inverses = run(state, set_para_props(patch))
    styled = para(doc, a.id).style
    assert styled.borders == borders
    assert styled.shading == "#eef4ff"
    assert styled.contextual_spacing is True
    assert styled.widow_control is False
    assert styled.mirror_indents is True
    assert styled.suppress_line_numbers is True
    assert styled.adjust_right_ind is True
    assert styled.text_alignment == "center"

    restored = para(undo((doc, inverses)), a.id).style
    assert restored.borders is None
    assert restored.shading is None
    assert restored.contextual_spacing is None
    assert restored.widow_control is None
    assert restored.text_alignment is None


def test_sets_a_fixed_line_spacing_rule_exact_and_undoes_back_to_the_multiplier() -> None:
    """sets a fixed line-spacing rule (exact) and undoes back to the multiplier"""
    a = p("spacing")
    state = EditorState(doc=doc_of(a), selection=sel(a))
    res = run(state, set_para_props({"line_rule": "exact", "line_height_px": 28}))
    styled = para(res[0], a.id).style
    assert styled.line_rule == "exact"
    assert styled.line_height_px == 28
    assert styled.line_height == 1.5  # multiplier untouched

    restored = para(undo(res), a.id).style
    assert restored.line_rule is None
    assert restored.line_height_px is None


def test_multiple_rule_reset_clears_any_prior_fixed_line_height() -> None:
    """multiple-rule reset clears any prior fixed line height"""
    a = replace(p("fixed"), style=replace(PARA, line_rule="atLeast", line_height_px=24))
    state = EditorState(doc=doc_of(a), selection=sel(a))
    reset_patch: dict[str, object] = {"line_height": 2, "line_rule": None, "line_height_px": None}
    res = run(state, set_para_props(reset_patch))
    styled = para(res[0], a.id).style
    assert styled.line_rule is None
    assert styled.line_height_px is None
    assert styled.line_height == 2

    restored = para(undo(res), a.id).style
    assert restored.line_rule == "atLeast"
    assert restored.line_height_px == 24


def test_applies_across_a_multi_paragraph_selection() -> None:
    """applies across a multi-paragraph selection"""
    a = p("first")
    b = p("second")
    state = EditorState(
        doc=doc_of(a, b),
        selection=DocSelection(
            anchor=DocPosition(block_id=a.id, offset=0),
            focus=DocPosition(block_id=b.id, offset=3),
        ),
    )
    res = run(state, set_para_props({"shading": "#fff3e0"}))
    assert para(res[0], a.id).style.shading == "#fff3e0"
    assert para(res[0], b.id).style.shading == "#fff3e0"
