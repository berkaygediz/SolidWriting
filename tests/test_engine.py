# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.layout.engine.

Inventory (120 tests): full-document swap (1), pagination (5),
contextual spacing (3), grid column count (4), vertical cell merge (1), block
flow gaps (1), cell shading and borders (3), fixed line spacing (4), hidden
paragraphs (1), lists inside table cells (2), cell margins (2), image cover
fill (1), image rotation (3), tab stops (7), sections (5), section parity (2),
line numbering (3), columns (3), footnotes (2), endnotes (2), TOC (1), tall
header (1), footer band distance (3), right indent (2), paragraph borders &
shading (9), floats (5), centered square-wrap shape float (2), shape text
overflow (4), behind-text anchored images (12), formatting marks (7), autofit
tables (11), table measure cache (5), band layout cache (3). Skips: none."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest
from unified_libs.math.mathml import parse_mathml

import solidwriting.layout.engine as engine_module
from solidwriting.layout.engine import (
    _evict_oldest,
    create_layout_engine,
    effective_section,
    resolve_sections,
)
from solidwriting.layout.geometry import hit_test_object, hit_test_selectable_object, space_mark_xs
from solidwriting.layout.layout_tree import (
    InlineFragment,
    LayoutTree,
    LineBox,
    PlacedBlock,
    PlacedImage,
)
from solidwriting.layout.paint_style import para_decor_box
from solidwriting.model.document import (
    Block,
    CellBorder,
    CellBorders,
    CellMargin,
    CellPreferredWidth,
    CharStyle,
    ColumnEntry,
    ColumnsSpec,
    Document,
    EquationBlock,
    FieldDef,
    FieldSpecPage,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    LineNumbering,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RowProps,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TablePreferredWidth,
    TableRow,
    TabStop,
    TocEntry,
)
from solidwriting.model.lists import default_list_definition
from solidwriting.model.ops import effective_fractions, grid_column_count

# --- builders -----------------------------


def test_progressive_slice_budget_excludes_consumer_pause(monkeypatch: Any) -> None:
    clock = [0.0]
    resumed_checks: list[bool] = []
    resumed = [False]
    original_expired = engine_module.LayoutSlice.expired

    def now() -> float:
        clock[0] += 0.001
        return clock[0]

    def expired(budget: Any) -> bool:
        result = original_expired(budget)
        if resumed[0]:
            resumed_checks.append(result)
            resumed[0] = False
        return result

    monkeypatch.setattr(engine_module, "perf_counter", now)
    monkeypatch.setattr(engine_module.LayoutSlice, "expired", expired)
    document = doc_of(*[para(f"slice-{i}") for i in range(100)])
    stream = create_layout_engine().layout_progressive(document, slice_s=0.01)
    try:
        assert next(stream) is None
        clock[0] += 10.0
        resumed[0] = True
        next(stream)
        assert resumed_checks == [False]
    finally:
        stream.close()


def test_shifted_suffix_checks_later_changed_blocks() -> None:
    target = para("a")
    original = doc_of(
        para("lead"), para("break", {"page_break_before": True}), para("witness"), target
    )
    changed = replace(target, revision=1, runs=(replace(target.runs[0], text="b"),))
    updated = replace(original, blocks=(para("inserted"), *original.blocks[:-1], changed))
    engine = create_layout_engine()
    engine.layout(original)
    incremental = engine.layout(updated)
    fresh = create_layout_engine().layout(updated)
    assert incremental.pages == fresh.pages


CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
# content box: 816-192 = 624 wide, 1056-192 = 864 tall; 16px chars at 1/2 size = 8px,
# so ~78 chars/line and (line height 1 -> 16px lines) ~54 lines/page.

_next_id = 0


def fresh() -> str:
    global _next_id
    _next_id += 1
    return f"t{_next_id}"


def para(
    text: str, style: dict[str, object] | None = None, char: dict[str, object] | None = None
) -> Paragraph:
    return Paragraph(
        id=fresh(),
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, **(char or {}))),),  # type: ignore[arg-type]
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def cell(text: str, **extra: object) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),), **extra)  # type: ignore[arg-type]


def table(
    rows: Sequence[Sequence[TableCell]], col_fractions: Sequence[float] | None = None
) -> TableBlock:
    return TableBlock(
        id=fresh(),
        revision=0,
        rows=tuple(TableRow(cells=tuple(r)) for r in rows),
        col_fractions=tuple(col_fractions) if col_fractions is not None else None,
    )


def table_with_cell_blocks(*blocks: Block) -> TableBlock:
    """
    cell's blocks replaced in place (``t.rows[0].cells[0].blocks = [...]``)."""
    return TableBlock(
        id=fresh(),
        revision=0,
        rows=(TableRow(cells=(TableCell(id=fresh(), blocks=tuple(blocks)),)),),
    )


def image(width_px: float, height_px: float) -> ImageBlock:
    return ImageBlock(
        id=fresh(),
        revision=0,
        src="sw-image:test",
        width_px=width_px,
        height_px=height_px,
        align="center",
    )


def equation_block(mathml: str) -> EquationBlock:
    return EquationBlock(
        id=fresh(),
        revision=0,
        align="center",
        equation=replace(parse_mathml(mathml), display=True),
    )


def doc_of(*blocks: Block, **section_overrides: object) -> Document:
    return Document(
        section=replace(SECTION, **section_overrides),  # type: ignore[arg-type]
        blocks=tuple(blocks),
    )


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def test_progressive_flow_slices_after_atomic_blocks() -> None:
    """A run of images must yield at flow boundaries, not in one long tick."""
    images = tuple(image(100.0, 100.0) for _ in range(20))
    doc = doc_of(*images)
    yielded = sum(
        1
        for item in create_layout_engine().layout_progressive(doc, slice_s=1e-9)
        if item is None
    )
    # The measure walk yields once per block; before the atomic flow guard the
    # flow pass added no yields at all, so the total stayed at one per block.
    assert yielded >= 2 * len(images)


def test_progressive_atomic_slices_match_the_synchronous_pages() -> None:
    """Slicing after an atomic block must not move a block or change a page."""
    def assert_equivalent(doc: Document) -> None:
        sync = layout(doc)
        tree = None
        for item in create_layout_engine().layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                tree = item
        assert tree is not None
        assert tree.pages == sync.pages

    assert_equivalent(
        doc_of(
            *[image(100.0, 100.0) for _ in range(10)],
            para("after the images"),
            table_with_cell_blocks(para("cell one"), para("cell two")),
            *[para(f"tail {i}") for i in range(20)],
        )
    )
    # Equation, shape and image transitions all consult the successor's
    # measured entry, so a slice boundary directly after any of them must not
    # change ATOMIC_GAP.
    assert_equivalent(
        doc_of(
            para("before"),
            equation_block("<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>"),
            shape_with_text(160, 60, "shape body"),
            image(120.0, 80.0),
            para("after the atomics"),
        )
    )


class Placed(NamedTuple):

    page: int
    pb: PlacedBlock


def placed_of(tree: LayoutTree, block_id: str) -> Placed | None:
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id == block_id:
                return Placed(page=pg.index, pb=pb)
    return None


def must_placed(tree: LayoutTree, block_id: str) -> Placed:
    """Must placed."""
    found = placed_of(tree, block_id)
    assert found is not None, f"block {block_id!r} is not placed"
    return found


def frag(line: LineBox, text: str) -> InlineFragment:
    return next(f for f in line.fragments if f.text == text)


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


def line_heights(p: Paragraph) -> tuple[float, ...]:
    return tuple(ln.height for ln in must_placed(layout(doc_of(p)), p.id).pb.lines)


NATURAL: float = line_heights(para("short line", {"line_height": 1}))[0]


# ---------------------------------------------------------------------------


def test_reset_clears_stale_lines_so_a_new_doc_reusing_block_ids_does_not_leak_the_old_content():
    """
    "reset() clears stale lines so a new doc reusing block ids doesn't leak the old content"
    """
    # The docx importer re-mints block ids from i0 at revision 0 on EVERY import,
    # so two unrelated documents collide on (id, revision). The shared engine
    # keys its line cache on (id, revision, width) - without a reset between
    # documents, the second doc's paragraph hits the first doc's cached lines and
    # the two render merged. Model that collision directly.
    engine = create_layout_engine()

    def long_para() -> Paragraph:
        return Paragraph(
            id="i0", revision=0, runs=(Run(text="x" * 400, style=CHAR),), style=PARA
        )

    def short_para() -> Paragraph:
        return Paragraph(id="i0", revision=0, runs=(Run(text="hi", style=CHAR),), style=PARA)

    first = engine.layout(doc_of(long_para()))
    long_lines = len(must_placed(first, "i0").pb.lines)
    assert long_lines > 1

    # Without reset the colliding id hits the cached multi-line layout (the bug).
    leaked = engine.layout(doc_of(short_para()))
    assert len(must_placed(leaked, "i0").pb.lines) == long_lines

    # After reset the same short paragraph lays out fresh - a single line.
    engine.reset()
    fixed = engine.layout(doc_of(short_para()))
    assert len(must_placed(fixed, "i0").pb.lines) == 1


# ---------------------------------------------------------------------------


def test_lays_a_short_paragraph_on_one_page():
    """
    "lays a short paragraph on one page"
    """
    p = para("hello world")
    tree = layout(doc_of(p))
    assert len(tree.pages) == 1
    assert must_placed(tree, p.id).page == 0


def test_page_break_before_starts_a_new_page():
    """
    "page-break-before starts a new page"
    """
    a = para("first")
    b = para("second", {"page_break_before": True})
    tree = layout(doc_of(a, b))
    assert len(tree.pages) >= 2
    assert must_placed(tree, a.id).page == 0
    assert must_placed(tree, b.id).page == 1


def test_flows_past_the_page_bottom_onto_a_second_page():
    """
    "flows past the page bottom onto a second page"
    """
    # ~60 single-line paragraphs at 16px exceed the ~864px content height.
    paras = [para(f"line {i}") for i in range(60)]
    tree = layout(doc_of(*paras))
    assert len(tree.pages) >= 2
    # first and last land on different pages
    assert must_placed(tree, paras[0].id).page == 0
    assert must_placed(tree, paras[-1].id).page > 0


def test_keep_lines_together_moves_a_splittable_paragraph_whole_to_the_next_page():
    """
    "keep-lines-together moves a splittable paragraph whole to the next page"
    """
    # Fill page 1 to near the bottom, then a multi-line keepLines paragraph that
    # wouldn't fit in the remaining space.
    fillers = [para(f"f{i}") for i in range(52)]
    long_text = " ".join(["w" * 20] * 6) * 8
    kept = para(long_text, {"keep_lines_together": True})
    tree = layout(doc_of(*fillers, kept))
    placed = must_placed(tree, kept.id)
    # it didn't split: it's entirely on one page (its first line is its block y)
    on_page = [b for b in tree.pages[placed.page].blocks if b.block_id == kept.id]
    assert len(on_page) == 1


def test_widow_control_moves_a_three_line_paragraph_whole():
    """
    "widow control moves a three-line paragraph whole"
    """
    # OOXML: a three-line paragraph with room for two at the
    # bottom of a page can't leave a widow (two and one) nor an orphan (one and
    # two), so it moves whole; a four-line one splits two and two. Sweep the
    # paragraph down the page a point at a time and check every split: no page
    # may hold fewer than two of its lines.
    word = "w" * 76  # one line wide here; two never share a line

    def wrapped(n: int, shift: float) -> Paragraph:
        return para(" ".join([word] * n), {"space_before_px": shift})

    def pieces(tree: LayoutTree, block_id: str) -> list[int]:
        out: list[int] = []
        for pg in tree.pages:
            total = sum(len(pb.lines) for pb in pg.blocks if pb.block_id == block_id)
            if total:
                out.append(total)
        return out

    split4 = 0
    for want in (3, 4):
        for fill in range(30, 60):
            for shift in range(0, 15, 2):
                blocks = [para(f"f{i}") for i in range(fill)] + [wrapped(want, float(shift))]
                got = pieces(layout(doc_of(*blocks)), blocks[-1].id)
                assert sum(got) == want, f"{want} lines: {got}"
                assert all(c >= 2 for c in got), f"fill {fill} shift {shift}: {got}"
                if want == 4 and len(got) == 2:
                    split4 += 1
    assert split4, "the sweep never took a four-line paragraph across a page break"


def test_fits_a_final_line_that_overhangs_the_content_bottom_by_half_a_pixel():
    """
    "fits a final line that overhangs the content bottom by half a pixel"
    """
    filler = para(
        "x\n" * 52 + "x",
        {"line_rule": "exact", "line_height_px": 16.0},
    )
    tail = para(
        "tail",
        {
            "line_rule": "exact",
            "line_height_px": 16.0,
            "space_before_px": 0.34,
        },
    )
    tree = layout(doc_of(filler, tail))
    assert len(tree.pages) == 1
    assert [b.block_id for b in tree.pages[0].blocks] == [filler.id, tail.id]

    too_far = para(
        "tail",
        {
            "line_rule": "exact",
            "line_height_px": 16.0,
            "space_before_px": 0.6,
        },
    )
    tree = layout(doc_of(filler, too_far))
    assert len(tree.pages) == 2
    assert must_placed(tree, too_far.id).page == 1


def test_keep_with_next_carries_a_heading_to_its_content_page_across_a_blank_spacer():
    """
    "keep-with-next carries a heading to its content's page across a blank spacer"
    """
    # A heading kept-with-next, a blank spacer paragraph, then a tall block that
    # can't fit the page tail. The blank line must NOT satisfy the keep - the
    # heading should travel to the block's page instead of being orphaned.
    fillers = [para(f"f{i}") for i in range(51)]
    heading = para("HEADING", {"keep_with_next": True})
    spacer = para("")  # empty line between the heading and its table
    img = image(400, 300)  # too tall to share the remaining space
    tree = layout(doc_of(*fillers, heading, spacer, img))
    hp = must_placed(tree, heading.id)
    ip = must_placed(tree, img.id)
    assert hp.page > 0  # not orphaned on the filler page
    assert hp.page == ip.page  # travels with its content


def test_blank_spacer_satisfies_keep_with_next_before_body_text():
    """
    "a blank spacer satisfies keep-with-next when body text follows"
    """
    # OOXML keeps a heading with the immediate next paragraph, even when that
    # paragraph is an empty separator. The body then starts on the next page.
    filler = para(
        "x\n" * 49 + "x",
        {"line_rule": "exact", "line_height_px": 16.0},
    )
    heading = para(
        "HEADING",
        {
            "keep_with_next": True,
            "line_rule": "exact",
            "line_height_px": 20.0,
            "space_before_px": 12.0,
        },
    )
    spacer = para("", {"line_rule": "exact", "line_height_px": 16.0})
    body = para("b\nb", {"line_rule": "exact", "line_height_px": 16.0})
    tree = layout(doc_of(filler, heading, spacer, body))
    assert must_placed(tree, heading.id).page == 0
    assert must_placed(tree, spacer.id).page == 0
    assert must_placed(tree, body.id).page == 1


# ---------------------------------------------------------------------------


def line_advance() -> float:
    plain = [para("a"), para("b")]
    t = layout(doc_of(*plain))
    return must_placed(t, plain[1].id).pb.y - must_placed(t, plain[0].id).pb.y


def test_collapses_inter_paragraph_spacing_across_a_same_style_run():
    """
    "collapses inter-paragraph spacing across a same-style run"
    """
    adv = line_advance()
    opts = {"space_before_px": 20, "space_after_px": 20, "contextual_spacing": True}
    a, b, c = para("a", opts), para("b", opts), para("c", opts)
    tree = layout(doc_of(a, b, c))
    ya = must_placed(tree, a.id).pb.y
    yb = must_placed(tree, b.id).pb.y
    yc = must_placed(tree, c.id).pb.y
    # Same style + contextualSpacing → all inter-paragraph spacing collapses, so
    # each paragraph advances by exactly one line height - as if unspaced.
    assert yb - ya == adv
    assert yc - yb == adv


def test_cold_slices_preserve_contextual_spacing() -> None:
    opts = {"space_before_px": 20, "space_after_px": 20, "contextual_spacing": True}
    doc = doc_of(*(para(str(i), opts) for i in range(20)), page_height_px=300)
    expected = layout(doc)
    settled = None
    for tree in create_layout_engine().layout_progressive(doc, slice_s=1e-9):
        if tree is not None:
            settled = tree
    assert settled is not None
    assert settled.pages == expected.pages
    assert settled.dims_rev == expected.dims_rev


@pytest.mark.parametrize("space_after", [0, 20])
@pytest.mark.parametrize("progressive", [False, True])
def test_incremental_contextual_spacing_matches_fresh_layout(
    progressive: bool, space_after: int,
) -> None:
    opts = {"space_before_px": 20, "space_after_px": space_after, "contextual_spacing": True}
    a, b, c = (para(s, opts) for s in "abc")
    original = doc_of(a, b)
    renamed = replace(b, revision=b.revision + 1, style=replace(b.style, named_style="Other"))
    engine = create_layout_engine()
    engine.layout(original)
    for blocks in ((a, b, c), (a, renamed, c), (a, b, c), (a, b)):
        doc = replace(original, blocks=blocks)
        expected = layout(doc)
        if progressive:
            settled = None
            for tree in engine.layout_progressive(doc, slice_s=1e-9):
                if tree is not None:
                    settled = tree
            assert settled is not None
        else:
            settled = engine.layout(doc)
        assert settled.pages == expected.pages
        assert settled.dims_rev == expected.dims_rev


def test_keeps_inter_paragraph_spacing_without_the_flag_control():
    """
    "keeps inter-paragraph spacing without the flag (control)"
    """
    opts = {"space_before_px": 20, "space_after_px": 20}
    a, b = para("a", opts), para("b", opts)
    tree = layout(doc_of(a, b))
    gap = must_placed(tree, b.id).pb.y - must_placed(tree, a.id).pb.y
    # No flag: OOXML never stacks both spacings - the gap between two paragraphs
    # is the LARGER of a.after / b.before (reference engine: Charter transitions and
    # schema sample TOC pairs both measure max(), the sum is never observed).
    assert gap == line_advance() + 20


