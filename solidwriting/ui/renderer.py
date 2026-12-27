# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Paint a page's layout tree into a paint surface."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields, is_dataclass, replace
from typing import Any, Literal, Protocol

from unified_libs.unicode_text.utf16 import u16_slice

from solidwriting.layout.block_registry import CustomBlockBox, get_block_type
from solidwriting.layout.clones import MATH_FONT_FAMILY, char_style_to_font
from solidwriting.layout.geometry import Rect, cluster_paint_spans, space_mark_xs
from solidwriting.layout.layout_tree import (
    LineBox,
    Page,
    PlacedBlock,
    PlacedImage,
    PlacedShape,
    PlacedTableCell,
)
from solidwriting.layout.metrics import measure_context_is_deterministic, measure_text_width
from solidwriting.layout.paint_math import (
    PaintSurface,
    paint_math_box_canvas,
    paint_math_box_canvas_raw,
)
from solidwriting.layout.paint_style import (
    FOOTNOTE_RULE_WIDTH_FRACTION,
    MATH_TEXT_COLOR,
    SUB_SUPER_SCALE,
    UNDERLINE_OFFSET_PX,
    BulletShape,
    RunPaint,
    bullet_shape_for,
    cell_border_dash,
    cell_border_width,
    decoration_thickness,
    double_border_gap,
    double_strike_offsets,
    double_underline_gap,
    leader_dash,
    leader_width,
    normalize_link_blue,
    page_border_segments,
    para_decor_box,
    resolve_shape_paint,
    run_paint,
    run_vertical_shift,
    strike_offset,
    underline_plan,
    underline_wave_points,
    width_scale,
)
from solidwriting.layout.ruby import parse_ruby_xml
from solidwriting.layout.shape_effects import (
    ParsedGradientFill,
    ParsedPatternFill,
    gradient_endpoints,
    parse_shape_effect_xml,
    parse_shape_fill_xml,
    pattern_lines,
)
from solidwriting.model.document import (
    CellBorder,
    CharStyle,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
    ShapePreset,
    Watermark,
)
from solidwriting.model.guides import (
    ColumnGuide,
    RowGuide,
    TableMoveGhost,
    TableMoveHandle,
)
from solidwriting.ui.decorations import (
    BADGE_DOT_RADIUS,
    BADGE_HEIGHT,
    EMPTY_DECORATIONS,
    ResolvedDecorations,
)
from solidwriting.ui.theme import DEFAULT_THEME, ResolvedTheme

__all__ = [
    "ADORNMENT_LABEL_FONT",
    "ADORNMENT_LABEL_OFFSET_X",
    "ADORNMENT_LABEL_OFFSET_Y",
    "ADORNMENT_LABEL_PAD_X",
    "ADORNMENT_TAB_H",
    "ColumnGuide",
    "EMPTY_REVIEW_DECOS",
    "ImageResolver",
    "PIN_OFFSET_PX",
    "PIN_RADIUS_PX",
    "PaintImage",
    "PaintInputs",
    "PaintMemos",
    "ReviewDecoBox",
    "ReviewDecorations",
    "ReviewPin",
    "RowGuide",
    "SELECTION_DIFF_ALPHA",
    "SELECTION_DIFF_COLOR",
    "TableMoveGhost",
    "TableMoveHandle",
    "AdornLayer",
    "draw_debug_overlays",
    "paint_block",
    "paint_bullet_shape",
    "paint_cell_borders",
    "paint_cell_fills",
    "paint_formatting_marks",
    "paint_inputs_equal",
    "paint_page",
    "paint_page_borders",
    "paint_para_fills",
    "paint_placed_shape",
    "paint_shape_canvas",
    "paint_shape_text_overflow",
    "paint_underline",
    "pages_of",
    "run_paint_for",
    "stroke_cell_edge",
    "trace_custom_path",
    "trace_shape_path",
]

_log = logging.getLogger(__name__)

# --- paint constants ------------------------------
# Selection is painted with a "difference" blend over a dark-gray source at
# partial alpha: adapts to whatever is beneath it.
SELECTION_DIFF_COLOR: str = "rgb(64, 64, 64)"
SELECTION_DIFF_ALPHA: float = 0.5

# Content-control / field adornment chrome shared geometry.
ADORNMENT_TAB_H: float = 15
ADORNMENT_LABEL_FONT: str = "10px Arial"
#: Horizontal padding added to the measured label width for the tab box.
ADORNMENT_LABEL_PAD_X: float = 10
#: Label baseline insets within the tab: +x from the tab left, +y from its top.
ADORNMENT_LABEL_OFFSET_X: float = 5
ADORNMENT_LABEL_OFFSET_Y: float = 11

# Review comment pin (right-margin marker) - shared with hit-testing so
# the painted disc and the pin hit-test stay aligned.
PIN_RADIUS_PX: float = 5
PIN_OFFSET_PX: float = 6


# --- paint input records ----------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ReviewDecoBox(Rect):
    """A colored rect for review overlays (page-local).

    """

    color: str


@dataclass(frozen=True, slots=True)
class ReviewPin:
    """A comment marker drawn in the right margin; ``thread_id`` drives
    hit-testing."""

    page_index: int
    x: float
    y: float
    color: str
    thread_id: str
    resolved: bool


@dataclass(frozen=True, slots=True)
class ReviewDecorations:
    """Paint-only review decorations (metric-neutral: repaint, never relayout).

    """

    comments: tuple[ReviewDecoBox, ...] = ()
    inserts: tuple[ReviewDecoBox, ...] = ()
    deletes: tuple[ReviewDecoBox, ...] = ()
    change_bars: tuple[ReviewDecoBox, ...] = ()
    pins: tuple[ReviewPin, ...] = ()


EMPTY_REVIEW_DECOS: ReviewDecorations = ReviewDecorations()


@dataclass(frozen=True, slots=True)
class AdornLayer:
    """One adornment (SDT frame layer / field / inspector) as page-local rects
    plus its tab label.
    inline ``{ rects: Rect[]; label: string }``. The SDT stack is an
    ordered OUTER→INNER list of these."""

    rects: tuple[Rect, ...]
    label: str




class PaintImage(Protocol):
    """The bitmap subset paint reads from a resolved image.

    Only ``complete`` and ``natural_width`` matter for the draw decision;
    ``natural_height`` completes the record for the crop math."""

    complete: bool
    natural_width: float
    natural_height: float


#: image that hasn't loaded.
ImageResolver = Callable[[str], "PaintImage | None"]


