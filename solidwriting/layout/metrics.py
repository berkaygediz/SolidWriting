# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Vertical font metrics + text width measurement seam."""

from __future__ import annotations

import math
import re
from typing import Protocol, runtime_checkable

from solidwriting.layout.clones import (
    char_style_to_font,
    clone_family_for,
    line_gap_for,
    metrics_for,
)
from solidwriting.layout.custom_registry import active_font_registry

__all__ = [
    "FontMetrics",
    "MeasureContext",
    "TextMetrics",
    "char_style_to_font",
    "clear_metrics_cache",
    "deterministic_context",
    "font_metrics",
    "measure_text_width",
    "set_measure_context",
    "swap_measure_context",
]


@runtime_checkable
class TextMetrics(Protocol):
    width: float
    font_bounding_box_ascent: float
    font_bounding_box_descent: float


@runtime_checkable
class MeasureContext(Protocol):
    """The slice of PaintContext the layout measures through."""

    @property
    def font(self) -> str: ...

    @font.setter
    def font(self, value: str) -> None: ...

    def measure_text(self, text: str) -> TextMetrics: ...


#: OOXML's single-spaced line height, in em, for the faces whose hhea metrics
#: sum to it (Arial/Arimo and Times New Roman/Tinos both report 1.1499em).
_FULL_LINE_EM = 1.15
#: Smallest size (px) at which OOXML's whole-pixel rounding stops mattering.
_FULL_LINE_MIN_PX = 16.0
#: Clones OOXML lays out at exactly 1.15em per single-spaced line.
_FULL_LINE_FAMILIES = frozenset({"Arimo", "Tinos"})


class _SimpleMetrics:
    __slots__ = ("width", "font_bounding_box_ascent", "font_bounding_box_descent")

    def __init__(self, width: float, ascent: float, descent: float) -> None:
        self.width = width
        self.font_bounding_box_ascent = ascent
        self.font_bounding_box_descent = descent


class _DeterministicContext:

    __slots__ = ("_font",)

    def __init__(self) -> None:
        self._font = "16px sans-serif"

    @property
    def font(self) -> str:
        return self._font

    @font.setter
    def font(self, value: str) -> None:
        self._font = value

    def measure_text(self, text: str) -> _SimpleMetrics:
        from unified_libs.unicode_text.utf16 import u16_len

        m = _SIZE_RE.search(self._font)
        size = float(m.group(1)) if m else 16.0
        return _SimpleMetrics(u16_len(text) * size * 0.5, size * 0.8, size * 0.2)


_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)px")

_injected_ctx: MeasureContext | None = None
_measure_context_generation = 0


def _sync_library_measure_context(ctx: MeasureContext | None) -> None:
    """Push the host measurement context into the standalone text/math libraries."""
    from unified_libs.math import _measure as math_measure
    from unified_libs.textprep import measurement as textprep_measurement

    textprep_measurement.set_measure_context(ctx)
    math_measure.set_measure_context(ctx)


def set_measure_context(ctx: MeasureContext | None) -> None:
    """Install a measurement context. ``None`` restores
    the deterministic default."""
    global _injected_ctx
    _injected_ctx = ctx
    _sync_library_measure_context(ctx)
    _invalidate_dependent_caches()


def swap_measure_context(ctx: MeasureContext | None) -> MeasureContext | None:
    global _injected_ctx
    previous = _injected_ctx
    _injected_ctx = ctx
    _sync_library_measure_context(ctx)
    _invalidate_dependent_caches()
    return previous


def _invalidate_dependent_caches() -> None:
    """Drop every session cache whose values came from ``measure_text``.
    the whole session - so it has no twin; Python swaps the deterministic shim
    for the Qt host's font-backed context at mount/teardown (and whenever a
    host pins ``None``). Left standing, advances measured through the OLD
    context resurface beside layout from the new one: line breaks from one font
    engine, hit-testing from another (the cross-suite pollution the Qt host
    showed - pagination and caret offsets drifting after a mount had run).
    Deferred imports: ``geometry``/``textprep`` import THIS module, and this
    runs only after every module is loaded."""
    global _measure_context_generation
    _measure_context_generation += 1
    clear_font_dependent_caches(preserve_prepared=False)


def clear_font_dependent_caches(*, preserve_prepared: bool = True) -> None:
    """Clear process-wide derived measurements after changing active font state."""
    from unified_libs.math.layout.equation_layout import _BOX_CACHE
    from unified_libs.textprep import layout_core

    from solidwriting.layout.geometry import _cluster_cache

    _cluster_cache.clear()  # per-fragment cluster advances
    _BOX_CACHE.clear()  # equation boxes (widths measured at box time)
    layout_core.clear_cache(preserve_prepared=preserve_prepared)


