# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python OOXML DrawingML shape fill (gradient/pattern) and shadow parsers.

Produces geometry-ready paint plans shared by both the PDF exporter and the Qt
canvas renderer so screen and PDF output stay pixel-aligned.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from unified_libs.ooxml.units import emu_to_px
from unified_libs.xml.fastparse import parse_with_expat
from unified_libs.xml.model import XmlNode
from unified_libs.xml.nodes import attr, children, el, is_element_node

__all__ = [
    "GradientStop",
    "ParsedGradientFill",
    "ParsedOuterShadow",
    "ParsedPatternFill",
    "gradient_endpoints",
    "parse_shape_effect_xml",
    "parse_shape_fill_xml",
    "pattern_lines",
]

# Default OOXML Office theme scheme palette (fallback when fill_extra_xml carries
# a schemeClr without an attached theme lookup).
_DEFAULT_SCHEME_COLORS: dict[str, str] = {
    "dk1": "000000",
    "lt1": "ffffff",
    "dk2": "44546a",
    "lt2": "e7e6e6",
    "tx1": "000000",
    "bg1": "ffffff",
    "tx2": "44546a",
    "bg2": "e7e6e6",
    "accent1": "4472c4",
    "accent2": "ed7d31",
    "accent3": "a5a5a5",
    "accent4": "ffc000",
    "accent5": "5b9bd5",
    "accent6": "70ad47",
    "hlink": "0563c1",
    "folHlink": "954f72",
    "phClr": "4472c4",
}

_PRESET_COLORS: dict[str, str] = {
    "black": "000000",
    "white": "ffffff",
    "red": "ff0000",
    "green": "008000",
    "blue": "0000ff",
    "yellow": "ffff00",
    "gray": "808080",
    "grey": "808080",
    "silver": "c0c0c0",
    "navy": "000080",
    "orange": "ffa500",
}


@dataclass(frozen=True, slots=True)
class GradientStop:
    """One color stop in a gradient fill."""

    offset: float  # 0.0 .. 1.0
    color: str  # "#rrggbb"
    alpha: float = 1.0  # 0.0 .. 1.0


@dataclass(frozen=True, slots=True)
class ParsedGradientFill:
    """Linear or radial gradient decoded from ``<a:gradFill>``."""

    kind: Literal["linear", "radial"]
    angle_deg: float  # clockwise from +X in y-down space (OOXML a:lin/@ang / 60000)
    stops: tuple[GradientStop, ...]


@dataclass(frozen=True, slots=True)
class ParsedPatternFill:
    """Pattern fill decoded from ``<a:pattFill>``."""

    preset: str
    fg_color: str
    bg_color: str


@dataclass(frozen=True, slots=True)
class ParsedOuterShadow:
    """Outer drop shadow decoded from ``<a:outerShdw>``."""

    dx_px: float
    dy_px: float
    blur_px: float
    color: str  # "#rrggbb"
    alpha: float  # 0.0 .. 1.0


def _parse_root(xml_text: str) -> XmlNode | None:
    if not xml_text or "<" not in xml_text:
        return None
    try:
        nodes = parse_with_expat(xml_text)
    except Exception:  # noqa: BLE001
        return None
    if not nodes:
        return None
    for node in nodes:
        if is_element_node(node):
            return node
    return None


def _local(tag: str) -> str:
    return tag.rsplit(":", 1)[-1] if ":" in tag else tag


