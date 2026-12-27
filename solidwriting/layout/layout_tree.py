# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Positioned geometry produced by the layout engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from unified_libs.math.layout.math_box import MathBox

from solidwriting.model.document import (
    BandContainer,
    CellBorders,
    CharStyle,
    ImageCrop,
    PageBorders,
    PageMargins,
    ParaBorders,
    ShapeFill,
    ShapePath,
    ShapePreset,
    ShapeStroke,
    TabLeader,
)

__all__ = [
    "BlockMarker",
    "CellRotation",
    "ClipRect",
    "InlineFragment",
    "LayoutTree",
    "LineBox",
    "LineLeader",
    "LineNumberLabel",
    "Page",
    "ParaDecor",
    "PlacedBlock",
    "PlacedCustom",
    "PlacedEquation",
    "PlacedImage",
    "PlacedShape",
    "PlacedTable",
    "PlacedTableCell",
    "PlacedTableRow",
    "ShapeChild",
    "ShapeText",
    "TabArrow",
    "TocDecor",
]


@dataclass(frozen=True, slots=True)
class ClipRect:
    """A rectangle in block/page coordinates.

    PlacedTableCell.contentClip (inline ``{ x, y, width, height }``).
    """

    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class LineLeader:
    """Tab leader (dot/dash/underscore fill) in the gap a tab opened.

    ``{ x1, x2, kind, color, font_size }``. x is block-relative (alignment
    already applied); paint draws on the baseline.
    """

    x1: float
    x2: float
    kind: TabLeader
    color: str
    font_size_px: float


@dataclass(frozen=True, slots=True)
class TabArrow:
    """Tab gap marker for the formatting-marks overlay.

    ``{ x1, x2 }``). Block-relative, alignment applied.
    """

    x1: float
    x2: float


@dataclass(frozen=True, slots=True)
class InlineFragment:
    """A same-styled slice of text placed on a line. One ctx.fill_text call each.

    Per-cluster advances for caret math are computed lazily and cached per
    fragment - most fragments are never hit-tested. start/end are UTF-16
    offsets into the paragraph text.
    """

    block_id: str
    start_offset: int
    end_offset: int
    text: str
    style: CharStyle
    x: float
    width: float
    #: Justification: extra px per U+0020 (paint via ctx.word_spacing). Absent on
    #: non-justified lines.
    word_spacing_px: float | None = None
    #: Present only when whitespace inside this fragment was collapsed;
    #: offset_map[local_index] maps to the model offset delta from
    #: start_offset (length len(text) + 1). None means identity.
    offset_map: tuple[int, ...] | None = None
    #: Bidi embedding level (UAX#9). Even = LTR, odd = RTL. None (treated as 0)
    #: on the LTR fast path.
    level: int | None = None
    #: Inline equation: this fragment is a single U+FFFC that paints as the
    #: typeset math box instead of text. width is the box width; box glyphs/rules
    #: are relative to the line baseline.
    equation: MathBox | None = None


@dataclass(frozen=True, slots=True)
class LineBox:

    #: top, relative to the placed block
    y: float
    height: float
    ascent: float
    fragments: tuple[InlineFragment, ...]
    #: Caret offset a fragment-less line represents (empty paragraph: 0; empty
    #: soft-break segment: the segment's start offset). Geometry indexes it.
    empty_offset: int | None = None
    #: Tab leaders to paint in the gap a tab opened.
    leaders: tuple[LineLeader, ...] | None = None
    #: Tab gaps for the "→" marks overlay (independent of ``leaders``).
    tab_arrows: tuple[TabArrow, ...] | None = None
    #: This line is the FINAL line of its paragraph → draw a pilcrow (¶) after it.
    paragraph_end: bool | None = None
    #: This line ends with a manual line break (soft return) → draw "↵" after it.
    line_break: bool | None = None


