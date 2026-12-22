# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for insertSymbolCmd.

``insertSymbolCmd`` inserts a symbol-font glyph run (OOXML ``w:sym``) at the
caret: decoded glyph as the run text, ``font_family`` stamped with the symbol
face, ``symbol`` carrying ``{font, char}`` (upper-cased hex) for round-trip."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import insert_symbol_cmd
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    SymbolGlyph,
)
from solidwriting.model.ops import Op, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders -------------------------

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


def para(text: str) -> Paragraph:
    return Paragraph(
        id="p1", revision=0, runs=(Run(text=text, style=replace(CHAR)),), style=replace(PARA)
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


def para0(doc: Document) -> Paragraph:
    for b in doc.blocks:
        if isinstance(b, Paragraph):
            return b
    raise AssertionError("no paragraph block")




def caret_end(doc: Document) -> DocSelection:
    pos = DocPosition(block_id=para0(doc).id, offset=5)
    return DocSelection(anchor=pos, focus=pos)


def test_inserts_a_w_sym_run_carrying_the_marker_decoded_glyph_and_symbol_font() -> None:
    """inserts a w:sym run carrying the marker, decoded glyph, and symbol font"""
    doc = doc_of(para("Hello"))
    state = EditorState(doc=doc, selection=caret_end(doc))
    res = run(state, insert_symbol_cmd("Wingdings", "F0E0"))
    sym = next((r for r in para0(res[0]).runs if r.style.symbol), None)
    assert sym is not None
    assert sym.style.symbol == SymbolGlyph(font="Wingdings", char="F0E0")
    assert sym.text == chr(0xF0E0)  # decoded glyph, not the hex
    assert sym.style.font_family == "Wingdings, sans-serif"


def test_upper_cases_the_stored_hex_code_point_and_inherits_the_surrounding_style() -> None:
    """upper-cases the stored hex code point and inherits the surrounding style"""
    doc = doc_of(para("Hello"))
    state = EditorState(doc=doc, selection=caret_end(doc))
    res = run(state, insert_symbol_cmd("Symbol", "f0b7"))
    sym = next((r for r in para0(res[0]).runs if r.style.symbol), None)
    assert sym is not None and sym.style.symbol is not None
    assert sym.style.symbol.char == "F0B7"
    assert sym.style.font_size_px == 14  # inherited from the caret's run


def test_undo_removes_the_inserted_glyph_and_restores_the_original_text() -> None:
    """undo removes the inserted glyph and restores the original text"""
    doc = doc_of(para("Hello"))
    state = EditorState(doc=doc, selection=caret_end(doc))
    res = run(state, insert_symbol_cmd("Wingdings", "F04A"))
    assert any(r.style.symbol for r in para0(res[0]).runs)
    back = undo(res)
    assert not any(r.style.symbol for r in para0(back).runs)
    assert "".join(r.text for r in para0(back).runs) == "Hello"


def test_returns_none_when_there_is_no_selection_nothing_to_insert_into() -> None:
    """Returns None when there is no selection (nothing to insert into)."""
    doc = doc_of(para("Hello"))
    assert insert_symbol_cmd("Wingdings", "F0E0")(
        EditorState(doc=doc, selection=None)
    ) is None
