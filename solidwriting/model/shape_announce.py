# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Accessible names and live-region strings for shapes."""

from __future__ import annotations

import math
import re
from typing import Final

from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.model.document import ShapeBlock, ShapePreset
from solidwriting.model.text import text_of_runs

__all__ = [
    "describe_shape_moved",
    "describe_shape_rotated",
    "describe_shape_selected",
    "shape_accessible_name",
    "shape_geometry_label",
    "shape_text",
]

#: Friendly, screen-reader-spoken names for each preset geometry (the OOXML
#: ``a:prstGeom@prst`` tokens themselves - "roundRect", "rightArrow" - read poorly).
PRESET_LABELS: Final[dict[ShapePreset, str]] = {
    "rect": "Rectangle",
    "roundRect": "Rounded rectangle",
    "ellipse": "Ellipse",
    "triangle": "Triangle",
    "diamond": "Diamond",
    "rightArrow": "Right arrow",
    "leftArrow": "Left arrow",
    "line": "Line",
    "pentagon": "Pentagon",
    "hexagon": "Hexagon",
    "star5": "5-point star",
    "parallelogram": "Parallelogram",
    "trapezoid": "Trapezoid",
    "upArrow": "Up arrow",
    "downArrow": "Down arrow",
}

#: Longest text-box excerpt folded into an accessible name before it's truncated -
#: keeps a paragraph-long text box from producing a sentence-long announcement.
NAME_TEXT_CAP: Final = 80


def _round_half_up(x: float) -> int:
    """Round to the nearest integer with halves going up.

    This avoids banker's rounding because the announcement strings embed these
    integers.
    """
    return math.floor(x + 0.5)


def shape_geometry_label(shape: ShapeBlock) -> str:
    """The human label for a shape's geometry: a group reports its member count, a
    custom-geometry (freeform) shape is a generic "Shape", otherwise the preset's
    friendly name (with an unknown preset falling back to "Shape").
    """
    if shape.group is not None:
        n = len(shape.group.children)
        return f"Group of {n} {'shape' if n == 1 else 'shapes'}"
    if shape.geometry.custom is not None:
        return "Shape"
    # Fall back to "Shape" for an unknown runtime preset (a cast import)
    # instead of raising KeyError.
    return PRESET_LABELS.get(shape.geometry.preset, "Shape")


def shape_text(shape: ShapeBlock) -> str:
    """The shape's text-box text flattened to a single trimmed line (paragraphs joined
    by spaces); "" when the shape has no body or only whitespace.
    """
    if shape.text is None:
        return ""
    joined = " ".join(text_of_runs(p.runs) for p in shape.text.blocks)
    return re.sub(r"\s+", " ", joined).strip()


def shape_accessible_name(shape: ShapeBlock) -> str:
    """A shape's accessible name: the geometry label, plus its text (capped) when it
    carries any - e.g. ``Rectangle``, ``Rectangle: Hello world``,
    ``Group of 3 shapes``. Used as the selection-frame accessible name and as the
    spine of every announcement.
    """
    label = shape_geometry_label(shape)
    text = shape_text(shape)
    if not text:
        return label
    # The cap counts UTF-16 code units, the unit the docx boundary uses.
    if u16_len(text) > NAME_TEXT_CAP:
        return f"{label}: {u16_slice(text, 0, NAME_TEXT_CAP)}…"
    return f"{label}: {text}"


def describe_shape_selected(shape: ShapeBlock) -> str:
    """Live-region message when a shape becomes the selected object."""
    return f"{shape_accessible_name(shape)}, selected"


def describe_shape_moved(shape: ShapeBlock, offset_x_px: float, offset_y_px: float) -> str:
    """Live-region message when a shape is moved (anchored-shape drag/nudge commit).
    Offsets are the anchor-relative px lever the move writes, rounded for speech.
    """
    label = shape_geometry_label(shape)
    return f"{label} moved to {_round_half_up(offset_x_px)}, {_round_half_up(offset_y_px)} pixels"


def describe_shape_rotated(shape: ShapeBlock, deg: float) -> str:
    """Live-region message when a shape's rotation is committed; ``deg`` is the new
    normalized rotation ([0,360)), where 0 means the rotation was cleared.
    """
    label = shape_geometry_label(shape)
    if deg == 0:
        return f"{label}, rotation removed"
    return f"{label} rotated to {_round_half_up(deg)} degrees"
