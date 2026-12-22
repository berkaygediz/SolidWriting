# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map paint-surface operations onto reportlab drawing primitives."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from solidwriting.formats.pdf._gradient import PdfGradient
from solidwriting.layout.block_registry import CustomBlockBox, CustomBlockType

__all__ = ["PdfPaintContext", "PdfFontResolver", "render_custom_block_pdf"]

_log = logging.getLogger(__name__)

PdfFontResolver = Callable[[str, bool, bool], str]

WarnFn = Callable[[str, str | None], None]

DEFAULT_SIZE_PX = 10.0
DEFAULT_FAMILY = "sans-serif"

_BOLD_RE = re.compile(r"\b(bold|[6-9]00)\b")
_ITALIC_RE = re.compile(r"\b(italic|oblique)\b")
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)px")
# ``/^["']|["']$/`` has no "before final newline" nuance, hence ``\Z``.
_QUOTE_RE = re.compile(r'^["\']|["\']\Z')


@dataclass(frozen=True, slots=True)
class ParsedFont:

    size_px: float
    family: str
    bold: bool
    italic: bool


def parse_font(font: str) -> ParsedFont:
    """Parse the weight, style, size and family needed for block chrome."""
    bold = _BOLD_RE.search(font) is not None
    italic = _ITALIC_RE.search(font) is not None
    size = _SIZE_RE.search(font)
    size_px = float(size.group(1)) if size else DEFAULT_SIZE_PX
    # Family = everything after the size token; strip quotes, take the first face.
    family = DEFAULT_FAMILY
    if size is not None:
        after = font[size.end() :].strip()
        if after:
            family = _QUOTE_RE.sub("", after.split(",")[0].strip())
    return ParsedFont(size_px=size_px, family=family, bold=bold, italic=italic)


class PaintGradient:
    """A linear or radial gradient recorded for paint time."""

    __slots__ = ("coords", "kind", "stops")

    def __init__(self, kind: Literal["linear", "radial"], coords: tuple[float, ...]) -> None:
        self.kind = kind
        self.coords = coords
        self.stops: list[tuple[float, str]] = []

    def add_color_stop(self, offset: float, color: str) -> None:
        self.stops.append((offset, color))


Style = str | PaintGradient

#: One buffered path command and its arguments.
_PathSeg = tuple[str, tuple[float, ...]]


@dataclass(frozen=True, slots=True)
class PdfTextMetrics:

    width: float


def _round_rect_radii(
    radius: float | Sequence[float | Sequence[float]], width: float, height: float
) -> tuple[float, ...]:
    """Expand corner shorthand and proportionally fit radii to the rectangle."""
    items: list[Any] = list(radius) if isinstance(radius, Sequence) else [radius]
    if len(items) == 1:
        items *= 4
    elif len(items) == 2:
        items = [items[0], items[1], items[0], items[1]]
    elif len(items) == 3:
        items = [items[0], items[1], items[2], items[1]]
    else:
        items = items[:4]
    items += [0.0] * (4 - len(items))
    values: list[float] = []
    for item in items:
        pair = list(item) if isinstance(item, Sequence) else [item]
        horizontal = max(0.0, float(pair[0])) if pair else 0.0
        vertical = max(0.0, float(pair[1])) if len(pair) > 1 else horizontal
        values.extend((horizontal, vertical))
    tl_h, tl_v, tr_h, tr_v, br_h, br_v, bl_h, bl_v = values
    shrink = 1.0
    for first, second, side in (
        (tl_h, tr_h, width), (tr_v, br_v, height),
        (br_h, bl_h, width), (bl_v, tl_v, height),
    ):
        if first + second > side:
            shrink = min(shrink, side / (first + second))
    return tuple(value * shrink for value in values)


