# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for Font dialog commands.

Commands behind's Font dialog: the caps / small-caps / double-strike
quick toggles (``toggleCharStyle``) and the dialog's Apply patch
(``set_char_style``). Both restyle the selected runs and must round-trip cleanly
through undo."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import set_char_style, toggle_char_style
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

# --- builders --------------------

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


def rng(b: Paragraph, from_: int, to: int) -> DocSelection:
    return DocSelection(
        anchor=DocPosition(block_id=b.id, offset=from_),
        focus=DocPosition(block_id=b.id, offset=to),
    )


def first_run(doc: Document) -> Run:
    block = doc.blocks[0]
    assert isinstance(block, Paragraph)
    return block.runs[0]




def test_applies_caps_over_the_selection_and_undo_restores_it() -> None:
    """applies caps over the selection and undo restores it"""
    a = p("hello")
    state = EditorState(doc=doc_of(a), selection=rng(a, 0, 5))
    res = run(state, toggle_char_style("caps"))
    assert first_run(res[0]).style.caps is True
    back = undo(res)
    assert first_run(back).style.caps is None


def test_toggles_small_caps_and_double_strikethrough_off_again_when_already_set() -> None:
    """toggles smallCaps and doubleStrikethrough off again when already set"""
    a = replace(
        p("hi"),
        runs=(Run(text="hi", style=replace(CHAR, small_caps=True, double_strikethrough=True)),),
    )
    state = EditorState(doc=doc_of(a), selection=rng(a, 0, 2))
    assert first_run(run(state, toggle_char_style("small_caps"))[0]).style.small_caps is False
    assert (
        first_run(run(state, toggle_char_style("double_strikethrough"))[0])
        .style.double_strikethrough
        is False
    )


def test_is_a_no_op_on_a_collapsed_caret() -> None:
    """is a no-op on a collapsed caret"""
    a = p("x")
    collapsed = EditorState(doc=doc_of(a), selection=rng(a, 0, 0))
    assert toggle_char_style("caps")(collapsed) is None




def test_bakes_underline_style_position_scaling_spacing_kerning_emphasis_and_effects() -> None:
    """bakes underline style/color, position, scaling, spacing, kerning, emphasis and effects"""

    # indent - split with a backslash continuation so the docstring VALUE stays
    # one verbatim string (precedent: test_page_groups.py).
    a = p("styled")
    state = EditorState(doc=doc_of(a), selection=rng(a, 0, 6))
    patch: dict[str, object] = {
        "underline": True,
        "underline_style": "wave",
        "underline_color": "#ff0000",
        "position_px": 3,
        "width_scale_pct": 150,
        "letter_spacing_px": 1.5,
        "kerning_min_px": 8,
        "emphasis_mark": "dot",
        "outline": True,
        "shadow": True,
        "fit_text_px": 120,
    }
    doc, inverses = run(state, set_char_style(patch))
    s = first_run(doc).style
    assert s.underline is True
    assert s.underline_style == "wave"
    assert s.underline_color == "#ff0000"
    assert s.position_px == 3
    assert s.width_scale_pct == 150
    assert s.letter_spacing_px == 1.5
    assert s.kerning_min_px == 8
    assert s.emphasis_mark == "dot"
    assert s.outline is True
    assert s.shadow is True
    assert s.fit_text_px == 120

    back = undo((doc, inverses))
    b = first_run(back).style
    assert b.underline is False
    assert b.underline_style is None
    assert b.position_px is None
    assert b.emphasis_mark is None
    assert b.outline is None
    assert b.fit_text_px is None


def test_turns_boolean_effects_off_by_patching_explicit_false_dialog_s_clear_path() -> None:
    """turns boolean effects off by patching explicit false (dialog's clear path)"""
    a = replace(
        p("E"),
        runs=(Run(text="E", style=replace(CHAR, caps=True, small_caps=True, outline=True)),),
    )
    state = EditorState(doc=doc_of(a), selection=rng(a, 0, 1))
    doc, _ = run(state, set_char_style({"caps": False, "small_caps": False, "outline": False}))
    s = first_run(doc).style
    assert s.caps is False
    assert s.small_caps is False
    assert s.outline is False


def test_clears_underline_style_color_by_patching_absent() -> None:
    """Clears underline style/color by patching absent."""
    a = replace(
        p("u"),
        runs=(
            Run(
                text="u",
                style=replace(
                    CHAR,
                    underline=True,
                    underline_style="double",
                    underline_color="#00ff00",
                ),
            ),
        ),
    )
    state = EditorState(doc=doc_of(a), selection=rng(a, 0, 1))
    doc, _ = run(
        state,
        set_char_style({"underline": False, "underline_style": None, "underline_color": None}),
    )
    s = first_run(doc).style
    assert s.underline is False
    assert s.underline_style is None
    assert s.underline_color is None
