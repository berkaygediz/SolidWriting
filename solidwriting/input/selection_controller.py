# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Caret, selection and pointer movement over the laid-out document."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, Protocol

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import find_table_by_id
from solidwriting.editor.state import CellCoord, CellSelection
from solidwriting.input.clipboard import (
    UnsupportedClipboardContent,
    clipboard_payload_for,
    table_rect_to_clipboard,
)
from solidwriting.input.keymap import KeyEventLike, key_matches
from solidwriting.layout.alignment_guides import lock_axis_delta
from solidwriting.layout.geometry import (
    TABLE_MOVE_HANDLE_PX,
    BandScope,
    ColumnBoundaryHit,
    GeoScope,
    Rect,
    RowBoundaryHit,
    ShapeScope,
    TableCornerHit,
    TableMoveHandleHit,
    caret_rect,
    compare_positions,
    document_edges,
    hit_test,
    hit_test_cell,
    hit_test_column_boundary,
    hit_test_row_boundary,
    hit_test_selectable_object,
    hit_test_table_corner,
    hit_test_table_move_handle,
    inline_equation_at,
    line_edges,
    link_at,
    object_rect,
    position_in_table_column,
    position_on_adjacent_line,
    shape_text_at,
    table_move_affordance,
    visual_caret_step,
)
from solidwriting.layout.layout_tree import LayoutTree, Page
from solidwriting.model.document import BandContainer, Document, ImageAnchor, Paragraph
from solidwriting.model.guides import (
    ColumnGuide,
    RowGuide,
    TableMoveGhost,
    TableMoveHandle,
)
from solidwriting.model.ops import locate_shape
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.table_grid import GridRect
from solidwriting.model.text import (
    BandName,
    band_paragraph_ids,
    block_by_id,
    block_index_of,
    is_hidden_paragraph,
    navigable_band_paragraphs,
    navigable_paragraphs,
    next_grapheme,
    next_word_end,
    paragraph_at_ordinal,
    paragraph_count,
    paragraphs_of,
    prev_grapheme,
    prev_word_start,
    shape_text_paragraph_ids,
    words,
)

__all__ = [
    "CaretXY",
    "ClipboardEventLike",
    "CornerGeometry",
    "MouseEventLike",
    "PagePoint",
    "PointerEventLike",
    "SelectionContainer",
    "SelectionController",
    "SelectionControllerDeps",
    "TableCornerHit",
    "ViewportRect",
    "advance_visible_stop",
    "clamp_corner_grid_width",
    "clamp_outer_grid_width",
    "corner_drag_geometry",
    "create_selection_controller",
    "hit_test_table_corner",
    "table_move_affordance",
]


@dataclass(frozen=True, slots=True)
class CaretXY:
    """A painted caret point - the page it lands on and its position there.

    """

    page: int
    x: float
    y: float


def advance_visible_stop(
    text: str,
    offset: int,
    dir: Literal[-1, 1],
    by_word: bool,
    caret_xy: Callable[[int], CaretXY | None],
) -> int | None:
    from_ = caret_xy(offset)

    def collapsed(off: int) -> bool:
        r = caret_xy(off)
        return (
            from_ is not None
            and r is not None
            and from_.page == r.page
            and abs(from_.x - r.x) < 0.5
            and abs(from_.y - r.y) < 0.5
        )

    o = offset
    if dir == -1:
        while o > 0:
            o = prev_word_start(text, o) if by_word else prev_grapheme(text, o)
            if not collapsed(o):
                return o
        return None
    while o < u16_len(text):
        o = next_word_end(text, o) if by_word else next_grapheme(text, o)
        if not collapsed(o):
            return o
    return None


# ---------------------------------------------------------------------------

_ARROW_DELTA: dict[str, tuple[int, int]] = {
    "ArrowLeft": (-1, 0),
    "ArrowRight": (1, 0),
    "ArrowUp": (0, -1),
    "ArrowDown": (0, 1),
}


# ---------------------------------------------------------------------------
# Event records the controller reads.


@dataclass(slots=True)
class MouseEventLike:
    """
    A mouse event the controller reads.

    Mutable so ``prevent_default()`` can record the call. ``detail`` is the
    click counter supplied by the wiring; ``target_classes`` holds the widget
    classes the click landed on.
    """

    client_x: float
    client_y: float
    button: int = 0
    detail: int = 1
    shift_key: bool = False
    ctrl_key: bool = False
    meta_key: bool = False
    alt_key: bool = False
    target_classes: tuple[str, ...] = ()
    prevented_default: bool = False

    def prevent_default(self) -> None:
        self.prevented_default = True


@dataclass(slots=True)
class PointerEventLike:
    """
    A pointer event the controller reads.

    ``pointer_type`` is one of ``onTouchDown``, ``onTouchUp`` or
    ``onTouchCancel``."""

    pointer_type: str
    client_x: float
    client_y: float


@dataclass(slots=True)
class ClipboardEventLike:
    """
    A clipboard event the controller reads.

    ``clipboard_data`` holds the flavours being copied; ``None`` makes writes
    a silent no-op."""

    clipboard_data: dict[str, str] | None = None
    prevented_default: bool = False

    def prevent_default(self) -> None:
        self.prevented_default = True

    def set_data(self, flavor: str, value: str) -> None:
        if self.clipboard_data is not None:
            self.clipboard_data[flavor] = value


@dataclass(frozen=True, slots=True, kw_only=True)
class PagePoint:
    """A client point mapped onto page-local coordinates.

    The Qt adapter in ``solidwriting.ui.paint_layer`` produces the same four
    fields, so the wiring maps one to one."""

    page_index: int
    x: float
    y: float
    #: False when the point fell OUTSIDE the page rect and x/y were clamped to
    #: the nearest edge (object selection must not "hit").
    inside: bool


@dataclass(frozen=True, slots=True)
class ViewportRect:

    top: float
    bottom: float


class SelectionContainer(Protocol):

    def viewport_rect(self) -> ViewportRect:
        ...

    def scroll_by(self, dy: float) -> None:
        ...

    def set_cursor(self, cursor: str) -> None:
        ...

    def get_title(self) -> str:
        ...

    def set_title(self, title: str) -> None:
        ...

    def is_painter_armed(self) -> bool:
        ...


@dataclass(frozen=True, slots=True)
class SelectionControllerDeps:
    """Everything the controller needs from its host.

    The ``SelectionContainer`` protocol plus ``open_url``,
    ``schedule_frame`` and ``cancel_frame``."""

    container: SelectionContainer
    get_tree: Callable[[], LayoutTree]
    get_doc: Callable[[], Document]
    get_selection: Callable[[], DocSelection | None]
    set_selection: Callable[[DocSelection | None], None]
    get_cell_selection: Callable[[], CellSelection | None]
    set_cell_selection: Callable[[CellSelection | None], None]
    client_to_page: Callable[[float, float], PagePoint | None]
    get_grid_spacing: Callable[[], float]
    is_snap_to_grid: Callable[[], bool]
    focus_proxy: Callable[[], None]
    on_delete_selection: Callable[[], None]
    get_story: Callable[[], BandScope | None]
    set_story: Callable[[BandScope | None], None]
    # Seed the band a double-click landed in when the section has none yet
    #. Takes the band plus its page so the host can decide
    # which section slot to write; runs BEFORE set_story so the caret the
    # controller places next has a block to land in.
    ensure_band: Callable[[BandName, int], None]
    decoration_at: Callable[[float, float], int | None]
    on_decoration_click: Callable[[float, float], bool]
    select_object: Callable[[str | None], None]
    toggle_object_selection: Callable[[str], None]
    has_selected_object: Callable[[], bool]
    cycle_object_focus: Callable[[bool], bool]
    nudge_selected_object: Callable[[float, float], bool]
    delete_selected_object: Callable[[], None]
    start_column_drag: Callable[[ColumnBoundaryHit, MouseEventLike], None]
    set_column_guide: Callable[[ColumnGuide | None], None]
    start_row_drag: Callable[[RowBoundaryHit, MouseEventLike], None]
    set_row_guide: Callable[[RowGuide | None], None]
    apply_object_move: Callable[[str, float, float, bool], None]
    lift_inline_object: Callable[[str, float, float], None]
    on_tab: Callable[[bool], bool]
    jump_to_block: Callable[[str], None]
    on_anchor_jump: Callable[[str, str | None], None]
    on_sdt_press: Callable[[DocPosition], bool]
    # ---- shape text box editing ----------------------------
    get_active_shape_text: Callable[[], str | None]
    get_shape_scope: Callable[[], ShapeScope | None]
    get_shape_text_paragraphs: Callable[[str], tuple[Paragraph, ...]]
    shape_text_rect: Callable[[str], Rect | None]
    shape_has_text: Callable[[str], bool]
    enter_shape_text: Callable[[str, DocPosition], bool | None]
    exit_shape_text: Callable[[bool], None]
    enter_selected_shape_text: Callable[[], bool]
    start_shape_text: Callable[[str], bool]
    # host-provided globals
    open_url: Callable[[str], None]
    schedule_frame: Callable[[Callable[[], None]], object]
    cancel_frame: Callable[[object], None]
    # Table grip resize (drag commit): fired on release after the live guide
    # showed the drop position, with the FINAL pointer page coordinate. The
    # host applies the model op (undoable transaction); ``None`` keeps a
    # headless host inert (fixture default - the preview lives entirely here).
    # DEFAULTS: a dataclass field with a default may not precede plain ones.
    end_column_drag: Callable[[ColumnBoundaryHit, float], None] | None = None
    end_row_drag: Callable[[RowBoundaryHit, float], None] | None = None
    # Content floor per column (longest word + cell padding), same values the
    # commit clamps with - the preview guide must not promise a width the
    # drop would then cut back. ``None`` = bare grip floor (headless fixture).
    table_col_mins: Callable[[str], tuple[float, ...]] | None = None
    # Table move handle (OOXML's top-left corner icon): paints the live
    # handle while the pointer rests on the corner and while it is dragged
    # (``None`` clears it - the host resets the cursor with it), then fires on
    # release with the table, the page it was dropped on and the pointer's
    # final y THERE (page-local - the drop slot is resolved from it).
    # ``None`` keeps a headless host inert (fixture default - the preview
    # lives entirely here).
    set_table_move_handle: Callable[[TableMoveHandle | None], None] | None = None
    end_table_move: Callable[[str, int, float], None] | None = None
    # Bottom corner resize (diagonal drag): fired on release with
    # the grabbed corner, the press point and the pointer's final page
    # coordinate. The host recomputes the SAME geometry the preview drew
    # (``corner_drag_geometry``) and commits it as ONE transaction.
    # ``None`` keeps a headless host inert (fixture default).
    end_table_corner: (
        Callable[[TableCornerHit, float, float, float, float], None] | None
    ) = None
    # Object MOVE preview (overlay-only): the drag paints a ghost in the
    # ObjectFrame instead of dispatching a transient model move per mousemove
    # (each a full relayout + page raster that smeared the object). ``begin``
    # arms the ghost once when the pointer crosses the dead zone, ``preview``
    # paints it at the clamp-free landing, ``end`` retires it just before the
    # ONE commit on release. ``None`` keeps a headless host inert (fixture
    # default - the preview lives entirely here).
    begin_object_move_preview: Callable[[str], None] | None = None
    preview_object_move: Callable[[str, float, float], None] | None = None
    end_object_move_preview: Callable[[], None] | None = None
    #: Optional smart-guide snapping hook ``(block_id, x, y, bypass) -> (x, y)``.
    snap_object_move: Callable[[str, float, float, bool], tuple[float, float]] | None = None
    #: Optional ``Ctrl/Cmd+Drag`` duplicate hook ``(block_id, x, y) -> None``.
    duplicate_object_at: Callable[[str, float, float], None] | None = None
    #: Ensure a paragraph exists for caret placement on shape/chart-only docs.
    ensure_caret_paragraph: Callable[[], DocPosition | None] | None = None
    #: Leave object selection and place a typing caret beside/after the object.
    exit_object_to_caret: Callable[[bool], bool] | None = None


