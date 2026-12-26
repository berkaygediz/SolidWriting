# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Resolve and register font faces for PDF output."""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Literal

from fontTools.ttLib import TTFont as _TTFont  # type: ignore[import-untyped]
from fontTools.unicodedata import script as _script_code  # type: ignore[import-untyped]
from unified_libs.ooxml.symbol_fonts import (
    decode_symbol_codepoint,
    decode_symbol_text,
    is_symbol_font,
)

from solidwriting.layout.clones import (
    ARABIC_FONT_FAMILY,
    CJK_FONT_FAMILY,
    FONT_FILES,
    HANGUL_FONT_FAMILY,
    HEBREW_FONT_FAMILY,
    MATH_FONT_FAMILY,
    SYMBOLS_FONT_FAMILY,
    clone_family_for,
    clone_font_file,
)
from solidwriting.layout.custom_registry import (
    CustomFontFaceBytes,
    CustomFontRegistry,
    active_font_registry,
    custom_font_for,
)
from solidwriting.layout.prepare_cache import active_fallback_for
from solidwriting.resources import fonts_dir as _bundled_fonts_dir

__all__ = [
    "FALLBACK_FAMILIES",
    "FALLBACK_FILE",
    "SINGLE_FACE_FILES",
    "FontFace",
    "FontLayout",
    "ResolvedFont",
    "builtins_registered",
    "clear_custom_font_bytes",
    "fonts_dir",
    "fonts_loaded",
    "has_rtl_script",
    "is_rtl_run",
    "loaded_face_digests",
    "register_builtin_fonts",
    "register_custom_font_bytes",
    "register_font",
    "resolve_font",
    "segment_by_face",
]

FALLBACK_FAMILIES: tuple[str, ...] = (MATH_FONT_FAMILY, SYMBOLS_FONT_FAMILY)

SINGLE_FACE_FILES: dict[str, str] = {
    MATH_FONT_FAMILY: "StixTwoMath-Regular.ttf",
    CJK_FONT_FAMILY: "NotoSansSC-Regular.ttf",
    HANGUL_FONT_FAMILY: "NotoSansKR-Regular.ttf",
    ARABIC_FONT_FAMILY: "NotoSansArabic-Regular.ttf",
    HEBREW_FONT_FAMILY: "NotoSansHebrew-Regular.ttf",
    SYMBOLS_FONT_FAMILY: "NotoSansSymbols2-Regular.ttf",
}

MATH_FONT_FILE: str = SINGLE_FACE_FILES[MATH_FONT_FAMILY]
CJK_FONT_FILE: str = SINGLE_FACE_FILES[CJK_FONT_FAMILY]
HANGUL_FONT_FILE: str = SINGLE_FACE_FILES[HANGUL_FONT_FAMILY]
ARABIC_FONT_FILE: str = SINGLE_FACE_FILES[ARABIC_FONT_FAMILY]
HEBREW_FONT_FILE: str = SINGLE_FACE_FILES[HEBREW_FONT_FAMILY]
SYMBOLS_FONT_FILE: str = SINGLE_FACE_FILES[SYMBOLS_FONT_FAMILY]

FALLBACK_FILE = "Arimo-Regular.ttf"

# Dingbats none of the bundled faces carries, mapped to the nearest glyph the
# bundled set does have. OOXML falls back to an installed symbol face (Segoe UI
# Symbol) for these; without such a face the export would paint an empty
# .notdef box, so the closest bundled mark keeps the text readable.
_SYMBOL_SUBSTITUTES: dict[int, str] = {
    0x2714: "\u2713",  # ✔ heavy check mark        -> ✓ check mark
    0x2717: "\u00d7",  # ✗ ballot X                -> × multiplication sign
    0x2794: "\u2192",  # ➔ wide-headed arrow       -> → rightwards arrow
    0x27A2: "\u25BA",  # ➢ three-D arrowhead       -> ► black right-pointing pointer
}

# Resolve assets within the installed package, independently of the working directory.
_FONTS_DIR: Path | None = None


def fonts_dir() -> Path:
    """Directory of the bundled faces."""
    global _FONTS_DIR
    if _FONTS_DIR is None:
        _FONTS_DIR = _bundled_fonts_dir()
    return _FONTS_DIR


