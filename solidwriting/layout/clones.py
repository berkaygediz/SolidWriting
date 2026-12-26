# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Single source of truth for font substitution (metric clones)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from solidwriting.layout.custom_registry import (
    active_font_registry,
    custom_font_for,
    custom_metrics,
    is_registrable_font_def,
)

if TYPE_CHECKING:
    from solidwriting.layout.custom_registry import CustomFontDef
    from solidwriting.model.document import CharStyle

__all__ = [
    "ARABIC_FONT_FAMILY",
    "CJK_FONT_FAMILY",
    "CLONE_FAMILIES",
    "CLONE_METRICS",
    "CLONE_LINE_GAP",
    "CLONE_OF",
    "FALLBACK_CLONE",
    "FONT_STYLES",
    "FONT_FILES",
    "HEBREW_FONT_FAMILY",
    "HANGUL_FONT_FAMILY",
    "MATH_FONT_FAMILY",
    "MARKER_FACE_ASCENT",
    "SUB_SUPER_SCALE",
    "TOOLBAR_FONTS",
    "ToolbarFont",
    "ToolbarFontsConfig",
    "clone_family_for",
    "approximate_clone_for",
    "first_family_token",
    "metrics_for",
    "line_gap_for",
    "marker_ascent_ratio",
    "toolbar_fonts",
]

CLONE_FAMILIES: tuple[str, ...] = (
    "Carlito",
    "Caladea",
    "Gelasio",
    "Arimo",
    "Tinos",
    "Cousine",
)
FALLBACK_CLONE = "Arimo"

#: Words in a family name that declare a monospace face. Resolving such a family
#: to the proportional fallback would change the design, not just the substitute.
_MONO_WORDS = frozenset({"mono", "monospace", "typewriter", "code", "console"})
_WORD_RE = re.compile(r"[a-z0-9]+")

CLONE_OF: dict[str, str] = {
    # metric clones of common Office/Windows fonts
    "calibri": "Carlito",
    "cambria": "Caladea",
    "georgia": "Gelasio",
    "arial": "Arimo",
    "helvetica": "Arimo",
    "helvetica neue": "Arimo",
    "times new roman": "Tinos",
    "times": "Tinos",
    "liberation serif": "Tinos",
    "liberationserif": "Tinos",
    "liberation sans": "Arimo",
    "liberationsans": "Arimo",
    "courier new": "Cousine",
    "courier": "Cousine",
    # reasonable substitutes for fonts we don't ship
    "verdana": "Arimo",
    "tahoma": "Arimo",
    "segoe ui": "Arimo",
    "trebuchet ms": "Arimo",
    "consolas": "Cousine",
    "monaco": "Cousine",
    "lucida console": "Cousine",
    # Monospace faces that are not metric clones: resolving them to the sans
    # fallback would set their text in a proportional face.
    "liberation mono": "Cousine",
    "liberationmono": "Cousine",
    "lucida sans typewriter": "Cousine",
    "andale mono": "Cousine",
    "menlo": "Cousine",
    "nimbus mono": "Cousine",
    "nimbus mono ps": "Cousine",
    "free mono": "Cousine",
    "freemono": "Cousine",
    "garamond": "Tinos",
    "book antiqua": "Caladea",
    "palatino": "Caladea",
    "palatino linotype": "Caladea",
    "serif": "Tinos",
    "sans-serif": "Arimo",
    "sans": "Arimo",
    "monospace": "Cousine",
    "mono": "Cousine",
    # identity (already a clone)
    "carlito": "Carlito",
    "caladea": "Caladea",
    "gelasio": "Gelasio",
    "arimo": "Arimo",
    "timesnewroman": "Tinos",
    "tinos": "Tinos",
    "cousine": "Cousine",
    # STIX Two Math - the bundled math font (single Regular face); identity so the
    # math layer's family resolves to itself. NOT in CLONE_FAMILIES. The
    # no-space spelling is the old token documents and settings may still carry.
    "stix two math": "STIX Two Math",
    "stixtwomath": "STIX Two Math",
    # Noto Sans SC - the bundled CJK fallback (single Regular face); identity.
    "noto sans sc": "Noto Sans SC",
    "notosanssc": "Noto Sans SC",
    # Noto Sans Arabic - the bundled Arabic fallback (single Regular face).
    "noto sans arabic": "Noto Sans Arabic",
    "notosansarabic": "Noto Sans Arabic",
    # Noto Sans Hebrew - the bundled Hebrew fallback (single Regular face).
    "noto sans hebrew": "Noto Sans Hebrew",
    "notosanshebrew": "Noto Sans Hebrew",
    # Noto Sans KR - the bundled Hangul fallback (single Regular face).
    "noto sans kr": "Noto Sans KR",
    "notosanskr": "Noto Sans KR",
}

