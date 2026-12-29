# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared paint styling constants and per-run styling decisions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from solidwriting.layout.clones import SUB_SUPER_SCALE
from solidwriting.layout.prepare_cache import SMALL_CAPS_SCALE
from solidwriting.model.document import (
    CharStyle,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    ShapeDash,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    TabLeader,
    UnderlineStyle,
)
from solidwriting.model.units import pt_to_px

if TYPE_CHECKING:
    from solidwriting.layout.layout_tree import ParaDecor, PlacedShape

__all__ = [
    "ACCENT_BLUE",
    "ANCHOR_TEXT_COLOR",
    "BULLET_DISC",
    "BULLET_RING",
    "BULLET_SQUARE",
    "COLUMN_SEPARATOR_COLOR",
    "DEFAULT_GRID_COLOR",
    "EXTERNAL_LINK_COLOR",
    "FOOTNOTE_RULE_COLOR",
    "FOOTNOTE_RULE_WIDTH_FRACTION",
    "FORMATTING_MARK_COLOR",
    "HYPERLINK_BLUES",
    "IMAGE_PLACEHOLDER_COLOR",
    "MATH_TEXT_COLOR",
    "PARA_BORDER_PAD_PX",
    "SHAPE_DEFAULT_FILL",
    "SHAPE_DEFAULT_STROKE_COLOR",
    "SHAPE_DEFAULT_STROKE_WIDTH_PT",
    "SMALL_CAPS_SCALE",
    "SUB_SUPER_SCALE",
    "TOC_LEADER_COLOR",
    "UNDERLINE_OFFSET_PX",
    "BulletDisc",
    "BulletRing",
    "BulletShape",
    "BulletSquare",
    "PageBorderSegment",
    "ParaDecorBox",
    "ResolvedShapePaint",
    "ResolvedStroke",
    "RunPaint",
    "UnderlinePlan",
    "WavePoint",
    "bullet_shape_for",
    "cell_border_dash",
    "cell_border_width",
    "decoration_thickness",
    "double_border_gap",
    "double_strike_offsets",
    "double_underline_gap",
    "leader_dash",
    "leader_width",
    "normalize_link_blue",
    "page_border_segments",
    "para_decor_box",
    "resolve_shape_paint",
    "run_paint",
    "run_vertical_shift",
    "shape_dash_array",
    "strike_offset",
    "toc_leader_dots",
    "underline_plan",
    "underline_wave_points",
    "vertical_shift",
    "width_scale",
]

# --- colours ---------------------------------------------------------------
#: Unstyled/native table grid (when a cell carries no explicit borders).
DEFAULT_GRID_COLOR: str = "#c0c4c9"
#: External hyperlinks paint in this blue (OOXML's affordance).
EXTERNAL_LINK_COLOR: str = "#0b57d0"
#: UI-accent blue for editor chrome affordances (e.g. the band-edit boundary).
ACCENT_BLUE: str = "#1a73e8"
#: In-document anchors that inherited a Hyperlink blue read as plain text.
ANCHOR_TEXT_COLOR: str = "#202124"
FOOTNOTE_RULE_COLOR: str = "#80868b"
#: Non-printing formatting marks (space dots, tab arrows, pilcrows, line breaks)
#: drawn only when "show formatting marks" is on. A muted gray-blue, like OOXML.
FORMATTING_MARK_COLOR: str = "#7a8aa0"
#: Default dot-leader colour; a TOC entry paints its leader in the entry's own
#: text colour, so this only seeds the editor theme.
TOC_LEADER_COLOR: str = "#9aa0a6"
IMAGE_PLACEHOLDER_COLOR: str = "#f1f3f4"
#: Display math paints in the automatic text ink: an equation block carries no
#: run colour, and OOXML draws it in the paragraph's black.
MATH_TEXT_COLOR: str = "#000000"

# --- drawing shapes --------------------------------------------------------
#: Theme-neutral defaults for a shape whose fill/stroke are absent (an author
#: can still request an explicit no-fill / no-outline via ``{ none: true }``).
SHAPE_DEFAULT_FILL: str = "#d9e2f0"
SHAPE_DEFAULT_STROKE_COLOR: str = "#41719c"
SHAPE_DEFAULT_STROKE_WIDTH_PT: float = 1.0


