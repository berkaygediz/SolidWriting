# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Prepare-cache: paragraph → prepared inline items."""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal

from unified_libs.hyphenation import (
    hyphenate_text,
    is_language_supported,
    normalize_language,
)
from unified_libs.math.layout import equation_box
from unified_libs.textprep import layout_core as _textprep_layout_core
from unified_libs.textprep.analysis import (
    WhiteSpaceMode,
    clear_analysis_caches,
    is_cjk,
    set_analysis_locale,
)
from unified_libs.textprep.rich_inline import (
    PreparedRichInline,
    RichInlineItem,
    prepare_rich_inline,
)
from unified_libs.unicode_text.segmenter import GraphemeSegmenter
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.layout.clones import MATH_FONT_FAMILY, char_style_to_font, first_family_token
from solidwriting.layout.custom_registry import active_font_registry
from solidwriting.layout.metrics import measure_context_generation, measure_text_width
from solidwriting.layout.ruby import parse_ruby_xml
from solidwriting.model.document import Paragraph, Run

__all__ = [
    "SMALL_CAPS_SCALE",
    "PrepareCache",
    "PreparedRunSegment",
    "PreparedSegment",
    "RunSegment",
    "apply_case_transforms",
    "apply_cjk_locale",
    "active_fallback_for",
    "hidden_run_ranges",
    "prepare_run_segment",
    "prepare_runs",
    "script_split_runs",
    "segment_runs",
    "set_active_arabic_fallback",
    "set_active_cjk_fallback",
    "set_active_hangul_fallback",
    "set_active_hebrew_fallback",
]

SMALL_CAPS_SCALE: float = 0.80

# ---------------------------------------------------------------------------
# Script-fallback tuning for CJK, Arabic and Hebrew. The engine re-asserts the
# fallback families at the top of each layout pass, from its per-instance
# config. Concurrent editors and export jobs therefore each see their own
# config with no shared-mutable-state race and no lock: the values are set and
# read within one synchronous layout span.

# The CJK fallback family active for the CURRENT layout pass (None = leave CJK runs
# untouched, so the screen host's system fallback renders them).
_active_cjk_fallback: str | None = None


def _clear_fallback_measurements() -> None:
    from solidwriting.layout.metrics import clear_font_dependent_caches

    clear_font_dependent_caches()


def set_active_cjk_fallback(family: str | None = None) -> None:
    """Set the CJK fallback family for the upcoming layout pass.

    The engine applies it synchronously at the start of layout; an empty or
    whitespace-only value means no fallback.
    """
    global _active_cjk_fallback
    value = family.strip() if family and family.strip() else None
    if value != _active_cjk_fallback:
        _active_cjk_fallback = value
        _clear_fallback_measurements()


# The Arabic fallback family active for the current layout pass (None = leave
# Arabic runs untouched, so the screen host's system fallback renders them).
_active_arabic_fallback: str | None = None


def set_active_arabic_fallback(family: str | None = None) -> None:
    """Set the Arabic fallback family for the upcoming layout pass.

    The engine applies it synchronously at the start of layout; an empty or
    whitespace-only value means no fallback.
    """
    global _active_arabic_fallback
    value = family.strip() if family and family.strip() else None
    if value != _active_arabic_fallback:
        _active_arabic_fallback = value
        _clear_fallback_measurements()


# The Hangul fallback family active for the current layout pass (None = leave
# Hangul runs untouched, so the screen host's system fallback renders them).
_active_hangul_fallback: str | None = None


def set_active_hangul_fallback(family: str | None = None) -> None:
    """Set the Hangul fallback family for the upcoming layout pass."""
    global _active_hangul_fallback
    value = family.strip() if family and family.strip() else None
    if value != _active_hangul_fallback:
        _active_hangul_fallback = value
        _clear_fallback_measurements()


# The Hebrew fallback family active for the current layout pass (None = leave
# Hebrew runs untouched, so the screen host's system fallback renders them).
_active_hebrew_fallback: str | None = None


