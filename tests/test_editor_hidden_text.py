# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for hidden-run deletion protection.

A hidden (``w:vanish``) anchor paragraph must survive a Select-All → Delete:
``deleteBackward`` over a cross-paragraph selection removes the VISIBLE text and
leaves the hidden anchor paragraph (and its ``hidden`` run style) intact."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import delete_backward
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
from solidwriting.model.ops import apply_op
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


def vis(text: str) -> Paragraph:
    global _n
    pid = f"v{_n}"
    _n += 1
    return Paragraph(id=pid, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def hidden(text: str) -> Paragraph:
    global _n
    pid = f"h{_n}"
    _n += 1
    style = replace(CHAR, hidden=True)
    return Paragraph(id=pid, revision=0, runs=(Run(text=text, style=style),), style=PARA)


def run(state: EditorState) -> Document:
    trn = delete_backward()(state)
    assert trn is not None, "no transaction"
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc




def test_survives_select_all_delete_spanning_it() -> None:
    """
    "survives Select-All → Delete spanning it"
    """
    a = vis("AAA")
    anchor = hidden("secret")
    b = vis("BBB")
    doc = Document(section=SECTION, blocks=(a, anchor, b))
    # Select-all over the VISIBLE range (start of first visible → end of last visible).
    state = EditorState(
        doc=doc,
        selection=DocSelection(
            anchor=DocPosition(block_id=a.id, offset=0),
            focus=DocPosition(block_id=b.id, offset=3),
        ),
    )
    out = run(state)
    survivor = next(
        (
            bl
            for bl in out.blocks
            if isinstance(bl, Paragraph) and any(r.text == "secret" for r in bl.runs)
        ),
        None,
    )
    assert survivor is not None  # hidden anchor preserved
    assert survivor.runs[0].style.hidden is True
    # visible text is gone
    visible_text = "".join(
        r.text
        for bl in out.blocks
        if isinstance(bl, Paragraph)
        for r in bl.runs
        if not r.style.hidden
    )
    assert visible_text == ""