def shape_dash_array(dash: ShapeDash | None, width_px: float) -> tuple[float, ...]:
    """The on/off px pattern for an outline dash preset, scaled by stroke width.

    proportionally longer dashes (matching OOXML/DrawingML). An empty tuple
    (solid, or absent) means "no dash" - the painters skip setLineDash. Shared
    by the canvas renderer and the PDF painter so a dashed outline is
    pixel-identical on screen and in the export.
    """
    w = max(1.0, width_px)
    if dash == "dot":
        return (w, 2 * w)
    if dash == "dash":
        return (4 * w, 3 * w)
    if dash == "lgDash":
        return (8 * w, 3 * w)
    if dash == "dashDot":
        return (4 * w, 3 * w, w, 3 * w)
    return ()  # "solid" / None


@dataclass(frozen=True, slots=True)
class ResolvedStroke:
    """A resolved shape outline: colour + px width + ready-to-use dash pattern.

    ``stroke`` object (``{ color, widthPx, dash }``).
    """

    color: str
    width_px: float
    #: Empty = solid.
    dash: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class ResolvedShapePaint:
    """Concrete fill + stroke for a placed shape.

    (``{ fill, stroke }``). ``fill``/``stroke`` are ``None`` when there is
    nothing to paint (explicit ``none``, or a line's absent fill).
    """

    fill: str | None
    stroke: ResolvedStroke | None


def resolve_shape_paint(shape: PlacedShape) -> ResolvedShapePaint:
    """Resolve a placed shape's fill + stroke into concrete paint values.

    consume this (keeping them in lockstep). ``fill``/``stroke`` come back
    ``None`` when there is nothing to paint (explicit ``none``, or a line's
    absent fill). A resolved stroke carries its dash as a ready-to-use px
    pattern (empty = solid).
    """
    # Fill: explicit color, explicit none → None, absent → default (but a preset
    # line is a stroke-only geometry, so it never fills; a custom path always may).
    fill: str | None
    if isinstance(shape.fill, ShapeFillNone):
        fill = None
    elif isinstance(shape.fill, ShapeFillSolid):
        fill = shape.fill.color
    else:
        fill = None if (shape.preset == "line" and not shape.custom) else SHAPE_DEFAULT_FILL
    # Stroke: explicit (unless none), absent → default.
    stroke: ResolvedStroke | None
    if isinstance(shape.stroke, ShapeStrokeNone):
        stroke = None
    elif isinstance(shape.stroke, ShapeStrokeSolid):
        width_px = max(0.5, pt_to_px(shape.stroke.width_pt))
        stroke = ResolvedStroke(
            color=shape.stroke.color,
            width_px=width_px,
            dash=shape_dash_array(shape.stroke.dash, width_px),
        )
    else:
        stroke = ResolvedStroke(
            color=SHAPE_DEFAULT_STROKE_COLOR,
            width_px=pt_to_px(SHAPE_DEFAULT_STROKE_WIDTH_PT),
            dash=(),
        )
    return ResolvedShapePaint(fill=fill, stroke=stroke)


#: Office "Hyperlink" character-style blues, normalised to text colour when they
#: arrive on an in-document anchor (TOC/cross-ref) so those read as plain text.
HYPERLINK_BLUES: frozenset[str] = frozenset(
    ("#0563c1", "#0000ff", "#0000ee", "#0b57d0", "#0066cc", "#1155cc"),
)


def normalize_link_blue(color: str) -> str:
    """A leader/TOC colour that inherited a Hyperlink blue → text colour.

    """
    return ANCHOR_TEXT_COLOR if color.lower() in HYPERLINK_BLUES else color


# --- sub/superscript -------------------------------------------------------
# Sub/superscript is MEASURED and PAINTED at this fraction of the run size
# (metrics.charStyleToFont scales the font; the painters scale to match).
_SUPER_SHIFT = -0.38
_SUB_SHIFT = 0.16


def vertical_shift(vertical: Literal["sub", "super"] | None, font_size_px: float) -> float:
    """Baseline shift (px) for a sub/superscript run - fraction of ORIGINAL size.

    """
    if vertical == "super":
        return _SUPER_SHIFT * font_size_px
    if vertical == "sub":
        return _SUB_SHIFT * font_size_px
    return 0.0