def set_active_hebrew_fallback(family: str | None = None) -> None:
    """Set the Hebrew fallback family for the upcoming layout pass.

    The engine applies it synchronously at the start of layout; an empty or
    whitespace-only value means no fallback.
    """
    global _active_hebrew_fallback
    value = family.strip() if family and family.strip() else None
    if value != _active_hebrew_fallback:
        _active_hebrew_fallback = value
        _clear_fallback_measurements()


# The analyzer locale is process-global, so the engine applies it at the top
# of layout() before any measurement. The call is idempotent per value, which
# keeps per-keystroke relayouts from thrashing the analyzer cache.
_last_locale: str | None = None
_last_locale_applied = False


def apply_cjk_locale(locale: str | None) -> None:
    global _last_locale, _last_locale_applied
    if _last_locale_applied and _last_locale == locale:
        return
    set_analysis_locale(locale)
    clear_analysis_caches()
    _last_locale = locale
    _last_locale_applied = True


def _has_cjk(text: str) -> bool:
    for ch in text:
        if is_cjk(ch):
            return True
    return False


def _is_arabic(ch: str) -> bool:
    """True when the code point is in any Arabic Unicode block.

    Arabic Supplement (0750-077F), Arabic Extended-B (0870-089F),
    Arabic Extended-A (08A0-08FF), Arabic Presentation Forms-A (FB50-FDFF),
    and Arabic Presentation Forms-B (FE70-FEFF).
    """
    cp = ord(ch)
    return (
        (0x0600 <= cp <= 0x06FF)
        or (0x0750 <= cp <= 0x077F)
        or (0x0870 <= cp <= 0x089F)
        or (0x08A0 <= cp <= 0x08FF)
        or (0xFB50 <= cp <= 0xFDFF)
        or (0xFE70 <= cp <= 0xFEFF)
    )


def active_fallback_for(script: str) -> str | None:
    """Return the fallback family active for ``script`` this pass, or ``None``.

    ``script`` is one of ``"cjk"``, ``"arabic"``, ``"hangul"`` or ``"hebrew"``.
    The PDF export's per-glyph fallback asks this before embedding a script
    face so an opted-out script (configured ``""``) keeps the document's own
    family instead of silently substituting the bundled face.
    """
    return {
        "cjk": _active_cjk_fallback,
        "arabic": _active_arabic_fallback,
        "hangul": _active_hangul_fallback,
        "hebrew": _active_hebrew_fallback,
    }.get(script)


def _has_arabic(text: str) -> bool:
    if text.isascii():
        return False
    for ch in text:
        if _is_arabic(ch):
            return True
    return False


def _is_hebrew(ch: str) -> bool:
    """True when the code point is in a Hebrew Unicode block.

    and the Hebrew letters/ligatures in Alphabetic Presentation Forms (FB1D-FB4F).
    """
    cp = ord(ch)
    return (0x0590 <= cp <= 0x05FF) or (0xFB1D <= cp <= 0xFB4F)


_HANGUL_RANGES: tuple[tuple[int, int], ...] = (
    (0x1100, 0x11FF),
    (0x3130, 0x318F),
    (0xA960, 0xA97F),
    (0xAC00, 0xD7AF),
    (0xD7B0, 0xD7FF),
    (0xFFA0, 0xFFDC),
)


def _is_hangul(ch: str) -> bool:
    cp = ord(ch)
    if cp < 0x1100:
        return False
    return any(low <= cp <= high for low, high in _HANGUL_RANGES)


def _has_hangul(text: str) -> bool:
    if text.isascii():
        # Every Hangul block starts above U+1100, so an ASCII run cannot hold
        # one: the C-level check answers the bulk of a document without the
        # per-character walk.
        return False
    for ch in text:
        if _is_hangul(ch):
            return True
    return False


def _has_hebrew(text: str) -> bool:
    if text.isascii():
        return False
    for ch in text:
        if _is_hebrew(ch):
            return True
    return False


ScriptTag = Literal["arabic", "hangul", "hebrew", "cjk", "other"]


def _script_of(
    ch: str,
    cjk_fam: str | None,
    arabic_fam: str | None,
    hangul_fam: str | None,
    hebrew_fam: str | None,
) -> ScriptTag:
    if arabic_fam and _is_arabic(ch):
        return "arabic"
    if hangul_fam and _is_hangul(ch):
        return "hangul"
    if hebrew_fam and _is_hebrew(ch):
        return "hebrew"
    if cjk_fam and is_cjk(ch):
        return "cjk"
    return "other"


