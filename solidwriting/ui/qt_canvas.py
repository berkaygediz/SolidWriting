# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""QPainter-backed paint surface for the page renderer."""

from __future__ import annotations

import math
import re
import warnings
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QTextCharFormat,
    QTextLayout,
    QTransform,
)

from solidwriting.layout.metrics import _measure_context, measure_text_width
from solidwriting.layout.paint_math import PaintSurface

__all__ = [
    "ParsedFont",
    "QPainterPaintSurface",
    "QtMeasureContext",
    "QtMeasureMetrics",
    "QtPaintImage",
    "QtTextMetrics",
    "clear_qt_measurement_caches",
    "parse_canvas_font",
    "qcolor",
    "qfont_for_canvas_font",
    "qt_measure_context",
]

def _is_pdf_measure_context() -> bool:
    """Return True when the active measure context is the PDF one."""
    ctx = _measure_context()
    return (
        type(ctx).__module__ == "solidwriting.formats.pdf.measure_context"
        and type(ctx).__name__ == "PdfMeasureContext"
    )


_TAU: float = 2 * math.pi

#: The paint font shorthand → ``QFont`` italic/oblique flag.
_ITALIC_WORDS = frozenset({"italic", "oblique"})

_HEX_RE = re.compile(r"^#([0-9a-fA-F]+)$")
#: ``rgb(r, g, b)`` / ``rgba(r, g, b, a)`` - comma syntax.
_RGB_COMMA_RE = re.compile(
    r"^rgba?\(\s*([0-9.]+%?)\s*,\s*([0-9.]+%?)\s*,\s*([0-9.]+%?)\s*(?:,\s*([0-9.]+%?)\s*)?\)$"
)
_RGB_SPACE_RE = re.compile(
    r"^rgba?\(\s*([0-9.]+%?)\s+([0-9.]+%?)\s+([0-9.]+%?)\s*(?:/\s*([0-9.]+%?)\s*)?\)$"
)
#: A ``<number>px`` token (font-size scan).
_PX_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)px")
#: Signed ``<number>px`` token (``word_spacing``, including justify compression).
_SIGNED_PX_RE = re.compile(r"(-?[0-9]+(?:\.[0-9]+)?)px")

#: ``composite_mode`` values → ``QPainter.CompositionMode``.
#: Every supported mode is mapped so embedders do not silently lose a blend.
_CM = QPainter.CompositionMode
_COMPOSITION: dict[str, QPainter.CompositionMode] = {
    "source-over": _CM.CompositionMode_SourceOver,
    "source-in": _CM.CompositionMode_SourceIn,
    "source-out": _CM.CompositionMode_SourceOut,
    "source-atop": _CM.CompositionMode_SourceAtop,
    "destination-over": _CM.CompositionMode_DestinationOver,
    "destination-in": _CM.CompositionMode_DestinationIn,
    "destination-out": _CM.CompositionMode_DestinationOut,
    "destination-atop": _CM.CompositionMode_DestinationAtop,
    "lighter": _CM.CompositionMode_Plus,
    "copy": _CM.CompositionMode_Source,
    "xor": _CM.CompositionMode_Xor,
    "multiply": _CM.CompositionMode_Multiply,
    "screen": _CM.CompositionMode_Screen,
    "overlay": _CM.CompositionMode_Overlay,
    "darken": _CM.CompositionMode_Darken,
    "lighten": _CM.CompositionMode_Lighten,
    "color-dodge": _CM.CompositionMode_ColorDodge,
    "color-burn": _CM.CompositionMode_ColorBurn,
    "hard-light": _CM.CompositionMode_HardLight,
    "soft-light": _CM.CompositionMode_SoftLight,
    "difference": _CM.CompositionMode_Difference,
    "exclusion": _CM.CompositionMode_Exclusion,
    # Qt has no HSL blend modes (its enum stops at Exclusion), so
    # "hue"/"saturation"/"color"/"luminosity" fall back to source-over and warn.
}


#: ``line_cap`` values → ``QPen.CapStyle``.
_CAPS: dict[str, Qt.PenCapStyle] = {
    "butt": Qt.PenCapStyle.FlatCap,
    "round": Qt.PenCapStyle.RoundCap,
    "square": Qt.PenCapStyle.SquareCap,
}
#: ``line_join`` values → ``QPen.JoinStyle``.
_JOINS: dict[str, Qt.PenJoinStyle] = {
    "miter": Qt.PenJoinStyle.MiterJoin,
    "round": Qt.PenJoinStyle.RoundJoin,
    "bevel": Qt.PenJoinStyle.BevelJoin,
}


# --- colors ------------------------------------------------------------------


def _colour_byte(token: str) -> int:
    """One ``rgb()`` channel: an integer or a percentage."""
    if token.endswith("%"):
        return max(0, min(255, round(float(token[:-1]) / 100 * 255)))
    return max(0, min(255, round(float(token))))


def _colour_alpha(token: str | None) -> int:
    """One ``rgb()`` alpha: a unit interval (or a percentage) → 0…255."""
    if token is None:
        return 255
    value = float(token[:-1]) / 100 if token.endswith("%") else float(token)
    return max(0, min(255, round(value * 255)))


def _from_hex(spec: str) -> QColor:
    """``#rgb``/``#rgba``/``#rrggbb``/``#rrggbbaa`` → ``QColor``.

    Qt reads an 8-digit hex as ``AARRGGBB``; the text form is ``RRGGBBAA``,
    so the last two digits move to the front here.
    """
    digits = _HEX_RE.match(spec)
    if digits is None:
        raise ValueError(f"unsupported colour: {spec!r}")
    h = digits.group(1)
    if len(h) in (3, 4):
        h = "".join(ch * 2 for ch in h)
    if len(h) == 6:
        return QColor(f"#{h}")
    if len(h) == 8:
        return QColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
    raise ValueError(f"unsupported colour: {spec!r}")


def qcolor(spec: str) -> QColor:
    """Parse a colour spec: hex, ``rgb()``/``rgba()`` or a named colour.

    ``QColor("rgb(...)")`` is invalid and ``QColor("#11223344")`` parses as
    ``AARRGGBB``, so both forms are handled here. Names such as ``white``,
    ``transparent`` and SVG colour names go to Qt.
    """
    s = spec.strip()
    if s.startswith("#"):
        return _from_hex(s)
    m = _RGB_COMMA_RE.match(s) or _RGB_SPACE_RE.match(s)
    if m is not None:
        return QColor(
            _colour_byte(m.group(1)),
            _colour_byte(m.group(2)),
            _colour_byte(m.group(3)),
            _colour_alpha(m.group(4)),
        )
    named = QColor(s)
    if named.isValid():
        return named
    raise ValueError(f"unsupported colour: {spec!r}")


# --- fonts -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParsedFont:
    """A parsed canvas ``font`` shorthand (``italic 700 16.4px Carlito``)."""

    #: ``"normal"`` | ``"italic"`` | ``"oblique"``
    style: str
    weight: int
    #: Font size in document px - kept fractional (Qt rounds it internally).
    px: float
    #: Family stack, quotes stripped, generics kept for Qt's own fallback.
    families: tuple[str, ...]


