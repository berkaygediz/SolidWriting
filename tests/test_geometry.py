# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.layout.geometry."""

from __future__ import annotations

import gc
import math
from dataclasses import replace

import pytest
from unified_libs.math.layout import empty_box
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.layout import geometry
from solidwriting.layout.geometry import (
    BandScope,
    CaretRect,
    CellHit,
    ColumnBoundaryHit,
    DocumentEdges,
    InlineEquationRange,
    LineEdges,
    ObjectHit,
    PageSelectionRects,
    Rect,
    RowBoundaryHit,
    ShapeScope,
    TableMoveHandleHit,
    caret_rect,
    caret_rect_for_block,
    caret_rect_for_lines,
    cell_range_rects,
    compare_positions,
    document_edges,
    hit_test,
    hit_test_behind_object,
    hit_test_cell,
    hit_test_column_boundary,
    hit_test_custom,
    hit_test_equation,
    hit_test_object,
    hit_test_row_boundary,
    hit_test_selectable_object,
    hit_test_shape,
    hit_test_table_corner,
    hit_test_table_move_handle,
    inline_equation_at,
    line_edges,
    link_at,
    list_selectable_objects,
    object_rect,
    point_on_text,
    position_in_table_column,
    position_on_adjacent_line,
    selection_rects,
    shape_text_at,
    space_mark_xs,
    table_move_affordance,
    visual_caret_step,
)
from solidwriting.layout.layout_tree import (
    CellRotation,
    InlineFragment,
    LayoutTree,
    LineBox,
    Page,
    PlacedBlock,
    PlacedCustom,
    PlacedEquation,
    PlacedImage,
    PlacedShape,
    PlacedTable,
    PlacedTableCell,
    PlacedTableRow,
    ShapeText,
)
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import CharStyle, PageMargins
from solidwriting.model.position import DocPosition, DocSelection

STYLE: CharStyle = DEFAULT_CHAR_STYLE  # 16px
#: Deterministic shim: px per UTF-16 unit at 16px (size * 0.5).
PX_PER_UNIT: float = STYLE.font_size_px * 0.5
LINE_H: float = 21.0
MARGINS = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)


@pytest.fixture(autouse=True)
def deterministic_measure():
    """Pin the measure seam to the deterministic shim for every test here.

    Other suites install their own MeasureContext through the module-global
    ``set_measure_context``; geometry's cluster advances are asserted to the
    exact 8.0 px/unit grid, so this fixture installs the default (and restores
    whatever was there) instead of relying on test ordering."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------
# Builders (hand-built trees - no engine dependency, like )


def _frag(
    text: str,
    start: int,
    *,
    x: float = 0.0,
    block_id: str = "p1",
    width: float | None = None,
    style: CharStyle = STYLE,
    **kw: object,
) -> InlineFragment:
    """A placed fragment whose width matches the deterministic shim."""
    return InlineFragment(
        block_id=block_id,
        start_offset=start,
        end_offset=start + u16_len(text),
        text=text,
        style=style,
        x=x,
        width=u16_len(text) * PX_PER_UNIT if width is None else width,
        **kw,  # type: ignore[arg-type]
    )


def _para(
    block_id: str,
    texts: list[str],
    *,
    x: float = 96.0,
    y: float = 96.0,
    style: CharStyle = STYLE,
) -> PlacedBlock:
    """One line per text; model offsets keep counting across lines (UTF-16)."""
    boxes: list[LineBox] = []
    offset = 0
    for i, text in enumerate(texts):
        frag = _frag(text, offset, block_id=block_id, style=style)
        boxes.append(LineBox(y=i * LINE_H, height=LINE_H, ascent=17.0, fragments=(frag,)))
        offset += u16_len(text)
    return PlacedBlock(block_id=block_id, x=x, y=y, first_line_index=0, lines=tuple(boxes))


def _page(
    *blocks: PlacedBlock,
    index: int = 0,
    header: tuple[PlacedBlock, ...] | None = None,
    footer: tuple[PlacedBlock, ...] | None = None,
) -> Page:
    return Page(
        index=index,
        number=index + 1,
        blocks=blocks,
        width_px=816.0,
        height_px=1056.0,
        margin_px=MARGINS,
        content_top_px=96.0,
        content_bottom_px=960.0,
        header=header,
        footer=footer,
    )


def _tree(*pages: Page) -> LayoutTree:
    return LayoutTree(pages=pages, page_width_px=816.0, page_height_px=1056.0, margin_px=MARGINS)


def _body(*blocks: PlacedBlock) -> LayoutTree:
    """A single-page body document - the usual smoke-test host."""
    return _tree(_page(*blocks))


def _pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def _two_block_doc() -> LayoutTree:
    """p1: one line "hello" (0..5); p2: "abc" (0..3) / "def" (3..6).

    Line spans (page y): p1 96..117, p2 117..138, p2 138..159."""
    return _body(_para("p1", ["hello"]), _para("p2", ["abc", "def"], y=117.0))


def _stacked(heights: list[float], x: float = 100.0, width: float = 200.0) -> LayoutTree:
    """A synthetic table whose rows are exactly ``heights`` tall, stacked from y=100."""
    y = 100.0
    rows: list[PlacedTableRow] = []
    for h in heights:
        rows.append(PlacedTableRow(y=y, height=h, cells=()))
        y += h
    table = PlacedTable(
        x=x,
        y=100.0,
        width=width,
        height=y - 100.0,
        rows=tuple(rows),
        col_widths=(width,),
    )
    block = PlacedBlock(block_id="tbl", x=x, y=100.0, first_line_index=0, lines=(), table=table)
    return _body(block)


def _cell(row: int, col: int, x: float, y: float, w: float, h: float) -> PlacedTableCell:
    return PlacedTableCell(
        x=x, y=y, width=w, height=h, origin_row=row, origin_col=col, blocks=()
    )


def _table_tree(
    col_widths: tuple[float, ...] = (200.0, 200.0), bidi_visual: bool | None = None
) -> LayoutTree:
    """A 2x2 body table at (100,100), 400x120, rows 60 tall.

    Row bottom edges: y=160 and y=220. Column boundary (LTR): x=300."""
    table = PlacedTable(
        x=100.0,
        y=100.0,
        width=400.0,
        height=120.0,
        rows=(
            PlacedTableRow(
                y=100.0,
                height=60.0,
                cells=(
                    _cell(0, 0, 100.0, 100.0, 200.0, 60.0),
                    _cell(0, 1, 300.0, 100.0, 200.0, 60.0),
                ),
            ),
            PlacedTableRow(
                y=160.0,
                height=60.0,
                cells=(
                    _cell(1, 0, 100.0, 160.0, 200.0, 60.0),
                    _cell(1, 1, 300.0, 160.0, 200.0, 60.0),
                ),
            ),
        ),
        col_widths=col_widths,
        bidi_visual=bidi_visual,
    )
    block = PlacedBlock(block_id="tbl", x=100.0, y=100.0, first_line_index=0, lines=(), table=table)
    return _body(block)


# ---------------------------------------------------------------------------



def test_thin_rows_keep_a_caret_band():
    """Grips of a 10px row reach in only 2px, leaving the 6px centre band free.

    centre of a thin row caret-clickable")."""
    tree = _stacked([40.0, 10.0, 40.0])
    x = 200.0  # inside [x, x+width]
    assert hit_test_row_boundary(tree, 0, x, 145.0) is None  # dead centre -> caret
    assert hit_test_row_boundary(tree, 0, x, 143.0) is None  # just inside the band
    assert hit_test_row_boundary(tree, 0, x, 147.0) is None
    # The edges themselves still resize.
    assert hit_test_row_boundary(tree, 0, x, 140.0).row_index == 0  # top edge
    assert hit_test_row_boundary(tree, 0, x, 141.0).row_index == 0  # within 2px reach
    assert hit_test_row_boundary(tree, 0, x, 150.0).row_index == 1  # bottom edge
    assert hit_test_row_boundary(tree, 0, x, 149.0).row_index == 1


def test_tall_rows_keep_the_full_grip_reach():
    """A shared boundary between two 40px rows still grabs the full +/-6px.

    6px grip reach on tall rows")."""
    tree = _stacked([40.0, 40.0])
    x = 200.0
    assert hit_test_row_boundary(tree, 0, x, 134.0).row_index == 0  # 6px above edge
    assert hit_test_row_boundary(tree, 0, x, 133.0) is None  # 7px above -> caret
    assert hit_test_row_boundary(tree, 0, x, 146.0).row_index == 0  # 6px below
    assert hit_test_row_boundary(tree, 0, x, 147.0) is None  # 7px below -> caret