def test_does_not_collapse_against_a_paragraph_of_a_different_style():
    """
    "does not collapse against a paragraph of a different style"
    """
    a = para("a", {"space_after_px": 20, "contextual_spacing": True, "named_style": "Verse"})
    b = para("b", {"space_before_px": 20, "contextual_spacing": True, "named_style": "Body"})
    tree = layout(doc_of(a, b))
    gap = must_placed(tree, b.id).pb.y - must_placed(tree, a.id).pb.y
    # Different named_style → contextual suppression doesn't apply, but OOXML's
    # spacing rule is still max(after, before): the larger side (20) survives,
    # so spacing is kept - only the collapse-to-zero this guards is absent.
    assert gap == line_advance() + 20


# ---------------------------------------------------------------------------


def test_counts_a_plain_grid_by_cells():
    """
    "counts a plain grid by cells"
    """
    assert grid_column_count(table(((cell("a"), cell("b"), cell("c")),))) == 3


def test_counts_col_span_into_the_width():
    """
    "counts colSpan into the width"
    """
    t = table(((cell("wide", col_span=2), cell("c")),))
    assert grid_column_count(t) == 3


def test_counts_a_row_span_hole_that_following_rows_shift_past():
    """
    "counts a rowSpan hole that following rows shift past"
    """
    # col0 spans both rows; row1 has fewer cells but still reaches column 3.
    t = table(
        (
            (cell("photo", row_span=2), cell("a"), cell("b")),
            (cell("c"), cell("d")),
        )
    )
    assert grid_column_count(t) == 3


def test_uses_col_fractions_only_when_its_length_matches_the_true_grid_width():
    """
    "uses colFractions only when its length matches the true grid width"
    """
    t = table(
        (
            (cell("photo", row_span=2), cell("a"), cell("b")),
            (cell("c"), cell("d")),
        ),
        (0.5, 0.25, 0.25),
    )
    assert effective_fractions(t) == (0.5, 0.25, 0.25)
    # wrong-length fractions are discarded for an equal split
    bad = table(((cell("a"), cell("b")),), (0.3, 0.3, 0.4))
    assert effective_fractions(bad) == (0.5, 0.5)


# ---------------------------------------------------------------------------


def test_spans_a_row_span_cell_across_its_rows_and_shifts_continuation_cells_past_the_hole():
    """
    "spans a rowSpan cell across its rows and shifts continuation cells past the hole"
    """
    t = table(
        (
            (cell("photo", row_span=2), cell("r0c1")),
            (cell("r1c1"),),
        ),
        (0.5, 0.5),
    )
    tree = layout(doc_of(t))
    placed = must_placed(tree, t.id).pb.table
    photo = placed.rows[0].cells[0]
    r0c1 = placed.rows[0].cells[1]
    r1c1 = placed.rows[1].cells[0]
    # the merged cell is taller than a single row…
    assert photo.height > r0c1.height
    # …and its height equals both rows together
    assert photo.height == close(placed.rows[0].height + placed.rows[1].height, 1)
    # the continuation row's single cell sits in column 1 (it shifted past col 0)
    assert r1c1.x == close(r0c1.x, 1)
    assert r1c1.x > photo.x


# ---------------------------------------------------------------------------


def test_stacks_two_adjacent_tables_flush_but_gaps_a_table_from_following_text():
    """
    "stacks two adjacent tables flush but gaps a table from following text"
    """
    t1 = table(((cell("a"),),))
    t2 = table(((cell("b"),),))
    p0 = para("flush")  # space_before 0
    p1 = para("after", {"space_before_px": 12})
    tree = layout(doc_of(t1, t2, p0, p1))
    pt1 = must_placed(tree, t1.id).pb.table
    pt2 = must_placed(tree, t2.id).pb.table
    pp0 = must_placed(tree, p0.id).pb
    pp1 = must_placed(tree, p1.id).pb
    # adjacent tables: no gap (t2 starts exactly where t1 ends)
    assert pt2.y == close(pt1.y + pt1.height, 1)
    # reference engine (1x1 table, exact 40pt row): a following paragraph with
    # SpaceBefore=0 sits flush against the table (measured gap -0.25pt ≈ 0) -
    # there is no fixed "breathing gap" after a table. The spacing after a
    # table comes from the paragraph's own SpaceBefore (COM: 12pt → 11.75pt).
    assert pp0.y == close(pt2.y + pt2.height, 1)
    assert pp1.y - pp0.y == close(line_advance() + 12, 2)


# ---------------------------------------------------------------------------