class FontFace:
    """One parsed bundled face: cmap, horizontal metrics and vertical extents."""

    __slots__ = (
        "_cmap",
        "content_digest",
        "_kern_pairs",
        "_metrics",
        "_notdef",
        "ascent",
        "data",
        "descent",
        "file",
        "units_per_em",
    )

    def __init__(self, file: str, data: bytes) -> None:
        self.file = file
        self.data = data
        self.content_digest = hashlib.sha256(data).hexdigest()
        tt = _TTFont(io.BytesIO(data), lazy=True)
        head = tt["head"]
        self.units_per_em: int = int(head.unitsPerEm)
        hhea = tt["hhea"]
        # hhea ascent is positive and descent is negative; keep both signs.
        self.ascent: int = int(hhea.ascender)
        self.descent: int = int(hhea.descender)
        cmap = tt.getBestCmap() or {}
        self._cmap: dict[int, str] = cmap
        metrics = tt["hmtx"].metrics
        self._metrics: dict[str, tuple[int, int]] = metrics
        self._notdef: int = int(metrics[".notdef"][0]) if ".notdef" in metrics else 0
        kern_pairs: dict[tuple[str, str], int] = {}
        if "kern" in tt:
            try:
                for subtable in tt["kern"].kernTables:
                    table = getattr(subtable, "kernTable", None)
                    if isinstance(table, dict):
                        for pair, value in table.items():
                            if value:
                                kern_pairs[pair] = int(value)
            except Exception:  # noqa: BLE001
                kern_pairs = {}
        self._kern_pairs: dict[tuple[str, str], int] = kern_pairs

    def has_glyph_for_code_point(self, cp: int) -> bool:
        return cp in self._cmap

    def kerning_adjustment(self, left_cp: int, right_cp: int) -> int:
        """Return horizontal kerning delta in font units for ``(left_cp, right_cp)``."""
        if not self._kern_pairs:
            return 0
        left_glyph = self._cmap.get(left_cp)
        right_glyph = self._cmap.get(right_cp)
        if left_glyph is None or right_glyph is None:
            return 0
        return self._kern_pairs.get((left_glyph, right_glyph), 0)

    def layout(self, text: str, *, apply_kerning: bool = False) -> FontLayout:
        """Return unscaled advance width and glyph names for ``text``.

        One glyph entry per code point; optional pair kerning from TrueType ``kern``.
        """
        metrics = self._metrics
        cmap = self._cmap
        notdef = self._notdef
        kern = self._kern_pairs if apply_kerning else None
        total = 0
        names: list[str] = []
        prev_glyph: str | None = None
        for ch in text:
            glyph = cmap.get(ord(ch))
            if glyph is not None and glyph in metrics:
                if kern and prev_glyph is not None:
                    total += kern.get((prev_glyph, glyph), 0)
                names.append(glyph)
                total += metrics[glyph][0]
                prev_glyph = glyph
            else:
                names.append(".notdef")
                total += notdef
                prev_glyph = None
        return FontLayout(advance_width=float(total), glyphs=tuple(names))

    def layout_advance(
        self,
        text: str,
        *,
        apply_kerning: bool = False,
        ligatures: str | None = None,
    ) -> float:
        has_lig = bool(ligatures and ligatures != "none")
        if (apply_kerning or has_lig) and text:
            try:
                from solidwriting.formats.pdf._shaped_text import (
                    opentype_features,
                    shaped_advance_units,
                )

                feats = opentype_features(apply_kerning=apply_kerning, ligatures=ligatures)
                return shaped_advance_units(text, self.data, rtl=False, features=feats)
            except Exception:  # noqa: BLE001
                pass
        metrics = self._metrics
        cmap = self._cmap
        notdef = self._notdef
        kern = self._kern_pairs if apply_kerning else None
        total = 0
        prev_glyph: str | None = None
        for ch in text:
            glyph = cmap.get(ord(ch))
            if glyph is not None and glyph in metrics:
                if kern and prev_glyph is not None:
                    total += kern.get((prev_glyph, glyph), 0)
                total += metrics[glyph][0]
                prev_glyph = glyph
            else:
                total += notdef
                prev_glyph = None
        return float(total)


@dataclass(frozen=True, slots=True)
class FontLayout:
    """Raw horizontal metrics for one text run.

    ``advance_width`` is in font units and unscaled. ``glyphs`` has one name
    per input code point, using ``.notdef`` when a code point is unmapped.
    """

    advance_width: float
    #: Glyph names, one per input code point (``.notdef`` when unmapped).
    glyphs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedFont:
    """A face resolved for measurement and embedding.

    ``file`` is the bundled filename and the registration key used by the PDF
    writer. ``synth_bold`` and ``synth_italic`` request synthetic emboldening
    or slant when a single-face fallback could not supply the requested style.
    """

    file: str
    font: FontFace
    bytes: bytes
    #: True when the requested family had no mapping and the fallback was used.
    substituted: bool
    synth_bold: bool = False
    synth_italic: bool = False