def _apply_dml_transforms(
    hex6: str,
    *,
    tint: int | None = None,
    shade: int | None = None,
    lum_mod: int | None = None,
    lum_off: int | None = None,
) -> str:
    if tint is None and shade is None and lum_mod is None and lum_off is None:
        return hex6
    r = int(hex6[0:2], 16) / 255.0
    g = int(hex6[2:4], 16) / 255.0
    b = int(hex6[4:6], 16) / 255.0
    if tint is not None:
        tf = min(1.0, max(0.0, tint / 100000.0))
        r = r * tf + (1.0 - tf)
        g = g * tf + (1.0 - tf)
        b = b * tf + (1.0 - tf)
    elif shade is not None:
        sf = min(1.0, max(0.0, shade / 100000.0))
        r *= sf
        g *= sf
        b *= sf
    if lum_mod is not None or lum_off is not None:
        mod = (lum_mod / 100000.0) if lum_mod is not None else 1.0
        off = (lum_off / 100000.0) if lum_off is not None else 0.0
        r = min(1.0, max(0.0, r * mod + off))
        g = min(1.0, max(0.0, g * mod + off))
        b = min(1.0, max(0.0, b * mod + off))
    return f"{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def _extract_color_node(parent: XmlNode) -> tuple[str, float] | None:
    """Extract ``("#rrggbb", alpha)`` from a DrawingML color container element."""
    for child in children(parent):
        lname = _local(child.tagName)
        hex6: str | None = None
        if lname == "srgbClr":
            val = (attr(child, "val") or "").strip().lstrip("#")
            if len(val) == 6:
                hex6 = val.lower()
        elif lname == "schemeClr":
            key = (attr(child, "val") or "").strip()
            hex6 = _DEFAULT_SCHEME_COLORS.get(key)
        elif lname == "prstClr":
            key = (attr(child, "val") or "").strip().lower()
            hex6 = _PRESET_COLORS.get(key)
        elif lname == "sysClr":
            val = (attr(child, "lastClr") or "").strip().lstrip("#")
            if len(val) == 6:
                hex6 = val.lower()
        if hex6 is None:
            continue
        alpha = 1.0
        tint: int | None = None
        shade: int | None = None
        lum_mod: int | None = None
        lum_off: int | None = None
        for mod in children(child):
            ml = _local(mod.tagName)
            mval = attr(mod, "val")
            if mval is None:
                continue
            try:
                iv = int(mval)
            except ValueError:
                continue
            if ml == "alpha":
                alpha = min(1.0, max(0.0, iv / 100000.0))
            elif ml == "tint":
                tint = iv
            elif ml == "shade":
                shade = iv
            elif ml == "lumMod":
                lum_mod = iv
            elif ml == "lumOff":
                lum_off = iv
        hex6 = _apply_dml_transforms(
            hex6, tint=tint, shade=shade, lum_mod=lum_mod, lum_off=lum_off
        )
        return f"#{hex6}", alpha
    return None


def _color_with_alpha(hex_color: str, alpha: float) -> str:
    """Format ``#rrggbb`` or ``rgba(r,g,b,a)`` when ``alpha < 1``."""
    if alpha >= 0.999:
        return hex_color
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return hex_color
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.4f})"


def parse_shape_fill_xml(
    fill_extra_xml: str | None,
) -> ParsedGradientFill | ParsedPatternFill | None:
    """Decode ``ShapeBlock.fill_extra_xml`` (``<a:gradFill>`` or ``<a:pattFill>``)."""
    if not fill_extra_xml:
        return None
    root = _parse_root(fill_extra_xml)
    if root is None:
        return None
    lname = _local(root.tagName)
    if lname == "gradFill":
        gs_lst = el(root, "a:gsLst") or next(
            (c for c in children(root) if _local(c.tagName) == "gsLst"), None
        )
        if gs_lst is None:
            return None
        stops: list[GradientStop] = []
        for gs in children(gs_lst):
            if _local(gs.tagName) != "gs":
                continue
            pos_raw = attr(gs, "pos")
            try:
                pos = min(1.0, max(0.0, int(pos_raw or "0") / 100000.0))
            except ValueError:
                pos = 0.0
            col = _extract_color_node(gs)
            if col is not None:
                stops.append(GradientStop(offset=pos, color=col[0], alpha=col[1]))
        if not stops:
            return None
        stops.sort(key=lambda s: s.offset)
        path_el = el(root, "a:path") or next(
            (c for c in children(root) if _local(c.tagName) == "path"), None
        )
        if path_el is not None:
            return ParsedGradientFill(kind="radial", angle_deg=0.0, stops=tuple(stops))
        lin_el = el(root, "a:lin") or next(
            (c for c in children(root) if _local(c.tagName) == "lin"), None
        )
        angle_deg = 0.0
        if lin_el is not None:
            ang_raw = attr(lin_el, "ang")
            if ang_raw is not None:
                try:
                    angle_deg = (int(ang_raw) / 60000.0) % 360.0
                except ValueError:
                    angle_deg = 0.0
        return ParsedGradientFill(kind="linear", angle_deg=angle_deg, stops=tuple(stops))

    if lname == "pattFill":
        prst = (attr(root, "prst") or "pct25").strip()
        fg_el = el(root, "a:fgClr") or next(
            (c for c in children(root) if _local(c.tagName) == "fgClr"), None
        )
        bg_el = el(root, "a:bgClr") or next(
            (c for c in children(root) if _local(c.tagName) == "bgClr"), None
        )
        fg = _extract_color_node(fg_el) if fg_el is not None else None
        bg = _extract_color_node(bg_el) if bg_el is not None else None
        fg_hex = _color_with_alpha(fg[0], fg[1]) if fg else "#000000"
        bg_hex = _color_with_alpha(bg[0], bg[1]) if bg else "#ffffff"
        return ParsedPatternFill(preset=prst, fg_color=fg_hex, bg_color=bg_hex)

    return None