def test_carries_shading_and_borders_onto_the_placed_cell():
    """
    "carries shading and borders onto the placed cell"
    """
    red = CellBorder(color="#c00000", width_px=2)
    t = table(
        ((cell("x", shading="#fff2cc", borders=CellBorders(top=red, bottom=red)),),)
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    c = placed.rows[0].cells[0]
    assert c.shading == "#fff2cc"
    assert c.borders is not None
    assert c.borders.top is not None
    assert c.borders.top.color == "#c00000"
    assert c.borders.bottom is not None
    assert c.borders.bottom.width_px == 2


def test_clips_cell_content_to_the_inner_box_so_over_wide_text_cant_paint_past_the_border():
    """
    "clips cell content to the inner box so over-wide text can't paint past the border"
    """
    # Default OOXML cell margin is 7.2px left/right; the content clip must sit
    # inside those insets and span the full cell height.
    t = table(((cell("a"), cell("b"), cell("c")),))
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    mid = placed.rows[0].cells[1]
    clip = mid.content_clip
    assert clip is not None
    assert clip.x == close(mid.x + 7.2, 1)
    assert clip.x + clip.width == close(mid.x + mid.width - 7.2, 1)
    assert clip.y == close(mid.y, 1)
    assert clip.height == close(mid.height, 1)
    # The clip is strictly inside the cell on both horizontal edges.
    assert clip.x > mid.x
    assert clip.x + clip.width < mid.x + mid.width


def test_wraps_cell_text_within_the_inner_box_when_the_cell_paragraph_has_left_right_indent():
    """
    "wraps cell text within the inner box when the cell paragraph has left/right indent"
    """
    # The wrap width must exclude the paragraph's own indents; otherwise the
    # text is painted shifted right but measured at the full inner width, so it
    # overflows the content box (and gets clipped) by the indent amount.
    long_text = "Seller financing or assumption of existing financing at non market terms"
    c = TableCell(
        id=fresh(),
        blocks=(para(long_text, {"indent_left_px": 100, "indent_right_px": 100}),),
    )
    t = table(((c,),))
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    cell0 = placed.rows[0].cells[0]
    pb = cell0.blocks[0]
    clip = cell0.content_clip
    assert clip is not None
    clip_right = clip.x + clip.width
    # Every painted glyph stays within the cell's inner content box (paint x is
    # block.x + frag.x, matching the renderer).
    for line in pb.lines:
        for f in line.fragments:
            assert pb.x + f.x + f.width <= clip_right + 0.5
    # Sanity: the text actually wrapped (more than one line), so the assertion
    # above is meaningful rather than vacuously true on a single short line.
    assert len(pb.lines) > 1


# ---------------------------------------------------------------------------


def test_exact_pins_every_line_to_line_height_px_ignoring_the_multiplier():
    """An exact rule pins every line to the line height, ignoring the multiplier."""
    tall = para(
        "short line", {"line_rule": "exact", "line_height_px": NATURAL + 12, "line_height": 1}
    )
    assert line_heights(tall) == (NATURAL + 12,)


def test_mixed_arimo_cousine_layout_line_pitch_matches_word_control():
    arimo = replace(CHAR, font_family="Arial", font_size_px=13.333333)
    cousine = replace(CHAR, font_family="Courier New", font_size_px=13.333333)

    def paragraph(style: CharStyle) -> Paragraph:
        return Paragraph(
            id=fresh(),
            revision=0,
            runs=(Run(text="single-family line", style=style),),
            style=PARA,
        )

    p = Paragraph(
        id=fresh(),
        revision=0,
        runs=(
            Run(text="plain text ", style=arimo),
            Run(text="attribute", style=cousine),
        ),
        style=PARA,
    )

    assert line_heights(paragraph(arimo)) == pytest.approx((15.333333325,))
    assert line_heights(paragraph(cousine)) == pytest.approx((15.199999995,))
    assert line_heights(p) == pytest.approx((16.53333332,))


def test_exact_clamps_below_the_natural_glyph_height_content_clips():
    """
    "'exact' clamps BELOW the natural glyph height (content clips)"
    """
    tight = para("short line", {"line_rule": "exact", "line_height_px": NATURAL - 6})
    assert line_heights(tight) == (NATURAL - 6,)  # exact wins even under natural


def test_at_least_floors_the_line_height_but_grows_for_a_taller_line():
    """
    "'atLeast' floors the line height but grows for a taller line"
    """
    floored = para("short line", {"line_rule": "atLeast", "line_height_px": NATURAL + 10})
    assert line_heights(floored) == (NATURAL + 10,)  # floor above natural applies

    grown = para("short line", {"line_rule": "atLeast", "line_height_px": NATURAL - 6})
    assert line_heights(grown) == (NATURAL,)  # floor below natural → natural wins


def test_a_multi_line_exact_paragraph_keeps_a_constant_line_pitch():
    """
    "a multi-line 'exact' paragraph keeps a constant line pitch"
    """
    p = para("x" * 400, {"line_rule": "exact", "line_height_px": NATURAL + 8})
    heights = line_heights(p)
    assert len(heights) > 1
    assert all(h == NATURAL + 8 for h in heights)


# ---------------------------------------------------------------------------


def test_a_fully_hidden_vanish_paragraph_takes_zero_space_and_is_not_placed():
    """
    "a fully-hidden (w:vanish) paragraph takes zero space and isn't placed"
    """
    a = para("first")
    hidden_p = Paragraph(
        id=fresh(),
        revision=0,
        runs=(Run(text="secret", style=replace(CHAR, hidden=True)),),
        style=PARA,
    )
    b = para("second")
    with_hidden = layout(doc_of(a, hidden_p, b))
    without = layout(doc_of(para("first"), para("second")))
    assert placed_of(with_hidden, hidden_p.id) is None  # not laid out
    # "second" lands at the SAME y whether or not the hidden anchor is present.
    gap_with = must_placed(with_hidden, b.id).pb.y - must_placed(with_hidden, a.id).pb.y
    ctrl = without.pages[0].blocks
    gap_without = ctrl[1].y - ctrl[0].y
    assert gap_with == close(gap_without, 1)


# ---------------------------------------------------------------------------


def list_cell(text: str) -> TableCell:
    return TableCell(
        id=fresh(),
        blocks=(para(text, {"list": ParaListRef(list_id="numbers", level=0)}),),
    )


def cell_markers(tree: LayoutTree, table_id: str) -> list[str]:
    tbl = must_placed(tree, table_id).pb.table
    out: list[str] = []
    for row in tbl.rows:
        for c in row.cells:
            for b in c.blocks:
                if b.marker is not None:
                    out.append(b.marker.text)
    return out


def test_numbers_a_list_with_the_paragraph_defaults_not_the_first_runs_char_style() -> None:
    """
    "a list marker uses the paragraph defaults, not the first run's char style"
    """
    # The item opens with a monospaced tag run, the way an ODF element list does.
    first = Run(
        text="<office:document-content>",
        style=replace(CHAR, font_family="Courier New", char_style_id="Element"),
    )
    tagged = Paragraph(
        id=fresh(),
        revision=0,
        runs=(first, Run(text=" body", style=CHAR)),
        style=replace(PARA, list=ParaListRef(list_id="numbers", level=0)),
    )
    plain = para("plain", {"list": ParaListRef(list_id="numbers", level=0)})
    d = replace(
        doc_of(tagged, plain), lists={"numbers": default_list_definition("decimal")}
    )
    tree = layout(d)
    markers = [
        pb.marker
        for page in tree.pages
        for pb in page.blocks
        if pb.marker is not None
    ]
    assert [m.text for m in markers] == ["1.", "2."]
    # OOXML formats a list number with the numbering level's run properties and
    # falls back to the paragraph's own defaults - never the inline character
    # style of the first word.
    assert markers[0].style.font_family == CHAR.font_family
    assert markers[1].style.font_family == CHAR.font_family


def test_numbers_a_list_straight_through_cells_in_reading_order_word_continuation():
    """
    "numbers a list straight through cells in reading order (OOXML continuation)"
    """
    # row0: [a, b] ; row1: [c, d]. Numbering continues 1..4 across the cells.
    t = table(
        (
            (list_cell("a"), list_cell("b")),
            (list_cell("c"), list_cell("d")),
        )
    )
    d = replace(doc_of(t), lists={"numbers": default_list_definition("decimal")})
    assert cell_markers(layout(d), t.id) == ["1.", "2.", "3.", "4."]


def test_hangs_the_marker_inside_the_cell_left_of_the_indented_text():
    """
    "hangs the marker inside the cell, left of the indented text"
    """
    t = table(((list_cell("item"),),))
    d = replace(doc_of(t), lists={"numbers": default_list_definition("decimal")})
    tbl = must_placed(layout(d), t.id).pb.table
    cell_box = tbl.rows[0].cells[0]
    placed_para = cell_box.blocks[0]
    assert placed_para.marker is not None
    # marker sits left of the text origin but not outside the cell's left edge.
    assert placed_para.marker.x < placed_para.x
    assert placed_para.marker.x >= cell_box.x


# ---------------------------------------------------------------------------


def test_defaults_to_words_0_vertical_padding_row_one_line_and_7_2px_horizontal():
    """
    "defaults to OOXML's 0 vertical padding (row ≈ one line) and ~7.2px horizontal"
    """
    t = table(((cell("hi"),),))
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    row = placed.rows[0]
    # A single 16px line with no vertical padding - well under the old fixed
    # 12px-pad row (~28px), without pinning the exact line-height metric.
    assert row.height < 24
    # Content is inset by the default horizontal margin (108 twips ≈ 7.2px).
    content = row.cells[0].blocks[0]
    assert content.x - row.cells[0].x == close(7.2, 1)


def test_honors_an_explicit_cell_margin_adding_it_to_the_row_height_and_content_offset():
    """
    "honors an explicit cell.margin, adding it to the row height and content offset"
    """
    plain = table(((cell("hi"),),))
    padded = table(
        ((cell("hi", margin=CellMargin(top=10, right=20, bottom=10, left=20)),),)
    )
    plain_row = must_placed(layout(doc_of(plain)), plain.id).pb.table.rows[0].height
    pad_row = must_placed(layout(doc_of(padded)), padded.id).pb.table.rows[0]
    assert pad_row.height == close(plain_row + 20, 0)  # +10 top +10 bottom
    content = pad_row.cells[0].blocks[0]
    assert content.x - pad_row.cells[0].x == close(20, 1)
    assert content.y - pad_row.y == close(10, 1)


# ---------------------------------------------------------------------------


def test_clips_a_lone_image_filling_a_cell_taller_than_it_fits():
    """
    "clips a lone image filling a cell taller than it fits"
    """
    tall = "wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww"
    img_cell = TableCell(id=fresh(), blocks=(image(60, 40),), row_span=2)
    t = table(((img_cell, cell(tall)), (cell(tall),)), (0.4, 0.6))
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    img_block = next(b for b in placed.rows[0].cells[0].blocks if b.image is not None)
    assert img_block.image is not None
    assert img_block.image.clip is not None
    # covered: scaled at least to the cell width
    assert img_block.image.width >= 60


def test_carries_source_crop_to_ordinary_and_cover_cell_images():
    crop = ImageCrop(left=0.1, top=0.2, right=0.15, bottom=0.25)
    tall = "wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww"

    def placed_cell_image(source: ImageBlock, *, cover: bool) -> PlacedImage:
        if cover:
            image_cell = TableCell(id=fresh(), blocks=(source,), row_span=2)
            grid = ((image_cell, cell(tall)), (cell(tall),))
            fractions = (0.4, 0.6)
        else:
            image_cell = TableCell(id=fresh(), blocks=(source, para("caption")))
            grid = ((image_cell, cell("x")),)
            fractions = (0.5, 0.5)
        table_block = table(grid, fractions)
        placed_table = must_placed(
            layout(doc_of(table_block)), table_block.id
        ).pb.table
        image_block = next(
            block
            for row in placed_table.rows
            for cell_ in row.cells
            for block in cell_.blocks
            if block.block_id == source.id and block.image is not None
        )
        assert image_block.image is not None
        return image_block.image

    for cover in (False, True):
        cropped = placed_cell_image(replace(image(60, 40), crop=crop), cover=cover)
        uncropped = placed_cell_image(image(60, 40), cover=cover)
        assert cropped.crop == crop
        assert replace(cropped, crop=None) == uncropped


# ---------------------------------------------------------------------------


def test_carries_an_in_flow_images_rotation_onto_its_placed_block():
    """
    "carries an in-flow image's rotation onto its placed block"
    """
    img = replace(image(120, 80), rotation=30)
    pb = must_placed(layout(doc_of(img)), img.id).pb
    assert pb.image is not None
    assert pb.image.rotation == 30


def test_carries_rotation_onto_an_image_placed_inside_a_table_cell():
    """
    "carries rotation onto an image placed inside a table cell"
    """
    # Regression: the cell image-placement paths dropped ImageBlock.rotation, so a
    # rotated in-cell image rendered upright. A caption paragraph keeps the cell off
    # the lone-image cover-fill path so this exercises the ordinary flow placement.
    rotated = replace(image(60, 40), rotation=45)
    img_cell = TableCell(id=fresh(), blocks=(rotated, para("caption")))
    t = table(((img_cell, cell("x")),), (0.5, 0.5))
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    img_block = next(b for b in placed.rows[0].cells[0].blocks if b.image is not None)
    assert img_block.image is not None
    assert img_block.image.rotation == 45


def test_leaves_an_unrotated_images_placed_block_without_a_rotation():
    """
    "leaves an unrotated image's placed block without a rotation"
    """
    img = image(120, 80)
    pb = must_placed(layout(doc_of(img)), img.id).pb
    assert pb.image is not None
    assert pb.image.rotation is None


# ---------------------------------------------------------------------------


def tab_stops(*stops: TabStop) -> dict[str, object]:
    return {"tab_stops": tuple(stops)}


def test_wraps_a_leading_tab_paragraph_first_line_indented_the_rest_at_the_margin():
    """
    "wraps a leading-tab paragraph: first line indented, the rest at the margin"
    """
    long_text = ("word " * 60).strip()
    p = para("\t" + long_text)
    tree = layout(doc_of(p))
    lines = must_placed(tree, p.id).pb.lines
    assert len(lines) > 1
    assert lines[0].fragments[0].x > 20  # first line at the tab stop
    assert lines[1].fragments[0].x == close(0, 0)  # continuation at the margin


def test_right_aligns_a_piece_at_a_right_tab_stop_with_a_leader():
    """
    "right-aligns a piece at a right tab stop with a leader"
    """
    p = para("Left\tRight", tab_stops(TabStop(pos_px=300, align="right", leader="dot")))
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    right = frag(line, "Right")
    # "Right" (5 chars x 8px = 40) ends at the 300px stop → starts near 260
    assert right.x + right.width == close(300, 0)
    assert line.leaders is not None and len(line.leaders) > 0


# --- RTL / bidi tab stops ------------------------------------
# The content box is 624px wide (816 − 96 − 96); test chars are 8px (½ × 16px).
# In an RTL paragraph tab stops are measured from the RIGHT (start) edge and the
# tab cells fill right-to-left (OOXML's w:bidi behavior).


def test_measures_rtl_tab_stops_from_the_right_start_edge():
    """
    "measures RTL tab stops from the right (start) edge"
    """
    p = para("Left\tRight", {"direction": "rtl", **tab_stops(TabStop(pos_px=300))})
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    left = frag(line, "Left")
    right = frag(line, "Right")
    # the pre-tab cell hugs the start (right) edge of the content box…
    assert left.x + left.width == close(624, 0)
    # …and the tabbed cell sits 300px IN from that right edge (not from the left).
    assert right.x + right.width == close(624 - 300, 0)
    # start-edge cell is visually to the RIGHT of the tabbed cell (RTL order).
    assert left.x > right.x


def test_marks_rtl_script_tab_cells_as_rtl_fragments_anchored_at_the_right():
    """
    "marks RTL-script tab cells as RTL fragments anchored at the right"
    """
    heb1 = "אב"
    heb2 = "גד"
    p = para(f"{heb1}\t{heb2}", {"direction": "rtl", **tab_stops(TabStop(pos_px=200))})
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    f1 = frag(line, heb1)
    f2 = frag(line, heb2)
    # Hebrew cells carry an odd (RTL) embedding level so the renderer right-anchors
    # them and caret/hit-testing take the bidi path.
    assert ((f1.level or 0) & 1) == 1
    assert ((f2.level or 0) & 1) == 1
    assert f1.x + f1.width == close(624, 0)  # first cell at the right edge
    assert f2.x + f2.width == close(624 - 200, 0)  # tabbed cell 200px from the right


def test_mirrors_the_leader_and_right_tab_stop_for_an_rtl_page_number_row():
    """
    "mirrors the leader and right-tab stop for an RTL page-number row"
    """
    # "פרק" (3 chars = 24px) … dotted leader … "5" at a right tab 400px from the start.
    p = para(
        "פרק\t5",
        {"direction": "rtl", **tab_stops(TabStop(pos_px=400, align="right", leader="dot"))},
    )
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    num = frag(line, "5")
    # a right-aligned tab in RTL puts the cell's start (right) edge at the stop,
    # measured from the right edge → physical left edge at 624 − 400.
    assert num.x == close(624 - 400, 0)
    assert line.leaders is not None and len(line.leaders) > 0
    ld = line.leaders[0]
    # the leader fills the gap on the mirrored side, ending against the start-edge cell.
    assert ld.x2 == close(624 - 24, 0)
    assert ld.x1 < ld.x2


def test_mirrors_a_tab_arrow_overlay_on_a_tab_only_rtl_line_no_text_leaders():
    """
    "mirrors a tab-arrow overlay on a tab-only RTL line (no text/leaders)"
    """
    # A "\t"-only line produces a formatting-mark arrow but no fragments or leaders;
    # it must still mirror so the arrow opens at the start (right) edge.
    p = para("\t", {"direction": "rtl"})
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    assert line.tab_arrows is not None and len(line.tab_arrows) > 0
    assert line.tab_arrows[0].x2 == close(624, 0)


def test_leaves_ltr_tab_stops_left_anchored_no_mirroring_regression():
    """
    "leaves LTR tab stops left-anchored (no mirroring regression)"
    """
    p = para("Left\tRight", tab_stops(TabStop(pos_px=300)))
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    right = frag(line, "Right")
    assert right.x == close(300, 0)  # positioned at the stop from the LEFT edge


# ---------------------------------------------------------------------------


def test_effective_section_inherits_absent_fields_and_applies_present_ones():
    """
    "effectiveSection inherits absent fields and applies present ones"
    """
    base = replace(SECTION, columns=ColumnsSpec(count=2, gap_px=24))
    inherit = effective_section(base, SectionPatch())
    assert inherit.page_width_px == SECTION.page_width_px
    assert inherit.columns == ColumnsSpec(count=2, gap_px=24)
    override = effective_section(base, SectionPatch(columns=None, page_number_start=5))
    assert override.columns is None  # None = explicitly single-column
    assert override.page_number_start == 5


def test_resolve_sections_splits_at_a_section_break_paragraph():
    """
    "resolveSections splits at a section-break paragraph"
    """
    a = para("sec one", {"section_break": SectionBreak(type="nextPage", props=SectionPatch())})
    b = para("sec two")
    sections = resolve_sections(doc_of(a, b))
    assert len(sections) == 2
    assert sections[0].end_block == 0


def test_honors_page_number_start_on_the_displayed_page_number():
    """
    "honors pageNumberStart on the displayed Page.number"
    """
    tree = layout(doc_of(para("x"), page_number_start=5))
    assert tree.pages[0].number == 5


def test_plain_pages_number_from_1():
    """
    "plain pages number from 1"
    """
    tree = layout(
        doc_of(
            para("a", {"page_break_before": False}),
            para("b", {"page_break_before": True}),
        )
    )
    assert tree.pages[0].number == 1
    assert tree.pages[1].number == 2


def test_resolve_sections_carries_the_section_break_type():
    """
    "resolveSections carries the section-break type"
    """
    a = para("sec one", {"section_break": SectionBreak(type="oddPage", props=SectionPatch())})
    sections = resolve_sections(doc_of(a, para("sec two")))
    assert sections[0].break_type == "oddPage"
    assert sections[-1].break_type == "nextPage"  # the body section


# ---------------------------------------------------------------------------


def test_inserts_a_blank_filler_page_so_an_odd_page_section_starts_on_an_odd_page():
    """
    "inserts a blank filler page so an oddPage section starts on an odd page"
    """
    # sec0 ends at block 0 (nextPage), sec1 ends at block 1 (oddPage) and is the
    # section crossed into; the body section follows. block0 → page 1; crossing
    # into sec1 needs a new page (would be 2, even) so a blank filler is inserted
    # and the content lands on page 3 (odd).
    blocks = (
        para("first", {"section_break": SectionBreak(type="nextPage", props=SectionPatch())}),
        para("numbered", {"section_break": SectionBreak(type="oddPage", props=SectionPatch())}),
        para("tail"),
    )
    tree = layout(doc_of(*blocks))
    numbered = must_placed(tree, blocks[1].id)
    assert numbered.page == 2  # page index 2 = page number 3
    assert tree.pages[2].number % 2 == 1  # odd
    assert len(tree.pages[1].blocks) == 0  # the filler is blank


def test_does_not_insert_a_filler_when_the_parity_already_matches():
    """
    "does NOT insert a filler when the parity already matches"
    """
    # Crossing into the second section lands on page 2 naturally; an evenPage
    # break wants even, so no filler is needed.
    blocks = (
        para("first", {"section_break": SectionBreak(type="nextPage", props=SectionPatch())}),
        para("even", {"section_break": SectionBreak(type="evenPage", props=SectionPatch())}),
        para("tail"),
    )
    tree = layout(doc_of(*blocks))
    even = must_placed(tree, blocks[1].id)
    assert even.page == 1  # page number 2 - already even, no filler
    assert len(tree.pages[1].blocks) > 0


# ---------------------------------------------------------------------------


def test_numbers_every_body_line_in_the_margin_when_count_by_is_1():
    """
    "numbers every body line in the margin when countBy is 1"
    """
    blocks = [para("one"), para("two"), para("three")]
    tree = layout(doc_of(*blocks, line_numbering=LineNumbering(count_by=1)))
    lns = tree.pages[0].line_numbers
    assert lns is not None
    assert [ln.text for ln in lns] == ["1", "2", "3"]
    # numbers sit in the left margin (left of the content start)
    for ln in lns:
        assert ln.x < SECTION.margin_px.left


def test_honors_count_by_and_start_shows_only_multiples():
    """
    "honors countBy and start (shows only multiples)"
    """
    blocks = [para(f"l{i}") for i in range(6)]
    tree = layout(doc_of(*blocks, line_numbering=LineNumbering(count_by=2, start=1)))
    lns = tree.pages[0].line_numbers
    assert lns is not None
    assert [ln.text for ln in lns] == ["2", "4", "6"]


def test_leaves_pages_unnumbered_when_no_section_enables_line_numbering():
    """
    "leaves pages unnumbered when no section enables line numbering"
    """
    tree = layout(doc_of(para("plain")))
    assert tree.pages[0].line_numbers is None


# ---------------------------------------------------------------------------


def test_fills_column_1_then_column_2_before_a_new_page():
    """
    "fills column 1 then column 2 before a new page"
    """
    # enough lines to overflow one column but fit two
    paras = [para(f"c{i}") for i in range(70)]
    tree = layout(doc_of(*paras, columns=ColumnsSpec(count=2, gap_px=24)))
    # a 2-column page holds ~108 short lines, so everything fits on page 0…
    assert must_placed(tree, paras[0].id).page == 0
    assert must_placed(tree, paras[-1].id).page == 0
    # …with later paragraphs pushed into the right-hand column (greater x)
    first_x = must_placed(tree, paras[0].id).pb.x
    last_x = must_placed(tree, paras[-1].id).pb.x
    assert last_x > first_x


def test_unequal_columns_place_content_at_per_column_x_positions():
    """
    "unequal columns place content at per-column x positions"
    """
    paras = [para(f"c{i}") for i in range(70)]
    cols = (
        ColumnEntry(width_px=200, space_after_px=40),
        ColumnEntry(width_px=300, space_after_px=0),
    )
    tree = layout(doc_of(*paras, columns=ColumnsSpec(count=2, gap_px=24, cols=cols)))
    assert must_placed(tree, paras[0].id).pb.x == close(96, 0)  # col 1 at the left margin
    assert must_placed(tree, paras[-1].id).pb.x == close(336, 0)  # col 2 at 96 + 200 + 40


def test_emits_column_separator_x_positions_when_sep_is_set():
    """
    "emits column separator x positions when sep is set"
    """
    tree = layout(
        doc_of(para("x"), columns=ColumnsSpec(count=2, gap_px=24, sep=True))
    )
    seps = tree.pages[0].column_separators_x
    assert seps is not None
    assert len(seps) == 1
    # equal columns: width = (624 - 24)/2 = 300; gap midpoint = 96 + 300 + 12 = 408.
    assert seps[0] == close(408, 0)


# ---------------------------------------------------------------------------


def super_ref_para(text: str, ref: str, field: str) -> Paragraph:
    return Paragraph(
        id=fresh(),
        revision=0,
        runs=(
            Run(text=text, style=CHAR),
            Run(text="1", style=replace(CHAR, **{field: ref, "vertical_align": "super"})),
        ),
        style=PARA,
    )


def test_reserves_a_page_bottom_area_and_places_the_referenced_note():
    """
    "reserves a page-bottom area and places the referenced note"
    """
    note = para("the footnote body")
    ref_para = super_ref_para("body text", "fn1", "footnote_ref")
    d = replace(doc_of(ref_para), footnotes={"fn1": (note,)})
    tree = layout(d)
    ref_page = must_placed(tree, ref_para.id).page
    # the separator rule exists on the page carrying the ref…
    rule_y = tree.pages[ref_page].footnote_rule_y
    assert rule_y is not None
    assert rule_y > 0
    # …and the note body is placed below it
    placed_note = must_placed(tree, note.id)
    assert placed_note.page == ref_page
    assert placed_note.pb.y > rule_y


def test_reserves_and_places_a_note_for_a_footnote_ref_inside_a_table_cell():
    """
    "reserves and places a note for a footnote ref inside a table cell"
    """
    note = para("the footnote body")
    ref_cell = TableCell(
        id=fresh(),
        blocks=(super_ref_para("cell text", "fn1", "footnote_ref"),),
    )
    t = table(((ref_cell, cell("other")),))
    d = replace(doc_of(t), footnotes={"fn1": (note,)})
    tree = layout(d)
    ref_page = must_placed(tree, t.id).page
    # separator rule reserved on the page carrying the table row with the ref…
    rule_y = tree.pages[ref_page].footnote_rule_y
    assert rule_y is not None
    assert rule_y > 0
    # …and the note body is placed at that page's bottom, below the rule.
    placed_note = must_placed(tree, note.id)
    assert placed_note.page == ref_page
    assert placed_note.pb.y > rule_y


# ---------------------------------------------------------------------------


def test_collects_the_referenced_note_at_the_document_end_under_a_separator_rule():
    """
    "collects the referenced note at the document end, under a separator rule"
    """
    note = para("the endnote body")
    ref_para = super_ref_para("body text", "en1", "endnote_ref")
    d = replace(doc_of(ref_para), endnotes={"en1": (note,)})
    tree = layout(d)
    # The note body is placed somewhere…
    placed_note = must_placed(tree, note.id)
    # …on a page carrying the endnote separator rule, below that rule…
    en_rule_y = tree.pages[placed_note.page].endnote_rule_y
    assert en_rule_y is not None
    assert en_rule_y > 0
    assert placed_note.pb.y > en_rule_y
    # and at or after the page the reference paragraph landed on (document-end placement).
    ref_page = must_placed(tree, ref_para.id).page
    assert placed_note.page >= ref_page
    # The note carries its number marker (paint-only), hung in the indent.
    assert placed_note.pb.marker is not None
    assert placed_note.pb.marker.text == "1"


def test_keeps_an_endnote_on_the_body_page_when_space_remains():
    footnote = para("the footnote body")
    endnote = para("the endnote body")
    footnote_ref = super_ref_para("body with footnote", "fn1", "footnote_ref")
    endnote_ref = super_ref_para("body with endnote", "en1", "endnote_ref")
    document = replace(
        doc_of(footnote_ref, endnote_ref),
        footnotes={"fn1": (footnote,)},
        endnotes={"en1": (endnote,)},
    )

    tree = layout(document)

    body_page = must_placed(tree, endnote_ref.id).page
    placed_endnote = must_placed(tree, endnote.id)
    placed_footnote = must_placed(tree, footnote.id)
    assert placed_endnote.page == body_page
    assert placed_footnote.page == body_page
    page = tree.pages[body_page]
    assert page.endnote_rule_y is not None
    assert page.footnote_rule_y is not None
    assert page.endnote_rule_y < placed_endnote.pb.y < page.footnote_rule_y


def test_endnote_starts_on_a_new_page_when_the_last_body_page_has_no_room():
    endnote = para("the endnote body")
    body = tuple(para(f"body paragraph {index}") for index in range(41))
    endnote_ref = super_ref_para("body with endnote", "en1", "endnote_ref")
    document = replace(
        doc_of(*body, endnote_ref),
        endnotes={"en1": (endnote,)},
    )

    tree = layout(document)

    ref_page = must_placed(tree, endnote_ref.id).page
    placed_endnote = must_placed(tree, endnote.id)
    assert placed_endnote.page == ref_page + 1
    page = tree.pages[placed_endnote.page]
    assert page.endnote_rule_y is not None
    assert placed_endnote.pb.y > page.endnote_rule_y


def test_collects_an_endnote_referenced_from_inside_a_table_cell():
    """
    "collects an endnote referenced from inside a table cell"
    """
    note = para("the endnote body")
    ref_cell = TableCell(
        id=fresh(),
        blocks=(super_ref_para("cell text", "en1", "endnote_ref"),),
    )
    t = table(((ref_cell, cell("other")),))
    d = replace(doc_of(t), endnotes={"en1": (note,)})
    tree = layout(d)
    placed_note = must_placed(tree, note.id)
    rule_y = tree.pages[placed_note.page].endnote_rule_y
    assert rule_y is not None
    assert rule_y > 0
    assert placed_note.pb.y > rule_y


# ---------------------------------------------------------------------------


def test_decorates_an_entry_with_its_targets_live_page_number():
    """
    "decorates an entry with its target's live page number"
    """
    target = para("CHAPTER FIVE", {"page_break_before": True})
    entry = para("Chapter Five", {"toc_entry": TocEntry(target_id=target.id, level=1)})
    tree = layout(doc_of(entry, target))
    # target was pushed to page 2 by its page break
    assert must_placed(tree, target.id).page == 1
    toc = must_placed(tree, entry.id).pb.toc
    assert toc is not None
    assert toc.num_text == "2"  # displayed number of the target's page


def test_fills_the_entry_dot_leader_with_period_glyphs():
    """
    "fills an entry's dot leader with period glyphs"
    """
    target = para("CHAPTER FIVE", {"page_break_before": True})
    entry = para("Chapter Five", {"toc_entry": TocEntry(target_id=target.id, level=1)})
    tree = layout(doc_of(entry, target))
    toc = must_placed(tree, entry.id).pb.toc
    assert toc is not None
    # OOXML draws a tab leader as period characters of the entry's font, so the
    # decoration carries a run of dots instead of painting a dashed rule.
    assert toc.leader_text
    assert set(toc.leader_text) == {"."}


def test_an_adopted_pass_reuses_the_prior_toc_page_map():
    """A page adopted verbatim needs no block walk to place its TOC targets.

    The map is published with the flow artifacts and consulted only for pages
    the pass adopted with an unchanged displayed number; the walk covers the
    re-flowed window. Poisoning the cached number proves the reuse: a pass
    that re-walked the page would resolve the target's real page again.
    """
    target = para("CHAPTER FIVE", {"page_break_before": True})
    entry = para("Chapter Five", {"toc_entry": TocEntry(target_id=target.id, level=1)})
    doc = doc_of(entry, target, para("body text"))

    engine = create_layout_engine()
    first = engine.layout(doc)
    assert must_placed(first, entry.id).pb.toc.num_text == "2"  # type: ignore[union-attr]
    artifacts = engine._flow_cache.artifacts
    assert artifacts is not None
    assert artifacts.toc_first == {target.id: 2}

    # White-box: the untouched document adopts every page, so the poisoned
    # number must survive - that is the "walk skipped" proof.
    artifacts.toc_first[target.id] = 42
    adopted = engine.layout(doc)
    assert must_placed(adopted, entry.id).pb.toc.num_text == "42"  # type: ignore[union-attr]

    # A page-count change renumbers every page: the map must not be reused,
    # and the fresh walk must win over the stale entry.
    grown = doc_of(entry, para("shift", {"page_break_before": True}), target, para("x"))
    shifted = engine.layout(grown)
    assert must_placed(shifted, target.id).page == 2
    assert must_placed(shifted, entry.id).pb.toc.num_text == "3"  # type: ignore[union-attr]


# ---------------------------------------------------------------------------


def test_lowers_content_top_px_when_the_header_is_taller_than_the_top_margin():
    """
    "lowers contentTopPx when the header is taller than the top margin"
    """
    header = [para(f"header line {i}") for i in range(8)]
    tree = layout(doc_of(para("body"), header=tuple(header)))
    assert tree.pages[0].content_top_px > SECTION.margin_px.top


# ---------------------------------------------------------------------------


def footer_bottom(tree: LayoutTree) -> float:
    footer = tree.pages[0].footer
    assert footer is not None
    return max(b.y + ln.y + ln.height for b in footer for ln in b.lines)


def test_anchors_the_footers_bottom_edge_at_the_footer_distance_from_the_page_bottom():
    """
    "anchors the footer's bottom edge at the footer distance from the page bottom"
    """
    tree = layout(doc_of(para("body"), footer=(para("F"),), footer_distance_px=30))
    assert footer_bottom(tree) == close(SECTION.page_height_px - 30, 0)


def test_centers_the_footer_in_the_bottom_margin_when_no_distance_is_set():
    """
    "centers the footer in the bottom margin when no distance is set"
    """
    tree = layout(doc_of(para("body"), footer=(para("F"),)))
    # sits inside the bottom margin, not pinned to a fixed distance.
    bottom = footer_bottom(tree)
    assert bottom < SECTION.page_height_px
    assert bottom > SECTION.page_height_px - SECTION.margin_px.bottom


def test_reserves_body_space_for_an_equation_block_in_an_anchored_footer():
    """
    "reserves body space for an equation block in an anchored footer"
    """
    # Anchored footer (footerDistancePx) high enough that its top sits above the
    # bottom margin, so the band reservation drives contentBottomPx. A footer whose
    # only content is an equation must still count as visible.
    eq = layout(
        doc_of(
            para("body"),
            footer=(equation_block("<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>"),),
            footer_distance_px=200,
        )
    )
    blank = layout(doc_of(para("body"), footer=(para(""),), footer_distance_px=200))
    # The equation reserves real height; a blank footer reserves nothing.
    assert eq.pages[0].content_bottom_px < blank.pages[0].content_bottom_px


# ---------------------------------------------------------------------------


def test_narrows_line_wrapping_by_the_right_indent():
    """
    "narrows line wrapping by the right indent"
    """
    long_text = ("word " * 40).strip()
    wide = para(long_text)
    narrow = para(long_text, {"indent_right_px": 200})
    wide_lines = len(must_placed(layout(doc_of(wide)), wide.id).pb.lines)
    narrow_lines = len(must_placed(layout(doc_of(narrow)), narrow.id).pb.lines)
    assert narrow_lines > wide_lines


def test_pulls_the_right_aligned_edge_in_by_exactly_the_right_indent():
    """
    "pulls the right-aligned edge in by exactly the right indent"
    """

    def right_edge(p: Paragraph) -> float:
        line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
        return max(f.x + f.width for f in line.fragments)

    plain = right_edge(para("hi", {"align": "right"}))
    indented = right_edge(para("hi", {"align": "right", "indent_right_px": 100}))
    assert plain - indented == close(100, 0)


# ---------------------------------------------------------------------------

BLUE_BORDER = CellBorder(color="#1a73e8", width_px=1)


def test_attaches_a_para_decor_box_spanning_the_content_width_minus_indents():
    """
    "attaches a paraDecor box spanning the content width minus indents"
    """
    border = replace(BLUE_BORDER, space_px=4.0)
    p = para(
        "boxed paragraph",
        {
            "borders": ParaBorders(top=border, bottom=border, left=border, right=border),
            "shading": "#eef4ff",
        },
    )
    pb = must_placed(layout(doc_of(p)), p.id).pb
    assert pb.para_decor is not None
    assert pb.para_decor.shading == "#eef4ff"
    assert pb.para_decor.borders is not None
    assert pb.para_decor.borders.top is not None
    assert pb.para_decor.borders.top.color == "#1a73e8"
    # content box is 816 - 96 - 96 = 624 wide, no indents.
    assert pb.para_decor.width == close(624, 0)
    # height equals the single line's height (line height 1 → 16px char → 16px line).
    assert pb.para_decor.height == close(pb.lines[0].height, 5)
    # A bordered paragraph carries the border-to-text padding so the rule sits
    # outside the glyphs.
    assert pb.para_decor.pad == 4


def test_uses_no_padding_for_a_shading_only_paragraph_fill_stays_at_the_text_edge():
    """
    "uses no padding for a shading-only paragraph (fill stays at the text edge)"
    """
    p = para("shaded only", {"shading": "#eef4ff"})
    pb = must_placed(layout(doc_of(p)), p.id).pb
    assert pb.para_decor is not None
    assert pb.para_decor.shading == "#eef4ff"
    assert pb.para_decor.borders is None
    assert pb.para_decor.pad == 0


def test_reserves_the_border_to_text_padding_in_the_block_gap_so_the_box_clears_the_next_block():
    """
    "reserves the border-to-text padding in the block gap so the box clears the next block"
    """
    top = para("first")
    boxed = para("boxed", {"borders": ParaBorders(left=CellBorder(color="#000", width_px=1))})
    after = para("after")
    tree = layout(doc_of(top, boxed, after))
    boxed_pb = must_placed(tree, boxed.id).pb
    after_pb = must_placed(tree, after.id).pb
    assert boxed_pb.para_decor is not None
    # The box bottom sits `pad` below the text; the follower clears that.
    assert after_pb.y >= (
        boxed_pb.y + boxed_pb.para_decor.height + (boxed_pb.para_decor.pad or 0.0) - 0.01
    )


def test_top_only_paragraph_border_does_not_add_empty_bottom_reserve():
    top_border = CellBorder(color="#808080", width_px=0.67, space_px=8.0)

    def baseline_gap(with_border: bool) -> tuple[float, float]:
        heading = para(
            "heading",
            {
                "borders": ParaBorders(top=top_border) if with_border else None,
                "space_after_px": 18.67,
            },
        )
        body = para("body", {"space_before_px": 3.87})
        tree = layout(doc_of(heading, body))
        heading_pb = must_placed(tree, heading.id).pb
        body_pb = must_placed(tree, body.id).pb
        heading_line = heading_pb.lines[0]
        body_line = body_pb.lines[0]
        heading_baseline = heading_pb.y + heading_line.y + heading_line.ascent
        body_baseline = body_pb.y + body_line.y + body_line.ascent
        heading_page_y = heading_pb.y
        return body_baseline - heading_baseline, heading_page_y

    bordered_gap, bordered_y = baseline_gap(True)
    plain_gap, plain_y = baseline_gap(False)
    assert bordered_gap == pytest.approx(plain_gap, abs=0.01)
    # Keep the top border's own clearance; only the invisible bottom reserve
    # is omitted.
    assert bordered_y - plain_y == pytest.approx(
        top_border.space_px + top_border.width_px / 2
    )


def test_border_pair_spacing_collapses_inner_edges_with_equal_paragraph_margins():
    edge = CellBorder(color="#808080", width_px=0.5, space_px=1.33)
    borders = ParaBorders(top=edge, right=edge, bottom=edge, left=edge)
    margin = 58 / 15
    spacing = {"space_before_px": margin, "space_after_px": margin}
    plain_before = [para("plain before", spacing) for _ in range(2)]
    bordered = [para("bordered", {**spacing, "borders": borders}) for _ in range(4)]
    plain_after = [para("plain after", spacing) for _ in range(2)]
    doc = doc_of(*plain_before, *bordered, *plain_after)
    tree = layout(doc)

    def baseline(block: Paragraph) -> float:
        placed = must_placed(tree, block.id).pb
        line = placed.lines[0]
        return placed.y + line.y + line.ascent

    plain_step = baseline(plain_before[1]) - baseline(plain_before[0])
    bordered_step = baseline(bordered[1]) - baseline(bordered[0])
    assert bordered_step == pytest.approx(plain_step, abs=0.01)

    engine = create_layout_engine()
    engine.layout(doc)
    inserted = para("inserted bordered", {**spacing, "borders": borders})
    updated = replace(
        doc,
        blocks=doc.blocks[:4] + (inserted,) + doc.blocks[4:],
    )
    incremental = engine.layout(updated)
    fresh = create_layout_engine().layout(updated)
    assert incremental == fresh


def test_multiline_border_pairs_collapse_shared_edges_with_equal_paragraph_margins():
    edge = CellBorder(color="#808080", width_px=0.5, space_px=1.33)
    borders = ParaBorders(top=edge, right=edge, bottom=edge, left=edge)
    margin = 58 / 15
    spacing = {"space_before_px": margin, "space_after_px": margin}
    text = "word " * 42
    plain = [para(text, spacing) for _ in range(2)]
    bordered = [para(text, {**spacing, "borders": borders}) for _ in range(4)]
    tree = layout(doc_of(*plain, *bordered))

    def baseline(block: Paragraph) -> float:
        placed = must_placed(tree, block.id).pb
        assert len(placed.lines) > 1
        line = placed.lines[0]
        return placed.y + line.y + line.ascent

    plain_step = baseline(plain[1]) - baseline(plain[0])
    bordered_step = baseline(bordered[1]) - baseline(bordered[0])
    assert bordered_step == pytest.approx(plain_step, abs=0.01)

    doc = doc_of(*plain, *bordered)
    engine = create_layout_engine()
    engine.layout(doc)
    inserted = para(text, {**spacing, "borders": borders})
    updated = replace(doc, blocks=doc.blocks[:4] + (inserted,) + doc.blocks[4:])
    assert engine.layout(updated) == create_layout_engine().layout(updated)


def test_joins_the_shading_across_a_collapsed_border_pair_margin():
    edge = CellBorder(color="#808080", width_px=0.5, space_px=1.33)
    borders = ParaBorders(top=edge, right=edge, bottom=edge, left=edge)
    margin = 58 / 15
    spacing = {"space_before_px": margin, "space_after_px": margin}
    first = para("first", {**spacing, "borders": borders, "shading": "#e6e6e6"})
    second = para("second", {**spacing, "borders": borders, "shading": "#e6e6e6"})
    tree = layout(doc_of(first, second))

    first_pb = must_placed(tree, first.id).pb
    second_pb = must_placed(tree, second.id).pb
    first_decor = first_pb.para_decor
    second_decor = second_pb.para_decor
    assert first_decor is not None and first_decor.borders is not None
    assert second_decor is not None and second_decor.borders is not None
    # The shared edges collapse, but the shaded group stays one continuous fill:
    # the upper box reaches down across the collapsed margin to the lower box.
    assert first_decor.borders.bottom is None
    assert second_decor.borders.top is None
    first_box = para_decor_box(first_pb.x, first_pb.y, first_decor)
    second_box = para_decor_box(second_pb.x, second_pb.y, second_decor)
    assert first_box.y + first_box.height == pytest.approx(second_box.y, abs=0.01)


def test_multiline_border_pair_keeps_edges_across_page_break():
    edge = CellBorder(color="#808080", width_px=0.5, space_px=1.33)
    borders = ParaBorders(top=edge, right=edge, bottom=edge, left=edge)
    margin = 58 / 15
    spacing = {"space_before_px": margin, "space_after_px": margin}
    first = para("word " * 42, {**spacing, "borders": borders})
    second = para(
        "word " * 42,
        {**spacing, "borders": borders, "page_break_before": True},
    )
    tree = layout(doc_of(first, second))
    first_placed = must_placed(tree, first.id)
    second_placed = must_placed(tree, second.id)
    assert first_placed.page != second_placed.page
    first_decor = first_placed.pb.para_decor
    second_decor = second_placed.pb.para_decor
    assert first_decor is not None and first_decor.borders is not None
    assert second_decor is not None and second_decor.borders is not None
    assert first_decor.borders.bottom is not None
    assert second_decor.borders.top is not None


def test_joins_paragraph_borders_after_a_block_split_across_a_page_break():
    edge = CellBorder(color="#808080", width_px=0.5, space_px=1.33)
    borders = ParaBorders(top=edge, right=edge, bottom=edge, left=edge)
    margin = 58 / 15
    spacing = {"space_before_px": margin, "space_after_px": margin}
    # Four two-line paragraphs, then a bordered paragraph long enough to spill
    # onto the next page, then a second bordered paragraph that must join it.
    head = [para("head " * 30, spacing) for _ in range(4)]
    long_bordered = para("word " * 700, {**spacing, "borders": borders})
    tail = para("tail", {**spacing, "borders": borders})
    tree = layout(doc_of(*head, long_bordered, tail))

    def page_of(block_id: str) -> int:
        for number, page in enumerate(tree.pages, start=1):
            if any(pb.block_id == block_id for pb in page.blocks):
                return number
        raise AssertionError(f"block {block_id!r} is not placed")

    # The long bordered paragraph really does continue on the next page.
    long_part = next(
        pb
        for page in tree.pages[1:]
        for pb in page.blocks
        if pb.block_id == long_bordered.id
    )
    assert long_part.first_line_index > 0
    tail_page = page_of(tail.id)
    continuation_page = next(
        number
        for number, page in enumerate(tree.pages, start=1)
        if any(pb is long_part for pb in page.blocks)
    )
    assert tail_page == continuation_page

    decor = next(
        pb for pb in tree.pages[tail_page - 1].blocks if pb.block_id == tail.id
    ).para_decor
    assert decor is not None and decor.borders is not None
    # The shared edge collapses: the second box keeps no top border or padding,
    # otherwise the pair would draw a doubled line and a doubled margin.
    assert decor.borders.top is None
    assert decor.top_pad == 0.0


def test_narrows_the_box_by_left_right_indents():
    """
    "narrows the box by left + right indents"
    """
    p = para(
        "boxed",
        {
            "borders": ParaBorders(left=BLUE_BORDER),
            "indent_left_px": 40,
            "indent_right_px": 24,
        },
    )
    pb = must_placed(layout(doc_of(p)), p.id).pb
    assert pb.para_decor is not None
    assert pb.para_decor.width == close(624 - 40 - 24, 0)


def test_leaves_para_decor_absent_on_a_plain_paragraph():
    """
    "leaves paraDecor absent on a plain paragraph"
    """
    p = para("plain")
    assert must_placed(layout(doc_of(p)), p.id).pb.para_decor is None


def test_reserves_the_top_bottom_border_widths_in_the_block_gap_so_the_next_block_clears_the_box():
    """
    "reserves the top/bottom border widths in the block gap so the next block clears the box"
    """
    top = para("first")
    boxed = para(
        "boxed",
        {
            "borders": ParaBorders(
                top=CellBorder(color="#000", width_px=4),
                bottom=CellBorder(color="#000", width_px=4),
            )
        },
    )
    after = para("after")
    tree = layout(doc_of(top, boxed, after))
    boxed_pb = must_placed(tree, boxed.id).pb
    after_pb = must_placed(tree, after.id).pb
    assert boxed_pb.para_decor is not None
    # The painters centre the rule on the decoration-box edge, so only the outer
    # half of the bottom stroke lies beyond the box.
    assert after_pb.y >= boxed_pb.y + boxed_pb.para_decor.height + 2 - 0.01


def test_reserves_the_border_box_around_a_float_adjacent_bordered_paragraph():
    """
    "reserves the border box around a float-adjacent bordered paragraph"
    """
    img = replace(image(200, 100), wrap="square", align="left")
    boxed = para(
        "boxed beside the float",
        {"borders": ParaBorders(left=CellBorder(color="#000", width_px=1, space_px=4.0))},
    )
    after = para("after")
    tree = layout(doc_of(img, boxed, after))
    boxed_pb = must_placed(tree, boxed.id).pb
    after_pb = must_placed(tree, after.id).pb
    assert boxed_pb.para_decor is not None
    assert boxed_pb.para_decor.pad == 4
    # The follower clears the box (text bottom + the reserved padding), so the
    # float-path placement reserves the box just like the normal path.
    assert after_pb.y >= (
        boxed_pb.y + boxed_pb.para_decor.height + (boxed_pb.para_decor.pad or 0.0) - 0.01
    )


def _lines_inside(
    tree: LayoutTree,
    skip_ids: set[str],
    box: tuple[float, float, float, float],
) -> int:
    """How many text fragments land inside ``box`` = (x0, y0, x1, y1).

    A ``LineBox``/``InlineFragment`` coordinate is RELATIVE to the placed block
    that owns it, so it is added to ``pb.x``/``pb.y`` before it means anything
    on the page. Reading them as page-absolute makes every overlap check report
    zero - a silent false pass.
    """
    x0, y0, x1, y1 = box
    hits = 0
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id in skip_ids or pb.lines is None:
                continue
            for line in pb.lines:
                ly0 = pb.y + line.y
                ly1 = ly0 + line.height
                for frag in line.fragments:
                    fx0 = pb.x + frag.x
                    fx1 = fx0 + frag.width
                    if fx1 > x0 and fx0 < x1 and ly1 > y0 and ly0 < y1:
                        hits += 1
    return hits


def _image_box(tree: LayoutTree, block_id: str) -> tuple[float, float, float, float]:
    """The page-absolute ``(x0, y0, x1, y1)`` a placed image occupies.

    A ``PlacedBlock`` carries no extent of its own - it is a content-box origin
    plus the lines that live under it - so an image reports its size through
    ``pb.image``.
    """
    pb = must_placed(tree, block_id).pb
    assert pb.image is not None
    return (pb.x, pb.y, pb.x + pb.image.width, pb.y + pb.image.height)


def test_an_anchored_square_image_still_carves_a_band_for_the_text():
    """
    "anchor and wrap are orthogonal: an anchored square image still flows"
    """
    # wp:anchor names the POSITION reference and wp:wrapSquare the TEXT FLOW, so
    # a document that sets both - which OOXML writes and our importer already
    # produced - has to flow. ``place_anchored_image`` would return early and
    # drop the wrap on the floor, and the text ran straight through the picture.
    img = replace(
        image(200, 100),
        wrap="square",
        align="left",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=0.0,
            offset_y_px=0.0,
            rel_from_h="page",
            rel_from_v="page",
        ),
    )
    after = para("the text flows beside the anchored picture " * 4)
    tree = layout(doc_of(img, after))
    assert _lines_inside(tree, {img.id}, _image_box(tree, img.id)) == 0


