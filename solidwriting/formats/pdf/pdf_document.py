# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build the reportlab document and its coordinate system."""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Sequence
from typing import Any

from fontTools.ttLib import TTFont as _TTFont  # type: ignore[import-untyped]
from reportlab.lib.colors import Color, toColor  # type: ignore[import-untyped]
from reportlab.lib.utils import ImageReader  # type: ignore[import-untyped]
from reportlab.pdfbase import pdfdoc, pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import SUBSETN, TTFont  # type: ignore[import-untyped]
from reportlab.pdfgen.canvas import Canvas  # type: ignore[import-untyped]

from solidwriting.formats.pdf._font_names import reportlab_font_source
from solidwriting.formats.pdf._gradient import PdfGradient
from solidwriting.formats.pdf._shaped_text import (
    SEQUENCES,
    alloc_vkeys,
    purge_doc_sequences,
    register_doc_sequences,
    shape_emission,
)
from solidwriting.formats.pdf.font_resolver import FontFace, has_rtl_script, is_rtl_run
from solidwriting.formats.pdf.measure_context import word_advance
from solidwriting.formats.pdf.units import PT

__all__ = ["PT", "PdfDocument", "PdfGradient"]


#: reportlab line-cap codes for ``"butt" | "round" | "square"``.
_LINE_CAPS: dict[str, int] = {"butt": 0, "round": 1, "square": 2}
#: reportlab line-join codes for ``"miter" | "round" | "bevel"``.
_LINE_JOINS: dict[str, int] = {"miter": 0, "round": 1, "bevel": 2}

#: module-level ``name -> (ascent, descent)`` as fractions of em (descent > 0),
#: read from the face's hhea table for the canvas ``baseline`` option.
_EM_METRICS: dict[str, tuple[float, float]] = {}

#: ``name -> parsed face`` for OOXML-parity widths: registered
#: ``bytes``/path sources are parsed once so :meth:`PdfDocument.width_of_string`
#: can answer from the same ``word_advance`` primitive the paint path draws
#: with. Missing entry (no bytes on hand) falls back to reportlab's stringWidth.
_FACE_BY_NAME: dict[str, FontFace] = {}

#: Font name -> whether the face carries an advanced-layout table. Only
#: such faces receive HarfBuzz direction/shaping in drawString.
_OT_ENGINE: dict[str, bool] = {}

#: The exact whitespace class used by the word-spacing path. Python's
#: ``\s`` and ``str.strip`` cover a different set, so spell it out.
_XML_WS_CLASS = r"\t\n\v\f\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_WS_SPLIT = re.compile(rf"[{_XML_WS_CLASS}]+")
_WS_TRIM = re.compile(rf"\A[{_XML_WS_CLASS}]+|[{_XML_WS_CLASS}]+\Z")

#: Reusing reportlab colors is safe: the exporter treats them as read-only paint
#: inputs, and parsing the same string with ``toColor`` is needlessly expensive.
_TO_COLOR_CACHE: dict[str, Any] = {}
_log = logging.getLogger(__name__)

#: Highest code point reportlab's ToUnicode builder can format (``%04X``).
_BMP_MAX = 0xFFFF


class _BmpCharCoverage(dict):

    def __contains__(self, code: object) -> bool:  # noqa: D105 - dunder
        if isinstance(code, int) and 0 <= code <= _BMP_MAX:
            return True
        return super().__contains__(code)

    def __getitem__(self, code: object) -> int:  # noqa: D105 - dunder
        if isinstance(code, int) and 0 <= code <= _BMP_MAX:
            return dict.get(self, code, 0)
        return dict.__getitem__(self, code)


def _utf16be_units(code: int) -> str:
    """Return ``code`` as UTF-16BE hex units for a ToUnicode ``bfchar`` value."""
    if code <= 0xFFFF:
        return f"{code:04X}"
    code -= 0x10000
    return f"{0xD800 | (code >> 10):04X}{0xDC00 | (code & 0x3FF):04X}"