def parse_shape_effect_xml(effect_extra_xml: str | None) -> ParsedOuterShadow | None:
    """Decode ``ShapeBlock.effect_extra_xml`` (``<a:effectLst>/<a:outerShdw>``)."""
    if not effect_extra_xml:
        return None
    root = _parse_root(effect_extra_xml)
    if root is None:
        return None
    shdw: XmlNode | None = None
    if _local(root.tagName) == "outerShdw":
        shdw = root
    else:
        for child in children(root):
            if _local(child.tagName) == "outerShdw":
                shdw = child
                break
    if shdw is None:
        return None
    try:
        dist_emu = int(attr(shdw, "dist") or "0")
    except ValueError:
        dist_emu = 0
    try:
        blur_emu = int(attr(shdw, "blurRad") or "0")
    except ValueError:
        blur_emu = 0
    try:
        dir_deg = (int(attr(shdw, "dir") or "0") / 60000.0) % 360.0
    except ValueError:
        dir_deg = 0.0
    dist_px = max(0.0, emu_to_px(dist_emu))
    blur_px = max(0.0, emu_to_px(blur_emu))
    rad = math.radians(dir_deg)
    dx_px = dist_px * math.cos(rad)
    dy_px = dist_px * math.sin(rad)
    col = _extract_color_node(shdw)
    color_hex = col[0] if col is not None else "#000000"
    alpha = col[1] if col is not None else 0.35
    if alpha <= 0.0:
        return None
    return ParsedOuterShadow(
        dx_px=dx_px,
        dy_px=dy_px,
        blur_px=blur_px,
        color=color_hex,
        alpha=min(1.0, alpha),
    )


def gradient_endpoints(
    angle_deg: float, x: float, y: float, w: float, h: float
) -> tuple[float, float, float, float]:
    """Compute ``(x0, y0, x1, y1)`` across box ``(x, y, w, h)`` for OOXML angle."""
    cx = x + w * 0.5
    cy = y + h * 0.5
    rad = math.radians(angle_deg)
    dx = math.cos(rad)
    dy = math.sin(rad)
    half_len = 0.5 * (abs(w * dx) + abs(h * dy))
    return (
        cx - dx * half_len,
        cy - dy * half_len,
        cx + dx * half_len,
        cy + dy * half_len,
    )


def pattern_lines(
    preset: str, x: float, y: float, w: float, h: float
) -> tuple[tuple[float, float, float, float], ...]:
    """Return clipped line segments ``(x1, y1, x2, y2)`` approximating ``preset``."""
    step = 6.0
    p = preset.lower()
    lines: list[tuple[float, float, float, float]] = []
    if "horz" in p or "cross" in p and "diag" not in p:
        yy = y + step * 0.5
        while yy < y + h:
            lines.append((x, yy, x + w, yy))
            yy += step
    if "vert" in p or ("cross" in p and "diag" not in p):
        xx = x + step * 0.5
        while xx < x + w:
            lines.append((xx, y, xx, y + h))
            xx += step
    if "dndiag" in p or "diagcross" in p or "pct" in p or not lines:
        d = -h
        while d < w + h:
            lines.append((x + d, y, x + d + h, y + h))
            d += step
    if "updiag" in p or "diagcross" in p:
        d = -h
        while d < w + h:
            lines.append((x + d, y + h, x + d + h, y))
            d += step
    return tuple(lines)