def test_space_mark_xs_returns_one_center_per_space_left_to_right():
    """One mid-glyph center per rendered space, in increasing x."""
    frag = _frag("a b c", 0, x=96.0)  # two interior spaces at indices 1 and 3
    xs = space_mark_xs(frag)
    assert len(xs) == 2
    assert xs[0] < xs[1]
    # Stub font: 16px -> 8px/char. Space centers sit at frag.x + index*8 + 4.
    assert xs[0] == pytest.approx(frag.x + 1 * 8 + 4)
    assert xs[1] == pytest.approx(frag.x + 3 * 8 + 4)


# ---------------------------------------------------------------------------
# Index / position smoke tests


def test_compare_positions_orders_by_block_then_offset():
    tree = _two_block_doc()
    assert compare_positions(tree, _pos("p1", 0), _pos("p2", 0)) < 0
    assert compare_positions(tree, _pos("p2", 0), _pos("p1", 0)) > 0
    assert compare_positions(tree, _pos("p1", 1), _pos("p1", 3)) < 0
    assert compare_positions(tree, _pos("p1", 3), _pos("p1", 3)) == 0

    # then compares by offset - pinned here so the fallback is never "fixed".
    assert compare_positions(tree, _pos("ghost", 0), _pos("p1", 2)) == -2


def test_compare_positions_orders_across_pages_without_merging_the_whole_tree():
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc", "def"]), index=1),
    )
    assert compare_positions(tree, _pos("p1", 5), _pos("p2", 0)) < 0
    assert compare_positions(tree, _pos("p2", 0), _pos("p1", 5)) > 0
    # A page-local block order still decides before offsets on the same page.
    assert compare_positions(tree, _pos("p1", 99), _pos("p2", 0)) < 0
    # The same block never needs a page scan: offsets are its own order.
    assert compare_positions(tree, _pos("p2", 1), _pos("p2", 4)) < 0