@dataclass(frozen=True, slots=True)
class BlockMarker:
    """List marker ("•", "3.", "b)") - paint-only, never measured.

    ``{ text, style, x }``), drawn in the hanging indent on the first line.
    """

    text: str
    style: CharStyle
    x: float


@dataclass(frozen=True, slots=True)
class TocDecor:
    """TOC entry decoration - paint-only, resolved in an engine post-pass.

    ``{ numText, numX, lineIndex, style, targetId }``). The target's page number
    right-aligned at num_x with a dot leader, on line ``line_index``;
    ``target_id`` is the heading block this entry points at.
    """

    num_text: str
    num_x: float
    line_index: int
    style: CharStyle
    target_id: str
    #: Period glyphs filling the tab leader between the entry text and
    #: ``num_x`` (OOXML draws leaders as period characters, not a dashed rule).
    leader_text: str = ""


@dataclass(frozen=True, slots=True)
class ParaDecor:
    """Paragraph shading fill + border box (OOXML w:shd / w:pBdr).

    ``{ shading?, borders?, width, height, pad? }``), painted behind the text.
    width/height are the box extent for THIS placed chunk; x/y come from the
    block. pad expands the box outward; top_pad and bottom_pad override the
    vertical expansion when adjoining boxes meet.
    """

    width: float
    height: float
    shading: str | None = None
    borders: ParaBorders | None = None
    pad: float | None = None
    top_pad: float | None = None
    bottom_pad: float | None = None


@dataclass(frozen=True, slots=True)
class PlacedImage:

    src: str
    width: float
    height: float
    #: Clip rect (block-absolute) for object-fit:cover. None = no clip.
    clip: ClipRect | None = None
    #: Source crop insets (ImageBlock.crop, OOXML a:srcRect) as 0..1 fractions.
    #: None = none.
    crop: ImageCrop | None = None
    #: Clockwise rotation in degrees; the painters rotate about the box center.
    rotation: float | None = None
    #: Behind-text anchored image: painted under the text, ignored by hit-testing.
    behind: bool | None = None
    #: In-front-of-text anchored image: painted ABOVE the text layer.
    front: bool | None = None
    #: Stacking order within the behind/front layer (ImageBlock.anchor.z).
    z: int | None = None


@dataclass(frozen=True, slots=True)
class PlacedEquation:
    """A placed display equation - the typeset math box plus its baseline.

    draw ``box.glyphs``/``box.rules`` at (blockX + glyph.x, blockY + baseline +
    glyph.y).
    """

    box: MathBox
    width: float
    height: float
    #: Baseline offset from the placed block's top (= box.ascent).
    baseline: float


@dataclass(frozen=True, slots=True)
class PlacedCustom:
    """A placed embedder custom block (see registerBlockType).

    + atomic: painted by the registered type's paint() within its box; carries no
    lines.
    """

    custom_type: str
    data: Any
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class ShapeText:
    """Text box body laid out as a nested paragraph sub-flow in LOCAL coords.

    ``{ blocks, offsetX, offsetY, overflow? }``). blocks sit at (0,0)-relative
    coords; painters translate by (blockX + offsetX, blockY + offsetY), then
    paint and clip to the box. overflow is True when the laid-out text is taller
    than the box (clipped). None = no text box.
    """

    blocks: tuple[PlacedBlock, ...]
    offset_x: float
    offset_y: float
    overflow: bool | None = None


@dataclass(frozen=True, slots=True)
class ShapeChild:
    """A group member already mapped through the group transform.

    ``{ x, y, shape }``): x/y is the child's top-left offset within the parent
    box; nested groups carry their own children recursively.
    """

    x: float
    y: float
    shape: PlacedShape