_LOADED: dict[str, FontFace] = {}
_FONT_LOCK = RLock()
_FONT_STATE_GENERATION = 0

#: Memo for :func:`resolve_font`. A page paints hundreds of runs and the answer
#: only depends on the requested face plus which registry is active, so the
#: lookup is repeated work. Registry identity and state are part of the key
#: because custom families and their definitions belong to that registry.
#: Face-byte registration clears the map so a new face is never masked.
_RESOLVE_MEMO: dict[
    tuple[str, bool, bool, CustomFontRegistry, int, int], ResolvedFont
] = {}


def register_font(file: str, data: bytes, overwrite: bool = False) -> None:
    """Register a face's bytes by key.

    Built-in registration is first-writer-wins; pass ``overwrite`` for custom
    fonts so an export honors the config it was called with.
    """
    _register_font(file, data, overwrite, invalidate=True)


def _register_font(file: str, data: bytes, overwrite: bool, *, invalidate: bool) -> None:
    global _FONT_STATE_GENERATION
    with _FONT_LOCK:
        previous = _LOADED.get(file)
        if previous is not None and (not overwrite or previous.data == data):
            return
    face = FontFace(file, data)
    with _FONT_LOCK:
        previous = _LOADED.get(file)
        if previous is not None and (not overwrite or previous.data == data):
            return
        _LOADED[file] = face
        _FONT_STATE_GENERATION += 1
        _RESOLVE_MEMO.clear()
    if invalidate:
        # Imports are deferred because the layout and PDF modules reference one another.
        from solidwriting.layout.metrics import invalidate_measurement_caches

        invalidate_measurement_caches()


def register_custom_font_bytes(faces: tuple[CustomFontFaceBytes, ...]) -> None:
    """Register the fetched bytes of custom faces.

    Keyed by the ACTIVE registry's synthetic filename so resolve_font and the
    embedder find them. Called from the render inside the synchronous span
    after the job's registry is made active.
    """
    reg = active_font_registry()
    with _FONT_LOCK:
        for f in faces:
            register_font(reg.face_key(f.family, f.style), f.bytes, True)


def clear_custom_font_bytes(reg: CustomFontRegistry) -> None:
    """Drop a job registry's custom faces after its export.

    No-op for the default registry (empty prefix).
    """
    global _FONT_STATE_GENERATION
    if not reg.face_key_prefix:
        return
    tag = f"__custom__{reg.face_key_prefix}"
    with _FONT_LOCK:
        keys = [key for key in _LOADED if key.startswith(tag)]
        for key in keys:
            del _LOADED[key]
        dropped = bool(keys)
        if dropped:
            _FONT_STATE_GENERATION += 1
            _RESOLVE_MEMO.clear()
    if dropped:
        from solidwriting.layout.metrics import invalidate_measurement_caches

        invalidate_measurement_caches()


def loaded_face_digests(
    registry: CustomFontRegistry | None = None,
) -> tuple[tuple[str, str], ...]:
    """Stable names and content digests for resolver faces used by a registry.

    Bundled faces keep their filenames. Custom synthetic keys are returned
    without the registry-instance prefix, so equivalent registries produce the
    same fingerprint.
    """
    active = registry if registry is not None else active_font_registry()
    custom_prefix = f"__custom__{active.face_key_prefix}"
    faces: list[tuple[str, str]] = []
    with _FONT_LOCK:
        snapshot = tuple(_LOADED.items())
    for filename, face in snapshot:
        if filename.startswith("__custom__"):
            if not filename.startswith(custom_prefix):
                continue
            name = filename.removeprefix(custom_prefix)
        else:
            name = filename
        digest = getattr(face, "content_digest", None)
        if not isinstance(digest, str):
            digest = hashlib.sha256(face.data).hexdigest()
        faces.append((name, digest))
    return tuple(sorted(faces))


def fonts_loaded() -> bool:
    """Any face in the ``loaded`` map."""
    with _FONT_LOCK:
        return len(_LOADED) > 0


def _loaded_face(file: str) -> FontFace | None:
    """Read one resolver face while synchronized with registration/removal."""
    with _FONT_LOCK:
        return _LOADED.get(file)