def script_split_runs(runs: Sequence[Run]) -> tuple[Run, ...]:
    """Split runs at CJK/Arabic/Hangul/Hebrew ↔ other script boundaries.

    its configured fallback family. Offset-transparent: the concatenated text and
    its length are unchanged, so every downstream offset/itemIndex mapping still
    holds. No-op when no fallback fonts are configured or a run carries none of
    the script ranges above.
    """
    cjk_fam = _active_cjk_fallback
    arabic_fam = _active_arabic_fallback
    hangul_fam = _active_hangul_fallback
    hebrew_fam = _active_hebrew_fallback
    if not cjk_fam and not arabic_fam and not hangul_fam and not hebrew_fam:
        return tuple(runs)

    out: list[Run] = []
    changed = False
    for run in runs:
        run_family = first_family_token(run.style.font_family)
        needs_cjk = bool(cjk_fam) and run_family != cjk_fam and _has_cjk(run.text)
        needs_arabic = bool(arabic_fam) and run_family != arabic_fam and _has_arabic(run.text)
        needs_hangul = bool(hangul_fam) and run_family != hangul_fam and _has_hangul(run.text)
        needs_hebrew = bool(hebrew_fam) and run_family != hebrew_fam and _has_hebrew(run.text)
        if run.text == "" or not (needs_cjk or needs_arabic or needs_hangul or needs_hebrew):
            out.append(run)
            continue
        changed = True
        buf = ""
        buf_script: ScriptTag | None = None
        for ch in run.text:
            s = _script_of(ch, cjk_fam, arabic_fam, hangul_fam, hebrew_fam)
            if buf_script is not None and s != buf_script:
                _flush_script(
                    buf, buf_script, run, cjk_fam, arabic_fam, hangul_fam, hebrew_fam, out
                )
                buf = ""
            buf_script = s
            buf += ch
        _flush_script(buf, buf_script, run, cjk_fam, arabic_fam, hangul_fam, hebrew_fam, out)
    return tuple(out) if changed else tuple(runs)


def _flush_script(
    buf: str,
    buf_script: ScriptTag | None,
    run: Run,
    cjk_fam: str | None,
    arabic_fam: str | None,
    hangul_fam: str | None,
    hebrew_fam: str | None,
    out: list[Run],
) -> None:
    if buf == "":
        return
    font_family = run.style.font_family
    if buf_script == "arabic" and arabic_fam:
        font_family = arabic_fam
    elif buf_script == "hangul" and hangul_fam:
        font_family = hangul_fam
    elif buf_script == "hebrew" and hebrew_fam:
        font_family = hebrew_fam
    elif buf_script == "cjk" and cjk_fam:
        font_family = cjk_fam
    if font_family == run.style.font_family:
        out.append(Run(text=buf, style=run.style))
    else:
        out.append(Run(text=buf, style=replace(run.style, font_family=font_family)))


@dataclass(frozen=True, slots=True)
class RunSegment:

    # The segment's runs (\v stripped).
    runs: tuple[Run, ...]
    # Global UTF-16 offset of the segment start within the paragraph text.
    start_offset: int


@dataclass(frozen=True, slots=True)
class PreparedSegment:

    prepared: PreparedRichInline
    # The segment's runs (\v stripped); item indices map into this tuple.
    runs: tuple[Run, ...]
    # Global UTF-16 offset of the segment start within the paragraph text.
    start_offset: int