@dataclass
class PaintMemos:
    """Per-paint-layer memo tables."""

    run_paint: dict[CharStyle, RunPaint] = field(default_factory=dict)
    fonts: dict[CharStyle, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class PaintInputs:

    #: Resolved color theme.
    theme: ResolvedTheme = DEFAULT_THEME
    scale: float = 1.0
    #: Precomputed highlight rectangles.
    search_rects: tuple[Rect, ...] = ()
    #: Precomputed selection rectangles.
    selection_rects: tuple[Rect, ...] = ()
    #: Track-changes + comment overlays - steps 8 and 15.
    review: ReviewDecorations = EMPTY_REVIEW_DECOS
    #: Embedder custom decorations (already resolved to page-local geometry) -
    #: steps 8 and 16.
    decorations: ResolvedDecorations = EMPTY_DECORATIONS
    #: Content-control frames, OUTER→INNER (empty/None clears) - step 9.
    sdt_adorn: tuple[AdornLayer, ...] | None = None
    #: Inline/block FIELD focus adornment - step 9.
    field_adorn: AdornLayer | None = None
    #: Develop-mode inspector highlight (painted ABOVE sdt/field) - step 9.
    inspector_adorn: AdornLayer | None = None
    #: Develop-mode layout overlay categories (blocks, line boxes, fragments,
    #: baselines, margins, cells, page info).
    debug_overlays: frozenset[str] = frozenset()
    #: Story-edit affordance: dim the body, dash the band boundary - step 17.
    band_edit_mode: Literal["header", "footer"] | None = None
    #: Band hover affordance (band, page_index) painted across full paper width.
    hovered_band: tuple[Literal["header", "footer"], int] | None = None
    #: Column-resize hover guide - step 18.
    col_guide: ColumnGuide | None = None
    #: Row-resize hover guide - step 18.
    row_guide: RowGuide | None = None
    #: Table move handle (the corner icon + its drag ghost).
    table_move_handle: TableMoveHandle | None = None
    #: Drawing-grid overlay, presentational only.
    show_grid: bool = False
    grid_spacing_px: float = 24.0
    #: Non-printing formatting marks overlay.
    show_formatting_marks: bool = False
    #: Document-wide text watermark (Design > Watermark).
    watermark: Watermark | None = None
    image_resolver: ImageResolver | None = None
    #: Memo tables for run painting and character-style fonts.
    memos: PaintMemos = field(default_factory=PaintMemos)
    #: Resolution multiplier for temporary preview rasters (< 1 while a zoom
    #: or DPR transition paints its first frame; 1.0 is the crisp settle pass).
    raster_quality: float = 1.0
    #: Maximum page-raster pixel count (0 = unbounded). Page items clamp
    #: their backing QImage to this budget.
    max_raster_pixels: int = 0


# --- small helpers ----------------------------------------------------------


def _round(x: float) -> int:
    return math.floor(x + 0.5)


def _color_luminance(value: str) -> float | None:
    """Parse common CSS hex/rgb/named colors and return WCAG relative luminance."""
    raw = value.strip().lower()
    if raw in ("black", "windowtext"):
        return 0.0
    if raw == "white":
        return 1.0
    r = g = b = -1
    if raw.startswith("#"):
        h = raw[1:]
        if len(h) in (3, 4):
            try:
                r = int(h[0] * 2, 16)
                g = int(h[1] * 2, 16)
                b = int(h[2] * 2, 16)
            except ValueError:
                return None
        elif len(h) in (6, 8):
            try:
                r = int(h[0:2], 16)
                g = int(h[2:4], 16)
                b = int(h[4:6], 16)
            except ValueError:
                return None
    elif raw.startswith(("rgb(", "rgba(")) and raw.endswith(")"):
        parts = raw[raw.index("(") + 1 : -1].split(",")
        if len(parts) >= 3:
            try:
                r = max(0, min(255, int(float(parts[0].strip()))))
                g = max(0, min(255, int(float(parts[1].strip()))))
                b = max(0, min(255, int(float(parts[2].strip()))))
            except ValueError:
                return None
    if r < 0:
        return None
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def _remap_ink_for_paper(color: str, paper_ink: str) -> str:
    """Ensure dark text stays readable on dark screen paper (e.g. Dark Page mode)."""
    paper_lum = _color_luminance(paper_ink)
    color_lum = _color_luminance(color)
    if paper_lum is None or color_lum is None:
        return paper_ink if color.lower() in ("#000", "#000000", "black") else color
    if paper_lum >= 0.55 and color_lum < 0.28:
        return paper_ink
    if paper_lum <= 0.35 and color_lum > 0.85:
        return paper_ink
    return color


def run_paint_for(style: CharStyle, inputs: PaintInputs) -> RunPaint:
    """The memoized paint decision for one character style.

    The run's own style fully decides the paint; a hyperlink run still
    threads ``theme.external_link`` through the same helper.
    """
    key = style
    hit = inputs.memos.run_paint.get(key)
    if hit is None:
        hit = run_paint(style)
        inputs.memos.run_paint[key] = hit
    ink = inputs.theme.screen_paper_ink
    if ink is not None:
        remapped = _remap_ink_for_paper(hit.color, ink)
        if remapped != hit.color:
            return replace(hit, color=remapped, underline_color=style.underline_color or remapped)
    return hit


def _font_for(style: CharStyle, inputs: PaintInputs) -> str:
    """Return the cached font description for a character style."""
    fonts = inputs.memos.fonts
    hit = fonts.get(style)
    if hit is None:
        hit = char_style_to_font(style)
        fonts[style] = hit
    return hit


def _image_for(src: str, inputs: PaintInputs) -> PaintImage | None:
    """Resolve a bitmap for an image block.

    A missing or not-yet-loaded image fails the ``complete`` check and paints
    the placeholder. The host repaints when a bitmap arrives; resolution here
    is stateless per paint."""
    resolver = inputs.image_resolver
    return resolver(src) if resolver is not None else None


class _FontGate:
    """Avoid redundant ``ctx.font`` assignments within one text block.

    The paint surface parses a font string whenever ``font`` is assigned,
    even when the value is unchanged. Anything that sets ``ctx.font`` outside
    this gate (equation painting, formatting marks) must call ``reset``.
    """

    __slots__ = ("_ctx", "_cur")

    def __init__(self, ctx: PaintSurface) -> None:
        self._ctx = ctx
        self._cur: str | None = None

    def set(self, font: str) -> None:
        if font != self._cur:
            self._ctx.font = font
            self._cur = font

    def reset(self) -> None:
        self._cur = None


# primitive painters


def paint_bullet_shape(ctx: PaintSurface, shape: BulletShape, color: str) -> None:
    """Paint a default-bullet marker as a vector shape (disc / ring / square).

    """
    ctx.save()
    if shape.kind == "square":
        ctx.fill_style = color
        ctx.fill_rect(shape.x, shape.y, shape.size, shape.size)
    else:
        ctx.begin_path()
        ctx.arc(shape.cx, shape.cy, shape.r, 0, math.pi * 2)
        if shape.kind == "ring":
            ctx.line_width = shape.line_width
            ctx.stroke_style = color
            ctx.stroke()
        else:
            ctx.fill_style = color
            ctx.fill()
    ctx.restore()


def trace_shape_path(
    ctx: PaintSurface, preset: ShapePreset, x: float, y: float, w: float, h: float
) -> None:
    """Trace a preset geometry into ``ctx``'s current path within the given box.

    ``line`` draws the box diagonal (OOXML ``prst="line"``); unlisted presets
    fall back to a rectangle.
    """

    def poly(pts: list[tuple[float, float]]) -> None:
        ctx.move_to(pts[0][0], pts[0][1])
        for i in range(1, len(pts)):
            ctx.line_to(pts[i][0], pts[i][1])
        ctx.close_path()

    ctx.begin_path()
    if preset == "ellipse":
        ctx.ellipse(x + w / 2, y + h / 2, w / 2, h / 2, 0, 0, math.pi * 2)
        return
    if preset == "line":
        ctx.move_to(x, y)
        ctx.line_to(x + w, y + h)
        return
    if preset == "roundRect":
        r = min(w, h) * 0.18
        ctx.move_to(x + r, y)
        ctx.arc_to(x + w, y, x + w, y + h, r)
        ctx.arc_to(x + w, y + h, x, y + h, r)
        ctx.arc_to(x, y + h, x, y, r)
        ctx.arc_to(x, y, x + w, y, r)
        ctx.close_path()
        return
    if preset == "triangle":
        poly([(x + w / 2, y), (x + w, y + h), (x, y + h)])
        return
    if preset == "diamond":
        poly([(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)])
        return
    if preset == "rightArrow":
        head = min(0.4 * w, w)
        t = y + h * 0.25
        b = y + h * 0.75
        poly(
            [
                (x, t),
                (x + w - head, t),
                (x + w - head, y),
                (x + w, y + h / 2),
                (x + w - head, y + h),
                (x + w - head, b),
                (x, b),
            ]
        )
        return
    if preset == "leftArrow":
        head = min(0.4 * w, w)
        t = y + h * 0.25
        b = y + h * 0.75
        poly(
            [
                (x + w, t),
                (x + head, t),
                (x + head, y),
                (x, y + h / 2),
                (x + head, y + h),
                (x + head, b),
                (x + w, b),
            ]
        )
        return
    if preset == "pentagon":  # regular 5-gon, point up
        poly(
            [
                (x + w / 2, y),
                (x + w * 0.82, y + h * 0.38),
                (x + w * 0.68, y + h),
                (x + w * 0.32, y + h),
                (x + w * 0.18, y + h * 0.38),
            ]
        )
        return
    if preset == "hexagon":  # flat-top hexagon
        poly(
            [
                (x + w * 0.25, y),
                (x + w * 0.75, y),
                (x + w, y + h / 2),
                (x + w * 0.75, y + h),
                (x + w * 0.25, y + h),
                (x, y + h / 2),
            ]
        )
        return
    if preset == "star5":
        cx = x + w / 2
        cy = y + h / 2
        pts: list[tuple[float, float]] = []
        for i in range(10):
            ang = -math.pi / 2 + (i * math.pi) / 5
            rx = (0.5 if i % 2 == 0 else 0.38) * w
            ry = (0.5 if i % 2 == 0 else 0.38) * h
            pts.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
        poly(pts)
        return
    if preset == "parallelogram":  # 25% top-edge slant
        poly(
            [(x + w * 0.25, y), (x + w, y), (x + w * 0.75, y + h), (x, y + h)]
        )
        return
    if preset == "trapezoid":  # 25% inset top edge
        poly(
            [(x + w * 0.25, y), (x + w * 0.75, y), (x + w, y + h), (x, y + h)]
        )
        return
    if preset == "upArrow":
        head = min(0.4 * h, h)
        lx = x + w * 0.25
        rx = x + w * 0.75
        poly(
            [
                (lx, y + h),
                (lx, y + head),
                (x, y + head),
                (x + w / 2, y),
                (x + w, y + head),
                (rx, y + head),
                (rx, y + h),
            ]
        )
        return
    if preset == "downArrow":
        head = min(0.4 * h, h)
        lx = x + w * 0.25
        rx = x + w * 0.75
        poly(
            [
                (lx, y),
                (lx, y + h - head),
                (x, y + h - head),
                (x + w / 2, y + h),
                (x + w, y + h - head),
                (rx, y + h - head),
                (rx, y),
            ]
        )
        return
    ctx.rect(x, y, w, h)  # default: rect


def trace_custom_path(
    ctx: PaintSurface, path: ShapePath, x: float, y: float, w: float, h: float
) -> None:
    """Trace a freeform custom geometry (ShapePath) into the current path,
    scaling the normalized (0-1) segment coords into the box.

    """
    ctx.begin_path()
    for seg in path.segments:
        if isinstance(seg, PathMoveTo):
            ctx.move_to(x + seg.x * w, y + seg.y * h)
        elif isinstance(seg, PathLineTo):
            ctx.line_to(x + seg.x * w, y + seg.y * h)
        elif isinstance(seg, PathCubicBezierTo):
            ctx.bezier_curve_to(
                x + seg.x1 * w,
                y + seg.y1 * h,
                x + seg.x2 * w,
                y + seg.y2 * h,
                x + seg.x * w,
                y + seg.y * h,
            )
        else:  # PathClose
            ctx.close_path()


def paint_shape_canvas(
    ctx: PaintSurface,
    shape: PlacedShape,
    x: float,
    y: float,
    inputs: PaintInputs | None = None,
) -> None:
    """Draw a placed drawing shape's geometry into its box at (x, y): the fill
    path, then the (optionally dashed) stroke, about the box center when
    rotated.

    """
    paint = resolve_shape_paint(shape)
    w = shape.width
    h = shape.height

    def trace() -> None:
        if shape.custom is not None:
            trace_custom_path(ctx, shape.custom, x, y, w, h)
        else:
            trace_shape_path(ctx, shape.preset, x, y, w, h)

    ctx.save()
    if shape.rotation:
        cx = x + w / 2
        cy = y + h / 2
        ctx.translate(cx, cy)
        ctx.rotate((shape.rotation * math.pi) / 180)
        ctx.translate(-cx, -cy)
    # A preset line has no interior to fill; a custom path (or any other preset) does.
    has_interior = shape.custom is not None or shape.preset != "line"
    shadow = parse_shape_effect_xml(shape.effect_extra_xml) if has_interior else None
    if shadow is not None:
        ctx.save()
        try:
            ctx.translate(shadow.dx_px, shadow.dy_px)
            ctx.global_alpha = ctx.global_alpha * shadow.alpha
            trace()
            ctx.fill_style = shadow.color
            ctx.fill()
        finally:
            ctx.restore()
    image = (
        _image_for(shape.fill_image_src, inputs)
        if (
            inputs is not None
            and shape.fill_image_stretch
            and shape.fill_image_src is not None
            and has_interior
        )
        else None
    )
    picture_painted = (
        image is not None
        and image.complete
        and image.natural_width > 0
        and image.natural_height > 0
    )
    extra_painted = False
    if picture_painted:
        ctx.save()
        try:
            trace()
            ctx.clip()
            ctx.draw_image(image, x, y, w, h)
        finally:
            ctx.restore()
    elif has_interior and shape.fill_extra_xml:
        extra_fill = parse_shape_fill_xml(shape.fill_extra_xml)
        if isinstance(extra_fill, ParsedGradientFill):
            stop_pairs: list[tuple[float, str]] = []
            for stop in extra_fill.stops:
                col = stop.color
                if stop.alpha < 0.999 and len(col) == 7 and col.startswith("#"):
                    r, g, b = int(col[1:3], 16), int(col[3:5], 16), int(col[5:7], 16)
                    col = f"rgba({r},{g},{b},{stop.alpha:.4f})"
                stop_pairs.append((stop.offset, col))
            trace()
            if extra_fill.kind == "radial":
                fill_rad = getattr(ctx, "fill_radial_gradient", None)
                if callable(fill_rad):
                    fill_rad(
                        x + w * 0.5,
                        y + h * 0.5,
                        max(0.5, math.hypot(w * 0.5, h * 0.5)),
                        stop_pairs,
                    )
                else:
                    ctx.fill_style = stop_pairs[0][1]
                    ctx.fill()
            else:
                fill_lin = getattr(ctx, "fill_linear_gradient", None)
                if callable(fill_lin):
                    gx0, gy0, gx1, gy1 = gradient_endpoints(extra_fill.angle_deg, x, y, w, h)
                    fill_lin(gx0, gy0, gx1, gy1, stop_pairs)
                else:
                    ctx.fill_style = stop_pairs[0][1]
                    ctx.fill()
            extra_painted = True
        elif isinstance(extra_fill, ParsedPatternFill):
            trace()
            ctx.fill_style = extra_fill.bg_color
            ctx.fill()
            ctx.save()
            try:
                trace()
                ctx.clip()
                ctx.stroke_style = extra_fill.fg_color
                ctx.line_width = 0.75
                ctx.begin_path()
                for lx1, ly1, lx2, ly2 in pattern_lines(extra_fill.preset, x, y, w, h):
                    ctx.move_to(lx1, ly1)
                    ctx.line_to(lx2, ly2)
                ctx.stroke()
            finally:
                ctx.restore()
            extra_painted = True
    if not picture_painted and not extra_painted and paint.fill is not None and has_interior:
        trace()
        ctx.fill_style = paint.fill
        ctx.fill()
    if paint.stroke is not None:
        trace()
        ctx.line_width = paint.stroke.width_px
        ctx.stroke_style = paint.stroke.color
        ctx.set_line_dash(paint.stroke.dash)
        ctx.stroke()
        ctx.set_line_dash([])
    ctx.restore()


def paint_underline(
    ctx: PaintSurface,
    x: float,
    y_top: float,
    width: float,
    font_size_px: float,
    rp: RunPaint,
) -> None:
    """Paint a run's underline. The plain "single" style keeps the historical
    baseline-aligned filled rect; the richer styles stroke per their plan.

    """
    style = rp.underline_style
    th = decoration_thickness(font_size_px)
    if style == "single":
        ctx.fill_style = rp.underline_color
        ctx.fill_rect(x, y_top, width, th)
        return
    plan = underline_plan(style, font_size_px)
    y_center = y_top + plan.thickness / 2
    ctx.save()
    ctx.stroke_style = rp.underline_color
    ctx.line_width = plan.thickness
    ctx.set_line_dash(plan.dash)
    ctx.begin_path()
    if plan.wave:
        pts = underline_wave_points(x, y_center, width, font_size_px)
        for i, p in enumerate(pts):
            if i == 0:
                ctx.move_to(p.x, p.y)
            else:
                ctx.line_to(p.x, p.y)
    else:
        ctx.move_to(x, y_center)
        ctx.line_to(x + width, y_center)
        if plan.double:
            dy = double_underline_gap(plan.thickness)
            ctx.move_to(x, y_center + dy)
            ctx.line_to(x + width, y_center + dy)
    ctx.stroke()
    ctx.restore()


def paint_page_borders(ctx: PaintSurface, page: Page) -> None:
    """Stroke a page's w:pgBorders box (behind content, inset per w:offsetFrom).

    page-border segment geometry with the PDF painter.
    """
    if page.page_borders is None:
        return
    segs = page_border_segments(page.page_borders, page.width_px, page.height_px, page.margin_px)
    for s in segs:
        ctx.stroke_style = s.color
        ctx.line_width = s.width_px
        ctx.set_line_dash(s.dash)
        ctx.begin_path()
        ctx.move_to(s.x1, s.y1)
        ctx.line_to(s.x2, s.y2)
        ctx.stroke()
    ctx.set_line_dash([])


# --- fill passes (hoisted ahead of the highlight layers) --------------------


def paint_cell_fills(ctx: PaintSurface, block: PlacedBlock, page_index: int) -> None:
    """Paint only the table cell background fills for a block tree (recursing"""
    if block.table is None:
        return
    for row in block.table.rows:
        for cell in row.cells:
            if cell.shading:
                # Cell fill uses the page-space cell box even for rotated cells.
                ctx.fill_style = cell.shading
                ctx.fill_rect(cell.x, cell.y, cell.width, cell.height)
            # Child fills (nested-table cells) live in the cell's local frame for
            # a rotated cell - recurse under the same transform as the content pass.
            rot = cell.rotation
            if rot is not None:
                ctx.save()
                ctx.translate(rot.origin_x, rot.origin_y)
                ctx.rotate(rot.angle)
            for cb in cell.blocks:
                paint_cell_fills(ctx, cb, page_index)
            if rot is not None:
                ctx.restore()


def paint_para_fills(ctx: PaintSurface, block: PlacedBlock, page_index: int) -> None:
    """Paint paragraph background fills (w:shd) for a block tree, recursing into
    table cells (same hoisting rationale as :func:`paint_cell_fills`).

    """
    d = block.para_decor
    if d is not None and d.shading:
        box = para_decor_box(block.x, block.y, d)
        ctx.fill_style = d.shading
        ctx.fill_rect(box.x, box.y, box.width, box.height)
    if block.table is not None:
        for row in block.table.rows:
            for cell in row.cells:
                # Rotated cell: its paragraphs' shading boxes are in the local
                # frame - recurse under the same transform.
                rot = cell.rotation
                if rot is not None:
                    ctx.save()
                    ctx.translate(rot.origin_x, rot.origin_y)
                    ctx.rotate(rot.angle)
                for cb in cell.blocks:
                    paint_para_fills(ctx, cb, page_index)
                if rot is not None:
                    ctx.restore()


def paint_shape_text_overflow(
    ctx: PaintSurface, x: float, y: float, w: float, h: float
) -> None:
    """A small "more text below" indicator for a clipped shape text box:
    a translucent disc with a downward chevron in the box's bottom-right corner.

    """
    cx = x + w - 8
    cy = y + h - 7
    ctx.save()
    ctx.fill_style = "rgba(255,255,255,0.72)"
    ctx.begin_path()
    ctx.arc(cx, cy, 6, 0, math.pi * 2)
    ctx.fill()
    ctx.stroke_style = "rgba(60,64,67,0.85)"
    ctx.line_width = 1.25
    ctx.line_cap = "round"
    ctx.line_join = "round"
    ctx.begin_path()
    ctx.move_to(cx - 2.6, cy - 1.4)
    ctx.line_to(cx, cy + 1.4)
    ctx.line_to(cx + 2.6, cy - 1.4)
    ctx.stroke()
    ctx.restore()


def paint_placed_shape(
    ctx: PaintSurface, shape: PlacedShape, x: float, y: float, page_index: int,
    inputs: PaintInputs,
) -> None:
    """Paint a placed drawing shape at absolute (x, y): a GROUP container
    recurses into its members; a leaf paints its preset geometry and, if it has
    one, its text box body (clipped, translated into the local text frame).

    """
    if shape.children is not None:
        # A rotated group turns the whole child cluster about the group-box center.
        rot = shape.rotation
        if rot:
            ctx.save()
            cx = x + shape.width / 2
            cy = y + shape.height / 2
            ctx.translate(cx, cy)
            ctx.rotate((rot * math.pi) / 180)
            ctx.translate(-cx, -cy)
        for c in shape.children:
            paint_placed_shape(ctx, c.shape, x + c.x, y + c.y, page_index, inputs)
        if rot:
            ctx.restore()
        return
    paint_shape_canvas(ctx, shape, x, y, inputs)
    # Text box body: clip to the box, translate into the local text frame
    # (a:bodyPr insets + vertical-center offset), paint each nested paragraph with
    # the block painter. Rotation (when present) applies to geometry AND text about the
    # box center - rotation is paint-only, the sub-flow stays in the local frame.
    text = shape.text
    if text is not None and len(text.blocks) > 0:
        ctx.save()
        if shape.rotation:
            cx = x + shape.width / 2
            cy = y + shape.height / 2
            ctx.translate(cx, cy)
            ctx.rotate((shape.rotation * math.pi) / 180)
            ctx.translate(-cx, -cy)
        ctx.begin_path()
        ctx.rect(x, y, shape.width, shape.height)
        ctx.clip()
        ctx.begin_path()  # clear the clip rect from the current path
        ctx.save()
        ctx.translate(x + text.offset_x, y + text.offset_y)
        for cb in text.blocks:
            paint_block(ctx, cb, page_index, inputs)
        ctx.restore()
        # Text taller than the box is hard-clipped with no shrink-to-fit; mark
        # it so hidden text isn't invisible (inside the clip, under the rotation).
        if text.overflow:
            paint_shape_text_overflow(ctx, x, y, shape.width, shape.height)
        ctx.restore()


def paint_formatting_marks(
    ctx: PaintSurface,
    block: PlacedBlock,
    line: LineBox,
    baseline_y: float,
    inputs: PaintInputs,
) -> None:
    """Non-printing marks for one line, drawn on top of its text: a center dot
    per space, a "→" in each tab gap, and a "¶"/"↵" at a paragraph end / soft
    break. Overlay only - positions come from layout, paint never measures.

    """
    theme = inputs.theme
    ctx.fill_style = theme.formatting_mark
    ctx.stroke_style = theme.formatting_mark

    # Space dots - a small disc at the mid-height of each rendered U+0020.
    mid_y = block.y + line.y + line.height / 2
    for frag in line.fragments:
        if frag.text.find(" ") < 0:
            continue
        r = max(0.6, min(1.4, frag.style.font_size_px / 18))
        for cx in space_mark_xs(frag):
            ctx.begin_path()
            ctx.arc(block.x + cx, mid_y, r, 0, math.pi * 2)
            ctx.fill()

    # Tab arrows - a "→" spanning the gap the tab opened, on the baseline.
    if line.tab_arrows:
        arrow_size = _round(line.ascent * 0.85)
        ctx.font = f"{arrow_size}px sans-serif"
        ctx.text_align = "center"
        for a in line.tab_arrows:
            ctx.fill_text("→", block.x + (a.x1 + a.x2) / 2, baseline_y)
        ctx.text_align = "left"

    # Paragraph end (¶) or manual line break (↵), just past the last glyph.
    if line.paragraph_end or line.line_break:
        last_frag = line.fragments[-1] if line.fragments else None
        end_x = block.x + last_frag.x + last_frag.width if last_frag else block.x
        glyph_size = _round(line.ascent * 0.95)
        ctx.font = f"{glyph_size}px sans-serif"
        ctx.fill_text("¶" if line.paragraph_end else "↵", end_x + 1, baseline_y)


def paint_block(
    ctx: PaintSurface, block: PlacedBlock, page_index: int, inputs: PaintInputs
) -> None:
    """Paint one placed block: image / shape / equation / custom / table, else
    its text lines (marker, TOC decoration, leaders, fragments with their
    decorations, formatting marks, paragraph border box).

    """
    theme = inputs.theme
    # Per-cluster paint is only valid when a real (font-backed) measure context
    # produced the advances the caret uses; under the deterministic shim (tests /
    # paint references) the advances are fake, so fall back to the whole-run path.
    # Computed once per block (the context can be swapped between paints).
    det_measure = measure_context_is_deterministic()
    if block.image is not None:
        img = _image_for(block.image.src, inputs)
        clip = block.image.clip
        if clip is not None:
            ctx.save()
            ctx.begin_path()
            ctx.rect(clip.x, clip.y, clip.width, clip.height)
            ctx.clip()
        # Rotate the bitmap about its box center (paint-only); composes with the
        # crop draw below and with the cover clip above. The PDF painter mirrors.
        rot = block.image.rotation
        if rot:
            ctx.save()
            cx = block.x + block.image.width / 2
            cy = block.y + block.image.height / 2
            ctx.translate(cx, cy)
            ctx.rotate((rot * math.pi) / 180)
            ctx.translate(-cx, -cy)
        if img is not None and img.complete and img.natural_width > 0:
            crop = block.image.crop
            if crop is not None:
                # a:srcRect crop: draw only the [left,1-right]×[top,1-bottom]
                # source window into the (already cropped-size) destination box.
                sx = crop.left * img.natural_width
                sy = crop.top * img.natural_height
                sw = max(1, (1 - crop.left - crop.right) * img.natural_width)
                sh = max(1, (1 - crop.top - crop.bottom) * img.natural_height)
                ctx.draw_image(
                    img, sx, sy, sw, sh, block.x, block.y,
                    block.image.width, block.image.height,
                )
            else:
                ctx.draw_image(
                    img, block.x, block.y, block.image.width, block.image.height
                )
        else:
            ctx.fill_style = theme.image_placeholder
            ctx.fill_rect(block.x, block.y, block.image.width, block.image.height)
        if rot:
            ctx.restore()
        if clip is not None:
            ctx.restore()
        return
    if block.shape is not None:
        paint_placed_shape(ctx, block.shape, block.x, block.y, page_index, inputs)
        return
    if block.equation is not None:
        paint_math_box_canvas(
            ctx,
            block.equation,
            block.x,
            block.y + block.equation.baseline,
            MATH_FONT_FAMILY,
            MATH_TEXT_COLOR,
        )
        return
    if block.custom is not None:
        custom = block.custom
        btype = get_block_type(custom.custom_type)
        ctx.save()
        # Clip to the box and translate to its top-left so the type paints in
        # local [0,width]×[0,height] coordinates.
        ctx.begin_path()
        ctx.rect(block.x, block.y, custom.width, custom.height)
        ctx.clip()
        ctx.begin_path()  # reset the path so a plugin's fill()/stroke() can't paint the clip box
        ctx.translate(block.x, block.y)
        if btype is not None:
            try:
                btype.paint(
                    ctx,
                    CustomBlockBox(width=custom.width, height=custom.height),
                    custom.data,
                )
            except Exception as err:  # noqa: BLE001
                _log.error(
                    f'[solidwriting] custom block "{custom.custom_type}" paint() threw',
                    exc_info=err,
                )
        else:
            # Unregistered type: a visible dashed placeholder.
            ctx.stroke_style = "#c0392b"
            ctx.set_line_dash([4, 3])
            ctx.line_width = 1
            ctx.stroke_rect(0.5, 0.5, max(1, custom.width - 1), max(1, custom.height - 1))
            ctx.set_line_dash([])
            ctx.fill_style = "#c0392b"
            ctx.font = "12px sans-serif"
            ctx.fill_text(
                f"Unregistered block: {custom.custom_type}",
                6,
                min(custom.height - 6, 18),
            )
        ctx.restore()
        return
    if block.table is not None:
        rows = block.table.rows
        # Cell fills were painted earlier in the page pass so the highlight layers
        # land on top; here: 1) cell contents, 2) borders on top - so a neighbour's
        # fill never clips an already-drawn shared edge.
        for row in rows:
            for cell in row.cells:
                clip = cell.content_clip
                if clip is not None:
                    ctx.save()
                    ctx.begin_path()
                    ctx.rect(clip.x, clip.y, clip.width, clip.height)
                    ctx.clip()
                # Vertical text: rotate the cell's local content frame into place.
                # The clip above is page-space (set before the transform).
                cell_rot = cell.rotation
                if cell_rot is not None:
                    ctx.save()
                    ctx.translate(cell_rot.origin_x, cell_rot.origin_y)
                    ctx.rotate(cell_rot.angle)
                for cb in cell.blocks:
                    paint_block(ctx, cb, page_index, inputs)
                if cell_rot is not None:
                    ctx.restore()
                if clip is not None:
                    ctx.restore()
        for row in rows:
            for cell in row.cells:
                paint_cell_borders(ctx, cell, theme.grid)
        ctx.set_line_dash([])
        return

    # text block
    gate = _FontGate(ctx)
    # List marker - paint-only, on the first line's baseline in the hanging indent.
    first_line = block.lines[0] if block.lines else None
    if block.marker is not None and first_line is not None:
        marker_style = block.marker.style
        marker_baseline = (
            block.y
            + first_line.y
            + first_line.ascent
            + run_vertical_shift(marker_style)
        )
        marker_size = (
            _round(marker_style.font_size_px * SUB_SUPER_SCALE)
            if marker_style.vertical_align
            else marker_style.font_size_px
        )
        # The three default bullets render as vector shapes; everything else as text.
        shape = bullet_shape_for(
            block.marker.text,
            marker_size,
            block.marker.x,
            marker_baseline,
        )
        if shape is not None:
            paint_bullet_shape(ctx, shape, marker_style.color)
        else:
            gate.set(_font_for(marker_style, inputs))
            ctx.fill_style = marker_style.color
            ctx.word_spacing = "0px"
            _st = getattr(ctx, "stroke_text", None)
            if getattr(marker_style, "outline", None) is True and _st is not None:
                _st(block.marker.text, block.marker.x, marker_baseline)
            else:
                ctx.fill_text(block.marker.text, block.marker.x, marker_baseline)
    # TOC decoration - paint-only page number + dot leader on its line.
    if block.toc is not None:
        toc = block.toc
        line = (
            block.lines[toc.line_index]
            if 0 <= toc.line_index < len(block.lines)
            else None
        )
        if line is not None:
            baseline = block.y + line.y + line.ascent
            gate.set(_font_for(toc.style, inputs))
            # The number inherits the entry's first-run style; normalize the
            # imported Hyperlink blue so it reads as plain text like the leader.
            ctx.fill_style = normalize_link_blue(toc.style.color)
            ctx.word_spacing = "0px"
            _st = getattr(ctx, "stroke_text", None)
            if getattr(toc.style, "outline", None) is True and _st is not None:
                _st(toc.num_text, toc.num_x, baseline)
            else:
                ctx.fill_text(toc.num_text, toc.num_x, baseline)
            last_frag = line.fragments[-1] if line.fragments else None
            from_x = block.x + (last_frag.x + last_frag.width if last_frag else 0)
            if toc.leader_text:
                ctx.fill_text(toc.leader_text, from_x, baseline)
    for line in block.lines:
        baseline_y = block.y + line.y + line.ascent
        if line.leaders:
            for ld in line.leaders:
                ctx.save()
                # Leaders inherit the entry's run color; a TOC entry is a
                # hyperlink, so normalize its blue to plain text.
                ctx.stroke_style = normalize_link_blue(ld.color)
                ctx.line_width = leader_width(ld.font_size_px)
                ctx.set_line_dash(leader_dash(ld.kind))
                ctx.begin_path()
                ctx.move_to(block.x + ld.x1, baseline_y)
                ctx.line_to(block.x + ld.x2, baseline_y)
                ctx.stroke()
                ctx.restore()
        for frag in line.fragments:
            s = frag.style
            x = block.x + frag.x
            # sub/superscript: scaled font + baseline shift, plus any explicit
            # w:position raise/lower (``run_vertical_shift`` folds both in).
            v_shift = run_vertical_shift(s)
            if s.highlight_color:
                ctx.fill_style = s.highlight_color
                ctx.fill_rect(x, block.y + line.y, frag.width, line.height)
            inline = s.inline_image
            if inline is not None:
                # Share the existing image path, including crop and rotation.
                paint_block(
                    ctx,
                    PlacedBlock(
                        block_id=frag.block_id,
                        x=x,
                        y=baseline_y - inline.height_px,
                        first_line_index=0,
                        lines=(),
                        image=PlacedImage(
                            src=inline.src,
                            width=inline.width_px,
                            height=inline.height_px,
                            crop=inline.crop,
                            rotation=inline.rotation,
                        ),
                    ),
                    page_index,
                    inputs,
                )
                continue
            if frag.equation is not None:
                ctx.direction = "ltr"
                ctx.text_align = "left"
                # Honor the run's color/decorations for the inline math box.
                rp = run_paint_for(s, inputs)
                paint_math_box_canvas_raw(
                    ctx, frag.equation, x, baseline_y, MATH_FONT_FAMILY, rp.color
                )
                th = decoration_thickness(s.font_size_px)
                if rp.underline:
                    paint_underline(
                        ctx, x, baseline_y + UNDERLINE_OFFSET_PX, frag.width,
                        s.font_size_px, rp,
                    )
                ctx.fill_style = rp.color
                if rp.strike:
                    ctx.fill_rect(
                        x, baseline_y + strike_offset(s.font_size_px), frag.width, th
                    )
                gate.reset()  # math painting set its own ctx.font
                continue
            gate.set(_font_for(s, inputs))
            # EXTERNAL hyperlinks paint blue+underlined as an affordance; in-
            # document anchors read as normal text (``run_paint_for`` normalizes).
            rp = run_paint_for(s, inputs)
            ctx.fill_style = rp.color
            word_spacing = 0 if frag.word_spacing_px is None else frag.word_spacing_px
            ctx.word_spacing = f"{word_spacing}px"
            # RTL fragment: anchor at its RIGHT edge with an RTL base.
            rtl = ((frag.level if frag.level is not None else 0) & 1) == 1
            ctx.direction = "rtl" if rtl else "ltr"
            ctx.text_align = "right" if rtl else "left"
            # Character width scaling (w:w): stretch the glyphs horizontally about
            # the fragment's left edge to fill the (already scaled) box. RTL anchors
            # at the NATURAL right edge so the post-scale right edge lands at
            # x + frag.width.
            w_scale = width_scale(s)
            outline = s is not None and getattr(s, "outline", None) is True
            anchor_x = x + frag.width / w_scale if rtl else x
            if w_scale != 1:
                ctx.save()
                ctx.translate(x, 0)
                ctx.scale(w_scale, 1)
                ctx.translate(-x, 0)
            _ruby = getattr(s, "ruby_xml", None)
            if s is not None and _ruby:
                # Ruby island: the island Run carries no glyph text. Width is the
                # reserved base advance. Paint the annotation (rt) above the base
                # text; distribution/spread align paint as center.
                _info = parse_ruby_xml(_ruby, float(s.font_size_px or 16.0))
                if _info is not None:
                    _rt_style = replace(
                        s, font_size_px=_info.annotation_size_px,
                        bold=False, italic=False,
                    )
                    gate.set(_font_for(_rt_style, inputs))
                    _rt_w = measure_text_width(_info.rt_text, char_style_to_font(_rt_style))
                    if _info.align == "left":
                        _rt_x = x
                    elif _info.align == "right":
                        _rt_x = x + frag.width - _rt_w
                    else:
                        _rt_x = x + (frag.width - _rt_w) / 2.0
                    ctx.fill_text(
                        _info.rt_text, _rt_x,
                        baseline_y + v_shift - _info.annotation_ascent_px,
                    )
                    gate.set(_font_for(s, inputs))
                    ctx.fill_text(_info.base_text, anchor_x, baseline_y + v_shift)
            elif outline:
                # Ink the glyph edges (w:outline). The stretch wrapper above is kept
                # so a box-fill outlined run still fills its reserved box. A bare
                # PaintSurface shim without stroke_text degrades to the filled path.
                _st = getattr(ctx, "stroke_text", None)
                if _st is not None:
                    _st(frag.text, anchor_x, baseline_y + v_shift)
                else:
                    ctx.fill_text(frag.text, anchor_x, baseline_y + v_shift)
            elif (
                not rtl
                and w_scale == 1
                and frag.text
                and not det_measure
            ):
                # Place each grapheme cluster at the layout prefix advance
                # shared with caret placement and hit-testing. Drawing the
                # whole run at once can shift every glyph when Qt's shaping
                # advances differ from layout advances by a fraction of a pixel,
                # making text before the caret shimmer while typing. RTL text
                # and horizontally scaled runs keep the whole-run path because
                # visual ordering and box-fill scaling are per-run concerns;
                # only invalidated pages repaint, bounding the extra draws. The
                # deterministic test shim reports synthetic advances, so it also
                # uses the whole-run fallback.
                cluster_spans = cluster_paint_spans(frag)
                if cluster_spans:
                    fragment_text = frag.text
                    cluster_items = [
                        (u16_slice(fragment_text, start, end), offset_x)
                        for start, end, offset_x in cluster_spans
                    ]
                    fill_clusters = getattr(ctx, "fill_clusters", None)
                    if fill_clusters is not None:
                        fill_clusters(cluster_items, x, baseline_y + v_shift)
                    else:
                        for cluster_text, offset_x in cluster_items:
                            ctx.fill_text(
                                cluster_text, x + offset_x, baseline_y + v_shift
                            )
                else:
                    ctx.fill_text(frag.text, anchor_x, baseline_y + v_shift)
            else:
                ctx.fill_text(frag.text, anchor_x, baseline_y + v_shift)
            if w_scale != 1:
                ctx.restore()

            th = decoration_thickness(s.font_size_px)
            if rp.underline:
                paint_underline(
                    ctx, x, baseline_y + v_shift + UNDERLINE_OFFSET_PX, frag.width,
                    s.font_size_px, rp,
                )
            if rp.strike:
                ctx.fill_style = rp.color
                ctx.fill_rect(
                    x, baseline_y + v_shift + strike_offset(s.font_size_px),
                    frag.width, th,
                )
            # Double strikethrough (w:dstrike): two rules straddling the single line.
            if s.double_strikethrough:
                ctx.fill_style = rp.color
                for off in double_strike_offsets(s.font_size_px):
                    ctx.fill_rect(x, baseline_y + v_shift + off, frag.width, th)
        # Reset the text-direction state RTL fragments may have left, so markers,
        # the next block, and overlays draw with the default left anchor.
        ctx.direction = "ltr"
        ctx.text_align = "left"
        if inputs.show_formatting_marks:
            paint_formatting_marks(ctx, block, line, baseline_y, inputs)
            gate.reset()  # formatting marks set their own ctx.font
    # Paragraph border box (w:pBdr) - over the (already-filled) shading and text.
    # `between` is not drawn for a standalone paragraph.
    para_decor = block.para_decor
    if para_decor is not None and para_decor.borders is not None:
        b = para_decor.borders
        # Box expanded outward by the border-to-text padding (para_decor_box), so
        # the rules sit outside the glyphs - identical to the PDF painter.
        box = para_decor_box(block.x, block.y, para_decor)
        x = box.x
        y_t = box.y
        x_r = box.x + box.width
        y_b = box.y + box.height
        stroke_cell_edge(ctx, b.top, x, y_t, x_r, y_t, 0, 1)
        stroke_cell_edge(ctx, b.bottom, x, y_b, x_r, y_b, 0, -1)
        stroke_cell_edge(ctx, b.left, x, y_t, x, y_b, 1, 0)
        stroke_cell_edge(ctx, b.right, x_r, y_t, x_r, y_b, -1, 0)
        ctx.set_line_dash([])


def draw_debug_overlays(
    ctx: PaintSurface, page: Page, overlays: frozenset[str] | set[str]
) -> None:
    """Stroke the enabled layout-debug overlays for one page.

    ``overlays`` carries the enabled overlay names."""

    def on(k: str) -> bool:
        return k in overlays

    content_right = page.width_px - page.margin_px.right
    ctx.save()
    ctx.line_width = 1

    # margins / content box
    if on("margins"):
        ctx.stroke_style = "rgba(150,150,165,0.7)"
        ctx.set_line_dash([4, 3])
        ctx.stroke_rect(
            page.margin_px.left + 0.5,
            page.margin_px.top + 0.5,
            content_right - page.margin_px.left - 1,
            page.height_px - page.margin_px.top - page.margin_px.bottom - 1,
        )
        ctx.set_line_dash([])

    def draw_para_overlays(pb: PlacedBlock) -> None:
        # line + fragment + baseline boxes
        for line in pb.lines:
            ly = pb.y + line.y
            lx = content_right
            lr = pb.x
            for f in line.fragments:
                lx = min(lx, pb.x + f.x)
                lr = max(lr, pb.x + f.x + f.width)
            if len(line.fragments) == 0:
                lx = pb.x
                lr = pb.x + 6
            if on("lineBoxes"):
                ctx.stroke_style = "rgba(126,198,153,0.55)"
                ctx.stroke_rect(
                    lx + 0.5, ly + 0.5, max(1, lr - lx - 1), max(1, line.height - 1)
                )
            if on("fragments"):
                ctx.stroke_style = "rgba(215,186,125,0.6)"
                for f in line.fragments:
                    ctx.stroke_rect(
                        pb.x + f.x + 0.5, ly + 0.5,
                        max(1, f.width - 1), max(1, line.height - 1),
                    )
            if on("baselines"):
                ctx.stroke_style = "rgba(229,115,115,0.7)"
                ctx.begin_path()
                ctx.move_to(lx, ly + line.ascent + 0.5)
                ctx.line_to(lr, ly + line.ascent + 0.5)
                ctx.stroke()

    for pb in page.blocks:
        if on("blockBoxes"):
            ctx.stroke_style = "rgba(91,155,213,0.7)"
            if pb.table is not None:
                t = pb.table
                ctx.stroke_rect(
                    t.x + 0.5, t.y + 0.5, t.width - 1, t.height - 1
                )
            elif pb.image is not None:
                ctx.stroke_rect(
                    pb.x + 0.5, pb.y + 0.5, pb.image.width - 1, pb.image.height - 1
                )
            else:
                top = pb.y + (pb.lines[0].y if pb.lines else 0)
                last = pb.lines[-1] if pb.lines else None
                bot = pb.y + last.y + last.height if last else top
                ctx.stroke_rect(
                    pb.x + 0.5,
                    top + 0.5,
                    max(1, content_right - pb.x - 1),
                    max(1, bot - top - 1),
                )
        if pb.table is not None:
            if on("cells"):
                ctx.stroke_style = "rgba(197,134,192,0.7)"
                for row in pb.table.rows:
                    for cell in row.cells:
                        ctx.stroke_rect(
                            cell.x + 0.5, cell.y + 0.5, cell.width - 1, cell.height - 1
                        )
            if on("lineBoxes") or on("fragments") or on("baselines"):
                for row in pb.table.rows:
                    for cell in row.cells:
                        for cb in cell.blocks:
                            draw_para_overlays(cb)
        else:
            draw_para_overlays(pb)

    if on("pageInfo"):
        label = (
            f"p{page.index} · #{page.number} · "
            f"{_round(page.width_px)}×{_round(page.height_px)}"
        )
        ctx.font = "10px 'Cascadia Code', Consolas, monospace"
        w = ctx.measure_text(label).width + 8
        ctx.fill_style = "rgba(40,42,46,0.85)"
        ctx.fill_rect(2, 2, w, 14)
        ctx.fill_style = "#cfe3f5"
        ctx.fill_text(label, 6, 12)
    ctx.restore()


# cell borders


def paint_cell_borders(ctx: PaintSurface, cell: PlacedTableCell, grid_color: str) -> None:
    """Paint a placed cell's borders. No ``borders`` field → the legacy uniform
    light grid; otherwise draw exactly the edges present.

    """
    x = cell.x
    y = cell.y
    w = cell.width
    h = cell.height
    if cell.borders is None:
        ctx.set_line_dash([])
        ctx.stroke_style = grid_color
        ctx.line_width = 1
        ctx.stroke_rect(x + 0.5, y + 0.5, w, h)
        return
    b = cell.borders
    stroke_cell_edge(ctx, b.top, x, y, x + w, y, 0, 1)
    stroke_cell_edge(ctx, b.bottom, x, y + h, x + w, y + h, 0, -1)
    stroke_cell_edge(ctx, b.left, x, y, x, y + h, 1, 0)
    stroke_cell_edge(ctx, b.right, x + w, y, x + w, y + h, -1, 0)


def stroke_cell_edge(
    ctx: PaintSurface,
    spec: CellBorder | None,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    ix: int,
    iy: int,
) -> None:
    """One cell edge from (x1, y1) to (x2, y2). (ix, iy) points into the cell
    interior and positions the inner stroke of a "double" border.

    """
    if spec is None:
        return
    w = cell_border_width(spec.width_px)
    ctx.stroke_style = spec.color
    ctx.line_width = w
    ctx.set_line_dash(cell_border_dash(spec.style, w))
    # Half-pixel align odd-width lines on the perpendicular axis for crisp edges.
    horizontal = y1 == y2
    off = 0.5 if _round(w) % 2 else 0
    ox = 0 if horizontal else off
    oy = off if horizontal else 0

    def line(dx: float, dy: float) -> None:
        ctx.begin_path()
        ctx.move_to(x1 + ox + dx, y1 + oy + dy)
        ctx.line_to(x2 + ox + dx, y2 + oy + dy)
        ctx.stroke()

    line(0, 0)
    if spec.style == "double":
        g = double_border_gap(w)
        line(ix * g, iy * g)
    ctx.set_line_dash([])


# change detection


def paint_inputs_equal(a: object, b: object) -> bool:
    """Structural equality of two pages' paint inputs for change detection.
    identity short-circuit, arrays element-wise, records key-set-wise; over-
    inclusive on purpose (a stray field difference can only trigger a harmless
    extra repaint, never a missed one). Python records are frozen dataclasses,
    so "key-set-wise" is field-wise recursion on the same type; primitives fall
    through to ``==``."""
    if a is b:
        return True
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        if not (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple))):
            return False
        if len(a) != len(b):
            return False
        return all(
            paint_inputs_equal(x, y) for x, y in zip(a, b, strict=True)
        )
    if (
        is_dataclass(a)
        and not isinstance(a, type)
        and is_dataclass(b)
        and not isinstance(b, type)
        and type(a) is type(b)
    ):
        return all(
            paint_inputs_equal(getattr(a, f.name), getattr(b, f.name))
            for f in fields(a)
        )
    return bool(a == b)