def measure_context_generation() -> int:
    """Identify the current measurement-cache generation."""
    return _measure_context_generation


def invalidate_measurement_caches() -> None:
    """Invalidate measurements after an external change to available fonts."""
    _invalidate_dependent_caches()


def _measure_context() -> MeasureContext:
    if _injected_ctx is not None:
        return _injected_ctx
    return _DEFAULT_CTX


_DEFAULT_CTX = _DeterministicContext()


def deterministic_context() -> MeasureContext:
    """The built-in deterministic shim (exposed for tests)."""
    return _DEFAULT_CTX


def current_measure_context() -> MeasureContext:
    """The context actually measuring right now (host-installed, or the shim).

    Exposed so a persistent layout cache can fingerprint WHICH metrics
    produced its geometry: geometry measured under one context must MISS when
    a different context is installed, never be replayed with wrong advances.
    """
    return _measure_context()


def measure_context_is_deterministic() -> bool:
    """True while the deterministic shim (not a host's font-backed context) is
    measuring.

    Paint's per-cluster placement must land glyphs at the SAME advances the
    measure engine produced. Under the shim those advances are fake
    (``chars × size × 0.5``), so a per-cluster paint would scatter glyphs at
    meaningless positions; a host that seats a real context (Qt or PDF) gets
    cluster-exact paint because the advances are real font metrics. The paint
    test harness pins the shim path, so this keeps those baselines stable.
    """
    return _injected_ctx is None


def measure_text_width(text: str, font: str) -> float:
    """One-off text width at a font - LAYOUT-time only (paint never measures)."""
    ctx = _measure_context()
    ctx.font = font
    return ctx.measure_text(text).width


class FontMetrics:
    """Ascent/descent/gap in px for a font string (gap = extra line leading)."""

    __slots__ = ("ascent", "descent", "gap")

    def __init__(self, ascent: float, descent: float, gap: float = 0.0) -> None:
        self.ascent = ascent
        self.descent = descent
        self.gap = gap

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FontMetrics):
            return NotImplemented
        return (
            self.ascent == other.ascent
            and self.descent == other.descent
            and self.gap == other.gap
        )

    def __repr__(self) -> str:
        return f"FontMetrics(ascent={self.ascent}, descent={self.descent}, gap={self.gap})"


def font_metrics(font: str) -> FontMetrics:
    """Vertical metrics from baked per-clone ratios (NOT the measure context).
    on ``CustomFontRegistry.metricsCache`` (a custom family's sizing is
    instance-scoped, so two registries with the same family name but different"""
    cache = active_font_registry().metrics_cache
    hit = cache.get(font)
    if hit is not None:
        return FontMetrics(hit[0], hit[1], hit[2])
    m = _SIZE_RE.search(font)
    size = float(m.group(1)) if m else 16.0
    family = font[font.index("px ") + 3 :].strip() if "px " in font else font
    resolved = clone_family_for(family)[0]
    ratio = metrics_for(resolved)
    # The line gap stays a FLOAT px (OOXML lays out fractional em-derived
    # steps and only rounds the resulting position): flooring it to whole
    # pixels collapses 0.44px to 0 (hhea 67/2048 at 10pt) or jumps 2px.
    gap = line_gap_for(resolved) * size
    if resolved in _FULL_LINE_FAMILIES and size >= _FULL_LINE_MIN_PX:
        # OOXML's single-spaced line for the metric-compatible clones is 1.15em
        # tall. Half-up whole-pixel ascent/descent rounding only reproduces the
        # measured 10pt pitch; from 12pt up it undershoots the line box (13.05pt
        # instead of 13.8pt at 12pt), which shifts page breaks by a fraction of
        # a line. Measured on a 12pt Times New Roman body at 1.5 spacing: OOXML
        # advances 20.7pt per line (1.5 x 13.8pt) while the rounded ratios give
        # 19.125pt.
        result = FontMetrics(
            ratio[0] * size,
            ratio[1] * size,
            (_FULL_LINE_EM - ratio[0] - ratio[1]) * size,
        )
    else:
        result = FontMetrics(
            math.floor(ratio[0] * size + 0.5),
            math.floor(ratio[1] * size + 0.5),
            gap,
        )
    cache[font] = (result.ascent, result.descent, result.gap)
    return result


def clear_metrics_cache() -> None:
    """Drop the ACTIVE registry's font-string → FontMetrics cache (registry swaps
    / font refresh)."""
    active_font_registry().metrics_cache.clear()
