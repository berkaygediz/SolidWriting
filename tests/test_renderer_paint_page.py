# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.renderer.paint_page`` - the 19-step paint order."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import Rect
from solidwriting.layout.layout_tree import (
    LayoutTree,
    LineNumberLabel,
    Page,
    ParaDecor,
    PlacedBlock,
    PlacedTable,
    PlacedTableCell,
    PlacedTableRow,
)
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE
from solidwriting.model.document import PageBorderEdge, PageBorders
from solidwriting.model.persist_serialize import deserialize_document, from_json
from solidwriting.ui.decorations import ResolvedBadge, ResolvedDecoBox, ResolvedDecorations
from solidwriting.ui.record_ctx import RecordingPaintSurface
from solidwriting.ui.renderer import (
    AdornLayer,
    ColumnGuide,
    PaintInputs,
    ReviewDecoBox,
    ReviewDecorations,
    ReviewPin,
    RowGuide,
    TableMoveGhost,
    TableMoveHandle,
    paint_page,
)
from solidwriting.ui.theme import DEFAULT_THEME

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "layout"
#: Fixtures the full 19-step order runs on (prose, table, shape+image).
ORDER_FIXTURES = ["01_plain_wrapping", "07_table_spans", "11_shape_image"]

# --- synthetic marker colours (unique strings no fixture can produce) -------
BORDER_COLOR = "#123456"  # step 3: our page-border edge
CELL_FILL = "#11aa22"  # step 4: our synthetic cell shading
PARA_FILL = "#aa2211"  # step 5: our synthetic paragraph shading
COMMENT_COLOR = "#ff00ff"  # step 8: comment band
HIGHLIGHT_COLOR = "#00ffff"  # step 8': custom decoration highlight
UNDERLINE_COLOR = "#010203"  # step 16: custom decoration underline
INSERT_COLOR = "#00ff00"  # step 15: insertion underline
LINENO_COLOR = "#7f00ff"  # step 13: line-number label colour
LINENO_TEXT = "7|"  # step 13: line-number text (can't collide with body text)

OpPredicate = Callable[[list], bool]


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """Pin the measure seam to the deterministic shim for every test here.

    Other suites install their own MeasureContext through the module-global
    ``set_measure_context``; paint font strings and the adornment-label width
    depend on it, so this fixture installs the default (and restores whatever
    was there) instead of relying on test ordering.
    """
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# --- helpers ----------------------------------------------------------------


def load_tree(fixture: str) -> LayoutTree:
    """Load tree."""
    snap = from_json(json.loads((FIXTURE_DIR / f"{fixture}.json").read_text(encoding="utf-8")))
    doc = deserialize_document(snap)
    return create_layout_engine().layout(doc)


def sets(prop: str, value: object) -> OpPredicate:
    """An op predicate matching one recorded property write."""
    return lambda op: op[0] == "set" and op[1] == prop and op[2] == value


def calls(method: str) -> OpPredicate:
    """An op predicate matching one recorded method call."""
    return lambda op: op[0] == "call" and op[1] == method


def find(ops: list[list], pred: OpPredicate, lo: int) -> int:
    """Index of the first op >= ``lo`` matching ``pred``; -1 when absent."""
    for i in range(lo, len(ops)):
        if pred(ops[i]):
            return i
    return -1


def block_has_text(b: PlacedBlock) -> bool:
    """Whether painting this block eventually emits a fill_text (recursively)."""
    if b.table is not None:
        return any(
            block_has_text(cb)
            for row in b.table.rows
            for cell in row.cells
            for cb in cell.blocks
        )
    if b.shape is not None and b.shape.text is not None:
        return any(block_has_text(pb) for pb in b.shape.text.blocks)
    return any(f.text for line in b.lines for f in line.fragments)


