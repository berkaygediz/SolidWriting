# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for apply_page_setup + section breaks.

``pageSetupAt`` seeds page-setup geometry from the caret's section (``doc.section``
or the section-break paragraph ahead of it); ``apply_page_setup`` writes
``breakType`` + line numbering there (``None`` geometry clears them) and undo
restores; ``insertSectionBreak`` carries the section's line numbering onto the
new break."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.editor.commands import apply_page_setup, insert_section_break, page_setup_at
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    CharStyle,
    Document,
    LineNumbering,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.ops import Op, apply_op
from solidwriting.model.position import DocPosition, DocSelection

# --- builders --------------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = 0


def para(text: str) -> Paragraph:
    global _n
    pid = f"p{_n}"
    _n += 1
    return Paragraph(
        id=pid,
        revision=0,
        runs=(
            Run(
                text=text,
                style=CharStyle(
                    font_family="Georgia, serif",
                    font_size_px=14,
                    bold=False,
                    italic=False,
                    underline=False,
                    strikethrough=False,
                    color="#000",
                ),
            ),
        ),
        style=ParaStyle(
            align="left",
            line_height=1.35,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        ),
    )


def doc_state(blocks: tuple[Paragraph, ...], offset: int = 0) -> EditorState:
    pos = DocPosition(block_id=blocks[0].id, offset=offset)
    return EditorState(
        doc=Document(section=SECTION, blocks=blocks),
        selection=DocSelection(anchor=pos, focus=pos),
    )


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


def section_break_of(doc: Document, index: int = 0) -> SectionBreak:
    block = doc.blocks[index]
    assert isinstance(block, Paragraph)
    assert block.style.section_break is not None
    return block.style.section_break




def test_seeds_defaults_from_doc_section() -> None:
    """seeds defaults from doc.section"""
    a = para("hello")
    geo = page_setup_at(doc_state((a,)))
    assert geo.break_type is None
    assert geo.line_numbering is None


def test_writes_break_type_line_numbering_to_doc_section_and_undoes_cleanly() -> None:
    """writes breakType + lineNumbering to doc.section and undoes cleanly"""
    a = para("body")
    state = doc_state((a,))
    geo = replace(
        page_setup_at(state),
        break_type="evenPage",
        line_numbering=LineNumbering(count_by=2, restart="newSection", distance_px=24),
    )
    doc, inverses = run(state, apply_page_setup(geo))
    assert doc.section.break_type == "evenPage"
    assert doc.section.line_numbering == LineNumbering(
        count_by=2, restart="newSection", distance_px=24
    )
    # undo restores the bare section
    back = undo((doc, inverses))
    assert back.section.break_type is None
    assert back.section.line_numbering is None


