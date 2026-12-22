# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Recording paint surface that captures a paint pass as an operation stream."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

from unified_libs.unicode_text.utf16 import u16_len

__all__ = [
    "IMAGE_MARKER",
    "RecordingPaintSurface",
    "ShimTextMetrics",
    "norm_number",
    "norm_string",
    "norm_value",
]

#: Recorded form of a non-JSON argument (a bitmap handle in ``draw_image``).
IMAGE_MARKER: str = "<image>"

_FACTOR = 1e4
#: ``16.0px`` / ``0.0px`` / ``16px`` - every px-unit token in a recorded string.
_PX_TOKEN = re.compile(r"(\d+(?:\.\d+)?)px")
_SIZE_TOKEN = re.compile(r"(\d+(?:\.\d+)?)px")
_DEFAULT_SIZE = 16.0


def norm_number(x: float) -> float:
    r = math.floor(x * _FACTOR + 0.5) / _FACTOR
    return 0.0 if r == 0 else r


def _px_number(digits: str) -> str:
    """Canonical px-token digits: 4-decimal round, integers without ``.0``."""
    v = norm_number(float(digits))
    return str(int(v)) if v == int(v) else repr(v)


def norm_string(s: str) -> str:
    """Canonicalize every ``<number>px`` token in a recorded string."""
    return _PX_TOKEN.sub(lambda m: f"{_px_number(m.group(1))}px", s)


def norm_value(value: Any) -> Any:
    """Normalize one recorded value (see the module docstring)."""
    if value is None or isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return norm_number(value)
    if isinstance(value, str):
        return norm_string(value)
    if isinstance(value, (list, tuple)):
        return [norm_value(v) for v in value]
    return IMAGE_MARKER


class ShimTextMetrics:
    """The deterministic ``measure_text`` result ( shim formula)."""

    __slots__ = (
        "actual_bounding_box_ascent",
        "actual_bounding_box_descent",
        "font_bounding_box_ascent",
        "font_bounding_box_descent",
        "width",
    )

    def __init__(self, size: float, width: float) -> None:
        self.width = width
        self.font_bounding_box_ascent = size * 0.8
        self.font_bounding_box_descent = size * 0.2
        self.actual_bounding_box_ascent = size * 0.8
        self.actual_bounding_box_descent = size * 0.2


def _size_of(font: str) -> float:
    """Parse the px size out of a canvas font string."""
    m = _SIZE_TOKEN.search(font)
    return float(m.group(1)) if m else _DEFAULT_SIZE


def _recorded_prop(name: str) -> property:
    """Build a ctx property that records every write into ``ops``."""

    def getter(self: RecordingPaintSurface) -> Any:
        return self._state.get(name)

    def setter(self: RecordingPaintSurface, value: Any) -> None:
        self.ops.append(["set", name, norm_value(value)])
        self._state[name] = value

    return property(getter, setter)


class RecordingPaintSurface:
    """A :class:`PaintSurface` that records instead of drawing.

    Property writes and method calls append normalized ops (module docstring)
    to :attr:`ops`; nothing is rasterized. ``measure_text`` answers with the
    deterministic shim from the CURRENT ``font`` (the value last recorded).
    """

    __slots__ = ("ops", "_state")

    # recorded properties
    fill_style = _recorded_prop("fill_style")
    stroke_style = _recorded_prop("stroke_style")
    line_width = _recorded_prop("line_width")
    font = _recorded_prop("font")
    text_baseline = _recorded_prop("text_baseline")
    text_align = _recorded_prop("text_align")
    direction = _recorded_prop("direction")
    global_alpha = _recorded_prop("global_alpha")
    composite_mode = _recorded_prop("composite_mode")
    line_cap = _recorded_prop("line_cap")
    line_join = _recorded_prop("line_join")
    word_spacing = _recorded_prop("word_spacing")

    def __init__(self) -> None:
        self.ops: list[list[Any]] = []
        self._state: dict[str, Any] = {}

    # --- recording core ------------------------------------------------------
    def _call(self, name: str, *args: Any) -> None:
        self.ops.append(["call", name, *(norm_value(a) for a in args)])

    # recorded methods
    def save(self) -> None:
        self._call("save")

    def restore(self) -> None:
        self._call("restore")

    def set_transform(
        self, a: float, b: float, c: float, d: float, e: float, f: float
    ) -> None:
        self._call("set_transform", a, b, c, d, e, f)

    def translate(self, x: float, y: float) -> None:
        self._call("translate", x, y)

    def rotate(self, angle: float) -> None:
        self._call("rotate", angle)

    def scale(self, x: float, y: float) -> None:
        self._call("scale", x, y)

    def begin_path(self) -> None:
        self._call("begin_path")

    def close_path(self) -> None:
        self._call("close_path")

    def move_to(self, x: float, y: float) -> None:
        self._call("move_to", x, y)

    def line_to(self, x: float, y: float) -> None:
        self._call("line_to", x, y)

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        self._call("rect", x, y, w, h)

    def arc(self, x: float, y: float, r: float, start: float, end: float) -> None:
        self._call("arc", x, y, r, start, end)

    def arc_to(self, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
        self._call("arc_to", x1, y1, x2, y2, r)

    def ellipse(
        self,
        x: float,
        y: float,
        rx: float,
        ry: float,
        rotation: float,
        start: float,
        end: float,
    ) -> None:
        self._call("ellipse", x, y, rx, ry, rotation, start, end)

    def bezier_curve_to(
        self, cp1x: float, cp1y: float, cp2x: float, cp2y: float, x: float, y: float
    ) -> None:
        self._call("bezier_curve_to", cp1x, cp1y, cp2x, cp2y, x, y)

    def round_rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        radii: float | Sequence[float] = 0.0,
    ) -> None:
        self._call("round_rect", x, y, w, h, radii)

    def fill(self) -> None:
        self._call("fill")

    def stroke(self) -> None:
        self._call("stroke")

    def fill_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._call("fill_rect", x, y, w, h)

    def stroke_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._call("stroke_rect", x, y, w, h)

    def clear_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._call("clear_rect", x, y, w, h)

    def clip(self) -> None:
        self._call("clip")

    def fill_text(self, text: str, x: float, y: float, max_width: float | None = None) -> None:
        if max_width is None:
            self._call("fill_text", text, x, y)
        else:
            self._call("fill_text", text, x, y, max_width)

    def stroke_text(self, text: str, x: float, y: float, max_width: float | None = None) -> None:
        if max_width is None:
            self._call("stroke_text", text, x, y)
        else:
            self._call("stroke_text", text, x, y, max_width)

    def measure_text(self, text: str) -> ShimTextMetrics:
        self._call("measure_text", text)
        size = _size_of(str(self._state.get("font") or "16px"))
        return ShimTextMetrics(size, u16_len(text) * size * 0.5)

    def draw_image(self, img: Any, *args: float) -> None:
        self._call("draw_image", img, *args)

    def set_line_dash(self, segments: Sequence[float]) -> None:
        self._call("set_line_dash", segments)