@dataclass(frozen=True, slots=True)
class PlacedShape:
    """A placed drawing shape - preset geometry + resolved fill/stroke + box.

    selectable and resizable like an image. (Python field order puts the
    required preset/width/height first - see the module docstring.)
    """

    preset: ShapePreset
    width: float
    height: float
    #: Freeform custom geometry (ShapeBlock.geometry.custom); when present the
    #: painters trace this path instead of the preset.
    custom: ShapePath | None = None
    fill: ShapeFill | None = None
    stroke: ShapeStroke | None = None
    #: Clockwise rotation in degrees; painters rotate about the box center.
    rotation: float | None = None
    #: Editable/read-only nested paragraph sub-flow (wps:txbx, ).
    text: ShapeText | None = None
    #: Group container (ShapeBlock.group / OOXML wpg:wgp, ). When
    #: present the painters draw the children and skip the container's own
    #: preset path. None = an ordinary preset/text shape.
    children: tuple[ShapeChild, ...] | None = None
    #: Behind-text anchored shape: painted under the text.
    behind: bool | None = None
    #: In-front-of-text anchored shape: painted ABOVE the text layer.
    front: bool | None = None
    #: Stacking order within the behind/front layer (ShapeBlock.anchor.z).
    z: int | None = None
    #: Source for a plain stretch picture fill; other fill modes stay unpainted.
    fill_image_src: str | None = None
    fill_image_stretch: bool = False
    #: Verbatim ``<a:gradFill>`` / ``<a:pattFill>`` for gradient/pattern painting.
    fill_extra_xml: str | None = None
    #: Verbatim ``<a:effectLst>`` for outer drop-shadow painting.
    effect_extra_xml: str | None = None


@dataclass(frozen=True, slots=True)
class CellRotation:
    """Vertical-text frame for a table cell (OOXML w:textDirection).

    ``{ angle, originX, originY }``). paint/geometry map blocks to the page by
    translate(originX, originY) then rotate(angle). angle = +π/2 (tbRl) or
    −π/2 (btLr). None = horizontal text (the common case).
    """

    angle: float
    origin_x: float
    origin_y: float


@dataclass(frozen=True, slots=True)
class PlacedTableCell:

    # absolute page coords for everything in tables
    x: float
    y: float
    width: float
    height: float
    #: Grid origin of this (possibly merged) cell - top row / left column in the
    #: table grid; hit-testing anchors drags here across colSpan/rowSpan.
    origin_row: int
    origin_col: int
    #: Cell paragraphs as regular PlacedBlocks - geometry indexes them, so
    #: click/caret/selection/typing work in cells with zero special cases.
    blocks: tuple[PlacedBlock, ...]
    shading: str | None = None
    #: Resolved per-edge borders; None = renderer's default light grid.
    borders: CellBorders | None = None
    #: Inner content box (absolute coords) the renderer clips cell content to.
    content_clip: ClipRect | None = None
    #: Vertical text placement frame (blocks are in the LOCAL pre-rotation frame).
    rotation: CellRotation | None = None


@dataclass(frozen=True, slots=True)
class PlacedTableRow:

    y: float
    height: float
    cells: tuple[PlacedTableCell, ...]


@dataclass(frozen=True, slots=True)
class PlacedTable:

    x: float
    y: float
    width: float
    height: float
    rows: tuple[PlacedTableRow, ...]
    #: Per-column widths - column boundary hit-testing reads these. Always in
    #: MODEL order (col 0 first), even when bidiVisual mirrors the layout.
    col_widths: tuple[float, ...]
    #: w:bidiVisual - the grid paints right-to-left (model col 0 at the right).
    bidi_visual: bool | None = None