def segment_runs(runs: Sequence[Run]) -> tuple[RunSegment, ...]:
    """Split runs at ``"\\v"`` into per-segment run lists with global start offsets.
    length added to ``pos`` goes through ``u16_len``."""
    segs: list[RunSegment] = []
    cur: list[Run] = []
    seg_start = 0
    pos = 0
    for r in runs:
        local = 0  # code-point index into r.text
        while True:
            idx = r.text.find("\v", local)
            if idx < 0:
                break
            piece = r.text[local:idx]
            if piece:
                cur.append(Run(text=piece, style=r.style))
            pos += u16_len(piece)
            segs.append(RunSegment(runs=tuple(cur), start_offset=seg_start))
            pos += 1  # the \v itself occupies one offset
            seg_start = pos
            cur = []
            local = idx + 1
        rest = r.text[local:]
        if rest:
            # No split seen (local == 0): the run text is the whole text, so the
            # immutable Run itself can be shared instead of an equal copy.
            cur.append(r if local == 0 else Run(text=rest, style=r.style))
        elif (
            getattr(r.style, "ruby_xml", None) is not None
            or getattr(r.style, "pict_xml", None) is not None
        ):
            # Zero-text run carrying a ruby island or a VML horizontal rule:
            # keep it so the item layer can reserve space / round-trip it.
            cur.append(r)
        pos += u16_len(rest)
    segs.append(RunSegment(runs=tuple(cur), start_offset=seg_start))
    return tuple(segs)


def hidden_run_ranges(runs: Sequence[Run]) -> tuple[tuple[int, int], ...]:
    """Model UTF-16 ranges that occupy no visual width."""
    if not any(run.style.hidden for run in runs):
        return ()
    ranges: list[tuple[int, int]] = []
    offset = 0
    for run in runs:
        end = offset + u16_len(run.text)
        if run.style.hidden and end > offset:
            ranges.append((offset, end))
        offset = end
    return tuple(ranges)


def compact_inline_fractions(runs: Sequence[Run]) -> bool:
    """Use text-style fractions when a paragraph contains visible non-math text."""
    return any(r.text and not r.style.hidden and r.style.equation is None for r in runs)


#: Automatic hyphenation for the CURRENT layout pass, set by the engine from
#: ``w:autoHyphenation``. Module state mirrors the CJK/script fallbacks above: a
#: paragraph's prepared items depend on it, and threading it through every table,
#: band and text-box call site would touch far more code than it is worth.
_active_auto_hyphenation: bool = False
_active_do_not_hyphenate_caps: bool = False
_active_hyphenation_zone_px: float | None = None
_active_consecutive_hyphen_limit: int | None = None

#: Turkish-specific letters used as a fallback hint when a run omits ``w:lang``.
_TURKISH_HINT_CHARS: Final = frozenset("ğĞşŞıİ")


def set_active_auto_hyphenation(
    enabled: bool,
    *,
    do_not_hyphenate_caps: bool = False,
    hyphenation_zone_px: float | None = None,
    consecutive_hyphen_limit: int | None = None,
) -> None:
    """Configure automatic hyphenation state for the next layout pass."""
    global _active_auto_hyphenation, _active_do_not_hyphenate_caps
    global _active_hyphenation_zone_px, _active_consecutive_hyphen_limit
    _active_auto_hyphenation = enabled
    _active_do_not_hyphenate_caps = do_not_hyphenate_caps
    _active_hyphenation_zone_px = hyphenation_zone_px
    _active_consecutive_hyphen_limit = consecutive_hyphen_limit


def active_auto_hyphenation() -> bool:
    """Whether the current layout pass hyphenates automatically."""
    return _active_auto_hyphenation


def active_do_not_hyphenate_caps() -> bool:
    """Whether ALL-CAPS words are skipped by automatic hyphenation."""
    return _active_do_not_hyphenate_caps


def active_hyphenation_zone_px() -> float | None:
    """Active ``w:hyphenationZone`` width in px, or ``None`` when unset."""
    return _active_hyphenation_zone_px


def active_consecutive_hyphen_limit() -> int | None:
    """Active ``w:consecutiveHyphenLimit`` count, or ``None`` when unset."""
    return _active_consecutive_hyphen_limit