def test_compare_positions_resolves_an_edge_image_without_the_whole_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Select All orders its endpoints against the page, not the whole doc.

    ``_tree_index`` merges every page (measured 12.4s at 64k pages), and the
    leading logo has no line entry for the body scan to find, so this was the
    first thing a Ctrl+A→Ctrl+C paid."""
    logo = PlacedBlock(
        block_id="i0",
        x=96.0,
        y=96.0,
        first_line_index=0,
        lines=(),
        image=PlacedImage(src="logo.png", width=32.0, height=32.0),
    )
    tree = _tree(
        _page(logo, _para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc"]), index=1),
    )

    def boom(*_: object, **__: object) -> object:
        raise AssertionError("the whole-tree index was built")

    monkeypatch.setattr("solidwriting.layout.geometry._tree_index", boom)
    assert compare_positions(tree, _pos("i0", 0), _pos("p2", 1)) < 0
    assert compare_positions(tree, _pos("p2", 1), _pos("i0", 0)) > 0


def test_compare_positions_keeps_a_split_block_in_document_order():
    first = PlacedBlock(
        block_id="split",
        x=96.0,
        y=96.0,
        first_line_index=0,
        lines=(
            LineBox(
                y=0.0,
                height=LINE_H,
                ascent=17.0,
                fragments=(_frag("abc", 0, block_id="split"),),
            ),
        ),
    )
    second = PlacedBlock(
        block_id="split",
        x=96.0,
        y=96.0,
        first_line_index=1,
        lines=(
            LineBox(
                y=0.0,
                height=LINE_H,
                ascent=17.0,
                fragments=(_frag("def", 3, block_id="split"),),
            ),
        ),
    )
    tree = _tree(
        _page(first, index=0),
        _page(second, index=1),
        _page(_para("p2", ["zzz"]), index=2),
    )
    assert compare_positions(tree, _pos("split", 1), _pos("split", 4)) < 0
    assert compare_positions(tree, _pos("split", 4), _pos("p2", 0)) < 0
    assert compare_positions(tree, _pos("p2", 0), _pos("split", 1)) > 0


@pytest.mark.parametrize("changed_page", [0, 1, 2])
def test_tree_index_splice_preserves_other_pages_of_split_block(changed_page):
    first = _para("split", ["abc"])
    pages = [
        _page(
            replace(
                first,
                first_line_index=index,
                lines=(
                    replace(
                        first.lines[0],
                        fragments=(_frag("abc", index * 3, block_id="split"),),
                    ),
                ),
            ),
            index=index,
        )
        for index in range(3)
    ]
    geometry.warm_tree_index(_tree(*pages))
    page = pages[changed_page]
    pages[changed_page] = replace(page, blocks=(replace(page.blocks[0], y=120.0),))
    updated = _tree(*pages)
    fresh = geometry._merge_contribs([geometry._page_contrib(page) for page in pages])
    assert geometry._tree_index(updated) == fresh


def test_hit_test_ranks_containing_lines_by_horizontal_distance():
    tree = _two_block_doc()
    assert hit_test(tree, 0, 96.0 + 20.0, 100.0) == _pos("p1", 3)  # midpoint rounds up
    # Past the line's right edge -> end of the containing line, not a neighbour.
    assert hit_test(tree, 0, 96.0 + 200.0, 100.0) == _pos("p1", 5)
    # A point in the third line's span resolves in THAT line (offsets continue).
    assert hit_test(tree, 0, 96.0 + 20.0, 145.0) == _pos("p2", 6)
    # Above all lines -> first line (after); below -> last line above (before).
    assert hit_test(tree, 0, 0.0, 10.0) == _pos("p1", 0)
    assert hit_test(tree, 0, 0.0, 900.0) == _pos("p2", 3)


def test_hit_test_on_an_empty_document_is_none():
    assert hit_test(_body(), 0, 100.0, 100.0) is None


def test_caret_rect_positions_and_clamps():
    tree = _two_block_doc()
    assert caret_rect(tree, _pos("p1", 0)) == CaretRect(
        page_index=0, x=96.0, y=96.0, height=LINE_H, angle=None
    )
    assert caret_rect(tree, _pos("p1", 5)) == CaretRect(
        page_index=0, x=136.0, y=96.0, height=LINE_H, angle=None
    )
    assert caret_rect(tree, _pos("p1", 99)) == caret_rect(tree, _pos("p1", 5))
    assert caret_rect(tree, _pos("ghost", 0)) is None


def test_caret_rect_for_lines_uses_the_preview_origin_and_line_offsets():
    """The optimistic preview maps a freshly broken paragraph like the tree.

    The three lines carry model offsets 0/2/5 (UTF-16), exactly the shape a
    re-break produces. An offset on a line start belongs to that line; an
    offset past the painted end clamps to the true paragraph length, so a
    trailing typed space can still advance the bar."""
    lines = (
        LineBox(y=0.0, height=LINE_H, ascent=17.0, fragments=(_frag("ab", 0),)),
        LineBox(y=LINE_H, height=LINE_H, ascent=17.0, fragments=(_frag("cde", 2),)),
        LineBox(y=2 * LINE_H, height=LINE_H, ascent=17.0, fragments=(_frag("f", 5),)),
    )
    assert caret_rect_for_lines(
        _pos("p1", 0),
        page_index=3,
        origin_x=96.0,
        origin_y=96.0,
        lines=lines,
        text_len=6,
    ) == CaretRect(page_index=3, x=96.0, y=96.0, height=LINE_H, angle=None)
    assert caret_rect_for_lines(
        _pos("p1", 4),
        page_index=3,
        origin_x=96.0,
        origin_y=96.0,
        lines=lines,
        text_len=6,
    ) == CaretRect(page_index=3, x=112.0, y=96.0 + LINE_H, height=LINE_H, angle=None)
    assert caret_rect_for_lines(
        _pos("p1", 99),
        page_index=3,
        origin_x=96.0,
        origin_y=96.0,
        lines=lines,
        text_len=6,
    ) == CaretRect(
        page_index=3,
        x=104.0,
        y=96.0 + 2 * LINE_H,
        height=LINE_H,
        angle=None,
    )
    # No lines (an empty paragraph before breaking) must not invent a caret.
    assert (
        caret_rect_for_lines(
            _pos("p1", 0),
            page_index=3,
            origin_x=96.0,
            origin_y=96.0,
            lines=(),
        )
        is None
    )


def test_selection_rects_cover_every_line_in_document_order():
    tree = _two_block_doc()
    sel = DocSelection(anchor=_pos("p1", 2), focus=_pos("p2", 5))
    rects = selection_rects(tree, sel)
    # Interior lines extend 4px past the text end (OOXML marks the line break).
    assert [(r.page_index, r.x, r.y, r.width, r.height) for r in rects] == [
        (0, 112.0, 96.0, 28.0, LINE_H),
        (0, 96.0, 117.0, 28.0, LINE_H),
        (0, 96.0, 138.0, 16.0, LINE_H),
    ]
    # Reversed anchor/focus produces the same rectangles (document order wins).
    flipped = DocSelection(anchor=_pos("p2", 5), focus=_pos("p1", 2))
    assert selection_rects(tree, flipped) == rects
    # A collapsed (caret) selection has no highlight: x2 <= x1 is dropped.
    collapsed = DocSelection(anchor=_pos("p1", 2), focus=_pos("p1", 2))
    assert selection_rects(tree, collapsed) == []

    unknown = DocSelection(anchor=_pos("ghost", 0), focus=_pos("p2", 1))
    assert selection_rects(tree, unknown) == []


def test_selection_rects_merge_only_the_pages_between_its_endpoints():
    """A multi-page selection only builds the pages between its endpoints."""
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc", "def"], y=96.0), index=1),
    )
    rects = selection_rects(tree, DocSelection(anchor=_pos("p1", 2), focus=_pos("p2", 5)))
    assert [(r.page_index, r.x, r.y, r.width) for r in rects] == [
        (0, 112.0, 96.0, 28.0),
        (1, 96.0, 96.0, 28.0),
        (1, 96.0, 117.0, 16.0),
    ]
    # Reversed endpoints produce the same page-ordered rectangles.
    assert selection_rects(
        tree, DocSelection(anchor=_pos("p2", 5), focus=_pos("p1", 2))
    ) == rects


def test_page_selection_rects_match_the_eager_build_page_by_page():
    """The lazy provider answers exactly what the eager list would put on a page."""
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc", "def"], y=96.0), index=1),
        _page(_para("p3", ["one", "two", "three"], y=96.0), index=2),
    )
    cases = [
        DocSelection(anchor=_pos("p1", 2), focus=_pos("p3", 6)),
        DocSelection(anchor=_pos("p3", 6), focus=_pos("p1", 2)),
        DocSelection(anchor=_pos("p2", 1), focus=_pos("p2", 5)),
        DocSelection(anchor=_pos("p1", 0), focus=_pos("p3", 0)),
        DocSelection(anchor=_pos("p2", 0), focus=_pos("p3", 12)),
    ]
    for sel in cases:
        eager = selection_rects(tree, sel)
        lazy = PageSelectionRects(tree, sel)
        pages = list(lazy.pages())
        # every page that carries a rect is inside the advertised range
        assert {r.page_index for r in eager} <= set(pages)
        for page in pages:
            assert list(lazy.rects(page)) == [
                r for r in eager if r.page_index == page
            ], f"page {page} of {sel}"
        # a page outside the range is empty without building anything
        assert lazy.rects(9) == ()


def test_page_selection_rects_answer_none_for_an_unknown_block():
    tree = _tree(_page(_para("p1", ["hello"]), index=0))
    lazy = PageSelectionRects(
        tree, DocSelection(anchor=_pos("ghost", 0), focus=_pos("p1", 1))
    )
    assert lazy.pages() == ()
    assert lazy.rects(0) == ()


def test_page_selection_rects_start_at_the_text_beside_a_leading_image():
    """Select All anchors at a leading logo; the highlight starts at the text.

    ``doc.blocks[0]`` may be an image (the 64k fixture leads with one). Its
    block id has no line entry, so the lazy provider would scan every page
    (~1.7s) and paint nothing; it now starts at the first text line instead."""
    logo = PlacedBlock(
        block_id="i0",
        x=96.0,
        y=96.0,
        first_line_index=0,
        lines=(),
        image=PlacedImage(src="logo.png", width=32.0, height=32.0),
    )
    tree = _tree(
        _page(logo, _para("p1", ["hello"], y=140.0), index=0),
        _page(_para("p2", ["abc", "def"]), index=1),
    )
    eager = selection_rects(
        tree, DocSelection(anchor=_pos("p1", 0), focus=_pos("p2", 3))
    )
    lazy = PageSelectionRects(
        tree, DocSelection(anchor=_pos("i0", 0), focus=_pos("p2", 3))
    )
    assert list(lazy.pages()) == [0, 1]
    for page in lazy.pages():
        assert list(lazy.rects(page)) == [
            r for r in eager if r.page_index == page
        ], page


def test_page_selection_rects_end_at_the_text_before_a_trailing_image():
    """The mirror case: a logo after the last paragraph still selects the text."""
    logo = PlacedBlock(
        block_id="i9",
        x=96.0,
        y=200.0,
        first_line_index=0,
        lines=(),
        image=PlacedImage(src="logo.png", width=32.0, height=32.0),
    )
    tree = _body(_para("p1", ["hello"]), logo)
    eager = selection_rects(tree, DocSelection(anchor=_pos("p1", 0), focus=_pos("p1", 5)))
    lazy = PageSelectionRects(
        tree, DocSelection(anchor=_pos("p1", 0), focus=_pos("i9", 0))
    )
    assert list(lazy.pages()) == [0]
    assert list(lazy.rects(0)) == eager


def test_body_page_hint_cache_reuses_and_drops_with_the_tree():
    from solidwriting.layout.geometry import _body_page_hints, _resolve_body_position

    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc"]), index=1),
    )
    _body_page_hints.clear()
    key = id(tree)
    try:
        first = _resolve_body_position(tree, _pos("p2", 1))
        assert first is not None and first[0] == 1
        assert _body_page_hints[key][1]["p2"] == 1
        second = _resolve_body_position(tree, _pos("p2", 1))
        assert second is not None and second[0] == first[0]
        del tree
        gc.collect()
        assert key not in _body_page_hints
    finally:
        _body_page_hints.clear()


def test_body_page_maxes_find_a_new_block_without_scanning(monkeypatch):
    import solidwriting.layout.geometry as geometry_module

    tree = _tree(
        _page(_para("i1", ["a"]), _para("i2", ["b"]), index=0),
        _page(_para("i5", ["c"]), index=1),
        _page(index=2),
        _page(_para("i9", ["d"]), index=3),
    )
    geometry_module._body_page_hints.clear()
    geometry_module._body_page_maxes.clear()
    seen: list[tuple[int, int]] = []
    original = geometry_module._scan_body_pages

    def record(pages: object, pos: object, lo: int, hi: int):
        seen.append((lo, hi))
        return original(pages, pos, lo, hi)  # type: ignore[arg-type]

    monkeypatch.setattr(geometry_module, "_scan_body_pages", record)
    try:
        found = geometry_module._resolve_body_position(tree, _pos("i5", 0))
        assert found is not None and found[0] == 1
        assert seen == [(1, 1)]
        assert geometry_module._body_page_maxes_for(tree) == (2, 5, 5, 9)
    finally:
        geometry_module._body_page_hints.clear()
        geometry_module._body_page_maxes.clear()


def test_body_page_maxes_skip_custom_ids_instead_of_bailing():
    """One custom id must not disable the bisect hint for the whole document.

    Non-numeric ids cannot be ordered, so they contribute nothing to a page's
    numeric maximum; the resolved page is still validated against the page, so
    a wrong hint costs the old exact scan and never a wrong answer."""
    import solidwriting.layout.geometry as geometry_module

    tree = _tree(
        _page(_para("p1", ["a"]), index=0),
        _page(_para("p2", ["b"]), index=1),
    )
    mixed = _tree(
        _page(_para("i1", ["a"]), index=0),
        _page(_para("note", ["custom"]), _para("i2", ["b"]), index=1),
        _page(_para("i9", ["c"]), index=2),
    )
    geometry_module._body_page_maxes.clear()
    try:
        assert geometry_module._body_page_maxes_for(tree) == (0, 0)
        # Validation still rejects the numeric-only hint for a custom id.
        assert geometry_module._body_page_from_maxes(tree, "p2") is None
        assert geometry_module._resolve_body_position(tree, _pos("p2", 0))[0] == 1
        # ...while the numeric pages of a mixed document keep their hints.
        assert geometry_module._body_page_maxes_for(mixed) == (1, 2, 9)
        found = geometry_module._resolve_body_position(mixed, _pos("i9", 0))
        assert found is not None and found[0] == 2
    finally:
        geometry_module._body_page_maxes.clear()


def test_caret_rect_for_block_uses_a_validated_page_hint():
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc", "def"]), index=1),
    )
    exact = caret_rect_for_block(tree, _pos("p2", 5))
    assert exact is not None
    assert caret_rect_for_block(tree, _pos("p2", 5), 1) == exact
    # A stale hint (wrong page) still resolves through the fallback scan.
    assert caret_rect_for_block(tree, _pos("p2", 5), 0) == exact
    # Out-of-range hints are ignored too.
    assert caret_rect_for_block(tree, _pos("p2", 5), 99) == exact


def test_bounded_caret_rect_skips_the_full_scan_on_a_hint_miss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A partial tree without the new block keeps the previous caret.

    The complete-tree fallback must stay for clicks and selection queries, but
    the partial-publish sync cannot pay a 64k-page scan on every slice."""
    import solidwriting.layout.geometry as geometry_module

    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(index=1),
    )
    seen: list[tuple[int, int]] = []
    original = geometry_module._scan_body_pages

    def record(pages: object, pos: object, lo: int, hi: int):
        seen.append((lo, hi))
        return original(pages, pos, lo, hi)  # type: ignore[arg-type]

    monkeypatch.setattr(geometry_module, "_scan_body_pages", record)
    pos = _pos("p2", 0)
    # The default still searches the whole tree when the hint misses.
    assert caret_rect_for_block(tree, pos, 0) is None
    assert seen == [(0, 1)]
    # The bounded partial-sync path gives up instead.
    seen.clear()
    assert caret_rect_for_block(tree, pos, 0, bounded=True) is None
    assert seen == []
    # A hint that does carry the block still resolves in bounded mode.
    hit = caret_rect_for_block(tree, _pos("p1", 3), 0, bounded=True)
    assert hit is not None
    assert seen == [(0, 0)]