def run_vertical_shift(style: CharStyle) -> float:
    """Total baseline shift (px, DOWN = positive) a run paints with.

    shift PLUS the explicit w:position raise/lower (positionPx>0 raises ⇒ shifts
    up, i.e. subtracts). Both painters add this to the baseline.
    """
    position_px = style.position_px if style.position_px is not None else 0.0
    return vertical_shift(style.vertical_align, style.font_size_px) - position_px


def width_scale(style: CharStyle) -> float:
    """Horizontal glyph scale factor for a run (OOXML w:w). 1 = no scaling.

    scaled advance; the painters stretch the glyphs to match.
    """
    pct = style.width_scale_pct
    return pct / 100 if pct is not None and pct > 0 else 1.0


def double_strike_offsets(font_size_px: float) -> tuple[float, float]:
    """The two rule offsets (px, relative to the baseline) of a double strike.

    w:dstrike) - straddling the single-strike line so both rules stay on the
    glyph body. Shared by the canvas + PDF painters.
    """
    base = strike_offset(font_size_px)
    gap = max(1.5, font_size_px / 11)
    return (base - gap / 2, base + gap / 2)


# --- small caps ------------------------------------------------------------
# Small-caps (w:smallCaps): originally-lowercase letters are uppercased and
# drawn at this fraction of the run size. The layout BAKES this scale into a
# reduced font_size_px on the affected sub-runs, so the painters need no
# small-caps logic. ~0.78 approximates OOXML's small-cap height across fonts.

# --- text decorations ------------------------------------------------------
def decoration_thickness(font_size_px: float) -> float:
    """Underline / strikethrough thickness (px).

    """
    return max(1.0, font_size_px / 14)


#: Underline distance below the baseline (the run's vShift is added by the
#: caller).
UNDERLINE_OFFSET_PX: float = 1.5


def strike_offset(font_size_px: float) -> float:
    """Strikethrough offset relative to the baseline (above it).

    """
    return -0.28 * font_size_px


@dataclass(frozen=True, slots=True)
class RunPaint:
    """The colour + decoration decision for a run, with link normalisation.

    """

    color: str
    underline: bool
    #: Underline line style - "single" (and link underlines) paint as a plain rule.
    underline_style: UnderlineStyle
    #: Colour of the underline rule: the run's explicit underlineColor when set,
    #: else the (possibly link-normalised) text colour.
    underline_color: str
    strike: bool
    #: External (non-anchor) link - colour/underline follow the run's own style
    #: (OOXML parity); the PDF uses this flag to attach the URI annotation.
    external_link: bool


def run_paint(style: CharStyle) -> RunPaint:
    """Resolve a run's paint colour + underline/strike decisions.

    OOXML parity: an external link carries no colour or underline of its own -
    OOXML paints the run's own (inherited) colour with no link affordance
    (measured on ``a reference schema document``: the
    ``w:hyperlink`` runs carry no ``rStyle``/``w:color`` and OOXML reports
    ``Font.Color = wdColorAutomatic``), so only the model's own style colours
    the run. ``external_link`` stays in :class:`RunPaint` purely so the PDF
    side can attach the URI annotation.
    """
    anchor = style.link is not None and style.link.startswith("#")
    external_link = style.link is not None and not anchor
    raw_color = style.color
    if not isinstance(raw_color, str) or not raw_color.strip() or raw_color.strip().lower() in {
        "none",
        "auto",
    }:
        color = "#202124"
    else:
        color = raw_color
    if anchor and color.lower() in HYPERLINK_BLUES:
        color = ANCHOR_TEXT_COLOR
    underline = bool(style.underline) and not anchor
    if style.underline:
        underline_style: UnderlineStyle = style.underline_style or "single"
    else:
        underline_style = "single"
    raw_ucolor = style.underline_color
    underline_color = (
        raw_ucolor
        if (
            style.underline
            and isinstance(raw_ucolor, str)
            and bool(raw_ucolor.strip())
            and raw_ucolor.strip().lower() not in {"none", "auto"}
        )
        else color
    )
    return RunPaint(
        color=color,
        underline=underline,
        underline_style=underline_style,
        underline_color=underline_color,
        strike=bool(style.strikethrough),
        external_link=external_link,
    )


# --- list bullet glyphs ----------------------------------------------------
# The three default bullet levels are drawn
# as VECTOR SHAPES rather than text in both painters: ◦ (U+25E6 WHITE BULLET) and
# ▪ (U+25AA BLACK SMALL SQUARE) are absent from the bundled PDF Latin font
# subset, so painting them as glyphs yields .notdef/tofu in PDF export
#. A shared shape keeps the on-screen canvas and the PDF identical.