def builtins_registered() -> bool:
    """True once the BUNDLED clones are registered.
    Distinct from :func:`fonts_loaded` so that registering custom fonts first
    doesn't count as "the bundled faces are in" - the fallback Arimo face is
    the sentinel."""
    with _FONT_LOCK:
        return FALLBACK_FILE in _LOADED


_SINGLE_FACE_WARN: tuple[tuple[str, str, str], ...] = (
    (MATH_FONT_FILE, "math font", "equations will not typeset correctly"),
    (CJK_FONT_FILE, "CJK font", "Chinese text will not render correctly"),
    (HANGUL_FONT_FILE, "Hangul font", "Korean text will not render correctly"),
    (ARABIC_FONT_FILE, "Arabic font", "Arabic text will not render correctly"),
    (HEBREW_FONT_FILE, "Hebrew font", "Hebrew text will not render correctly"),
    (SYMBOLS_FONT_FILE, "symbol font", "dingbat and symbol glyphs will fall back"),
)


def register_builtin_fonts() -> None:
    """Register every bundled face.

    A guard keyed on the Arimo sentinel keeps a custom-first registration from
    skipping the load. Registration covers ``FONT_FILES`` plus the five
    single-face fallbacks; a face that fails to load is reported by warning and
    skipped so one bad file cannot stop the others.

    The measure half of the export host deliberately does not call this; see
    :mod:`solidwriting.formats.export_measure_host`.
    """
    if builtins_registered():
        return
    for file in FONT_FILES:
        _register_font(file, (fonts_dir() / file).read_bytes(), False, invalidate=False)
    # The bundled single-face fallbacks - registered alongside the clones so
    # equation / CJK / Arabic / Hebrew runs measure + embed identically across
    # editor / export.
    for file, label, problem in _SINGLE_FACE_WARN:
        try:
            _register_font(file, (fonts_dir() / file).read_bytes(), False, invalidate=False)
        except Exception:  # wraps each in try/catch - warn and continue.
            warnings.warn(
                f"[solidwriting] {label} {file} failed to load; {problem}",
                stacklevel=2,
            )


def _ensure(file: str) -> FontFace:
    with _FONT_LOCK:
        hit = _LOADED.get(file)
    if hit is not None:
        return hit
    path = fonts_dir() / file
    if not path.is_file():
        raise FileNotFoundError(
            "font registry: no fonts loaded - register fonts before measuring or exporting"
        )
    _register_font(file, path.read_bytes(), False, invalidate=False)
    with _FONT_LOCK:
        return _LOADED[file]


def resolve_font(family: str, bold: bool, italic: bool) -> ResolvedFont:
    """Resolve a requested family+style to a loaded face.

    A registered custom family resolves to ITS OWN faces (missing style falls
    back to its Regular), never substituted; otherwise it maps to the bundled
    clone (or Arimo). Answers are memoised per active registry.
    """
    while True:
        registry = active_font_registry()
        generation = _FONT_STATE_GENERATION
        key = (family, bold, italic, registry, registry.font_state, generation)
        hit_resolved = _RESOLVE_MEMO.get(key)
        if hit_resolved is not None:
            return hit_resolved
        resolved = _resolve_font_uncached(family, bold, italic)
        with _FONT_LOCK:
            if generation != _FONT_STATE_GENERATION:
                continue
            hit_resolved = _RESOLVE_MEMO.get(key)
            if hit_resolved is not None:
                return hit_resolved
            _RESOLVE_MEMO[key] = resolved
            return resolved