def test_caret_rect_for_block_keeps_a_split_block_on_its_later_page():
    first = PlacedBlock(
        block_id="split",
        x=96.0,
        y=96.0,
        first_line_index=0,
        lines=(
            LineBox(
                y=0.0,
                height=LINE_H,
                ascent=17.0,
                fragments=(_frag("abc", 0, block_id="split"),),
            ),
        ),
    )
    second = PlacedBlock(
        block_id="split",
        x=96.0,
        y=96.0,
        first_line_index=1,
        lines=(
            LineBox(
                y=0.0,
                height=LINE_H,
                ascent=17.0,
                fragments=(_frag("def", 3, block_id="split"),),
            ),
        ),
    )
    tree = _tree(_page(first, index=0), _page(second, index=1))
    rect = caret_rect_for_block(tree, _pos("split", 5), 0)
    assert rect is not None
    assert rect.page_index == 1


def test_caret_rect_delegates_body_scope_to_the_blocks_own_page():
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc", "def"]), index=1),
    )
    pos = _pos("p2", 5)
    assert caret_rect(tree, pos) == caret_rect_for_block(tree, pos)
    assert caret_rect(tree, pos, hint_page=1) == caret_rect_for_block(tree, pos, 1)


def test_selection_rects_resolve_a_table_cell_endpoint_by_its_own_page():
    """A cell paragraph is indexed through its table, not as a top-level block."""
    cell_para = _para("cell", ["cell"], x=100.0, y=100.0)
    table = PlacedTable(
        x=100.0,
        y=100.0,
        width=200.0,
        height=60.0,
        rows=(
            PlacedTableRow(
                y=100.0,
                height=60.0,
                cells=(
                    PlacedTableCell(
                        x=100.0,
                        y=100.0,
                        width=200.0,
                        height=60.0,
                        origin_row=0,
                        origin_col=0,
                        blocks=(cell_para,),
                    ),
                ),
            ),
        ),
        col_widths=(200.0,),
    )
    tree = _tree(
        _page(
            PlacedBlock(
                block_id="tbl",
                x=100.0,
                y=100.0,
                first_line_index=0,
                lines=(),
                table=table,
            ),
            index=0,
        ),
        _page(_para("after", ["xy"], y=96.0), index=1),
    )
    rects = selection_rects(
        tree, DocSelection(anchor=_pos("cell", 1), focus=_pos("after", 2))
    )
    assert [(r.page_index, r.x, r.y, r.width) for r in rects] == [
        (0, 108.0, 100.0, 28.0),
        (1, 96.0, 96.0, 16.0),
    ]


def test_line_edges_and_position_on_adjacent_line():
    tree = _two_block_doc()
    assert line_edges(tree, _pos("p1", 0)) == LineEdges(
        home=_pos("p1", 0), end=_pos("p1", 5)
    )
    assert line_edges(tree, _pos("p2", 0)) == LineEdges(
        home=_pos("p2", 0), end=_pos("p2", 3)
    )
    assert line_edges(tree, _pos("ghost", 0)) is None

    # goal_x=116 is inside the second cluster of "abc" -> offset 3.
    assert position_on_adjacent_line(tree, _pos("p2", 0), "up", 116.0) == _pos("p1", 3)
    assert position_on_adjacent_line(tree, _pos("p1", 0), "down", 116.0) == _pos("p2", 3)

    # a missing index yields None; Python would wrap, so guarded.
    assert position_on_adjacent_line(tree, _pos("p1", 0), "up", 116.0) is None
    assert position_on_adjacent_line(tree, _pos("p2", 3), "down", 116.0) is None
    assert position_on_adjacent_line(tree, _pos("ghost", 0), "down", 116.0) is None


def test_page_local_adjacent_line_crosses_a_page_boundary():
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(_para("p2", ["abc", "def"], y=96.0), index=1),
    )
    assert line_edges(tree, _pos("p2", 0)) == LineEdges(
        home=_pos("p2", 0), end=_pos("p2", 3)
    )
    # goal_x=116 is inside the second cluster of "hello"/"abc" -> offset 3.
    assert position_on_adjacent_line(tree, _pos("p1", 0), "down", 116.0) == _pos("p2", 3)
    assert position_on_adjacent_line(tree, _pos("p2", 0), "up", 116.0) == _pos("p1", 3)
    assert position_on_adjacent_line(tree, _pos("p2", 3), "down", 116.0) is None


def test_page_local_adjacent_line_skips_an_empty_page():
    tree = _tree(
        _page(_para("p1", ["hello"]), index=0),
        _page(index=1),
        _page(_para("p2", ["abc", "def"], y=96.0), index=2),
    )
    assert position_on_adjacent_line(tree, _pos("p1", 0), "down", 116.0) == _pos("p2", 3)
    assert position_on_adjacent_line(tree, _pos("p2", 0), "up", 116.0) == _pos("p1", 3)


def test_position_in_table_column_skips_the_whole_tree_for_body_text(monkeypatch):
    import solidwriting.layout.geometry as geometry_module

    tree = _tree(_page(_para("p1", ["hello"]), index=0))

    def fail(*args: object, **kwargs: object) -> object:
        raise AssertionError("whole-tree index built for plain body text")

    monkeypatch.setattr(geometry_module, "_get_index", fail)
    assert position_in_table_column(tree, _pos("p1", 2), "down", 116.0) is None


def test_document_edges_of_body_and_of_an_empty_document():
    tree = _two_block_doc()
    assert document_edges(tree) == DocumentEdges(
        start=_pos("p1", 0), end=_pos("p2", 6)
    )
    assert document_edges(_body()) is None


def test_document_edges_skip_empty_leading_and_trailing_pages():
    tree = _tree(
        _page(index=0),
        _page(_para("p1", ["hello"]), index=1),
        _page(index=2),
    )
    assert document_edges(tree) == DocumentEdges(
        start=_pos("p1", 0), end=_pos("p1", 5)
    )


def test_empty_line_keeps_its_offset_landmark_but_no_glyphs():
    line = LineBox(y=0.0, height=LINE_H, ascent=17.0, fragments=(), empty_offset=4)
    tree = _body(
        PlacedBlock(block_id="p1", x=96.0, y=96.0, first_line_index=0, lines=(line,))
    )
    assert line_edges(tree, _pos("p1", 4)) == LineEdges(
        home=_pos("p1", 4), end=_pos("p1", 4)
    )

    assert caret_rect(tree, _pos("p1", 99)) == CaretRect(
        page_index=0, x=96.0, y=96.0, height=LINE_H, angle=None
    )
    # Blank line -> let the click pass through to whatever is underneath.
    assert point_on_text(tree, 0, 96.0, 100.0) is False
    assert hit_test(tree, 0, 96.0, 100.0) == _pos("p1", 4)


# ---------------------------------------------------------------------------
# Scope smoke tests (BandScope / ShapeScope)