@dataclass(frozen=True, slots=True)
class _DragSession:
    """
    The session begun by a mousedown.

    It remembers the anchor cell captured on mousedown for a potential
    cross-cell drag."""

    cell_table: str | None
    cell_anchor: CellCoord | None


@dataclass(slots=True)
class _ObjectDrag:
    """
    An in-progress drag of an anchored image or shape.

    ``moved`` gates the first few pixels so a plain click stays a select
    rather than a no-op undoable move. ``needs_lift`` marks a grab on an
    in-flow object: the anchor is seeded only once the pointer crosses the
    dead zone, so a plain click on an inline object never mutates the
    document."""

    block_id: str
    start_x: float
    start_y: float
    start_page: int
    base_x: float
    base_y: float
    last_x: float
    last_y: float
    origin: tuple[float, float]
    moved: bool
    needs_lift: bool = False
    #: True once the overlay ghost has been armed for this drag (the preview
    #: ``begin`` seam fires exactly once, on the first move past the dead zone).
    preview_armed: bool = False
    #: True when Ctrl/Cmd is held during drag to duplicate on drop.
    duplicate: bool = False


@dataclass(slots=True)
class _TouchTap:

    x: float
    y: float
    multi: bool


@dataclass(slots=True)
class _BoundaryDrag:
    """In-progress column/row grip resize: the grab hit plus the pointer trail.

    ``last_x``/``last_y`` are page coordinates of the latest move - the release
    commit needs them (the mouseup event itself carries no position). ``moved``
    gates the commit so a plain click on a grip is a no-op, not a resize.
    """

    hit: ColumnBoundaryHit | RowBoundaryHit
    start_x: float
    start_y: float
    page_index: int
    last_x: float
    last_y: float
    moved: bool = False


@dataclass(slots=True)
class _TableMove:
    """In-progress table move: the corner handle grabbed, the pointer trail behind it.

    ``last_x``/``last_y`` are page coordinates of the latest move and ``page_index`` the page
    they are measured on - the release itself carries no position, and the drop index is
    resolved page-locally. ``moved`` gates the commit so a plain click on the handle is a
    no-op, not a reorder.
    """

    hit: TableMoveHandleHit
    start_x: float
    start_y: float
    page_index: int
    last_x: float
    last_y: float
    moved: bool = False
    #: The placed table at grab time - the ghost rides the drag delta from it.
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    #: Interior column boundaries / row bottoms (absolute page coords) so the
    #: ghost draws the grid, not just an empty rectangle.
    col_lines: tuple[float, ...] = ()
    row_lines: tuple[float, ...] = ()


@dataclass(slots=True)
class _TableCorner:
    """In-progress bottom-CORNER resize: the grabbed corner plus the pointer
    trail (same contract as ``_BoundaryDrag`` - the release carries no
    position, and ``moved`` keeps a plain click a no-op).

    ``hit`` carries the table's box/grid/rows snapshot, so the preview and the
    commit both scale from the values the corner was grabbed at.
    """

    hit: TableCornerHit
    start_x: float
    start_y: float
    page_index: int
    last_x: float
    last_y: float
    moved: bool = False


def _move_handle_at(
    page_index: int,
    x: float,
    y: float,
    *,
    ghost: TableMoveGhost | None = None,
    cursor: str = "move",
) -> TableMoveHandle:
    """The handle box parked at a page point - its top-left corner lands on the
    point, so the preview rides the pointer while the block is dragged.

    ``ghost`` is the translucent table previewed behind the icon (a move drag
    shows the block riding the pointer, a corner drag the new size) and
    ``cursor`` names the pointer shape the affordance wants - one seam owns
    paint AND cursor so the host keeps them in step.
    """
    return TableMoveHandle(
        page_index=page_index,
        x=x,
        y=y,
        width=TABLE_MOVE_HANDLE_PX,
        height=TABLE_MOVE_HANDLE_PX,
        ghost=ghost,
        cursor=cursor,
    )


def _table_ghost_at(tree: LayoutTree, page_index: int, block_id: str) -> TableMoveGhost | None:
    """The placed table's box + grid lines as a ghost parked at its CURRENT
    spot - the snapshot a move drag then offsets by the pointer's delta.

    The interior lines mirror under ``w:bidiVisual`` (the grid paints inside
    itself right-to-left, engine ``_place_table``), so the model-cumulative
    from the left edge becomes the cumulative from the RIGHT edge there.
    """
    if not 0 <= page_index < len(tree.pages):
        return None
    for block in tree.pages[page_index].blocks:
        t = block.table
        if t is None or block.block_id != block_id:
            continue
        grid = sum(t.col_widths)
        col_lines: list[float] = []
        acc = 0.0
        for w in t.col_widths[:-1]:
            acc += w
            col_lines.append(t.x + (grid - acc if t.bidi_visual else acc))
        row_lines: list[float] = []
        bottom = t.y
        for row in t.rows:
            bottom += row.height
            row_lines.append(bottom)
        return TableMoveGhost(
            x=t.x,
            y=t.y,
            width=t.width,
            height=t.height,
            col_lines=tuple(col_lines),
            row_lines=tuple(row_lines),
        )
    return None


def _round_half_up(x: float) -> int:
    return math.floor(x + 0.5)


#: A resize may not shrink a column below this (a grip-sized minimum OOXML also
#: honours), nor a row to nothing.
_RESIZE_MIN_PX: float = 12.0


def clamp_outer_grid_width(
    table_x: float,
    col_widths: Sequence[float],
    x: float,
    bidi_visual: bool,
    page_limit: float,
) -> float:
    """A table's new grid width when its RIGHT border is dragged to page-x ``x``.

    OOXML's two limits, in order. The preview (``on_mouse_move``) and the commit
    (``EditorApp._end_column_drag``) both run this function, so the guide can never land where
    the drop then refuses to go:
    """
    grid = sum(col_widths)
    if not col_widths or grid <= 0:
        return grid
    n = len(col_widths)
    edge_col = col_widths[0] if bidi_visual else col_widths[n - 1]
    floor = min(
        grid, max(_RESIZE_MIN_PX * n, grid + min(_RESIZE_MIN_PX, edge_col) - edge_col)
    )
    # The ``1.0`` only catches the degenerate sub-pixel table (a page this narrow
    # cannot hold a border at all); everything else is floor → ceiling.
    return max(1.0, min(max(floor, x - table_x), page_limit))


def clamp_corner_grid_width(
    table_x: float,
    col_widths: Sequence[float],
    x: float,
    bidi_visual: bool,
    page_limit: float,
    col_mins: Sequence[float] | None = None,
) -> float:
    """A corner drag's new grid width: ``clamp_outer_grid_width`` plus OOXML's
    content floor (the summed longest-word + padding span, the same
    ``table_col_mins`` the interior grip clamps with).

    The outer clamp already answers with the grip minimum and the page edge;
    the content floor then says a text column may not be squeezed below what
    its longest unbreakable word needs. ``min(floor, grid)`` is what keeps the
    two honest when they disagree: the floor may never GROW the grid back past
    the paper edge the ceiling just applied - it only holds the grid UP when
    the pointer asks for less. Preview and commit run this one function, so the
    ghost can never land where the drop then refuses to go.
    """
    grid = clamp_outer_grid_width(table_x, col_widths, x, bidi_visual, page_limit)
    if col_mins is None or len(col_mins) != len(col_widths):
        return grid
    floor = float(sum(col_mins))
    if floor <= grid or floor <= 0.0:
        return grid  # the pointer asked at/above the floor: nothing to hold up
    # The pointer squeezed below the content floor: pin the grid UP to it -
    # unless the paper itself cannot hold that much (the ceiling still wins,
    # applied last exactly like the grip minimum it outranks).
    return min(floor, page_limit) if floor <= page_limit else grid