def _hyphenation_lang_for_run(run: Run) -> str | None:
    """Return the normalized hyphenation language for ``run``, or ``None`` to skip.

    Only ordinary visible text in a supported language is hyphenated: hidden text,
    equations, inline images and ruby/pict islands are atomic, and runs tagged with
    an unsupported script (e.g. CJK) are left untouched. When a run carries no
    ``w:lang`` tag, Turkish-specific letters select ``"tr"`` and otherwise English
    remains the default.
    """
    style = run.style
    if style.hidden or style.equation is not None or style.inline_image is not None:
        return None
    if getattr(style, "ruby_xml", None) or getattr(style, "pict_xml", None):
        return None
    lang = style.lang
    if lang is not None and lang.val is not None:
        if is_language_supported(lang.val):
            return normalize_language(lang.val)
        return None
    if any(ch in _TURKISH_HINT_CHARS for ch in run.text):
        return "tr"
    return "en"


def _hyphenatable_run(run: Run) -> bool:
    """Whether automatic hyphenation may split this run's words."""
    return _hyphenation_lang_for_run(run) is not None


def _to_items(
    runs: Sequence[Run], compact_fraction: bool = False, hyphenate: bool = False
) -> tuple[RichInlineItem, ...]:
    """Hidden runs stay in the list so item indices line up with seg.runs and the run-offset
    accounting is unchanged. They contribute empty text: no fragment, zero width, never
    painted. Offsets still span the full text.

    An inline equation is one U+FFFC reserving the math box width. The sentinel stays as the
    item text because empty-text items disappear during preparation. The occupied width of a
    non-breaking item is its natural width plus extra width, so extra width is the signed
    delta ``box.width - sentinel_width``: occupied then equals exactly ``box.width`` for
    """
    items: list[RichInlineItem] = []
    for run in runs:
        # Ruby annotation: the island run renders as its BASE text reserving the
        # base advance; the ruby itself paints above the line on the render side.
        # VML horizontal rule island: zero-width, unpainted. Kept so the writer
        # can re-emit the captured <w:pict> verbatim; no layout space is
        # reserved. OOXML is the ground truth for how the rule looks.
        pict = getattr(run.style, "pict_xml", None)
        if pict and not run.style.hidden:
            items.append(
                RichInlineItem(text="", font=char_style_to_font(run.style), break_="never")
            )
            continue
        ruby = getattr(run.style, "ruby_xml", None)
        if ruby and not run.style.hidden:
            font = char_style_to_font(run.style)
            info = parse_ruby_xml(ruby, float(run.style.font_size_px))
            if info is not None:
                items.append(
                    RichInlineItem(
                        text="",
                        font=font,
                        break_="never",
                        extra_width=measure_text_width(info.base_text, font),
                    )
                )
                continue
        if run.style.equation is not None and not run.style.hidden:
            font = char_style_to_font(run.style)
            box = equation_box(
                run.style.equation, MATH_FONT_FAMILY, run.style.font_size_px,
                compact_fraction=compact_fraction,
            )
            sentinel_w = measure_text_width(run.text, font)
            items.append(
                RichInlineItem(
                    text=run.text, font=font, break_="never", extra_width=box.width - sentinel_w
                )
            )
            continue
        if run.style.inline_image is not None and not run.style.hidden:
            font = char_style_to_font(run.style)
            sentinel_w = measure_text_width(run.text, font)
            items.append(
                RichInlineItem(
                    text=run.text,
                    font=font,
                    break_="never",
                    extra_width=run.style.inline_image.width_px - sentinel_w,
                )
            )
            continue
        h_lang = _hyphenation_lang_for_run(run) if hyphenate and not run.style.hidden else None
        items.append(
            RichInlineItem(
                text=(
                    ""
                    if run.style.hidden
                    else (
                        hyphenate_text(
                            run.text,
                            lang=h_lang,
                            skip_all_caps=_active_do_not_hyphenate_caps,
                        )
                        if h_lang is not None
                        else run.text
                    )
                ),
                font=char_style_to_font(run.style),
                letter_spacing=(
                    run.style.letter_spacing_px
                    if not run.style.hidden and run.style.letter_spacing_px is not None
                    else None
                ),
            )
        )
    return tuple(items)


# ---------------------------------------------------------------------------
# Case transforms (w:caps / w:smallCaps). Both render letters UPPERCASED; the
# transform is applied to throwaway DISPLAY runs the layout measures and paints,
# never to the model. It is offset-transparent: the per-code-point uppercase only
# substitutes forms whose UTF-16 length is unchanged, so the concatenated text
# length - and therefore every downstream offset/itemIndex/cluster mapping - is
# preserved (mirrors script_split_runs). The baked runs drop the caps/smallCaps
# flags so a second pass (e.g. tab pieces) is a clean no-op.


