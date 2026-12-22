# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Smart alignment guides, equal-spacing detection, axis lock, and dimension HUD math.

Pure-Python module (zero Qt dependency) used during floating object drag and
resize to snap against page centers, margins, columns, anchor paragraphs, and
sibling objects, plus equal-spacing gap detection between 3+ aligned objects.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from solidwriting.layout.geometry import Rect
from solidwriting.layout.layout_tree import LayoutTree

__all__ = [
    "EqualSpacingIndicator",
    "GuideKind",
    "GuideLine",
    "PageSnapTargets",
    "SnapResult",
    "collect_page_snap_targets",
    "format_dimension_hud",
    "lock_axis_delta",
    "px_to_unit",
    "snap_move_rect",
    "snap_resize_rect",
    "unit_to_px",
]

GuideKind = Literal[
    "page_center",
    "margin",
    "column",
    "paragraph",
    "object",
    "equal_spacing",
]

_PX_PER_INCH = 96.0
_UNIT_DIVISORS: dict[str, tuple[float, str, int]] = {
    "px": (1.0, "px", 0),
    "pt": (_PX_PER_INCH / 72.0, "pt", 1),
    "in": (_PX_PER_INCH, "in", 2),
    "cm": (_PX_PER_INCH / 2.54, "cm", 2),
    "mm": (_PX_PER_INCH / 25.4, "mm", 1),
    "pi": (_PX_PER_INCH / 6.0, "pi", 2),
}


def px_to_unit(px: float, unit: str = "cm") -> float:
    """Convert layout pixels (96 DPI) to the requested measurement unit."""
    div, _suffix, _dec = _UNIT_DIVISORS.get(unit.lower(), _UNIT_DIVISORS["cm"])
    return px / div


def unit_to_px(value: float, unit: str = "cm") -> float:
    """Convert a measurement in ``unit`` back to layout pixels (96 DPI)."""
    div, _suffix, _dec = _UNIT_DIVISORS.get(unit.lower(), _UNIT_DIVISORS["cm"])
    return value * div


def format_dimension_hud(
    x_px: float,
    y_px: float,
    w_px: float,
    h_px: float,
    *,
    unit: str = "cm",
    mode: Literal["move", "resize", "rotate"] = "move",
    angle_deg: float | None = None,
) -> str:
    """Format a compact live HUD label for move, resize, or rotate."""
    if mode == "rotate" and angle_deg is not None:
        return f"{angle_deg:.1f}°"
    div, suffix, dec = _UNIT_DIVISORS.get(unit.lower(), _UNIT_DIVISORS["cm"])
    if mode == "resize":
        w_val = w_px / div
        h_val = h_px / div
        return f"W: {w_val:.{dec}f} {suffix} × H: {h_val:.{dec}f} {suffix}"
    x_val = x_px / div
    y_val = y_px / div
    return f"X: {x_val:.{dec}f} {suffix}, Y: {y_val:.{dec}f} {suffix}"


def lock_axis_delta(dx: float, dy: float, lock: bool) -> tuple[float, float]:
    """Constrain a pointer delta to the dominant axis when ``Shift`` is held."""
    if not lock:
        return dx, dy
    if abs(dx) >= abs(dy):
        return dx, 0.0
    return 0.0, dy


@dataclass(frozen=True, slots=True)
class GuideLine:
    """A single visual snap guide line in page-local document pixels."""

    orientation: Literal["v", "h"]
    pos_px: float
    start_px: float
    end_px: float
    kind: GuideKind
    label: str | None = None


@dataclass(frozen=True, slots=True)
class EqualSpacingIndicator:
    """Visual equal-gap indicator between 3+ aligned objects on the same page."""

    orientation: Literal["h", "v"]
    gap_px: float
    #: Each span is ``(start_along_axis, end_along_axis, cross_axis_center)``.
    spans: tuple[tuple[float, float, float], ...]


@dataclass(frozen=True, slots=True)
class _AxisCandidate:
    pos: float
    start: float
    end: float
    kind: GuideKind