#: Padding (page px) added to a damage band so an anti-aliased stroke that
#: straddles the band edge is fully repainted (the untouched half comes from the
#: prior raster; unchanged geometry repaints identically inside the pad).
DAMAGE_BAND_PAD_PX = 4.0
#: A band covering more than this fraction of the page height is not worth
#: narrowing - repaint the whole page (one fill + full block pass).
DAMAGE_BAND_MAX_FRACTION = 0.5
#: More than this fraction of the page's blocks changed → full repaint.
DAMAGE_BAND_MAX_BLOCK_FRACTION = 0.4


@dataclass(frozen=True, slots=True)
class Damage:
    """What differs on one page between two layout trees.

    ``full=True`` means "repaint the whole page" (a change that cannot be safely
    narrowed). ``full=False`` carries the padded page-space y-band ``[y0, y1]``
    that must be repainted; everything outside it is byte-identical to the prior
    raster.
    """

    full: bool
    y0: float = 0.0
    y1: float = 0.0


def block_page_rect(block: PlacedBlock) -> tuple[float, float, float, float] | None:
    """Conservative page-space AABB ``(x0, y0, x1, y1)`` of a placed block.

    Returns ``None`` when a safe band cannot be computed - a rotated image/shape
    rasterizes past its box, so its damage can only be a full repaint.
    """
    img = block.image
    if img is not None:
        if img.rotation:
            return None
        return (block.x, block.y, block.x + img.width, block.y + img.height)
    tbl = block.table
    if tbl is not None:
        # Table cell coords are absolute page coords, so the table box covers
        # every cell.
        return (tbl.x, tbl.y, tbl.x + tbl.width, tbl.y + tbl.height)
    eq = block.equation
    if eq is not None:
        return (block.x, block.y, block.x + eq.width, block.y + eq.height)
    cus = block.custom
    if cus is not None:
        return (block.x, block.y, block.x + cus.width, block.y + cus.height)
    shp = block.shape
    if shp is not None:
        if shp.rotation:
            return None
        return (block.x, block.y, block.x + shp.width, block.y + shp.height)
    lines = block.lines
    if not lines:
        # Empty paragraph: a zero-height caret mark at the block's top.
        return (block.x, block.y, block.x, block.y)
    top = block.y + min(line.y for line in lines)
    bottom = block.y + max(line.y + line.height for line in lines)
    return (block.x, top, block.x, bottom)