def test_band_scope_indexes_only_that_pages_band_story():
    header = _para("hdr", ["Header"], x=96.0, y=40.0)
    tree = _tree(_page(_para("p1", ["body"]), header=(header,)))
    scope = BandScope(band="header", page_index=0)
    assert document_edges(tree, scope) == DocumentEdges(
        start=_pos("hdr", 0), end=_pos("hdr", 6)
    )
    # Unscoped, the band story is invisible (the index walks page.blocks only).
    assert document_edges(tree) == DocumentEdges(start=_pos("p1", 0), end=_pos("p1", 4))
    # A hit inside the band resolves against the band index…
    assert hit_test(tree, 0, 96.0 + 8.0, 44.0, scope) == _pos("hdr", 1)
    # …and body positions are unknown to it.
    assert caret_rect(tree, _pos("p1", 0), scope) is None
    # an out-of-range page yields no header.
    missing = BandScope(band="header", page_index=7)
    assert document_edges(tree, missing) is None


def test_shape_scope_shifts_the_text_boxes_to_absolute_coords():
    text = ShapeText(blocks=(_para("s1", ["in shape"], x=0.0, y=0.0),), offset_x=10.0, offset_y=5.0)
    shape = PlacedShape(preset="rect", width=120.0, height=60.0, text=text)
    block = PlacedBlock(block_id="shp", x=200.0, y=300.0, first_line_index=0, lines=(), shape=shape)
    tree = _body(block)
    scope = ShapeScope(shape="shp", page_index=0)
    assert document_edges(tree, scope) == DocumentEdges(
        start=_pos("s1", 0), end=_pos("s1", 8)
    )
    # Block origin shifts by (200+10, 300+5); offset 3 -> 3*8 = 24 px in.
    assert caret_rect(tree, _pos("s1", 3), scope) == CaretRect(
        page_index=0, x=234.0, y=305.0, height=LINE_H, angle=None
    )
    # The shape's text stays invisible to the unscoped body index.
    assert caret_rect(tree, _pos("s1", 3)) is None

    # line 41 - engine-built there): local x=28 sits
    # exactly on the cluster-4 midpoint (28) → rounds UP to offset 4.
    assert hit_test(tree, 0, 238.0, 310.0, scope) == _pos("s1", 4)
    # Unscoped, the body index has no entries at all (the shape block has no
    # lines) → None, never a stray position.
    assert hit_test(tree, 0, 238.0, 310.0) is None


# ---------------------------------------------------------------------------
# Objects (image / equation / custom / shape)


def _object_tree() -> LayoutTree:
    img = PlacedBlock(
        block_id="img1", x=100.0, y=100.0, first_line_index=0, lines=(),
        image=PlacedImage(src="sw-image:1", width=50.0, height=40.0),
    )
    bg = PlacedBlock(
        block_id="bg1", x=500.0, y=100.0, first_line_index=0, lines=(),
        image=PlacedImage(src="sw-image:2", width=50.0, height=40.0, behind=True),
    )
    eq = PlacedBlock(
        block_id="eq1", x=200.0, y=100.0, first_line_index=0, lines=(),
        equation=PlacedEquation(box=empty_box(), width=30.0, height=20.0, baseline=16.0),
    )
    cu = PlacedBlock(
        block_id="cu1", x=300.0, y=100.0, first_line_index=0, lines=(),
        custom=PlacedCustom(custom_type="embed", data={"a": 1}, width=30.0, height=20.0),
    )
    shp = PlacedBlock(
        block_id="shp1", x=400.0, y=100.0, first_line_index=0, lines=(),
        shape=PlacedShape(preset="ellipse", width=30.0, height=20.0),
    )
    # Behind-text shape (x 600..650, y 100..140): only the behind-shape fallback
    # of hitTestSelectableObject can ever select it.
    bshp = PlacedBlock(
        block_id="bshp1", x=600.0, y=100.0, first_line_index=0, lines=(),
        shape=PlacedShape(preset="rect", width=50.0, height=40.0, behind=True),
    )
    # Text drawn OVER the behind-text background (x 480..512, y 100..121).
    text = _para("p1", ["over"], x=480.0, y=100.0)
    return _body(img, bg, eq, cu, shp, bshp, text)


def test_object_hit_testing_per_layer():
    tree = _object_tree()
    assert hit_test_object(tree, 0, 120.0, 120.0) == ObjectHit(
        block_id="img1", rect=Rect(0, 100.0, 100.0, 50.0, 40.0)
    )
    # A behind-text image never wins a foreground probe…
    assert hit_test_object(tree, 0, 520.0, 110.0) is None
    assert hit_test_behind_object(tree, 0, 520.0, 110.0) == ObjectHit(
        block_id="bg1", rect=Rect(0, 500.0, 100.0, 50.0, 40.0)
    )
    assert hit_test_equation(tree, 0, 210.0, 110.0) == ObjectHit(
        block_id="eq1", rect=Rect(0, 200.0, 100.0, 30.0, 20.0)
    )
    assert hit_test_custom(tree, 0, 310.0, 110.0) == ObjectHit(
        block_id="cu1", rect=Rect(0, 300.0, 100.0, 30.0, 20.0)
    )
    assert hit_test_shape(tree, 0, 410.0, 110.0) == ObjectHit(
        block_id="shp1", rect=Rect(0, 400.0, 100.0, 30.0, 20.0)
    )
    # Off every box.
    assert hit_test_object(tree, 0, 700.0, 700.0) is None
    assert hit_test_shape(tree, 0, 410.0, 700.0) is None
    # A behind-text shape only matches the explicit behind predicate.
    assert hit_test_shape(tree, 0, 610.0, 120.0) is None
    assert hit_test_shape(tree, 0, 610.0, 120.0, lambda s: s.behind is True) == ObjectHit(
        block_id="bshp1", rect=Rect(0, 600.0, 100.0, 50.0, 40.0)
    )


def test_selectable_object_prefers_text_over_the_behind_layer():
    tree = _object_tree()
    # Foreground image wins where it is hit.
    assert hit_test_selectable_object(tree, 0, 120.0, 120.0).block_id == "img1"
    # On the glyphs in front of a behind-text image -> the text keeps the click.
    assert point_on_text(tree, 0, 505.0, 110.0) is True
    assert hit_test_selectable_object(tree, 0, 505.0, 110.0) is None
    # Just past the glyphs, still inside the behind image -> selectable there.
    assert point_on_text(tree, 0, 520.0, 110.0) is False
    assert hit_test_selectable_object(tree, 0, 520.0, 110.0).block_id == "bg1"

    # `hit_test_shape` with the behind predicate selects it.
    assert hit_test_selectable_object(tree, 0, 610.0, 120.0).block_id == "bshp1"


# ---------------------------------------------------------------------------
# Shape text box (wps:txbx) vs. the behind layer


def _shape_text_block() -> PlacedBlock:
    """A placed BEHIND shape carrying ONE text-box line - the same ShapeScope
    numbers ``test_shape_scope_shifts_the_text_boxes_to_absolute_coords`` pins:
    the inner ``_para`` sits at local (0,0) and the box insets shift it by
    (10,5), so with the block at (200,300) the line paints page x 210..274,
    y 305..326.

    ``behind=True`` reproduces the cover-sheet case: a behind-text title
    box drawn OVER a full-page behind cover image."""
    text = ShapeText(
        blocks=(_para("s1", ["in shape"], x=0.0, y=0.0),), offset_x=10.0, offset_y=5.0
    )
    shape = PlacedShape(preset="rect", width=120.0, height=60.0, text=text, behind=True)
    return PlacedBlock(block_id="shp", x=200.0, y=300.0, first_line_index=0, lines=(), shape=shape)


def _cover_tree(*, fg_image: bool = False) -> LayoutTree:
    """Full-page behind cover image + the behind shape's text-box line on top,
    optionally with a FOREGROUND image laid over the very same line."""
    cover = PlacedBlock(
        block_id="cover",
        x=0.0,
        y=0.0,
        first_line_index=0,
        lines=(),
        image=PlacedImage(src="sw-image:cover", width=816.0, height=1056.0, behind=True),
    )
    blocks: tuple[PlacedBlock, ...] = (cover, _shape_text_block())
    if fg_image:
        blocks += (
            PlacedBlock(
                block_id="img1",
                x=220.0,
                y=300.0,
                first_line_index=0,
                lines=(),
                image=PlacedImage(src="sw-image:fg", width=50.0, height=40.0),
            ),
        )
    return _body(*blocks)


def test_shape_text_at_names_the_shape_whose_text_box_line_covers_the_point():
    tree = _cover_tree()
    # On the glyphs of the box line (page x 210..274, y 305..326)...
    assert shape_text_at(tree, 0, 238.0, 310.0) == "shp"
    # ...inside the shape box but below the line -> the click passes through...
    assert shape_text_at(tree, 0, 310.0, 350.0) is None
    # ...and so does a page point outside every shape.
    assert shape_text_at(tree, 0, 700.0, 800.0) is None
    assert shape_text_at(tree, 7, 238.0, 310.0) is None