@dataclass(frozen=True, slots=True)
class PageSnapTargets:
    """Pre-collected snap targets for one page."""

    page_index: int
    page_width: float
    page_height: float
    v_targets: tuple[_AxisCandidate, ...]
    h_targets: tuple[_AxisCandidate, ...]
    siblings: tuple[Rect, ...]


@dataclass(frozen=True, slots=True)
class SnapResult:
    """Snapped rectangle together with active visual guides and spacing cues."""

    x: float
    y: float
    width: float
    height: float
    snapped_x: bool
    snapped_y: bool
    guides: tuple[GuideLine, ...]
    spacing: tuple[EqualSpacingIndicator, ...] = ()


def collect_page_snap_targets(
    tree: LayoutTree,
    page_index: int,
    *,
    exclude_id: str | None = None,
    margin_left: float = 72.0,
    margin_right: float = 72.0,
    margin_top: float = 72.0,
    margin_bottom: float = 72.0,
    columns: int = 1,
    column_gap_px: float = 36.0,
    active_paragraph_id: str | None = None,
) -> PageSnapTargets:
    """Collect page center, margins, columns, active paragraph, and sibling objects."""
    pages = tree.pages
    if not (0 <= page_index < len(pages)):
        return PageSnapTargets(
            page_index=page_index,
            page_width=816.0,
            page_height=1056.0,
            v_targets=(),
            h_targets=(),
            siblings=(),
        )
    page = pages[page_index]
    pw = float(page.width_px)
    ph = float(page.height_px)
    v_targets: list[_AxisCandidate] = [
        _AxisCandidate(pw / 2.0, 0.0, ph, "page_center"),
        _AxisCandidate(margin_left, 0.0, ph, "margin"),
        _AxisCandidate(max(margin_left, pw - margin_right), 0.0, ph, "margin"),
    ]
    h_targets: list[_AxisCandidate] = [
        _AxisCandidate(ph / 2.0, 0.0, pw, "page_center"),
        _AxisCandidate(margin_top, 0.0, pw, "margin"),
        _AxisCandidate(max(margin_top, ph - margin_bottom), 0.0, pw, "margin"),
    ]
    # Multi-column edges
    if columns > 1:
        content_w = max(1.0, pw - margin_left - margin_right)
        col_w = (content_w - column_gap_px * (columns - 1)) / columns
        if col_w > 0:
            for ci in range(columns):
                cx0 = margin_left + ci * (col_w + column_gap_px)
                cx1 = cx0 + col_w
                if ci > 0:
                    v_targets.append(_AxisCandidate(cx0, margin_top, ph - margin_bottom, "column"))
                if ci < columns - 1:
                    v_targets.append(_AxisCandidate(cx1, margin_top, ph - margin_bottom, "column"))
    # Active paragraph edges & sibling images/shapes on the same page
    siblings: list[Rect] = []
    for pb in page.blocks:
        if active_paragraph_id and pb.block_id == active_paragraph_id:
            para_h = (
                sum(ln.height for ln in pb.lines)
                if pb.lines
                else 18.0
            )
            para_w = max(1.0, pw - margin_left - margin_right)
            v_targets.append(_AxisCandidate(pb.x, pb.y, pb.y + para_h, "paragraph"))
            v_targets.append(
                _AxisCandidate(pb.x + para_w, pb.y, pb.y + para_h, "paragraph")
            )
            h_targets.append(_AxisCandidate(pb.y, pb.x, pb.x + para_w, "paragraph"))
        if pb.block_id == exclude_id:
            continue
        if pb.image is not None:
            r = Rect(
                page_index=page_index,
                x=pb.x,
                y=pb.y,
                width=pb.image.width,
                height=pb.image.height,
            )
            siblings.append(r)
            _append_sibling_candidates(r, v_targets, h_targets)
        elif pb.shape is not None:
            r = Rect(
                page_index=page_index,
                x=pb.x,
                y=pb.y,
                width=pb.shape.width,
                height=pb.shape.height,
            )
            siblings.append(r)
            _append_sibling_candidates(r, v_targets, h_targets)
    return PageSnapTargets(
        page_index=page_index,
        page_width=pw,
        page_height=ph,
        v_targets=tuple(v_targets),
        h_targets=tuple(h_targets),
        siblings=tuple(siblings),
    )