def page_damage(prev: Page | None, page: Page) -> Damage | None:
    """Conservative damage between two page trees (callers gate on a diff).

    Returns ``None`` when nothing structural changed, ``Damage(full=True)`` when
    the change cannot be narrowed safely, else ``Damage(full=False, y0, y1)``
    covering the union AABB of every changed/added/removed block (removed blocks
    contribute their OLD geometry so their pixels are cleared).
    """
    if prev is None or prev is page:
        return None

    def key(b: PlacedBlock) -> tuple[str, int]:
        return (b.block_id, b.first_line_index)

    # Header/footer band stories can differ while body blocks match; a band
    # change is global enough to warrant a full repaint.
    for old, new in ((prev.header, page.header), (prev.footer, page.footer)):
        if old is not new and not paint_inputs_equal(old or (), new or ()):
            return Damage(full=True)

    prev_map = {key(b): b for b in prev.blocks}
    new_map = {key(b): b for b in page.blocks}
    touched: list[PlacedBlock] = []
    for k, pb in prev_map.items():
        nb = new_map.get(k)
        if nb is None:
            touched.append(pb)  # removed - clear its old pixels
        elif nb is not pb and nb != pb:
            touched.append(pb)  # changed - clear old extent …
            touched.append(nb)  # … and paint new extent
    for k, nb in new_map.items():
        if k not in prev_map:
            touched.append(nb)  # added
    if not touched:
        # Blocks identical but the page still differs (page-level overlay input
        # changed) - cannot narrow.
        return Damage(full=True)

    y0 = math.inf
    y1 = -math.inf
    for b in touched:
        r = block_page_rect(b)
        if r is None:
            return Damage(full=True)  # rotated/unsafe block
        y0 = min(y0, r[1])
        y1 = max(y1, r[3])
    height = page.height_px
    if (y1 - y0) > DAMAGE_BAND_MAX_FRACTION * height:
        return Damage(full=True)
    if len(touched) > DAMAGE_BAND_MAX_BLOCK_FRACTION * max(1, len(page.blocks)):
        return Damage(full=True)
    return Damage(full=False, y0=y0 - DAMAGE_BAND_PAD_PX, y1=y1 + DAMAGE_BAND_PAD_PX)


