# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write theme fonts, colours and effects."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.docx.xml import XmlNode, attr, children, el, num_attr, parse_xml, root_el

__all__ = [
    "EMPTY_THEME",
    "Theme",
    "apply_tint_shade",
    "outline_width_emu",
    "parse_theme_xml",
    "theme_color",
    "theme_font",
]


@dataclass(frozen=True, slots=True)
class Theme:

    # a:majorFont a:latin typeface - headings ("majorHAnsi" etc.).
    major_latin: str | None = None
    # a:minorFont a:latin typeface - body text ("minorHAnsi" etc.).
    minor_latin: str | None = None
    # a:majorFont a:ea typeface - East-Asian headings ("majorEastAsia").
    major_east_asia: str | None = None
    # a:minorFont a:ea typeface - East-Asian body ("minorEastAsia").
    minor_east_asia: str | None = None
    # a:majorFont a:cs typeface - complex-script headings ("majorBidi").
    major_complex_script: str | None = None
    # a:minorFont a:cs typeface - complex-script body ("minorBidi").
    minor_complex_script: str | None = None
    # Scheme color slot → hex (no '#'), e.g. "accent1" → "4472C4".
    colors: dict[str, str] = field(default_factory=dict)
    # Outline widths in EMUs, indexed by the one-based DrawingML style reference.
    line_widths_emu: tuple[float | None, ...] = ()


EMPTY_THEME = Theme()

# w:themeColor names → clrScheme element names. text/background map onto dk/lt
# (the standard clrMap; we assume Word's default mapping).
_THEME_COLOR_ALIASES = {
    "dark1": "dk1",
    "light1": "lt1",
    "dark2": "dk2",
    "light2": "lt2",
    "text1": "dk1",
    "background1": "lt1",
    "text2": "dk2",
    "background2": "lt2",
    "hyperlink": "hlink",
    "followedHyperlink": "folHlink",
}


def theme_color(theme: Theme, name: str) -> str | None:
    return theme.colors.get(_THEME_COLOR_ALIASES.get(name, name))


def outline_width_emu(line: XmlNode | None) -> float | None:
    """Return a DrawingML outline width within the range of ST_LineWidth."""
    width = num_attr(line, "w")
    return width if width is not None and 0 <= width <= 20116800 else None


def theme_font(theme: Theme, slot: str) -> str | None:
    """
    Slots: major/minor × {HAnsi|Ascii → latin, EastAsia → a:ea, Bidi → a:cs}.
    """
    major = slot.startswith("major")
    if not major and not slot.startswith("minor"):
        return None
    if slot.endswith("EastAsia"):
        return theme.major_east_asia if major else theme.minor_east_asia
    if slot.endswith("Bidi"):
        return theme.major_complex_script if major else theme.minor_complex_script
    return theme.major_latin if major else theme.minor_latin


_HEX6 = re.compile(r"[0-9a-fA-F]{6}")
_HEX12 = re.compile(r"[0-9a-fA-F]{1,2}")


def _parse_hex(hex_str: str) -> tuple[int, int, int] | None:
    if _HEX6.fullmatch(hex_str) is None:
        return None
    return (int(hex_str[0:2], 16), int(hex_str[2:4], 16), int(hex_str[4:6], 16))


def _parse_byte_fraction(v: str | None) -> float | None:
    """
    A hex byte ("00".."FF") as a 0..1 fraction, or None if absent/invalid.
    """
    if not v or _HEX12.fullmatch(v) is None:
        return None
    return int(v, 16) / 255


def _to_hex_byte(c: int) -> str:
    return f"{max(0, min(255, c)):02x}"


def apply_tint_shade(hex_str: str, tint: str | None = None, shade: str | None = None) -> str:
    rgb = _parse_hex(hex_str)
    if rgb is None:
        return hex_str
    r, g, b = rgb
    tint_f = _parse_byte_fraction(tint)
    shade_f = _parse_byte_fraction(shade)
    if tint_f is not None:
        r, g, b = (_round_half_up(c * tint_f + 255 * (1 - tint_f)) for c in rgb)
    elif shade_f is not None:
        r, g, b = (_round_half_up(c * shade_f) for c in rgb)
    return _to_hex_byte(r) + _to_hex_byte(g) + _to_hex_byte(b)


def parse_theme_xml(xml_text: str) -> Theme:
    theme = Theme()
    root = root_el(parse_xml(xml_text, "theme"), "a:theme")
    elements = el(root, "a:themeElements") if root is not None else None
    if elements is None:
        return theme

    font_scheme = el(elements, "a:fontScheme")
    if font_scheme is not None:
        major = el(font_scheme, "a:majorFont")
        minor = el(font_scheme, "a:minorFont")

        def assign(font: XmlNode | None, latin: str, ea: str, cs: str) -> None:
            if font is None:
                return
            for tag, key in (("a:latin", latin), ("a:ea", ea), ("a:cs", cs)):
                face = _typeface(el(font, tag))
                if face:
                    object.__setattr__(theme, key, face)

        assign(major, "major_latin", "major_east_asia", "major_complex_script")
        assign(minor, "minor_latin", "minor_east_asia", "minor_complex_script")

    clr_scheme = el(elements, "a:clrScheme")
    if clr_scheme is not None:
        for slot in children(clr_scheme):
            tag = slot.tagName
            name = tag[2:] if tag.startswith("a:") else tag
            srgb = el(slot, "a:srgbClr")
            sys_clr = el(slot, "a:sysClr")
            hex_val = attr(srgb, "val") if srgb is not None else None
            if hex_val is None and sys_clr is not None:
                hex_val = attr(sys_clr, "lastClr")
            if hex_val:
                theme.colors[name] = hex_val
    fmt_scheme = el(elements, "a:fmtScheme")
    line_styles = el(fmt_scheme, "a:lnStyleLst") if fmt_scheme is not None else None
    if line_styles is not None:
        object.__setattr__(
            theme,
            "line_widths_emu",
            tuple(
                outline_width_emu(line) for line in children(line_styles) if line.tagName == "a:ln"
            ),
        )
    return theme


def _typeface(face: XmlNode | None) -> str | None:
    if face is None:
        return None
    t = attr(face, "typeface")
    return t or None