def _resolve_font_uncached(family: str, bold: bool, italic: bool) -> ResolvedFont:
    clone, substituted = clone_family_for(family)
    style: Literal["Regular", "Bold", "Italic", "BoldItalic"]
    if bold and italic:
        style = "BoldItalic"
    elif bold:
        style = "Bold"
    elif italic:
        style = "Italic"
    else:
        style = "Regular"

    # Custom font: prefer the exact style, fall back to its own Regular.
    if custom_font_for(clone) is not None:
        reg = active_font_registry()
        want_key = reg.face_key(clone, style)
        regular_key = reg.face_key(clone, "Regular")
        want = _loaded_face(want_key)
        if want is not None:
            return ResolvedFont(file=want_key, font=want, bytes=want.data, substituted=False)
        regular = _loaded_face(regular_key)
        if regular is not None:
            return ResolvedFont(
                file=regular_key,
                font=regular,
                bytes=regular.data,
                substituted=False,
                synth_bold=bold,
                synth_italic=italic,
            )
        # Registered as a custom family but its bytes never loaded: fall back to
        # the visible substitution path so a warning fires and the reported
        # file/flag stay honest.
        fb = _ensure(FALLBACK_FILE)
        return ResolvedFont(
            file=FALLBACK_FILE,
            font=fb,
            bytes=fb.data,
            substituted=True,
            synth_bold=bold,
            synth_italic=italic,
        )

    # Single-face built-ins (math, symbol, CJK/Hangul/Arabic/Hebrew fallback) ship only Regular.
    is_single_face = clone in SINGLE_FACE_FILES
    file = SINGLE_FACE_FILES.get(clone) or clone_font_file(clone, style)
    try:
        hit = _ensure(file)
    except FileNotFoundError:
        hit = None
    if hit is not None:
        return ResolvedFont(
            file=file,
            font=hit,
            bytes=hit.data,
            substituted=substituted,
            synth_bold=bold if is_single_face else False,
            synth_italic=italic if is_single_face else False,
        )
    # The requested face isn't loaded - report the fallback's file +
    # substituted:true so the metadata describes the face actually used.
    fb = _ensure(FALLBACK_FILE)
    return ResolvedFont(
        file=FALLBACK_FILE,
        font=fb,
        bytes=fb.data,
        substituted=True,
        synth_bold=bold,
        synth_italic=italic,
    )


def _is_hangul_cp(cp: int) -> bool:
    return any(
        low <= cp <= high
        for low, high in (
            (0x1100, 0x11FF),
            (0x3130, 0x318F),
            (0xA960, 0xA97F),
            (0xAC00, 0xD7AF),
            (0xD7B0, 0xD7FF),
            (0xFFA0, 0xFFDC),
        )
    )


def _script_for_cp(cp: int) -> Literal["hangul", "cjk", "arabic", "hebrew"] | None:
    if _is_hangul_cp(cp):
        return "hangul"
    sc = _script_code(chr(cp))
    if sc == "Hani" or sc in {"Hira", "Kana", "Jpan"}:
        return "cjk"
    if sc == "Arab":
        return "arabic"
    if sc == "Hebr":
        return "hebrew"
    return None


def _active_script_family_for_cp(cp: int) -> str | None:
    """Return the configured script fallback for ``cp``'s script, or ``None``.

    ``None`` means the script is opted out (configured ``""``) or has no
    fallback - the per-glyph safety net then leaves the document's own face
    alone instead of silently substituting a bundled one.
    """
    script = _script_for_cp(cp)
    return active_fallback_for(script) if script is not None else None


def _face_for_cp(
    cp: int, primary: ResolvedFont, *, bold: bool = False, italic: bool = False
) -> ResolvedFont:
    if primary.font.has_glyph_for_code_point(cp):
        return primary
    family = _active_script_family_for_cp(cp)
    if family is not None:
        fb = resolve_font(family, bold, italic)
        if not fb.substituted and fb.font.has_glyph_for_code_point(cp):
            return fb
    for fam in FALLBACK_FAMILIES:
        fb = resolve_font(fam, bold, italic)
        # Guard against a fallback that itself fell through to the Arimo default:
        # such a face would be substituted and still not have the glyph.
        if not fb.substituted and fb.font.has_glyph_for_code_point(cp):
            return fb
    return primary


@dataclass(frozen=True, slots=True)
class FaceSegment:

    text: str
    face: ResolvedFont