def _append_sibling_candidates(
    r: Rect,
    v_targets: list[_AxisCandidate],
    h_targets: list[_AxisCandidate],
) -> None:
    top, bottom = r.y, r.y + r.height
    left, right = r.x, r.x + r.width
    v_targets.append(_AxisCandidate(left, top, bottom, "object"))
    v_targets.append(_AxisCandidate(left + r.width / 2.0, top, bottom, "object"))
    v_targets.append(_AxisCandidate(right, top, bottom, "object"))
    h_targets.append(_AxisCandidate(top, left, right, "object"))
    h_targets.append(_AxisCandidate(top + r.height / 2.0, left, right, "object"))
    h_targets.append(_AxisCandidate(bottom, left, right, "object"))


def _best_axis_snap(
    anchors: tuple[float, ...],
    candidates: tuple[_AxisCandidate, ...],
    tolerance: float,
) -> tuple[float, list[_AxisCandidate]]:
    """Find the smallest delta within ``tolerance`` matching any anchor edge."""
    best_dist = tolerance + 1e-6
    best_delta = 0.0
    matched: list[_AxisCandidate] = []
    for a in anchors:
        for c in candidates:
            delta = c.pos - a
            dist = abs(delta)
            if dist <= tolerance:
                if dist < best_dist - 1e-4:
                    best_dist = dist
                    best_delta = delta
                    matched = [c]
                elif abs(dist - best_dist) <= 1e-4 and abs(delta - best_delta) <= 0.5:
                    matched.append(c)
    if not matched:
        return 0.0, []
    return best_delta, matched