def _make_tou_unicode_cmap(
    fontname: str,
    subset: list[int],
    sequences: dict[int, tuple[int, ...]] | None = None,
) -> str:
    """Write the ToUnicode cmap for one subset of ``fontname``.

    ``sequences`` maps slot position (== low byte of the embedded code) to the
    code-point sequence extracted from the shaped run; every entry present
    there emits a multi-codepoint bfchar value, which ISO 32000 permits. The
    codespace range keeps the original ``<00> <{LAST}>`` form in both cases.
    """
    entries = []
    for i, code in enumerate(subset):
        if i > 0xFF or code > 0x10FFFF:
            continue
        seq = sequences.get(i) if sequences else None
        if seq is not None:
            value = "".join(_utf16be_units(cp) for cp in seq)
        else:
            value = _utf16be_units(code)
        entries.append((i, value))
    cmap = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo",
        f"<< /Registry ({fontname})",
        f"/Ordering ({fontname})",
        "/Supplement 0",
        ">> def",
        f"/CMapName /{fontname} def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        f"<00> <{max(0, len(subset) - 1):02X}>",
        "endcodespacerange",
    ]
    for start in range(0, len(entries), 100):  # ISO 32000 limits each bfchar section
        chunk = entries[start : start + 100]
        cmap.append(f"{len(chunk)} beginbfchar")
        cmap.extend(f"<{i:02X}> <{value}>" for i, value in chunk)
        cmap.append("endbfchar")
    cmap.extend([
        "endcmap",
        "CMapName currentdict /CMap defineresource pop",
        "end",
        "end",
    ])
    return "\n".join(cmap)


class _AstralUnicodeTTFont(TTFont):
    """``TTFont`` variant that emits complete ToUnicode entries."""

    def addObjects(self, doc: Any) -> None:
        state_class = TTFont.State
        try:
            state = self.state[doc]
        except KeyError:
            state = self.state[doc] = state_class(self._asciiReadable)
        state.frozen = 1
        doc_sequences = SEQUENCES.get(doc)
        for n, subset in enumerate(state.subsets):
            internal_name = self.getSubsetInternalName(n, doc)[1:]
            base_name = (
                b"".join((SUBSETN(n), b"+", self.face.name, self.face.subfontNameX))
            ).decode("pdfdoc")
            pdf_font = pdfdoc.PDFTrueTypeFont()
            pdf_font.__Comment__ = f"Font {self.fontName} subset {n}"
            pdf_font.Name = internal_name
            pdf_font.BaseFont = base_name
            pdf_font.FirstChar = 0
            pdf_font.LastChar = len(subset) - 1
            pdf_font.Widths = pdfdoc.PDFArray(list(map(self.face.getCharWidth, subset)))
            cmap_stream = pdfdoc.PDFStream()
            cmap_stream.content = _make_tou_unicode_cmap(
                base_name,
                subset,
                doc_sequences.get(n) if doc_sequences else None,
            )
            if doc.compression:
                cmap_stream.filters = [pdfdoc.PDFZCompress]
            pdf_font.ToUnicode = doc.Reference(
                cmap_stream, f"toUnicodeCMap:{base_name}"
            )
            pdf_font.FontDescriptor = self.face.addSubsetObjects(doc, base_name, subset)
            _ = doc.Reference(pdf_font, internal_name)
            font_dict = doc.idToObject["BasicFonts"].dict
            font_dict[internal_name] = pdf_font
        if doc_sequences is not None:
            purge_doc_sequences(doc)
        del self.state[doc]




_PathSeg = tuple[str, tuple[float, ...]]