def synthetic_table(page: Page) -> PlacedBlock:
    """A one-cell table with cell shading + paragraph shading (steps 4 and 5).

    The real fixtures carry no w:shd, and only the table fixtures have cells -
    appending this block makes both fill passes observable on EVERY fixture
    page without touching the fixture's own content.
    """
    x = page.margin_px.left
    y = page.content_bottom_px - 60.0
    cell = PlacedTableCell(
        x=x,
        y=y,
        width=120.0,
        height=48.0,
        origin_row=0,
        origin_col=0,
        blocks=(),
        shading=CELL_FILL,
    )
    table = PlacedTable(
        x=x,
        y=y,
        width=120.0,
        height=48.0,
        rows=(PlacedTableRow(y=y, height=48.0, cells=(cell,)),),
        col_widths=(120.0,),
    )
    return PlacedBlock(
        block_id="test-synth-table",
        x=x,
        y=y,
        first_line_index=0,
        lines=(),
        table=table,
        para_decor=ParaDecor(width=120.0, height=48.0, shading=PARA_FILL),
    )


def full_page(page: Page) -> Page:
    """A fixture page + the chrome every one of the 19 passes needs.

    Synthetic additions (documented, colour-tagged): a shaded table block
    (steps 4-5), w:pgBorders (3), a column separator (11), a footnote rule
    (12), a line-number label (13) and a header band reusing the page's own
    text-bearing block (step 1a, behind the floor overlays - OOXML z-order).
    Everything else (steps 2, 6-10, 15-19) comes from :func:`full_inputs`.
    """
    header = next((b for b in page.blocks if block_has_text(b)), None)
    assert header is not None, "fixture page has no text-bearing block"
    lineno = LineNumberLabel(
        x=page.margin_px.left - 20.0,
        baseline=page.content_top_px + 20.0,
        text=LINENO_TEXT,
        style=replace(DEFAULT_CHAR_STYLE, color=LINENO_COLOR),
    )
    return replace(
        page,
        blocks=(*page.blocks, synthetic_table(page)),
        page_borders=PageBorders(
            top=PageBorderEdge(style="single", width_px=1.0, color=BORDER_COLOR)
        ),
        column_separators_x=(page.margin_px.left + 300.0,),
        footnote_rule_y=page.content_bottom_px - 40.0,
        line_numbers=(lineno,),
        header=(header,),
    )


def full_inputs(page_index: int) -> PaintInputs:
    """Paint inputs that turn on every overlay pass (steps 2, 6-9, 15-19, plus
    the table move handle parked on the corner)."""
    return PaintInputs(
        scale=1.0,
        show_grid=True,
        grid_spacing_px=24.0,
        show_formatting_marks=True,
        search_rects=(Rect(page_index=page_index, x=30.0, y=40.0, width=120.0, height=18.0),),
        selection_rects=(Rect(page_index=page_index, x=200.0, y=60.0, width=90.0, height=18.0),),
        review=ReviewDecorations(
            comments=(
                ReviewDecoBox(
                    page_index=page_index,
                    x=30.0,
                    y=100.0,
                    width=120.0,
                    height=18.0,
                    color=COMMENT_COLOR,
                ),
            ),
            inserts=(
                ReviewDecoBox(
                    page_index=page_index,
                    x=30.0,
                    y=124.0,
                    width=120.0,
                    height=18.0,
                    color=INSERT_COLOR,
                ),
            ),
            pins=(
                ReviewPin(
                    page_index=page_index,
                    x=700.0,
                    y=100.0,
                    color="#ff8800",
                    thread_id="t1",
                    resolved=False,
                ),
            ),
        ),
        decorations=ResolvedDecorations(
            highlights=(
                ResolvedDecoBox(
                    page_index=page_index,
                    x=30.0,
                    y=148.0,
                    width=120.0,
                    height=18.0,
                    color=HIGHLIGHT_COLOR,
                    spec_index=0,
                    interactive=False,
                ),
            ),
            underlines=(
                ResolvedDecoBox(
                    page_index=page_index,
                    x=30.0,
                    y=172.0,
                    width=120.0,
                    height=18.0,
                    color=UNDERLINE_COLOR,
                    spec_index=1,
                    interactive=False,
                ),
            ),
            badges=(
                ResolvedBadge(
                    page_index=page_index,
                    x=700.0,
                    y=200.0,
                    color="#070809",
                    spec_index=2,
                    interactive=False,
                ),
            ),
        ),
        sdt_adorn=(
            AdornLayer(
                rects=(Rect(page_index=page_index, x=30.0, y=220.0, width=200.0, height=40.0),),
                label="Group",
            ),
        ),
        field_adorn=AdornLayer(
            rects=(Rect(page_index=page_index, x=30.0, y=280.0, width=150.0, height=20.0),),
            label="Field1",
        ),
        inspector_adorn=AdornLayer(
            rects=(Rect(page_index=page_index, x=30.0, y=320.0, width=160.0, height=20.0),),
            label="Hover",
        ),
        debug_overlays=frozenset({"pageInfo"}),
        band_edit_mode="header",
        col_guide=ColumnGuide(page_index=page_index, x=408.0, y=96.0, height=800.0),
        row_guide=RowGuide(page_index=page_index, y=500.0, x=96.0, width=624.0),
        table_move_handle=TableMoveHandle(
            page_index=page_index, x=96.0, y=96.0, width=12.0, height=12.0
        ),
    )