def test_an_anchored_square_image_leaves_the_text_above_it_alone():
    """
    "an anchored wrapSquare pushes only the text below its own top"
    """
    # OOXML reflows around a wrapSquare object only FROM the anchor paragraph
    # downward; text already above it is never moved. An in-flow float whose
    # ``top`` is its registration flow position reproduces that exactly.
    before = para("one\n" * 12)
    img = replace(
        image(200, 100),
        wrap="square",
        align="left",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=0.0,
            offset_y_px=400.0,
            rel_from_h="page",
            rel_from_v="page",
        ),
    )
    tree = layout(doc_of(before, img))
    before_pb = must_placed(tree, before.id).pb
    img_pb = must_placed(tree, img.id).pb
    # The lead paragraph finishes above the picture it must not disturb, so the
    # picture is not hoisting text upward to make room for itself.
    last_line = before_pb.lines[-1]
    assert before_pb.y + last_line.y + last_line.height <= img_pb.y + 0.01


def test_an_anchored_image_without_a_square_wrap_still_lets_text_run_through():
    """
    "wp:wrapNone keeps the old behaviour: the text runs through the object"
    """
    # The control case that pins the contract from the other side. Losing the
    # wrap must not make every anchored object start wrapping, or behind-text
    # decorations and in-front badges would all begin to shove prose around.
    img = replace(
        image(200, 100),
        wrap=None,
        align="left",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=0.0,
            offset_y_px=0.0,
            rel_from_h="page",
            rel_from_v="page",
        ),
    )
    after = para("the text runs straight through " * 4)
    tree = layout(doc_of(img, after))
    assert _lines_inside(tree, {img.id}, _image_box(tree, img.id)) > 0