class PdfDocument:
    """PDF drawing seam over one reportlab ``Canvas``.

    Chained methods return ``self``. Path building is buffered: reportlab
    needs a ``PathObject`` at paint time, while the content stream consumes
    ``f``/``S``/``W`` directly. Buffering keeps ``fill`` and ``stroke``
    replaying the same path, with each paint consuming it.
    """

    __slots__ = (
        "_buf",
        "_canvas",
        "_fill_color",
        "_font",
        "_page_h_px",
        "_page_w_px",
        "_path",
        "_size",
        "_started",
        "_state_stack",
        "_stroke_color",
    )

    def __init__(self, *, auto_first_page: bool = False, compress: bool = True) -> None:
        self._buf = io.BytesIO()
        self._canvas = Canvas(self._buf, pageCompression=1 if compress else 0)
        self._font = "Helvetica"
        self._size = 10.0
        self._fill_color: str | None = None
        self._stroke_color: str | None = None
        self._state_stack: list[tuple[str | None, str | None, str, float]] = []
        self._page_w_px = 0.0
        self._page_h_px = 0.0
        self._path: list[_PathSeg] = []
        self._started = bool(auto_first_page)

    # --- document lifecycle -------------------------------------------------

    def add_page(self, width_px: float, height_px: float) -> PdfDocument:
        """Start a new page, flushing the previous one, with a y-down point frame."""
        if self._started:
            self._canvas.showPage()
        w_pt = width_px * PT
        h_pt = height_px * PT
        self._canvas.setPageSize((w_pt, h_pt))
        self._canvas.transform(1, 0, 0, -1, 0, h_pt)
        self._page_w_px = width_px
        self._page_h_px = height_px
        self._path = []
        self._fill_color = None
        self._stroke_color = None
        self._state_stack.clear()
        self._started = True
        return self

    def end(self) -> bytes:
        canvas = self._canvas
        # Write the /Dests name tree explicitly: reportlab emits it only when
        # given a dict. The entries are bound by add_named_destination and
        # outline keys.
        canvas._doc.Catalog.Dests = pdfdoc.PDFDictionary(dict(canvas._destinations))  # type: ignore[attr-defined]
        return bytes(canvas.getpdfdata())

    # --- graphics state -----------------------------------------------------

    def save(self) -> PdfDocument:
        self._state_stack.append((self._fill_color, self._stroke_color, self._font, self._size))
        self._canvas.saveState()
        return self

    def restore(self) -> PdfDocument:
        self._canvas.restoreState()
        if self._state_stack:
            self._fill_color, self._stroke_color, self._font, self._size = self._state_stack.pop()
        return self

    def translate(self, x: float, y: float) -> PdfDocument:
        self._canvas.translate(x, y)
        return self

    def scale(
        self,
        x: float,
        y: float | None = None,
        origin: Sequence[float] | None = None,
    ) -> PdfDocument:
        """Scale by ``x`` on both axes unless ``y`` is given."""
        sy = x if y is None else y
        if origin is not None:
            self._canvas.translate(origin[0], origin[1])
            self._canvas.scale(x, sy)
            self._canvas.translate(-origin[0], -origin[1])
        else:
            self._canvas.scale(x, sy)
        return self

    def rotate(self, angle: float, origin: Sequence[float] | None = None) -> PdfDocument:
        """
        y-down frame; ``origin`` composes translate/rotate/translate(-o)."""
        if origin is not None:
            self._canvas.translate(origin[0], origin[1])
            self._canvas.rotate(angle)
            self._canvas.translate(-origin[0], -origin[1])
        else:
            self._canvas.rotate(angle)
        return self

    def transform(self, a: float, b: float, c: float, d: float, e: float, f: float) -> PdfDocument:
        self._canvas.transform(a, b, c, d, e, f)
        return self

    # --- path building (buffered until a paint op) --------------------------

    def move_to(self, x: float, y: float) -> PdfDocument:
        self._path.append(("M", (x, y)))
        return self

    def line_to(self, x: float, y: float) -> PdfDocument:
        self._path.append(("L", (x, y)))
        return self

    def bezier_curve_to(
        self, x1: float, y1: float, x2: float, y2: float, x3: float, y3: float
    ) -> PdfDocument:
        self._path.append(("C", (x1, y1, x2, y2, x3, y3)))
        return self

    def quadratic_curve_to(self, cpx: float, cpy: float, x: float, y: float) -> PdfDocument:
        x0, y0 = self._current_point()
        c1x = x0 + 2.0 / 3.0 * (cpx - x0)
        c1y = y0 + 2.0 / 3.0 * (cpy - y0)
        c2x = x + 2.0 / 3.0 * (cpx - x)
        c2y = y + 2.0 / 3.0 * (cpy - y)
        self._path.append(("C", (c1x, c1y, c2x, c2y, x, y)))
        return self

    def rect(self, x: float, y: float, w: float, h: float) -> PdfDocument:
        self._path.append(("R", (x, y, w, h)))
        return self

    def rounded_rect(self, x: float, y: float, w: float, h: float, r: float) -> PdfDocument:
        self._path.append(("RR", (x, y, w, h, r)))
        return self

    def ellipse(self, x: float, y: float, rx: float, ry: float) -> PdfDocument:
        self._path.append(("E", (x, y, rx, ry)))
        return self

    def circle(self, x: float, y: float, r: float) -> PdfDocument:
        self._path.append(("E", (x, y, r, r)))
        return self

    def close_path(self) -> PdfDocument:
        self._path.append(("Z", ()))
        return self

    def _current_point(self) -> tuple[float, float]:
        """Last point of the buffered path (0, 0 when the path is empty)."""
        for op, args in reversed(self._path):
            if op in ("M", "L"):
                return (args[0], args[1])
            if op == "C":
                return (args[4], args[5])
        return (0.0, 0.0)

    def _path_object(self) -> Any:
        """Materialize the buffered path into a fresh reportlab ``PathObject``."""
        p = self._canvas.beginPath()
        for op, a in self._path:
            if op == "M":
                p.moveTo(a[0], a[1])
            elif op == "L":
                p.lineTo(a[0], a[1])
            elif op == "C":
                p.curveTo(a[0], a[1], a[2], a[3], a[4], a[5])
            elif op == "Q":
                p.curveTo(a[0], a[1], a[2], a[3], a[4], a[5])
            elif op == "R":
                p.rect(a[0], a[1], a[2], a[3])
            elif op == "RR":
                p.roundRect(a[0], a[1], a[2], a[3], a[4])
            elif op == "E":
                # Circles and ellipses are recorded by centre and radii.
                # reportlab's PathObject.ellipse wants the enclosing rectangle,
                # so shift by the radii. The un-shifted form drew every circle
                # as a half-size quarter-blob offset from its mark.
                p.ellipse(a[0] - a[2], a[1] - a[3], 2 * a[2], 2 * a[3])
            else:  # "Z"
                p.close()
        self._path = []
        return p

    # --- painting -----------------------------------------------------------

    def fill(self, color: str | PdfGradient | None = None) -> PdfDocument:
        if isinstance(color, PdfGradient) and len(color.stops) == 1:
            if not self._path:
                return self
            canvas = self._canvas
            canvas.saveState()
            try:
                solid = _to_gradient_color(color.stops[0][1])
                alpha = canvas._extgstate.getValue("ca") * float(getattr(solid, "alpha", 1.0))
                canvas.setFillColor(solid, alpha=alpha)
                canvas.drawPath(self._path_object(), stroke=0, fill=1)
            finally:
                canvas.restoreState()
            return self
        if isinstance(color, PdfGradient) and len(color.stops) >= 2:
            if not self._path:
                return self
            canvas = self._canvas
            canvas.saveState()
            try:
                canvas.clipPath(self._path_object(), stroke=0, fill=0)
                stops = sorted(color.stops, key=lambda stop: stop[0])
                positions = [offset for offset, _ in stops]
                colors = [_to_gradient_color(spec) for _, spec in stops]
                alphas = [float(getattr(item, "alpha", 1.0)) for item in colors]
                if all(alpha == alphas[0] for alpha in alphas):
                    if alphas[0] != 1:
                        current_alpha = canvas._extgstate.getValue("ca")
                        canvas.setFillAlpha(current_alpha * alphas[0])
                else:
                    _log.warning("PDF gradient varying stop opacity is ignored")
                duplicate_stops = len(set(positions)) != len(positions)
                if color.kind == "linear" and not duplicate_stops:
                    canvas.linearGradient(*color.coords, colors, positions=positions)
                else:
                    # The public radial helper exposes only concentric circles;
                    # constructing shading also supports hard-stop functions.
                    from reportlab.pdfgen.canvas import (  # type: ignore[import-untyped]
                        _buildColorFunction,
                        _normalizeColors,
                    )

                    space, components = _normalizeColors(colors)
                    function = (
                        _gradient_function_with_hard_stops(components, positions)
                        if duplicate_stops
                        else _buildColorFunction(components, positions)
                    )
                    shading_class = (
                        pdfdoc.PDFAxialShading
                        if color.kind == "linear"
                        else pdfdoc.PDFRadialShading
                    )
                    shading = shading_class(
                        *color.coords, Function=function, ColorSpace=space, Extend="[true true]"
                    )
                    canvas.shade(shading)
            finally:
                canvas.restoreState()
            return self
        if color is not None:
            self.fill_color(color)
        if not self._path:
            return self
        self._canvas.drawPath(self._path_object(), stroke=0, fill=1)
        return self

    def stroke_text(
        self, text: str, x: float, y: float, *, baseline: str = "alphabetic"
    ) -> PdfDocument:
        """Draw glyph outlines in the current stroke state."""
        canvas = self._canvas
        canvas.saveState()
        try:
            canvas.setFont(self._font, self._size)
            canvas.translate(x, y)
            canvas.scale(1, -1)
            dy = _baseline_offset(baseline, self._font, self._size)
            text = text.replace("\n", "")
            canvas.drawString(
                0, dy, text, mode=1,
                direction=self._direction(text), shaping=self._shaping_for(text),
            )
        finally:
            canvas.restoreState()
        return self

    def stroke(self, color: str | PdfGradient | None = None) -> PdfDocument:
        if color is not None:
            self.stroke_color(color)
        if not self._path:
            return self
        self._canvas.drawPath(self._path_object(), stroke=1, fill=0)
        return self

    def clip(self) -> PdfDocument:
        if not self._path:
            return self
        self._canvas.clipPath(self._path_object(), stroke=0, fill=0)
        return self

    # --- colour / state -----------------------------------------------------

    def fill_color(self, color: str | PdfGradient) -> PdfDocument:
        if isinstance(color, PdfGradient):
            if color.stops:
                key = f"gradient:{color.stops[0][1]}"
                if self._fill_color != key:
                    self._canvas.setFillColor(_to_color(color.stops[0][1]))
                    self._fill_color = key
            return self
        if self._fill_color != color:
            self._canvas.setFillColor(_to_color(color))
            self._fill_color = color
        return self

    def stroke_color(self, color: str | PdfGradient) -> PdfDocument:
        if isinstance(color, PdfGradient):
            if color.stops:
                key = f"gradient:{color.stops[0][1]}"
                if self._stroke_color != key:
                    self._canvas.setStrokeColor(_to_color(color.stops[0][1]))
                    self._stroke_color = key
            return self
        if self._stroke_color != color:
            self._canvas.setStrokeColor(_to_color(color))
            self._stroke_color = color
        return self

    def fill_opacity(self, alpha: float) -> PdfDocument:
        self._canvas.setFillAlpha(alpha)
        return self

    def stroke_opacity(self, alpha: float) -> PdfDocument:
        self._canvas.setStrokeAlpha(alpha)
        return self

    def line_width(self, w: float) -> PdfDocument:
        self._canvas.setLineWidth(w)
        return self

    def line_cap(self, cap: str) -> PdfDocument:
        self._canvas.setLineCap(_LINE_CAPS.get(cap, 0))
        return self

    def line_join(self, join: str) -> PdfDocument:
        self._canvas.setLineJoin(_LINE_JOINS.get(join, 0))
        return self

    def dash(
        self,
        length: float | Sequence[float],
        space: float | None = None,
        phase: float = 0,
    ) -> PdfDocument:
        if isinstance(length, Sequence):
            array = [float(v) for v in length]
        else:
            array = [float(length), float(length if space is None else space)]
        self._canvas.setDash(array, phase)
        return self

    def undash(self) -> PdfDocument:
        self._canvas.setDash([], 0)
        return self

    # --- fonts / text -------------------------------------------------------

    def register_font(self, name: str, source: bytes | str) -> PdfDocument:
        if name not in pdfmetrics.getRegisteredFontNames():
            pdf_source = reportlab_font_source(name, source)
            stream: Any = io.BytesIO(pdf_source) if isinstance(pdf_source, bytes) else pdf_source
            # The subset byte is independent of the code unit width; the emittance
            # below writes every BMP or astral code point as valid UTF-16BE.
            font = _AstralUnicodeTTFont(name, stream)
            # Reportlab collapses every code the face lacks onto
            # byte 0 (ToUnicode <0000>) and the extracted text turns to NULs.
            # Wrap the face's map BEFORE first use so each BMP code gets its own
            # subset slot; see _BmpCharCoverage.
            font.face.charToGlyph = _BmpCharCoverage(font.face.charToGlyph)
            pdfmetrics.registerFont(font)
        if name not in _EM_METRICS:
            _EM_METRICS[name] = _em_metrics(source)
        if name not in _FACE_BY_NAME:
            try:
                if isinstance(source, bytes):
                    face_bytes = source
                else:
                    with open(source, "rb") as fh:
                        face_bytes = fh.read()
                _FACE_BY_NAME[name] = FontFace(name, face_bytes)
            except Exception:  # unparseable source - width_of_string falls back
                pass
        if name not in _OT_ENGINE:
            _OT_ENGINE[name] = _has_advanced_layout(source)
        return self

    def font(self, name: str) -> PdfDocument:
        self._font = name
        return self

    def font_size(self, size: float) -> PdfDocument:
        self._size = float(size)
        return self

    def width_of_string(self, text: str) -> float:
        """Reserved width for ``text`` in the SAME primitive the paint path
        draws with (:func:`solidwriting.formats.pdf.measure_context.word_advance`
        over the registered face), so a PDF's painted glyphs land where the
        engine broke its lines. reportlab's ``stringWidth`` stays as the
        fallback for names registered without bundled-face bytes; for the
        bundled faces its raw ``hmtx`` sum misses OOXML's per-glyph rounding
        (host measurement differed by 17.65 px on Arimo before this)."""
        face = _FACE_BY_NAME.get(self._font)
        if face is not None:
            return word_advance(face, text, self._size)
        return float(pdfmetrics.stringWidth(text, self._font, self._size))

    def _direction(self, run: str) -> str:
        """Return the base direction reportlab needs for ``run``."""
        return "rtl" if is_rtl_run(run) else "ltr"

    def _shaping_for(self, run: str) -> bool:
        """Return whether reportlab should run HarfBuzz on ``run``.

        An RTL script anywhere needs shaping, even if an LTR word starts the
        line; ordinary Latin text keeps reportlab's fast path.
        """
        return _OT_ENGINE.get(self._font, False) and has_rtl_script(run)

    def _draw_string(self, text: str, x: float, y: float) -> None:
        """Draw logical text at ``x`` and let reportlab shape/reorder it."""
        self._canvas.drawString(
            x, y, text, direction=self._direction(text), shaping=self._shaping_for(text),
        )

    def text_sequence(
        self,
        runs: Sequence[tuple[float, str]],
        y: float,
        *,
        baseline: str = "alphabetic",
    ) -> PdfDocument:
        """Draw a sequence of same-font/fill runs in one paint state."""
        if not runs:
            return self
        dy = _baseline_offset(baseline, self._font, self._size)
        canvas = self._canvas
        canvas.saveState()
        canvas.setFont(self._font, self._size)
        canvas.translate(0, y)
        canvas.scale(1, -1)
        # A run that needs bidi/shaping goes through reportlab's own path. Plain
        # left-to-right runs share ONE text object: each run sets its own
        # absolute text origin (`Tm`) and emits its glyphs, so positions are
        # exactly what one text object per run produced, while the `BT`/`ET`
        # pair, the font selection and reportlab's bidi probe are paid once per
        # fragment instead of once per word. A page draws thousands of words.
        needs_shaping = any(
            text and (is_rtl_run(text) or self._shaping_for(text)) for _, text in runs
        )
        if needs_shaping:
            for x, text in runs:
                if text:
                    self._draw_string(text, x, dy)
        else:
            block = canvas.beginText(0, dy)
            for x, text in runs:
                if not text:
                    continue
                block.setTextOrigin(x, dy)
                # textOut would also ask the canvas for the string width to
                # advance a cursor we never read (every run starts from its own
                # absolute origin), so emit the glyphs directly.
                block._textOut(text)  # noqa: SLF001 - reportlab's stable emitter
            canvas.drawText(block)
        canvas.restoreState()
        return self

    def text(
        self,
        text: str,
        x: float,
        y: float,
        *,
        line_break: bool = False,
        baseline: str = "alphabetic",
        word_spacing: float = 0,
    ) -> PdfDocument:
        """Draw text at ``(x, y)``.

        ``line_break`` is accepted but never wraps. Logical text is passed to
        reportlab, which applies bidi reordering and HarfBuzz shaping when
        the face and script require it. With word spacing, the text is trimmed
        and split on whitespace, then encoded word by word; the space width
        plus the extra spacing is folded into the preceding glyph advance
        instead of drawing the space glyph.
        """
        del line_break
        # Newlines never draw.
        text = text.replace("\n", "")
        canvas = self._canvas
        canvas.saveState()
        canvas.setFont(self._font, self._size)
        # Counter-flip: the page frame is y-down, glyphs are drawn y-up.
        canvas.translate(x, y)
        canvas.scale(1, -1)
        dy = _baseline_offset(baseline, self._font, self._size)
        if word_spacing:
            for pen, word in self._pdf_words(text, word_spacing):
                self._draw_string(word, pen, dy)
        else:
            self._draw_string(text, 0, dy)
        canvas.restoreState()
        return self

    def _pdf_words(self, text: str, word_spacing: float) -> list[tuple[float, str]]:
        trimmed = _WS_TRIM.sub("", text)
        if not trimmed:
            return []
        space_w = pdfmetrics.stringWidth(" ", self._font, self._size)
        out: list[tuple[float, str]] = []
        pen = 0.0
        for word in _WS_SPLIT.split(trimmed):
            out.append((pen, word))
            pen += pdfmetrics.stringWidth(word, self._font, self._size) + word_spacing + space_w
        return out

    def shaped_text(
        self,
        text: str,
        x: float,
        y: float,
        *,
        rtl: bool = False,
        word_spacing: float | None = None,
        baseline: str = "alphabetic",
    ) -> PdfDocument:
        """Emit ``text`` shaped by in-tree HarfBuzz (ADR-0006).

        The emission is already in visual order, so reportlab is asked for NOTHING but subset
        allocation and font-object lifecycle; its own bidi/shaping machinery stays inert. Each
        shaped slot is a plane-15 virtual key, remapped to reportlab's embedded codes by the
        first ``splitString`` call; the recorded per-slot sequences make the ToUnicode bfchar
        entries span every consumed code point (ISO 32000 permits multi-codepoint dstString
        values).
        """
        from reportlab.pdfbase.ttfonts import ShapeData, ShapedStr

        face_entry = _FACE_BY_NAME.get(self._font)
        if face_entry is None:
            # No bytes on hand: keep the logical-emission behaviour.
            return self.text(
                text,
                x,
                y,
                line_break=False,
                baseline=baseline,
                word_spacing=word_spacing or 0,
            )
        glyphs = shape_emission(text, face_entry.data, rtl)
        if not glyphs:
            return self
        rface = pdfmetrics.getFont(self._font)
        face = rface.face
        doc = self._canvas._doc  # reportlab document identity (subset state key)
        v_keys = alloc_vkeys(face, len(glyphs))
        shape_data = [
            ShapeData(
                g.cluster,
                g.x_advance,
                g.y_advance,
                g.x_offset,
                g.y_offset,
                g.x_advance,
            )
            for g in glyphs
        ]
        emission = ShapedStr(
            "".join(chr(k) for k in v_keys),
            shapeData=shape_data,
        )
        # Plane-15 virtual keys are absent from the face map, so reportlab would
        # treat them as missing glyphs (n=0, never recorded in `assignments`).
        # Pre-seed the map so `splitString` assigns monotonic codes and records
        # them for the lookup below.
        for key, glyph in zip(v_keys, glyphs, strict=True):
            face.charToGlyph[key] = glyph.gid
            face.charWidths[key] = glyph.x_advance
        rface.splitString(emission, doc)  # allocates subset slots, cached per doc
        assignments = rface.state[doc].assignments
        shaped: dict[int, dict[int, tuple[int, ...]]] = {}
        for key, glyph in zip(v_keys, glyphs, strict=True):
            n = assignments[key]
            face.charToGlyph[n] = glyph.gid
            face.charWidths[n] = glyph.x_advance
            shaped.setdefault(n >> 8, {})[n & 0xFF] = glyph.sequence
        register_doc_sequences(doc, shaped)
        canvas = self._canvas
        canvas.saveState()
        canvas.setFont(self._font, self._size)
        # Same y-frame flip as :meth:`text`: the page frame is y-down.
        canvas.translate(x, y)
        canvas.scale(1, -1)
        dy = _baseline_offset(baseline, self._font, self._size)
        canvas.drawString(
            0,
            dy,
            emission,
            shaping=False,
            direction=None,
            wordSpace=float(word_spacing or 0.0),
        )
        canvas.restoreState()
        return self

    # --- images -------------------------------------------------------------

    def image(self, data: bytes, x: float, y: float, w: float, h: float) -> PdfDocument:
        canvas = self._canvas
        reader = ImageReader(io.BytesIO(data))
        canvas.saveState()
        canvas.translate(x, y)
        canvas.scale(1, -1)
        canvas.drawImage(reader, 0, -h, width=w, height=h, mask="auto")
        canvas.restoreState()
        return self

    # --- navigation / outlines ---------------------------------------------

    def go_to(self, x: float, y: float, w: float, h: float, name: str) -> PdfDocument:
        """
        The destination ``name`` is a key registered with
        :meth:`add_named_destination` (or an outline key) on this document.
        """
        rect = self._canvas._absRect((x, y, x + w, y + h), 1)  # type: ignore[attr-defined]
        ann: Any = pdfdoc.PDFDictionary()
        ann["Type"] = pdfdoc.PDFName("Annot")
        ann["Subtype"] = pdfdoc.PDFName("Link")
        ann["Rect"] = pdfdoc.PDFArray(list(rect))
        ann["Border"] = "[0 0 0]"
        ann["Contents"] = pdfdoc.PDFString(f"GoTo {name}")
        action: Any = pdfdoc.PDFDictionary()
        action["S"] = pdfdoc.PDFName("GoTo")
        action["D"] = pdfdoc.PDFString(name)
        ann["A"] = action
        self._canvas._addAnnotation(ann)  # type: ignore[attr-defined]
        return self

    def link(self, x: float, y: float, w: float, h: float, url: str) -> PdfDocument:
        self._canvas.linkURL(url, (x, y, x + w, y + h), relative=1, thickness=0)
        return self

    def add_named_destination(self, name: str, y_px: float) -> PdfDocument:
        """Record a named destination, converting y-down pixels to y-up points."""
        h_pt = self._page_h_px * PT
        self._canvas.bookmarkPage(name, fit="XYZ", left=None, top=h_pt - y_px * PT, zoom=None)
        return self

    def outline(self, title: str, key: str, level: int, closed: bool | None = None) -> PdfDocument:
        self._canvas.addOutlineEntry(title, key, level, closed=closed)
        return self

    def linear_gradient(
        self, x0: float, y0: float, x1: float, y1: float
    ) -> PdfGradient:
        return PdfGradient("linear", (x0, y0, x1, y1))

    def radial_gradient(
        self, x0: float, y0: float, r0: float, x1: float, y1: float, r1: float
    ) -> PdfGradient:
        return PdfGradient("radial", (x0, y0, r0, x1, y1, r1))