@dataclass(frozen=True, slots=True)
class PlacedBlock:

    block_id: str
    # content-box position on the page
    x: float
    y: float
    #: For paragraphs split across pages: which line range of the block lives here.
    first_line_index: int
    lines: tuple[LineBox, ...]
    marker: BlockMarker | None = None
    toc: TocDecor | None = None
    #: Present when this placed block is an image / table / equation / custom /
    #: shape block (lines stays empty).
    image: PlacedImage | None = None
    table: PlacedTable | None = None
    equation: PlacedEquation | None = None
    custom: PlacedCustom | None = None
    shape: PlacedShape | None = None
    para_decor: ParaDecor | None = None
    #: True paragraph-text length in UTF-16 units. The painted ``lines`` trim a
    #: paragraph-final whitespace run (rich_inline collapses it into a gap that
    #: never materialises at paragraph end), so the last fragment's ``end_offset``
    #: can be SHORT of the model length. The caret must still be able to advance
    #: to the true end (typing a trailing space moves the cursor), so
    #: ``caret_rect`` clamps a caret offset to THIS value instead of the painted
    #: ``end_offset``. ``0`` = unknown (synthetic/test trees) → the old
    #: painted-``end_offset`` clamp applies.
    text_len: int = 0
    #: Hidden model runs remain in the offset space but have zero visual width.
    hidden_ranges: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True)
class LineNumberLabel:
    """Margin line-number label (w:lnNumType) - paint-only, page coords.

    ``{ x, baseline, text, style }``). Present only on pages whose section
    enables line numbering.
    """

    x: float
    baseline: float
    text: str
    style: CharStyle


@dataclass(frozen=True, slots=True)
class Page:

    index: int
    #: Displayed page number (honors section pageNumberStart). Differs from
    #: ``index`` when a section restarts numbering.
    number: int
    blocks: tuple[PlacedBlock, ...]
    #: Per-page dimensions - sections can change page size/margins mid-document,
    #: so paint and hit-testing must read THESE, not the tree-level defaults.
    width_px: float
    height_px: float
    margin_px: PageMargins
    #: The body's content box edges - differ from the margins when a tall
    #: header/footer pushes the body (band-edit boundary + band hit regions).
    content_top_px: float
    content_bottom_px: float
    #: w:background page fill ("#rrggbb"); None = white.
    page_color_hex: str | None = None
    #: w:pgBorders page border box; None = no border.
    page_borders: PageBorders | None = None
    #: X positions (page coords) of column separator lines; None = none.
    column_separators_x: tuple[float, ...] | None = None
    #: Footnote separator rule (present only on pages carrying notes).
    footnote_rule_y: float | None = None
    #: Endnote separator rule (present only on the page where endnotes begin).
    endnote_rule_y: float | None = None
    #: Margin line numbers, already positioned in page coords.
    line_numbers: tuple[LineNumberLabel, ...] | None = None
    #: Margin-band stories, already positioned in page coords. Read-only: the
    #: geometry index deliberately skips them (no caret/selection in bands yet).
    header: tuple[PlacedBlock, ...] | None = None
    footer: tuple[PlacedBlock, ...] | None = None
    #: WHICH model container produced each band on this page (first/even variants
    #: override the default) - story-edit nav reads the source list.
    header_source: BandContainer | None = None
    footer_source: BandContainer | None = None


@dataclass(frozen=True, slots=True, weakref_slot=True)
class LayoutTree:

    pages: tuple[Page, ...]
    #: Dimensions of the FINAL section (``doc.section``) - defaults/fallbacks
    #: only; per-page truth lives on each Page.
    page_width_px: float
    page_height_px: float
    margin_px: PageMargins
    #: Order-sensitive digest of every ``(width_px, height_px)`` in ``pages``
    #: (see the engine's ``_dims_rev``). The paint layer uses it to answer
    #: "did any page's size change?" in O(1): comparing a stored 64k-page tree
    #: against a partial tree otherwise walked all 64k pages on every publish
    #: (3.5M float comparisons / ~0.4s inside a profiled page-count pass).
    #: ``None`` (default) = unknown, so consumers keep the per-page scan.
    #: Derived cache, NOT tree identity - excluded from ``==`` (a page-cache
    #: round trip restores pages without it and must still compare equal).
    dims_rev: int | None = field(default=None, compare=False)