def test_clearing_break_type_line_numbering_none_geometry_removes_them() -> None:
    """Clearing breakType/lineNumbering (None geometry) removes them."""
    a = para("body")
    seeded = replace(SECTION, break_type="oddPage", line_numbering=LineNumbering(count_by=5))
    pos = DocPosition(block_id=a.id, offset=0)
    state = EditorState(
        doc=Document(section=seeded, blocks=(a,)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    geo = page_setup_at(state)
    assert geo.break_type == "oddPage"
    assert geo.line_numbering == LineNumbering(count_by=5)
    doc, inverses = run(state, apply_page_setup(replace(geo, break_type=None, line_numbering=None)))
    assert doc.section.break_type is None
    assert doc.section.line_numbering is None
    back = undo((doc, inverses))
    assert back.section.break_type == "oddPage"
    assert back.section.line_numbering == LineNumbering(count_by=5)




def test_patches_the_section_break_paragraph_s_type_props_line_numbering_and_undoes() -> None:
    """patches the section-break paragraph's type + props.lineNumbering and undoes"""
    head = para("section one")
    head = replace(
        head,
        style=replace(
            head.style,
            section_break=SectionBreak(
                type="nextPage",
                props=SectionPatch(
                    page_width_px=816,
                    page_height_px=1056,
                    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
                ),
            ),
        ),
    )
    tail = para("section two")
    pos = DocPosition(block_id=head.id, offset=0)
    state = EditorState(
        doc=Document(section=SECTION, blocks=(head, tail)),
        selection=DocSelection(anchor=pos, focus=pos),
    )

    geo = page_setup_at(state)
    assert geo.break_type == "nextPage"
    assert geo.line_numbering is None

    doc, inverses = run(
        state,
        apply_page_setup(
            replace(geo, break_type="oddPage", line_numbering=LineNumbering(count_by=3))
        ),
    )
    brk = section_break_of(doc)
    assert brk.type == "oddPage"
    assert brk.props.line_numbering == LineNumbering(count_by=3)

    back = undo((doc, inverses))
    brk0 = section_break_of(back)
    assert brk0.type == "nextPage"
    assert brk0.props.line_numbering is None


def test_insert_section_break_carries_the_section_s_line_numbering_onto_the_new_break() -> None:
    """insertSectionBreak carries the section's line numbering onto the new break"""
    a = para("body")
    pos = DocPosition(block_id=a.id, offset=1)
    lined = replace(SECTION, line_numbering=LineNumbering(count_by=2))
    state = EditorState(
        doc=Document(section=lined, blocks=(a,)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    doc, _ = run(state, insert_section_break())
    brk = section_break_of(doc)
    assert brk.type == "nextPage"
    assert brk.props.line_numbering == LineNumbering(count_by=2)


# --- binding gutter (w:pgMar/@w:gutter) -------------------------


def test_seeds_the_binding_gutter_from_doc_section() -> None:
    """pageSetupAt reads gutter_px off the document-final section (0.0 = none)."""
    a = para("hello")
    assert page_setup_at(doc_state((a,))).gutter_px == 0.0

    pos = DocPosition(block_id=a.id, offset=0)
    bound = EditorState(
        doc=Document(section=replace(SECTION, gutter_px=36.0), blocks=(a,)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    assert page_setup_at(bound).gutter_px == 36.0


def test_writes_the_binding_gutter_to_doc_section_and_undoes_cleanly() -> None:
    """apply_page_setup writes gutter_px to doc.section and undo puts 0.0 back."""
    a = para("body")
    state = doc_state((a,))
    doc, inverses = run(state, apply_page_setup(replace(page_setup_at(state), gutter_px=36.0)))
    assert doc.section.gutter_px == 36.0

    back = undo((doc, inverses))
    assert back.section.gutter_px == 0.0


def test_the_gutter_patches_a_section_break_paragraph_too() -> None:
    """A mid-document section carries its own gutter on its break paragraph."""
    head = para("section one")
    head = replace(
        head,
        style=replace(
            head.style,
            section_break=SectionBreak(
                type="nextPage",
                props=SectionPatch(
                    page_width_px=816,
                    page_height_px=1056,
                    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
                ),
            ),
        ),
    )
    tail = para("section two")
    pos = DocPosition(block_id=head.id, offset=0)
    state = EditorState(
        doc=Document(section=SECTION, blocks=(head, tail)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    # the break inherits doc.section's gutter until it declares one
    assert page_setup_at(state).gutter_px == 0.0

    doc, inverses = run(
        state, apply_page_setup(replace(page_setup_at(state), gutter_px=48.0))
    )
    assert section_break_of(doc).props.gutter_px == 48.0

    back = undo((doc, inverses))
    # the inverse restores the patch as it was: gutter absent, so it inherits again
    assert section_break_of(back).props.gutter_px is None


def test_insert_section_break_carries_the_binding_gutter_onto_the_new_break() -> None:
    """insertSectionBreak snapshots the section's gutter like it does line numbering."""
    a = para("body")
    pos = DocPosition(block_id=a.id, offset=1)
    bound = replace(SECTION, gutter_px=72.0)
    state = EditorState(
        doc=Document(section=bound, blocks=(a,)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    doc, _ = run(state, insert_section_break())
    assert section_break_of(doc).props.gutter_px == 72.0


# --- page vertical alignment (w:vAlign) ---------------------------


def test_page_valign_is_read_from_the_section_and_round_trips_through_apply() -> None:
    """page_setup_at surfaces w:vAlign; apply writes the same value back."""
    a = para("body")
    state = doc_state((a,))
    assert page_setup_at(state).valign is None  # "top" is stored as nothing

    doc, _ = run(
        state, apply_page_setup(replace(page_setup_at(state), valign="center"))
    )
    assert doc.section.valign == "center"


def test_a_mid_document_section_carries_its_own_valign_on_its_break() -> None:
    """A break paragraph carries its own valign instead of the document's."""
    head = para("section one")
    head = replace(
        head,
        style=replace(
            head.style,
            section_break=SectionBreak(
                type="nextPage",
                props=SectionPatch(
                    page_width_px=816,
                    page_height_px=1056,
                    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
                    valign="bottom",
                ),
            ),
        ),
    )
    # the caret sits on the break PARAGRAPH, so page_setup_at reads its section
    pos = DocPosition(block_id=head.id, offset=0)
    state = EditorState(
        doc=Document(section=SECTION, blocks=(head,)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    assert page_setup_at(state).valign == "bottom"

    doc, _ = run(
        state, apply_page_setup(replace(page_setup_at(state), valign="both"))
    )
    # the break is patched, the document's own section is left alone
    assert section_break_of(doc).props.valign == "both"
    assert doc.section.valign is None


# --- mirror margins (w:mirrorMargins) ---------------------------


def test_mirror_margins_land_in_the_same_transaction_as_the_geometry() -> None:
    """One undo step: the section patch AND the document-wide flag move together."""
    state = doc_state((para("body"),))
    assert state.doc.mirror_margins is False

    geo = replace(
        page_setup_at(state),
        margin_px=PageMargins(top=96, right=96, bottom=96, left=120),
    )
    trn = apply_page_setup(geo, mirror_margins=True)(state)
    assert trn is not None
    # the whole-document replace goes FIRST so it cannot erase the section patch
    assert [op.type for op in trn.ops] == ["setDocument", "setSectionProps"]

    doc, inverses = run(state, apply_page_setup(geo, mirror_margins=True))
    assert doc.mirror_margins is True
    assert doc.section.margin_px.left == 120

    back = undo((doc, inverses))
    assert back.mirror_margins is False
    assert back.section.margin_px.left == 96


def test_a_geometry_only_change_leaves_the_mirror_flag_alone() -> None:
    """The default mirror_margins=None must not emit a document-wide op."""
    state = doc_state((para("body"),))
    trn = apply_page_setup(replace(page_setup_at(state), gutter_px=36.0))(state)
    assert trn is not None
    assert all(op.type != "setDocument" for op in trn.ops)


def test_the_flag_is_not_rewritten_when_the_document_already_holds_it() -> None:
    """Asking for the flag the document already holds emits no setDocument."""
    state = doc_state((para("body"),))
    doc, _ = run(state, apply_page_setup(page_setup_at(state), mirror_margins=True))
    assert doc.mirror_margins is True

    again = EditorState(doc=doc, selection=state.selection)
    trn = apply_page_setup(page_setup_at(again), mirror_margins=True)(again)
    assert trn is not None
    assert all(op.type != "setDocument" for op in trn.ops)


def test_page_colour_applies_only_to_the_caret_governing_section() -> None:
    """Per-section scope (the Design tab's "why do all pages get it?" question).

    A single-section document has exactly one section, so a colour fills every
    page - OOXML's own behaviour. With a break in place the two sides must keep
    SEPARATE colours: the break's props govern the first section, doc.section
    the one after it, and neither apply may reach across."""
    first = para("one")
    head = replace(
        first,
        style=replace(
            first.style,
            section_break=SectionBreak(
                type="nextPage",
                props=SectionPatch(
                    page_width_px=816,
                    page_height_px=1056,
                    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
                ),
            ),
        ),
    )
    tail = para("two")
    pos = DocPosition(block_id=head.id, offset=1)
    state = EditorState(
        doc=Document(section=SECTION, blocks=(head, tail)),
        selection=DocSelection(anchor=pos, focus=pos),
    )
    doc, inverses = run(
        state,
        apply_page_setup(replace(page_setup_at(state), page_color_hex="#ff0000")),
    )
    assert section_break_of(doc, 0).props.page_color_hex == "#ff0000"
    assert doc.section.page_color_hex is None, "the first section leaked past the break"

    # caret in the section AFTER the break -> doc.section only
    pos2 = DocPosition(block_id=tail.id, offset=1)
    state2 = EditorState(doc=doc, selection=DocSelection(anchor=pos2, focus=pos2))
    doc2, _ = run(
        state2,
        apply_page_setup(replace(page_setup_at(state2), page_color_hex="#00ff00")),
    )
    assert doc2.section.page_color_hex == "#00ff00"
    assert (
        section_break_of(doc2, 0).props.page_color_hex == "#ff0000"
    ), "the second apply overwrote section one"
