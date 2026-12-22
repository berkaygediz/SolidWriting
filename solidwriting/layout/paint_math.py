# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Paint typeset math boxes onto a paint surface."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from unified_libs.math.layout import MathBox

from solidwriting.layout.clones import clone_family_for, first_family_token
from solidwriting.layout.layout_tree import PlacedEquation

__all__ = [
    "PaintSurface",
    "PaintTextMetrics",
    "math_glyph_font",
    "paint_math_box_canvas",
    "paint_math_box_canvas_raw",
]


class PaintTextMetrics(Protocol):
    """The only field of ``ctx.measure_text``'s result that paint ever reads."""

    width: float


class PaintSurface(Protocol):

    # --- properties --------------------
    fill_style: str
    stroke_style: str
    line_width: float
    font: str
    text_baseline: str
    text_align: str
    direction: str
    global_alpha: float
    composite_mode: str
    line_cap: str
    line_join: str
    #: Extra word spacing the painters reset around every text draw.
    word_spacing: str

    # --- methods --------------------------------------
    def save(self) -> None: ...
    def restore(self) -> None: ...
    def set_transform(self, a: float, b: float, c: float, d: float, e: float, f: float) -> None: ...
    def translate(self, x: float, y: float) -> None: ...
    def rotate(self, angle: float) -> None: ...
    def scale(self, x: float, y: float) -> None: ...
    def begin_path(self) -> None: ...
    def close_path(self) -> None: ...
    def move_to(self, x: float, y: float) -> None: ...
    def line_to(self, x: float, y: float) -> None: ...
    def rect(self, x: float, y: float, w: float, h: float) -> None: ...
    def arc(self, x: float, y: float, r: float, start: float, end: float) -> None: ...
    def arc_to(self, x1: float, y1: float, x2: float, y2: float, r: float) -> None: ...
    def ellipse(
        self, x: float, y: float, rx: float, ry: float, rotation: float, start: float, end: float
    ) -> None: ...
    def bezier_curve_to(
        self, cp1x: float, cp1y: float, cp2x: float, cp2y: float, x: float, y: float
    ) -> None: ...
    def round_rect(
        self, x: float, y: float, w: float, h: float, radii: float | Sequence[float] = 0.0
    ) -> None: ...
    def fill(self) -> None: ...
    def stroke(self) -> None: ...
    def fill_rect(self, x: float, y: float, w: float, h: float) -> None: ...
    def stroke_rect(self, x: float, y: float, w: float, h: float) -> None: ...
    def clear_rect(self, x: float, y: float, w: float, h: float) -> None: ...
    def clip(self) -> None: ...
    def fill_text(self, text: str, x: float, y: float, max_width: float | None = None) -> None: ...
    def stroke_text(
        self, text: str, x: float, y: float, max_width: float | None = None
    ) -> None: ...
    def measure_text(self, text: str) -> PaintTextMetrics: ...
    def draw_image(self, img: Any, *args: float) -> None: ...
    def set_line_dash(self, segments: Sequence[float]) -> None: ...


def math_glyph_font(family: str, size_px: float, italic: bool, bold: bool) -> str:
    """Canvas font string for a math glyph.

    clone the layout measured with so painted widths match the reserved boxes
    exactly.
    """
    clone = clone_family_for(first_family_token(family))[0]
    return f"{'italic ' if italic else ''}{'700' if bold else '400'} {size_px}px {clone}"


def paint_math_box_canvas_raw(
    ctx: PaintSurface,
    box: MathBox,
    origin_x: float,
    baseline_y: float,
    family: str,
    color: str,
) -> None:
    """Draw a raw MathBox at an absolute (origin_x, baseline_y).

    offsets are relative to the math baseline. Used for both block equations
    (baseline = block.y + box.ascent) and inline equations (baseline = the text
    line baseline).
    """
    ctx.text_baseline = "alphabetic"
    ctx.word_spacing = "0px"
    ctx.fill_style = color
    for r in box.rules:
        ctx.fill_rect(origin_x + r.x, baseline_y + r.y, r.w, r.h)
    for g in box.glyphs:
        ctx.font = math_glyph_font(family, g.size_px, g.italic, g.bold)
        if g.scale_x != 1.0:
            ctx.save()
            ctx.translate(origin_x + g.x, baseline_y + g.y)
            ctx.scale(g.scale_x, 1.0)
            ctx.fill_text(g.text, 0.0, 0.0)
            ctx.restore()
            continue
        ctx.fill_text(g.text, origin_x + g.x, baseline_y + g.y)


def paint_math_box_canvas(
    ctx: PaintSurface,
    eq: PlacedEquation,
    origin_x: float,
    baseline_y: float,
    family: str,
    color: str,
) -> None:
    """Paint a placed equation's typeset box (block or inline).

    """
    paint_math_box_canvas_raw(ctx, eq.box, origin_x, baseline_y, family, color)