def _replay_round_rect(doc: Any, args: tuple[float, ...]) -> None:
    """Replay independent elliptical corner arcs as cubic Bézier segments."""
    x, y, w, h, tl_h, tl_v, tr_h, tr_v, br_h, br_v, bl_h, bl_v = args
    k = 4 * (math.sqrt(2) - 1) / 3
    doc.move_to(x + tl_h, y)
    doc.line_to(x + w - tr_h, y)
    if tr_h > 0 and tr_v > 0:
        doc.bezier_curve_to(x + w - tr_h * (1 - k), y, x + w, y + tr_v * (1 - k),
                            x + w, y + tr_v)
    else:
        doc.line_to(x + w, y)
    doc.line_to(x + w, y + h - br_v)
    if br_h > 0 and br_v > 0:
        doc.bezier_curve_to(x + w, y + h - br_v * (1 - k),
                            x + w - br_h * (1 - k), y + h, x + w - br_h, y + h)
    else:
        doc.line_to(x + w, y + h)
    doc.line_to(x + bl_h, y + h)
    if bl_h > 0 and bl_v > 0:
        doc.bezier_curve_to(x + bl_h * (1 - k), y + h, x, y + h - bl_v * (1 - k),
                            x, y + h - bl_v)
    else:
        doc.line_to(x, y + h)
    doc.line_to(x, y + tl_v)
    if tl_h > 0 and tl_v > 0:
        doc.bezier_curve_to(x, y + tl_v * (1 - k), x + tl_h * (1 - k), y, x + tl_h, y)
    else:
        doc.line_to(x, y)
        doc.line_to(x + tl_h, y)
    doc.close_path()