def test_a_click_on_shape_text_never_falls_through_to_the_behind_cover_image():
    """``hit_test_selectable_object``: the box's text is invisible to the
    body index, so before the new guard the point below matched NOTHING and the
    behind cover image underneath stole the click - the text could never be
    reached. Now the shape-text line answers ``None`` (text keeps it), while
    every OTHER point of the cover stays selectable exactly as before."""
    tree = _cover_tree()
    # Not body text - only a ShapeScope can see the box (the guard's own proof).
    assert point_on_text(tree, 0, 238.0, 310.0) is False
    assert hit_test_selectable_object(tree, 0, 238.0, 310.0) is None
    # Just off the glyphs, still over the full-page cover -> the behind image
    # keeps its gap (behavior preserved).
    assert hit_test_selectable_object(tree, 0, 700.0, 800.0).block_id == "cover"
    # The shape's own empty area (box 200..320 x 300..360, below the line) too.
    assert hit_test_selectable_object(tree, 0, 310.0, 350.0).block_id == "cover"


def test_a_foreground_image_still_wins_the_click_where_it_overlaps_shape_text():
    """The guard sits AFTER the foreground probes, so a front-of-text image keeps
    the click it already owned - the shape-text line must not hijack it."""
    tree = _cover_tree(fg_image=True)
    # The line is under the fg image rect (x 220..270, y 300..340)...
    assert shape_text_at(tree, 0, 238.0, 310.0) == "shp"
    # ...and the fg image still answers first (unchanged layer order).
    assert hit_test_selectable_object(tree, 0, 238.0, 310.0).block_id == "img1"
    assert hit_test_selectable_object(tree, 0, 700.0, 800.0).block_id == "cover"


def test_object_rect_and_selectable_object_list():
    tree = _object_tree()
    assert object_rect(tree, "img1") == Rect(0, 100.0, 100.0, 50.0, 40.0)
    assert object_rect(tree, "eq1") == Rect(0, 200.0, 100.0, 30.0, 20.0)
    assert object_rect(tree, "cu1") == Rect(0, 300.0, 100.0, 30.0, 20.0)
    assert object_rect(tree, "shp1") == Rect(0, 400.0, 100.0, 30.0, 20.0)
    assert object_rect(tree, "bshp1") == Rect(0, 600.0, 100.0, 50.0, 40.0)
    assert object_rect(tree, "ghost") is None
    # Page + reading order, de-duplicated; plain paragraphs are NOT objects.
    assert list_selectable_objects(tree) == ["img1", "bg1", "eq1", "cu1", "shp1", "bshp1"]


def test_point_on_text_and_link_at():
    tree = _body(_para("p1", ["go now"], style=replace(STYLE, link="https://example.com")))
    right = 96.0 + 6 * PX_PER_UNIT  # "go now" = 6 UTF-16 units
    assert point_on_text(tree, 0, 96.0, 100.0) is True
    assert point_on_text(tree, 0, right, 100.0) is True  # inclusive right edge
    assert point_on_text(tree, 0, right + 8.0, 100.0) is False
    assert point_on_text(tree, 0, 96.0, 300.0) is False  # no line there
    assert link_at(tree, 0, 96.0 + 8.0, 100.0) == "https://example.com"
    assert link_at(tree, 0, right + 8.0, 100.0) is None  # past the fragment
    assert link_at(tree, 0, 96.0, 300.0) is None  # outside every line band
    # A fragment under the point with no link -> None, not a sentinel.
    plain = _body(_para("p2", ["hi"]))
    assert link_at(plain, 0, 96.0 + 4.0, 100.0) is None


def test_page_local_click_queries_use_only_the_clicked_page():
    link = _para("p1", ["go now"], style=replace(STYLE, link="https://example.com"))
    tree = _tree(_page(index=0), _page(link, index=1))
    assert point_on_text(tree, 1, 96.0, 100.0) is True
    assert point_on_text(tree, 0, 96.0, 100.0) is False
    assert link_at(tree, 1, 96.0 + 8.0, 100.0) == "https://example.com"
    assert link_at(tree, 0, 96.0 + 8.0, 100.0) is None


@pytest.mark.parametrize("page_index", [-1, 1, 999])
def test_page_local_click_queries_ignore_out_of_range_pages(page_index: int):
    """A hover/click can arrive with a page index from the previous tree (or a
    placeholder page). Page-local lookups must report no hit, not index the
    tuple out of range."""
    tree = _body(_para("p1", ["go now"], style=replace(STYLE, link="https://example.com")))
    assert point_on_text(tree, page_index, 96.0, 100.0) is False
    assert link_at(tree, page_index, 96.0 + 8.0, 100.0) is None
    assert hit_test(tree, page_index, 96.0, 100.0) is None
    assert inline_equation_at(tree, page_index, 96.0, 100.0) is None
    assert hit_test_selectable_object(tree, page_index, 96.0, 100.0) is None


def test_inline_equation_at_returns_the_object_replacement_range():
    line = LineBox(
        y=0.0,
        height=LINE_H,
        ascent=17.0,
        fragments=(
            _frag("ab", 0, x=0.0),
            _frag("\ufffc", 2, x=16.0, width=16.0, equation=empty_box()),
        ),
    )
    tree = _body(
        PlacedBlock(block_id="p1", x=96.0, y=96.0, first_line_index=0, lines=(line,))
    )
    assert inline_equation_at(tree, 0, 96.0 + 20.0, 100.0) == InlineEquationRange(
        block_id="p1", start=2, end=3
    )
    assert inline_equation_at(tree, 0, 96.0 + 4.0, 100.0) is None  # on plain text
    assert inline_equation_at(tree, 0, 96.0 + 20.0, 300.0) is None  # off the line
    # One atomic cluster: the caret only ever sits before/after the equation.
    assert caret_rect(tree, _pos("p1", 2)).x == 112.0
    assert caret_rect(tree, _pos("p1", 3)).x == 128.0


def test_inline_equation_at_uses_only_the_clicked_page():
    line = LineBox(
        y=0.0,
        height=LINE_H,
        ascent=17.0,
        fragments=(
            _frag("ab", 0, x=0.0),
            _frag("\ufffc", 2, x=16.0, width=16.0, equation=empty_box()),
        ),
    )
    block = PlacedBlock(block_id="p1", x=96.0, y=96.0, first_line_index=0, lines=(line,))
    tree = _tree(_page(index=0), _page(block, index=1))
    assert inline_equation_at(tree, 1, 96.0 + 20.0, 100.0) == InlineEquationRange(
        block_id="p1", start=2, end=3
    )
    assert inline_equation_at(tree, 0, 96.0 + 20.0, 100.0) is None


# ---------------------------------------------------------------------------
# Table structure: column / row / cell boundaries and range rects


def test_column_boundary_hit_and_grip_distance():
    tree = _table_tree()
    assert hit_test_column_boundary(tree, 0, 300.0, 130.0) == ColumnBoundaryHit(
        table_id="tbl",
        boundary_index=0,
        x=300.0,
        table_x=100.0,
        table_width=400.0,
        page_index=0,
        table_y=100.0,
        table_height=120.0,
        col_widths=(200.0, 200.0),
        bidi_visual=False,
    )
    assert hit_test_column_boundary(tree, 0, 305.0, 130.0).x == 300.0  # within 6px
    assert hit_test_column_boundary(tree, 0, 310.0, 130.0) is None  # 7px away
    # Outer table edges are not interior boundaries.
    assert hit_test_column_boundary(tree, 0, 100.0, 130.0) is None
    # Outside the table's vertical extent / an out-of-range page.
    assert hit_test_column_boundary(tree, 0, 300.0, 90.0) is None
    assert hit_test_column_boundary(tree, 5, 300.0, 130.0) is None


def test_column_boundary_mirrors_under_bidi_visual():
    # Unequal widths so the mirror is observable (equal columns hide it) -
    tree = _table_tree(col_widths=(100.0, 300.0), bidi_visual=True)
    hit = hit_test_column_boundary(tree, 0, 400.0, 130.0)
    assert hit.boundary_index == 0  # model-order index, mirrored position
    assert hit.x == 400.0  # t.x + gridWidth - w0 = 100 + 400 - 100
    assert hit.bidi_visual is True
    assert hit.col_widths == (100.0, 300.0)
    # The LTR position (t.x + w0) is NOT a separator under bidiVisual.
    assert hit_test_column_boundary(tree, 0, 200.0, 130.0) is None


