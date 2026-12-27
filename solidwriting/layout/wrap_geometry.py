# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python OOXML floating-object wrap geometry (top-and-bottom & contour polygons)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from unified_libs.ooxml.units import emu_to_px
from unified_libs.xml.fastparse import parse_with_expat
from unified_libs.xml.nodes import attr, children, is_element_node

__all__ = [
    "FloatWrapInfo",
    "parse_wrap_xml",
    "polygon_horizontal_span",
    "scale_wrap_polygon",
]

_WRAP_COORD_SCALE = 21600.0


@dataclass(frozen=True, slots=True)
class FloatWrapInfo:
    """Decoded OOXML ``<wp:wrap*>`` placement rules for one floating object."""

    mode: Literal["square", "tight", "through", "topAndBottom", "none"]
    polygon_norm: tuple[tuple[float, float], ...] | None = None
    dist_l_px: float | None = None
    dist_r_px: float | None = None
    dist_t_px: float | None = None
    dist_b_px: float | None = None


def _local(name: str) -> str:
    return name.rsplit(":", 1)[-1] if ":" in name else name


def _opt_emu_px(raw: str | None) -> float | None:
    if raw is None:
        return None
    try:
        val = int(raw)
    except ValueError:
        return None
    return max(0.0, emu_to_px(val))


def parse_wrap_xml(wrap_xml: str | None) -> FloatWrapInfo | None:
    """Parse ``ImageBlock.wrap_xml`` / ``ShapeBlock.wrap_xml`` into wrap geometry."""
    if not wrap_xml or "<" not in wrap_xml:
        return None
    try:
        nodes = parse_with_expat(wrap_xml)
    except Exception:  # noqa: BLE001
        return None
    if not nodes:
        return None
    root = next((n for n in nodes if is_element_node(n)), None)
    if root is None:
        return None
    lname = _local(root.tagName)
    mode_map: dict[str, Literal["square", "tight", "through", "topAndBottom", "none"]] = {
        "wrapSquare": "square",
        "wrapTight": "tight",
        "wrapThrough": "through",
        "wrapTopAndBottom": "topAndBottom",
        "wrapNone": "none",
    }
    mode = mode_map.get(lname)
    if mode is None:
        return None
    dist_l = _opt_emu_px(attr(root, "distL"))
    dist_r = _opt_emu_px(attr(root, "distR"))
    dist_t = _opt_emu_px(attr(root, "distT"))
    dist_b = _opt_emu_px(attr(root, "distB"))

    poly: tuple[tuple[float, float], ...] | None = None
    if mode in ("tight", "through"):
        poly_el = next((c for c in children(root) if _local(c.tagName) == "wrapPolygon"), None)
        if poly_el is not None:
            pts: list[tuple[float, float]] = []
            for pt in children(poly_el):
                pl = _local(pt.tagName)
                if pl not in ("start", "lineTo"):
                    continue
                xr, yr = attr(pt, "x"), attr(pt, "y")
                if xr is None or yr is None:
                    continue
                try:
                    nx = int(xr) / _WRAP_COORD_SCALE
                    ny = int(yr) / _WRAP_COORD_SCALE
                except ValueError:
                    continue
                pts.append((nx, ny))
            if len(pts) >= 3:
                poly = tuple(pts)

    return FloatWrapInfo(
        mode=mode,
        polygon_norm=poly,
        dist_l_px=dist_l,
        dist_r_px=dist_r,
        dist_t_px=dist_t,
        dist_b_px=dist_b,
    )


def scale_wrap_polygon(
    polygon_norm: Sequence[tuple[float, float]],
    x: float,
    y: float,
    width: float,
    height: float,
) -> tuple[tuple[float, float], ...]:
    """Map normalized 21600-space wrap vertices into page pixel coordinates."""
    return tuple((x + nx * width, y + ny * height) for nx, ny in polygon_norm)


def polygon_horizontal_span(
    polygon: Sequence[tuple[float, float]],
    y0: float,
    y1: float,
) -> tuple[float, float] | None:
    """Return ``(min_x, max_x)`` occupied by ``polygon`` across vertical band ``[y0, y1]``.

    Samples vertices inside ``[y0, y1]`` and every edge crossing ``y0``, ``y1``,
    and the band midpoint so angled and curved contours hug text accurately.
    Returns ``None`` when the polygon does not intersect the band.
    """
    n = len(polygon)
    if n < 3 or y1 < y0:
        return None
    xs: list[float] = []
    ym = 0.5 * (y0 + y1)
    sample_ys = (y0, ym, y1)
    for i in range(n):
        x1, py1 = polygon[i]
        x2, py2 = polygon[(i + 1) % n]
        if y0 <= py1 <= y1:
            xs.append(x1)
        if y0 <= py2 <= y1:
            xs.append(x2)
        lo_y, hi_y = (py1, py2) if py1 <= py2 else (py2, py1)
        if hi_y < y0 or lo_y > y1:
            continue
        dy = py2 - py1
        if abs(dy) < 1e-9:
            continue
        for sy in sample_ys:
            if lo_y <= sy <= hi_y:
                t = (sy - py1) / dy
                xs.append(x1 + t * (x2 - x1))
    if not xs:
        return None
    return min(xs), max(xs)