class PdfPaintContext:
    """A minimal paint context over a PDF document.

    Drawing is relative to the block's box; the caller translates the PDF
    coordinate system to the block origin first.
    """

    __slots__ = (
        "_dash",
        "_doc",
        "_has_point",
        "_path",
        "_resolve_font",
        "_save_depth",
        "_warn_image",
        "fill_style",
        "font",
        "global_alpha",
        "line_cap",
        "line_join",
        "line_width",
        "stroke_style",
        "text_align",
        "text_baseline",
    )

    def __init__(
        self, doc: Any, resolve_font: PdfFontResolver, warn_image: Callable[[], None] | None = None
    ) -> None:
        self.fill_style: Style = "#000000"
        self.stroke_style: Style = "#000000"
        self.line_width = 1.0
        self.line_cap = "butt"
        self.line_join = "miter"
        self.global_alpha = 1.0
        self.font = "10px sans-serif"
        self.text_align = "start"
        self.text_baseline = "alphabetic"

        self._dash: list[float] = []
        self._save_depth = 0
        # The PDF content stream consumes path operations on fill or stroke,
        # so there is no clearable current path. Keep our own buffer to honor
        # PaintSurface semantics: begin_path() resets it, arc() can start a
        # path, one path can be filled and stroked, and fill_rect() cannot
        # pick up stray segments. Each paint replays the buffer.
        self._path: list[_PathSeg] = []
        self._has_point = False

        self._doc = doc
        self._resolve_font = resolve_font
        self._warn_image = warn_image

    # ---- state ---------------------------------------------------------------

    def save(self) -> None:
        self._doc.save()
        self._save_depth += 1

    def restore(self) -> None:
        if self._save_depth > 0:
            self._save_depth -= 1
            self._doc.restore()

    def balance(self) -> None:
        """Restore any save() the block left unbalanced - so a plugin bug (or a
        throw mid-paint) can't leak graphics state onto the rest of the page.

        """
        while self._save_depth > 0:
            self.restore()

    def translate(self, x: float, y: float) -> None:
        self._doc.translate(x, y)

    def scale(self, x: float, y: float) -> None:
        self._doc.scale(x, y)

    def rotate(self, angle: float) -> None:
        self._doc.rotate(angle * 180 / math.pi)  # the PDF rotation is in degrees

    def transform(self, a: float, b: float, c: float, d: float, e: float, f: float) -> None:
        self._doc.transform(a, b, c, d, e, f)

    def set_transform(self, *_args: Any) -> None:
        """Ignore an absolute transform reset.

        The PDF path has no absolute reset without a save/restore stack, so
        blocks use save/restore plus relative transforms.
        """
        return

    def set_line_dash(self, segments: Sequence[float]) -> None:
        self._dash = [float(v) for v in segments]

    def get_line_dash(self) -> list[float]:
        return list(self._dash)

    # ---- path building (buffered - replayed at paint time) -------------------

    def begin_path(self) -> None:
        self._path = []
        self._has_point = False

    def close_path(self) -> None:
        self._path.append(("Z", ()))

    def move_to(self, x: float, y: float) -> None:
        self._path.append(("M", (x, y)))
        self._has_point = True

    def line_to(self, x: float, y: float) -> None:
        # A line-to with no current subpath starts a new one.
        self._path.append(("M" if not self._has_point else "L", (x, y)))
        self._has_point = True

    def bezier_curve_to(
        self, cp1x: float, cp1y: float, cp2x: float, cp2y: float, x: float, y: float
    ) -> None:
        if not self._has_point:
            self.move_to(cp1x, cp1y)
        self._path.append(("C", (cp1x, cp1y, cp2x, cp2y, x, y)))
        self._has_point = True

    def quadratic_curve_to(self, cpx: float, cpy: float, x: float, y: float) -> None:
        if not self._has_point:
            self.move_to(cpx, cpy)
        self._path.append(("Q", (cpx, cpy, x, y)))
        self._has_point = True

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        x, y = min(x, x + w), min(y, y + h)
        w, h = abs(w), abs(h)
        self._path.append(("R", (x, y, w, h)))
        self._has_point = True

    def round_rect(
        self, x: float, y: float, w: float, h: float,
        radius: float | Sequence[float | Sequence[float]] = 0,
    ) -> None:
        x, y = min(x, x + w), min(y, y + h)
        w, h = abs(w), abs(h)
        if w == 0 or h == 0:
            return
        radii = _round_rect_radii(radius, w, h)
        self._path.append(("RR", (x, y, w, h, *radii)))
        self._has_point = True

    def arc(
        self, cx: float, cy: float, r: float, start: float, end: float, ccw: bool = False
    ) -> None:
        self._append_arc(cx, cy, r, r, start, end, ccw)

    def ellipse(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        rotation: float,
        start: float,
        end: float,
        ccw: bool = False,
    ) -> None:
        if rotation:
            # Rare - approximate by ignoring rotation (documented limitation).
            pass
        self._append_arc(cx, cy, rx, ry, start, end, ccw)

    def arc_to(self, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
        """Trace the tangent arc between the current point and two line points."""
        if r < 0 or not math.isfinite(r):
            return
        if not self._has_point:
            self.move_to(x1, y1)
            return
        x0, y0 = self._current_path_point()
        dx1, dy1 = x0 - x1, y0 - y1
        dx2, dy2 = x2 - x1, y2 - y1
        length1 = math.hypot(dx1, dy1)
        length2 = math.hypot(dx2, dy2)
        if r == 0 or length1 == 0 or length2 == 0:
            self.line_to(x1, y1)
            return
        ux, uy = dx1 / length1, dy1 / length1
        vx, vy = dx2 / length2, dy2 / length2
        theta = math.acos(max(-1.0, min(1.0, ux * vx + uy * vy)))
        if theta < 1e-9 or abs(math.pi - theta) < 1e-9:
            self.line_to(x1, y1)
            return
        reach = r / math.tan(theta / 2)
        bisector = r / math.sin(theta)
        cx, cy = x1 + (ux + vx) * bisector, y1 + (uy + vy) * bisector
        start = math.atan2(y1 + uy * reach - cy, x1 + ux * reach - cx)
        cross = ux * vy - uy * vx
        sweep = (math.pi - theta) * (1 if cross < 0 else -1)
        self._append_arc(cx, cy, r, r, start, start + sweep, sweep < 0)

    def _current_path_point(self) -> tuple[float, float]:
        point = (0.0, 0.0)
        start = point
        for op, args in self._path:
            if op == "M":
                point = start = (args[0], args[1])
            elif op == "L":
                point = (args[0], args[1])
            elif op == "C":
                point = (args[4], args[5])
            elif op == "Q":
                point = (args[2], args[3])
            elif op == "R":
                point = start = (args[0], args[1])
            elif op == "RR":
                point = start = (args[0] + args[4], args[1])
            elif op == "Z":
                point = start
        return point

    def _append_arc(
        self,
        cx: float,
        cy: float,
        rx: float,
        ry: float,
        start: float,
        end: float,
        ccw: bool,
    ) -> None:
        """Append an (elliptical) arc as cubic-bezier segments into the path buffer.

        The arc joins the current point when a subpath is open. On an empty
        subpath its first point starts a new subpath, with no spurious
        connecting line.
        """
        a0 = start
        a1 = end
        if not ccw and a1 - a0 >= math.pi * 2:
            a1 = a0 + math.pi * 2
        elif ccw and a0 - a1 >= math.pi * 2:
            a1 = a0 - math.pi * 2
        elif not ccw and a1 < a0:
            a1 += math.pi * 2 * math.ceil((a0 - a1) / (math.pi * 2))
        elif ccw and a1 > a0:
            a1 -= math.pi * 2 * math.ceil((a1 - a0) / (math.pi * 2))
        segs = max(2, math.ceil(abs(a1 - a0) / (math.pi / 2)))
        da = (a1 - a0) / segs
        k = (4 / 3) * math.tan(da / 4)
        ang = a0
        px = cx + rx * math.cos(ang)
        py = cy + ry * math.sin(ang)
        # Start the arc's subpath when none is open; join it when one is.
        self._path.append(("M" if not self._has_point else "L", (px, py)))
        self._has_point = True
        for _ in range(segs):
            ang2 = ang + da
            x2 = cx + rx * math.cos(ang2)
            y2 = cy + ry * math.sin(ang2)
            c1x = px - k * rx * math.sin(ang)
            c1y = py + k * ry * math.cos(ang)
            c2x = x2 + k * rx * math.sin(ang2)
            c2y = y2 - k * ry * math.cos(ang2)
            self._path.append(("C", (c1x, c1y, c2x, c2y, x2, y2)))
            ang = ang2
            px = x2
            py = y2

    # ---- paint ---------------------------------------------------------------

    def _replay_path(self) -> None:
        """Replay the buffered path as a fresh, self-contained path.

        Each paint starts clean, so the PDF stream never carries stray
        segments between fills or strokes.
        """
        doc = self._doc
        for op, a in self._path:
            if op == "M":
                doc.move_to(a[0], a[1])
            elif op == "L":
                doc.line_to(a[0], a[1])
            elif op == "C":
                doc.bezier_curve_to(a[0], a[1], a[2], a[3], a[4], a[5])
            elif op == "Q":
                doc.quadratic_curve_to(a[0], a[1], a[2], a[3])
            elif op == "R":
                doc.rect(a[0], a[1], a[2], a[3])
            elif op == "RR":
                _replay_round_rect(doc, a)
            else:  # "Z"
                doc.close_path()

    def _apply_dash(self) -> None:
        if self._dash:
            space = self._dash[1] if len(self._dash) > 1 else self._dash[0]
            self._doc.dash(self._dash[0], space=space)
        else:
            self._doc.undash()

    def _fill_arg(self, style: Style) -> str | PdfGradient:
        if isinstance(style, str):
            return style
        if style.kind == "linear":
            c = style.coords
            gradient = self._doc.linear_gradient(c[0], c[1], c[2], c[3])
        else:
            c = style.coords
            gradient = self._doc.radial_gradient(c[0], c[1], c[2], c[3], c[4], c[5])
        for offset, color in style.stops:
            gradient.stop(offset, color)
        return gradient

    def fill(self) -> None:
        self._doc.save()
        self._doc.fill_opacity(self.global_alpha)
        self._replay_path()
        self._doc.fill(self._fill_arg(self.fill_style))
        self._doc.restore()

    def stroke(self) -> None:
        self._doc.save()
        self._doc.stroke_opacity(self.global_alpha)
        self._doc.line_width(self.line_width).line_cap(self.line_cap).line_join(self.line_join)
        self._apply_dash()
        self._replay_path()
        self._doc.stroke(self._fill_arg(self.stroke_style))
        self._doc.restore()

    def fill_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._doc.save()
        self._doc.fill_opacity(self.global_alpha)
        self._doc.rect(x, y, w, h).fill(self._fill_arg(self.fill_style))
        self._doc.restore()

    def stroke_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._doc.save()
        self._doc.stroke_opacity(self.global_alpha).line_width(self.line_width)
        self._apply_dash()
        self._doc.rect(x, y, w, h).stroke(self._fill_arg(self.stroke_style))
        self._doc.restore()

    def clear_rect(self, *_args: Any) -> None:
        return

    def clip(self) -> None:
        self._replay_path()
        self._doc.clip()

    # ---- gradients -----------------------------------------------------------

    def create_linear_gradient(self, x0: float, y0: float, x1: float, y1: float) -> PaintGradient:
        return PaintGradient("linear", (x0, y0, x1, y1))

    def create_radial_gradient(
        self, x0: float, y0: float, r0: float, x1: float, y1: float, r1: float
    ) -> PaintGradient:
        return PaintGradient("radial", (x0, y0, r0, x1, y1, r1))

    # ---- text ----------------------------------------------------------------

    def set_pdf_font(self) -> float:
        """Apply ``font`` to the document through the resolver;"""
        parsed = parse_font(self.font)
        name = self._resolve_font(parsed.family, parsed.bold, parsed.italic)
        self._doc.font(name).font_size(parsed.size_px)
        return parsed.size_px

    def measure_text(self, text: str) -> PdfTextMetrics:
        self.set_pdf_font()
        return PdfTextMetrics(width=self._doc.width_of_string(text))

    def fill_text(self, text: str, x: float, y: float) -> None:
        self.set_pdf_font()
        tx = x
        if self.text_align in ("center", "right", "end"):
            w = self._doc.width_of_string(text)
            tx = x - w / 2 if self.text_align == "center" else x - w
        self._doc.save()
        self._doc.fill_opacity(self.global_alpha)
        self._doc.fill_color(self._fill_arg(self.fill_style))  # gradients included
        # The PDF text baseline maps to the paint context's text_baseline.
        self._doc.text(text, tx, y, line_break=False, baseline=self.text_baseline)
        self._doc.restore()

    def stroke_text(
        self, text: str, x: float, y: float, max_width: float | None = None
    ) -> None:
        """Stroke glyph outlines using the active line and text state."""
        if not hasattr(self._doc, "stroke_text"):
            prev = self.fill_style
            self.fill_style = self.stroke_style
            try:
                self.fill_text(text, x, y)
            finally:
                self.fill_style = prev
            return
        self.set_pdf_font()
        tx = x
        if self.text_align in ("center", "right", "end"):
            w = self._doc.width_of_string(text)
            tx = x - w / 2 if self.text_align == "center" else x - w
        self._doc.save()
        try:
            self._doc.stroke_opacity(self.global_alpha)
            self._doc.stroke_color(self._fill_arg(self.stroke_style))
            self._doc.line_width(self.line_width).line_cap(self.line_cap).line_join(self.line_join)
            self._apply_dash()
            self._doc.stroke_text(text, tx, y, baseline=self.text_baseline)
        finally:
            self._doc.restore()

    # ---- images --------------------------------------------------------------

    def draw_image(self, img: Any, *args: float) -> None:
        """Paint a Qt bitmap, or report a source that cannot be rendered."""
        from solidwriting.formats.pdf.custom_block_image import draw_custom_block_image

        try:
            rendered = draw_custom_block_image(self._doc, img, args, self.global_alpha)
        except Exception:  # noqa: BLE001
            rendered = False
        if not rendered and self._warn_image is not None:
            self._warn_image()


def render_custom_block_pdf(
    doc: Any,
    x: float,
    y: float,
    box: CustomBlockBox,
    type: CustomBlockType,
    data: Any,
    resolve_font: PdfFontResolver,
    warn: WarnFn,
) -> bool:
    """Render a registered custom block into the PDF at (x, y).

    ``paint(ctx, box, data)`` against the PaintSurface-to-PDF shim. Returns True on
    success. The context is clipped to the box and any unbalanced save()s are
    unwound, so a plugin bug can't corrupt the rest of the page.
    """
    ctx = PdfPaintContext(
        doc, resolve_font, lambda: warn("custom-block-image-not-rendered", type.type)
    )
    doc.save()
    doc.translate(x, y)
    doc.rect(0, 0, box.width, box.height).clip()  # keep overpaint inside the block box
    try:
        type.paint(ctx, box, data)
        return True
    except Exception as err:  # noqa: BLE001
        _log.error(
            f'[solidwriting] custom block "{type.type}" paint() threw during PDF export',
            exc_info=err,
        )
        warn("custom-block-paint-failed", type.type)
        return False
    finally:
        ctx.balance()  # unwind any save() the block left open
        doc.restore()  # our own save/translate/clip
