# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python semantic HTML reader and writer library."""

from __future__ import annotations

import base64
import html
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from html.parser import HTMLParser

from solidwriting.formats.builder import (
    DocumentBuilder,
    ImageOptions,
    ListItem,
    ListOptions,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    ImageBlock,
    Paragraph,
    Run,
    TableBlock,
)

__all__ = ["export_html", "export_html_assets", "run_html_import"]

WarnCallback = Callable[[str, str | None], None]


def _warn(warn: WarnCallback | None, code: str, detail: str | None = None) -> None:
    if warn is not None:
        warn(code, detail)


def _emit_document_warnings(
    doc: Document,
    warn: WarnCallback | None,
    images: Mapping[str, bytes] | None = None,
) -> None:
    if doc.footnotes:
        _warn(warn, "html-notes-dropped", "footnotes")
    if doc.endnotes:
        _warn(warn, "html-notes-dropped", "endnotes")
    if doc.comments:
        _warn(warn, "html-comments-dropped")
    if doc.revisions:
        _warn(warn, "html-revisions-dropped")
    section = doc.section
    if any(
        band is not None
        for band in (
            section.header,
            section.footer,
            section.header_first,
            section.footer_first,
            section.header_even,
            section.footer_even,
        )
    ):
        _warn(warn, "html-headers-footers-dropped")
    for block in doc.blocks:
        if isinstance(block, ImageBlock):
            if _resolve_image(block.src, images) is None and block.src.startswith(
                ("sw-media:", "sw-image:")
            ):
                _warn(warn, "html-image-unresolved")
            if block.crop is not None or block.rotation:
                _warn(warn, "html-image-transform-dropped")
            continue
        if isinstance(block, TableBlock):
            continue
        if isinstance(block, Paragraph):
            for run in block.runs:
                if run.style.equation is not None:
                    _warn(warn, "html-equation-dropped")
                image = run.style.inline_image
                if image is not None:
                    if _resolve_image(image.src, images) is None and image.src.startswith(
                        ("sw-media:", "sw-image:")
                    ):
                        _warn(warn, "html-image-unresolved")
                    if image.crop is not None or image.rotation:
                        _warn(warn, "html-image-transform-dropped")
                if run.style.vertical_align:
                    _warn(warn, "html-vertical-align-dropped")
                if run.style.link and _is_safe_link(run.style.link) is None:
                    _warn(warn, "html-link-dropped", "unsafe link scheme")
            continue
        _warn(warn, "html-block-dropped", getattr(block, "kind", type(block).__name__))