class CornerGeometry(NamedTuple):
    """The previewed/committed geometry of a bottom-corner drag: the new grid
    width and table height, the scaled interior column lines (absolute page
    x) and the per-row heights (MODEL order, matching ``TableCornerHit
    .row_indices``) the commit writes back as ``setRowHeight`` ops.

    """

    grid: float
    height: float
    col_lines: tuple[float, ...]
    row_heights: tuple[float, ...]


def corner_drag_geometry(
    hit: TableCornerHit,
    start_x: float,
    start_y: float,
    x: float,
    y: float,
    page_width: float,
    page_height: float,
    col_mins: Sequence[float] | None = None,
) -> CornerGeometry:
    """The table a bottom-corner drag would commit - ONE function the live ghost preview and the
    release commit both run.

    OOXML's corner semantics: the ``"end"`` (bottom-right) corner drags the grid's right
    border, so width AND height follow the pointer; the ``"start"`` (bottom-left) corner
    resizes HEIGHT ONLY - the grid is anchored at the table's left edge, so widening from
    there would move the left edge/indent, which stays out of scope. The width goes through
    ``clamp_corner_grid_width`` (grip minimum, content floor, page edge) and the height stops
    """
    height = max(
        _RESIZE_MIN_PX,
        min(hit.table_height + (y - start_y), page_height - hit.table_y),
    )
    if hit.corner == "start":
        grid = float(sum(hit.col_widths))
    else:
        # The right border moves with the pointer under w:bidiVisual too: the
        # grid mirrors INSIDE itself, so the flip lives in the line layout
        # (``_place_table``), not in the border's direction of travel. The
        # pointer's delta is applied to the border's CURRENT page position -
        # the corner point the hit carries - and clamped from there.
        grid = clamp_corner_grid_width(
            hit.table_x,
            hit.col_widths,
            hit.x + (x - start_x),
            hit.bidi_visual,
            page_width - hit.table_x,
            col_mins,
        )
    old_grid = sum(hit.col_widths)
    scale = grid / old_grid if old_grid > 0 else 0.0
    # Interior boundaries in PAINTED order: the grid mirrors inside itself
    # under w:bidiVisual, so the model-cumulative from the left edge becomes
    # the cumulative from the RIGHT edge there (same mirror the move ghost
    # draws from the placed box).
    col_lines: list[float] = []
    acc = 0.0
    for w in hit.col_widths[:-1]:
        acc += w
        col_lines.append(
            hit.table_x + (old_grid - acc if hit.bidi_visual else acc) * scale
        )
    old_height = hit.table_height
    hscale = height / old_height if old_height > 0 else 0.0
    row_heights = tuple(h * hscale for h in hit.row_heights)
    return CornerGeometry(
        grid=grid,
        height=height,
        col_lines=tuple(col_lines),
        row_heights=row_heights,
    )