def _r2(n: float) -> float:
    """Round to two decimals, with halves toward positive infinity."""
    return math.floor(n * 100 + 0.5) / 100


# Small caps splits a run by reduced/full size; segment by GRAPHEME CLUSTER (not
# code point) so a combining mark stays attached to its base letter - otherwise a
# decomposed "ä" would split into a reduced "A" plus a full-size mark and the
# accent would mis-shape. The cluster granularity matches the layout engine.
_caps_segmenter = GraphemeSegmenter()


def _is_turkic_lang(lang: Any) -> bool:
    """True when the run language uses Turkic dotted-I case mapping (tr/az)."""
    for field_name in ("val", "bidi"):
        val = getattr(lang, field_name, None)
        if isinstance(val, str) and val:
            primary = val.strip().lower().replace("_", "-").split("-", 1)[0]
            if primary in ("tr", "az"):
                return True
    return False


def _upper_cp(cp: str, *, turkic: bool = False) -> str:
    """Length-preserving uppercase of ONE code point.

    occupies the same number of UTF-16 units (keeps offsets 1:1); else the
    original (rare expanding cases like ß→SS, ﬀ ligatures stay as authored).
    """
    if turkic and cp == "i":
        return "\u0130"
    up = cp.upper()
    return up if u16_len(up) == u16_len(cp) else cp


def _is_small_capped(cp: str, *, turkic: bool = False) -> bool:
    """A lowercase letter small-caps should shrink.

    changing its UTF-16 length.
    """
    if turkic and cp == "i":
        return True
    up = cp.upper()
    return u16_len(up) == u16_len(cp) and up != cp


def apply_case_transforms(runs: Sequence[Run]) -> tuple[Run, ...]:
    """Bake w:caps / w:smallCaps into display runs.

    at full size. smallCaps (takes precedence): uppercase every letter, but split
    the originally-lowercase letters into reduced-size sub-runs so the painters
    draw them smaller with no small-caps-specific code. No-op when no run carries
    either flag.
    """
    any_caps = False
    for r in runs:
        if (r.style.caps or r.style.small_caps) and not r.style.equation:
            any_caps = True
            break
    if not any_caps:
        return tuple(runs)

    out: list[Run] = []
    for run in runs:
        caps = run.style.caps
        small_caps = run.style.small_caps
        if (not caps and not small_caps) or run.style.equation or run.text == "":
            out.append(run)
            continue
        turkic = _is_turkic_lang(run.style.lang)
        base_style = replace(run.style, caps=None, small_caps=None)
        if not small_caps:
            out.append(
                Run(
                    text="".join(_upper_cp(c, turkic=turkic) for c in run.text),
                    style=base_style,
                )
            )
            continue
        reduced_size = _r2(run.style.font_size_px * SMALL_CAPS_SCALE)
        reduced_style = replace(base_style, font_size_px=reduced_size)
        buf = ""
        buf_reduced: bool | None = None
        for seg in _caps_segmenter.segment(run.text):
            # The cluster's BASE code point decides reduction (combining marks ride along).
            base = seg.segment[0]
            reduced = _is_small_capped(base, turkic=turkic)
            if buf_reduced is not None and reduced != buf_reduced:
                out.append(Run(text=buf, style=reduced_style if buf_reduced else base_style))
                buf = ""
            buf_reduced = reduced
            if reduced:
                buf += "".join(_upper_cp(c, turkic=turkic) for c in seg.segment)
            else:
                buf += seg.segment
        if buf:
            out.append(Run(text=buf, style=reduced_style if buf_reduced else base_style))
    return tuple(out)


@dataclass(frozen=True, slots=True)
class PreparedRunSegment:

    prepared: PreparedRichInline
    runs: tuple[Run, ...]