def _is_safe_link(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return None
    colon = raw.find(":")
    if colon == -1:
        return raw
    slash = raw.find("/")
    hash_pos = raw.find("#")
    if (slash != -1 and slash < colon) or (hash_pos != -1 and hash_pos < colon):
        return raw
    scheme = raw[:colon].strip().lower()
    return raw if scheme in ("http", "https", "mailto") else None


def _is_safe_image_src(src: str | None) -> bool:
    if not src:
        return False
    raw = src.strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return False
    lowered = raw.lower()
    if lowered.startswith("data:"):
        return lowered.startswith("data:image/")
    colon = raw.find(":")
    if colon == -1:
        return True
    slash = raw.find("/")
    if slash != -1 and slash < colon:
        return True
    return raw[:colon].strip().lower() in ("http", "https")


def _guess_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    text = data[:512].lstrip()
    if text.startswith(b"<svg") or (text.startswith(b"<?xml") and b"<svg" in data[:1024]):
        return "image/svg+xml"
    return "application/octet-stream"


def _resolve_image(
    src: str, images: Mapping[str, bytes] | None
) -> tuple[str, bytes] | None:
    if images is not None and src in images:
        data = images[src]
        return _guess_mime(data), data
    if src.startswith("data:"):
        header, sep, payload = src.partition(",")
        if sep and ";base64" in header:
            try:
                data = base64.b64decode(payload)
            except (ValueError, TypeError):
                return None
            mime = header[5:].split(";", 1)[0] or _guess_mime(data)
            return mime, data
    return None


_MIME_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/bmp": "bmp",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}


def _render_image_src(
    src: str,
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
) -> str | None:
    resolved = _resolve_image(src, images)
    if resolved is None:
        if _is_safe_image_src(src):
            return src
        return None
    mime, data = resolved
    if embed_images:
        encoded = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    if src in asset_names:
        return asset_names[src]
    prefix = asset_prefix.strip("/") or "assets"
    extension = _MIME_EXTENSIONS.get(mime, "bin")
    name = f"{prefix}/image-{len(asset_names) + 1}.{extension}"
    asset_names[src] = name
    assets[name] = data
    return name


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


class _SemanticHtmlReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[_TextBlock | _TableData | _ImageRecord] = []
        self._skip_depth = 0
        self._current: _TextBlock | None = None
        self._style = _InlineStyle()
        self._inline_stack: list[tuple[str, _InlineStyle]] = []
        self._list_stack: list[str] = []
        self._blockquote_depth = 0
        self._table_open = False
        self._table_rows: list[list[list[list[_Segment]]]] = []
        self._table_meta: list[list[_TableCellMeta]] = []
        self._row_cells: list[list[list[_Segment]]] = []
        self._row_meta: list[_TableCellMeta] = []
        self._cell_paragraphs: list[list[_Segment]] = []
        self._cell_segments: list[_Segment] = []
        self._cell_style = _InlineStyle()
        self._cell_meta = _TableCellMeta()
        self._in_cell = False

    def _effective_style(self) -> _InlineStyle:
        if self._in_cell:
            return _merge_style(_merge_style(self._cell_style, self._style), _InlineStyle())
        if self._current is not None:
            return _merge_style(self._current.base_style, self._style)
        return self._style

    def _append_text(self, text: str) -> None:
        if not text:
            return
        style = self._effective_style()
        if self._in_cell:
            if self._cell_segments and self._cell_segments[-1][1] == style:
                previous, _ = self._cell_segments[-1]
                self._cell_segments[-1] = (previous + text, style)
            else:
                self._cell_segments.append((text, style))
            return
        if self._current is None:
            if not text.strip():
                return
            self._current = _TextBlock(tag="p")
        if self._current.segments and self._current.segments[-1][1] == style:
            previous, _ = self._current.segments[-1]
            self._current.segments[-1] = (previous + text, style)
        else:
            self._current.segments.append((text, style))

    def _flush_text_block(self) -> None:
        if self._current is None:
            return
        current, self._current = self._current, None
        if _normalize_segments(current.segments):
            self.blocks.append(current)

    def _flush_cell_paragraph(self) -> None:
        if _normalize_segments(self._cell_segments):
            self._cell_paragraphs.append(self._cell_segments)
        self._cell_segments = []

    def _start_block(
        self,
        tag: str,
        *,
        list_kind: str | None = None,
        list_level: int = 0,
        align: str | None = None,
        base_style: _InlineStyle | None = None,
    ) -> None:
        self._flush_text_block()
        self._current = _TextBlock(
            tag=tag,
            list_kind=list_kind,
            list_level=list_level,
            align=align,
            base_style=base_style or _InlineStyle(),
        )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head", "title"):
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        values = {name.lower(): value for name, value in attrs}
        if tag == "table":
            self._flush_text_block()
            self._table_open = True
            self._table_rows = []
            self._table_meta = []
            self._row_cells = []
            self._row_meta = []
            self._cell_paragraphs = []
            self._cell_segments = []
            self._cell_style = _InlineStyle()
            self._cell_meta = _TableCellMeta()
            self._in_cell = False
            return
        if self._table_open:
            if tag == "tr":
                self._row_cells = []
                self._row_meta = []
                return
            if tag in ("td", "th"):
                self._in_cell = True
                self._cell_paragraphs = []
                self._cell_segments = []
                self._cell_style = replace(
                    _style_from_attrs(attrs), background_color=None
                )
                align = _parse_align(attrs)
                shading = _normalize_color(values.get("bgcolor")) or (
                    _parse_css(values.get("style")).background_color
                )
                col_span = _parse_number(values.get("colspan"), 0.0)
                row_span = _parse_number(values.get("rowspan"), 0.0)
                self._cell_meta = _TableCellMeta(
                    align=align,
                    shading=shading,
                    col_span=int(col_span) if col_span >= 2 else None,
                    row_span=int(row_span) if row_span >= 2 else None,
                )
                return
            if tag in ("p", "div") and self._in_cell:
                self._flush_cell_paragraph()
                return
            if not self._in_cell:
                return
        if tag in ("ul", "ol"):
            self._list_stack.append("number" if tag == "ol" else "bullet")
            return
        if tag == "li":
            self._start_block(
                "li",
                list_kind=self._list_stack[-1] if self._list_stack else "bullet",
                list_level=max(0, len(self._list_stack) - 1),
                align=_parse_align(attrs),
                base_style=_style_from_attrs(attrs),
            )
            return
        if tag in ("p", "div"):
            self._start_block(
                "quote" if self._blockquote_depth > 0 else "p",
                align=_parse_align(attrs),
                base_style=_style_from_attrs(attrs),
            )
            return
        if tag == "blockquote":
            self._blockquote_depth += 1
            self._start_block(
                "quote",
                align=_parse_align(attrs),
                base_style=_style_from_attrs(attrs),
            )
            return
        if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
            self._start_block(
                tag,
                align=_parse_align(attrs),
                base_style=_style_from_attrs(attrs),
            )
            return
        if tag == "br":
            self._append_text("\n")
            return
        if tag == "img":
            src = (values.get("src") or "").strip()
            if self._in_cell:
                alt = values.get("alt") or ""
                if alt and _is_safe_image_src(src):
                    self._append_text(alt)
                return
            if _is_safe_image_src(src):
                self._flush_text_block()
                self.blocks.append(
                    _ImageRecord(
                        src=src,
                        alt=values.get("alt") or "",
                        width=_parse_number(values.get("width"), 100.0),
                        height=_parse_number(values.get("height"), 100.0),
                    )
                )
            return
        if tag in (
            "b",
            "strong",
            "i",
            "em",
            "u",
            "s",
            "strike",
            "del",
            "code",
            "a",
            "span",
            "font",
            "mark",
        ):
            old = self._style
            self._inline_stack.append((tag, old))
            patch = _InlineStyle()
            if tag in ("b", "strong"):
                patch = replace(patch, bold=True)
            elif tag in ("i", "em"):
                patch = replace(patch, italic=True)
            elif tag == "u":
                patch = replace(patch, underline=True)
            elif tag in ("s", "strike", "del"):
                patch = replace(patch, strikethrough=True)
            elif tag == "code":
                patch = replace(patch, font_family="Courier New")
            elif tag == "mark":
                patch = replace(patch, background_color="#ffff00")
            elif tag == "a":
                patch = replace(patch, link=_is_safe_link(values.get("href")))
            if tag in ("span", "font", "mark"):
                patch = _merge_style(patch, _style_from_attrs(attrs))
            self._style = _merge_style(old, patch)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() not in ("br", "img", "meta", "link", "hr"):
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style", "head", "title"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if self._table_open:
            if tag in ("td", "th") and self._in_cell:
                self._flush_cell_paragraph()
                if not self._cell_paragraphs:
                    self._cell_paragraphs.append([])
                self._row_cells.append(self._cell_paragraphs)
                self._row_meta.append(self._cell_meta)
                self._cell_paragraphs = []
                self._cell_segments = []
                self._cell_style = _InlineStyle()
                self._cell_meta = _TableCellMeta()
                self._in_cell = False
                return
            if tag == "tr":
                if self._row_cells:
                    self._table_rows.append(self._row_cells)
                    self._table_meta.append(self._row_meta)
                self._row_cells = []
                self._row_meta = []
                return
            if tag == "table":
                if self._in_cell:
                    self._flush_cell_paragraph()
                    self._row_cells.append(self._cell_paragraphs)
                    self._row_meta.append(self._cell_meta)
                    self._in_cell = False
                if self._row_cells:
                    self._table_rows.append(self._row_cells)
                    self._table_meta.append(self._row_meta)
                if self._table_rows:
                    self.blocks.append(
                        _TableData(rows=self._table_rows, meta=self._table_meta)
                    )
                self._table_open = False
                self._table_rows = []
                self._table_meta = []
                self._row_cells = []
                self._row_meta = []
                self._cell_paragraphs = []
                self._cell_segments = []
                self._cell_style = _InlineStyle()
                self._cell_meta = _TableCellMeta()
                return
            if tag in ("p", "div") and self._in_cell:
                self._flush_cell_paragraph()
                return
        if tag in ("ul", "ol"):
            if self._list_stack:
                self._list_stack.pop()
            return
        if tag == "li":
            self._flush_text_block()
            return
        if tag == "blockquote":
            self._flush_text_block()
            if self._blockquote_depth > 0:
                self._blockquote_depth -= 1
            return
        if tag in ("p", "div") or (
            len(tag) == 2 and tag[0] == "h" and tag[1] in "123456"
        ):
            self._flush_text_block()
            return
        for index in range(len(self._inline_stack) - 1, -1, -1):
            if self._inline_stack[index][0] == tag:
                old = self._inline_stack[index][1]
                del self._inline_stack[index:]
                self._style = old
                break

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._table_open and not self._in_cell:
            return
        self._append_text(data)

    def finish(self) -> None:
        self._flush_text_block()
        if self._table_open:
            if self._in_cell:
                self._flush_cell_paragraph()
                self._row_cells.append(self._cell_paragraphs)
                self._row_meta.append(self._cell_meta)
                self._in_cell = False
            if self._row_cells:
                self._table_rows.append(self._row_cells)
                self._table_meta.append(self._row_meta)
            if self._table_rows:
                self.blocks.append(_TableData(rows=self._table_rows, meta=self._table_meta))
            self._table_open = False


def run_html_import(data: bytes) -> Document:
    """Parse HTML bytes into a SolidWriting :class:`Document`."""
    parser = _SemanticHtmlReader()
    parser.feed(_sanitize_html_text(data.decode("utf-8", errors="replace")))
    parser.close()
    parser.finish()
    builder = DocumentBuilder.create()
    meta: list[tuple[str, _TextBlock | _TableData | _ImageRecord]] = []
    for record in parser.blocks:
        if isinstance(record, _ImageRecord):
            if _is_safe_image_src(record.src):
                builder.image(
                    record.src,
                    ImageOptions(
                        width_px=record.width,
                        height_px=record.height,
                        align="left",
                    ),
                )
                meta.append(("image", record))
            continue
        if isinstance(record, _TableData):
            rows_text: list[list[str]] = []
            for row in record.rows:
                cells_text: list[str] = []
                for cell_paragraphs in row:
                    texts = [
                        "".join(text for text, _ in _normalize_segments(segments))
                        for segments in cell_paragraphs
                    ]
                    cells_text.append(" ".join(text for text in texts if text))
                rows_text.append(cells_text)
            if not rows_text:
                continue
            builder.table(rows_text)
            meta.append(("table", record))
            continue
        tag = record.tag
        normalized = _normalize_segments(record.segments)
        text = "".join(part for part, _ in normalized)
        if not text and tag not in ("p", "li"):
            continue
        if tag == "li":
            kind = record.list_kind or "bullet"
            builder.list(
                [ListItem(text=text, level=record.list_level)],
                opts=ListOptions(kind="number" if kind == "number" else "bullet"),
            )
            meta.append(("list", record))
        elif tag == "quote":
            builder.paragraph(text, style={"italic": True})
            meta.append(("quote", record))
        else:
            level = (
                int(tag[1])
                if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456"
                else 0
            )
            if level:
                paragraph_builder = builder.paragraph(
                    text,
                    style={
                        "bold": True,
                        "font_size_px": max(16.0, 28.0 - (level - 1) * 2.5),
                    },
                )
                if record.align:
                    paragraph_builder.align(record.align)  # type: ignore[arg-type]
                meta.append(("heading", record))
            else:
                paragraph_builder = builder.paragraph(text)
                if record.align:
                    paragraph_builder.align(record.align)  # type: ignore[arg-type]
                meta.append(("paragraph", record))
    doc = builder.build()
    out_blocks: list[Block] = []
    for block_index, block in enumerate(doc.blocks):
        if block_index >= len(meta):
            out_blocks.append(block)
            continue
        kind, record = meta[block_index]
        if isinstance(block, Paragraph):
            base_style = block.runs[0].style if block.runs else DEFAULT_CHAR_STYLE
            if isinstance(record, _TextBlock):
                base_style = _apply_char_patch(base_style, record.base_style)
                runs = _segments_to_runs(
                    record.segments,
                    base_style,
                    force_bold=(kind == "heading"),
                )
                style = block.style
                if kind == "heading":
                    level = int(record.tag[1])
                    style = replace(
                        style,
                        named_style=f"Heading{level}",
                        outline_level=level - 1,
                    )
                elif kind == "quote":
                    style = replace(
                        style,
                        named_style="Quote",
                        indent_left_px=max(style.indent_left_px, 24.0),
                    )
                out_blocks.append(replace(block, runs=runs, style=style))
            else:
                out_blocks.append(block)
        elif isinstance(block, TableBlock) and isinstance(record, _TableData):
            new_rows = []
            for row_index, table_row in enumerate(block.rows):
                new_cells = []
                row_meta = (
                    record.meta[row_index]
                    if row_index < len(record.meta)
                    else []
                )
                for cell_index, table_cell in enumerate(table_row.cells):
                    cell_paragraphs = (
                        record.rows[row_index][cell_index]
                        if row_index < len(record.rows)
                        and cell_index < len(record.rows[row_index])
                        else []
                    )
                    cell_meta = (
                        row_meta[cell_index]
                        if cell_index < len(row_meta)
                        else _TableCellMeta()
                    )
                    base_para = next(
                        (
                            item
                            for item in table_cell.blocks
                            if isinstance(item, Paragraph)
                        ),
                        None,
                    )
                    base_char = (
                        base_para.runs[0].style
                        if base_para is not None and base_para.runs
                        else DEFAULT_CHAR_STYLE
                    )
                    if cell_paragraphs:
                        paragraphs = []
                        for paragraph_index, segments in enumerate(cell_paragraphs):
                            runs = _segments_to_runs(segments, base_char)
                            if base_para is not None and paragraph_index == 0:
                                paragraphs.append(replace(base_para, runs=runs))
                            else:
                                paragraphs.append(
                                    Paragraph(
                                        id=f"{table_cell.id}-p{paragraph_index}",
                                        revision=0,
                                        runs=runs,
                                        style=DEFAULT_PARA_STYLE,
                                    )
                                )
                    else:
                        paragraphs = [
                            replace(base_para, runs=(Run(text="", style=base_char),))
                            if base_para is not None
                            else Paragraph(
                                id=f"{table_cell.id}-p0",
                                revision=0,
                                runs=(Run(text="", style=base_char),),
                                style=DEFAULT_PARA_STYLE,
                            )
                        ]
                    if cell_meta.align:
                        paragraphs = [
                            replace(
                                paragraph,
                                style=replace(paragraph.style, align=cell_meta.align),  # type: ignore[arg-type]
                            )
                            for paragraph in paragraphs
                        ]
                    cell_changes: dict[str, object] = {}
                    if cell_meta.shading:
                        cell_changes["shading"] = cell_meta.shading
                    if cell_meta.col_span:
                        cell_changes["col_span"] = cell_meta.col_span
                    if cell_meta.row_span:
                        cell_changes["row_span"] = cell_meta.row_span
                    new_cells.append(
                        replace(
                            table_cell,
                            blocks=tuple(paragraphs),
                            **cell_changes,  # type: ignore[arg-type]
                        )
                    )
                new_rows.append(replace(table_row, cells=tuple(new_cells)))
            out_blocks.append(replace(block, rows=tuple(new_rows)))
        else:
            out_blocks.append(block)
    return replace(doc, blocks=tuple(out_blocks))


def _heading_level(paragraph: Paragraph) -> int | None:
    named = (paragraph.style.named_style or "").lower()
    if named.startswith("heading"):
        digits = "".join(ch for ch in named if ch.isdigit())
        return max(1, min(6, int(digits))) if digits else 1
    outline = paragraph.style.outline_level
    if outline is not None and 0 <= outline <= 5:
        return outline + 1
    return None


def _render_inline_html(
    runs: tuple[Run, ...],
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
    suppress_bold: bool = False,
    suppress_css: bool = False,
    suppress_font_size: bool = False,
) -> str:
    spans: list[str] = []
    for run in runs:
        image = run.style.inline_image
        if image is not None:
            src = _render_image_src(
                image.src,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            if src:
                alt = html.escape(image.alt_text or "", quote=True)
                spans.append(
                    f'<img src="{src}" alt="{alt}" '
                    f'width="{round(image.width_px)}" '
                    f'height="{round(image.height_px)}">'
                )
            continue
        text = html.escape(run.text, quote=False).replace("\n", "<br>")
        if not text:
            continue
        font = run.style.font_family or ""
        lowered_font = font.lower()
        is_code = any(token in lowered_font for token in ("courier", "consolas", "mono"))
        if is_code:
            text = f"<code>{text}</code>"
        if run.style.bold and not suppress_bold:
            text = f"<strong>{text}</strong>"
        if run.style.italic:
            text = f"<em>{text}</em>"
        if run.style.underline:
            text = f"<u>{text}</u>"
        if run.style.strikethrough:
            text = f"<s>{text}</s>"
        link = _is_safe_link(run.style.link)
        if link:
            text = f'<a href="{html.escape(link, quote=True)}">{text}</a>'
        css: list[str] = []
        color = run.style.color
        if color and color.lower() not in ("#000000", "#202124", "#1a1a2e", "#000"):
            css.append(f"color:{color}")
        if run.style.highlight_color:
            css.append(f"background-color:{run.style.highlight_color}")
        if font and not is_code and not lowered_font.startswith(("georgia", "times")):
            css.append(f"font-family:{font}")
        if (
            run.style.font_size_px
            and not suppress_font_size
            and abs(run.style.font_size_px - 16.0) > 0.01
        ):
            css.append(f"font-size:{run.style.font_size_px:g}px")
        if css and not suppress_css:
            text = f'<span style="{html.escape(";".join(css), quote=True)}">{text}</span>'
        spans.append(text)
    return "".join(spans)


def _render_image_block(
    block: ImageBlock,
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
) -> str | None:
    src = _render_image_src(
        block.src,
        images,
        embed_images=embed_images,
        asset_prefix=asset_prefix,
        assets=assets,
        asset_names=asset_names,
    )
    if not src:
        return None
    alt = html.escape(block.alt_text or "", quote=True)
    style = (
        f' style="text-align: {block.align}"' if block.align in ("center", "right") else ""
    )
    return (
        f"<p{style}><img src=\"{src}\" alt=\"{alt}\" "
        f"width=\"{round(block.width_px)}\" height=\"{round(block.height_px)}\"></p>"
    )


def _list_kind(doc: Document, paragraph: Paragraph) -> str:
    ref = paragraph.style.list
    if ref is None:
        return "bullet"
    definition = doc.lists.get(ref.list_id) if doc.lists else None
    if definition is not None and definition.levels:
        index = min(max(0, ref.level), len(definition.levels) - 1)
        if definition.levels[index].format != "bullet":
            return "number"
    return "bullet"


@dataclass(slots=True)
class _ListNode:
    tag: str
    items: list[tuple[str, list[_ListNode]]] = field(default_factory=list)


def _render_nested_list_html(entries: list[tuple[str, int, str]]) -> list[str]:
    if not entries:
        return []
    base_level = entries[0][1]
    roots: list[_ListNode] = []
    stack: list[tuple[int, _ListNode]] = []
    for kind, level, inner in entries:
        rel = max(0, level - base_level)
        tag = "ol" if kind == "number" else "ul"
        while stack and stack[-1][0] > rel:
            stack.pop()
        if not stack:
            node = _ListNode(tag)
            roots.append(node)
            stack = [(rel, node)]
            node.items.append((inner, []))
            continue
        top_level, top = stack[-1]
        if rel > top_level:
            child = _ListNode(tag)
            if top.items:
                top.items[-1][1].append(child)
            else:
                top.items.append(("", [child]))
            stack.append((rel, child))
            child.items.append((inner, []))
            continue
        if top.tag != tag:
            stack.pop()
            sibling = _ListNode(tag)
            if stack:
                parent = stack[-1][1]
                if parent.items:
                    parent.items[-1][1].append(sibling)
                    stack.append((rel, sibling))
                    sibling.items.append((inner, []))
                    continue
                roots.append(sibling)
                stack = [(rel, sibling)]
                sibling.items.append((inner, []))
                continue
            roots.append(sibling)
            stack = [(rel, sibling)]
            sibling.items.append((inner, []))
            continue
        top.items.append((inner, []))

    def render(node: _ListNode) -> str:
        parts = [f"<{node.tag}>"]
        for inner, children in node.items:
            parts.append(f"<li>{inner}")
            for child in children:
                parts.append(render(child))
            parts.append("</li>")
        parts.append(f"</{node.tag}>")
        return "".join(parts)

    return [render(node) for node in roots]


def _render_html_body(
    doc: Document,
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
) -> str:
    blocks = list(doc.blocks)
    body: list[str] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if isinstance(block, ImageBlock):
            rendered = _render_image_block(
                block,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            if rendered:
                body.append(rendered)
            index += 1
            continue
        if isinstance(block, TableBlock):
            rows_html: list[str] = []
            for row in block.rows:
                cells_html: list[str] = []
                for cell in row.cells:
                    paragraphs = [
                        child for child in cell.blocks if isinstance(child, Paragraph)
                    ]
                    inner = "<br>".join(
                        _render_inline_html(
                            paragraph.runs,
                            images,
                            embed_images=embed_images,
                            asset_prefix=asset_prefix,
                            assets=assets,
                            asset_names=asset_names,
                        )
                        for paragraph in paragraphs
                    )
                    attrs: list[str] = []
                    if cell.col_span and cell.col_span > 1:
                        attrs.append(f'colspan="{cell.col_span}"')
                    if cell.row_span and cell.row_span > 1:
                        attrs.append(f'rowspan="{cell.row_span}"')
                    cell_css: list[str] = []
                    if cell.shading:
                        cell_css.append(f"background-color:{cell.shading}")
                    if paragraphs:
                        align = paragraphs[0].style.align
                        if align in ("center", "right", "justify"):
                            cell_css.append(f"text-align:{align}")
                    if cell_css:
                        attrs.append(f'style="{html.escape(";".join(cell_css), quote=True)}"')
                    attr_text = (" " + " ".join(attrs)) if attrs else ""
                    cells_html.append(f"<td{attr_text}>{inner}</td>")
                rows_html.append("<tr>" + "".join(cells_html) + "</tr>")
            body.append("<table>" + "".join(rows_html) + "</table>")
            index += 1
            continue
        if not isinstance(block, Paragraph):
            index += 1
            continue
        if block.style.list is not None:
            entries: list[tuple[str, int, str]] = []
            while index < len(blocks):
                current = blocks[index]
                if not isinstance(current, Paragraph) or current.style.list is None:
                    break
                kind = "number" if _list_kind(doc, current) == "number" else "bullet"
                level = max(0, current.style.list.level)
                inner = _render_inline_html(
                    current.runs,
                    images,
                    embed_images=embed_images,
                    asset_prefix=asset_prefix,
                    assets=assets,
                    asset_names=asset_names,
                )
                entries.append((kind, level, inner))
                index += 1
            body.extend(_render_nested_list_html(entries))
            continue
        align_attr = (
            f' style="text-align: {block.style.align}"'
            if block.style.align in ("center", "right", "justify")
            else ""
        )
        named = (block.style.named_style or "").lower()
        if named == "quote":
            inner = _render_inline_html(
                block.runs,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            body.append(f"<blockquote><p{align_attr}>{inner}</p></blockquote>")
            index += 1
            continue
        heading_level = _heading_level(block)
        if heading_level is not None:
            inner = _render_inline_html(
                block.runs,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
                suppress_bold=True,
                suppress_font_size=True,
            )
            body.append(f"<h{heading_level}{align_attr}>{inner}</h{heading_level}>")
        else:
            inner = _render_inline_html(
                block.runs,
                images,
                embed_images=embed_images,
                asset_prefix=asset_prefix,
                assets=assets,
                asset_names=asset_names,
            )
            body.append(f"<p{align_attr}>{inner}</p>")
        index += 1
    return "\n".join(body)


def _render_html_document(
    doc: Document,
    *,
    title: str | None,
    images: Mapping[str, bytes] | None,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
) -> bytes:
    document_title = (
        title
        if title is not None
        else (
            doc.properties.title
            if doc.properties is not None and doc.properties.title
            else "Document"
        )
    )
    body = _render_html_body(
        doc,
        images,
        embed_images=embed_images,
        asset_prefix=asset_prefix,
        assets=assets,
        asset_names={},
    )
    doc_html = (
        "<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(document_title)}</title>"
        "<style>body{font-family:Georgia,serif;line-height:1.5;}"
        "table{border-collapse:collapse;}"
        "td,th{border:1px solid #ccc;padding:4px 8px;}</style></head>\n<body>\n"
        + body
        + "\n</body></html>\n"
    )
    return doc_html.encode("utf-8")


def export_html(
    doc: Document,
    *,
    title: str | None = None,
    images: Mapping[str, bytes] | None = None,
    embed_images: bool = True,
    asset_prefix: str = "assets",
    warn: WarnCallback | None = None,
) -> bytes:
    """Serialize a SolidWriting :class:`Document` to semantic HTML5 bytes.

    With default arguments every image that can be resolved is embedded as a
    ``data:`` URI, so the result is a single self-contained file. Passing
    ``embed_images=False`` writes relative asset paths; use
    :func:`export_html_assets` to obtain the matching files.
    """
    _emit_document_warnings(doc, warn, images)
    assets: dict[str, bytes] = {}
    return _render_html_document(
        doc,
        title=title,
        images=images,
        embed_images=embed_images,
        asset_prefix=asset_prefix,
        assets=assets,
    )


def export_html_assets(
    doc: Document,
    *,
    title: str | None = None,
    images: Mapping[str, bytes] | None = None,
    asset_prefix: str = "assets",
    warn: WarnCallback | None = None,
) -> dict[str, bytes]:
    """Return ``index.html`` plus relative image assets for a folder export."""
    _emit_document_warnings(doc, warn, images)
    assets: dict[str, bytes] = {}
    html_bytes = _render_html_document(
        doc,
        title=title,
        images=images,
        embed_images=False,
        asset_prefix=asset_prefix,
        assets=assets,
    )
    bundle: dict[str, bytes] = {"index.html": html_bytes}
    bundle.update(assets)
    return bundle