class SelectionController:

    def __init__(self, deps: SelectionControllerDeps) -> None:
        self._deps = deps
        self._container = deps.container
        # Focus and outline behaviour belongs to the host.
        self._container.set_cursor("text")
        # Auto-scroll direction and frame, plus the drag session.
        self._auto_scroll_dir = 0
        self._auto_scroll_frame: object | None = None
        self._drag: _DragSession | None = None
        # Object drag session.
        self._object_drag: _ObjectDrag | None = None
        # Table grip resize sessions (column/row boundary drags) - see
        # _BoundaryDrag; the live guide is this controller's, the commit seam
        # lives on the deps.
        self._col_drag: _BoundaryDrag | None = None
        self._row_drag: _BoundaryDrag | None = None
        # Table move session: the corner handle grabbed - same split, the
        # live handle preview is this controller's, the commit seam is on deps.
        self._table_move: _TableMove | None = None
        # Table CORNER resize session: a bottom corner dragged diagonally -
        # same split again (the live ghost preview here, the commit on deps).
        self._table_corner: _TableCorner | None = None
        # touchCount / touchTap.
        self._touch_count = 0
        self._touch_tap: _TouchTap | None = None
        # hoverRaf / hoverEvent.
        self._hover_frame: object | None = None
        self._hover_event: MouseEventLike | None = None

    # ---- model text helpers -------------------------------------------

    def _scope(self) -> GeoScope | None:
        story = self._deps.get_story()
        if story is not None:
            return story
        return self._deps.get_shape_scope()

    def _paragraphs(self) -> tuple[Paragraph, ...]:
        """
        Navigation-order paragraphs for the ACTIVE flow: a shape text box is a
        CLOSED sub-flow (the caret navigates only its paragraphs); while
        story-editing, the variant CONTAINER that renders on the story's page
        (first/even bands override the default); otherwise the body (incl.
        table cells), with hidden (w:vanish) paragraphs skipped.
        """
        deps = self._deps
        shape_id = deps.get_active_shape_text()
        if shape_id:
            return deps.get_shape_text_paragraphs(shape_id)
        story = deps.get_story()
        if story is not None:
            tree = deps.get_tree()
            if 0 <= story.page_index < len(tree.pages):
                pg: Page | None = tree.pages[story.page_index]
            else:
                pg = None
            if pg is None:
                source: BandContainer | None = None
            elif story.band == "header":
                source = pg.header_source
            else:
                source = pg.footer_source
            band: BandContainer = story.band if source is None else source
            return navigable_band_paragraphs(deps.get_doc(), band)
        # Hidden (w:vanish) paragraphs aren't laid out, so the caret skips them.
        return navigable_paragraphs(deps.get_doc())

    def _text_of(self, block_id: str) -> str:
        # block_by_id is O(1) through the cached paragraph index.
        # Scanning the 904k navigation tuple here took ~200ms per arrow key at
        # 64k blocks, which was the whole Left/Right latency in the real-doc
        # probe. The fallback keeps shape/band lookups exact if an id is not in
        # the document paragraph index.
        block = block_by_id(self._deps.get_doc(), block_id)
        if block is None:
            block = next((b for b in self._paragraphs() if b.id == block_id), None)
        return "" if block is None else "".join(r.text for r in block.runs)

    def _block_at(self, block_id: str) -> Paragraph | None:
        block = block_by_id(self._deps.get_doc(), block_id)
        if block is not None:
            return block
        return next((b for b in self._paragraphs() if b.id == block_id), None)

    def _block_index_of(self, block_id: str) -> int:
        return next((i for i, b in enumerate(self._paragraphs()) if b.id == block_id), -1)

    def _adjacent_body_paragraph(
        self, block_id: str, dir_: Literal[-1, 1]
    ) -> Paragraph | None:
        """Next/previous navigable body paragraph without a 904k-entry index.
        ``navigable_paragraphs`` is a filtered subsequence of ``paragraphs_of``
        (bands, shape text and hidden paragraphs removed). ``block_index_of``
        gives the document-order position in O(1); walking one step at a time
        and applying the same filters reproduces the old ``blocks[bi +/- 1]``
        dir=+1 lands on the first paragraph."""
        doc = self._deps.get_doc()
        count = paragraph_count(doc)
        band_ids = band_paragraph_ids(doc)
        shape_ids = shape_text_paragraph_ids(doc)

        def navigable(p: Paragraph) -> bool:
            return (
                p.id not in band_ids
                and p.id not in shape_ids
                and not is_hidden_paragraph(p)
            )

        i = block_index_of(doc, block_id)
        if i < 0 and dir_ != 1:
            return None
        j = 0 if i < 0 else i + dir_
        checked = 0
        paras: tuple[Paragraph, ...] | None = None
        while 0 <= j < count:
            # A long filtered run would repeatedly traverse a potentially long
            # edit chain. Flatten once, as the original navigation path did.
            if checked == 4:
                paras = paragraphs_of(doc)
            p = paragraph_at_ordinal(doc, j) if paras is None else paras[j]
            if navigable(p):
                return p
            checked += 1
            j += dir_
        return None

    # ---- caret movement primitives -------------------------------------

    def _move_horizontal(
        self, pos: DocPosition, dir_: Literal[-1, 1], by_word: bool
    ) -> DocPosition:
        """
        Step within ONE paragraph via ``advance_visible_stop``; when the walk
        falls off the block edge (its whole prefix/suffix was collapsed) cross
        into the adjacent paragraph, as a plain edge step would.
        """
        deps = self._deps
        text = self._text_of(pos.block_id)

        def caret_xy(offset: int) -> CaretXY | None:
            at = DocPosition(block_id=pos.block_id, offset=offset)
            r = caret_rect(deps.get_tree(), at, self._scope())
            return None if r is None else CaretXY(page=r.page_index, x=r.x, y=r.y)

        stop = advance_visible_stop(text, pos.offset, dir_, by_word, caret_xy)
        if stop is not None:
            return DocPosition(block_id=pos.block_id, offset=stop)
        if self._scope() is None:
            # the body sibling walk is O(1) through the paragraph
            # index instead of scanning 904k navigation paragraphs per key.
            sib = self._adjacent_body_paragraph(pos.block_id, dir_)
        else:
            # outside [0, len) where Python would wrap; the explicit range
            blocks = self._paragraphs()
            bi = self._block_index_of(pos.block_id)
            idx = bi - 1 if dir_ == -1 else bi + 1
            sib = blocks[idx] if 0 <= idx < len(blocks) else None
        if sib is None:
            return pos
        if dir_ == -1:
            return DocPosition(  
                block_id=sib.id, offset=u16_len(self._text_of(sib.id))
            )
        return DocPosition(block_id=sib.id, offset=0)

    def _move_horizontal_visual(
        self, pos: DocPosition, dir_: Literal[-1, 1], by_word: bool
    ) -> DocPosition:
        """
        Visual-order horizontal step (bidi-aware): on a bidi line ArrowLeft/
        Right move to the visually adjacent caret stop; at the line's visual
        edge (or on a plain LTR line, or for Ctrl+word steps) it falls back to
        the logical step, with the direction flipped inside an RTL-base
        paragraph so the caret crosses lines/blocks in the correct visual sense.
        """
        if not by_word:
            v = visual_caret_step(self._deps.get_tree(), pos, dir_, self._scope())
            if v is not None:
                return v
        block = self._block_at(pos.block_id)
        rtl_base = block is not None and block.style.direction == "rtl"
        logical_dir: Literal[-1, 1] = (1 if dir_ == -1 else -1) if rtl_base else dir_
        return self._move_horizontal(pos, logical_dir, by_word)

    def _apply_move(
        self, target: DocPosition, extend: bool, goal_x: float | None = None
    ) -> None:
        """``extend`` keeps the existing anchor (shift); ``goal_x`` is written
        only when given, so every OTHER move CLEARS a stored goal-X."""
        deps = self._deps
        sel = deps.get_selection()
        anchor = sel.anchor if (extend and sel is not None) else target
        deps.set_selection(DocSelection(anchor=anchor, focus=target, goal_x=goal_x))

    # ---- mouse ----------------------------------------------------------

    def _movable_object(self, block_id: str) -> ImageAnchor | None:
        """
        top-level anchored (out-of-flow, draggable) image OR shape with this
        id - both carry the same anchor offset shape."""
        b = next((x for x in self._deps.get_doc().blocks if x.id == block_id), None)
        if b is None:
            return None
        if (b.kind == "image" or b.kind == "shape") and b.anchor is not None:
            return b.anchor
        return None

    def _is_inline_object(self, block_id: str) -> bool:
        """Return True when an image or shape still sits in the text flow.

        These are the lift candidates: dragging one seeds an anchor at its
        current on-page spot, then moves it like any floating object."""
        b = next((x for x in self._deps.get_doc().blocks if x.id == block_id), None)
        if b is None:
            return False
        return (b.kind == "image" or b.kind == "shape") and b.anchor is None

    def _pos_from_event(self, ev: MouseEventLike) -> DocPosition | None:
        deps = self._deps
        pt = deps.client_to_page(ev.client_x, ev.client_y)
        if pt is None:
            return None
        return hit_test(deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())

    def _margin_at(self, pt: PagePoint) -> BandName | None:
        """Which margin ZONE a page-local point falls in - geometry only, whether
        or not the section has a band there. Tall bands push the content box,
        so the zones stay everything OUTSIDE the body's real content box.
        This is ``header_footer_zone`` shape,
        whose story arrives in an ``Option``: "``None`` when the page has no
        header/footer yet (double-clicking there creates one)". The zone
        question and the "is there a story" question are separate on purpose."""
        tree = self._deps.get_tree()
        if not 0 <= pt.page_index < len(tree.pages):
            return None
        pg = tree.pages[pt.page_index]
        if pt.y < pg.content_top_px:
            return "header"
        if pt.y > pg.content_bottom_px:
            return "footer"
        return None

    def _band_at_point(self, pt: PagePoint) -> BandName | None:
        """
        The margin zone at ``pt`` only when a band actually lives there.

        Presence still gates THIS answer, because a single click is what the
        body falls back on: an empty margin has to stay body for one click (the
        caret lands in the text, exactly as it did before the zone could answer
        at all), while a double-click - which knows how to create - reaches the
        band branch through :meth:`_margin_at` below. Deciding both questions
        with one predicate made every click under the first line a no-op.
        """
        zone = self._margin_at(pt)
        if zone is None:
            return None
        pg = self._deps.get_tree().pages[pt.page_index]
        source = pg.header_source if zone == "header" else pg.footer_source
        return zone if source is not None else None

    def _select_word_at(self, pos: DocPosition) -> None:
        """Select the word under ``pos`` using the text segmenter.

        Boundaries follow the segmenter's word breaks, so selections line up
        with the places where lines may wrap. A click on a boundary picks the
        following segment (the ``offset < s_end`` walk stops after it).
        """
        text = self._text_of(pos.block_id)
        start = 0
        end = u16_len(text)
        for s in words.segment(text):
            s_end = s.index + u16_len(s.segment)
            if pos.offset >= s.index and pos.offset <= s_end:
                start = s.index
                end = s_end
                if pos.offset < s_end:
                    break
        self._deps.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=pos.block_id, offset=start),
                focus=DocPosition(block_id=pos.block_id, offset=end),
            )
        )

    def on_mouse_down(self, ev: MouseEventLike) -> None:
        deps = self._deps
        if ev.button != 0:
            return
        deps.focus_proxy()

        # An interactive embedder decoration is the topmost overlay - a click
        # on one is a UI action, not caret placement.
        if deps.on_decoration_click(ev.client_x, ev.client_y):
            ev.prevent_default()
            return

        pt = deps.client_to_page(ev.client_x, ev.client_y)
        if pt is None:
            return

        # ---- modifier routing (OOXML semantics) ---------------------------
        # Ctrl+click on a hyperlink opens it; on a TOC entry it jumps.
        if ev.ctrl_key or ev.meta_key:
            href = link_at(deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())
            if href:
                ev.prevent_default()
                if href.startswith("#"):
                    # In-document anchor: scroll to the target; the clicked
                    # paragraph resolves the heading when bookmarks aren't modeled.
                    first = hit_test(deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())
                    deps.on_anchor_jump(href[1:], first.block_id if first is not None else None)
                else:
                    deps.open_url(href)
                return
            second = hit_test(deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())
            target: str | None = None
            if second is not None:
                para = self._block_at(second.block_id)
                if para is not None and para.style.toc_entry is not None:
                    target = para.style.toc_entry.target_id
            if target:
                ev.prevent_default()
                deps.jump_to_block(target)
                return

        band = self._band_at_point(pt)
        # The zone under the pointer even when nothing is rendered in it - the
        # double-click below is the only path allowed to act on an empty one.
        margin = band if band is not None else self._margin_at(pt)
        story = deps.get_story()

        # ---- object layer: body images, incl. ones bleeding into margins --
        if story is None:
            # A resize handle runs its own pointer-capture loop; its synthetic
            # mousedown must not re-run selection/caret logic.
            if "sw-obj-handle" in ev.target_classes:
                return
            # Editing a shape text box: a click INSIDE the interior moves the caret
            # there; a click on the 5px border ring switches to object selection/move;
            # OUTSIDE commits and falls through to normal body handling.
            editing_shape = deps.get_active_shape_text()
            stay_in_box = False
            if editing_shape:
                r = deps.shape_text_rect(editing_shape)
                if r is not None and pt.page_index == r.page_index:
                    lx, ly = pt.x, pt.y
                    loc_shp = locate_shape(deps.get_doc(), editing_shape)
                    rot_deg = float(loc_shp.block.rotation or 0.0) if loc_shp is not None else 0.0
                    if rot_deg:
                        cx = r.x + r.width / 2.0
                        cy = r.y + r.height / 2.0
                        rad = math.radians(-rot_deg)
                        cos_a, sin_a = math.cos(rad), math.sin(rad)
                        dx_r, dy_r = lx - cx, ly - cy
                        lx = cx + dx_r * cos_a - dy_r * sin_a
                        ly = cy + dx_r * sin_a + dy_r * cos_a
                    inside_box = (
                        lx >= r.x
                        and lx < r.x + r.width
                        and ly >= r.y
                        and ly < r.y + r.height
                    )
                    border_ring = 5.0
                    on_border = inside_box and (
                        (lx - r.x) <= border_ring
                        or (r.x + r.width - lx) <= border_ring
                        or (ly - r.y) <= border_ring
                        or (r.y + r.height - ly) <= border_ring
                    )
                    if on_border:
                        deps.exit_shape_text(True)
                    elif inside_box:
                        stay_in_box = True
                    else:
                        deps.exit_shape_text(False)
                else:
                    deps.exit_shape_text(False)
            # Grab an object ONLY for a click genuinely inside the page - a
            # gray-area click is clamped onto the edge and must never "hit" a
            # background there; a band double-click falls through.
            if pt.inside and not stay_in_box and not (band is not None and ev.detail >= 2):
                # Column/row grips live only in the body content area, never
                # the margins. Columns FIRST: a cell-corner pixel prefers the
                # column grip.
                if band is None:
                    col_hit = hit_test_column_boundary(
                        deps.get_tree(), pt.page_index, pt.x, pt.y
                    )
                    if col_hit is not None:
                        ev.prevent_default()
                        deps.set_column_guide(None)  # the live border shows the drag now
                        deps.start_column_drag(col_hit, ev)
                        # Arm the resize session: the live guide follows the
                        # pointer (on_mouse_move) and the release commits.
                        self._col_drag = _BoundaryDrag(
                            hit=col_hit,
                            start_x=pt.x,
                            start_y=pt.y,
                            page_index=pt.page_index,
                            last_x=pt.x,
                            last_y=pt.y,
                        )
                        return
                    row_hit = hit_test_row_boundary(
                        deps.get_tree(), pt.page_index, pt.x, pt.y
                    )
                    if row_hit is not None:
                        ev.prevent_default()
                        deps.set_row_guide(None)  # the live reflow shows the drag now
                        deps.start_row_drag(row_hit, ev)
                        self._row_drag = _BoundaryDrag(
                            hit=row_hit,
                            start_x=pt.x,
                            start_y=pt.y,
                            page_index=pt.page_index,
                            last_x=pt.x,
                            last_y=pt.y,
                        )
                        return
                    # The table's corner handle: OOXML's four-way-arrow
                    # icon, grabbed to move the whole block. Probed AFTER the
                    # grips - a corner and a border share no pixel (the left
                    # border carries no column grip), so the old owners keep
                    # theirs - and before every object/text path below.
                    mv_hit = hit_test_table_move_handle(
                        deps.get_tree(), pt.page_index, pt.x, pt.y
                    )
                    if mv_hit is not None:
                        ev.prevent_default()
                        # Park the handle on the corner it belongs to: it arms
                        # the move cursor even for a press with no hover first.
                        if deps.set_table_move_handle is not None:
                            deps.set_table_move_handle(
                                _move_handle_at(pt.page_index, mv_hit.x, mv_hit.y)
                            )
                        ghost = _table_ghost_at(
                            deps.get_tree(), pt.page_index, mv_hit.table_id
                        )
                        self._table_move = _TableMove(
                            hit=mv_hit,
                            start_x=pt.x,
                            start_y=pt.y,
                            page_index=pt.page_index,
                            last_x=pt.x,
                            last_y=pt.y,
                            # The block's box + grid lines: the drag paints the
                            # table itself riding the pointer, not a bare icon.
                            x=ghost.x if ghost is not None else mv_hit.x,
                            y=ghost.y if ghost is not None else mv_hit.y,
                            width=ghost.width if ghost is not None else 0.0,
                            height=ghost.height if ghost is not None else 0.0,
                            col_lines=ghost.col_lines if ghost is not None else (),
                            row_lines=ghost.row_lines if ghost is not None else (),
                        )
                        return
                    # A bottom CORNER resize (diagonal drag): width + height
                    # from the "end" corner, height only from "start". Probed
                    # after the move handle - the corner squares live at the
                    # table's BOTTOM, so the two never share a pixel - and
                    # before every object/text path below.
                    corner_hit = hit_test_table_corner(
                        deps.get_tree(), pt.page_index, pt.x, pt.y
                    )
                    if corner_hit is not None:
                        ev.prevent_default()
                        self._table_corner = _TableCorner(
                            hit=corner_hit,
                            start_x=pt.x,
                            start_y=pt.y,
                            page_index=pt.page_index,
                            last_x=pt.x,
                            last_y=pt.y,
                        )
                        # Park the icon on the corner it belongs to: it arms
                        # the diagonal cursor even for a press with no hover
                        # first (the same contract the move handle keeps).
                        if deps.set_table_move_handle is not None:
                            deps.set_table_move_handle(
                                self._corner_preview(self._table_corner, pt.page_index)
                            )
                        return
                obj_hit = hit_test_selectable_object(
                    deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope()
                )
                if obj_hit is not None:
                    ev.prevent_default()
                    # Shift/Ctrl-click toggles a shape in the F5 multi-select
                    # instead of replacing the selection.
                    if ev.shift_key or ev.ctrl_key or ev.meta_key:
                        deps.toggle_object_selection(obj_hit.block_id)
                        return
                    # Double-click on a shape with a text box enters it;
                    # on a top-level text-less shape starts a body.
                    if ev.detail >= 2:
                        if deps.shape_has_text(obj_hit.block_id):
                            sc = ShapeScope(shape=obj_hit.block_id, page_index=pt.page_index)
                            inside = hit_test(deps.get_tree(), pt.page_index, pt.x, pt.y, sc)
                            if inside is not None:
                                deps.enter_shape_text(obj_hit.block_id, inside)
                                return
                        elif deps.start_shape_text(obj_hit.block_id):
                            return  # created an empty body + dropped the caret inside
                    deps.select_object(obj_hit.block_id)
                    # Anchored images/shapes can be dragged: arm a move.
                    mv = self._movable_object(obj_hit.block_id)
                    if mv is not None:
                        base_x = mv.offset_x_px
                        base_y = mv.offset_y_px
                        # Back out the anchor's reference origin from the placed
                        # rect so a snapped offset lands on the grid lines.
                        placed = object_rect(deps.get_tree(), obj_hit.block_id)
                        origin = (
                            (placed.x - base_x, placed.y - base_y)
                            if placed is not None
                            else (0.0, 0.0)
                        )
                        self._object_drag = _ObjectDrag(
                            block_id=obj_hit.block_id,
                            start_x=pt.x,
                            start_y=pt.y,
                            start_page=pt.page_index,
                            base_x=base_x,
                            base_y=base_y,
                            last_x=base_x,
                            last_y=base_y,
                            origin=origin,
                            moved=False,
                        )
                    elif self._is_inline_object(obj_hit.block_id):
                        # Grab an in-flow image or shape; the anchor is
                        # seeded only once the drag crosses the dead zone, so
                        # a plain click stays a pure selection.
                        placed = object_rect(deps.get_tree(), obj_hit.block_id)
                        if placed is not None:
                            self._object_drag = _ObjectDrag(
                                block_id=obj_hit.block_id,
                                start_x=pt.x,
                                start_y=pt.y,
                                start_page=pt.page_index,
                                base_x=placed.x,
                                base_y=placed.y,
                                last_x=placed.x,
                                last_y=placed.y,
                                origin=(0.0, 0.0),
                                moved=False,
                                needs_lift=True,
                            )
                    return
            # Nothing grabbed → drop any object selection; the body falls
            # through to caret placement. While staying in an active
            # text box, keep the caret there - don't disturb the session.
            if not stay_in_box:
                # A shape's text body is invisible to the object layers AND to
                # the body text index: without this, a click on "SAĞLIKTA
                # YAPAY ZEKA…" fell through to the behind cover image, which
                # stole the click. Enter the text session at the exact
                # paragraph instead - the same contract a double-click uses on
                # an object - so caret/drag selection then scope to the body.
                sid = shape_text_at(deps.get_tree(), pt.page_index, pt.x, pt.y)
                if sid is not None:
                    sc = ShapeScope(shape=sid, page_index=pt.page_index)
                    inside = hit_test(deps.get_tree(), pt.page_index, pt.x, pt.y, sc)
                    if inside is not None:
                        ev.prevent_default()
                        deps.enter_shape_text(sid, inside)
                        return
                deps.select_object(None)
        entered_band = False
        if story is not None:
            if band == story.band:
                # Same story, possibly a different page - re-pin the scope there.
                if pt.page_index != story.page_index:
                    deps.set_story(BandScope(band=story.band, page_index=pt.page_index))
            elif band is None and margin is None:
                deps.set_story(None)
            elif ev.detail >= 2:
                deps.set_story(None)
                if band is not None:
                    return
            else:
                return
        elif margin is not None and (ev.detail >= 2 or band is not None):
            if ev.detail < 2:
                return  # a single click in a band that EXISTS does nothing (OOXML);
                # an empty margin never enters this branch, so one click there
                # still falls through to the body caret below.
            # The zone may hold no band yet: seed it first so the caret the
            # next line scopes has a block to land in (whose
            # release handler runs insert.editHeader before the caret.set).
            deps.ensure_band(margin, pt.page_index)
            deps.set_story(BandScope(band=margin, page_index=pt.page_index))
            entered_band = True

        pos = self._pos_from_event(ev)
        if pos is None:
            if pt.inside and story is None and deps.ensure_caret_paragraph is not None:
                seeded = deps.ensure_caret_paragraph()
                if seeded is not None:
                    ev.prevent_default()
                    deps.set_selection(DocSelection(anchor=seeded, focus=seeded))
            return
        if entered_band:
            ev.prevent_default()
            deps.set_selection(DocSelection(anchor=pos, focus=pos))
            return
        # A plain single click ON an inline equation selects its one U+FFFC
        # char; a shift-click falls through to range-extend.
        if ev.detail == 1 and pt.inside and not ev.shift_key:
            eq = inline_equation_at(deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())
            if eq is not None:
                ev.prevent_default()
                deps.set_selection(
                    DocSelection(
                        anchor=DocPosition(block_id=eq.block_id, offset=eq.start),
                        focus=DocPosition(block_id=eq.block_id, offset=eq.end),
                    )
                )
                return
        # Content controls intercept single clicks.
        if ev.detail == 1 and deps.on_sdt_press(pos):
            ev.prevent_default()
            return
        ev.prevent_default()
        if ev.detail >= 3:
            whole = self._text_of(pos.block_id)
            deps.set_selection(
                DocSelection(
                    anchor=DocPosition(block_id=pos.block_id, offset=0),
                    focus=DocPosition(block_id=pos.block_id, offset=u16_len(whole)),
                )
            )
            return
        if ev.detail == 2:
            self._select_word_at(pos)
            return
        # Capture a potential cross-cell drag origin (body tables only)
        # rectangular cell selection.
        start_cell = (
            hit_test_cell(deps.get_tree(), pt.page_index, pt.x, pt.y)
            if story is None and band is None
            else None
        )
        self._drag = _DragSession(
            cell_table=start_cell.table_id if start_cell is not None else None,
            cell_anchor=(
                CellCoord(row=start_cell.row, col=start_cell.col)
                if start_cell is not None
                else None
            ),
        )
        deps.set_cell_selection(None)  # a fresh press clears any prior cell selection
        self._apply_move(pos, ev.shift_key)

    # ---- auto-scroll ----------------------------------------------------

    def _stop_auto_scroll(self) -> None:
        self._auto_scroll_dir = 0
        if self._auto_scroll_frame is not None:
            self._deps.cancel_frame(self._auto_scroll_frame)
            self._auto_scroll_frame = None

    def _auto_scroll_tick(self) -> None:
        self._auto_scroll_frame = None
        if (self._drag is None and self._object_drag is None) or self._auto_scroll_dir == 0:
            return
        self._container.scroll_by(self._auto_scroll_dir)
        self._auto_scroll_frame = self._deps.schedule_frame(self._auto_scroll_tick)

    def _page_sides(self, page_index: int) -> tuple[float, float]:
        """``(width, height)`` of the page a grip drag is running on - the OOXML
        limit that stops a resize at the PAPER edge (bleeding into the margin
        stays legal, see ``clamp_outer_grid_width``). Per-page truth lives on
        the Page (sections can change the size mid-document); the tree-level
        sides are the fallback for a page the layout hasn't produced.
        """
        tree = self._deps.get_tree()
        if 0 <= page_index < len(tree.pages):
            page = tree.pages[page_index]
            return (page.width_px, page.height_px)
        return (tree.page_width_px, tree.page_height_px)

    def _corner_preview(self, tc: _TableCorner, page_index: int) -> TableMoveHandle:
        hit = tc.hit
        page_width, page_height = self._page_sides(page_index)
        col_mins = (
            self._deps.table_col_mins(hit.table_id)
            if self._deps.table_col_mins is not None
            else None
        )
        geo = corner_drag_geometry(
            hit,
            tc.start_x,
            tc.start_y,
            tc.last_x,
            tc.last_y,
            page_width,
            page_height,
            col_mins,
        )
        row_lines: list[float] = []
        bottom = hit.table_y
        for h in geo.row_heights:
            bottom += h
            row_lines.append(bottom)
        return _move_handle_at(
            page_index,
            hit.x,
            hit.y,
            ghost=TableMoveGhost(
                x=hit.table_x,
                y=hit.table_y,
                width=geo.grid,
                height=geo.height,
                col_lines=geo.col_lines,
                row_lines=tuple(row_lines),
            ),
            cursor="nesw-resize" if hit.corner == "start" else "nwse-resize",
        )

    def on_mouse_move(self, ev: MouseEventLike) -> None:
        """Track a window-level move: object drag, auto-scroll, cross-cell hover
        or text extension.
        """
        deps = self._deps
        # A grabbed bottom CORNER (diagonal resize) previews the new table as
        # a ghost under the icon - same pointer-capture contract as the move
        # handle below, and it outranks it (the two never share a press).
        tc = self._table_corner
        if tc is not None:
            pt = deps.client_to_page(ev.client_x, ev.client_y)
            if pt is None:
                return
            tc.page_index = pt.page_index
            tc.last_x, tc.last_y = pt.x, pt.y
            tc.moved = True
            if deps.set_table_move_handle is not None:
                deps.set_table_move_handle(self._corner_preview(tc, pt.page_index))
            return
        # A grabbed table move handle previews its drop the same way a
        # grip does: the icon rides the pointer and owns it until release.
        tm = self._table_move
        if tm is not None:
            pt = deps.client_to_page(ev.client_x, ev.client_y)
            if pt is None:
                return
            tm.page_index = pt.page_index
            tm.last_x, tm.last_y = pt.x, pt.y
            tm.moved = True
            if deps.set_table_move_handle is not None:
                # The ghost is the block itself, riding the drag delta: the
                # user sees the TABLE move, not a bare arrow follow the cursor.
                dx = pt.x - tm.start_x
                dy = pt.y - tm.start_y
                ghost = (
                    TableMoveGhost(
                        x=tm.x + dx,
                        y=tm.y + dy,
                        width=tm.width,
                        height=tm.height,
                        col_lines=tuple(x + dx for x in tm.col_lines),
                        row_lines=tuple(y + dy for y in tm.row_lines),
                    )
                    if tm.width > 0.0 and tm.height > 0.0
                    else None
                )
                deps.set_table_move_handle(
                    _move_handle_at(pt.page_index, pt.x, pt.y, ghost=ghost)
                )
            return
        # A table grip resize previews its drop position (the live guide) and
        # owns the pointer until release - it outranks object/text drags, which
        # cannot start from a grip press anyway.
        bd = self._col_drag if self._col_drag is not None else self._row_drag
        if bd is not None:
            pt = deps.client_to_page(ev.client_x, ev.client_y)
            if pt is None:
                return
            bd.last_x, bd.last_y = pt.x, pt.y
            if pt.page_index == bd.page_index:
                hit = bd.hit
                page_width, page_height = self._page_sides(bd.page_index)
                if isinstance(hit, ColumnBoundaryHit):
                    # Follow the pointer, clamped so both columns keep a usable
                    # width (OOXML refuses to collapse a column to nothing) and
                    # the border never leaves the PAGE (a table may bleed into
                    # the margin, never past the paper edge).
                    raw = hit.x + (pt.x - bd.start_x)
                    if hit.outer is not None:
                        # The table's own right border: the whole grid grows or
                        # shrinks during a column resize, through the same clamp the commit runs.
                        x = hit.table_x + clamp_outer_grid_width(
                            hit.table_x,
                            hit.col_widths,
                            raw,
                            hit.bidi_visual,
                            page_width - hit.table_x,
                        )
                    else:
                        grid = sum(hit.col_widths)
                        slack = min(_RESIZE_MIN_PX, grid / 2.0)
                        lo = hit.table_x + slack
                        hi = hit.table_x + grid - slack
                        ci = hit.boundary_index
                        if (
                            deps.table_col_mins is not None
                            and 0 <= ci
                            and ci + 1 < len(hit.col_widths)
                        ):
                            # Content floor (the commit clamps identically):
                            # neither neighbour drops below its longest word;
                            # floors filling the grid pin the boundary.
                            mins = deps.table_col_mins(hit.table_id)
                            if len(mins) == len(hit.col_widths):
                                flo = max(slack, mins[ci])
                                fhi = grid - max(slack, mins[ci + 1])
                                if flo <= fhi:
                                    lo = hit.table_x + flo
                                    hi = hit.table_x + fhi
                                else:
                                    lo = hi = hit.x
                        x = max(lo, min(min(hi, page_width), raw))
                    bd.moved = True
                    deps.set_column_guide(
                        ColumnGuide(
                            page_index=bd.page_index,
                            x=x,
                            y=hit.table_y,
                            height=hit.table_height,
                        )
                    )
                else:
                    y = max(
                        hit.row_top + _RESIZE_MIN_PX,
                        hit.y + (pt.y - bd.start_y),
                    )
                    # The row's bottom stops at the page edge exactly like the
                    # commit does, so the preview can't offer a height the drop
                    # would then cut back (page-local doc coords).
                    y = min(y, max(hit.row_top + _RESIZE_MIN_PX, page_height))
                    bd.moved = True
                    deps.set_row_guide(
                        RowGuide(
                            page_index=bd.page_index,
                            y=y,
                            x=hit.table_x,
                            width=hit.table_width,
                        )
                    )
            return
        # Anchored-image drag takes priority over (and is exclusive with) text drag.
        od = self._object_drag
        if od is not None:
            pt = deps.client_to_page(ev.client_x, ev.client_y)
            if pt is None:
                return
            dx = pt.x - od.start_x
            pages = deps.get_tree().pages
            if pt.page_index >= od.start_page:
                page_distance = sum(page.height_px for page in pages[od.start_page:pt.page_index])
            else:
                page_distance = -sum(page.height_px for page in pages[pt.page_index:od.start_page])
            dy = pt.y - od.start_y + page_distance
            dx, dy = lock_axis_delta(dx, dy, ev.shift_key)
            if not od.moved and math.hypot(dx, dy) < 3:
                return  # a plain click stays a select
            od.moved = True
            od.duplicate = bool(ev.ctrl_key or ev.meta_key)
            if od.needs_lift:
                # The pointer means business: seed the anchor at the grab
                # spot so every later transient move has a home.
                od.needs_lift = False
                deps.lift_inline_object(od.block_id, od.base_x, od.base_y)
            if not od.preview_armed:
                # Arm the overlay ghost ONCE on the first move past the dead
                # zone (the model stays untouched until release).
                od.preview_armed = True
                if deps.begin_object_move_preview is not None:
                    deps.begin_object_move_preview(od.block_id)
            nx = od.base_x + dx
            ny = od.base_y + dy
            # Snap the ABSOLUTE position to the grid (then back to an offset),
            # so the object lands on the drawn lines whatever its relFrom* origin.
            g = deps.get_grid_spacing()
            if deps.is_snap_to_grid() and g > 0 and not ev.alt_key:
                ox, oy = od.origin
                nx = _round_half_up((ox + nx) / g) * g - ox  
                ny = _round_half_up((oy + ny) / g) * g - oy
            elif deps.snap_object_move is not None:
                nx, ny = deps.snap_object_move(od.block_id, nx, ny, ev.alt_key)
            od.last_x = _round_half_up(nx)
            od.last_y = _round_half_up(ny)
            # Overlay-only preview - no transient model mutation per mousemove.
            if deps.preview_object_move is not None:
                deps.preview_object_move(od.block_id, od.last_x, od.last_y)
            rect = self._container.viewport_rect()
            margin = 28
            self._auto_scroll_dir = (
                -math.ceil((rect.top + margin - ev.client_y) / 3)
                if ev.client_y < rect.top + margin
                else math.ceil((ev.client_y - (rect.bottom - margin)) / 3)
                if ev.client_y > rect.bottom - margin
                else 0
            )
            if self._auto_scroll_dir != 0 and self._auto_scroll_frame is None:
                self._auto_scroll_tick()
            return
        drag = self._drag
        if drag is None:
            return
        rect = self._container.viewport_rect()
        margin = 28
        self._auto_scroll_dir = (
            -math.ceil((rect.top + margin - ev.client_y) / 3)
            if ev.client_y < rect.top + margin
            else math.ceil((ev.client_y - (rect.bottom - margin)) / 3)
            if ev.client_y > rect.bottom - margin
            else 0
        )
        if self._auto_scroll_dir != 0 and self._auto_scroll_frame is None:
            self._auto_scroll_tick()
        # Cross-cell drag: once the pointer enters a different cell of the same
        # table, paint a rectangular cell selection instead.
        if drag.cell_table is not None and drag.cell_anchor is not None:
            pt = deps.client_to_page(ev.client_x, ev.client_y)
            cur = (
                hit_test_cell(deps.get_tree(), pt.page_index, pt.x, pt.y)
                if pt is not None
                else None
            )
            if cur is not None and cur.table_id == drag.cell_table:
                crossed = cur.row != drag.cell_anchor.row or cur.col != drag.cell_anchor.col
                if crossed:
                    deps.set_cell_selection(
                        CellSelection(
                            table_id=drag.cell_table,
                            anchor=drag.cell_anchor,
                            focus=CellCoord(row=cur.row, col=cur.col),
                        )
                    )
                    return  # suppress text selection while spanning cells
        pos = self._pos_from_event(ev)
        if pos is not None:
            self._apply_move(pos, True)

    def on_mouse_up(self) -> None:
        """Finish the press; the listener takes no event, so neither does this method."""
        deps = self._deps
        # Bottom corner resize: hand the drop to the host as ONE transaction
        # (only if the corner was actually dragged - a click on it is a no-op),
        # then let hover re-arm the affordance at the new geometry.
        tc = self._table_corner
        if tc is not None:
            self._table_corner = None
            if deps.set_table_move_handle is not None:
                deps.set_table_move_handle(None)
            if tc.moved and deps.end_table_corner is not None:
                deps.end_table_corner(
                    tc.hit, tc.start_x, tc.start_y, tc.last_x, tc.last_y
                )
            return
        # Table move handle: park the icon and hand the drop to the host
        # (only if it was actually dragged - a click on the handle is a no-op),
        # then let hover re-arm it at the new geometry.
        tm = self._table_move
        if tm is not None:
            self._table_move = None
            if deps.set_table_move_handle is not None:
                deps.set_table_move_handle(None)
            if tm.moved and deps.end_table_move is not None:
                deps.end_table_move(tm.hit.table_id, tm.page_index, tm.last_y)
            return
        # Table grip resize: commit the drop (only if the grip was actually
        # dragged - a click on a boundary is a no-op), then park the guide for
        # hover to re-arm at the new geometry.
        col_bd, row_bd = self._col_drag, self._row_drag
        self._col_drag = None
        self._row_drag = None
        if col_bd is not None:
            deps.set_column_guide(None)
            if col_bd.moved and isinstance(col_bd.hit, ColumnBoundaryHit):
                if deps.end_column_drag is not None:
                    deps.end_column_drag(col_bd.hit, col_bd.last_x)
            return
        if row_bd is not None:
            deps.set_row_guide(None)
            if row_bd.moved and isinstance(row_bd.hit, RowBoundaryHit):
                if deps.end_row_drag is not None:
                    deps.end_row_drag(row_bd.hit, row_bd.last_y)
            return
        od = self._object_drag
        if od is not None:
            if od.moved:
                # Retire the overlay ghost, then commit the whole drag as ONE
                # undoable op (mirrors the resize commit). No transient revert
                # is needed - the model was never touched during the drag.
                if self._deps.end_object_move_preview is not None:
                    self._deps.end_object_move_preview()
                if od.duplicate and self._deps.duplicate_object_at is not None:
                    self._deps.duplicate_object_at(od.block_id, od.last_x, od.last_y)
                else:
                    self._deps.apply_object_move(od.block_id, od.last_x, od.last_y, False)
            self._object_drag = None
            self._stop_auto_scroll()
        self._drag = None
        self._stop_auto_scroll()

    # ---- touch/pen: open the soft keyboard in a trusted gesture ----------

    def on_pointer_down(self, ev: PointerEventLike) -> None:
        if ev.pointer_type == "mouse":
            return
        self._touch_count += 1
        if self._touch_count == 1:
            self._touch_tap = _TouchTap(x=ev.client_x, y=ev.client_y, multi=False)
        elif self._touch_tap is not None:
            self._touch_tap.multi = True  # a 2nd finger → pinch, not a tap

    def on_pointer_up(self, ev: PointerEventLike) -> None:
        """
        for a clean single-finger tap, so pinch-zoom and scroll never pop the
        keyboard (caret placement still rides the synthesized mouse path)."""
        if ev.pointer_type == "mouse":
            return
        self._touch_count = max(0, self._touch_count - 1)
        if self._touch_count != 0:
            return  # wait until every finger lifts
        tap = self._touch_tap
        self._touch_tap = None
        if tap is None or tap.multi:
            return  # was a pinch / multi-touch
        if math.hypot(ev.client_x - tap.x, ev.client_y - tap.y) > 10:
            return  # a drag/scroll
        self._deps.focus_proxy()

    def on_pointer_cancel(self, ev: PointerEventLike) -> None:
        if ev.pointer_type == "mouse":
            return
        self._touch_count = max(0, self._touch_count - 1)
        if self._touch_count == 0:
            self._touch_tap = None

    # ---- hover affordances ----------------------------------------------

    def _is_toc_entry_at(self, pt: PagePoint) -> bool:
        pos = hit_test(self._deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())
        if pos is None:
            return False
        block = block_by_id(self._deps.get_doc(), pos.block_id)
        return block is not None and block.style.toc_entry is not None

    def cancel_drag(self) -> None:
        """Abort any active pointer drag session without committing a move."""
        self._drag = None
        self._col_drag = None
        self._row_drag = None
        self._table_move = None
        self._table_corner = None
        self._stop_auto_scroll()

    def on_hover_leave(self) -> None:
        self._hover_event = None  # a queued hover must not re-apply after leave
        if (
            self._drag is None
            and self._col_drag is None
            and self._row_drag is None
            and self._table_move is None
            and self._table_corner is None
        ):
            self._deps.set_column_guide(None)
            self._deps.set_row_guide(None)
            if self._deps.set_table_move_handle is not None:
                self._deps.set_table_move_handle(None)

    def on_hover_move(self, ev: MouseEventLike) -> None:
        """
        can fire several times per frame - coalesce to at most one probe pass
        per animation frame, on the latest pointer position."""
        self._hover_event = ev
        if self._hover_frame is not None:
            return

        def frame() -> None:
            self._hover_frame = None
            if self._hover_event is not None:
                self._process_hover_move(self._hover_event)

        self._hover_frame = self._deps.schedule_frame(frame)

    def _process_hover_move(self, ev: MouseEventLike) -> None:
        deps = self._deps
        container = self._container
        if (
            self._drag is not None
            or self._col_drag is not None
            or self._row_drag is not None
            or self._table_move is not None
            or self._table_corner is not None
        ):
            return  # during a drag the controller owns the guides, not hover
        if container.is_painter_armed():
            container.set_cursor("copy")  # format painter armed
            return
        # An interactive decoration is the topmost overlay - a pointer cursor.
        if deps.decoration_at(ev.client_x, ev.client_y) is not None:
            deps.set_column_guide(None)
            deps.set_row_guide(None)
            if deps.set_table_move_handle is not None:
                deps.set_table_move_handle(None)
            container.set_cursor("pointer")
            return
        pt = deps.client_to_page(ev.client_x, ev.client_y)
        in_body = pt is not None and deps.get_story() is None
        col_hit = (
            hit_test_column_boundary(deps.get_tree(), pt.page_index, pt.x, pt.y)
            if in_body and pt is not None
            else None
        )
        # Columns win at a cell corner (tested first), so only probe rows clear
        # of one.
        row_hit = (
            hit_test_row_boundary(deps.get_tree(), pt.page_index, pt.x, pt.y)
            if in_body and col_hit is None and pt is not None
            else None
        )
        # A bottom CORNER (the diagonal resize affordance) wears its own
        # cursor and parks the icon on the corner. Probed AFTER the grips -
        # they keep the borders they already claimed - and before the move
        # affordance, whose table-wide rect it sits inside.
        corner_hit = (
            hit_test_table_corner(deps.get_tree(), pt.page_index, pt.x, pt.y)
            if in_body and col_hit is None and row_hit is None and pt is not None
            else None
        )
        # The move handle's VISIBILITY is the whole table: OOXML keeps the icon
        # findable while the pointer rests anywhere over the block (the
        # affordance), so a user sees the thing to grab instead of hunting the
        # one pixel it lives on. The PRESS stays corner-quad-only (on_mouse_down
        # still probes hit_test_table_move_handle), so a click in a cell keeps
        # placing a caret.
        affordance = (
            table_move_affordance(deps.get_tree(), pt.page_index, pt.x, pt.y)
            if in_body
            and col_hit is None
            and row_hit is None
            and corner_hit is None
            and pt is not None
            else None
        )
        # The quad itself still owns the move CURSOR: over cell text the
        # I-beam must survive even though the icon is visible there.
        mv_hit = (
            hit_test_table_move_handle(deps.get_tree(), pt.page_index, pt.x, pt.y)
            if affordance is not None and pt is not None
            else None
        )
        hit = col_hit or row_hit
        href = (
            link_at(deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope())
            if not hit and pt is not None
            else None
        )
        # Paint a highlight on the boundary the pointer can grab.
        deps.set_column_guide(
            ColumnGuide(
                page_index=col_hit.page_index,
                x=col_hit.x,
                y=col_hit.table_y,
                height=col_hit.table_height,
            )
            if col_hit is not None
            else None
        )
        deps.set_row_guide(
            RowGuide(
                page_index=row_hit.page_index,
                y=row_hit.y,
                x=row_hit.table_x,
                width=row_hit.table_width,
            )
            if row_hit is not None
            else None
        )
        if deps.set_table_move_handle is not None:
            if corner_hit is not None:
                deps.set_table_move_handle(
                    _move_handle_at(
                        corner_hit.page_index,
                        corner_hit.x,
                        corner_hit.y,
                        cursor="nesw-resize"
                        if corner_hit.corner == "start"
                        else "nwse-resize",
                    )
                )
            elif affordance is not None:
                deps.set_table_move_handle(
                    _move_handle_at(affordance.page_index, affordance.x, affordance.y)
                )
            else:
                deps.set_table_move_handle(None)
        # A TOC entry is Ctrl-clickable even with no run link.
        over_toc = (
            self._is_toc_entry_at(pt) if not hit and not href and pt is not None else False
        )
        # Over an image, swap the I-beam for an object cursor.
        obj_cursor: str | None = None
        if (
            not hit
            and not href
            and not over_toc
            and pt is not None
            and pt.inside
            and deps.get_story() is None
        ):
            oh = hit_test_selectable_object(
                deps.get_tree(), pt.page_index, pt.x, pt.y, self._scope()
            )
            if oh is not None:
                obj_cursor = (
                    "move" if self._movable_object(oh.block_id) is not None else "default"
                )
        if col_hit is not None:
            container.set_cursor("col-resize")
        elif row_hit is not None:
            container.set_cursor("row-resize")
        elif corner_hit is not None:
            # The corner's own diagonal pointer (Qt spells the two diagonals
            container.set_cursor(
                "nesw-resize" if corner_hit.corner == "start" else "nwse-resize"
            )
        elif mv_hit is not None:
            container.set_cursor("move")  # the corner icon: OOXML's move pointer
        elif href or over_toc:
            container.set_cursor("pointer")
        else:
            container.set_cursor(obj_cursor or "text")
        if (container.get_title() or "") != (href or ""):
            container.set_title(href or "")

    # ---- keyboard --------------------------------------------------------

    def on_key_down(self, ev: KeyEventLike) -> None:
        deps = self._deps
        sel = deps.get_selection()
        tree = deps.get_tree()
        ctrl = ev.ctrl_key or ev.meta_key
        sc = self._scope()

        if ev.key == "Escape":
            # Editing a text box: Escape pops back to selecting the shape.
            if deps.get_active_shape_text():
                deps.exit_shape_text(True)
                ev.prevent_default()
                return
            if deps.has_selected_object():
                if deps.exit_object_to_caret is not None and deps.exit_object_to_caret(False):
                    ev.prevent_default()
                    return
                deps.select_object(None)
                ev.prevent_default()
                return
            if deps.get_story() is not None:
                deps.set_story(None)  # exit story mode, restoring the body selection
                ev.prevent_default()
                return
        if ev.key in ("Delete", "Backspace") and deps.has_selected_object():
            deps.delete_selected_object()
            ev.prevent_default()
            return
        # F6 (Shift+F6 backward): step keyboard focus into the object layer.
        if ev.key == "F6" and not ctrl and not ev.alt_key and not deps.get_active_shape_text():
            if deps.cycle_object_focus(ev.shift_key):
                ev.prevent_default()
                return
        # Enter on a selected shape carrying a text box enters it; on a chart,
        # diagram, image, or textless shape it drops a typing caret right after it.
        if ev.key == "Enter" and not ctrl and not ev.shift_key and deps.has_selected_object():
            if deps.enter_selected_shape_text():
                ev.prevent_default()
                return
            if deps.exit_object_to_caret is not None and deps.exit_object_to_caret(True):
                ev.prevent_default()
                return
        # Once in the object layer, Tab / Shift+Tab walk the objects.
        if ev.key == "Tab" and not ctrl and deps.has_selected_object():
            if deps.cycle_object_focus(ev.shift_key):
                ev.prevent_default()
                return
        if ev.key == "Tab" and not ctrl:
            if deps.on_tab(ev.shift_key):
                ev.prevent_default()
                return
        # !altKey: AltGr is Ctrl+Alt on Windows, so AltGr+A ('ą') must type its
        # character rather than select the document.
        if ctrl and not ev.alt_key and key_matches("a", ev):
            edges0 = document_edges(tree, sc)  # scoped: selects the band story
            if edges0 is not None:
                deps.set_selection(DocSelection(anchor=edges0.start, focus=edges0.end))
            ev.prevent_default()
            return
        # Arrow-nudge a selected object - BEFORE the text-navigation guard
        # (a selected object clears the text selection, so sel may be None).
        if deps.has_selected_object() and not ctrl and ev.key in _ARROW_DELTA:
            ux, uy = _ARROW_DELTA[ev.key]
            step = 10 if ev.shift_key else 1
            if deps.nudge_selected_object(ux * step, uy * step):
                ev.prevent_default()
                return
        if sel is None:
            return

        def collapse_to(which: Literal["min", "max"]) -> DocPosition:
            cmp = compare_positions(tree, sel.anchor, sel.focus, sc)
            low, high = (sel.anchor, sel.focus) if cmp <= 0 else (sel.focus, sel.anchor)
            return low if which == "min" else high

        key = ev.key
        if key in ("ArrowLeft", "ArrowRight"):
            dir_: Literal[-1, 1] = -1 if key == "ArrowLeft" else 1
            # A plain arrow on a non-collapsed selection collapses to its edge
            # without moving (OOXML/native); otherwise step from focus.
            if not ev.shift_key and not sel.is_collapsed and not ctrl:
                # Visual edge: in an RTL paragraph "min" (logical) is the right edge.
                focus_block = self._block_at(sel.focus.block_id)
                rtl = focus_block is not None and focus_block.style.direction == "rtl"
                left_edge: Literal["min", "max"] = "max" if rtl else "min"
                if dir_ == -1:
                    target = collapse_to(left_edge)
                else:
                    target = collapse_to("max" if left_edge == "min" else "min")
            else:
                target = self._move_horizontal_visual(sel.focus, dir_, ctrl)
            self._apply_move(target, ev.shift_key)
            ev.prevent_default()
            return
        if key in ("ArrowUp", "ArrowDown"):
            # Goal-X: captured lazily from the focus caret, REUSED for every
            # consecutive vertical move, and dropped by any other move.
            if sel.goal_x is not None:
                goal_x = sel.goal_x
            else:
                focus_rect = caret_rect(tree, sel.focus, sc)
                goal_x = focus_rect.x if focus_rect is not None else 0.0
            nxt = position_in_table_column(
                tree,
                sel.focus,
                "up" if key == "ArrowUp" else "down",
                goal_x,
                sc,
            )
            if nxt is None:
                # (solidwriting.layout.geometry): inside a table the caret
                # walks the COLUMN (exiting at the first/last row onto the
                # line before/after the table); outside a table - or when the
                # cell run can't be ordered (back-to-back tables) - this
                nxt = position_on_adjacent_line(
                    tree,
                    sel.focus,
                    "up" if key == "ArrowUp" else "down",
                    goal_x,
                    sc,
                )
            if nxt is not None:
                self._apply_move(nxt, ev.shift_key, goal_x)
            ev.prevent_default()
            return
        if key in ("Home", "End"):
            if ctrl:
                edges1 = document_edges(tree, sc)
                if edges1 is not None:
                    self._apply_move(
                        edges1.start if key == "Home" else edges1.end, ev.shift_key
                    )
            else:
                edges2 = line_edges(tree, sel.focus, sc)
                if edges2 is not None:
                    self._apply_move(
                        edges2.home if key == "Home" else edges2.end, ev.shift_key
                    )
            ev.prevent_default()
            return

    # ---- copy / cut (text/html + text/plain flavors) ----------------------

    def _write_selection_to_clipboard(self, ev: ClipboardEventLike) -> bool:
        deps = self._deps
        # A rectangular cell selection serializes the whole grid rectangle
        # ahead of any (stale) text selection.
        cell = deps.get_cell_selection()
        if cell is not None:
            found = find_table_by_id(deps.get_doc(), cell.table_id)
            if found is not None:
                try:
                    flavors = table_rect_to_clipboard(
                        found.table,
                        GridRect(
                            r0=cell.anchor.row,
                            c0=cell.anchor.col,
                            r1=cell.focus.row,
                            c1=cell.focus.col,
                        ),
                    )
                except UnsupportedClipboardContent:
                    ev.prevent_default()
                    return False
                ev.set_data("text/html", flavors.html)
                ev.set_data("text/plain", flavors.text)
                ev.prevent_default()
                return True
        sel = deps.get_selection()
        if sel is None or sel.is_collapsed:
            return False
        cmp = compare_positions(deps.get_tree(), sel.anchor, sel.focus, self._scope())
        frm, to = (sel.anchor, sel.focus) if cmp <= 0 else (sel.focus, sel.anchor)
        # The payload builder tolerates a range that starts or ends on a block
        # without a paragraph form (an image, for example) by copying whole
        # blocks, so Select-All on such a document not raises.
        try:
            payload = clipboard_payload_for(deps.get_doc(), frm, to)
        except UnsupportedClipboardContent:
            ev.prevent_default()
            return False
        if payload is None:
            return False
        ev.set_data("text/html", payload.html)
        ev.set_data("text/plain", payload.text)
        ev.prevent_default()
        return True

    def on_copy(self, ev: ClipboardEventLike) -> None:
        self._write_selection_to_clipboard(ev)

    def on_cut(self, ev: ClipboardEventLike) -> None:
        if self._write_selection_to_clipboard(ev):
            self._deps.on_delete_selection()

    def destroy(self) -> None:
        self._stop_auto_scroll()
        if self._hover_frame is not None:
            self._deps.cancel_frame(self._hover_frame)
            self._hover_frame = None


def create_selection_controller(deps: SelectionControllerDeps) -> SelectionController:
    return SelectionController(deps)