#: U+2022 BULLET - a filled disc.
BULLET_DISC: str = "•"
#: U+25E6 WHITE BULLET - a hollow ring.
BULLET_RING: str = "◦"
#: U+25AA BLACK SMALL SQUARE - a filled square.
BULLET_SQUARE: str = "▪"

# Geometry as a fraction of the marker font size, calibrated against OOXML's
# SymbolMT bullet (a private OOXML sample, 12pt '•' rendered at 32x): ink diameter
# 4.31pt (r 2.16pt = 0.18em), centre 2.82pt right of the marker edge (0.235em)
# and 3.38pt above the baseline (0.282em).
_BULLET_CENTER_X_EM = 0.235
_BULLET_CENTER_Y_EM = 0.282
_DISC_RADIUS_EM = 0.18
_RING_RADIUS_EM = 0.13
_RING_STROKE_EM = 0.05
_SQUARE_SIZE_EM = 0.22


@dataclass(frozen=True, slots=True)
class BulletDisc:
    """A filled disc marker.

    """

    kind: Literal["disc"]
    cx: float
    cy: float
    r: float


@dataclass(frozen=True, slots=True)
class BulletRing:
    """A stroked ring marker.

    """

    kind: Literal["ring"]
    cx: float
    cy: float
    r: float
    line_width: float


@dataclass(frozen=True, slots=True)
class BulletSquare:
    """A filled square marker.

    """

    kind: Literal["square"]
    x: float
    y: float
    size: float


BulletShape = BulletDisc | BulletRing | BulletSquare


def bullet_shape_for(
    text: str, font_size_px: float, x: float, baseline_y: float
) -> BulletShape | None:
    """The vector shape for a default-bullet marker, or ``None`` otherwise.

    other marker text (numbers, custom glyphs) which the painters render as
    text. ``x`` is the marker's left edge and ``baseline_y`` its text baseline -
    the same coordinates the glyph would have been painted at.
    """
    cx = x + font_size_px * _BULLET_CENTER_X_EM
    cy = baseline_y - font_size_px * _BULLET_CENTER_Y_EM
    if text == BULLET_DISC:
        return BulletDisc(kind="disc", cx=cx, cy=cy, r=font_size_px * _DISC_RADIUS_EM)
    if text == BULLET_RING:
        return BulletRing(
            kind="ring",
            cx=cx,
            cy=cy,
            r=font_size_px * _RING_RADIUS_EM,
            line_width=font_size_px * _RING_STROKE_EM,
        )
    if text == BULLET_SQUARE:
        size = font_size_px * _SQUARE_SIZE_EM
        return BulletSquare(kind="square", x=cx - size / 2, y=cy - size / 2, size=size)
    return None


@dataclass(frozen=True, slots=True)
class UnderlinePlan:
    """How an underline of a given style is stroked.

    the canvas + PDF painters so both reproduce double/dotted/dashed/wave
    identically.
    """

    #: Line-dash pattern (canvas setLineDash / PDF dash); () = solid.
    dash: tuple[float, ...]
    #: Stroke two parallel lines (the "double" style).
    double: bool
    #: Stroke a sine wave instead of a straight line (the "wave" style).
    wave: bool
    #: Stroke thickness (px).
    thickness: float


def underline_plan(style: UnderlineStyle, font_size_px: float) -> UnderlinePlan:
    """Resolve an underline style + font size to its concrete stroke plan.

    """
    w = decoration_thickness(font_size_px)
    if style == "double":
        return UnderlinePlan(dash=(), double=True, wave=False, thickness=w)
    if style == "thick":
        return UnderlinePlan(dash=(), double=False, wave=False, thickness=max(2.0, w * 2))
    if style == "dotted":
        return UnderlinePlan(dash=(w, w * 1.5), double=False, wave=False, thickness=w)
    if style == "dash":
        return UnderlinePlan(dash=(w * 3, w * 2), double=False, wave=False, thickness=w)
    if style == "dotDash":
        return UnderlinePlan(
            dash=(w * 3, w * 2, w, w * 2), double=False, wave=False, thickness=w
        )
    if style == "dotDotDash":
        return UnderlinePlan(
            dash=(w * 3, w * 2, w, w * 2, w, w * 2), double=False, wave=False, thickness=w
        )
    if style == "wave":
        return UnderlinePlan(dash=(), double=False, wave=True, thickness=w)
    return UnderlinePlan(dash=(), double=False, wave=False, thickness=w)  # single