def test_decorates_a_bordered_shaded_paragraph_inside_a_table_cell():
    """
    "decorates a bordered/shaded paragraph inside a table cell"
    """
    boxed = para("cell box", {"borders": ParaBorders(left=BLUE_BORDER), "shading": "#eef4ff"})
    t = table_with_cell_blocks(boxed)
    tree = layout(doc_of(t))
    table_pb = must_placed(tree, t.id).pb
    assert table_pb.table is not None
    cell_para = next(
        b for b in table_pb.table.rows[0].cells[0].blocks if b.block_id == boxed.id
    )
    assert cell_para.para_decor is not None
    assert cell_para.para_decor.shading == "#eef4ff"
    assert cell_para.para_decor.borders is not None
    assert cell_para.para_decor.borders.left is not None
    assert cell_para.para_decor.borders.left.color == "#1a73e8"
    assert cell_para.para_decor.width > 0


def test_decorates_a_bordered_shaded_paragraph_in_a_header_band():
    """
    "decorates a bordered/shaded paragraph in a header band"
    """
    boxed = para("header box", {"borders": ParaBorders(bottom=BLUE_BORDER), "shading": "#eef4ff"})
    tree = layout(doc_of(para("body"), header=(boxed,)))
    header_pb = next(b for b in tree.pages[0].header if b.block_id == boxed.id)
    assert header_pb.para_decor is not None
    assert header_pb.para_decor.shading == "#eef4ff"
    assert header_pb.para_decor.borders is not None
    assert header_pb.para_decor.borders.bottom is not None
    assert header_pb.para_decor.borders.bottom.color == "#1a73e8"


# ---------------------------------------------------------------------------


def left_float(w: float, h: float) -> ImageBlock:
    """
    a left-floated image: text flows beside it, y is not advanced."""
    return replace(image(w, h), wrap="square", align="left")


def test_justifies_wrapped_lines_beside_a_float_not_just_left_aligns_them():
    """
    "justifies wrapped lines beside a float (not just left-aligns them)"
    """
    img = left_float(200, 100)
    body = para(("word " * 120).strip(), {"align": "justify"})
    pb = must_placed(layout(doc_of(img, body)), body.id).pb
    # Lines whose fragments start well past the left margin are beside the float.
    beside_float = [
        ln for ln in pb.lines if (ln.fragments[0].x if ln.fragments else 0) > 150
    ]
    assert len(beside_float) > 1
    # Justify stretches spaces via wordSpacingPx; a left fallback never sets it.
    justified_beside_float = any(
        (f.word_spacing_px or 0) > 0 for ln in beside_float for f in ln.fragments
    )
    assert justified_beside_float is True


def test_leaves_wrapped_lines_beside_a_float_ragged_when_the_paragraph_is_left_aligned():
    """
    "leaves wrapped lines beside a float ragged when the paragraph is left-aligned"
    """
    img = left_float(200, 100)
    body = para(("word " * 120).strip(), {"align": "left"})
    pb = must_placed(layout(doc_of(img, body)), body.id).pb
    any_word_spacing = any(
        (f.word_spacing_px or 0) > 0 for ln in pb.lines for f in ln.fragments
    )
    assert any_word_spacing is False


def test_drops_a_table_below_an_active_float_instead_of_overlapping_it():
    """
    "drops a table below an active float instead of overlapping it"
    """
    img = left_float(200, 100)
    t = table(((cell("a"), cell("b")),))
    tree = layout(doc_of(img, t))
    img_pb = must_placed(tree, img.id).pb
    table_pb = must_placed(tree, t.id).pb
    # The table must start at or below the float's bottom edge - never beside it.
    assert table_pb.y >= img_pb.y + 100


def test_drops_a_following_block_image_below_an_active_float_instead_of_overlapping_it():
    """
    "drops a following block image below an active float instead of overlapping it"
    """
    # Regression: wrapping the first of two consecutive images made it
    # vanish - the second (block) image was placed at the float's un-advanced y and
    # painted over it. A block image is atomic, so it must sit below the float.
    first = left_float(200, 100)
    second = image(150, 110)  # a plain block image following the float
    tree = layout(doc_of(first, second))
    first_pb = must_placed(tree, first.id).pb
    second_pb = must_placed(tree, second.id).pb
    assert second_pb.y >= first_pb.y + 100


def test_hangs_a_list_marker_beside_a_left_float_not_stranded_on_top_of_it():
    """
    "hangs a list marker beside a left float, not stranded on top of it"
    """
    img = left_float(200, 100)
    item = para(
        "Item text that flows beside the floated image and wraps onward",
        {"list": ParaListRef(list_id="numbers", level=0)},
    )
    d = replace(doc_of(img, item), lists={"numbers": default_list_definition("decimal")})
    tree = layout(d)
    img_pb = must_placed(tree, img.id).pb
    assert img_pb.image is not None
    img_right = img_pb.x + img_pb.image.width
    pb = must_placed(tree, item.id).pb
    # The first line is pushed right past the float…
    assert pb.lines[0].fragments[0].x > 150
    # …and the marker hangs with it, clear of the image - not back at the margin.
    assert pb.marker is not None
    assert pb.marker.x >= img_right


# ---------------------------------------------------------------------------


def center_square(width_px: float, height_px: float) -> ShapeBlock:
    return ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=width_px,
        height_px=height_px,
        align="center",
        wrap="square",
    )


def test_floats_a_centered_square_shape_does_not_push_text_down_with_text_on_both_sides():
    """
    "floats a centered square shape (does not push text down) with text on both sides"
    """
    s = center_square(200, 120)
    body = para(("word " * 160).strip())
    tree = layout(doc_of(s, body))
    s_pb = must_placed(tree, s.id).pb
    body_pb = must_placed(tree, body.id).pb
    # The shape is centered in the 624px content box (not hugging the left margin).
    assert s_pb.x > 96 + 100
    # The paragraph flows BESIDE the shape (float), sharing its vertical band - not
    # dropped below it as an in-flow block would be.
    assert body_pb.y < s_pb.y + 120
    # Some line has fragments in BOTH flanking gaps: one left of the shape and one
    # right of it - OOXML's wrapText="bothSides".
    assert s_pb.shape is not None
    shape_left = s_pb.x
    shape_right = s_pb.x + s_pb.shape.width
    two_sided = any(
        any(body_pb.x + f.x < shape_left for f in ln.fragments)
        and any(body_pb.x + f.x >= shape_right for f in ln.fragments)
        for ln in body_pb.lines
    )
    assert two_sided is True


def test_does_not_push_right_gap_text_right_by_the_paragraphs_own_indent():
    """
    "does NOT push right-gap text right by the paragraph's own indent"
    """
    # The right gap must start at box.right.x0 (shape right edge + float gutter),
    # regardless of the paragraph's left indent - placed.x already bakes the indent
    # in, so the right gap must subtract it back rather than add it again.
    s = center_square(200, 120)
    indent = 48
    body = para(("word " * 160).strip(), {"indent_left_px": indent})
    tree = layout(doc_of(s, body))
    s_pb = must_placed(tree, s.id).pb
    body_pb = must_placed(tree, body.id).pb
    assert s_pb.shape is not None
    shape_right = s_pb.x + s_pb.shape.width
    gutter = 10  # FLOAT_GUTTER in
    # The left edge of the right-gap text = the smallest page-x among fragments that
    # sit to the right of the shape, across every two-sided line.
    right_gap_start = math.inf
    for ln in body_pb.lines:
        for f in ln.fragments:
            px = body_pb.x + f.x
            if px >= shape_right:
                right_gap_start = min(right_gap_start, px)
    assert math.isfinite(right_gap_start)  # some text landed in the right gap
    # It hugs the shape's right edge + gutter - NOT offset by the 48px indent.
    assert right_gap_start == close(shape_right + gutter, 0)
    assert right_gap_start < shape_right + gutter + indent - 1


# ---------------------------------------------------------------------------


def shape_with_text(width_px: float, height_px: float, text: str) -> ShapeBlock:
    return ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=width_px,
        height_px=height_px,
        align="left",
        text=ShapeTextBody(blocks=(para(text),)),
    )


def test_flags_overflow_when_the_laid_out_text_is_taller_than_the_box():
    """
    "flags overflow when the laid-out text is taller than the box"
    """
    s = shape_with_text(120, 28, ("word " * 60).strip())
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.text.overflow is True


def test_leaves_overflow_unset_when_the_text_fits():
    """
    "leaves overflow unset when the text fits"
    """
    s = shape_with_text(240, 200, "hi")
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.text.overflow is None


def test_does_not_flag_text_that_is_taller_than_the_inset_available_height_but_still_fits_the_box():
    """
    "does NOT flag text that is taller than the inset-available height but still fits the box"
    """
    # One 24px line in a 30px box: taller than avail (30 - 9.6 = 20.4) but the glyphs
    # (top inset 4.8 + 24 = 28.8) sit inside the 30px box, so it's not clipped - the
    # flag must not fire, else the showcase text boxes would show a false indicator.
    s = shape_with_text(240, 30, "hi")
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.text.overflow is None


def test_grows_the_shape_box_to_fit_auto_fit_text():
    """
    "grows the shape box to fit auto-fit text"
    """
    # a:spAutoFit - the stored extent is a hint, not a clip. OOXML sizes the box
    # to its painted text, so a 28px box holding two 24px lines grows instead of
    # clipping the second one.
    s = ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=28,
        align="left",
        text=ShapeTextBody(blocks=(para("word " * 60),), auto_fit=True),
    )
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.text.overflow is None
    assert pb.shape.height > 28


def test_grows_the_shape_box_width_to_fit_wrap_none_text():
    """
    "grows the shape box width to fit wrap-none text"
    """
    # bodyPr wrap="none" + a:spAutoFit: OOXML lays the text out unwrapped and
    # sizes the box to that one-line content instead of the stale extent.
    s = ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=28,
        align="left",
        text=ShapeTextBody(
            blocks=(para("a caption that is far wider"),), auto_fit=True, wrap_none=True
        ),
    )
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.width > 120
    assert len(pb.shape.text.blocks[0].lines) == 1


def test_keeps_the_stored_width_when_wrap_none_is_not_auto_fit():
    """
    "keeps the stored width when wrap-none is not auto-fit"
    """
    s = ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=200,
        align="left",
        text=ShapeTextBody(blocks=(para("a caption that is far wider"),), wrap_none=True),
    )
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.width == 120
    assert len(pb.shape.text.blocks[0].lines) == 1


def test_advances_the_flow_by_the_grown_auto_fit_shape_height():
    """
    "advances the flow by the grown auto-fit shape height"
    """
    s = ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120,
        height_px=28,
        align="left",
        text=ShapeTextBody(blocks=(para("word " * 60),), auto_fit=True),
    )
    after = para("after")
    tree = layout(doc_of(s, after))
    shaped = must_placed(tree, s.id).pb
    following = must_placed(tree, after.id).pb
    assert shaped.shape is not None
    assert following.y >= shaped.y + shaped.shape.height


def test_ignores_trailing_paragraph_spacing_only_painted_lines_count_toward_overflow():
    """
    "ignores trailing paragraph spacing - only PAINTED lines count toward overflow"
    """
    # Two 24px lines (bottom = 48) plus 20px of trailing space on the last paragraph
    # inflate the band height to ~68, but the painted glyphs (top inset 4.8 + 48 =
    # 52.8) sit inside a 60px box. This is the showcase text-box case: the flag must
    # key on the painted bottom, not the spacing-inflated text height.
    s = ShapeBlock(
        id=fresh(),
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=240,
        height_px=60,
        align="left",
        text=ShapeTextBody(blocks=(para("line one"), para("line two", {"space_after_px": 20}))),
    )
    pb = must_placed(layout(doc_of(s)), s.id).pb
    assert pb.shape is not None and pb.shape.text is not None
    assert pb.shape.text.overflow is None


# ---------------------------------------------------------------------------


def bg_image() -> ImageBlock:
    """
    (816×1056) background anchored to the page origin, behind text - the PARTY
    INVITATION.docx case. In OOXML it sits behind the text on one page."""
    return replace(
        image(816, 1056),
        anchor=ImageAnchor(
            behind=True, offset_x_px=0, offset_y_px=0, rel_from_h="page", rel_from_v="page"
        ),
    )


def front_image(z: int = 0) -> ImageBlock:
    """
    front-of-text anchor authored BEFORE the text must still paint over it."""
    return replace(
        image(200, 100),
        anchor=ImageAnchor(
            behind=False, offset_x_px=0, offset_y_px=0, rel_from_h="page", rel_from_v="page", z=z
        ),
    )


def cell_behind_image() -> ImageBlock:
    return replace(
        image(120, 120),
        anchor=ImageAnchor(
            behind=True,
            offset_x_px=5,
            offset_y_px=7,
            rel_from_h="column",
            rel_from_v="paragraph",
        ),
    )


def test_keeps_the_whole_document_on_one_page_background_consumes_no_flow_height():
    """
    "keeps the whole document on one page (background consumes no flow height)"
    """
    bg = bg_image()
    body = [para(t) for t in ("Title", "Saturday, 21 August", "Address", "Please bring", "RSVP")]
    tree = layout(doc_of(bg, *body))
    assert len(tree.pages) == 1  # a flow-block 1056px image would force page 2


def test_positions_the_background_at_its_origin_behind_text_first_in_the_page_block_list():
    """
    "positions the background at its origin, behind text, first in the page block list"
    """
    bg = bg_image()
    title = para("Title")
    tree = layout(doc_of(bg, title))
    page0 = tree.pages[0]
    assert page0.blocks[0].block_id == bg.id  # first → painted under the text
    assert page0.blocks[0].image is not None
    assert page0.blocks[0].image.behind is True
    assert page0.blocks[0].x == 0  # page-relative origin + 0 offset
    assert page0.blocks[0].y == 0
    # The title is NOT pushed down by the image's full-page height.
    title_pb = must_placed(tree, title.id).pb
    assert title_pb.y < 150  # near content top (96), not below a page of image