# Named families mapped to a substitute that is not a declared metric clone.
# Generic CSS families intentionally do not identify a specific original face.
_APPROXIMATE_FAMILIES = frozenset(
    {
        "verdana", "tahoma", "segoe ui", "trebuchet ms", "consolas",
        "monaco", "lucida console", "garamond", "book antiqua", "palatino",
        "palatino linotype",
    }
)

# The names below must match the family names inside the bundled TTF files:
# Qt only resolves an exact family name, and a no-space token silently falls
# back to an unrelated installed face.
#: Family name of the bundled math font. Math glyphs render with this face.
MATH_FONT_FAMILY = "STIX Two Math"
#: Family name of the bundled CJK fallback font (default CjkConfig.fallbackFont).
CJK_FONT_FAMILY = "Noto Sans SC"
#: Family name of the bundled Arabic fallback font (default arabic fallback).
ARABIC_FONT_FAMILY = "Noto Sans Arabic"
#: Family name of the bundled Hebrew fallback font (default hebrew fallback).
HEBREW_FONT_FAMILY = "Noto Sans Hebrew"
#: Family name of the bundled Hangul fallback font (default Hangul fallback).
HANGUL_FONT_FAMILY = "Noto Sans KR"

# Per-clone vertical metrics as a fraction of font size (ascent, descent).
# Used by fontMetrics so line heights are computed the SAME way in the editor and
# both exporters - otherwise pagination drifts by a page. Values measured from
# the metrics host's fontBoundingBox at 16px.
CLONE_METRICS: dict[str, tuple[float, float]] = {
    "Carlito": (0.9375, 0.25),
    "Caladea": (0.9375, 0.25),
    "Gelasio": (0.9375, 0.3125),
    # Arimo = Liberation Sans (metric-identical): hhea ascent 1854 / descent 434
    # at upem 2048. The old canvas fontBoundingBox ratios (0.875, 0.1875) gave
    # floor(.875*13.33+.5)=12 + floor(.1875*13.33+.5)=2 = 14px per line while
    # OOXML lays the same 10pt body of a private schema sample at 11.25pt = 15px
    # (1.1172em -> 11.172pt, OOXML rounds up to the 1/8pt grid). The hhea ratios
    # restore (12, 3) = 15px and leave the Caladea/Carlito charter steps alone.
    "Arimo": (1854 / 2048, 434 / 2048),
    "Tinos": (0.875, 0.1875),
    # Cousine and Courier New share hhea ascent/descent at 2048 units per em.
    "Cousine": (1705 / 2048, 615 / 2048),
    # STIX Two Math (hhea ascent 762 / descent 238 at upem 1000).
    "STIX Two Math": (0.762, 0.238),
    # Noto Sans SC (hhea ascent 1160 / descent 288 at upem 1000).
    "Noto Sans SC": (1.16, 0.288),
    # Noto Sans Arabic v2.009 (hhea ascent 1374 / descent 738 at upem 1000).
    "Noto Sans Arabic": (1.374, 0.738),
    # Noto Sans Hebrew (hhea ascent 1068 / descent 292 at upem 1000).
    "Noto Sans Hebrew": (1.068, 0.292),
    # Noto Sans KR (hhea ascent 1160 / descent 288 at upem 1000).
    "Noto Sans KR": (1.16, 0.288),
}

# Per-clone extra leading as a fraction of em. Controlled 10pt OOXML PDFs put
# Arial (Arimo) lines at about 11.50pt and Courier New (Cousine) at 11.40pt.
# Keep each measured delta local to its clone. The measured mixed-family line
# adjustment is applied only to Arimo/Cousine pairs in the layout engine.
CLONE_LINE_GAP: dict[str, float] = {
    "Arimo": 0.025,
    "Cousine": 0.015,
}