def double_underline_gap(thickness: float) -> float:
    """Gap (px) between the two rules of a "double" underline.

    """
    return thickness + 1


@dataclass(frozen=True, slots=True)
class WavePoint:
    """One sampled point of a wavy underline.

    ``{ x, y }`` element type.
    """

    x: float
    y: float


def underline_wave_points(
    x: float, y_center: float, width: float, font_size_px: float
) -> tuple[WavePoint, ...]:
    """Polyline samples of a wavy underline over [x, x+width].

    ``y_center``; both painters stroke through these points so the wave matches
    pixel-for-pixel.
    """
    amp = max(0.75, font_size_px / 18)
    period = max(4.0, font_size_px / 3)
    steps = max(2, math.ceil((width / period) * 4))
    out: list[WavePoint] = []
    for i in range(steps + 1):
        px = x + (width * i) / steps
        out.append(WavePoint(x=px, y=y_center + amp * math.sin((2 * math.pi * (px - x)) / period)))
    return tuple(out)


# --- leaders (tab + TOC) ---------------------------------------------------
def leader_dash(kind: TabLeader) -> tuple[float, ...]:
    """Tab-leader dash pattern; () = solid (underscore/none).

    """
    if kind == "dot":
        return (1.0, 3.0)
    if kind == "dash":
        return (4.0, 3.0)
    return ()


def leader_width(font_size_px: float) -> float:
    """Tab-leader stroke width (px).

    """
    return max(1.0, font_size_px / 14)