#: OOXML paragraphs lay out under ``pre-wrap``: OOXML preserves INTERNAL
#: repeated spaces inside a run (the ``dd-mon-yyyy dd-mon-yyyy``
#: schedule rows keep their 9/15/10 space runs). Boundary trim/one-gap
#: behaviour is unchanged - ``prepare_rich_inline`` still collapses
#: leading/trailing runs itself, so only interior spaces survive.
WORD_PARA_WHITE_SPACE: WhiteSpaceMode = "pre-wrap"


def prepare_run_segment(
    runs: Sequence[Run],
    white_space: WhiteSpaceMode | None = None,
    *,
    compact_fraction: bool = False,
    hyphenate: bool = False,
) -> PreparedRunSegment:
    """Prepare an arbitrary run list AND return the (case- + CJK-split) run list.

    itemIndex/offsets back to runs MUST use the returned ``runs`` (not the
    originals) - splitting changes the item count. ``white_space`` is forwarded
    to ``prepare_rich_inline`` (``"pre-wrap"`` for OOXML paragraphs, which
    preserve internal repeated spaces). ``hyphenate`` inserts soft hyphens into
    the ITEM text only, so the returned runs keep the model's offsets.
    """
    split = script_split_runs(apply_case_transforms(runs))
    return PreparedRunSegment(
        prepared=prepare_rich_inline(
            _to_items(split, compact_fraction, hyphenate),
            white_space,
            word_line_break_exceptions=True,
        ),
        runs=split,
    )


def prepare_runs(runs: Sequence[Run]) -> PreparedRichInline:
    """Prepare an arbitrary run list.

    laid out outside the per-paragraph segment cache).
    """
    return prepare_run_segment(runs).prepared


@dataclass(frozen=True, slots=True)
class _Entry:
    revision: int
    # The content-memo key this entry was served/build under - lets
    # evict/clear/retain_only drop the shared memo slot with the id-map entry.
    key: tuple[Any, ...]
    segments: tuple[PreparedSegment, ...]


# Content-keyed prepare memo, shared across PrepareCache instances (cold-mount schema sample:
# 2,834 of 20,926 gets re-prepare identical run content ≈ 0.13s, while first-occurrence work ≈
# 8.04s stays inherent). Key carries every input that feeds prepare: active registry identity
# + its font_state generation (fonts or metrics mutated in place), measurement generation,
# script fallbacks and analyzer locale (set per layout span), and the run content keyed by
# STYLE IDENTITY + text - the mapper shares style objects (78,426 runs → 3,235 distinct
# styles), so equal content keeps its hits while distinct-but-equal styles only miss
# (conservative). The value holds the registry and source styles so id() keys can't recycle;
_SEG_MEMO: dict[
    tuple[Any, ...], tuple[object, tuple[object, ...], tuple[PreparedSegment, ...]]
] = {}
_SEG_MEMO_MAX = 16384

#: LRU bound on the per-block id-map. The prepared content this map holds is
#: the single biggest retained structure on a large document (measured on the
#: 18615-block schema document: 19,421 entries = 56.0MB, with the prepared
#: rich-inline objects alone projecting 46MB) and it stays resident through
#: BOTH a cold open and every warm keystroke (membership pruning marks all
#: present blocks as touched, so nothing is ever dropped by size). The map is
#: a cache: any evicted entry re-prepares from content-keyed inputs to the
#: SAME output (byte-identical lines - identity gates live in the engine's
#: measured artifacts, not here), so bounding it is a pure memory/perf trade.
#: The recently-typed window stays hot; a block revisited after eviction pays
#: its one-time prepare again (~0.43ms/block measured) instead of every
#: document retaining GBs for blocks it may never measure again.
_PREP_MAX_ENTRIES = 4096