def _detect_equal_spacing(
    x: float,
    y: float,
    w: float,
    h: float,
    siblings: tuple[Rect, ...],
    tolerance: float,
) -> tuple[float | None, float | None, list[EqualSpacingIndicator]]:
    """Detect equal horizontal or vertical spacing among 3+ overlapping siblings."""
    indicators: list[EqualSpacingIndicator] = []
    snap_dx: float | None = None
    snap_dy: float | None = None
    if len(siblings) < 2:
        return None, None, indicators

    # Horizontal equal spacing: siblings that overlap vertically with moving rect
    h_peers = [s for s in siblings if (s.y < y + h and s.y + s.height > y)]
    if len(h_peers) >= 2:
        ordered = sorted(h_peers, key=lambda r: r.x)
        # Check placing moving rect between two neighbors or next to two neighbors
        for i in range(len(ordered) - 1):
            left_obj = ordered[i]
            right_obj = ordered[i + 1]
            # Case A: moving rect is between left_obj and right_obj
            if left_obj.x + left_obj.width <= x + tolerance and x + w <= right_obj.x + tolerance:
                avail = right_obj.x - (left_obj.x + left_obj.width) - w
                if avail >= 2.0:
                    target_x = left_obj.x + left_obj.width + avail / 2.0
                    if abs(target_x - x) <= tolerance:
                        snap_dx = target_x - x
                        gap = avail / 2.0
                        mid_y = y + h / 2.0
                        indicators.append(
                            EqualSpacingIndicator(
                                orientation="h",
                                gap_px=gap,
                                spans=(
                                    (left_obj.x + left_obj.width, target_x, mid_y),
                                    (target_x + w, right_obj.x, mid_y),
                                ),
                            )
                        )
                        break
            # Case B: moving rect is to the right of right_obj matching gap(left, right)
            base_gap = right_obj.x - (left_obj.x + left_obj.width)
            if base_gap >= 2.0:
                target_x_right = right_obj.x + right_obj.width + base_gap
                if abs(target_x_right - x) <= tolerance:
                    snap_dx = target_x_right - x
                    mid_y = y + h / 2.0
                    indicators.append(
                        EqualSpacingIndicator(
                            orientation="h",
                            gap_px=base_gap,
                            spans=(
                                (left_obj.x + left_obj.width, right_obj.x, mid_y),
                                (right_obj.x + right_obj.width, target_x_right, mid_y),
                            ),
                        )
                    )
                    break
                # Case C: moving rect is to the left of left_obj matching gap(left, right)
                target_x_left = left_obj.x - base_gap - w
                if abs(target_x_left - x) <= tolerance:
                    snap_dx = target_x_left - x
                    mid_y = y + h / 2.0
                    indicators.append(
                        EqualSpacingIndicator(
                            orientation="h",
                            gap_px=base_gap,
                            spans=(
                                (target_x_left + w, left_obj.x, mid_y),
                                (left_obj.x + left_obj.width, right_obj.x, mid_y),
                            ),
                        )
                    )
                    break

    # Vertical equal spacing: siblings that overlap horizontally with moving rect
    v_peers = [s for s in siblings if (s.x < x + w and s.x + s.width > x)]
    if len(v_peers) >= 2:
        ordered_v = sorted(v_peers, key=lambda r: r.y)
        for i in range(len(ordered_v) - 1):
            top_obj = ordered_v[i]
            bot_obj = ordered_v[i + 1]
            if top_obj.y + top_obj.height <= y + tolerance and y + h <= bot_obj.y + tolerance:
                avail_v = bot_obj.y - (top_obj.y + top_obj.height) - h
                if avail_v >= 2.0:
                    target_y = top_obj.y + top_obj.height + avail_v / 2.0
                    if abs(target_y - y) <= tolerance:
                        snap_dy = target_y - y
                        gap_v = avail_v / 2.0
                        mid_x = x + w / 2.0
                        indicators.append(
                            EqualSpacingIndicator(
                                orientation="v",
                                gap_px=gap_v,
                                spans=(
                                    (top_obj.y + top_obj.height, target_y, mid_x),
                                    (target_y + h, bot_obj.y, mid_x),
                                ),
                            )
                        )
                        break
            base_gap_v = bot_obj.y - (top_obj.y + top_obj.height)
            if base_gap_v >= 2.0:
                target_y_bot = bot_obj.y + bot_obj.height + base_gap_v
                if abs(target_y_bot - y) <= tolerance:
                    snap_dy = target_y_bot - y
                    mid_x = x + w / 2.0
                    indicators.append(
                        EqualSpacingIndicator(
                            orientation="v",
                            gap_px=base_gap_v,
                            spans=(
                                (top_obj.y + top_obj.height, bot_obj.y, mid_x),
                                (bot_obj.y + bot_obj.height, target_y_bot, mid_x),
                            ),
                        )
                    )
                    break
                target_y_top = top_obj.y - base_gap_v - h
                if abs(target_y_top - y) <= tolerance:
                    snap_dy = target_y_top - y
                    mid_x = x + w / 2.0
                    indicators.append(
                        EqualSpacingIndicator(
                            orientation="v",
                            gap_px=base_gap_v,
                            spans=(
                                (target_y_top + h, top_obj.y, mid_x),
                                (top_obj.y + top_obj.height, bot_obj.y, mid_x),
                            ),
                        )
                    )
                    break

    return snap_dx, snap_dy, indicators