def segment_by_face(
    text: str,
    primary: ResolvedFont,
    *,
    requested_family: str | None = None,
    bold: bool = False,
    italic: bool = False,
) -> tuple[FaceSegment, ...]:
    """Split ``text`` into contiguous same-face segments.

    ASCII-only text returns a single primary-face segment (the fast path) unless
    a proprietary legacy symbol font (Symbol, Wingdings, Webdings) was requested
    and substituted by a fallback face, in which case its 8-bit/PUA code points
    are translated to Unicode equivalents first.
    """
    if text == "":
        return ()

    if requested_family and primary.substituted and is_symbol_font(requested_family):
        text = decode_symbol_text(requested_family, text)

    # Fast path: ASCII-only text - no per-glyph checks needed.
    if all(ord(ch) <= 0x7F for ch in text):
        return (FaceSegment(text=text, face=primary),)

    segs: list[FaceSegment] = []
    cur_face: ResolvedFont | None = None
    cur_text = ""

    # Iterating a Python str already yields whole code points (surrogate pairs
    for ch in text:
        cp = ord(ch)
        # Variation selectors (VS1-16, and the supplementary range) modify the
        # PRECEDING base character - keep them glued to its segment.
        if (0xFE00 <= cp <= 0xFE0F) or (0xE0100 <= cp <= 0xE01EF):
            if cur_face is not None:
                cur_text += ch
                continue
        if 0xF020 <= cp <= 0xF0FF and not primary.font.has_glyph_for_code_point(cp):
            mapped: str | None = None
            if requested_family and is_symbol_font(requested_family):
                mapped = decode_symbol_codepoint(requested_family, cp)
            if mapped is None:
                for fallback_sym in ("Wingdings", "Symbol", "Webdings"):
                    mapped = decode_symbol_codepoint(fallback_sym, cp)
                    if mapped is not None:
                        break
            if mapped is not None:
                ch = mapped
                cp = ord(ch[0])
        face = _face_for_cp(cp, primary, bold=bold, italic=italic)
        if face is primary and not primary.font.has_glyph_for_code_point(cp):
            # No bundled face covers this symbol, so paint the nearest mark one
            # does have instead of leaving a .notdef box. Measure and paint both
            # go through this split, so the reserved advance stays truthful.
            substitute = _SYMBOL_SUBSTITUTES.get(cp)
            if substitute is not None:
                ch = substitute
                cp = ord(ch)
                face = _face_for_cp(cp, primary, bold=bold, italic=italic)
        if cur_face is not None and cur_face.file == face.file:
            cur_text += ch
        else:
            if cur_face is not None and cur_text:
                segs.append(FaceSegment(text=cur_text, face=cur_face))
            cur_face = face
            cur_text = ch
    if cur_text and cur_face is not None:
        segs.append(FaceSegment(text=cur_text, face=cur_face))
    return tuple(segs)


# Scripts written right to left, in ISO 15924 form. fontTools reports ISO
# tags while OpenType uses lowercased four-letter tags; the two spellings
# that differ (Syriac and N'Ko) are listed in ISO form here.
_RTL_SCRIPTS: frozenset[str] = frozenset(
    {
        "Arab",  # Arabic
        "Hebr",  # Hebrew
        "Syri",  # Syriac
        "Thaa",  # Thaana
        "Cprt",  # Cypriot Syllabary
        "Khar",  # Kharosthi
        "Phnx",  # Phoenician
        "Nkoo",  # N'Ko
        "Lydi",  # Lydian
        "Avst",  # Avestan
        "Armi",  # Imperial Aramaic
        "Phli",  # Inscriptional Pahlavi
        "Prti",  # Inscriptional Parthian
        "Sarb",  # Old South Arabian
        "Orkh",  # Old Turkic, Orkhon Runic
        "Samr",  # Samaritan
        "Mand",  # Mandaic
        "Merc",  # Meroitic Cursive
        "Mero",  # Meroitic Hieroglyphs
        "Mani",  # Manichaean
        "Mend",  # Mende Kikakui
        "Nbat",  # Nabataean
        "Narb",  # Old North Arabian
        "Palm",  # Palmyrene
        "Phlp",  # Psalter Pahlavi
    }
)

#: Scripts that do not decide paragraph direction on their own.
_STRONG_SKIP: frozenset[str] = frozenset({"Zyyy", "Zinh", "Zzzz"})


def has_rtl_script(text: str) -> bool:
    """Does ``text`` contain an RTL script anywhere?

    ``is_rtl_run`` decides the base direction from the first strong code
    point; shaping is needed for every RTL script in the run, including an
    embedded word that comes after an LTR word.

    ``str.isascii`` is a fast C-level check, so the common pure-Latin run
    answers without a per-character script lookup.
    """
    if text.isascii():
        return False
    return any(_script_code(ch) in _RTL_SCRIPTS for ch in text)


def is_rtl_run(text: str) -> bool:
    """Would this text run be laid out right to left?

    The first strong code point decides: in ``"Hello שלום"`` the Latin ``H``
    wins (``False``), while in ``"12 שלום"`` the digits and the space are
    common and skipped, so the Hebrew decides (``True``). All-common input
    returns ``False``.
    """
    for ch in text:
        sc = _script_code(ch)
        if sc in _STRONG_SKIP:
            continue
        return sc in _RTL_SCRIPTS
    return False