# ---------------------------------------------------------------------------
# the 19-step paint order ( §4.2)


@pytest.mark.parametrize("fixture", ORDER_FIXTURES)
def test_paint_page_paints_the_19_steps_in_order(fixture: str) -> None:
    """every page: prologue -> 19 passes, each marker found after the previous."""
    tree = load_tree(fixture)
    assert tree.pages, "fixture laid out no pages"
    for page in tree.pages:
        pg = full_page(page)
        inputs = full_inputs(pg.index)
        ctx = RecordingPaintSurface()
        paint_page(ctx, pg, inputs)
        ops = ctx.ops
        where = f"{fixture} page {pg.index}"

        # prologue + step 1: page floor.
        assert ops[0] == ["call", "set_transform", 1, 0, 0, 1, 0, 0], where
        assert ops[1] == ["set", "fill_style", pg.page_color_hex or "#fff"], where
        assert ops[2] == ["call", "fill_rect", 0, 0, pg.width_px, pg.height_px], where

        theme = DEFAULT_THEME
        # Each entry: (plan step, op predicate). Searching from the previous
        # match + 1 proves presence AND strict order in one pass.
        steps: list[tuple[str, OpPredicate]] = [
            (
                "1a header band",
                lambda op: op[0] == "call"
                and op[1] == "fill_text"
                and op[2] != LINENO_TEXT,
            ),
            ("2 drawing grid", sets("stroke_style", theme.grid_mesh)),
            ("3 page borders", sets("stroke_style", BORDER_COLOR)),
            ("4 cell fills", sets("fill_style", CELL_FILL)),
            ("5 para fills", sets("fill_style", PARA_FILL)),
            ("6 search highlights", sets("fill_style", theme.search_highlight)),
            ("7 selection band", sets("composite_mode", "difference")),
            ("8 comment bands", sets("fill_style", COMMENT_COLOR)),
            ("8' deco highlights", sets("fill_style", HIGHLIGHT_COLOR)),
            ("9a sdt frame", sets("stroke_style", "rgb(168,168,168)")),
            ("9b field shade", sets("fill_style", "rgba(200,200,200,0.25)")),
            ("9c inspector", sets("fill_style", "rgba(56,121,217,0.18)")),
            ("10 blocks", sets("text_baseline", "alphabetic")),
            ("11 column separators", sets("stroke_style", theme.column_separator)),
            ("12 footnote rule", sets("stroke_style", theme.footnote_rule)),
            ("13 line numbers", sets("fill_style", LINENO_COLOR)),
            ("15 review overlays", sets("fill_style", INSERT_COLOR)),
            ("16 decorations", sets("fill_style", UNDERLINE_COLOR)),
            ("17 band-edit dim", sets("fill_style", "rgba(255,255,255,0.55)")),
            ("18 column guide", sets("fill_style", theme.accent)),
            ("19 debug overlays", sets("fill_style", "rgba(40,42,46,0.85)")),
        ]
        lo = 3
        positions: list[tuple[str, int]] = [("1 page floor", 0)]
        for name, pred in steps:
            idx = find(ops, pred, lo)
            assert idx >= 0, f"{where}: step {name} never painted"
            positions.append((name, idx))
            lo = idx + 1

        # Strictly increasing (find() starts at the previous index + 1, so this
        # fails with the exact step names if any pass runs out of order).
        for (prev_name, prev_i), (name, i) in zip(positions, positions[1:], strict=False):
            assert i > prev_i, f"{where}: step {name} (op {i}) not after {prev_name} (op {prev_i})"

        # The overlay opens with save() and closes last.
        assert ops[-1] == ["call", "restore"], where


