# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Editor UI tuning constants shared across more than one module."""

from __future__ import annotations

__all__ = ["INDENT_STEP_PX", "ZOOM_MAX", "ZOOM_MIN", "ZOOM_STEP", "clamp_zoom"]

#: Absolute zoom minimum the renderer enforces.
ZOOM_MIN: float = 0.25
#: Absolute zoom maximum the renderer enforces.
ZOOM_MAX: float = 5

#: Multiplicative zoom step for the +/- controls and Ctrl+wheel.
ZOOM_STEP: float = 1.1
#: Indent / outdent step in px (0.375in at 96 dpi), per toolbar press.
INDENT_STEP_PX: float = 36


def clamp_zoom(
    zoom: float, zoom_min: float = ZOOM_MIN, zoom_max: float = ZOOM_MAX
) -> float:
    """Clamp an absolute zoom factor into ``[zoom_min, zoom_max]``.

    Zoom is presentational only (no relayout), and the slider stays well
    inside these absolute clamps.
    """
    return min(zoom_max, max(zoom_min, zoom))
