# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Glue-site connectors, Drawing Canvas bounds helpers, and Linked Text Box chains.

Pure-Python module (zero Qt dependency) supporting:
- Shape connection sites (N, E, S, W, NW, NE, SE, SW) and nearest-site glue snapping.
- Straight, Elbow, and Curved connector routing that automatically recomputes
  bounding box and path endpoints when a glued shape moves.
- Drawing Canvas container operations (``fit_canvas_bounds``, ``expand_canvas_bounds``,
  ``scale_canvas_members``).
- Linked Text Box chain validation (cycle prevention, link/unlink helpers).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from solidwriting.layout.geometry import Rect

__all__ = [
    "ConnectionSite",
    "ConnectorBinding",
    "ConnectorKind",
    "ConnectorRoute",
    "DrawingCanvasMetrics",
    "TextBoxLinkChain",
    "expand_canvas_bounds",
    "fit_canvas_bounds",
    "nearest_connection_site",
    "route_connector",
    "scale_canvas_rects",
    "shape_connection_sites",
]

ConnectorKind = Literal["straight", "elbow", "curved"]


@dataclass(frozen=True, slots=True)
class ConnectionSite:
    """One glueable connection point on a shape's perimeter."""

    shape_id: str
    site_index: int
    name: str
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class ConnectorBinding:
    """Binding of one connector's start and end endpoints to optional shape sites."""

    connector_id: str
    kind: ConnectorKind = "straight"
    start_shape_id: str | None = None
    start_site: int = 1  # East
    end_shape_id: str | None = None
    end_site: int = 3  # West
    start_arrow: bool = False
    end_arrow: bool = True


@dataclass(frozen=True, slots=True)
class ConnectorRoute:
    """Computed page-space polyline/curve control points and bounding box."""

    points: tuple[tuple[float, float], ...]
    bbox: Rect


_SITE_FACTORS: tuple[tuple[str, float, float], ...] = (
    ("n", 0.5, 0.0),
    ("e", 1.0, 0.5),
    ("s", 0.5, 1.0),
    ("w", 0.0, 0.5),
    ("nw", 0.0, 0.0),
    ("ne", 1.0, 0.0),
    ("se", 1.0, 1.0),
    ("sw", 0.0, 1.0),
)


def shape_connection_sites(shape_id: str, rect: Rect) -> tuple[ConnectionSite, ...]:
    """Return the 8 canonical connection sites (N, E, S, W + 4 corners) for ``rect``."""
    return tuple(
        ConnectionSite(
            shape_id=shape_id,
            site_index=idx,
            name=name,
            x=rect.x + fx * rect.width,
            y=rect.y + fy * rect.height,
        )
        for idx, (name, fx, fy) in enumerate(_SITE_FACTORS)
    )


def nearest_connection_site(
    px: float,
    py: float,
    shapes: dict[str, Rect],
    *,
    snap_radius_px: float = 16.0,
    exclude_ids: frozenset[str] = frozenset(),
) -> ConnectionSite | None:
    """Find the closest glue site within ``snap_radius_px`` of ``(px, py)``."""
    best: ConnectionSite | None = None
    best_dist = snap_radius_px
    for sid, rect in shapes.items():
        if sid in exclude_ids:
            continue
        for site in shape_connection_sites(sid, rect):
            d = math.hypot(site.x - px, site.y - py)
            if d <= best_dist:
                best_dist = d
                best = site
    return best


def route_connector(
    start_xy: tuple[float, float],
    end_xy: tuple[float, float],
    *,
    kind: ConnectorKind = "straight",
    page_index: int = 0,
) -> ConnectorRoute:
    """Compute routed points and bounding rect for a straight/elbow/curved connector."""
    x0, y0 = start_xy
    x1, y1 = end_xy
    if kind == "elbow":
        mid_x = (x0 + x1) / 2.0
        pts: tuple[tuple[float, float], ...] = (
            (x0, y0),
            (mid_x, y0),
            (mid_x, y1),
            (x1, y1),
        )
    elif kind == "curved":
        mid_x = (x0 + x1) / 2.0
        pts = (
            (x0, y0),
            (mid_x, y0),
            (mid_x, y1),
            (x1, y1),
        )
    else:
        pts = ((x0, y0), (x1, y1))
    min_x = min(p[0] for p in pts)
    min_y = min(p[1] for p in pts)
    max_x = max(p[0] for p in pts)
    max_y = max(p[1] for p in pts)
    bbox = Rect(
        page_index=page_index,
        x=min_x,
        y=min_y,
        width=max(2.0, max_x - min_x),
        height=max(2.0, max_y - min_y),
    )
    return ConnectorRoute(points=pts, bbox=bbox)