def test_row_boundary_hits_every_row_bottom_edge():
    tree = _table_tree()
    hit = hit_test_row_boundary(tree, 0, 250.0, 160.0)
    assert hit == RowBoundaryHit(
        table_id="tbl",
        row_index=0,
        y=160.0,
        row_top=100.0,
        page_index=0,
        table_x=100.0,
        table_width=400.0,
    )
    # The last placed row's bottom edge is grabbable too.
    assert hit_test_row_boundary(tree, 0, 250.0, 220.0).row_index == 1
    # 6px of reach below the edge, 7px is caret territory.
    assert hit_test_row_boundary(tree, 0, 250.0, 166.0).row_index == 0
    assert hit_test_row_boundary(tree, 0, 250.0, 167.0) is None
    # Outside the table horizontally / an out-of-range page.
    assert hit_test_row_boundary(tree, 0, 90.0, 160.0) is None
    assert hit_test_row_boundary(tree, 5, 250.0, 160.0) is None


def test_the_table_move_handle_sits_on_the_tables_top_left_corner():
    tree = _table_tree()  # a 400x120 table at (100, 100)
    assert hit_test_table_move_handle(tree, 0, 100.0, 100.0) == TableMoveHandleHit(
        table_id="tbl", page_index=0, x=100.0, y=100.0
    )
    # 3px of reach OUTSIDE the corner: the icon hangs over the table, so the
    # gap above/left of it grabs too.
    assert hit_test_table_move_handle(tree, 0, 97.0, 97.0) is not None
    assert hit_test_table_move_handle(tree, 0, 96.0, 97.0) is None
    assert hit_test_table_move_handle(tree, 0, 97.0, 96.0) is None
    # 1px past the 14px box INSIDE it - the box is drawn on the corner itself.
    assert hit_test_table_move_handle(tree, 0, 115.0, 115.0) is not None
    assert hit_test_table_move_handle(tree, 0, 116.0, 115.0) is None
    assert hit_test_table_move_handle(tree, 0, 115.0, 116.0) is None
    # Anything past the corner - the middle of the table, empty page, a page
    # the layout never produced - is nobody's handle.
    assert hit_test_table_move_handle(tree, 0, 300.0, 160.0) is None
    assert hit_test_table_move_handle(tree, 0, 200.0, 110.0) is None
    assert hit_test_table_move_handle(tree, 5, 100.0, 100.0) is None


def test_the_corner_the_handle_owns_carries_no_resize_grip():
    # OOXML puts the move icon on the corner; the resize grips own the BORDERS.
    # The left border deliberately has no column grip (it was left free for
    # this handle) and a row grip only reaches bottom edges - so probing the
    # grips first can never steal the handle's pixel.
    tree = _table_tree()
    assert hit_test_column_boundary(tree, 0, 100.0, 100.0) is None
    assert hit_test_row_boundary(tree, 0, 100.0, 100.0) is None
    assert hit_test_table_move_handle(tree, 0, 100.0, 100.0) is not None


def test_the_move_affordance_shows_the_handle_anywhere_over_the_table():
    # OOXML keeps the corner icon FINDABLE: it parks on the corner while the
    # pointer rests anywhere over the table, not just on the one pixel the
    # press grabs. The hit still names the top-left corner in both cases.
    tree = _table_tree()  # a 400x120 table at (100, 100)
    corner = table_move_affordance(tree, 0, 100.0, 100.0)
    assert corner == TableMoveHandleHit(table_id="tbl", page_index=0, x=100.0, y=100.0)
    # The middle of the table, its bottom-right quadrant, an edge cell - all
    # show the icon parked at the SAME top-left corner.
    for px, py in ((300.0, 160.0), (499.0, 219.0), (150.0, 105.0)):
        hit = table_move_affordance(tree, 0, px, py)
        assert hit == TableMoveHandleHit(
            table_id="tbl", page_index=0, x=100.0, y=100.0
        ), (px, py)
    # Outside the table, or a page the layout never produced, is nobody's.
    assert table_move_affordance(tree, 0, 99.0, 160.0) is None
    assert table_move_affordance(tree, 0, 300.0, 221.0) is None
    assert table_move_affordance(tree, 5, 300.0, 160.0) is None
    # The PRESS is narrower than the affordance: a click in a cell must still
    # place a caret, so only the corner quad grabs.
    assert hit_test_table_move_handle(tree, 0, 300.0, 160.0) is None
    assert table_move_affordance(tree, 0, 300.0, 160.0) is not None


def test_a_bottom_corner_is_a_diagonal_resize_target():
    # OOXML's bottom corners resize the whole table diagonally: a square
    # reaching 16px INTO the table plus 4px outside it.
    tree = _table_tree()  # right edge x=500, bottom edge y=220
    end = hit_test_table_corner(tree, 0, 490.0, 210.0)
    assert end is not None and end.corner == "end"
    # The painted corner point, its box and grid all ride along (the preview
    # and the commit scale from these without re-reading the tree).
    assert (end.x, end.y) == (500.0, 220.0)
    assert (end.table_x, end.table_y) == (100.0, 100.0)
    assert (end.table_width, end.table_height) == (400.0, 120.0)
    assert end.col_widths == (200.0, 200.0)
    assert end.bidi_visual is False
    assert end.row_indices == (0, 1)
    assert end.row_heights == (60.0, 60.0)
    # 4px of reach OUTSIDE the corner (the strip the grips leave alone) and
    # 16px INTO it along both edges - an inclusive square on each corner.
    assert hit_test_table_corner(tree, 0, 503.0, 223.0) is not None
    assert hit_test_table_corner(tree, 0, 505.0, 223.0) is None
    assert hit_test_table_corner(tree, 0, 484.0, 204.0) is not None
    assert hit_test_table_corner(tree, 0, 483.0, 204.0) is None
    # The bottom-LEFT corner is the height-only target.
    start = hit_test_table_corner(tree, 0, 110.0, 210.0)
    assert start is not None and start.corner == "start"
    assert (start.x, start.y) == (100.0, 220.0)
    assert hit_test_table_corner(tree, 0, 97.0, 223.0) is not None
    assert hit_test_table_corner(tree, 0, 95.0, 223.0) is None
    # Far from both corners / past the bottom band / a foreign page: none.
    assert hit_test_table_corner(tree, 0, 300.0, 210.0) is None
    assert hit_test_table_corner(tree, 0, 490.0, 225.0) is None
    assert hit_test_table_corner(tree, 5, 490.0, 210.0) is None


def test_the_bottom_corner_lands_where_the_border_grips_leave_off():
    # The corner square reaches 16px up from the bottom edge and 16px in from
    # the side, so it OVERLAPS the 6px grip bands near the very corner. The
    # grips keep those pixels only because every caller probes them first
    # (press order: column -> row -> move handle -> corner) - the corner
    # hit-test itself answers for the whole square, and the pixels no grip
    # claims (6..16px inside) are the corner's alone.
    tree = _table_tree()  # right edge x=500, bottom edge y=220
    # Inside the right border's grip band (x 494..500): the column grip wins
    # by probe order, even though the corner square covers this pixel too.
    assert hit_test_column_boundary(tree, 0, 497.0, 210.0) is not None
    assert hit_test_table_corner(tree, 0, 497.0, 210.0) is not None
    # 6..16px inside from the border, clear of the band: the corner's own.
    assert hit_test_column_boundary(tree, 0, 490.0, 210.0) is None
    assert hit_test_row_boundary(tree, 0, 490.0, 210.0) is None
    assert hit_test_table_corner(tree, 0, 490.0, 210.0) is not None
    # Same for the last row's bottom band (y 214..220) vs the corner above it:
    # the grip wins the shared pixel by probe order, the corner still answers
    # for it (the caller's order is what separates them).
    assert hit_test_row_boundary(tree, 0, 490.0, 217.0) is not None
    assert hit_test_table_corner(tree, 0, 490.0, 217.0) is not None
    # ...but 6px clear of the band the corner owns it alone.
    assert hit_test_row_boundary(tree, 0, 490.0, 210.0) is None
    # Below the band and off the table the page holds nothing at all.
    assert hit_test_table_corner(tree, 0, 490.0, 225.0) is None


def test_hit_test_cell_returns_grid_coordinates():
    tree = _table_tree()
    assert hit_test_cell(tree, 0, 150.0, 130.0) == CellHit(table_id="tbl", row=0, col=0)
    assert hit_test_cell(tree, 0, 350.0, 130.0) == CellHit(table_id="tbl", row=0, col=1)
    assert hit_test_cell(tree, 0, 150.0, 190.0) == CellHit(table_id="tbl", row=1, col=0)
    assert hit_test_cell(tree, 0, 350.0, 190.0) == CellHit(table_id="tbl", row=1, col=1)
    # Outside the table (both bounds are exclusive of the far edge).
    assert hit_test_cell(tree, 0, 505.0, 130.0) is None
    assert hit_test_cell(tree, 0, 60.0, 130.0) is None
    assert hit_test_cell(tree, 0, 150.0, 500.0) is None
    assert hit_test_cell(tree, 5, 150.0, 130.0) is None