def parse_canvas_font(font: str) -> ParsedFont:
    size_match = _PX_RE.search(font)
    if size_match is None:
        size = 10.0
        prefix, family = "", font
    else:
        size = float(size_match.group(1))
        prefix, family = font[: size_match.start()], font[size_match.end() :]
    style, weight = "normal", 400
    for token in prefix.replace(",", " ").split():
        word = token.strip().lower()
        if word in _ITALIC_WORDS:
            style = "italic"
        elif word == "normal":
            style, weight = "normal", 400
        elif word == "bold":
            weight = 700
        elif word.isdigit() and 100 <= int(word) <= 900:
            weight = int(word)
    families = tuple(
        part.strip().strip("'\"") for part in family.split(",") if part.strip().strip("'\"")
    )
    if not families:
        families = ("sans-serif",)
    return ParsedFont(style=style, weight=weight, px=size, families=families)


def qfont_for_canvas_font(font: str, word_spacing: float = 0.0) -> tuple[QFont, float]:
    """The ``(QFont, fractional factor)`` pair a canvas ``font`` string becomes.
    (``round half up``) and the caller scales by ``factor = px / round(px)`` to
    land on the exact layout value - both halves of the module docstring's
    "fractional-size trick". Shared by paint (:meth:`QPainterPaintSurface._current_font`)
    and layout (:class:`QtMeasureContext`) so both resolve the SAME face.
    ``word_spacing`` is per-draw canvas state (never part of the font string);
    it is divided by ``factor`` so the post-scale advance lands on the layout px."""
    parsed = parse_canvas_font(font)
    px_int = max(1, int(math.floor(parsed.px + 0.5)))  # round half up
    qfont = QFont()
    qfont.setPixelSize(px_int)
    qfont.setItalic(parsed.style != "normal")
    qfont.setWeight(QFont.Weight(parsed.weight))
    qfont.setFamilies(list(parsed.families))
    factor = parsed.px / px_int
    qfont.setWordSpacing(word_spacing / factor if factor else word_spacing)
    return qfont, factor


# --- image + metrics carriers ------------------------------------------------


class QtPaintImage:
    """A bitmap for ``ctx.draw_image``, the Qt side of ``PaintImage``.

    The resolver returns this wrapper around a ``QImage``. The three
    ``PaintImage`` members are plain mutable attributes, so the structural
    protocol check passes unchanged."""

    __slots__ = ("complete", "image", "natural_height", "natural_width")

    def __init__(self, image: QImage) -> None:
        self.image = image
        self.complete = not image.isNull()
        self.natural_width = float(image.width())
        self.natural_height = float(image.height())

    @classmethod
    def from_path(cls, path: str) -> QtPaintImage:
        """Load a bitmap from disk (``QImage`` reports failure as ``complete=False``)."""
        return cls(QImage(path))

    def __repr__(self) -> str:
        return (
            f"QtPaintImage({self.natural_width:.0f}x{self.natural_height:.0f}"
            f", complete={self.complete})"
        )


@dataclass(slots=True)
class QtTextMetrics:
    """``ctx.measure_text``'s result - :class:`solidwriting.layout.paint_math.PaintTextMetrics`.
    ``width`` is the only member paint reads; ``ascent``/``descent`` come along so the
    layer's tests can assert baseline math without re-deriving it. Mutable and
    slots-backed like ``record_ctx.ShimTextMetrics`` so the structural protocol
    check sees plain attributes."""

    width: float
    ascent: float
    descent: float


@dataclass(slots=True)
class QtMeasureMetrics:
    """The result of ``QtMeasureContext.measure_text``.

    Uses the :class:`solidwriting.layout.metrics.TextMetrics` field spellings
    (``font_bounding_box_ascent`` / ``font_bounding_box_descent``), while
    :class:`QtTextMetrics` keeps the paint-side names.
    """

    width: float
    font_bounding_box_ascent: float
    font_bounding_box_descent: float


#: Width entries kept per :class:`QtMeasureContext` (layout measures every
#: grapheme prefix of every fragment, so the cache is the perf contract - it
#: clears wholesale once full rather than growing without bound).
_MEASURE_WIDTH_CACHE_MAX = 65_536
#: Distinct font strings whose ``QFontMetricsF`` stays resolved (a rebuild
#: costs a QFont construction + a font-database query).
_MEASURE_FONT_CACHE_MAX = 64
#: Qt advance entries for :meth:`QPainterPaintSurface.fill_text` (keyed by
#: ``(font, word_spacing, text)``). A keystroke repaints the whole visible
#: page - ~130 lines, nearly all unchanged - and each raw
#: ``horizontalAdvance`` measured ~1.6ms on schema sample (207ms/keystroke of pure
#: Qt metric work). Deterministic per key, so a dict hit is exact. Clears
#: wholesale once full, same contract as the measure contexts above.
_ADV_MEMO_MAX = 65_536
#: Font strings whose ``QFont`` a paint surface keeps resolved (a rebuild costs a
#: QFont construction + a font-database query, and one page cycles through a few
#: dozen distinct strings).
_FONT_CACHE_MAX = 64
_ADV_MEMO: dict[tuple[str, str, str], float] = {}
#: ``QFontMetricsF`` instances resolved per ``(font, word_spacing)`` - the
#: construction queries the font database, and a keystroke repaint builds one
#: per drawText (~387/key on schema sample). One instance per key amortizes it across
#: the whole repaint; ``QtMeasureContext._fms`` caches the same way.
_FM_CACHE_MAX = 256
_FM_CACHE: dict[tuple[str, str], QFontMetricsF] = {}
#: Vertical metrics ``(ascent, descent)`` for the fill_text baseline, keyed by
#: the same ``(font, word_spacing)`` - each raw ``fm.ascent()`` measured
#: ~0.6ms on schema sample (387 calls / 78ms per keystroke repaint). Deterministic
#: per key, so a dict hit is exact. Clears wholesale once full.
_VERT_MEMO_MAX = 4_096
_VERT_MEMO: dict[tuple[str, str], tuple[float, float]] = {}