def _gradient_function_with_hard_stops(colors: list[Any], positions: list[float]) -> Any:
    """Build a stitched function with a discontinuity at repeated positions."""
    groups: list[tuple[float, Any, Any]] = []
    for position, color in zip(positions, colors, strict=True):
        if groups and groups[-1][0] == position:
            offset, first, _ = groups[-1]
            groups[-1] = (offset, first, color)
        else:
            groups.append((position, color, color))
    if groups[0][0] > 0:
        groups.insert(0, (0.0, groups[0][1], groups[0][1]))
    if groups[-1][0] < 1:
        groups.append((1.0, groups[-1][2], groups[-1][2]))
    functions = [
        pdfdoc.PDFExponentialFunction(C0=left[2], C1=right[1], N=1)
        for left, right in zip(groups, groups[1:], strict=False)
    ]
    if len(functions) == 1:
        return functions[0]
    return pdfdoc.PDFStitchingFunction(
        functions, [group[0] for group in groups[1:-1]], [0.0, 1.0] * len(functions),
        Domain="[0.0 1.0]",
    )


def _to_gradient_color(spec: str) -> Any:
    """Parse eight-digit hex stops in the paint surface's RRGGBBAA order."""
    text = spec.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{8}", text):
        red, green, blue, alpha = (int(text[i : i + 2], 16) / 255 for i in (1, 3, 5, 7))
        return Color(red, green, blue, alpha=alpha)
    return _to_color(spec)


