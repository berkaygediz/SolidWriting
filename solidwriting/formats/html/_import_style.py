# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""CSS and inline style parsing helpers for the semantic HTML reader."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from solidwriting.model.document import CharStyle, Run


@dataclass(frozen=True, slots=True)
class _InlineStyle:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikethrough: bool = False
    link: str | None = None
    font_family: str | None = None
    color: str | None = None
    background_color: str | None = None
    font_size_px: float | None = None


_NAMED_COLORS = {
    "black": "#000000",
    "white": "#ffffff",
    "red": "#ff0000",
    "green": "#008000",
    "lime": "#00ff00",
    "blue": "#0000ff",
    "yellow": "#ffff00",
    "orange": "#ffa500",
    "purple": "#800080",
    "gray": "#808080",
    "grey": "#808080",
    "silver": "#c0c0c0",
    "maroon": "#800000",
    "navy": "#000080",
    "teal": "#008080",
    "aqua": "#00ffff",
    "cyan": "#00ffff",
    "fuchsia": "#ff00ff",
    "magenta": "#ff00ff",
    "olive": "#808000",
}


def _normalize_color(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip().strip("\"'").lower()
    if not raw:
        return None
    if raw in _NAMED_COLORS:
        return _NAMED_COLORS[raw]
    match = re.fullmatch(r"#([0-9a-f]{6})", raw)
    if match:
        return f"#{match.group(1)}"
    short = re.fullmatch(r"#([0-9a-f]{3})", raw)
    if short:
        digits = short.group(1)
        return "#" + "".join(ch * 2 for ch in digits)
    rgb = re.fullmatch(
        r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", raw
    )
    if rgb:
        values = [max(0, min(255, int(part))) for part in rgb.groups()]
        return "#" + "".join(f"{part:02x}" for part in values)
    return None


def _parse_css(style_text: str | None) -> _InlineStyle:
    if not style_text:
        return _InlineStyle()
    bold = italic = underline = strikethrough = False
    link = None
    font_family = color = background_color = None
    font_size_px: float | None = None
    for declaration in style_text.split(";"):
        if ":" not in declaration:
            continue
        prop, _, raw_value = declaration.partition(":")
        prop = prop.strip().lower()
        value = raw_value.strip()
        lowered = value.lower()
        if prop == "color":
            color = _normalize_color(value)
        elif prop in ("background", "background-color"):
            background_color = _normalize_color(value)
        elif prop == "font-weight":
            if lowered in ("bold", "bolder") or (
                lowered.isdigit() and int(lowered) >= 600
            ):
                bold = True
        elif prop == "font-style":
            if lowered in ("italic", "oblique"):
                italic = True
        elif prop in ("text-decoration", "text-decoration-line"):
            if "underline" in lowered:
                underline = True
            if "line-through" in lowered:
                strikethrough = True
        elif prop == "font-family":
            font_family = value.split(",")[0].strip().strip("\"'") or None
        elif prop == "font-size":
            match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(px|pt|em|rem)?", lowered)
            if match:
                amount = float(match.group(1))
                unit = match.group(2) or "px"
                if unit == "pt":
                    amount = amount * 96.0 / 72.0
                elif unit in ("em", "rem"):
                    amount = amount * 16.0
                if amount > 0:
                    font_size_px = amount
    return _InlineStyle(
        bold=bold,
        italic=italic,
        underline=underline,
        strikethrough=strikethrough,
        link=link,
        font_family=font_family,
        color=color,
        background_color=background_color,
        font_size_px=font_size_px,
    )


def _merge_style(base: _InlineStyle, over: _InlineStyle) -> _InlineStyle:
    return _InlineStyle(
        bold=base.bold or over.bold,
        italic=base.italic or over.italic,
        underline=base.underline or over.underline,
        strikethrough=base.strikethrough or over.strikethrough,
        link=over.link if over.link is not None else base.link,
        font_family=over.font_family if over.font_family is not None else base.font_family,
        color=over.color if over.color is not None else base.color,
        background_color=(
            over.background_color
            if over.background_color is not None
            else base.background_color
        ),
        font_size_px=(
            over.font_size_px if over.font_size_px is not None else base.font_size_px
        ),
    )


def _style_from_attrs(attrs: list[tuple[str, str | None]]) -> _InlineStyle:
    values = {name.lower(): value for name, value in attrs}
    style = _parse_css(values.get("style"))
    color = _normalize_color(values.get("color"))
    if color is not None:
        style = replace(style, color=color)
    face = values.get("face")
    if face:
        style = replace(style, font_family=face.split(",")[0].strip())
    background = _normalize_color(values.get("bgcolor"))
    if background is not None:
        style = replace(style, background_color=background)
    return style


_Segment = tuple[str, _InlineStyle]


@dataclass(slots=True)
class _TableCellMeta:
    align: str | None = None
    shading: str | None = None
    col_span: int | None = None
    row_span: int | None = None


@dataclass(slots=True)
class _TextBlock:
    tag: str
    segments: list[_Segment] = field(default_factory=list)
    list_kind: str | None = None
    list_level: int = 0
    align: str | None = None
    base_style: _InlineStyle = field(default_factory=_InlineStyle)


@dataclass(slots=True)
class _TableData:
    rows: list[list[list[list[_Segment]]]] = field(default_factory=list)
    meta: list[list[_TableCellMeta]] = field(default_factory=list)


@dataclass(slots=True)
class _ImageRecord:
    src: str
    alt: str = ""
    width: float = 100.0
    height: float = 100.0


def _normalize_segments(segments: list[_Segment]) -> list[_Segment]:
    normalized: list[_Segment] = []
    pending_space = False
    for text, style in segments:
        for ch in text:
            if ch.isspace():
                pending_space = True
                continue
            if pending_space:
                if normalized:
                    prev_text, prev_style = normalized[-1]
                    normalized[-1] = (prev_text + " ", prev_style)
                pending_space = False
            if normalized and normalized[-1][1] == style:
                normalized[-1] = (normalized[-1][0] + ch, style)
            else:
                normalized.append((ch, style))
    return normalized


def _apply_char_patch(base: CharStyle, patch: _InlineStyle) -> CharStyle:
    return replace(
        base,
        bold=base.bold or patch.bold,
        italic=base.italic or patch.italic,
        underline=base.underline or patch.underline,
        strikethrough=base.strikethrough or patch.strikethrough,
        color=patch.color or base.color,
        highlight_color=patch.background_color or base.highlight_color,
        font_family=patch.font_family or base.font_family,
        font_size_px=patch.font_size_px or base.font_size_px,
    )


def _segments_to_runs(
    segments: list[_Segment], base_style: CharStyle, *, force_bold: bool = False
) -> tuple[Run, ...]:
    runs: list[Run] = []
    for text, state in _normalize_segments(segments):
        if not text:
            continue
        style = replace(
            base_style,
            bold=True if force_bold else state.bold,
            italic=state.italic,
            underline=state.underline,
            strikethrough=state.strikethrough,
            link=state.link,
            font_family=state.font_family or base_style.font_family,
            color=state.color or base_style.color,
            highlight_color=state.background_color or base_style.highlight_color,
            font_size_px=state.font_size_px or base_style.font_size_px,
        )
        if runs and runs[-1].style == style:
            runs[-1] = Run(text=runs[-1].text + text, style=style)
        else:
            runs.append(Run(text=text, style=style))
    if not runs:
        runs.append(Run(text="", style=base_style))
    return tuple(runs)


def _parse_number(value: str | None, fallback: float) -> float:
    if not value:
        return fallback
    match = re.search(r"-?\d+(?:\.\d+)?", value)
    if not match:
        return fallback
    try:
        number = float(match.group(0))
    except ValueError:
        return fallback
    return number if number > 0 else fallback


def _parse_align(attrs: list[tuple[str, str | None]]) -> str | None:
    values = {name.lower(): value for name, value in attrs}
    align = values.get("align")
    if align and align.lower() in ("left", "center", "right", "justify"):
        return align.lower()
    style = values.get("style") or ""
    match = re.search(r"text-align\s*:\s*(left|center|right|justify)", style, re.I)
    if match:
        return match.group(1).lower()
    classes = (values.get("class") or "").lower().split()
    for token in classes:
        if token in ("center", "text-center", "align-center"):
            return "center"
        if token in ("right", "text-right", "align-right"):
            return "right"
        if token in ("justify", "text-justify", "align-justify"):
            return "justify"
        if token in ("left", "text-left", "align-left"):
            return "left"
    return None


def _sanitize_html_text(text: str) -> str:
    return re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1\s*>", "", text)