#: Ascent (fraction of em) of the symbol faces OOXML numbers list markers with.
#: OOXML grows a numbered paragraph's FIRST line so the marker fits, and the
#: raise is the marker's ascent over the line's text ascent. These faces ship no
#: bundled clone, so their ascent is baked here from the installed TTF (hhea
#: ascent == usWinAscent for both). A family outside this table falls back to
#: its clone's ascent, which is what the surrounding text already contributes.
MARKER_FACE_ASCENT: dict[str, float] = {
    "symbol": 2059 / 2048,
    "wingdings": 1841 / 2048,
}

SUB_SUPER_SCALE = 0.65

FONT_STYLES: tuple[str, ...] = ("Regular", "Bold", "Italic", "BoldItalic")


def font_files() -> tuple[str, ...]:
    """Every bundled face filename."""
    return tuple(f"{fam}-{style}.ttf" for fam in CLONE_FAMILIES for style in FONT_STYLES)


FONT_FILES = font_files()


def _names_monospace(key: str) -> bool:
    """True when a font family name declares itself monospace.

    Only a name whose words include a monospace marker counts, so a face such as
    "Monotype Corsiva" is not treated as monospace just because the letters
    ``mono`` appear inside another word.
    """
    return any(token in _MONO_WORDS for token in _WORD_RE.findall(key))


def clone_family_for(family: str) -> tuple[str, bool]:
    """Resolve one font-stack family token to the render face.

    A custom family resolves to itself (no clone) and shadows a builtin of the
    same name; otherwise it maps to the bundled clone or the fallback face.
    """
    custom = custom_font_for(family)
    if custom is not None:
        return (custom.family, False)
    key = family.strip().lower().removeprefix('"').removesuffix('"')
    key = key.removeprefix("'").removesuffix("'")
    clone = CLONE_OF.get(key)
    if clone is not None:
        return (clone, False)
    # Any other family that names itself monospace gets the monospace clone; a
    # proportional substitute would be a different face, not just a different
    # design.
    if _names_monospace(key):
        return ("Cousine", True)
    return (FALLBACK_CLONE, True)


def approximate_clone_for(family: str) -> str | None:
    """Return the approximate bundled substitute, unless a custom face overrides it."""
    if custom_font_for(family) is not None:
        return None
    key = family.strip().lower().removeprefix('"').removesuffix('"')
    key = key.removeprefix("'").removesuffix("'")
    return CLONE_OF[key] if key in _APPROXIMATE_FAMILIES else None


def metrics_for(name: str) -> tuple[float, float]:
    """Vertical metrics (fractions of em) for a resolved face name.

    Custom faces supply their own metrics, bundled clones use the baked table,
    and anything else falls back to the default. Consumed by
    :mod:`solidwriting.layout.metrics` so editor and exporters agree on line
    height.
    """
    custom = custom_metrics(name)
    if custom is not None:
        return custom
    baked = CLONE_METRICS.get(name)
    if baked is not None:
        return baked
    return (0.9, 0.25)


def line_gap_for(name: str) -> float:
    """Extra leading (fractions of em) added on top of ascent+descent.

    Arial and Courier New clone values are measured from controlled 10pt OOXML
    baselines. Other bundled faces and custom families have no added leading.
    """
    return CLONE_LINE_GAP.get(name, 0.0)


def marker_ascent_ratio(family: str) -> float | None:
    """Ascent (fraction of em) of a list-marker symbol face, or ``None``.

    ``None`` means the family carries no baked symbol ascent; its clone's
    ascent already describes what the face contributes.
    """
    key = family.strip().lower().removeprefix('"').removesuffix('"')
    key = key.removeprefix("'").removesuffix("'")
    return MARKER_FACE_ASCENT.get(key)


def first_family_token(stack: str) -> str:
    """First token of a font-family stack ("Calibri, serif" → "Calibri")."""
    parts = stack.split(",")
    return parts[0].strip() if parts else ""