def test_hit_test_cell_maps_a_spanning_cell_to_its_origin():
    merged = _cell(0, 0, 100.0, 100.0, 400.0, 60.0)  # colSpan=2 header cell
    second = _cell(1, 0, 100.0, 160.0, 200.0, 60.0)
    table = PlacedTable(
        x=100.0, y=100.0, width=400.0, height=120.0,
        rows=(
            PlacedTableRow(y=100.0, height=60.0, cells=(merged,)),
            PlacedTableRow(y=160.0, height=60.0, cells=(second,)),
        ),
        col_widths=(200.0, 200.0),
    )
    block = PlacedBlock(block_id="tbl", x=100.0, y=100.0, first_line_index=0, lines=(), table=table)
    tree = _body(block)
    # Any point inside the spanning cell maps to the SAME stable grid origin.
    assert hit_test_cell(tree, 0, 150.0, 130.0) == CellHit(table_id="tbl", row=0, col=0)
    assert hit_test_cell(tree, 0, 450.0, 130.0) == CellHit(table_id="tbl", row=0, col=0)


def test_hit_test_pins_a_click_into_its_table_cell():
    """A click inside a cell resolves to THAT cell's line, never a neighbour's."""
    left_para = _para("left", ["x" * 60], x=100.0, y=100.0)  # 60 * 8 = 480px
    right_para = _para("right", ["hi"], x=310.0, y=100.0)  # 16px (x 310..326)
    table = PlacedTable(
        x=100.0,
        y=100.0,
        width=400.0,
        height=120.0,
        rows=(
            PlacedTableRow(
                y=100.0,
                height=60.0,
                cells=(
                    PlacedTableCell(
                        x=100.0, y=100.0, width=200.0, height=60.0,
                        origin_row=0, origin_col=0, blocks=(left_para,),
                    ),
                    PlacedTableCell(
                        x=300.0, y=100.0, width=200.0, height=60.0,
                        origin_row=0, origin_col=1, blocks=(right_para,),
                    ),
                ),
            ),
        ),
        col_widths=(200.0, 200.0),
    )
    block = PlacedBlock(block_id="tbl", x=100.0, y=100.0, first_line_index=0, lines=(), table=table)
    tree = _body(block)
    # Inside the right cell: only that cell's line is a candidate - past its
    # right edge the offset clamps to the fragment end.
    assert hit_test(tree, 0, 480.0, 110.0) == _pos("right", 2)
    # Inside the left cell: ordinary midpoint rounding into its long line
    # (100px = the exact boundary midpoint 96|104 → rounds UP to offset 13).
    assert hit_test(tree, 0, 200.0, 110.0) == _pos("left", 13)


def test_vertical_cell_rotation_maps_local_geometry_to_the_page():
    """w:textDirection cell: blocks/lines carry LOCAL coords; queries return page."""
    rot = CellRotation(angle=math.pi / 2, origin_x=200.0, origin_y=100.0)
    para = _para("vp", ["abcd"], x=0.0, y=0.0)  # LOCAL pre-rotation coords
    cell = PlacedTableCell(
        x=100.0, y=100.0, width=100.0, height=200.0,
        origin_row=0, origin_col=0, blocks=(para,), rotation=rot,
    )
    table = PlacedTable(
        x=100.0, y=100.0, width=100.0, height=200.0,
        rows=(PlacedTableRow(y=100.0, height=200.0, cells=(cell,)),),
        col_widths=(100.0,),
    )
    block = PlacedBlock(block_id="tbl", x=100.0, y=100.0, first_line_index=0, lines=(), table=table)
    tree = _body(block)

    # Click (190,105) inverse-rotates to local (~5,10): on the line (local y
    # 0..21), 5px into "abcd" rounds up to cluster boundary 1.
    assert hit_test(tree, 0, 190.0, 105.0) == _pos("vp", 1)
    # Caret at local x=0: the line-centre point (0, 10.5) maps to page
    # (189.5, 100); the bar top sits half a line up, the angle rides along for
    # the painter.
    assert caret_rect(tree, _pos("vp", 0)) == CaretRect(
        page_index=0, x=189.5, y=89.5, height=LINE_H, angle=math.pi / 2
    )
    # Selection built in the LOCAL frame, then axis-aligned onto the page:
    # local (0,0)..(32,21) -> page box x 179..200, y 100..132.
    sel = DocSelection(anchor=_pos("vp", 0), focus=_pos("vp", 4))
    assert selection_rects(tree, sel) == [Rect(0, 179.0, 100.0, 21.0, 32.0)]


def test_cell_range_rects_cover_normalized_grid_rectangles():
    tree = _table_tree()
    # Whole table.
    assert cell_range_rects(tree, "tbl", 0, 0, 1, 1) == [
        Rect(0, 100.0, 100.0, 400.0, 120.0)
    ]

    # `for (i = 0; i < c0; i++) xLeft += colWidths[i]`).
    assert cell_range_rects(tree, "tbl", 0, 1, 1, 1) == [
        Rect(0, 300.0, 100.0, 200.0, 120.0)
    ]
    # Bottom-left cell.
    assert cell_range_rects(tree, "tbl", 1, 0, 1, 0) == [
        Rect(0, 100.0, 160.0, 200.0, 60.0)
    ]
    # Rows outside this table chunk / an unknown table id -> no rectangles.
    assert cell_range_rects(tree, "tbl", 5, 0, 6, 1) == []
    assert cell_range_rects(tree, "ghost", 0, 0, 1, 1) == []


# ---------------------------------------------------------------------------
# UTF-16 + bidi smoke tests


def test_surrogate_pair_offsets_stay_in_utf16_units_and_clusters_stay_atomic():
    """a" + one astral emoji (2 UTF-16 units) + " " + "b" = 5 UTF-16 units."""
    frag = _frag("a\U0001F600 b", 0, x=0.0)
    tree = _body(
        PlacedBlock(
            block_id="p1", x=96.0, y=96.0, first_line_index=0,
            lines=(LineBox(y=0.0, height=LINE_H, ascent=17.0, fragments=(frag,)),),
        )
    )
    assert u16_len(frag.text) == 5
    assert frag.end_offset == 5  
    # Cluster boundaries: a / emoji / space / b -> advances 0, 8, 24, 32, 40.
    assert caret_rect(tree, _pos("p1", 3)).x == 120.0  # 96 + advance of "a😀"
    # Offset 2 sits INSIDE the surrogate pair: both snap to the same boundary,
    # so the caret can never land between the halves of one grapheme.
    assert caret_rect(tree, _pos("p1", 2)).x == caret_rect(tree, _pos("p1", 3)).x
    # The space dot sits mid-glyph: its cluster runs advances[2]=24 -> 32, so
    # the center lands at 28 (block-relative).
    assert space_mark_xs(frag) == [28.0]
    assert line_edges(tree, _pos("p1", 0)) == LineEdges(home=_pos("p1", 0), end=_pos("p1", 5))


def test_visual_caret_step_is_none_on_ltr_lines_and_walks_rtl_visually():
    ltr = _two_block_doc()
    # Non-bidi line -> None (the caller falls back to the logical step).
    assert visual_caret_step(ltr, _pos("p1", 2), 1) is None
    assert visual_caret_step(ltr, _pos("ghost", 0), 1) is None

    # One RTL fragment (level 1): logical 0 is the fragment's RIGHT edge.
    frag = _frag("\u05d0\u05d1", 0, x=0.0, level=1)  # "ab" in Hebrew, 16px wide
    tree = _body(
        PlacedBlock(
            block_id="p1", x=96.0, y=96.0, first_line_index=0,
            lines=(LineBox(y=0.0, height=LINE_H, ascent=17.0, fragments=(frag,)),),
        )
    )
    assert caret_rect(tree, _pos("p1", 0)).x == 112.0  # right edge (x + width)
    assert caret_rect(tree, _pos("p1", 2)).x == 96.0  # left edge (x)
    # Nearest stop strictly left/right of the caret, in VISUAL order.
    assert visual_caret_step(tree, _pos("p1", 0), -1) == _pos("p1", 1)
    assert visual_caret_step(tree, _pos("p1", 2), 1) == _pos("p1", 1)
    # Already at the line's visual edge -> None (caller crosses the line).
    assert visual_caret_step(tree, _pos("p1", 0), 1) is None
    assert visual_caret_step(tree, _pos("p1", 2), -1) is None