def test_the_table_move_handle_paints_a_box_and_arrow_on_its_own_page() -> None:
    """The corner icon is an opaque box + a four-way arrow, and
    it paints only where a handle is actually parked."""
    page = load_tree("01_plain_wrapping").pages[0]
    ground = ["call", "fill_rect", 120.0, 140.0, 12.0, 12.0]
    ctx = RecordingPaintSurface()
    paint_page(
        ctx,
        page,
        PaintInputs(
            table_move_handle=TableMoveHandle(
                page_index=page.index, x=120.0, y=140.0, width=12.0, height=12.0
            )
        ),
    )
    ops = ctx.ops
    box = ops.index(ground)  # the opaque ground the corner cell reads through
    assert ["call", "stroke_rect", 121.0, 141.0, 10.0, 10.0] in ops  # a crisp frame
    assert find(ops, calls("stroke"), box) > box  # ...and the arrow inside it
    # A handle parked on ANOTHER page never bleeds onto this one.
    elsewhere = RecordingPaintSurface()
    paint_page(
        elsewhere,
        page,
        PaintInputs(
            table_move_handle=TableMoveHandle(
                page_index=page.index + 1, x=120.0, y=140.0, width=12.0, height=12.0
            )
        ),
    )
    assert ground not in elsewhere.ops
    # Default inputs park no handle at all.
    bare = RecordingPaintSurface()
    paint_page(bare, page, PaintInputs())
    assert ground not in bare.ops


def test_the_move_handles_ghost_paints_the_previewed_table_under_the_icon() -> None:
    """The dragged table's ghost - tinted accent body,
    thin frame and the interior grid - painted BEFORE the icon so the corner
    cell stays readable on top of its own preview."""
    page = load_tree("01_plain_wrapping").pages[0]
    ghost = TableMoveGhost(
        x=120.0,
        y=140.0,
        width=240.0,
        height=90.0,
        col_lines=(200.0,),
        row_lines=(170.0, 200.0),
    )
    ctx = RecordingPaintSurface()
    paint_page(
        ctx,
        page,
        PaintInputs(
            table_move_handle=TableMoveHandle(
                page_index=page.index,
                x=120.0,
                y=140.0,
                width=14.0,
                height=14.0,
                ghost=ghost,
            )
        ),
    )
    ops = ctx.ops
    accent = DEFAULT_THEME.accent
    tint = ["set", "global_alpha", 0.12]
    body = ["call", "fill_rect", 120.0, 140.0, 240.0, 90.0]
    i_tint = ops.index(tint)
    i_body = ops.index(body, i_tint)
    assert ops[i_tint - 1] == ["set", "fill_style", accent]  # the tinted body
    frame = ["call", "stroke_rect", 120.5, 140.5, 239.0, 89.0]
    i_frame = ops.index(frame, i_body)
    assert ops[i_frame - 1] == ["set", "line_width", 1]  # a thin crisp frame
    # The interior grid: one column line, two row bottoms, one path at 0.6.
    i_grid = ops.index(["set", "global_alpha", 0.6], i_frame)
    i_path = ops.index(["call", "begin_path"], i_grid)
    assert ops[i_path + 1] == ["call", "move_to", 200.0, 140.0]
    assert ops[i_path + 2] == ["call", "line_to", 200.0, 230.0]
    assert ops[i_path + 3] == ["call", "move_to", 120.0, 170.0]
    assert ops[i_path + 4] == ["call", "line_to", 360.0, 170.0]
    assert ops[i_path + 5] == ["call", "move_to", 120.0, 200.0]
    assert ops[i_path + 6] == ["call", "line_to", 360.0, 200.0]
    i_stroke = ops.index(["call", "stroke"], i_path)
    # Alpha is handed back and the ICON paints after the ghost, on top of it.
    assert ops.index(["set", "global_alpha", 1], i_stroke) > i_stroke
    i_ground = ops.index(["call", "fill_rect", 120.0, 140.0, 14.0, 14.0], i_stroke)
    assert i_ground > i_stroke
    # A ghost on ANOTHER page (or none at all) never bleeds onto this one.
    elsewhere = RecordingPaintSurface()
    paint_page(
        elsewhere,
        page,
        PaintInputs(
            table_move_handle=TableMoveHandle(
                page_index=page.index + 1,
                x=120.0,
                y=140.0,
                width=14.0,
                height=14.0,
                ghost=ghost,
            )
        ),
    )
    assert body not in elsewhere.ops
    bare = RecordingPaintSurface()
    paint_page(
        bare,
        page,
        PaintInputs(
            table_move_handle=TableMoveHandle(
                page_index=page.index, x=120.0, y=140.0, width=14.0, height=14.0
            )
        ),
    )
    assert tint not in bare.ops and frame not in bare.ops


