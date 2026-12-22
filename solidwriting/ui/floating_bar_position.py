# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure placement math for a floating toolbar anchored to a selection/object rect."""

from __future__ import annotations

from dataclasses import dataclass
from math import floor
from typing import Literal

__all__ = [
    "AnchorRect",
    "BarSize",
    "Placement",
    "Viewport",
    "anchor_in_view",
    "place_selection_bar",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class AnchorRect:
    """A viewport rectangle, in client pixels, to anchor against."""

    left: float
    top: float
    width: float
    height: float


@dataclass(frozen=True, slots=True, kw_only=True)
class BarSize:
    """The floating bar's measured size in client pixels."""

    width: float
    height: float


@dataclass(frozen=True, slots=True, kw_only=True)
class Viewport:
    """The client-pixel viewport to place within."""

    width: float
    height: float
    #: Top edge of the usable area in client px (default 0). Set this to the editor
    #: content area's top - i.e. below a fixed ribbon - so bars neither render over
    #: the ribbon nor linger there once the anchor scrolls up behind it.
    top: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Placement:
    """The resolved left and top position of the bar."""

    left: float
    top: float


def _round_half_up(x: float) -> float:
    return float(floor(x + 0.5))


def _viewport_top(viewport: Viewport) -> float:
    return 0.0 if viewport.top is None else viewport.top


def place_selection_bar(
    anchor: AnchorRect,
    bar: BarSize,
    viewport: Viewport,
    *,
    gap: float = 8,
    margin: float = 8,
    top_guard: float = 56,
    mode: Literal["above", "gutter"] = "above",
) -> Placement:
    """Place ``bar`` centred above ``anchor``.

    The bar flips below the anchor when there is no room above ``top_guard``
    and is clamped ``margin`` pixels inside the viewport. In ``"gutter"`` mode
    it sits in the left margin beside the anchor's line instead. Coordinates
    are returned as integer client pixels.
    """
    # Keep clear of the content-area top (below a fixed ribbon): flipping above must
    # not collide with it, and the placed bar must never sit above it.
    guard = max(top_guard, _viewport_top(viewport))

    if mode == "gutter":
        # Gutter mode: sit in the LEFT margin beside the caret's line - so it never
        # overlaps the body text on the line above. Falls back to hugging the
        # viewport margin if the gutter is too narrow.
        left = max(margin, anchor.left - bar.width - gap)
        # vertically centered on the line
        raw_top = anchor.top + anchor.height / 2 - bar.height / 2
        top = min(max(guard, raw_top), max(guard, viewport.height - bar.height - margin))
        return Placement(left=_round_half_up(left), top=_round_half_up(top))

    centered = anchor.left + anchor.width / 2 - bar.width / 2
    max_left = max(margin, viewport.width - bar.width - margin)
    left = min(max(margin, centered), max_left)

    above = anchor.top - bar.height - gap
    below = anchor.top + anchor.height + gap
    # Flip below when there isn't room above the guard; clamp so we never draw above it.
    top = max(below if above < guard else above, _viewport_top(viewport))

    return Placement(left=_round_half_up(left), top=_round_half_up(top))


def anchor_in_view(anchor: AnchorRect, viewport: Viewport, pad: float = 0) -> bool:
    """Whether the anchor is at all within the optionally padded viewport.

    Would hide the bar once the selection scrolls out of view. The top edge
    honours ``viewport.top``, so an anchor that has scrolled up behind the
    ribbon counts as out of view.
    """
    top_edge = _viewport_top(viewport)
    return (
        anchor.top + anchor.height >= top_edge - pad
        and anchor.top <= viewport.height + pad
        and anchor.left + anchor.width >= -pad
        and anchor.left <= viewport.width + pad
    )