def toc_leader_dots(available_px: float, dot_advance_px: float) -> str:
    """Period string that fills a dot leader across ``available_px``.

    OOXML draws a dot leader as period GLYPHS of the entry's own font, so the
    pitch is the font's period advance and the dots share the text colour.
    The caller paints the result like any other run.
    """
    if dot_advance_px <= 0.0:
        return ""
    return "." * max(0, int(available_px // dot_advance_px))

# --- footnote rule ---------------------------------------------------------
#: The separator rule spans this fraction of the content width (OOXML style).
FOOTNOTE_RULE_WIDTH_FRACTION: float = 1 / 3

# --- column separators -----------------------------------------------------
#: Thin gray rule drawn between newspaper columns (w:cols/@w:sep).
COLUMN_SEPARATOR_COLOR: str = "#c0c4c9"

# --- paragraph borders (w:pBdr) --------------------------------------------
#: Border-to-text padding (px) for a paragraph border box (w:pBdr) when no
#: w:space is imported. OOXML's UI default is 1pt but reads cramped on screen;
#: ~4px keeps a wide/double rule clear of the glyphs. The decor box is expanded
#: OUTWARD by this on every side, so the border sits outside the text and the
#: shading fill reaches the border.
PARA_BORDER_PAD_PX: float = 4.0


@dataclass(frozen=True, slots=True)
class ParaDecorBox:
    """The padded paragraph-decoration box, in page (px) coords.

    (``{ x, y, width, height }``).
    """

    x: float
    y: float
    width: float
    height: float


def para_decor_box(x: float, y: float, d: ParaDecor) -> ParaDecorBox:
    """The padded paragraph-decoration box (shading fill + border rectangle).

    ``d.pad`` expands the text box outward; optional vertical overrides let
    adjacent paragraph boxes meet. Both painters use the same geometry.
    """
    p = d.pad or 0
    top = p if d.top_pad is None else d.top_pad
    bottom = p if d.bottom_pad is None else d.bottom_pad
    return ParaDecorBox(x=x - p, y=y - top, width=d.width + 2 * p, height=d.height + top + bottom)


# --- page borders (w:pgBorders) --------------------------------------------
#: Default offset (px) of a page border from the page edge / text when an edge
#: omits w:space. ~24pt is OOXML's typical page-border offset.
PAGE_BORDER_DEFAULT_SPACE = 24.0


@dataclass(frozen=True, slots=True)
class PageBorderSegment:
    """One stroked line segment centerline of a page border, in page (px) coords.

    """

    x1: float
    y1: float
    x2: float
    y2: float
    width_px: float
    color: str
    #: () = solid.
    dash: tuple[float, ...]


def page_border_segments(
    borders: PageBorders,
    page_w: float,
    page_h: float,
    margin: PageMargins,
) -> tuple[PageBorderSegment, ...]:
    """Geometry of a page border box → the line centerlines to stroke.

    canvas renderer and the PDF painter draw identical borders. "double" yields
    two parallel segments; "none"/absent edges are skipped. ``w:space`` is the
    clear distance to the nearest visible stroke edge, not its centerline.
    """
    from_text = borders.offset_from == "text"

    def space(e: PageBorderEdge | None) -> float:
        return PAGE_BORDER_DEFAULT_SPACE if e is None or e.space_px is None else e.space_px

    def stroke_width(e: PageBorderEdge) -> float:
        # w:sz is the actual border width in eighth-points; retain its
        # fractional-pixel conversion while enforcing the schema minimum.
        return max(2.0 / 6.0, e.width_px)

    def centerline(e: PageBorderEdge | None, coordinate: float, inward: float) -> float:
        """Move the line center so the relevant outer stroke edge meets space."""
        if e is None or e.style == "none":
            return coordinate
        width = stroke_width(e)
        if from_text:
            # Text is inside the border box. For double borders, the second
            # stroke is the one nearest the text margin.
            offset = width / 2 + (width + 1 if e.style == "double" else 0)
            return coordinate - inward * offset
        return coordinate + inward * width / 2

    # Each edge's distance, then the box bounds (per-edge space; usually uniform).
    x_l = centerline(
        borders.left,
        margin.left - space(borders.left) if from_text else space(borders.left),
        1.0,
    )
    x_r = (
        centerline(
            borders.right,
            page_w - margin.right + space(borders.right)
            if from_text
            else page_w - space(borders.right),
            -1.0,
        )
    )
    y_t = centerline(
        borders.top,
        margin.top - space(borders.top) if from_text else space(borders.top),
        1.0,
    )
    y_b = (
        centerline(
            borders.bottom,
            page_h - margin.bottom + space(borders.bottom)
            if from_text
            else page_h - space(borders.bottom),
            -1.0,
        )
    )
    out: list[PageBorderSegment] = []

    def push(
        e: PageBorderEdge | None,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
    ) -> None:
        if e is None or e.style == "none":
            return
        w = stroke_width(e)
        color = "#000000" if e.color == "auto" else e.color
        if e.style == "dashed":
            dash: tuple[float, ...] = (w * 3, w * 2)
        elif e.style == "dotted":
            dash = (w, w * 1.5)
        else:
            dash = ()
        out.append(
            PageBorderSegment(x1=x1, y1=y1, x2=x2, y2=y2, width_px=w, color=color, dash=dash)
        )
        if e.style == "double":
            g = w + 1  # inset the second line toward the box interior
            horizontal = y1 == y2
            if horizontal:
                dy = g if y1 < page_h / 2 else -g
                out.append(
                    PageBorderSegment(
                        x1=x1, y1=y1 + dy, x2=x2, y2=y2 + dy, width_px=w, color=color, dash=()
                    )
                )
            else:
                dx = g if x1 < page_w / 2 else -g
                out.append(
                    PageBorderSegment(
                        x1=x1 + dx, y1=y1, x2=x2 + dx, y2=y2, width_px=w, color=color, dash=()
                    )
                )

    push(borders.top, x_l, y_t, x_r, y_t)
    push(borders.bottom, x_l, y_b, x_r, y_b)
    push(borders.left, x_l, y_t, x_l, y_b)
    push(borders.right, x_r, y_t, x_r, y_b)
    return tuple(out)


# --- cell borders ----------------------------------------------------------
def cell_border_width(width_px: float) -> float:
    """Hairlines clamp up so a thin rule stays visible.

    """
    return max(0.5, width_px)


def cell_border_dash(style: str | None, w: float) -> tuple[float, ...]:
    """Dash pattern for a cell edge of stroke width w; () = solid.

    """
    if style == "dashed":
        return (w * 3, w * 2)
    if style == "dotted":
        return (w, w * 1.5)
    return ()


def double_border_gap(w: float) -> float:
    """Offset of the inner stroke of a "double" border.

    """
    return w + 1