def _evict_quarter(cache: dict[Any, Any]) -> None:
    """Drop the oldest 25% of entries instead of thrashing the whole cache."""
    drop = max(1, len(cache) // 4)
    for key in tuple(cache)[:drop]:
        cache.pop(key, None)


def _canvas_fm(
    font: str, word_spacing: str, qfont: QFont
) -> tuple[QFontMetricsF, tuple[float, float]]:
    """``(metrics, (ascent, descent))`` for a canvas font string (cached).

    ``word_spacing`` is part of the key because ``QFont`` bakes it in and it
    moves ``horizontalAdvance`` (a baseline does not care, but one lookup
    site serving both memos keeps the fill_text/measure_text contract in one
    place).
    """
    key = (font, word_spacing)
    fm = _FM_CACHE.get(key)
    if fm is None:
        fm = QFontMetricsF(qfont)
        if len(_FM_CACHE) >= _FM_CACHE_MAX:
            _evict_quarter(_FM_CACHE)
        _FM_CACHE[key] = fm
    vert = _VERT_MEMO.get(key)
    if vert is None:
        vert = (fm.ascent(), fm.descent())
        if len(_VERT_MEMO) >= _VERT_MEMO_MAX:
            _evict_quarter(_VERT_MEMO)
        _VERT_MEMO[key] = vert
    return fm, vert


def _text_advance(font: str, word_spacing: str, qfont: QFont, text: str) -> float:
    """Qt's advance for one ``(font, word spacing, text)`` triple, in font units.

    A keystroke repaints the whole visible page and a raw ``horizontalAdvance``
    measured ~1.6 ms on the schema sample, so the value is memoised; the metrics
    instance itself comes from :func:`_canvas_fm`, which caches per key.
    """
    key = (font, word_spacing, text)
    advance = _ADV_MEMO.get(key)
    if advance is None:
        fm, _vert = _canvas_fm(font, word_spacing, qfont)
        advance = fm.horizontalAdvance(text)
        if len(_ADV_MEMO) >= _ADV_MEMO_MAX:
            _evict_quarter(_ADV_MEMO)
        _ADV_MEMO[key] = advance
    return advance


class QtMeasureContext:
    """The Qt host's :class:`solidwriting.layout.metrics.MeasureContext`. layout measures through
    the SAME canvas paint draws with, so a line box is exactly as wide as the glyphs that fill
    it. Python's default shim (:class:`solidwriting.layout.metrics._DeterministicContext`) is
    deterministic but NOT paint-consistent: paint rasterizes real glyphs through
    ``QFontMetricsF`` while the shim advances ``chars x size x 0.5`` - a 107-char line
    measured 856 px on the layout side and 559 px on the paint side, so the caret sat past the
    text it belonged to. This context closes that gap with the very primitive
    ``fill_text``/``measure_text`` already use (:func:`qfont_for_canvas_font` →
    """

    __slots__ = ("_font", "_widths", "_fms", "letter_spacing", "word_spacing")

    def __init__(self) -> None:
        self._font = "16px sans-serif"
        self.letter_spacing = "0px"
        self.word_spacing = "0px"
        self._fms: dict[str, tuple[float, QFontMetricsF]] = {}
        self._widths: dict[tuple[str, str], QtMeasureMetrics] = {}

    @property
    def font(self) -> str:
        return self._font

    @font.setter
    def font(self, value: str) -> None:
        self._font = value

    def _metrics_for(self) -> tuple[float, QFontMetricsF]:
        """``(factor, QFontMetricsF)`` for the current font string (cached)."""
        hit = self._fms.get(self._font)
        if hit is None:
            qfont, factor = qfont_for_canvas_font(self._font)
            hit = (factor, QFontMetricsF(qfont))
            if len(self._fms) >= _MEASURE_FONT_CACHE_MAX:
                _evict_quarter(self._fms)
            self._fms[self._font] = hit
        return hit

    def measure_text(self, text: str) -> QtMeasureMetrics:
        """``fm.horizontalAdvance(text) * factor`` - byte-identical to what
        :meth:`QPainterPaintSurface.measure_text` reports for the same font
        (module docstring: measure and paint always agree)."""
        key = (self._font, text)
        hit = self._widths.get(key)
        if hit is None:
            factor, fm = self._metrics_for()
            hit = QtMeasureMetrics(
                width=fm.horizontalAdvance(text) * factor,
                font_bounding_box_ascent=fm.ascent() * factor,
                font_bounding_box_descent=fm.descent() * factor,
            )
            if len(self._widths) >= _MEASURE_WIDTH_CACHE_MAX:
                _evict_quarter(self._widths)
            self._widths[key] = hit
        return hit


_QT_MEASURE_CTX: QtMeasureContext | None = None


def qt_measure_context() -> QtMeasureContext:
    """The process-wide Qt measure context (built on first use, shared by every
    mounted editor - it carries font state only, never document state)."""
    global _QT_MEASURE_CTX
    if _QT_MEASURE_CTX is None:
        _QT_MEASURE_CTX = QtMeasureContext()
    return _QT_MEASURE_CTX


def clear_qt_measurement_caches() -> None:
    """Drop process-global Qt text-advance caches that pin old document strings."""
    _ADV_MEMO.clear()
    _FM_CACHE.clear()
    _VERT_MEMO.clear()
    if _QT_MEASURE_CTX is not None:
        _QT_MEASURE_CTX._widths.clear()
        _QT_MEASURE_CTX._fms.clear()


# --- canvas state ------------------------------------------------------------


@dataclass(slots=True)
class _State:
    """The Python-side canvas state (the half ``QPainter`` cannot round-trip).

    ``painter.save()/restore()`` restores transforms, clips, pen and brush but
    not the canvas property values, so :class:`QPainterPaintSurface` keeps them here
    and pushes a copy per ``save()``.
    """

    fill_style: str = "#000000"
    stroke_style: str = "#000000"
    line_width: float = 1.0
    font: str = "10px sans-serif"
    text_baseline: str = "alphabetic"
    text_align: str = "start"
    direction: str = "ltr"
    global_alpha: float = 1.0
    global_composite_operation: str = "source-over"
    line_cap: str = "butt"
    line_join: str = "miter"
    word_spacing: str = "0px"
    line_dash: tuple[float, ...] = ()


class QPainterPaintSurface:
    """A :class:`solidwriting.layout.paint_math.PaintSurface` that rasterizes with ``QPainter``.
    The caller owns the ``QImage`` (``paint_layer`` sizes it
    ``round(page × dpr × zoom)`` - , ) and must call
    :meth:`end` when the pass is over; :meth:`painter` stays available for
    inspection in tests.
    State that canvas keeps but ``QPainter`` does not (styles, alpha, blend
    mode, dash) is re-applied before every drawing call, so the adapter is
    order-independent exactly like the web API."""

    __slots__ = (
        "_applied",
        "_applied_stack",
        "_font_cache",
        "_image",
        "_painter",
        "_path",
        "_path_started",
        "_stack",
        "_state",
        "_warned_blend",
    )

    def __init__(self, image: QImage) -> None:
        self._image = image
        self._painter = QPainter(image)
        self._painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        self._painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self._state = _State()
        self._stack: list[_State] = []
        self._path = QPainterPath()
        # The paint contract's default fill rule is "nonzero"; Qt defaults to
        # OddEvenFill.
        self._path.setFillRule(Qt.FillRule.WindingFill)
        # Whether the current path has a subpath yet (see begin_path): PySide6's
        # setFillRule leaves one MoveTo(0, 0) behind on a fresh path, so
        # elementCount() can never answer "is the path empty?" reliably.
        self._path_started = False
        # Font strings repeat heavily inside one page (a body run, its bold
        # neighbour and the mono tag face cycle dozens of times), so the surface
        # keeps a small map instead of the last single entry.
        self._font_cache: dict[str, tuple[QFont, float]] = {}
        # Blend mode and opacity Qt already holds, so _sync can skip a repeat
        # setter call; save/restore keep this in step with the painter stack.
        self._applied: tuple[object, float] | None = (None, -1.0)
        self._applied_stack: list[tuple[object, float] | None] = []
        self._warned_blend: set[str] = set()

    # --- lifecycle ----------------------------------------------------------
    @property
    def image(self) -> QImage:
        """The backing store this adapter draws into."""
        return self._image

    @property
    def painter(self) -> QPainter:
        """The live ``QPainter`` (tests assert on it after :meth:`end`)."""
        return self._painter

    def end(self) -> None:
        """Release the ``QPainter`` (idempotent) - call after the paint pass."""
        if self._painter.isActive():
            self._painter.end()

    def __enter__(self) -> QPainterPaintSurface:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.end()

    # properties
    @property
    def fill_style(self) -> str:
        return self._state.fill_style

    @fill_style.setter
    def fill_style(self, value: str) -> None:
        self._state.fill_style = str(value)

    @property
    def stroke_style(self) -> str:
        return self._state.stroke_style

    @stroke_style.setter
    def stroke_style(self, value: str) -> None:
        self._state.stroke_style = str(value)

    @property
    def line_width(self) -> float:
        return self._state.line_width

    @line_width.setter
    def line_width(self, value: float) -> None:
        # The paint contract rejects a non-positive width; keeping the
        # previous value is the only sane reading for a live paint pass.
        if math.isfinite(value) and value > 0:
            self._state.line_width = float(value)

    @property
    def font(self) -> str:
        return self._state.font

    @font.setter
    def font(self, value: str) -> None:
        self._state.font = str(value)

    @property
    def text_baseline(self) -> str:
        return self._state.text_baseline

    @text_baseline.setter
    def text_baseline(self, value: str) -> None:
        self._state.text_baseline = str(value)

    @property
    def text_align(self) -> str:
        return self._state.text_align

    @text_align.setter
    def text_align(self, value: str) -> None:
        self._state.text_align = str(value)

    @property
    def direction(self) -> str:
        return self._state.direction

    @direction.setter
    def direction(self, value: str) -> None:
        self._state.direction = str(value)

    @property
    def global_alpha(self) -> float:
        return self._state.global_alpha

    @global_alpha.setter
    def global_alpha(self, value: float) -> None:
        if math.isfinite(value):
            self._state.global_alpha = min(1.0, max(0.0, float(value)))

    @property
    def composite_mode(self) -> str:
        return self._state.global_composite_operation

    @composite_mode.setter
    def composite_mode(self, value: str) -> None:
        self._state.global_composite_operation = str(value)

    @property
    def line_cap(self) -> str:
        return self._state.line_cap

    @line_cap.setter
    def line_cap(self, value: str) -> None:
        self._state.line_cap = str(value)

    @property
    def line_join(self) -> str:
        return self._state.line_join

    @line_join.setter
    def line_join(self, value: str) -> None:
        self._state.line_join = str(value)

    @property
    def word_spacing(self) -> str:
        return self._state.word_spacing

    @word_spacing.setter
    def word_spacing(self, value: str) -> None:
        self._state.word_spacing = str(value)

    # --- painter state ------------------------------------------------------
    def _sync(self) -> None:
        """Push the paint-surface state (blend + alpha) onto the ``QPainter``.

        A page repeats the same blend mode and opacity on almost every drawing
        call, so the setters are skipped while Qt already holds those values;
        :meth:`save` and :meth:`restore` keep the tracked pair in step with the
        painter's own state stack.
        """
        op = self._state.global_composite_operation
        mode = _COMPOSITION.get(op)
        if mode is None:
            if op not in self._warned_blend:
                self._warned_blend.add(op)
                warnings.warn(
                    f"unsupported composite_mode {op!r} - using source-over",
                    RuntimeWarning,
                    stacklevel=2,
                )
            mode = QPainter.CompositionMode.CompositionMode_SourceOver
        alpha = self._state.global_alpha
        if self._applied == (mode, alpha):
            return
        self._painter.setCompositionMode(mode)
        self._painter.setOpacity(alpha)
        self._applied = (mode, alpha)

    def _pen(self) -> QPen:
        """Build the stroke pen from ``stroke_style``/``line_width``/cap/join/dash."""
        pen = QPen(qcolor(self._state.stroke_style))
        pen.setWidthF(self._state.line_width)
        pen.setCapStyle(_CAPS.get(self._state.line_cap, Qt.PenCapStyle.FlatCap))
        pen.setJoinStyle(_JOINS.get(self._state.line_join, Qt.PenJoinStyle.MiterJoin))
        dash = self._state.line_dash
        if not dash:
            pen.setStyle(Qt.PenStyle.SolidLine)
        else:
            pattern = list(dash)
            if len(pattern) % 2:  # canvas repeats an odd array to make it even
                pattern += pattern
            width = self._state.line_width
            pen.setDashPattern([step / width for step in pattern])
        return pen

    def _current_font(self) -> tuple[QFont, float]:
        """The ``QFont`` for the current ``font`` string + its fractional factor.

        Returns ``(font, px / round(px))``: Qt only honours integer pixel sizes,
        so the draw side scales by ``factor`` to land on the exact layout size and
        :meth:`measure_text` multiplies the advance by the same number.
        """
        raw = self._state.font
        cached = self._font_cache.get(raw)
        if cached is None:
            qfont, factor = qfont_for_canvas_font(raw)  # word spacing: per-draw
            if len(self._font_cache) >= _FONT_CACHE_MAX:
                _evict_quarter(self._font_cache)
            self._font_cache[raw] = (qfont, factor)
        else:
            qfont, factor = cached
        # wordSpacing is per-draw state baked into the QFont; divide by the
        spacing = _SIGNED_PX_RE.search(self._state.word_spacing)
        doc_spacing = float(spacing.group(1)) if spacing else 0.0
        qfont.setWordSpacing(doc_spacing / factor if factor else doc_spacing)
        return qfont, factor

    # save/restore + transforms
    def save(self) -> None:
        self._painter.save()
        self._stack.append(replace(self._state))
        self._applied_stack.append(self._applied)

    def restore(self) -> None:
        if not self._stack:  # canvas: restore() with an empty stack is a no-op
            return
        self._state = self._stack.pop()
        self._painter.restore()
        # Qt just restored the blend mode and opacity it had at save().
        self._applied = self._applied_stack.pop()

    def set_transform(self, a: float, b: float, c: float, d: float, e: float, f: float) -> None:
        self._painter.setTransform(QTransform(a, b, c, d, e, f))

    def translate(self, x: float, y: float) -> None:
        self._painter.translate(x, y)

    def rotate(self, angle: float) -> None:
        # The paint contract rotates clockwise in y-down space; Qt's degrees are identical
        # (verified: rotate(90) maps (10, 0) → (0, 10)).
        self._painter.rotate(math.degrees(angle))

    def scale(self, x: float, y: float) -> None:
        self._painter.scale(x, y)

    # --- paths --------------------------------------------------------------
    def begin_path(self) -> None:
        self._path = QPainterPath()
        self._path.setFillRule(Qt.FillRule.WindingFill)
        self._path_started = False

    def close_path(self) -> None:
        self._path.closeSubpath()  # a no-op on an empty path (verified)

    def move_to(self, x: float, y: float) -> None:
        self._path.moveTo(QPointF(x, y))
        self._path_started = True

    def line_to(self, x: float, y: float) -> None:
        # A line with no subpath first moves to the point.
        self._connect(x, y)

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        rx, ry, rw, rh = _norm_rect(x, y, w, h)
        self._path.addRect(QRectF(rx, ry, rw, rh))
        self._path_started = True  # addRect starts its own subpath

    def arc(self, x: float, y: float, r: float, start: float, end: float) -> None:
        """Trace a circular arc.

        Adornments call it with the full circle ``0 … 2π`` for bullets, review
        pins and badge dots.
        """
        if r < 0 or not math.isfinite(r):
            return
        sweep = _clockwise_sweep(start, end)
        if r == 0:
            self._connect(x, y)
            return
        sx = x + r * math.cos(start)
        sy = y + r * math.sin(start)
        # Start a subpath at the arc's first point when the path has none;
        # otherwise join the arc to the current point.
        self._connect(sx, sy)
        if sweep > 0:
            _qt_arc(self._path, x, y, r, r, start, sweep)

    def arc_to(self, x1: float, y1: float, x2: float, y2: float, r: float) -> None:
        """Trace a rounded corner between two lines."""
        if r < 0 or not math.isfinite(r):
            return
        if not self._path_started:
            # Start a subpath at the corner's first line point.
            self._path.moveTo(QPointF(x1, y1))
            self._path_started = True
        p0 = self._path.currentPosition()
        if r == 0 or _same_point(p0.x(), p0.y(), x1, y1) or _same_point(x1, y1, x2, y2):
            self._connect(x1, y1)
            return
        v1 = _unit(p0.x() - x1, p0.y() - y1)
        v2 = _unit(x2 - x1, y2 - y1)
        if v1 is None or v2 is None:  # collinear (or degenerate) → straight line
            self._connect(x1, y1)
            return
        cos_theta = min(1.0, max(-1.0, v1[0] * v2[0] + v1[1] * v2[1]))
        theta = math.acos(cos_theta)
        if theta < 1e-9 or abs(math.pi - theta) < 1e-9:
            self._connect(x1, y1)
            return
        cross = v1[0] * v2[1] - v1[1] * v2[0]
        reach = r / math.tan(theta / 2)  # tangent length from the corner point
        # Centre = corner + unit-bisector · r/sin(θ/2); with |v1+v2| = 2·cos(θ/2)
        # that is (v1+v2) · r/sin(θ) (2·sin(θ/2)·cos(θ/2) = sin θ).
        bisector = r / math.sin(theta)
        cx = x1 + (v1[0] + v2[0]) * bisector
        cy = y1 + (v1[1] + v2[1]) * bisector
        start = math.atan2(y1 + v1[1] * reach - cy, x1 + v1[0] * reach - cx)
        # The paint contract's angles run clockwise in y-down space: an inward turn from v1 to
        # v2 with a negative cross product sweeps positively (see the docstring
        # examples in the tests).
        sweep = (math.pi - theta) * (1.0 if cross < 0 else -1.0)
        self._connect(x1 + v1[0] * reach, y1 + v1[1] * reach)
        _qt_arc(self._path, cx, cy, r, r, start, sweep)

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
        """Trace an (optionally rotated) ellipse arc.

        The ellipse preset always has rotation 0.
        """
        if rx < 0 or ry < 0 or not math.isfinite(rx) or not math.isfinite(ry):
            return
        sweep = _clockwise_sweep(start, end)
        if rx == 0 or ry == 0:
            self._connect(x, y)
            return
        sx, sy = _arc_point(x, y, rx, ry, rotation, start)
        # Start a subpath at the arc's first point (see ``arc``).
        self._connect(sx, sy)
        if sweep <= 0:
            return
        if rotation == 0:
            _qt_arc(self._path, x, y, rx, ry, start, sweep)
            return
        # Rotated arc: Qt's arcTo cannot express a rotation, so this branch
        # appends the arc as cubic segments mapped through the rotation (the
        # renderer never rotates an ellipse - it passes rotation 0 - but the
        # PaintSurface surface stays complete for embedders).
        _rotated_arc(self._path, x, y, rx, ry, rotation, start, sweep)

    def bezier_curve_to(
        self, cp1x: float, cp1y: float, cp2x: float, cp2y: float, x: float, y: float
    ) -> None:
        if not self._path_started:
            # Start a subpath at the first control point.
            self._path.moveTo(QPointF(cp1x, cp1y))
            self._path_started = True
        self._path.cubicTo(QPointF(cp1x, cp1y), QPointF(cp2x, cp2y), QPointF(x, y))

    def round_rect(
        self, x: float, y: float, w: float, h: float, radii: float | Sequence[float] = 0.0
    ) -> None:
        """Trace a rounded rectangle.

        Adornments use it for the tab outline
        (``ctx.round_rect(tx, ty, w, ADORNMENT_TAB_H, [3, 3, 0, 0])``) and the
        badge pill (``ctx.round_rect(bx, by, w, h, 3)``).
        """
        rx, ry, rw, rh = _norm_rect(x, y, w, h)
        if rw <= 0 or rh <= 0:
            return
        tl_h, tl_v, tr_h, tr_v, br_h, br_v, bl_h, bl_v = _corner_radii(radii)
        # One uniform factor - the minimum over the four edges of
        # side / (adjacent radii sum) - keeps every corner proportional.
        shrink = 1.0
        for a, b, side in (
            (tl_h, tr_h, rw),
            (tr_v, br_v, rh),
            (br_h, bl_h, rw),
            (bl_v, tl_v, rh),
        ):
            if a + b > side and a + b > 0:
                shrink = min(shrink, side / (a + b))
        if shrink < 1.0:
            tl_h, tl_v, tr_h, tr_v, br_h, br_v, bl_h, bl_v = tuple(
                v * shrink for v in (tl_h, tl_v, tr_h, tr_v, br_h, br_v, bl_h, bl_v)
            )
        path = self._path
        path.moveTo(QPointF(rx + tl_h, ry))
        self._path_started = True  # the outline starts its own subpath
        path.lineTo(QPointF(rx + rw - tr_h, ry))
        if tr_h > 0 and tr_v > 0:
            _qt_arc(path, rx + rw - tr_h, ry + tr_v, tr_h, tr_v, -math.pi / 2, math.pi / 2)
        else:
            path.lineTo(QPointF(rx + rw, ry))
        path.lineTo(QPointF(rx + rw, ry + rh - br_v))
        if br_h > 0 and br_v > 0:
            _qt_arc(path, rx + rw - br_h, ry + rh - br_v, br_h, br_v, 0.0, math.pi / 2)
        else:
            path.lineTo(QPointF(rx + rw, ry + rh))
        path.lineTo(QPointF(rx + bl_h, ry + rh))
        if bl_h > 0 and bl_v > 0:
            _qt_arc(path, rx + bl_h, ry + rh - bl_v, bl_h, bl_v, math.pi / 2, math.pi / 2)
        else:
            path.lineTo(QPointF(rx, ry + rh))
        path.lineTo(QPointF(rx, ry + tl_v))
        if tl_h > 0 and tl_v > 0:
            _qt_arc(path, rx + tl_h, ry + tl_v, tl_h, tl_v, math.pi, math.pi / 2)
        else:
            path.lineTo(QPointF(rx, ry))
        path.lineTo(QPointF(rx + tl_h, ry))

    # --- drawing ------------------------------------------------------------
    def fill(self) -> None:
        self._sync()
        self._painter.fillPath(self._path, qcolor(self._state.fill_style))

    def fill_linear_gradient(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        stops: Sequence[tuple[float, str]],
    ) -> None:
        self._sync()
        grad = QLinearGradient(QPointF(x0, y0), QPointF(x1, y1))
        for pos, color in stops:
            grad.setColorAt(min(1.0, max(0.0, pos)), qcolor(color))
        self._painter.fillPath(self._path, QBrush(grad))

    def fill_radial_gradient(
        self,
        cx: float,
        cy: float,
        radius: float,
        stops: Sequence[tuple[float, str]],
    ) -> None:
        self._sync()
        grad = QRadialGradient(QPointF(cx, cy), max(0.5, radius))
        for pos, color in stops:
            grad.setColorAt(min(1.0, max(0.0, pos)), qcolor(color))
        self._painter.fillPath(self._path, QBrush(grad))

    def stroke(self) -> None:
        self._sync()
        self._painter.setBrush(Qt.BrushStyle.NoBrush)
        self._painter.setPen(self._pen())
        self._painter.drawPath(self._path)

    def fill_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._sync()
        rx, ry, rw, rh = _norm_rect(x, y, w, h)
        self._painter.fillRect(QRectF(rx, ry, rw, rh), qcolor(self._state.fill_style))

    def stroke_rect(self, x: float, y: float, w: float, h: float) -> None:
        self._sync()
        rx, ry, rw, rh = _norm_rect(x, y, w, h)
        self._painter.setBrush(Qt.BrushStyle.NoBrush)
        self._painter.setPen(self._pen())
        self._painter.drawRect(QRectF(rx, ry, rw, rh))

    def clear_rect(self, x: float, y: float, w: float, h: float) -> None:
        # The paint contract clears to transparent regardless of globalAlpha; Qt's
        # CompositionMode_Clear does the same (verified).
        rx, ry, rw, rh = _norm_rect(x, y, w, h)
        self._painter.save()
        self._painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        self._painter.setOpacity(1.0)
        self._painter.fillRect(QRectF(rx, ry, rw, rh), QColor(0, 0, 0))
        self._painter.restore()

    def clip(self) -> None:
        # setClipPath takes LOGICAL coordinates (verified under scale(2)); Qt
        # freezes them into device space like the canvas clip region.
        self._painter.setClipPath(self._path, Qt.ClipOperation.IntersectClip)

    def _text_geometry(
        self, text: str, max_width: float | None
    ) -> tuple[QFont, float, float, float, float, float, float]:
        """Shared geometry for ``fill_text``/``stroke_text``.

        Returns ``(qfont, factor, x_scale, dx, dy, _u, advance)``: the font at the
        device-pixel ``factor`` scale, the horizontal stretch reserved for the
        painted run, the align/baseline offsets and the world-transform device-pixel
        scale (``_u``). The glyph memoization and the sub-half-device-pixel stretch
        snap are the same contract the fill path has always used, extracted so the
        outline path does not drift from it.
        """
        self._sync()
        qfont, factor = self._current_font()
        _fm, vert = _canvas_fm(self._state.font, self._state.word_spacing, qfont)
        # Qt's advance for a (font, wordSpacing, text) triple is deterministic,
        # so the shared memo answers it without a metrics query.
        advance = _text_advance(
            self._state.font, self._state.word_spacing, qfont, text
        )
        # Device-pixel scale, needed below for the stretch snap: the painter's
        # world transform maps our logical units to device pixels (dpr*zoom ×
        # any canvas scale).
        _tr = self._painter.worldTransform()
        _u = abs(_tr.m11()) or abs(_tr.m22()) or 1.0
        if advance > 0 and _is_pdf_measure_context():
            # Font-backed seam (the mounted editor): occupy EXACTLY the box
            # layout reserved - the run stretches from Qt's advance to the
            # seam width about the anchor, so painted glyphs end where the
            # caret/hit-test believe the text ends. Qt's wordSpacing
            # lands after every space in drawText while the seam has no
            # spacing channel, so add the per-draw canvas spacing here.
            painted = measure_text_width(text, self._state.font)
            spacing = _SIGNED_PX_RE.search(self._state.word_spacing)
            if spacing:
                painted += float(spacing.group(1)) * text.count(" ")
        else:
            # Deterministic shim seated (reference/unit tests): its 0.5em/char
            # is not a real font - stretching the raster to it would distort
            # glyphs, so paint Qt's own advance (fm carries wordSpacing too).
            painted = advance * factor
        if max_width is not None and painted > max_width:
            painted = max_width  # shrink about the anchor, never grow past it
        x_scale = painted / advance if advance > 0 else factor
        # Snap away sub-half-device-pixel stretch. The font-backed seam paints
        # to the layout width while Qt rasterizes its own advance; when the
        # two differ by less than half a device pixel the stretch only slides
        # every glyph onto a shifting sub-pixel phase as the text grows under
        # the caret (the typing shimmer) with no visible size benefit. Keep the
        # stretch only when it clears that threshold - a justified box-fill or
        # a max_width clamp, where occupying the reserved box IS the point.
        if advance > 0 and abs(x_scale - factor) * advance * _u < 0.5:
            x_scale = factor
        dx = _align_offset(self._state.text_align, self._state.direction, advance)
        dy = _baseline_offset(self._state.text_baseline, vert[0], vert[1])
        return qfont, factor, x_scale, dx, dy, _u, advance

    def fill_text(self, text: str, x: float, y: float, max_width: float | None = None) -> None:
        if not text:
            return
        qfont, factor, x_scale, dx, dy, _u, _advance = self._text_geometry(text, max_width)
        painter = self._painter
        # Pin the run origin and the baseline to the device grid so an
        # unchanged run rasterizes identically frame-to-frame; the stretch
        # threshold above guards the horizontal phase the same way.
        ox = round(x * _u) / _u
        oy = round(y * _u) / _u
        _bs = factor * _u  # baseline runs through scale(x_scale, factor) → factor
        painter.save()
        painter.translate(ox, oy)
        painter.scale(x_scale, factor)
        painter.setFont(qfont)
        painter.setPen(qcolor(self._state.fill_style))
        painter.drawText(QPointF(dx, round(dy * _bs) / _bs if _bs else dy), text)
        painter.restore()

    def stroke_text(self, text: str, x: float, y: float, max_width: float | None = None) -> None:
        """Outline glyphs with the active ``stroke_style`` pen.

        Mirrors ``fill_text``'s geometry and device-grid pinning exactly, but paints only the
        outline of each glyph through a ``QTextCharFormat``/``QTextLayout`` - Qt pens do not
        outline filled ``drawText`` glyphs, and this is the canvas path custom blocks use.
        """
        if not text:
            return
        qfont, factor, x_scale, dx, dy, _u, _advance = self._text_geometry(text, max_width)
        painter = self._painter
        ox = round(x * _u) / _u
        oy = round(y * _u) / _u
        painter.save()
        painter.translate(ox, oy)
        painter.scale(x_scale, factor)
        pen = self._pen()
        pen.setColor(qcolor(self._state.stroke_style))
        # Painter opacity (from ``_sync``) carries ``global_alpha`` - fill_text
        # relies on the same seam, so the outline needs no per-pen alpha.
        config = QTextCharFormat()
        config.setTextOutline(pen)
        config.setFont(qfont)
        layout = QTextLayout(text, qfont)
        line_range = QTextLayout.FormatRange()
        line_range.start = 0
        line_range.length = len(text)
        line_range.format = config
        layout.setFormats([line_range])
        layout.beginLayout()
        line = layout.createLine()
        if line is None:
            painter.restore()
            return
        line.setLineWidth(1e9)
        line.setPosition(QPointF(dx, dy - line.ascent()))
        layout.endLayout()
        layout.draw(painter, QPointF(0.0, 0.0))
        painter.restore()

    def fill_clusters(self, items: list[tuple[str, float]], x: float, y: float) -> None:
        """Paint grapheme clusters at absolute fragment-relative x offsets.

        shared-geometry paint: each cluster lands at the layout's layout prefix advance - the
        exact x the caret and hit-testing already use - so an unchanged prefix never re-slides
        as text grows (the typing shimmer a single stretched whole-run ``drawText`` causes
        when its layout/Qt advance ratio shifts sub-pixel). Unlike :meth:`fill_text` there is
        no whole-run box to stretch into: the position already carries the layout advance, so
        the horizontal scale is just the font-size ``factor`` and we set font+pen ONCE, then
        """
        if not items:
            return
        self._sync()
        qfont, factor = self._current_font()
        painter = self._painter
        _tr = painter.worldTransform()
        _u = abs(_tr.m11()) or abs(_tr.m22()) or 1.0
        oy = round(y * _u) / _u
        painter.save()
        painter.setFont(qfont)
        painter.setPen(qcolor(self._state.fill_style))
        fm, _vert = _canvas_fm(self._state.font, self._state.word_spacing, qfont)
        inv = 1.0 / factor if factor else 1.0
        scaled = abs(factor - 1.0) >= 1e-6
        if scaled:
            painter.scale(factor, factor)
            sy = oy * inv
        else:
            sy = oy

        # Batch consecutive clusters whose Qt advance matches the layout
        # prefix advance within sub-pixel tolerance (0.4px). Whenever a cluster
        # diverges (kerning/justification/script boundary), flush the chunk and
        # snap the next chunk to the exact layout ox so caret alignment and
        # zero-shimmer guarantees hold while cutting drawText calls 5x-10x.
        run_start_cx: float | None = None
        run_expected_dx: float = 0.0
        run_parts: list[str] = []

        def _flush_run() -> None:
            nonlocal run_start_cx, run_expected_dx
            if run_start_cx is None or not run_parts:
                run_parts.clear()
                run_start_cx = None
                run_expected_dx = 0.0
                return
            chunk = "".join(run_parts)
            ox = round((x + run_start_cx) * _u) / _u
            if scaled:
                painter.drawText(QPointF(ox * inv, sy), chunk)
            else:
                painter.drawText(QPointF(ox, sy), chunk)
            run_parts.clear()
            run_start_cx = None
            run_expected_dx = 0.0

        for text, cx in items:
            if not text:
                continue
            if run_start_cx is None:
                run_start_cx = cx
                run_parts.append(text)
                run_expected_dx = fm.horizontalAdvance(text) * factor
                continue
            if abs((cx - run_start_cx) - run_expected_dx) <= 0.4:
                run_parts.append(text)
                run_expected_dx += fm.horizontalAdvance(text) * factor
            else:
                _flush_run()
                run_start_cx = cx
                run_parts.append(text)
                run_expected_dx = fm.horizontalAdvance(text) * factor
        _flush_run()
        painter.restore()

    def measure_text(self, text: str) -> QtTextMetrics:
        qfont, factor = self._current_font()
        fm, vert = _canvas_fm(self._state.font, self._state.word_spacing, qfont)
        if _is_pdf_measure_context():
            # Font-backed seam (mounted editor): report what fill_text will
            # occupy - the layout seam plus the per-draw wordSpacing Qt adds
            # after every space - so adapter, layout and paint agree.
            width = measure_text_width(text, self._state.font)
            spacing = _SIGNED_PX_RE.search(self._state.word_spacing)
            if spacing:
                width += float(spacing.group(1)) * text.count(" ")
        else:
            # Shim seated: fill_text paints Qt's advance - mirror it exactly
            # (fm carries wordSpacing).
            width = fm.horizontalAdvance(text) * factor
        # Ascent/descent stay Qt's either way: they position the raster's
        # baseline, not a layout box.
        return QtTextMetrics(
            width=width,
            ascent=vert[0] * factor,
            descent=vert[1] * factor,
        )

    def draw_image(self, img: Any, *args: float) -> None:
        """Draw a bitmap (0/2/4/8-argument canvas forms).

        form passes ``(sx, sy, sw, sh, dx, dy, dw, dh)``, the plain one
        ``(dx, dy, dw, dh)``.
        """
        if img is None:
            return
        if isinstance(img, QtPaintImage):
            qimage = img.image
        elif hasattr(img, "image") and isinstance(img.image, QImage):
            qimage = img.image
        else:
            raise TypeError(f"draw_image expects a QtPaintImage, got {type(img).__name__}")
        if qimage.isNull():
            return
        self._sync()
        self._painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if len(args) == 2:
            dx, dy = float(args[0]), float(args[1])
            dest = QRectF(dx, dy, float(qimage.width()), float(qimage.height()))
            self._painter.drawImage(dest, qimage)
        elif len(args) == 4:
            dx, dy, dw, dh = (float(v) for v in args)
            self._painter.drawImage(QRectF(dx, dy, dw, dh), qimage)
        elif len(args) == 8:
            sx, sy, sw, sh, dx, dy, dw, dh = (float(v) for v in args)
            self._painter.drawImage(QRectF(dx, dy, dw, dh), qimage, QRectF(sx, sy, sw, sh))
        elif len(args) == 0:
            dest = QRectF(0.0, 0.0, float(qimage.width()), float(qimage.height()))
            self._painter.drawImage(dest, qimage)
        else:
            raise TypeError(f"draw_image takes 0, 2, 4 or 8 arguments, got {len(args)}")

    def set_line_dash(self, segments: Sequence[float]) -> None:
        self._state.line_dash = tuple(float(v) for v in segments)

    # --- internals ----------------------------------------------------------
    def _connect(self, x: float, y: float) -> None:
        """Join the current subpath to (x, y) - ``line_to``, or ``move_to`` first.

        The rule: with no subpath yet this CREATES one at (x, y) instead of
        drawing a line out of nowhere. The emptiness test is the tracked flag,
        NOT ``elementCount()``: PySide6's ``setFillRule`` on a fresh
        ``QPainterPath`` leaves a single ``MoveTo(0, 0)`` element behind (probe:
        count 0 → 1), which would make ``arc()`` connect from the page origin -
        the "rope" the hollow-circle bullet drew to (0, 0).
        """
        if not self._path_started:
            self._path.moveTo(QPointF(x, y))
            self._path_started = True
        else:
            self._path.lineTo(QPointF(x, y))


def _as_paint_surface(canvas: QPainterPaintSurface) -> PaintSurface:
    """Type-check-time proof that the adapter satisfies the ``PaintSurface`` Protocol.

    Not called at runtime - ``mypy`` verifies the structural match on every run
    of the gate (``mypy solidwriting.model solidwriting.layout solidwriting.formats
    solidwriting.input solidwriting.ui``).
    """
    return canvas


# --- geometry helpers --------------------------------------------------------


def _norm_rect(x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
    """Paint rects tolerate negative extents; ``QRectF`` does not."""
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    return x, y, w, h


def _same_point(ax: float, ay: float, bx: float, by: float) -> bool:
    return abs(ax - bx) < 1e-9 and abs(ay - by) < 1e-9


def _unit(dx: float, dy: float) -> tuple[float, float] | None:
    mag = math.hypot(dx, dy)
    if mag < 1e-12:
        return None
    return dx / mag, dy / mag


def _clockwise_sweep(start: float, end: float) -> float:
    """The clockwise paint sweep from ``start`` to ``end`` (clamped to 2π).

    An end before the start wraps forward by whole turns; a span of a full
    turn or more is clamped to exactly one turn.
    """
    sweep = end - start
    if sweep < 0:
        sweep += math.ceil(-sweep / _TAU) * _TAU
        if sweep == 0:  # start ≡ end (mod 2π) → a whole turn, not nothing
            sweep = _TAU
    return min(sweep, _TAU)


def _qt_arc(
    path: QPainterPath, cx: float, cy: float, rx: float, ry: float, start: float, sweep: float
) -> None:
    """Append an elliptical arc to ``path`` in paint-surface angle conventions.

    Qt's ``arcTo`` wants the same y-down space with angles running the other
    way, so both the start and the span are negated (verified: Qt's +90 sweep
    from 0° ends at 12 o'clock, the paint surface's at 6). On an empty path Qt would insert
    ``moveTo(0, 0)`` first, so callers ``moveTo`` the arc start themselves.
    """
    path.arcTo(
        QRectF(cx - rx, cy - ry, 2 * rx, 2 * ry),
        -math.degrees(start),
        -math.degrees(sweep),
    )


def _arc_point(
    cx: float, cy: float, rx: float, ry: float, rot: float, theta: float
) -> tuple[float, float]:
    """The point on a (rotated) ellipse at canvas angle ``theta``."""
    ex = rx * math.cos(theta)
    ey = ry * math.sin(theta)
    if rot == 0:
        return cx + ex, cy + ey
    cos_r, sin_r = math.cos(rot), math.sin(rot)
    return cx + ex * cos_r - ey * sin_r, cy + ex * sin_r + ey * cos_r


def _rotated_arc(
    path: QPainterPath,
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    rot: float,
    start: float,
    sweep: float,
) -> None:
    """Append a rotated elliptical arc as cubic segments (see ``ellipse``).

    Split into ≤90° chunks and use the classic tangent factor
    ``k = 4/3·tan(Δθ/4)`` on the ellipse's own parametrisation, rotating each
    point and control point about the centre.
    """
    steps = max(1, math.ceil(abs(sweep) / (math.pi / 2)))
    delta = sweep / steps
    k = 4 / 3 * math.tan(delta / 4)
    cos_r, sin_r = math.cos(rot), math.sin(rot)

    def point(theta: float) -> tuple[float, float]:
        ex, ey = rx * math.cos(theta), ry * math.sin(theta)
        return cx + ex * cos_r - ey * sin_r, cy + ex * sin_r + ey * cos_r

    def tangent(theta: float) -> tuple[float, float]:
        tx, ty = -rx * math.sin(theta), ry * math.cos(theta)
        return tx * cos_r - ty * sin_r, tx * sin_r + ty * cos_r

    for step in range(steps):
        t0 = start + step * delta
        t1 = t0 + delta
        x0, y0 = point(t0)
        x3, y3 = point(t1)
        dx0, dy0 = tangent(t0)
        dx1, dy1 = tangent(t1)
        path.cubicTo(
            QPointF(x0 + k * dx0, y0 + k * dy0),
            QPointF(x3 - k * dx1, y3 - k * dy1),
            QPointF(x3, y3),
        )


def _align_offset(align: str, direction: str, advance: float) -> float:
    """Horizontal ``fill_text`` anchor offset (font units, negative = leftwards)."""
    rtl = direction == "rtl"
    if align == "center":
        return -advance / 2
    if align == "left":
        return 0.0
    if align == "right":
        return -advance
    if align == "start":
        return -advance if rtl else 0.0
    if align == "end":
        return 0.0 if rtl else -advance
    return 0.0


def _baseline_offset(baseline: str, ascent: float, descent: float) -> float:
    """Vertical ``fill_text`` anchor offset (font units, positive = downwards).

    The anchors: ``top`` puts the em-box top at the anchor, ``middle`` its
    centre, ``bottom``/``ideographic`` its bottom, ``hanging`` ≈ 0.8×ascent
    above it.
    """
    if baseline == "top":
        return ascent
    if baseline == "hanging":
        return ascent * 0.8
    if baseline == "middle":
        return (ascent - descent) / 2
    if baseline in ("bottom", "ideographic"):
        return -descent
    return 0.0  # "alphabetic" (canvas default) and unknown values


def _corner_radii(radii: float | Sequence[float]) -> tuple[float, ...]:
    """Rounded-rectangle radii → eight per-corner extents ``(tl_h, tl_v, …)``.

    A scalar hits all four corners; a sequence follows the shorthand
    (1 → all, 2 → [tl/br, tr/bl], 3 → [tl, tr/bl, br], 4 → tl, tr, br, bl) and
    each entry may be a ``[horizontal, vertical]`` pair. Negative radii clamp to
    0 (canvas throws; a paint pass must not die on a bad embedder value).
    """
    if isinstance(radii, (int, float)):
        items: list[Any] = [float(radii)] * 4
    else:
        items = list(radii)
        if len(items) == 1:
            items = items * 4
        elif len(items) == 2:
            items = [items[0], items[1], items[0], items[1]]
        elif len(items) == 3:
            items = [items[0], items[1], items[2], items[1]]
        else:
            items = items[:4]
        items += [0.0] * (4 - len(items))
    out: list[float] = []
    for value in items:
        if isinstance(value, (int, float)):
            out.extend((max(0.0, float(value)), max(0.0, float(value))))
            continue
        seq = list(value) if isinstance(value, Sequence) else [value]
        hx = max(0.0, float(seq[0])) if seq else 0.0
        vy = max(0.0, float(seq[1])) if len(seq) > 1 else hx
        out.extend((hx, vy))
    return tuple(out)