def test_does_not_reflow_surrounding_text_registers_no_float():
    """
    "does not reflow surrounding text (registers no float)"
    """
    bg = bg_image()
    body = para(("word " * 120).strip())
    with_bg = must_placed(layout(doc_of(bg, body)), body.id).pb
    without = must_placed(layout(doc_of(body)), body.id).pb
    # Same left edge and same wrapping as if the background weren't there.
    assert with_bg.lines[0].fragments[0].x == without.lines[0].fragments[0].x
    assert len(with_bg.lines) == len(without.lines)


def test_honors_a_paragraph_relative_negative_offset_bleed_toward_the_page_corner():
    """
    "honors a paragraph-relative negative offset (bleed toward the page corner)"
    """
    bg = replace(
        image(816, 1056),
        anchor=ImageAnchor(
            behind=True,
            offset_x_px=-90,
            offset_y_px=-90,
            rel_from_h="margin",
            rel_from_v="paragraph",
        ),
    )
    tree = layout(doc_of(bg, para("Title")))
    pb = tree.pages[0].blocks[0]
    # margin origin (left/top = 96) shifted by -90 → 6, just inside the page corner.
    assert pb.x == 6
    assert pb.y == 6


def test_moves_an_in_front_anchored_image_to_the_end_of_the_page_block_list_paints_over_text():
    """
    "moves an in-front anchored image to the END of the page block list (paints over text)"
    """
    fg = front_image()
    body = para("hello")
    tree = layout(doc_of(fg, body))  # authored first…
    blocks = tree.pages[0].blocks
    assert blocks[-1].block_id == fg.id  # …but painted last (on top)
    assert blocks[-1].image is not None
    assert blocks[-1].image.front is True


def test_orders_the_layers_behind_flow_front_regardless_of_document_order():
    """
    "orders the layers behind → flow → front regardless of document order"
    """
    behind = bg_image()
    front = front_image()
    body = para("middle")
    # Document order deliberately scrambled: front, body, behind.
    tree = layout(doc_of(front, body, behind))
    ids = [b.block_id for b in tree.pages[0].blocks]
    assert ids.index(behind.id) < ids.index(body.id)
    assert ids.index(body.id) < ids.index(front.id)


def test_stacks_same_layer_anchored_images_by_z_higher_paints_later():
    """
    "stacks same-layer anchored images by z (higher paints later)"
    """
    lo = front_image(1)
    hi = front_image(5)
    # hi authored first, but its higher z must place it after lo.
    tree = layout(doc_of(hi, lo, para("x")))
    ids = [b.block_id for b in tree.pages[0].blocks]
    assert ids.index(lo.id) < ids.index(hi.id)


def test_leaves_the_block_order_untouched_when_no_anchored_images_exist_no_pdf_drift():
    """
    "leaves the block order untouched when no anchored images exist (no PDF drift)"
    """
    a = para("a")
    t = table(((cell("x"),),))
    b = para("b")
    tree = layout(doc_of(a, t, b))
    # Plain flow documents must keep exact document order - the z-order pass is
    # skipped entirely, so canvas and PDF output are byte-identical to before.
    assert tuple(bl.block_id for bl in tree.pages[0].blocks) == (a.id, t.id, b.id)


def test_carries_the_behind_flag_and_lifts_a_cell_anchored_image_into_the_cells_behind_layer():
    """
    "carries the behind flag and lifts a cell anchored image into the cell's behind layer"
    """
    bg = cell_behind_image()
    txt = para("over the image")
    t = table_with_cell_blocks(bg, txt)
    tree = layout(doc_of(t))
    cell_blocks = tree.pages[0].blocks[0].table.rows[0].cells[0].blocks
    img_idx = next(
        (i for i, b in enumerate(cell_blocks) if b.image is not None and b.image.behind), -1
    )
    text_idx = next((i for i, b in enumerate(cell_blocks) if len(b.lines) > 0), -1)
    assert img_idx >= 0
    img_pb = cell_blocks[img_idx]
    assert img_pb.image is not None
    assert img_pb.image.behind is True
    assert img_pb.image.width == 120  # native size, not scaled to cell
    assert img_idx < text_idx  # behind layer paints before the text


def test_does_not_consume_cell_height_for_a_behind_cell_image_text_sits_at_the_cell_top():
    """
    "does not consume cell height for a behind cell image (text sits at the cell top)"
    """

    def text_y(blocks: tuple[Block, ...]) -> float:
        t = table_with_cell_blocks(*blocks)
        cell_blocks = layout(doc_of(t)).pages[0].blocks[0].table.rows[0].cells[0].blocks
        return next(b.y for b in cell_blocks if len(b.lines) > 0)

    # The 120px behind image must add no vertical space: the text lands at the
    # same y whether or not the behind image precedes it.
    assert text_y((cell_behind_image(), para("hello"))) == text_y((para("hello"),))


def test_leaves_a_cells_block_order_untouched_when_it_has_no_anchored_images_no_pdf_drift():
    """
    "leaves a cell's block order untouched when it has no anchored images (no PDF drift)"
    """
    # An ordinary image cell must keep document order and scale to the cell - the
    # recursive z-order pass is a no-op without behind/front images in the cell.
    flow = image(2000, 1000)  # wider than the cell → scaled down in-flow
    txt = para("caption")
    t = table_with_cell_blocks(flow, txt)
    cell_blocks = layout(doc_of(t)).pages[0].blocks[0].table.rows[0].cells[0].blocks
    assert cell_blocks[0].block_id == flow.id  # unchanged order
    assert cell_blocks[0].image is not None
    assert cell_blocks[0].image.behind is None
    assert cell_blocks[0].image.width < 2000  # still scaled to fit the cell
    assert cell_blocks[1].block_id == txt.id


def test_makes_a_behind_image_selectable_only_where_no_text_covers_it():
    """
    "makes a behind image selectable only where no text covers it"
    """
    bg = bg_image()  # full page (0,0)-(816,1056), behind text
    title = para("hello")
    tree = layout(doc_of(bg, title))
    title_pb = must_placed(tree, title.id).pb

    # Foreground hit-testing never returns the background.
    assert hit_test_object(tree, 0, 400, 400) is None
    # A click on the text falls through (caret), selecting no object.
    assert hit_test_selectable_object(tree, 0, title_pb.x + 4, title_pb.y + 2) is None
    # A click on the bare background (no text under it) selects the background.
    hit = hit_test_selectable_object(tree, 0, 400, title_pb.y + 300)
    assert hit is not None
    assert hit.block_id == bg.id
    # A background bleeding into the TOP MARGIN (above the content box) is still
    # found there - the controller must not let the header band gate it out.
    assert 30 < tree.pages[0].content_top_px
    hit_margin = hit_test_selectable_object(tree, 0, 400, 30)
    assert hit_margin is not None
    assert hit_margin.block_id == bg.id


# ---------------------------------------------------------------------------


def lines_of(p: Paragraph) -> tuple[LineBox, ...]:
    return must_placed(layout(doc_of(p)), p.id).pb.lines


def test_flags_the_paragraphs_final_line_with_paragraph_end_single_line_no_break():
    """
    "flags the paragraph's final line with paragraphEnd (single line, no break)"
    """
    lines = lines_of(para("Hello world"))
    assert len(lines) == 1
    assert lines[0].paragraph_end is True
    assert not lines[0].line_break


def test_flags_an_empty_paragraphs_sole_line_with_paragraph_end_word_shows_a_bare():
    """
    "flags an empty paragraph's sole line with paragraphEnd (OOXML shows a bare ¶)"
    """
    lines = lines_of(para(""))
    assert lines[-1].paragraph_end is True


def test_sets_paragraph_end_only_on_the_last_line_of_a_multi_line_paragraph():
    """
    "sets paragraphEnd ONLY on the last line of a multi-line paragraph"
    """
    lines = lines_of(para(("word " * 60).strip()))
    assert len(lines) > 1
    assert lines[-1].paragraph_end is True
    assert all(not ln.paragraph_end for ln in lines[:-1])
    # Wrapped lines are NOT manual breaks - no stray ↵ on soft-wrapped lines.
    assert all(not ln.line_break for ln in lines)


def test_marks_a_soft_line_break_v_with_line_break_and_the_paragraph_end_with_paragraph_end():
    """
    "marks a soft line break (\\v) with lineBreak and the paragraph end with paragraphEnd"
    """
    lines = lines_of(para("Line one\vLine two"))
    breaks = [ln for ln in lines if ln.line_break]
    assert len(breaks) == 1  # exactly the segment boundary
    assert not breaks[0].paragraph_end  # a break is not a paragraph end
    last = lines[-1]
    assert last.paragraph_end is True
    assert not last.line_break


def test_emits_a_tab_arrow_in_the_gap_a_tab_opened_ending_at_the_positioned_piece():
    """
    "emits a tab arrow in the gap a tab opened, ending at the positioned piece"
    """
    p = para("Left\tRight", {"tab_stops": (TabStop(pos_px=300, align="right", leader="dot"),)})
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    assert line.tab_arrows is not None
    assert len(line.tab_arrows) == 1
    arrow = line.tab_arrows[0]
    assert arrow.x2 > arrow.x1  # a real gap
    # The arrow gap closes exactly where the right-aligned piece begins.
    right = frag(line, "Right")
    assert arrow.x2 == close(right.x, 0)


def test_emits_a_tab_arrow_even_for_a_plain_leaderless_tab():
    """
    "emits a tab arrow even for a plain (leaderless) tab"
    """
    p = para("A\tB")
    line = must_placed(layout(doc_of(p)), p.id).pb.lines[0]
    assert line.leaders is None  # default tab stop has no leader…
    assert line.tab_arrows is not None
    assert len(line.tab_arrows) == 1  # …but the arrow is independent of leaders


def test_space_mark_xs_returns_one_mid_glyph_center_per_rendered_space_left_to_right():
    """
    "spaceMarkXs returns one mid-glyph center per rendered space, left to right"
    """
    p = para("a b c")  # two interior spaces at indices 1 and 3
    f = must_placed(layout(doc_of(p)), p.id).pb.lines[0].fragments[0]
    xs = space_mark_xs(f)
    assert len(xs) == 2
    assert xs[0] < xs[1]
    # Stub font: 16px → 8px/char. Space centers sit at frag.x + index*8 + 4.
    assert xs[0] == close(f.x + 1 * 8 + 4, 0)
    assert xs[1] == close(f.x + 3 * 8 + 4, 0)


# ---------------------------------------------------------------------------


def sum_widths(xs: Sequence[float]) -> float:
    return math.fsum(xs)


def autofit(rows: Sequence[Sequence[TableCell]], mode: str) -> TableBlock:
    """
    Stub font: 16px → 8px/char; default cell margin adds 7.2px L+R = 14.4 pad.
    Content box is 624px wide (816 − 96 − 96).
    """
    return replace(table(rows), width_mode=mode)  # type: ignore[arg-type]