def pages_of(rects: Iterable[Any]) -> tuple[int, ...]:
    """Distinct page indexes touched by a rect list, in first-appearance order.

    The page indexes of the rects, first appearance first. Accepts any record with a
    ``page_index`` (Rect, ReviewDecoBox, ResolvedBadge, ReviewPin, …).
    """
    return tuple(dict.fromkeys(r.page_index for r in rects))


# the page painter


def _paint_watermark(ctx: PaintSurface, page: Page, wm: Watermark) -> None:
    """Paint the document-wide text watermark behind margin/body content."""
    if not wm.text:
        return
    ctx.save()
    ctx.translate(page.width_px * 0.5, page.height_px * 0.5)
    if wm.diagonal:
        ctx.rotate(-math.pi / 4.0)
    span = min(page.width_px, page.height_px)
    size_px = max(28, min(110, round((span * 0.8) / max(3.0, len(wm.text) * 0.62))))
    ctx.global_alpha = 0.25 if wm.semitransparent else 0.7
    ctx.fill_style = wm.color_hex or "#C0C0C0"
    ctx.font = f'700 {size_px}px "{wm.font or "Calibri"}"'
    ctx.text_align = "center"
    ctx.text_baseline = "middle"
    ctx.fill_text(wm.text, 0.0, 0.0)
    ctx.restore()


