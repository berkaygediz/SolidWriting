# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Text measurement context used during PDF export."""

from __future__ import annotations

import re

from solidwriting.formats.pdf.font_resolver import (
    FALLBACK_FAMILIES,
    FontFace,
    ResolvedFont,
    resolve_font,
    segment_by_face,
)
from solidwriting.layout.prepare_cache import active_fallback_for

__all__ = ["PdfMeasureContext", "PdfMeasureMetrics", "word_advance"]


class PdfMeasureMetrics:
    """
    Field names keep the canvas spelling (``font_bounding_box_ascent`` …) to match
    :class:`solidwriting.layout.metrics.TextMetrics`.
    """

    __slots__ = (
        "actual_bounding_box_ascent",
        "actual_bounding_box_descent",
        "actual_bounding_box_left",
        "actual_bounding_box_right",
        "font_bounding_box_ascent",
        "font_bounding_box_descent",
        "width",
    )

    def __init__(
        self,
        width: float,
        font_bounding_box_ascent: float,
        font_bounding_box_descent: float,
        actual_bounding_box_ascent: float,
        actual_bounding_box_descent: float,
        actual_bounding_box_left: float,
        actual_bounding_box_right: float,
    ) -> None:
        self.width = width
        self.font_bounding_box_ascent = font_bounding_box_ascent
        self.font_bounding_box_descent = font_bounding_box_descent
        self.actual_bounding_box_ascent = actual_bounding_box_ascent
        self.actual_bounding_box_descent = actual_bounding_box_descent
        self.actual_bounding_box_left = actual_bounding_box_left
        self.actual_bounding_box_right = actual_bounding_box_right


class _ParsedFont:
    __slots__ = ("bold", "family", "italic", "resolved", "size_px")

    def __init__(
        self, resolved: ResolvedFont, size_px: float, family: str, bold: bool, italic: bool
    ) -> None:
        self.resolved = resolved
        self.size_px = size_px
        self.family = family
        self.bold = bold
        self.italic = italic


_PARSE_CACHE: dict[str, _ParsedFont] = {}

_ITALIC_RE = re.compile(r"(^|\s)italic(\s|$)")
_BOLD_RE = re.compile(r"(^|\s)(700|bold)(\s|$)")
_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)px")


def parse_font(spec: str) -> _ParsedFont:
    hit = _PARSE_CACHE.get(spec)
    if hit is not None:
        resolved = resolve_font(hit.family, hit.bold, hit.italic)
        if resolved is hit.resolved:
            return hit
        hit = _ParsedFont(resolved, hit.size_px, hit.family, hit.bold, hit.italic)
        _PARSE_CACHE[spec] = hit
        return hit

    italic = _ITALIC_RE.search(spec) is not None
    bold = _BOLD_RE.search(spec) is not None
    size_match = _SIZE_RE.search(spec)
    size_px = float(size_match.group(1)) if size_match else 16.0
    if size_match is not None:
        after_px = spec[size_match.start() + len(size_match.group(0)) :]
    else:
        after_px = spec
    family = (after_px.split(",")[0] or "sans-serif").strip() or "sans-serif"

    parsed = _ParsedFont(resolve_font(family, bold, italic), size_px, family, bold, italic)
    _PARSE_CACHE[spec] = parsed
    return parsed


def word_advance(
    face_font: FontFace,
    text: str,
    size_px: float,
    *,
    kerning_min_px: float | None = None,
) -> float:
    """Sum of the glyph advances (raw ``hmtx``, scaled by ``size/upem``).

    This is what OOXML's rendering tracks closely enough for visual parity: the
    authoritative OASIS ``schema sample-schema.pdf`` (OOXML-produced) measures our
    per-glyph-ceil widths ~6% WIDER over 6618 matched lines, while raw sums
    line up (first-page title lines within +-1%). The ceil variant also left
    visible gaps at face-switch boundaries because the inflated advance ran
    ahead of the painted ink.

    The paint path advances glyphs by the same amounts, so reserved widths
    still match painted positions.
    """
    if not text:
        return 0.0
    apply_kern = kerning_min_px is not None and size_px >= kerning_min_px
    return face_font.layout_advance(text, apply_kerning=apply_kern) * (
        size_px / face_font.units_per_em
    )


#: Width entries kept per :class:`PdfMeasureContext` (same contract as
#: ``qt_canvas.QtMeasureContext._widths``: every repaint and every warm
#: keystroke's measure fan-out re-asks for the same line strings, and a
#: per-face segmentation plus a per-segment ``layout_advance`` pass costs
#: ~20-100x a dict lookup - measured 93ms/keystroke of re-measures on the
#: 707-page schema sample doc). Clears wholesale once full rather than growing
#: without bound.
_MEASURE_WIDTH_CACHE_MAX = 65_536


class PdfMeasureContext:
    """Text measurement over the bundled font faces.

    Implements the ``font`` property and ``measure_text`` pair of
    :class:`solidwriting.layout.metrics.MeasureContext`. ``letter_spacing``
    and ``word_spacing`` exist so callers that set those paint properties do
    not fail; measurement itself does not apply them.
    """

    __slots__ = ("_font", "letter_spacing", "word_spacing", "_widths")

    def __init__(self) -> None:
        self._font = "16px sans-serif"
        self.letter_spacing = "0px"
        self.word_spacing = "0px"
        self._widths: dict[tuple[object, ...], float] = {}

    @property
    def font(self) -> str:
        return self._font

    @font.setter
    def font(self, value: str) -> None:
        self._font = value

    def measure_text(self, text: str) -> PdfMeasureMetrics:
        parsed = parse_font(self.font)
        resolved = parsed.resolved
        scale = parsed.size_px / resolved.font.units_per_em

        # The same lines come
        # back on every repaint (the layout's paint path measures through
        # here) and on every warm keystroke's measure fan-out. Cache it; the
        # vertical metrics below are cheap resolved-face lookups.
        fallbacks = tuple(
            active_fallback_for(script) for script in ("cjk", "hangul", "arabic", "hebrew")
        )
        # Registration can replace a fallback face without changing the primary.
        fallback_faces: tuple[tuple[FontFace, bool], ...] = ()
        if not text.isascii():
            fallback_faces = tuple(
                (face.font, face.substituted)
                for family in (*fallbacks, *FALLBACK_FAMILIES)
                if family is not None
                for face in (resolve_font(family, False, False),)
            )
        key = (self._font, text, resolved.font, fallbacks, fallback_faces)
        width = self._widths.get(key)
        if width is None:
            if text == "":
                width = 0.0
            else:
                # Split by face so fallback-face advances are used for characters
                # the primary face lacks - this must agree with the PDF paint path.
                segs = segment_by_face(text, resolved, requested_family=parsed.family)
                width = 0.0
                for seg in segs:
                    width += word_advance(seg.face.font, seg.text, parsed.size_px)
            if len(self._widths) >= _MEASURE_WIDTH_CACHE_MAX:
                self._widths.clear()
            self._widths[key] = width

        # Vertical metrics always come from the primary face: line height is
        # driven by the run's stated font, not by fallback glyphs inside it.
        ascent = resolved.font.ascent * scale
        # The font descent is negative; text metrics report it positive.
        descent = -resolved.font.descent * scale
        return PdfMeasureMetrics(
            width=width,
            font_bounding_box_ascent=ascent,
            font_bounding_box_descent=descent,
            actual_bounding_box_ascent=ascent,
            actual_bounding_box_descent=descent,
            actual_bounding_box_left=0.0,
            actual_bounding_box_right=width,
        )