def _to_color(spec: str) -> Any:
    """Colour (``#rgb``/``#rrggbb``/name/``rgb()``) → a reportlab ``Color``."""
    cached = _TO_COLOR_CACHE.get(spec)
    if cached is None:
        cached = toColor(spec)
        _TO_COLOR_CACHE[spec] = cached
    return cached


def _em_metrics(source: bytes | str) -> tuple[float, float]:
    """(ascent, descent) as fractions of em, positive - from the face's hhea."""
    stream: Any = io.BytesIO(source) if isinstance(source, bytes) else source
    tt = _TTFont(stream, lazy=True)
    upem = float(tt["head"].unitsPerEm)
    hhea = tt["hhea"]
    return (abs(float(hhea.ascender)) / upem, abs(float(hhea.descender)) / upem)


def _has_advanced_layout(source: bytes | str) -> bool:
    """Does this face carry an advanced-layout table?

    AAT ``morx`` wins, otherwise OpenType ``GSUB``/``GPOS``. Only such faces
    keep runs logical; reportlab applies direction/shaping.
    """
    stream: Any = io.BytesIO(source) if isinstance(source, bytes) else source
    tt = _TTFont(stream, lazy=True)
    tags = tt.keys()
    return "morx" in tags or "GSUB" in tags or "GPOS" in tags


def _baseline_offset(baseline: str | None, font: str, size: float) -> float:
    """Local y-shift for the text baseline option (0 for alphabetic).

    The local frame is y-up (the page was flipped), so a shift that moves text
    DOWN in y-down space is negative here.
    """
    if not baseline or baseline == "alphabetic":
        return 0.0
    ascent, descent = _EM_METRICS.get(font, (0.8, 0.2))
    a = ascent * size
    d = descent * size
    if baseline == "top":
        return -a
    if baseline == "bottom":
        return d
    if baseline in ("middle", "center"):
        return -(a - d) / 2
    return 0.0