def snap_move_rect(
    rect: Rect,
    targets: PageSnapTargets,
    *,
    tolerance_px: float = 5.0,
    bypass: bool = False,
) -> SnapResult:
    """Snap a moving object's rectangle to active page & sibling guides."""
    if bypass or tolerance_px <= 0:
        return SnapResult(
            x=rect.x,
            y=rect.y,
            width=rect.width,
            height=rect.height,
            snapped_x=False,
            snapped_y=False,
            guides=(),
            spacing=(),
        )
    dx, v_matches = _best_axis_snap(
        (rect.x, rect.x + rect.width / 2.0, rect.x + rect.width),
        targets.v_targets,
        tolerance_px,
    )
    dy, h_matches = _best_axis_snap(
        (rect.y, rect.y + rect.height / 2.0, rect.y + rect.height),
        targets.h_targets,
        tolerance_px,
    )
    nx = rect.x + dx
    ny = rect.y + dy
    snapped_x = bool(v_matches)
    snapped_y = bool(h_matches)

    eq_dx, eq_dy, eq_indicators = _detect_equal_spacing(
        nx, ny, rect.width, rect.height, targets.siblings, tolerance_px
    )
    if not snapped_x and eq_dx is not None:
        nx += eq_dx
        snapped_x = True
    if not snapped_y and eq_dy is not None:
        ny += eq_dy
        snapped_y = True

    guides: list[GuideLine] = []
    seen_v: set[tuple[int, GuideKind]] = set()
    for c in v_matches:
        key = (round(c.pos), c.kind)
        if key in seen_v:
            continue
        seen_v.add(key)
        guides.append(
            GuideLine(
                orientation="v",
                pos_px=c.pos,
                start_px=min(c.start, ny),
                end_px=max(c.end, ny + rect.height),
                kind=c.kind,
            )
        )
    seen_h: set[tuple[int, GuideKind]] = set()
    for c in h_matches:
        key = (round(c.pos), c.kind)
        if key in seen_h:
            continue
        seen_h.add(key)
        guides.append(
            GuideLine(
                orientation="h",
                pos_px=c.pos,
                start_px=min(c.start, nx),
                end_px=max(c.end, nx + rect.width),
                kind=c.kind,
            )
        )
    return SnapResult(
        x=nx,
        y=ny,
        width=rect.width,
        height=rect.height,
        snapped_x=snapped_x,
        snapped_y=snapped_y,
        guides=tuple(guides),
        spacing=tuple(eq_indicators),
    )


def snap_resize_rect(
    rect: Rect,
    handle: str,
    targets: PageSnapTargets,
    *,
    tolerance_px: float = 5.0,
    min_size_px: float = 16.0,
    bypass: bool = False,
) -> SnapResult:
    """Snap the active edge(s) of a resizing object to page & sibling guides."""
    if bypass or tolerance_px <= 0:
        return SnapResult(
            x=rect.x,
            y=rect.y,
            width=rect.width,
            height=rect.height,
            snapped_x=False,
            snapped_y=False,
            guides=(),
        )
    x, y, w, h = rect.x, rect.y, rect.width, rect.height
    guides: list[GuideLine] = []
    snapped_x = False
    snapped_y = False

    if "w" in handle:
        dx, v_matches = _best_axis_snap((x,), targets.v_targets, tolerance_px)
        if v_matches and w - dx >= min_size_px:
            x += dx
            w -= dx
            snapped_x = True
            for c in v_matches[:1]:
                guides.append(
                    GuideLine("v", c.pos, min(c.start, y), max(c.end, y + h), c.kind)
                )
    elif "e" in handle:
        dx, v_matches = _best_axis_snap((x + w,), targets.v_targets, tolerance_px)
        if v_matches and w + dx >= min_size_px:
            w += dx
            snapped_x = True
            for c in v_matches[:1]:
                guides.append(
                    GuideLine("v", c.pos, min(c.start, y), max(c.end, y + h), c.kind)
                )

    if "n" in handle:
        dy, h_matches = _best_axis_snap((y,), targets.h_targets, tolerance_px)
        if h_matches and h - dy >= min_size_px:
            y += dy
            h -= dy
            snapped_y = True
            for c in h_matches[:1]:
                guides.append(
                    GuideLine("h", c.pos, min(c.start, x), max(c.end, x + w), c.kind)
                )
    elif "s" in handle:
        dy, h_matches = _best_axis_snap((y + h,), targets.h_targets, tolerance_px)
        if h_matches and h + dy >= min_size_px:
            h += dy
            snapped_y = True
            for c in h_matches[:1]:
                guides.append(
                    GuideLine("h", c.pos, min(c.start, x), max(c.end, x + w), c.kind)
                )

    return SnapResult(
        x=x,
        y=y,
        width=w,
        height=h,
        snapped_x=snapped_x,
        snapped_y=snapped_y,
        guides=tuple(guides),
    )