def test_autofit_to_contents_shrinks_the_table_below_the_page_width_and_sizes_columns_by_content():
    """
    "AutoFit to Contents shrinks the table below the page width and sizes columns by content"
    """
    t = autofit(
        (
            (cell("ID"), cell("Description")),
            (cell("1"), cell("short")),
            (cell("42"), cell("a much longer description cell")),
        ),
        "autofitContents",
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    # ID col ≈ "ID"(16) + 14.4 = 30.4; the table is far narrower than the 624 box.
    assert placed.col_widths[0] == close(30.4, 0)
    assert placed.col_widths[0] < placed.col_widths[1]
    assert sum_widths(placed.col_widths) < 400
    assert placed.width < 400  # placed table width follows the solved total


def test_autofit_to_window_solves_by_content_then_fills_the_available_width():
    """
    "AutoFit to Window solves by content then fills the available width"
    """
    t = autofit(
        (
            (cell("ID"), cell("Description")),
            (cell("42"), cell("a much longer description cell")),
        ),
        "autofitWindow",
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert sum_widths(placed.col_widths) == close(624, 0)  # exactly fills the content box
    assert placed.col_widths[1] > placed.col_widths[0]  # proportions preserved


def test_fixed_tables_no_widthmode_keep_the_exact_colfractions_content_width_layout():
    """
    "fixed tables (no widthMode) keep the exact colFractions × content-width layout"
    """
    t = table(((cell("a"), cell("b"), cell("c")),))  # equal thirds, no widthMode
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    for w in placed.col_widths:
        assert w == close(208, 0)  # 624 / 3
    assert sum_widths(placed.col_widths) == close(624, 0)


def test_fixed_table_with_a_px_preferred_width_sizes_the_whole_grid_to_that_width():
    """
    "fixed table with a px preferred width sizes the whole grid to that width"
    """
    t = replace(
        table(((cell("a"), cell("b")),)),
        preferred_width=TablePreferredWidth(type="px", value=300),
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert placed.width == close(300, 0)
    assert sum_widths(placed.col_widths) == close(300, 0)
    for w in placed.col_widths:
        assert w == close(150, 0)  # proportions preserved


def test_fixed_table_with_a_percent_preferred_width_sizes_to_that_fraction_of_the_content_box():
    """
    "fixed table with a percent preferred width sizes to that fraction of the content box"
    """
    t = replace(
        table(((cell("a"), cell("b")),)),
        preferred_width=TablePreferredWidth(type="pct", value=50),
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert placed.width == close(312, 0)  # 624 * 0.5


def test_lays_an_authored_px_width_wider_than_the_content_box_out_as_written():
    """
    "lays an authored px width wider than the content box out as written"
    """
    # OOXML keeps an authored (non-percent) width even past the content box:
    # COM on a private OOXML sample APPENDIX measured 853.7pt laid out in a 415pt
    # span (schema-capped at 1584pt only). Percent widths stay capped.
    t = replace(
        table(((cell("a"), cell("b")),)),
        preferred_width=TablePreferredWidth(type="px", value=5000),
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert placed.width == close(5000, 0)

    capped = replace(
        table(((cell("a"), cell("b")),)),
        preferred_width=TablePreferredWidth(type="pct", value=200),
    )
    placed_capped = must_placed(layout(doc_of(capped)), capped.id).pb.table
    assert placed_capped.width == close(624, 0)  # 200% clamped to the box


def test_center_aligns_a_narrow_table_by_offsetting_its_x_within_the_content_band():
    """
    "center-aligns a narrow table by offsetting its x within the content band"
    """
    t = replace(
        table(((cell("a"), cell("b")),)),
        preferred_width=TablePreferredWidth(type="px", value=300),
        align="center",
    )
    pb = must_placed(layout(doc_of(t)), t.id).pb
    assert pb.table is not None
    assert pb.table.x == close(96 + (624 - 300) / 2, 0)  # left margin + half the slack
    assert pb.x == close(96 + (624 - 300) / 2, 0)


def test_right_aligns_a_narrow_table_flush_to_the_content_bands_right_edge():
    """
    "right-aligns a narrow table flush to the content band's right edge"
    """
    t = replace(
        table(((cell("a"), cell("b")),)),
        preferred_width=TablePreferredWidth(type="px", value=300),
        align="right",
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert placed.x == close(96 + (624 - 300), 0)
    assert placed.x + placed.width == close(96 + 624, 0)


def test_aligns_an_autofit_to_contents_table_too_alignment_is_independent_of_width_mode():
    """
    "aligns an AutoFit-to-Contents table too (alignment is independent of width mode)"
    """
    t = replace(autofit(((cell("ID"), cell("x")),), "autofitContents"), align="right")
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert placed.x > 96  # shifted right of the left margin
    assert placed.x + placed.width == close(96 + 624, 0)  # flush right edge



# would blow ruff E501 (100); the docstring below keeps the description verbatim.
def test_distributes_a_colspan_cells_demand_across_covered_columns_keeps_the_grid():
    """
    "distributes a colSpan cell's demand across the columns it covers without breaking the grid"
    """
    t = autofit(
        (
            (cell("A wide spanning header", col_span=3),),
            (cell("a"), cell("bb"), cell("ccc")),
        ),
        "autofitContents",
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert len(placed.col_widths) == 3
    assert all(math.isfinite(w) and w > 0 for w in placed.col_widths)


def test_clamps_a_column_up_to_a_cells_preferred_width_w_tcw():
    """
    "clamps a column up to a cell's preferred width (w:tcW)"
    """
    t = autofit(
        ((cell("x", preferred_width=CellPreferredWidth(px=300, type="abs")), cell("y")),),
        "autofitContents",
    )
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert placed.col_widths[0] >= 299  # preference wins over the tiny "x"


def test_uniform_cell_widths_replace_the_stale_grid_w_tcw():
    """OOXML: uniform w:tcW beats a stale grid.

    A fixed-mode table whose every cell carries the same finite width and whose
    widths sum to the current grid total is honored as a whole - the columns
    take those widths instead of the equal ``col_fractions`` split.
    """
    t = table(
        (
            (
                cell("a", preferred_width=CellPreferredWidth(px=300, type="abs")),
                cell("b", preferred_width=CellPreferredWidth(px=300, type="abs")),
            ),
            (
                cell("c", preferred_width=CellPreferredWidth(px=300, type="abs")),
                cell("d", preferred_width=CellPreferredWidth(px=300, type="abs")),
            ),
        ),
        (0.5, 0.5),
    )
    # sum 600 == the grid total (0.5+0.5 of a 600px table) so the guard passes.
    placed = must_placed(layout(doc_of(t)), t.id).pb.table
    assert abs(placed.col_widths[0] - placed.col_widths[1]) < 0.01
    # a conflicting width on the second row falls through to the shared grid
    bad = table(
        (
            (
                cell("a", preferred_width=CellPreferredWidth(px=300, type="abs")),
                cell("b", preferred_width=CellPreferredWidth(px=300, type="abs")),
            ),
            (cell("c"), cell("d")),
        ),
        (0.5, 0.5),
    )
    assert effective_fractions(bad) == (0.5, 0.5)


# ---------------------------------------------------------------------------

LONG_TEXT = "word " * 60


def test_re_measures_when_a_cell_paragraph_grows_revision_bump_invalidates():
    """
    "re-measures when a cell paragraph grows (revision bump invalidates)"
    """
    eng = create_layout_engine()
    t = table(((cell("short"),),), (1,))
    h1 = must_placed(eng.layout(doc_of(t)), t.id).pb.table.height
    # Edit the cell paragraph exactly as replaceParagraphAt would: longer runs +
    # bumped paragraph AND table revisions.
    cp = t.rows[0].cells[0].blocks[0]
    assert isinstance(cp, Paragraph)
    t2 = replace(
        t,
        revision=t.revision + 1,
        rows=(
            TableRow(
                cells=(
                    replace(
                        t.rows[0].cells[0],
                        blocks=(
                            replace(
                                cp,
                                revision=cp.revision + 1,
                                runs=(Run(text=LONG_TEXT, style=CHAR),),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    h2 = must_placed(eng.layout(doc_of(t2)), t.id).pb.table.height
    assert h2 > h1  # not stale - the table re-measured taller


def test_produces_identical_geometry_across_re_layouts_of_an_unchanged_table():
    """
    "produces identical geometry across re-layouts of an unchanged table"
    """
    eng = create_layout_engine()
    t = table(((cell("a"), cell("b")),), (0.5, 0.5))
    d = doc_of(para("intro"), t)
    a = must_placed(eng.layout(d), t.id).pb.table
    b = must_placed(eng.layout(d), t.id).pb.table
    assert b.height == a.height
    assert b.col_widths == a.col_widths


def test_invalidates_on_a_column_width_section_width_change():
    """
    "invalidates on a column-width (section width) change"
    """
    eng = create_layout_engine()
    t = table(((cell("a"), cell("b")),), (0.5, 0.5))
    wide = must_placed(eng.layout(doc_of(t)), t.id).pb.table
    narrow = must_placed(eng.layout(doc_of(t, page_width_px=560)), t.id).pb.table
    assert narrow.col_widths[0] < wide.col_widths[0]


def test_prunes_a_removed_table_so_a_re_minted_same_id_table_re_measures():
    """
    "prunes a removed table so a re-minted same-id table re-measures"
    """
    eng = create_layout_engine()
    t = table(((cell(LONG_TEXT),),), (1,))
    p = para("keep")
    tall = must_placed(eng.layout(doc_of(p, t)), t.id).pb.table.height
    eng.layout(doc_of(p))  # t absent this pass → pruned from the table cache
    # Same id at revision 0 but short content; without the prune the cache would
    # serve the stale tall measurement (same id+revision+width).
    reminted = replace(
        t, rows=(TableRow(cells=(replace(t.rows[0].cells[0], blocks=(para("hi"),)),)),)
    )
    short = must_placed(eng.layout(doc_of(p, reminted)), t.id).pb.table.height
    assert short < tall


def test_re_resolves_a_cached_tables_page_field_when_the_table_moves_to_a_new_page_48():
    """
    "re-resolves a cached table's PAGE field when the table moves to a new page"
    """
    eng = create_layout_engine()
    field_defs = {
        "pg": FieldDef(
            kind="builtin",
            id="pg",
            instruction=" PAGE ",
            name="PAGE",
            spec=FieldSpecPage(),
        ),
    }
    # A table whose only cell holds a live PAGE field - the run text is the {page}
    # token, tagged with the builtin PAGE field def the engine resolves per page.
    field_para = Paragraph(
        id=fresh(),
        revision=0,
        runs=(Run(text="{page}", style=replace(CHAR, field_id="pg")),),
        style=PARA,
    )
    t = table(((TableCell(id=fresh(), blocks=(field_para,)),),), (1,))

    def field_text(tree: LayoutTree) -> str:
        cell0 = must_placed(tree, t.id).pb.table.rows[0].cells[0]
        return "".join(
            f.text for b in cell0.blocks for ln in b.lines for f in ln.fragments
        )

    # Pass 1: the table sits on page 1 → field resolves to "1".
    t1 = eng.layout(replace(doc_of(t), fields=field_defs))
    assert must_placed(t1, t.id).page == 0
    assert field_text(t1) == "1"

    # Pass 2: a page break before the SAME (unchanged) table pushes it to page 2.
    # Its revision+width are unchanged → tableCache hit. Clone-on-write keeps the
    # cached {page} token pristine, so the field re-resolves to "2" instead of
    # serving the baked "1" the in-place mutation would leave behind.
    t2 = eng.layout(
        replace(
            doc_of(para("intro"), para("brk", {"page_break_before": True}), t),
            fields=field_defs,
        )
    )
    assert must_placed(t2, t.id).page == 1
    assert field_text(t2) == "2"

    # Pass 3: back to page 1 - the cache must not have been corrupted either way.
    t3 = eng.layout(replace(doc_of(t), fields=field_defs))
    assert field_text(t3) == "1"


# ---------------------------------------------------------------------------


def footer_text_of(tree: LayoutTree, page_index: int) -> str:
    footer = tree.pages[page_index].footer or ()
    return "".join(f.text for b in footer for ln in b.lines for f in ln.fragments)


def tall_body() -> list[Block]:
    """
    spans several pages."""
    return [para(f"body line {i}") for i in range(160)]


def test_substitutes_the_correct_page_number_per_page_cache_keyed_by_pagenum():
    """
    "substitutes the correct page number per page (cache keyed by pageNum)"
    """
    eng = create_layout_engine()
    d = doc_of(*tall_body(), footer=(para("{page}"),))
    t = eng.layout(d)
    assert len(t.pages) > 2
    for i in range(len(t.pages)):
        assert str(i + 1) in footer_text_of(t, i)
    # Re-layout hits the band cache and must still be correct per page.
    t2 = eng.layout(d)
    for i in range(len(t2.pages)):
        assert str(i + 1) in footer_text_of(t2, i)


def test_a_body_edit_reuses_the_unchanged_band_cache_without_corrupting_page_numbers():
    """
    "a body edit reuses the (unchanged) band cache without corrupting page numbers"
    """
    eng = create_layout_engine()
    footer = (para("Page {page}"),)
    body = tall_body()
    t1 = eng.layout(doc_of(*body, footer=footer))
    # Edit a body paragraph (bump revision); the SAME footer array → band cache hit.
    body2 = list(body)
    bp = body2[0]
    assert isinstance(bp, Paragraph)
    body2[0] = replace(bp, revision=bp.revision + 1, runs=(Run(text="edited", style=CHAR),))
    t2 = eng.layout(doc_of(*body2, footer=footer))
    assert footer_text_of(t2, 1) == footer_text_of(t1, 1)  # page 2 footer unchanged + correct
    assert "2" in footer_text_of(t2, 1)


def test_invalidates_when_the_footer_blocks_change_new_array_identity():
    """
    "invalidates when the footer blocks change (new array identity)"
    """
    eng = create_layout_engine()
    body = tall_body()
    a = footer_text_of(eng.layout(doc_of(*body, footer=(para("{page}"),))), 0)
    b = footer_text_of(eng.layout(doc_of(*body, footer=(para("p{page}"),))), 0)
    assert a == "1"
    assert b == "p1"


def test_evict_oldest_drops_the_insertion_prefix_in_one_pass():
    cache = {str(i): i for i in range(10)}
    _evict_oldest(cache, 4)
    assert list(cache) == [str(i) for i in range(4, 10)]
    _evict_oldest(cache, 0)
    assert list(cache) == [str(i) for i in range(4, 10)]
    _evict_oldest(cache, 20)
    assert cache == {}


def test_drop_measurement_caches_releases_huge_layout_line_caches(monkeypatch):
    """The cold measure walk's caches are dead weight during flow/freeze."""
    engine = create_layout_engine()
    engine.layout(doc_of(para("hello cache")))
    assert engine._lines_cache
    assert engine._lines_by_content
    monkeypatch.setattr(engine_module, "_LINES_CACHE_DROP_BLOCKS", 1)
    engine._drop_measurement_caches(2)
    assert engine._lines_cache == {}
    assert engine._lines_by_content == {}


def test_line_cache_cap_holds_on_content_cache_hits():
    """Duplicate paragraphs hit the content cache and must still obey the cap."""
    engine = create_layout_engine()
    engine._lines_cache_limit = 3
    engine._get_lines(para("same content"), 600.0)
    for _ in range(8):
        engine._get_lines(para("same content"), 600.0)
    assert 0 < len(engine._lines_cache) <= 3


def test_huge_progressive_pass_lowers_and_restores_line_cache_limit(monkeypatch):
    engine = create_layout_engine()
    monkeypatch.setattr(engine_module, "_LINES_CACHE_DROP_BLOCKS", 2)
    monkeypatch.setattr(engine_module, "_LINES_CACHE_HUGE_MAX", 2)
    doc = doc_of(*(para(f"line {i}") for i in range(10)))
    stream = engine.layout_progressive(doc, slice_s=1e-9)
    assert next(stream) is None
    assert engine._lines_cache_limit == 2
    stream.close()
    assert engine._lines_cache_limit == engine_module._LINES_CACHE_MAX

def test_dims_revision_matches_the_page_scan_and_tracks_page_size_changes():
    eng = create_layout_engine()
    blocks = tuple(para(f"line {i}") for i in range(60))
    first = eng.layout(doc_of(*blocks))
    # The cached digest is only trusted if it is exactly the scan's value.
    assert first.dims_rev == engine_module._dims_rev(first.pages)

    same = eng.layout(doc_of(*blocks))
    assert same.dims_rev == first.dims_rev == engine_module._dims_rev(same.pages)

    wider = eng.layout(doc_of(*blocks, page_width_px=SECTION.page_width_px + 200))
    assert wider.dims_rev == engine_module._dims_rev(wider.pages)
    assert len(wider.pages) == len(first.pages)
    assert any(
        a.width_px != b.width_px for a, b in zip(first.pages, wider.pages, strict=True)
    )
    assert wider.dims_rev != first.dims_rev

def test_an_adopted_pass_refreezes_only_the_pages_it_reflowed() -> None:
    """A keystroke re-freezes the pages it re-flowed, not the whole tree.

    Adopted pages keep their prior frozen twin and their prior digest term, so
    the freeze loop patches the digest positionally and must call
    ``_freeze_page`` only for pages this pass produced. The invariant that
    makes the patch safe - the digest still equals the straight scan - is
    asserted for a text edit (page count unchanged) and for a grown document
    (page count changed, so every page is re-frozen).
    """
    eng = create_layout_engine()
    blocks = tuple(
        para(f"page {i}", {"page_break_before": i > 0}) for i in range(40)
    )

    def lay_out(doc: Document) -> LayoutTree:
        """Drive the progressive pass the editor uses (adoption needs a budget)."""
        tree: LayoutTree | None = None
        for item in eng.layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    def lay_out_same_section(blocks_: tuple[Block, ...]) -> LayoutTree:
        """Lay out with the SAME ``SectionProps`` object.

        Frozen-twin adoption is gated on ``band_sections_rebuilt``, which a
        value-equal but new ``SectionProps`` sets: ``doc_of`` builds a fresh
        ``replace(SECTION, ...)`` per call and would silently re-freeze all 40
        pages, so the adoption cases hand the same instance through.
        """
        return lay_out(Document(section=SECTION, blocks=blocks_))

    first = lay_out_same_section(blocks)
    art1 = eng._flow_cache.artifacts
    assert art1 is not None

    same = lay_out_same_section(blocks)
    # The pass adopted the prior tree verbatim (the frozen twin is the SAME
    # object), so the digest it reports is the prior pass's value patched by
    # nothing at all.
    art2 = eng._flow_cache.artifacts
    assert art2 is not None
    assert art2.frozen[3] is art1.frozen[3]
    assert same.pages[3] is art2.frozen[3]
    assert same.dims_rev == first.dims_rev == engine_module._dims_rev(same.pages)

    # One edited block: the edited page (and whatever its tail re-flowed) is
    # re-frozen while the rest stays adopted - the patched digest must equal
    # the straight scan of the pages it describes.
    target = blocks[20]
    edited = (
        *blocks[:20],
        replace(target, revision=1, runs=(Run(text="page 20 edited", style=CHAR),)),
        *blocks[21:],
    )
    third = lay_out_same_section(edited)
    art3 = eng._flow_cache.artifacts
    assert art3 is not None
    assert len(third.pages) == len(first.pages)
    assert third.dims_rev == engine_module._dims_rev(third.pages)
    # The prefix before the edited page was not re-flowed at all, so its twin
    # is still shared: proof the loop skipped it instead of re-freezing.
    refrozen = [
        i for i in range(len(third.pages)) if art3.frozen[i] is not art2.frozen[i]
    ]
    assert 0 < len(refrozen) < len(third.pages), refrozen

    # Same page count, every page a different width: no page can be adopted,
    # so every positional term is patched with a non-zero delta.
    wider = lay_out(doc_of(*blocks, page_width_px=SECTION.page_width_px + 120))
    assert len(wider.pages) == len(first.pages)
    assert wider.dims_rev == engine_module._dims_rev(wider.pages)
    assert wider.dims_rev != first.dims_rev

    # A grown document has no positional base: the digest is rebuilt from all
    # pages, and still equals the scan.
    grown = lay_out_same_section(
        (*blocks, para("extra page", {"page_break_before": True}))
    )
    assert len(grown.pages) == len(first.pages) + 1
    assert grown.dims_rev == engine_module._dims_rev(grown.pages)

    # Poisoned prior digest: an otherwise identical pass must report the prior
    # value plus the (zero) deltas it re-froze, i.e. the poisoned number. That
    # proves the digest is taken from the prior artifacts rather than scanned.
    fresh = create_layout_engine()
    safe = Document(section=SECTION, blocks=blocks)

    def lay_out_fresh(doc: Document) -> LayoutTree:
        tree: LayoutTree | None = None
        for item in fresh.layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    poisoned_tree = lay_out_fresh(safe)
    poisoned = fresh._flow_cache.artifacts
    assert poisoned is not None
    object.__setattr__(
        poisoned, "dims_rev", (poisoned.dims_rev + 7) % engine_module._DIMS_MOD
    )
    again = lay_out_fresh(safe)
    assert again.dims_rev == (poisoned_tree.dims_rev + 7) % engine_module._DIMS_MOD
    assert again.dims_rev != engine_module._dims_rev(again.pages)


def test_a_split_adopts_the_shifted_suffix_by_identity() -> None:
    """An Enter split re-measures only the blocks around it.

    The measure walk keeps an index cursor while the prior and current block
    lists stay aligned. A split (or merge) breaks that alignment at one block,
    so the walk switches to an id map built from the drift point on - and every
    block after it must still be the PRIOR ``_Measured`` object, adopted by
    block identity. Re-measuring them would rebuild the line boxes of the whole
    document for one Enter (the 64k fixture is 904k blocks).
    """

    blocks = tuple(para(f"body {i}") for i in range(12))

    def case(at: int) -> None:
        eng = create_layout_engine()

        def lay_out(doc: Document) -> LayoutTree:
            tree: LayoutTree | None = None
            for item in eng.layout_progressive(doc, slice_s=1e-9):
                if item is not None:
                    tree = item
            assert tree is not None
            return tree

        lay_out(Document(section=SECTION, blocks=blocks))
        before = eng._flow_cache.artifacts
        assert before is not None
        assert len(before.measured) == len(blocks)

        head = replace(blocks[at], revision=1, runs=(Run(text="head half", style=CHAR),))
        split = (*blocks[:at], head, para("tail half"), *blocks[at + 1 :])
        lay_out(Document(section=SECTION, blocks=split))
        after = eng._flow_cache.artifacts
        assert after is not None
        assert len(after.measured) == len(split)

        # split[at] is the re-measured head, split[at + 1] the new tail half,
        # and split[at + 2:] is blocks[at + 1:] shifted by one index.
        tail = after.measured[at + 2 :]
        assert len(tail) == len(blocks) - at - 1
        for k, entry in enumerate(tail):
            assert entry is before.measured[at + 1 + k]
            assert entry.block is split[at + 2 + k]

    case(1)
    case(10)


def test_the_adopted_prefix_is_found_by_binary_search() -> None:
    """The identity-equal prefix of a structural pass, without walking it."""

    blocks = [object() for _ in range(6)]
    prior = [SimpleNamespace(block=block) for block in blocks]
    docs = list(range(6))

    assert engine_module._adopted_prefix(blocks, prior, docs) == 6
    assert engine_module._adopted_prefix(blocks, [], []) == 0
    assert engine_module._adopted_prefix(blocks, prior[:4], docs[:4]) == 4

    swapped = [blocks[0], blocks[1], object(), *blocks[3:]]
    assert engine_module._adopted_prefix(swapped, prior, docs) == 2

    # A hidden-layout-skip paragraph leaves the prior array one entry short, so
    # the doc indices stop matching even though every later block is the same
    # object - identity alone must not pair them.
    assert engine_module._adopted_prefix(blocks, prior, [0, 1, 3, 4, 5, 6]) == 2


def test_a_split_adopts_the_unchanged_prefix_without_measuring_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Blocks before an Enter split keep the prior ``_Measured`` objects.

    The measure walk must not iterate them: on the 64k-page fixture that prefix
    is 904k blocks and a Python iteration each was ~1.1s of the Enter key.
    """

    blocks = tuple(para(f"body {i}") for i in range(12))
    calls: list[int] = []
    real = engine_module._adopted_prefix

    def spy(
        blocks_arg: list[Block] | tuple[Block, ...],
        prior: list[Any] | tuple[Any, ...],
        prior_doc: list[int] | tuple[int, ...],
    ) -> int:
        found = real(blocks_arg, prior, prior_doc)  # type: ignore[arg-type]
        calls.append(found)
        return found

    monkeypatch.setattr(engine_module, "_adopted_prefix", spy)
    eng = create_layout_engine()

    def lay_out(doc: Document) -> LayoutTree:
        tree: LayoutTree | None = None
        for item in eng.layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    lay_out(Document(section=SECTION, blocks=blocks))
    assert calls == []  # no prior pass to adopt from
    before = eng._flow_cache.artifacts
    assert before is not None

    at = 9
    head = replace(blocks[at], revision=1, runs=(Run(text="head half", style=CHAR),))
    split = (*blocks[:at], head, para("tail half"), *blocks[at + 1 :])
    lay_out(Document(section=SECTION, blocks=split))
    after = eng._flow_cache.artifacts
    assert after is not None
    assert calls == [at]
    for k in range(at):
        assert after.measured[k] is before.measured[k]
        assert after.measured[k].block is split[k]


def test_candidate_prefix_caps_only_a_length_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A length-mismatched candidate is scored briefly; an exact one fully."""
    monkeypatch.setattr(engine_module, "_CANDIDATE_PREFIX_MAX", 3)
    blocks = [SimpleNamespace(id=f"b{i}", revision=0) for i in range(6)]
    key = [(block.id, block.revision) for block in blocks]

    # Same length: the whole key is compared, so an undo bounce can prove an
    # exact match even beyond the cap and stop the candidate loop.
    assert engine_module._candidate_prefix(key, blocks) == 6
    # Different length: the score stops at the cap (it can only break a tie).
    assert engine_module._candidate_prefix(key[:4], blocks) == 3
    # A same-length divergence still reports its true, short prefix.
    diverged = [*key[:2], ("other", 0), *key[3:]]
    assert engine_module._candidate_prefix(diverged, blocks) == 2


def test_an_end_split_splices_the_numbering_key_and_keeps_its_parts() -> None:
    """An Enter at the end rewrites only the key tail; the relevance stays.

    Every block before the split is the same object at the same doc index, so
    its ``(id, revision)`` entries are identical by identity. Splitting the key
    avoids allocating 905k tuples for one Enter, and because both edited tails
    are plain paragraphs the numbering-relevant subsequence (here: the table)
    is untouched and is reused instead of re-swept.
    """
    blocks = (table(((cell("grid"),),)), *(para(f"body {i}") for i in range(8)))
    eng = create_layout_engine()

    def lay_out_same_section(blocks_: tuple[Block, ...]) -> LayoutTree:
        tree: LayoutTree | None = None
        for item in eng.layout_progressive(
            Document(section=SECTION, blocks=blocks_), slice_s=1e-9
        ):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    lay_out_same_section(blocks)
    # The cold pass does not publish a (id, revision) key; a second pass builds
    # it in full, which is the state an editor is in before the next edit.
    lay_out_same_section(blocks)
    before = eng._flow_cache.artifacts
    assert before is not None
    assert len(before.numbering_key) == len(blocks)
    assert before.numbering_parts  # the table makes the subsequence non-empty

    at = len(blocks) - 1
    head = replace(blocks[at], revision=1, runs=(Run(text="head half", style=CHAR),))
    split = (*blocks[:at], head, para("tail half"))
    lay_out_same_section(split)
    after = eng._flow_cache.artifacts
    assert after is not None
    assert after.numbering_key[:at] == before.numbering_key[:at]
    assert after.numbering_key[at:] == (
        (head.id, head.revision),
        (split[-1].id, split[-1].revision),
    )
    # Both edited tails are plain paragraphs: the prefix's relevance applies
    # verbatim, so the subsequence and the markers are the prior objects.
    assert after.numbering_parts is before.numbering_parts
    assert after.markers == before.markers


def test_a_delete_before_a_list_item_renumbers_the_rest() -> None:
    """The reuse branch must not keep stale markers when a list item goes."""
    a = para("a", {"list": ParaListRef(list_id="numbers", level=0)})
    b = para("b", {"list": ParaListRef(list_id="numbers", level=0)})
    c = para("c", {"list": ParaListRef(list_id="numbers", level=0)})
    lists = {"numbers": default_list_definition("decimal")}
    eng = create_layout_engine()

    def lay_out_same_section(blocks_: tuple[Block, ...]) -> LayoutTree:
        tree: LayoutTree | None = None
        for item in eng.layout_progressive(
            Document(section=SECTION, blocks=blocks_, lists=lists), slice_s=1e-9
        ):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    lay_out_same_section((a, b, c))
    before = eng._flow_cache.artifacts
    assert before is not None
    assert [before.markers[block.id].text for block in (a, b, c)] == [
        "1.",
        "2.",
        "3.",
    ]

    lay_out_same_section((a, c))
    after = eng._flow_cache.artifacts
    assert after is not None
    # c moves from position 3 to position 2: the deleted b must not leave a
    # reused marker behind.
    assert after.markers[a.id].text == "1."
    assert after.markers[c.id].text == "2."
    assert b.id not in after.markers


def test_an_adopted_pass_reuses_the_prior_page_numbers() -> None:
    """Page numbering is reused, not re-walked, when no page moved section.

    A displayed number depends only on the page -> section mapping (a section's
    ``page_number_start`` restarts the count on its first page). A pass that
    keeps the page count AND the exact ``page_sections`` sequence therefore
    cannot change a number, so it republishes the prior array by identity -
    which the poisoned-array case below proves - while a pass that renumbers
    (new ``page_number_start``) or grows the document must walk again.
    """
    eng = create_layout_engine()
    blocks = tuple(
        para(f"page {i}", {"page_break_before": i > 0}) for i in range(6)
    )

    def lay_out(doc: Document) -> LayoutTree:
        tree: LayoutTree | None = None
        for item in eng.layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    def lay_out_same_section(blocks_: tuple[Block, ...]) -> LayoutTree:
        return lay_out(Document(section=SECTION, blocks=blocks_))

    first = lay_out_same_section(blocks)
    art1 = eng._flow_cache.artifacts
    assert art1 is not None
    assert art1.numbers == (1, 2, 3, 4, 5, 6)
    assert tuple(pg.number for pg in first.pages) == art1.numbers

    # An unchanged pass adopts every page, so the numbering is identical: the
    # published array is the SAME tuple object (a re-walk always builds a new
    # one), and the tree keeps the numbers.
    same = lay_out_same_section(blocks)
    art2 = eng._flow_cache.artifacts
    assert art2 is not None
    assert art2.numbers is art1.numbers
    assert tuple(pg.number for pg in same.pages) == (1, 2, 3, 4, 5, 6)

    # Poison the prior array: a pass that re-walked would overwrite it back to
    # 1..6. The tree showing 101..106 proves both the reuse and that the
    # re-flowed pages were stamped from the reused array (not left stale).
    poisoned_eng = create_layout_engine()

    def lay_out_poisoned(doc: Document) -> LayoutTree:
        tree: LayoutTree | None = None
        for item in poisoned_eng.layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                tree = item
        assert tree is not None
        return tree

    poisoned_tree = lay_out_poisoned(Document(section=SECTION, blocks=blocks))
    prior = poisoned_eng._flow_cache.artifacts
    assert prior is not None
    object.__setattr__(prior, "numbers", (101, 102, 103, 104, 105, 106))
    edited = (
        *blocks[:2],
        replace(blocks[2], revision=1, runs=(Run(text="page 2 edited", style=CHAR),)),
        *blocks[3:],
    )
    after = lay_out_poisoned(Document(section=SECTION, blocks=edited))
    assert len(after.pages) == len(poisoned_tree.pages)
    after_art = poisoned_eng._flow_cache.artifacts
    assert after_art is not None
    assert after_art.numbers is prior.numbers
    assert after_art.numbers == (101, 102, 103, 104, 105, 106)
    # Adopted pages keep the number they were rendered with; the pages this
    # pass rebuilt carry the value from the reused array (not a stale one).
    rebuilt = 0
    for i, pg in enumerate(after.pages):
        if pg is not poisoned_tree.pages[i]:
            rebuilt += 1
            assert pg.number == after_art.numbers[i]
    assert rebuilt > 0

    # A section that restarts the numbering rewrites the page -> section map,
    # so the prior array cannot apply: the walk runs again from the new start.
    restarted = Document(
        section=replace(SECTION, page_number_start=5), blocks=blocks
    )
    restarted_tree = lay_out_poisoned(restarted)
    assert tuple(pg.number for pg in restarted_tree.pages) == (5, 6, 7, 8, 9, 10)

    # A grown document adds a page: numbering is recomputed for all of them.
    grown = lay_out(
        Document(
            section=SECTION,
            blocks=blocks + (para("last", {"page_break_before": True}),),
        )
    )
    art3 = eng._flow_cache.artifacts
    assert art3 is not None
    assert len(grown.pages) == 7
    assert art3.numbers == (1, 2, 3, 4, 5, 6, 7)


def test_every_published_partial_carries_the_right_dims_digest() -> None:
    """The spliced partial's digest is folded page by page, publish by publish.

    A start-of-document edit re-flows the whole document, so every publish
    extends the live window and the incremental fold must equal the straight
    scan of the pages that partial carries - not only at the end. The old form
    recomputed the whole window with ``pow(base, i, mod)`` per page per publish
    (quadratic in the window: 1.9M exponentiations on a 298-page probe).
    """
    eng = create_layout_engine()
    blocks = tuple(
        para(f"page {i}", {"page_break_before": i > 0}) for i in range(24)
    )

    def drive(doc: Document) -> int:
        """Publish-by-publish digest check; returns how many carried one."""
        checked = 0
        for _item in eng.layout_progressive(doc, slice_s=1e-9):
            partial = eng.pending_tree
            if partial is not None and partial.dims_rev is not None:
                assert partial.dims_rev == engine_module._dims_rev(partial.pages)
                checked += 1
        return checked

    drive(Document(section=SECTION, blocks=blocks))
    edited = (
        replace(blocks[0], revision=1, runs=(Run(text="page 0 edited", style=CHAR),)),
        *blocks[1:],
    )
    # Block 0 is the first difference, so nothing is adopted and every publish
    # grows a live window from page 0 - the case the fold has to get right.
    assert drive(Document(section=SECTION, blocks=edited)) > 1


def test_a_caller_validated_section_list_skips_the_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hint replaces the O(blocks) section walk with the caller's list.

    ``resolve_sections`` scans every block (435ms of the 904,851-block
    document) inside the pass prologue, i.e. before the first partial publish,
    so the editor hands back the list of the previous pass whenever it can
    prove the boundaries did not move. The pass must then install exactly that
    list - the same objects, the same page geometry - and expose it again.
    """
    doc = Document(section=SECTION, blocks=(para("one"), para("two"), para("three")))
    engine = create_layout_engine()
    first = engine.layout(doc)
    hint = engine.last_sections
    assert hint is not None
    assert [s.props for s in hint] == [doc.section]

    def refuse(_doc: object) -> tuple[()]:
        raise AssertionError("the pass rescanned with a validated hint in hand")

    monkeypatch.setattr(engine_module, "resolve_sections", refuse)

    second = engine.layout(doc, sections=hint)

    assert engine.last_sections is hint
    assert second.pages == first.pages


def test_splits_a_two_line_table_row_across_pages_unless_cant_split() -> None:
    """A row that does not fit is cut at a line boundary, not moved whole.

    OOXML lets table rows break across pages by default; only ``w:cantSplit``
    keeps one together.  The lead paragraphs leave exactly one line of room,
    so the two-line row must leave its first line on page one and continue on
    page two - while the cantSplit copy moves whole.
    """

    probe = para("lead")
    line_h = must_placed(layout(doc_of(probe)), probe.id).pb.lines[0].height
    content_h = SECTION.page_height_px - SECTION.margin_px.top - SECTION.margin_px.bottom
    lead_count = int((content_h - line_h) // line_h)

    def build(cant_split: bool) -> tuple[LayoutTree, TableBlock]:
        row = TableRow(
            cells=(cell(("x" * 50) + " " + ("x" * 50)),),
            props=RowProps(cant_split=True) if cant_split else None,
        )
        table_block = TableBlock(
            id=fresh(),
            revision=0,
            rows=(row,),
            col_fractions=(1.0,),
        )
        lead = tuple(para("lead") for _ in range(lead_count))
        return layout(doc_of(*lead, table_block)), table_block

    split_tree, split_table = build(False)
    fragments = [
        (page.index, block)
        for page in split_tree.pages
        for block in page.blocks
        if block.block_id == split_table.id
    ]
    assert [page for page, _ in fragments] == [0, 1]
    assert [block.table.rows[0].height for _, block in fragments] == [
        line_h,
        line_h,
    ]

    whole_tree, whole_table = build(True)
    whole = must_placed(whole_tree, whole_table.id)
    assert whole.page == 1
    assert whole.pb.table.rows[0].height == 2 * line_h


def test_word_list_marker_raise_applies_to_auto_first_line_only() -> None:
    line = engine_module._RawLine(
        frags=[],
        width=0.0,
        indent=0.0,
        line_max_width=100.0,
        height=18.0,
        ascent=14.0,
        last_of_segment=False,
        metric_ascent=12.0,
        metric_descent=4.0,
    )

    assert engine_module._marker_first_line_raise(line, PARA, 13.5) == pytest.approx(1.5)
    assert engine_module._marker_first_line_raise(
        line, replace(PARA, line_rule="atLeast"), 17.0
    ) == pytest.approx(3.0)
    assert engine_module._marker_first_line_raise(
        line, replace(PARA, line_rule="exact"), 17.0
    ) == 0.0


def test_empty_next_page_section_carrier_adds_no_line_height() -> None:
    carrier = Paragraph(
        id=fresh(),
        revision=0,
        runs=(),
        style=replace(
            PARA,
            section_break=SectionBreak(type="nextPage", props=SectionPatch()),
        ),
    )
    height, ascent = engine_module._empty_line_metrics(carrier)
    assert height == 0
    assert ascent == 0

    before = para("before")
    after = para("after")
    tree = layout(doc_of(before, carrier, after))
    page_ids = [{block.block_id for block in page.blocks} for page in tree.pages]
    assert before.id in page_ids[0]
    assert carrier.id in page_ids[0]
    assert after.id in page_ids[1]


def test_empty_mark_font_does_not_enlarge_word_auto_line_box() -> None:
    empty = Paragraph(
        id=fresh(),
        revision=0,
        runs=(
            Run(
                text="",
                style=replace(
                    CHAR,
                    font_family="Times New Roman, serif",
                    font_size_px=24.0,
                ),
            ),
        ),
        style=replace(PARA, line_height=1.5),
    )
    # The mark's 18pt size is ignored; OOXML lays this empty 1.5-spaced line out
    # using the mark face at the 12pt default paragraph text size.
    height, _ = engine_module._empty_line_metrics(empty)
    assert height == pytest.approx(27.6)


def test_empty_single_spaced_paragraph_uses_word_twelve_point_line_box() -> None:
    empty = Paragraph(
        id=fresh(),
        revision=0,
        runs=(
            Run(
                text="",
                style=replace(
                    CHAR,
                    font_family="Cambria, serif",
                    font_size_px=24.0,
                ),
            ),
        ),
        style=replace(PARA, line_height=1.0),
    )
    height, _ = engine_module._empty_line_metrics(empty)
    assert height == pytest.approx(16.0)


def test_in_flow_image_has_no_extra_gap_after_empty_paragraph() -> None:
    empty = para(
        "",
        {"line_height": 1.5},
        {"font_family": "Times New Roman, serif"},
    )
    picture = replace(image(120.0, 80.0), align="left", wrap="block")
    tree = layout(doc_of(empty, picture))

    empty_placed = must_placed(tree, empty.id).pb
    picture_placed = must_placed(tree, picture.id).pb
    empty_line_end = empty_placed.y + sum(line.height for line in empty_placed.lines)

    assert picture_placed.y == pytest.approx(empty_line_end)


def test_word_flow_places_a_block_image_without_an_extra_atomic_gap() -> None:
    before = para("paragraph before the image")
    picture = replace(image(120.0, 80.0), wrap="block")
    after = para("paragraph after the image")
    tree = layout(doc_of(before, picture, after))

    before_placed = must_placed(tree, before.id).pb
    picture_placed = must_placed(tree, picture.id).pb
    after_placed = must_placed(tree, after.id).pb
    before_end = before_placed.y + sum(line.height for line in before_placed.lines)

    # OOXML gives the image its own zero-spacing paragraph; it does not add
    # the layout engine's generic atomic-block gap on either side.
    assert picture_placed.y == pytest.approx(before_end + before.style.space_after_px)
    assert after_placed.y == pytest.approx(
        picture_placed.y + picture.height_px + after.style.space_before_px
    )


def test_square_wrapping_image_retains_the_leading_atomic_gap() -> None:
    before = para("paragraph before the floating image")
    picture = replace(image(120.0, 80.0), align="left", wrap="square")
    tree = layout(doc_of(before, picture))

    before_placed = must_placed(tree, before.id).pb
    picture_placed = must_placed(tree, picture.id).pb
    before_end = before_placed.y + sum(line.height for line in before_placed.lines)

    assert picture_placed.y == pytest.approx(before_end + 12.0)


def test_legacy_untyped_image_keeps_atomic_gaps() -> None:
    before = para("paragraph before an image with unspecified wrapping")
    picture = image(120.0, 80.0)
    after = para("paragraph after the image")
    tree = layout(doc_of(before, picture, after))

    before_placed = must_placed(tree, before.id).pb
    picture_placed = must_placed(tree, picture.id).pb
    after_placed = must_placed(tree, after.id).pb
    before_end = before_placed.y + sum(line.height for line in before_placed.lines)

    assert picture_placed.y == pytest.approx(before_end + 12.0)
    assert after_placed.y == pytest.approx(
        picture_placed.y + picture.height_px + 12.0
    )


def test_empty_tiny_spacer_paragraph_keeps_small_line_box_height() -> None:
    """An empty single-spaced paragraph with a tiny explicit spacer mark size
    (e.g. 2pt after a full-page table) keeps its small height rather than
    inflating to 12pt (16px)."""
    spacer = Paragraph(
        id=fresh(),
        revision=0,
        runs=(
            Run(
                text="",
                style=replace(CHAR, font_family="Segoe UI Light, serif", font_size_px=2.67),
            ),
        ),
        style=replace(PARA, line_height=1.0),
    )
    height, _ = engine_module._empty_line_metrics(spacer)
    assert height == pytest.approx(2.67)