def paint_page(
    ctx: PaintSurface, page: Page, inputs: PaintInputs, band: tuple[float, float] | None = None
) -> None:
    """Paint one page's full 19-step stack.

    The prologue transform sets up the scaled surface, then the stack is:
    page floor · header/footer bands · drawing grid · page borders · cell
    fills · paragraph fills · search highlights · selection difference band ·
    comment/highlight overlays · SDT/field/inspector adornments · blocks ·
    column separators · footnote/endnote rules · margin line numbers · review
    overlays · custom decorations · band-edit dim · col/row drag guides ·
    debug overlays.
    """
    theme = inputs.theme
    if page.page_color_hex and theme.screen_paper_ink is not None:
        inputs = replace(inputs, theme=replace(theme, screen_paper_ink=None))
    scale = inputs.scale
    ctx.set_transform(scale, 0, 0, scale, 0, 0)

    # Partial repaint: clip to the damage band and skip blocks entirely outside
    # it. The clip alone would only skip rasterization - the per-cluster text
    # calls (``fill_clusters``) still pay Qt's per-call layout work - so the block
    # loops below are gated by ``in_band`` too. The full 19-step stack still runs
    # INSIDE the clip, so an in-band block's pixels (including overlapping
    # neighbours, table borders, and the baked overlay layers) recompute
    # bit-identically to a full render. ``ctx.save`` here is balanced by a
    # ``restore`` at the very end of the stack.
    band_active = band is not None
    band_y0, band_y1 = band if band is not None else (0.0, 0.0)
    if band is not None:
        ctx.save()
        ctx.begin_path()
        ctx.rect(0, band[0], page.width_px, max(0.0, band[1] - band[0]))
        ctx.clip()

    def in_band(b: PlacedBlock) -> bool:
        if not band_active:
            return True
        r = block_page_rect(b)
        if r is None:  # rotated/unsafe → repaint (the clip bounds its cost)
            return True
        return not (r[3] < band_y0 or r[1] > band_y1)

    # 1. page background (w:background page color, else white)
    ctx.fill_style = page.page_color_hex or theme.screen_paper
    ctx.fill_rect(0, 0, page.width_px, page.height_px)

    if inputs.watermark is not None:
        _paint_watermark(ctx, page, inputs.watermark)

    # 1a. margin-band stories (headers/footers) - behind every other layer.
    # OOXML paints header/footer content first (w:behindDoc picture watermarks
    # live here): a white-ground full-page watermark image would otherwise
    # at after blocks; painting them here is the OOXML z-order
    # .
    if page.header:
        for b in page.header:
            if in_band(b):
                paint_block(ctx, b, page.index, inputs)
    if page.footer:
        for b in page.footer:
            if in_band(b):
                paint_block(ctx, b, page.index, inputs)

    # 2. drawing-grid mesh (under content); hairlines stay 1 device px crisp.
    if inputs.show_grid and inputs.grid_spacing_px > 0:
        ctx.save()
        ctx.stroke_style = theme.grid_mesh
        ctx.line_width = 1 / scale
        ctx.begin_path()
        x = inputs.grid_spacing_px
        while x < page.width_px:
            px = _round(x) + 0.5 / scale
            ctx.move_to(px, 0)
            ctx.line_to(px, page.height_px)
            x += inputs.grid_spacing_px
        y = inputs.grid_spacing_px
        while y < page.height_px:
            py = _round(y) + 0.5 / scale
            ctx.move_to(0, py)
            ctx.line_to(page.width_px, py)
            y += inputs.grid_spacing_px
        ctx.stroke()
        ctx.restore()

    # 3. page borders (w:pgBorders) - behind content, inset per w:offsetFrom.
    if page.page_borders is not None:
        paint_page_borders(ctx, page)

    # 4. table cell background fills - the bottom layer, hoisted out of the
    # block painter so the highlight layers below sit ON TOP of them.
    for block in page.blocks:
        if in_band(block):
            paint_cell_fills(ctx, block, page.index)
    if page.header:
        for b in page.header:
            if in_band(b):
                paint_cell_fills(ctx, b, page.index)
    if page.footer:
        for b in page.footer:
            if in_band(b):
                paint_cell_fills(ctx, b, page.index)
    # 5. paragraph shading (w:shd) - same bottom layer as cell fills.
    for block in page.blocks:
        if in_band(block):
            paint_para_fills(ctx, block, page.index)
    if page.header:
        for b in page.header:
            if in_band(b):
                paint_para_fills(ctx, b, page.index)
    if page.footer:
        for b in page.footer:
            if in_band(b):
                paint_para_fills(ctx, b, page.index)

    # 6. search-match highlights (over fills, under text)
    ctx.fill_style = theme.search_highlight
    for r in inputs.search_rects:
        if r.page_index == page.index:
            ctx.fill_rect(r.x, r.y, r.width, r.height)

    # 7. selection highlights - adaptive "difference" blend so the band stays
    # visible on shaded cells, not just the white page.
    ctx.save()
    ctx.composite_mode = "difference"
    ctx.global_alpha = SELECTION_DIFF_ALPHA
    ctx.fill_style = SELECTION_DIFF_COLOR
    for r in inputs.selection_rects:
        if r.page_index == page.index:
            ctx.fill_rect(r.x, r.y, r.width, r.height)
    ctx.restore()

    # 8. comment highlight bands (under text, author-tinted)
    ctx.global_alpha = 0.16
    for r in inputs.review.comments:
        if r.page_index != page.index:
            continue
        ctx.fill_style = r.color
        ctx.fill_rect(r.x, r.y, r.width, r.height)
    ctx.global_alpha = 1

    # 8'. embedder custom highlights (under text) - see the decorations API.
    for r in inputs.decorations.highlights:
        if r.page_index != page.index:
            continue
        ctx.global_alpha = 0.4 if r.opacity is None else r.opacity
        ctx.fill_style = r.color
        ctx.fill_rect(r.x, r.y, r.width, r.height)
    ctx.global_alpha = 1

    # 9a. content-control adornment: gray frame + title tab (OOXML's active
    # control chrome). The tab text is UI chrome - measuring it is allowed.
    sdt = inputs.sdt_adorn
    if sdt is not None:
        # Concentric frames, OUTER→INNER. Deeper controls draw darker and are
        # inset a touch so nesting reads even when an inner control covers its
        # outer whole.
        for depth, layer in enumerate(sdt):
            on_page = [r for r in layer.rects if r.page_index == page.index]
            if len(on_page) == 0:
                continue
            pad = max(0, 2.5 - depth * 1.5)  # 2.5, 1.0, 0, …
            shade = max(96, 168 - depth * 32)  # 168, 136, 104, …
            ctx.stroke_style = f"rgb({shade},{shade},{shade})"
            ctx.line_width = 1
            for r in on_page:
                ctx.stroke_rect(
                    r.x - pad,
                    r.y - pad + 1,
                    max(2, r.width + pad * 2),
                    max(2, r.height + pad * 2 - 2),
                )
        # One breadcrumb tab ("Outer › Inner"), anchored to the OUTERMOST layer's
        # first rect, drawn only on the page where that control starts.
        outer = sdt[0]
        global_first = outer.rects[0] if outer.rects else None
        if global_first is not None and global_first.page_index == page.index:
            label = " › ".join(layer.label for layer in sdt)
            ctx.font = ADORNMENT_LABEL_FONT
            w = ctx.measure_text(label).width + ADORNMENT_LABEL_PAD_X
            tx = global_first.x - 2.5
            ty = global_first.y - 1.5 - ADORNMENT_TAB_H
            ctx.fill_style = "#d8d8d8"
            ctx.begin_path()
            ctx.round_rect(tx, ty, w, ADORNMENT_TAB_H, [3, 3, 0, 0])
            ctx.fill()
            ctx.fill_style = "#3c4043"
            ctx.fill_text(label, tx + ADORNMENT_LABEL_OFFSET_X, ty + ADORNMENT_LABEL_OFFSET_Y)

    # 9b. field adornment: OOXML's gray field shading + a labelled tab. Distinct
    # from the SDT frame (a filled shade vs a stroked frame).
    field_adorn = inputs.field_adorn
    if field_adorn is not None:
        on_page = [r for r in field_adorn.rects if r.page_index == page.index]
        for r in on_page:
            ctx.fill_style = "rgba(200,200,200,0.25)"
            ctx.fill_rect(r.x - 1, r.y - 1, r.width + 2, r.height + 2)
            ctx.stroke_style = "#9aa7b8"
            ctx.line_width = 1
            ctx.stroke_rect(r.x - 1, r.y - 1, r.width + 2, r.height + 2)
        first = on_page[0] if on_page else None
        if first is not None and field_adorn.label:
            ctx.font = ADORNMENT_LABEL_FONT
            w = ctx.measure_text(field_adorn.label).width + ADORNMENT_LABEL_PAD_X
            tx = first.x - 1
            ty = first.y - 1 - ADORNMENT_TAB_H
            ctx.fill_style = "#c7d2e0"
            ctx.begin_path()
            ctx.round_rect(tx, ty, w, ADORNMENT_TAB_H, [3, 3, 0, 0])
            ctx.fill()
            ctx.fill_style = "#2b3a4a"
            ctx.fill_text(
                field_adorn.label, tx + ADORNMENT_LABEL_OFFSET_X,
                ty + ADORNMENT_LABEL_OFFSET_Y,
            )

    # 9c. develop-mode inspector highlight: a devtools-blue translucent fill +
    # solid stroke + a labelled tab (drawn last of the overlays so it reads as
    # an ephemeral inspection cue).
    inspector = inputs.inspector_adorn
    if inspector is not None:
        on_page = [r for r in inspector.rects if r.page_index == page.index]
        for r in on_page:
            ctx.fill_style = "rgba(56,121,217,0.18)"
            ctx.fill_rect(r.x - 1, r.y - 1, r.width + 2, r.height + 2)
            ctx.stroke_style = "#3879d9"
            ctx.line_width = 1
            ctx.stroke_rect(r.x - 1, r.y - 1, r.width + 2, r.height + 2)
        first = on_page[0] if on_page else None
        if first is not None and inspector.label:
            ctx.font = ADORNMENT_LABEL_FONT
            w = ctx.measure_text(inspector.label).width + ADORNMENT_LABEL_PAD_X
            tx = first.x - 1
            ty = first.y - 1 - ADORNMENT_TAB_H
            ctx.fill_style = "#3879d9"
            ctx.begin_path()
            ctx.round_rect(tx, ty, w, ADORNMENT_TAB_H, [3, 3, 0, 0])
            ctx.fill()
            ctx.fill_style = "#ffffff"
            ctx.fill_text(
                inspector.label, tx + ADORNMENT_LABEL_OFFSET_X,
                ty + ADORNMENT_LABEL_OFFSET_Y,
            )

    # 10. blocks: text fragments (one ``fill_text`` each), images, table grids
    ctx.text_baseline = "alphabetic"
    for block in page.blocks:
        if in_band(block):
            paint_block(ctx, block, page.index, inputs)

    # 11. column separator rules (w:cols/@w:sep) - thin vertical lines in gaps.
    if page.column_separators_x:
        ctx.stroke_style = theme.column_separator
        ctx.line_width = 1
        for x in page.column_separators_x:
            sx = _round(x) + 0.5
            ctx.begin_path()
            ctx.move_to(sx, page.content_top_px)
            ctx.line_to(sx, page.content_bottom_px)
            ctx.stroke()

    # 12. footnote / endnote separator rule (1/3 content width, OOXML style)
    for rule_y in (page.footnote_rule_y, page.endnote_rule_y):
        if rule_y is None:
            continue
        content_w = page.width_px - page.margin_px.left - page.margin_px.right
        ctx.stroke_style = theme.footnote_rule
        ctx.line_width = 1
        ctx.begin_path()
        ctx.move_to(page.margin_px.left, rule_y + 0.5)
        ctx.line_to(
            page.margin_px.left + content_w * FOOTNOTE_RULE_WIDTH_FRACTION,
            rule_y + 0.5,
        )
        ctx.stroke()

    # 13. margin line numbers (w:lnNumType) - pre-measured, right-aligned labels.
    if page.line_numbers:
        ctx.text_baseline = "alphabetic"
        for ln in page.line_numbers:
            ctx.font = _font_for(ln.style, inputs)
            ctx.fill_style = ln.style.color
            ctx.fill_text(ln.text, ln.x, ln.baseline)

    # 15. review track-changes overlays (over text): insertion underlines,
    # deletion strikes, margin change-bars + comment pins.
    for r in inputs.review.inserts:
        if r.page_index != page.index:
            continue
        ctx.fill_style = r.color
        ctx.fill_rect(r.x, r.y + r.height - 2, r.width, 1.6)  # underline at the baseline
    for r in inputs.review.deletes:
        if r.page_index != page.index:
            continue
        ctx.fill_style = r.color
        ctx.fill_rect(r.x, r.y + r.height / 2 - 0.8, r.width, 1.6)  # strike the middle
    for r in inputs.review.change_bars:
        if r.page_index != page.index:
            continue
        ctx.fill_style = r.color
        ctx.fill_rect(r.x, r.y, r.width, r.height)
    for pin in inputs.review.pins:
        if pin.page_index != page.index:
            continue
        ctx.begin_path()
        ctx.arc(pin.x, pin.y + PIN_OFFSET_PX, PIN_RADIUS_PX, 0, math.pi * 2)
        ctx.fill_style = theme.review_pin_resolved if pin.resolved else pin.color
        ctx.fill()
        ctx.line_width = 1
        ctx.stroke_style = theme.review_pin_stroke
        ctx.stroke()

    # 16. embedder custom decorations (over text): underlines, stroked boxes,
    # and anchored badges. See the decorations API.
    for r in inputs.decorations.underlines:
        if r.page_index != page.index:
            continue
        t = 1.6 if r.thickness is None else r.thickness
        ctx.fill_style = r.color
        ctx.fill_rect(r.x, r.y + r.height - t, r.width, t)
    for r in inputs.decorations.boxes:
        if r.page_index != page.index:
            continue
        ctx.stroke_style = r.color
        ctx.line_width = 1 if r.thickness is None else r.thickness
        ctx.stroke_rect(r.x, r.y, r.width, r.height)
    for badge in inputs.decorations.badges:
        if badge.page_index != page.index:
            continue
        if badge.label is not None and badge.label != "":
            # A rounded pill sized to the label, anchored just above the position.
            ctx.font = ADORNMENT_LABEL_FONT
            w = ctx.measure_text(badge.label).width + 8
            h = BADGE_HEIGHT
            bx = badge.x
            by = badge.y - h - 1
            ctx.fill_style = badge.color
            ctx.begin_path()
            ctx.round_rect(bx, by, w, h, 3)
            ctx.fill()
            ctx.fill_style = "#ffffff"
            ctx.fill_text(badge.label, bx + 4, by + h - 4)
        else:
            # A plain dot at the position.
            ctx.begin_path()
            ctx.arc(badge.x, badge.y, BADGE_DOT_RADIUS, 0, math.pi * 2)
            ctx.fill_style = badge.color
            ctx.fill()

    # 17. header/footer affordance: clean full-page-width line on hover or edit.
    active_band: Literal["header", "footer"] | None = inputs.band_edit_mode
    is_editing_band = active_band is not None
    if (
        active_band is None
        and inputs.hovered_band is not None
        and inputs.hovered_band[1] == page.index
    ):
        active_band = inputs.hovered_band[0]
    if active_band is not None:
        content_top = page.content_top_px
        content_bottom = page.content_bottom_px
        if is_editing_band:
            ctx.fill_style = "rgba(255,255,255,0.55)"
            ctx.fill_rect(0, content_top, page.width_px, content_bottom - content_top)
        band_y0 = 0.0 if active_band == "header" else content_bottom
        band_h = content_top if active_band == "header" else (page.height_px - content_bottom)
        ctx.fill_style = "rgba(43,87,154,0.04)" if is_editing_band else "rgba(43,87,154,0.03)"
        ctx.fill_rect(0, band_y0, page.width_px, band_h)
        boundary_y = content_top if active_band == "header" else content_bottom
        ctx.stroke_style = theme.accent
        ctx.line_width = 1.0
        ctx.set_line_dash([4, 3] if is_editing_band else [])
        ctx.begin_path()
        ctx.move_to(0, boundary_y + 0.5)
        ctx.line_to(page.width_px, boundary_y + 0.5)
        ctx.stroke()
        ctx.set_line_dash([])

    # 18. column-resize hover guide: the vertical boundary the pointer will drag
    # (a crisp accent line with a soft grab-zone band behind it).
    col_guide = inputs.col_guide
    if col_guide is not None and col_guide.page_index == page.index:
        gx = col_guide.x
        ctx.save()
        ctx.fill_style = theme.accent
        ctx.global_alpha = 0.16
        ctx.fill_rect(gx - 3, col_guide.y, 6, col_guide.height)  # grab zone (6px grip)
        ctx.global_alpha = 1
        ctx.fill_rect(gx - 0.75, col_guide.y, 1.5, col_guide.height)  # the line itself
        ctx.restore()

    # 18b. row-resize hover guide: the horizontal boundary, same treatment.
    row_guide = inputs.row_guide
    if row_guide is not None and row_guide.page_index == page.index:
        gy = row_guide.y
        ctx.save()
        ctx.fill_style = theme.accent
        ctx.global_alpha = 0.16
        ctx.fill_rect(row_guide.x, gy - 3, row_guide.width, 6)  # grab zone (6px grip)
        ctx.global_alpha = 1
        ctx.fill_rect(row_guide.x, gy - 0.75, row_guide.width, 1.5)  # the line itself
        ctx.restore()

    # 18c. table move handle: OOXML's corner icon - a small box sitting on the
    # table's top-left corner, carrying a four-way arrow you grab to move the
    # whole block. While a gesture is running the handle carries its
    # GHOST: the table itself, drawn translucent under the icon, so a move drag
    # shows the block riding the pointer and a corner drag shows the new size.
    # Same overlay step as the guides, always before the debug stack (step 19
    # paints last).
    handle = inputs.table_move_handle
    if handle is not None and handle.page_index == page.index:
        hx, hy = handle.x, handle.y
        hw, hh = handle.width, handle.height
        cx, cy = hx + hw / 2, hy + hh / 2
        ctx.save()
        ghost = handle.ghost
        if ghost is not None and ghost.width > 0 and ghost.height > 0:
            # The previewed table: a tinted body, a thin frame and the interior
            # grid (column boundaries + row bottoms) - paint first so the icon
            # stays readable on top of its own corner.
            ctx.fill_style = theme.accent
            ctx.global_alpha = 0.12
            ctx.fill_rect(ghost.x, ghost.y, ghost.width, ghost.height)
            ctx.global_alpha = 0.9
            ctx.stroke_style = theme.accent
            ctx.line_width = 1
            ctx.stroke_rect(
                ghost.x + 0.5, ghost.y + 0.5, ghost.width - 1, ghost.height - 1
            )
            if ghost.col_lines or ghost.row_lines:
                ctx.global_alpha = 0.6
                ctx.begin_path()
                for line_x in ghost.col_lines:
                    ctx.move_to(line_x, ghost.y)
                    ctx.line_to(line_x, ghost.y + ghost.height)
                for line_y in ghost.row_lines:
                    ctx.move_to(ghost.x, line_y)
                    ctx.line_to(ghost.x + ghost.width, line_y)
                ctx.stroke()
            ctx.global_alpha = 1
        ctx.fill_style = "#ffffff"  # opaque ground: the icon reads over the cell text
        ctx.fill_rect(hx, hy, hw, hh)
        ctx.stroke_style = theme.accent
        ctx.line_width = 2
        ctx.stroke_rect(hx + 1, hy + 1, hw - 2, hh - 2)  # crisp 2px frame
        # The four-way arrow: a cross through the centre with a chevron at each
        # tip (OOXML's move cursor, drawn where the pointer grabs). 2px strokes
        # and wider chevrons keep it legible at 14px.
        arm = 3.0
        inset = 4.0
        ctx.begin_path()
        ctx.move_to(hx + inset, cy)
        ctx.line_to(hx + hw - inset, cy)
        ctx.move_to(cx, hy + inset)
        ctx.line_to(cx, hy + hh - inset)
        for tipx, sx in ((hx + inset, 1.0), (hx + hw - inset, -1.0)):
            ctx.move_to(tipx + sx * arm, cy - arm)
            ctx.line_to(tipx, cy)
            ctx.line_to(tipx + sx * arm, cy + arm)
        for tipy, sy in ((hy + inset, 1.0), (hy + hh - inset, -1.0)):
            ctx.move_to(cx - arm, tipy + sy * arm)
            ctx.line_to(cx, tipy)
            ctx.line_to(cx + arm, tipy + sy * arm)
        ctx.stroke()
        ctx.restore()

    # 19. develop-mode layout overlays - on top of everything so the structure
    # is visible over the text. Each kind strokes from the live layout tree.
    if inputs.debug_overlays:
        draw_debug_overlays(ctx, page, inputs.debug_overlays)

    if band is not None:
        ctx.restore()