@dataclass(frozen=True, slots=True)
class ToolbarFont:

    # Original family (stored in the model), e.g. "Calibri, sans-serif".
    value: str
    # Label shows the clone we actually render, e.g. "Calibri (Carlito)".
    label: str


TOOLBAR_FONTS: tuple[ToolbarFont, ...] = (
    ToolbarFont("Calibri, sans-serif", "Calibri (Carlito)"),
    ToolbarFont("Cambria, serif", "Cambria (Caladea)"),
    ToolbarFont("Georgia, serif", "Georgia (Gelasio)"),
    ToolbarFont("Arial, sans-serif", "Arial (Arimo)"),
    ToolbarFont("Times New Roman, serif", "Times New Roman"),
    ToolbarFont("Verdana, sans-serif", "Verdana (Arimo)"),
    ToolbarFont("Consolas, monospace", "Consolas (Cousine)"),
    ToolbarFont("Courier New, monospace", "Courier New (Cousine)"),
)


@dataclass(frozen=True, slots=True)
class ToolbarFontsConfig:

    # Families to hide from the built-in list (matched on the original family).
    disable_builtin: tuple[str, ...] | None = None
    # This instance's custom fonts (appended when registrable).
    fonts: tuple[CustomFontDef, ...] | None = None


def toolbar_fonts(cfg: ToolbarFontsConfig | None = None) -> tuple[ToolbarFont, ...]:
    """The font-dropdown list for one editor instance.

    Built-ins minus any hidden by ``disable_builtin`` (matched on the original
    family name), plus the instance's custom fonts. Only custom families that
    actually register are advertised (valid sizing, a regular face, no WOFF2) -
    otherwise the dropdown lists a font ``clone_family_for`` can never resolve,
    and picking it silently falls back to the default clone. Computed PER CALL
    from that instance's config, so the toolbar is per-instance even though the
    underlying custom-font registry is global.
    """
    disabled: set[str] = set()
    custom_defs: tuple[CustomFontDef, ...] = ()
    if cfg is not None:
        if cfg.disable_builtin:
            disabled = {first_family_token(s).strip().lower() for s in cfg.disable_builtin}
        if cfg.fonts:
            custom_defs = cfg.fonts
    out = [f for f in TOOLBAR_FONTS if first_family_token(f.value).strip().lower() not in disabled]
    for defn in custom_defs:
        if is_registrable_font_def(defn):
            label = defn.label if defn.label is not None else defn.family
            out.append(ToolbarFont(defn.family, label))
    return tuple(out)


def char_style_to_font(
    style: CharStyle, cache: dict[int, tuple[object, str]] | None = None
) -> str:
    """CharStyle → canvas font shorthand.

    Memoized per style object identity - callers pass a ``cache`` or let it
    default to the active font registry's memo (drop-on-family-change lives
    with the registry; the entry keeps a strong ref on the style, and model
    CharStyles are immutable - edits mint new objects). Sub/superscript runs
    are measured at font_size_px * SUB_SUPER_SCALE. Render & measure with the
    bundled metric clone (e.g. Calibri → Carlito):
    ``"<italic><weight> <size>px <clone>"``.
    """
    reg = active_font_registry() if cache is None else None
    if cache is None:
        assert reg is not None
        cache = reg.char_font_cache
    key = id(style)
    hit = cache.get(key)
    if hit is not None and hit[0] is style:
        return hit[1]
    val_key = (
        style.font_family,
        style.font_size_px,
        bool(style.bold),
        bool(style.italic),
        style.vertical_align,
    )
    if reg is not None:
        vhit = reg.char_font_value_cache.get(val_key)
        if vhit is not None:
            cache[key] = (style, vhit)
            return vhit
    italic = "italic " if style.italic else ""
    weight = "700" if style.bold else "400"
    size = (
        math.floor(style.font_size_px * SUB_SUPER_SCALE + 0.5)
        if style.vertical_align
        else style.font_size_px
    )
    family = clone_family_for(first_family_token(style.font_family))[0]
    font = f"{italic}{weight} {size}px {family}"
    cache[key] = (style, font)
    if reg is not None:
        if len(reg.char_font_value_cache) >= 4096:
            reg.char_font_value_cache.clear()
        reg.char_font_value_cache[val_key] = font
    return font
