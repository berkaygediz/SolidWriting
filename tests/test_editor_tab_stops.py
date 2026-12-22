# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Home > Paragraph > Tabs."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from solidwriting.editor.commands import set_tab_stops_cmd
from solidwriting.editor.state import EditorState
from solidwriting.model.document import (
    MAX_TAB_STOPS,
    TAB_POS_MAX_PX,
    TAB_POS_MIN_PX,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TabStop,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.stylesheet import NamedStyle, Stylesheet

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

# The stylesheet side of: a named style that supplies ONE stop at
# 96px (1440 twips = 1"), so a paragraph can inherit it and then clear it.
TABBED = Stylesheet(
    styles=(
        NamedStyle(
            id="Tabbed",
            name="Tabbed",
            char={},
            para={"tab_stops": (TabStop(pos_px=96),)},
        ),
    ),
    default_style_id="Tabbed",
)

_n = 0


def para(*stops: TabStop, named_style: str | None = None) -> Paragraph:
    """A paragraph carrying ``stops`` directly - what DOCX import leaves after
    the style resolver has flattened the named style into ``p.style``."""
    global _n
    _n += 1
    return Paragraph(
        id=f"p{_n}",
        revision=0,
        runs=(Run(text="Hello", style=CHAR),),
        style=replace(PARA, tab_stops=stops or None, named_style=named_style),
    )


def doc_of(*paras: Paragraph, sheet: Stylesheet | None = None) -> Document:
    return Document(section=SECTION, blocks=tuple(paras), stylesheet=sheet)


def state_over(doc: Document, block_id: str, offset: int = 0) -> EditorState:
    at = DocPosition(block_id=block_id, offset=offset)
    return EditorState(doc=doc, selection=DocSelection(anchor=at, focus=at))


def state_spanning(doc: Document, first_id: str, last_id: str) -> EditorState:
    return EditorState(
        doc=doc,
        selection=DocSelection(
            anchor=DocPosition(block_id=first_id, offset=0),
            focus=DocPosition(block_id=last_id, offset=0),
        ),
    )


def run(state: EditorState, cmd: Any) -> tuple[EditorState, Any]:
    """Dispatch a command and apply its ops, returning the resulting state."""
    trn = cmd(state)
    if trn is None:
        return state, None
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return EditorState(doc=doc, selection=trn.selection_after), trn


def stops_of(doc: Document, block_id: str) -> tuple[TabStop, ...]:
    block = next(b for b in doc.blocks if b.id == block_id)
    assert isinstance(block, Paragraph)
    return tuple(block.style.tab_stops or ())


# ---------------------------------------------------------------------------
# set / clear


def test_a_new_stop_lands_on_the_paragraph_and_sorts() -> None:
    """set stops are appended then sorted by position"""
    p = para()
    state = state_over(doc_of(p), p.id)
    state, trn = run(
        state, set_tab_stops_cmd(set_stops=[TabStop(pos_px=200), TabStop(pos_px=100)])
    )
    assert trn is not None
    assert [t.pos_px for t in stops_of(state.doc, p.id)] == [100, 200]


def test_setting_a_stop_replaces_one_within_tolerance() -> None:
    """a stop within TAB_POS_EPS_PX is replaced, one outside it is added"""
    p = para(TabStop(pos_px=100))
    state = state_over(doc_of(p), p.id)
    state, trn = run(
        state, set_tab_stops_cmd(set_stops=[TabStop(pos_px=100.5, align="right")])
    )
    assert trn is not None
    assert stops_of(state.doc, p.id) == (TabStop(pos_px=100.5, align="right"),)

    state, trn = run(state, set_tab_stops_cmd(set_stops=[TabStop(pos_px=102)]))
    assert trn is not None
    assert [t.pos_px for t in stops_of(state.doc, p.id)] == [100.5, 102]


def test_clearing_a_position_takes_it_out() -> None:
    """clear drops every stop within tolerance of the position"""
    p = para(TabStop(pos_px=100), TabStop(pos_px=200))
    state = state_over(doc_of(p), p.id)
    state, trn = run(state, set_tab_stops_cmd(clear_positions=[100.0]))
    assert trn is not None
    assert [t.pos_px for t in stops_of(state.doc, p.id)] == [200]


def test_a_replace_overwrites_the_whole_direct_list() -> None:
    """replace_stops replaces the whole direct list."""
    p = para(TabStop(pos_px=100), TabStop(pos_px=200))
    state = state_over(doc_of(p), p.id)
    state, trn = run(state, set_tab_stops_cmd(replace_stops=[TabStop(pos_px=48)]))
    assert trn is not None
    assert stops_of(state.doc, p.id) == (TabStop(pos_px=48),)


# ---------------------------------------------------------------------------
# The inherited stop


def test_clearing_a_style_stop_records_an_explicit_clear() -> None:
    """clearing an inherited position keeps a `cleared` marker so it stays gone"""
    p = para(TabStop(pos_px=96), named_style="Tabbed")
    state = state_over(doc_of(p, sheet=TABBED), p.id)
    state, trn = run(state, set_tab_stops_cmd(clear_positions=[96.0]))
    assert trn is not None
    assert stops_of(state.doc, p.id) == (TabStop(pos_px=96, cleared=True),)


def test_clearing_what_is_not_inherited_leaves_no_marker() -> None:
    """a direct stop the style never supplied is simply gone"""
    p = para(TabStop(pos_px=100), named_style="Tabbed")
    state = state_over(doc_of(p, sheet=TABBED), p.id)
    state, trn = run(state, set_tab_stops_cmd(clear_positions=[100.0]))
    assert trn is not None
    assert stops_of(state.doc, p.id) == ()


def test_clear_all_empties_the_list_and_reclears_the_style() -> None:
    """clearAll drops the direct stops, then re-clears each inherited one"""
    p = para(TabStop(pos_px=48), TabStop(pos_px=96), named_style="Tabbed")
    state = state_over(doc_of(p, sheet=TABBED), p.id)
    state, trn = run(state, set_tab_stops_cmd(clear_all=True))
    assert trn is not None
    assert stops_of(state.doc, p.id) == (TabStop(pos_px=96, cleared=True),)


def test_a_stylesheet_without_tabs_adds_no_markers() -> None:
    """A stylesheet without tabs requires no markers: clearing is removal."""
    p = para(TabStop(pos_px=48))
    state = state_over(doc_of(p), p.id)
    state, trn = run(state, set_tab_stops_cmd(clear_all=True))
    assert trn is not None
    assert stops_of(state.doc, p.id) == ()


# ---------------------------------------------------------------------------
# Limits and no-ops


def test_sixty_four_stops_are_kept_and_sixty_five_are_rejected() -> None:
    """MAX_TAB_STOPS bounds both the request and the stored list"""
    p = para()
    state = state_over(doc_of(p), p.id)
    many = [TabStop(pos_px=float(10 * (i + 1))) for i in range(MAX_TAB_STOPS)]
    state, trn = run(state, set_tab_stops_cmd(replace_stops=many))
    assert trn is not None
    assert len(stops_of(state.doc, p.id)) == MAX_TAB_STOPS

    _, trn = run(state, set_tab_stops_cmd(replace_stops=[*many, TabStop(pos_px=999)]))
    assert trn is None


def test_an_out_of_range_position_is_a_no_op() -> None:
    """positions are points within +/-1584, finite"""
    p = para()
    state = state_over(doc_of(p), p.id)
    _, trn = run(state, set_tab_stops_cmd(set_stops=[TabStop(pos_px=TAB_POS_MAX_PX + 1)]))
    assert trn is None
    _, trn = run(state, set_tab_stops_cmd(set_stops=[TabStop(pos_px=float("nan"))]))
    assert trn is None
    _, trn = run(state, set_tab_stops_cmd(clear_positions=[float("inf")]))
    assert trn is None


def test_an_empty_request_is_a_no_op() -> None:
    """An empty request changes nothing."""
    p = para(TabStop(pos_px=100))
    state = state_over(doc_of(p), p.id)
    _, trn = run(state, set_tab_stops_cmd())
    assert trn is None


def test_reapplying_what_is_already_there_is_a_no_op() -> None:
    """the stops a paragraph already has do not produce a transaction"""
    p = para(TabStop(pos_px=96))
    state = state_over(doc_of(p), p.id)
    _, trn = run(state, set_tab_stops_cmd(set_stops=[TabStop(pos_px=96)]))
    assert trn is None


# ---------------------------------------------------------------------------
# Undo shape


def test_every_affected_paragraph_lands_in_one_transaction() -> None:
    """One gesture makes one undo step, however many paragraphs it covers."""
    a = para(TabStop(pos_px=100))
    b = para(TabStop(pos_px=100))
    state = state_spanning(doc_of(a, b), a.id, b.id)
    state, trn = run(state, set_tab_stops_cmd(clear_positions=[100.0]))
    assert trn is not None
    assert len(trn.ops) == 2
    assert stops_of(state.doc, a.id) == ()
    assert stops_of(state.doc, b.id) == ()


def test_the_default_interval_moves_the_document_in_the_same_step() -> None:
    """`default` clamps into [1, 1584] points and travels with the paragraph ops"""
    p = para(TabStop(pos_px=100))
    doc = doc_of(p)
    assert doc.default_tab_stop_px is None
    state = state_over(doc, p.id)
    state, trn = run(state, set_tab_stops_cmd(default_tab_px=96.0))
    assert trn is not None
    assert state.doc.default_tab_stop_px == 96.0
    # Laid down first, so the whole-document replace cannot erase the patch.
    assert trn.ops[0].type == "setDocument"

    state, trn = run(state, set_tab_stops_cmd(default_tab_px=0.0))
    assert trn is not None
    assert state.doc.default_tab_stop_px == TAB_POS_MIN_PX