class PrepareCache:
    """Revision-keyed paragraph prepare cache.

    Bounded LRU (``_PREP_MAX_ENTRIES`` entries; ``max_entries=None`` opts out):
    the map doubles as recency bookkeeping - a hit moves to the newest end, a
    cap overflow evicts the coldest entry (dropping its shared memo slot, the
    same identity contract ``evict``/``retain_only`` honour).
    """

    __slots__ = ("_map", "_max_entries")

    def __init__(self, max_entries: int | None = _PREP_MAX_ENTRIES) -> None:
        self._map: OrderedDict[str, _Entry] = OrderedDict()
        self._max_entries = max_entries

    def __len__(self) -> int:
        """Return the number of cached paragraph preparations."""
        return len(self._map)

    def _remember(self, block_id: str, entry: _Entry) -> None:
        """Insert ``entry`` as newest and evict past the LRU cap."""
        self._map[block_id] = entry
        self._map.move_to_end(block_id)
        cap = self._max_entries
        if cap is not None:
            while len(self._map) > cap:
                old_id, old = self._map.popitem(last=False)
                _SEG_MEMO.pop(old.key, None)
                del old_id  # only the entry's memo key matters here

    def get(self, p: Paragraph) -> tuple[PreparedSegment, ...]:
        """Return the cached segments for ``p``, re-preparing on revision change.

        Revision only gates the per-instance id-map: prepare output depends on
        the runs + font state, not on the revision counter, so a revision bump
        with equal run content reuses the shared content memo's segments.
        """
        reg = active_font_registry()
        hyphenate = _active_auto_hyphenation and p.style.suppress_auto_hyphens is not True
        key: tuple[Any, ...] = (
            id(reg),
            reg.font_state,
            measure_context_generation(),
            _active_cjk_fallback,
            _active_hangul_fallback,
            _active_arabic_fallback,
            _active_hebrew_fallback,
            _last_locale,
            hyphenate,
            _active_do_not_hyphenate_caps if hyphenate else False,
            tuple((id(r.style), r.text) for r in p.runs),
            WORD_PARA_WHITE_SPACE,
        )
        hit = self._map.get(p.id)
        if hit is not None and hit.revision == p.revision and hit.key == key:
            self._map.move_to_end(p.id)
            return hit.segments

        shared = _SEG_MEMO.get(key)
        if shared is not None and shared[0] is reg:
            segments = shared[2]
            self._remember(p.id, _Entry(revision=p.revision, key=key, segments=segments))
            return segments

        built: list[PreparedSegment] = []
        for seg in segment_runs(p.runs):
            prepared_seg = prepare_run_segment(
                seg.runs, WORD_PARA_WHITE_SPACE,
                compact_fraction=compact_inline_fractions(p.runs),
                hyphenate=hyphenate,
            )
            built.append(
                PreparedSegment(
                    prepared=prepared_seg.prepared,
                    runs=prepared_seg.runs,
                    start_offset=seg.start_offset,
                )
            )
        segments = tuple(built)
        self._remember(p.id, _Entry(revision=p.revision, key=key, segments=segments))
        if len(_SEG_MEMO) >= _SEG_MEMO_MAX:
            _SEG_MEMO.clear()
        _SEG_MEMO[key] = (reg, tuple(r.style for r in p.runs), segments)
        return segments

    def evict(self, block_id: str) -> None:
        entry = self._map.pop(block_id, None)
        if entry is not None:
            # Identity contract: a dropped block re-prepares to a NEW tuple, so
            # the shared content slot must go with it (it may serve a live
            # sibling now - only a conservative lost hit).
            _SEG_MEMO.pop(entry.key, None)

    def clear(self) -> None:
        """Drop every entry - used when the whole document is replaced.

        block ids from i0, so a stale entry at the same id+revision would
        otherwise leak the previous document's prepared text into the new one.
        The shared content memo goes too (see _SEG_MEMO) for the same identity
        contract.
        """
        self._map.clear()
        _SEG_MEMO.clear()

    def retain_only(self, keep: set[str]) -> None:
        """Drop every entry whose id is NOT in ``keep``.

        layout to bound the cache to live blocks.
        """
        for block_id in [k for k in self._map if k not in keep]:
            entry = self._map.pop(block_id)
            _SEG_MEMO.pop(entry.key, None)

def _prepared_cache_scope() -> tuple[object, ...]:
    registry = active_font_registry()
    return (
        registry,
        registry.font_state,
        _last_locale,
        *(active_fallback_for(script) for script in ("cjk", "hangul", "arabic", "hebrew")),
    )


_textprep_layout_core.set_cache_scope_provider(_prepared_cache_scope)