@dataclass(frozen=True, slots=True)
class DrawingCanvasMetrics:
    """Bounding box for a Drawing Canvas container."""

    x: float
    y: float
    width: float
    height: float


def fit_canvas_bounds(
    member_rects: tuple[Rect, ...],
    *,
    padding_px: float = 12.0,
) -> DrawingCanvasMetrics | None:
    """Tightly fit a Drawing Canvas around its member shapes with ``padding_px``."""
    if not member_rects:
        return None
    min_x = min(r.x for r in member_rects) - padding_px
    min_y = min(r.y for r in member_rects) - padding_px
    max_x = max(r.x + r.width for r in member_rects) + padding_px
    max_y = max(r.y + r.height for r in member_rects) + padding_px
    return DrawingCanvasMetrics(
        x=max(0.0, min_x),
        y=max(0.0, min_y),
        width=max(32.0, max_x - max(0.0, min_x)),
        height=max(32.0, max_y - max(0.0, min_y)),
    )


def expand_canvas_bounds(
    current: DrawingCanvasMetrics,
    *,
    delta_px: float = 24.0,
) -> DrawingCanvasMetrics:
    """Expand a Drawing Canvas outward uniformly by ``delta_px`` on each edge."""
    nx = max(0.0, current.x - delta_px)
    ny = max(0.0, current.y - delta_px)
    return DrawingCanvasMetrics(
        x=nx,
        y=ny,
        width=current.width + (current.x - nx) + delta_px,
        height=current.height + (current.y - ny) + delta_px,
    )


def scale_canvas_rects(
    canvas: DrawingCanvasMetrics,
    member_rects: tuple[Rect, ...],
    factor: float,
) -> tuple[DrawingCanvasMetrics, tuple[Rect, ...]]:
    """Scale a Drawing Canvas and all inner member rects around the canvas origin."""
    f = max(0.1, min(5.0, float(factor)))
    new_canvas = DrawingCanvasMetrics(
        x=canvas.x,
        y=canvas.y,
        width=max(24.0, canvas.width * f),
        height=max(24.0, canvas.height * f),
    )
    scaled_members = tuple(
        Rect(
            page_index=r.page_index,
            x=canvas.x + (r.x - canvas.x) * f,
            y=canvas.y + (r.y - canvas.y) * f,
            width=max(8.0, r.width * f),
            height=max(8.0, r.height * f),
        )
        for r in member_rects
    )
    return new_canvas, scaled_members


class TextBoxLinkChain:
    """Manages linked text box overflow chains (``source_id -> next_id``) without cycles."""

    __slots__ = ("_next_by_id",)

    def __init__(self) -> None:
        self._next_by_id: dict[str, str] = {}

    def link(self, source_id: str, target_id: str) -> bool:
        """Link ``source_id`` to ``target_id``; returns False if it would create a cycle."""
        if not source_id or not target_id or source_id == target_id:
            return False
        cur: str | None = target_id
        visited: set[str] = {source_id}
        while cur is not None:
            if cur in visited:
                return False
            visited.add(cur)
            cur = self._next_by_id.get(cur)
        self._next_by_id[source_id] = target_id
        return True

    def break_link(self, source_id: str) -> bool:
        """Remove any outgoing link from ``source_id``."""
        return self._next_by_id.pop(source_id, None) is not None

    def next_of(self, source_id: str) -> str | None:
        return self._next_by_id.get(source_id)

    def chain_from(self, start_id: str) -> tuple[str, ...]:
        chain: list[str] = [start_id]
        cur = self._next_by_id.get(start_id)
        seen = {start_id}
        while cur is not None and cur not in seen:
            chain.append(cur)
            seen.add(cur)
            cur = self._next_by_id.get(cur)
        return tuple(chain)