def test_paint_page_bare_stream_only_paints_the_floor_and_blocks() -> None:
    """default inputs: overlay LOOPS stay empty; only floor + blocks draw."""
    page = load_tree("01_plain_wrapping").pages[0]
    ctx = RecordingPaintSurface()
    paint_page(ctx, page, PaintInputs())
    ops = ctx.ops
    assert ops[0] == ["call", "set_transform", 1, 0, 0, 1, 0, 0]
    assert ops[1] == ["set", "fill_style", page.page_color_hex or "#fff"]
    assert ops[2] == ["call", "fill_rect", 0, 0, page.width_px, page.height_px]
    # Overlay-only markers must be absent... (steps 6-7 always emit their
    # save/prologue even with zero rects - the LOOPS stay empty)
    assert find(ops, sets("stroke_style", DEFAULT_THEME.grid_mesh), 0) == -1  # step 2 off
    assert find(ops, sets("fill_style", COMMENT_COLOR), 0) == -1  # step 8 loop empty
    assert find(ops, sets("stroke_style", "rgb(168,168,168)"), 0) == -1  # step 9a off
    assert find(ops, sets("fill_style", INSERT_COLOR), 0) == -1  # step 15 loop empty
    assert find(ops, sets("fill_style", "rgba(40,42,46,0.85)"), 0) == -1  # step 19 off
    # ...while the block pass (step 10) still paints the document's text.
    assert find(ops, calls("fill_text"), 3) >= 0


def test_image_paints_the_placeholder_when_no_resolver_returns_a_bitmap() -> None:
    """Image paints the placeholder when no resolver returns a bitmap."""
    tree = load_tree("11_shape_image")
    page = tree.pages[0]
    block = next(b for b in page.blocks if b.image is not None)
    image = block.image
    assert image is not None
    ctx = RecordingPaintSurface()
    paint_page(ctx, page, PaintInputs())  # default image_resolver = None
    ops = ctx.ops
    idx = find(ops, sets("fill_style", DEFAULT_THEME.image_placeholder), 0)
    assert idx >= 0, "image placeholder fill never painted"
    assert ops[idx + 1] == [
        "call",
        "fill_rect",
        block.x,
        block.y,
        image.width,
        image.height,
    ]
    assert find(ops, calls("draw_image"), 0) == -1


def test_paint_page_is_deterministic_across_runs() -> None:
    page = load_tree("11_shape_image").pages[0]
    inputs = PaintInputs(scale=1.0)
    first = RecordingPaintSurface()
    paint_page(first, page, inputs)
    second = RecordingPaintSurface()
    paint_page(second, page, inputs)
    assert first.ops == second.ops
    assert first.ops, "empty op stream is not a paint"
