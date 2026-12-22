# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Clean-room pure-Python RTF exporter from SolidWriting's Document model."""

from __future__ import annotations

import base64
import math
import re
from collections.abc import Callable, Mapping

from solidwriting.model.document import (
    Document,
    ImageBlock,
    Paragraph,
    Run,
    TableBlock,
)

__all__ = ["export_rtf"]

WarnCallback = Callable[[str, str | None], None]


def _warn(warn: WarnCallback | None, code: str, detail: str | None = None) -> None:
    if warn is not None:
        warn(code, detail)

_ALIGN_CMD = {
    "left": "\\ql",
    "center": "\\qc",
    "right": "\\qr",
    "justify": "\\qj",
}


def _resolve_image_bytes(src: str, images: Mapping[str, bytes] | None) -> bytes | None:
    if images is not None and src in images:
        return images[src]
    if src.startswith("data:"):
        _header, sep, payload = src.partition(",")
        if sep and ";base64" in src[: src.find(",")]:
            try:
                return base64.b64decode(payload)
            except (ValueError, TypeError):
                return None
    return None


def _rtf_escape(text: str) -> str:
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch in ("\\", "{", "}"):
            out.append("\\" + ch)
        elif ch == "\t":
            out.append("\\tab ")
        elif ch in ("\r", "\n"):
            out.append("\\line ")
        elif 32 <= code < 127:
            out.append(ch)
        elif code <= 0xFFFF:
            signed = code if code < 32768 else code - 65536
            out.append(f"\\u{signed}?")
        else:
            value = code - 0x10000
            high = 0xD800 + (value >> 10)
            low = 0xDC00 + (value & 0x3FF)
            for unit in (high, low):
                out.append(f"\\u{unit - 65536}?")
    return "".join(out)


def _safe_link(url: str | None) -> str | None:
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
    return raw if raw[:colon].strip().lower() in ("http", "https", "mailto") else None


def _hex_color(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip()
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", value)
    if match:
        return match.group(1).upper()
    short = re.fullmatch(r"#?([0-9a-fA-F]{3})", value)
    if short:
        digits = short.group(1).upper()
        return "".join(ch * 2 for ch in digits)
    return None


def _heading_level(paragraph: Paragraph) -> int | None:
    named = (paragraph.style.named_style or "").lower()
    if named.startswith("heading"):
        digits = "".join(ch for ch in named if ch.isdigit())
        return max(1, min(6, int(digits))) if digits else 1
    outline = paragraph.style.outline_level
    if outline is not None and 0 <= outline <= 5:
        return outline + 1
    return None


def _collect_tables(
    doc: Document,
) -> tuple[dict[str, int], list[str], dict[str, int], list[str]]:
    font_map: dict[str, int] = {"Georgia": 0}
    font_list = ["Georgia"]
    color_map: dict[str, int] = {}
    color_list: list[str] = []

    def add_font(family: str | None) -> None:
        name = (family or "").split(",")[0].strip() or "Georgia"
        if name not in font_map:
            font_map[name] = len(font_list)
            font_list.append(name)

    def add_color(color: str | None) -> None:
        value = _hex_color(color) or "000000"
        if value not in color_map:
            color_list.append(value)
            color_map[value] = len(color_list)

    def add_paragraph(paragraph: Paragraph) -> None:
        for run in paragraph.runs:
            add_font(run.style.font_family)
            add_color(run.style.color)

    def walk(blocks: tuple[object, ...]) -> None:
        for block in blocks:
            if isinstance(block, Paragraph):
                add_paragraph(block)
            elif isinstance(block, TableBlock):
                for row in block.rows:
                    for cell in row.cells:
                        if cell.shading:
                            add_color(cell.shading)
                        for child in cell.blocks:
                            if isinstance(child, Paragraph):
                                add_paragraph(child)

    walk(tuple(doc.blocks))
    return font_map, font_list, color_map, color_list


def _collect_lists(doc: Document) -> dict[str, tuple[int, str]]:
    result: dict[str, tuple[int, str]] = {}
    for block in doc.blocks:
        if not isinstance(block, Paragraph) or block.style.list is None:
            continue
        list_id = block.style.list.list_id
        if list_id in result:
            continue
        kind = "bullet"
        definition = doc.lists.get(list_id) if doc.lists else None
        if definition is not None and definition.levels and definition.levels[0].format != "bullet":
            kind = "number"
        elif "number" in list_id.lower():
            kind = "number"
        result[list_id] = (len(result) + 1, kind)
    return result


def _rtf_picture(data: bytes, width_px: float, height_px: float) -> str:
    blip = "\\jpegblip" if data.startswith(b"\xff\xd8\xff") else "\\pngblip"
    width = max(1, round(width_px)) if math.isfinite(width_px) else 1
    height = max(1, round(height_px)) if math.isfinite(height_px) else 1
    return (
        f"{{\\pict{blip}\\picw{width}\\pich{height}"
        f"\\picwgoal{width * 15}\\pichgoal{height * 15} {data.hex()}}}"
    )


def _emit_run(
    run: Run,
    images: Mapping[str, bytes] | None,
    fonts: Mapping[str, int],
    colors: Mapping[str, int],
    warn: WarnCallback | None = None,
) -> str:
    image = run.style.inline_image
    if image is not None:
        data = _resolve_image_bytes(image.src, images)
        if data is not None:
            return _rtf_picture(data, image.width_px, image.height_px)
        _warn(warn, "rtf-image-unresolved", "inline image bytes were unresolved")
        return "" if run.text == "\ufffc" else _rtf_escape(run.text)
    cs = run.style
    if cs.vertical_align:
        _warn(warn, "rtf-vertical-align-dropped", cs.vertical_align)
    if cs.highlight_color:
        _warn(warn, "rtf-highlight-dropped")
    if cs.equation is not None:
        _warn(warn, "rtf-equation-dropped")
    if cs.double_strikethrough:
        _warn(warn, "rtf-double-strike-approximated")
    size = cs.font_size_px
    if not math.isfinite(size) or size <= 0:
        size = 16.0
    fs_half_pt = max(2, round(size * 72.0 / 96.0 * 2.0))
    family = (cs.font_family or "Georgia").split(",")[0].strip() or "Georgia"
    font_index = fonts.get(family, 0)
    color_value = _hex_color(cs.color) or "000000"
    color_index = colors.get(color_value)
    fmt: list[str] = [f"\\f{font_index}"]
    if color_index is not None:
        fmt.append(f"\\cf{color_index}")
    fmt.append(f"\\fs{fs_half_pt}")
    if cs.bold:
        fmt.append("\\b")
    if cs.italic:
        fmt.append("\\i")
    if cs.underline:
        fmt.append("\\ul")
    if cs.strikethrough:
        fmt.append("\\strike")
    inner = "{" + "".join(fmt) + " " + _rtf_escape(run.text) + "}"
    link = _safe_link(cs.link)
    if cs.link and link is None:
        _warn(warn, "rtf-link-dropped", "unsafe link scheme")
    if link is not None:
        escaped_link = link.replace("\\", "\\\\").replace('"', '\\"')
        return (
            f"{{\\field{{\\*\\fldinst HYPERLINK \"{escaped_link}\"}}"
            f"{{\\fldrslt{inner}}}}}"
        )
    return inner


def _emit_paragraph(
    paragraph: Paragraph,
    images: Mapping[str, bytes] | None,
    fonts: Mapping[str, int],
    colors: Mapping[str, int],
    lists: Mapping[str, tuple[int, str]],
    warn: WarnCallback | None = None,
) -> str:
    parts = ["\\pard", _ALIGN_CMD.get(paragraph.style.align, "\\ql")]
    if paragraph.style.page_break_before:
        _warn(warn, "rtf-page-break-dropped")
    heading = _heading_level(paragraph)
    if heading is not None:
        parts.append(f"\\outlinelevel{heading - 1}")
    if paragraph.style.list is not None:
        ref = paragraph.style.list
        list_index, kind = lists.get(ref.list_id, (1, "bullet"))
        parts.append(f"\\ls{list_index}\\ilvl{max(0, min(8, ref.level))}\\pn")
        parts.append("\\pnlvlblt" if kind == "bullet" else "\\pnlvlbody\\pndec")
    for run in paragraph.runs:
        emitted = _emit_run(run, images, fonts, colors, warn)
        if emitted:
            parts.append(emitted)
    parts.append("\\par")
    return "".join(parts)


def _emit_image_block(
    block: ImageBlock,
    images: Mapping[str, bytes] | None,
    warn: WarnCallback | None = None,
) -> str | None:
    data = _resolve_image_bytes(block.src, images)
    if data is None:
        _warn(warn, "rtf-image-unresolved", "image bytes were unresolved")
        return None
    if block.crop is not None or block.rotation:
        _warn(warn, "rtf-image-transform-dropped")
    align = _ALIGN_CMD.get(block.align, "\\ql")
    return f"\\pard{align}{_rtf_picture(data, block.width_px, block.height_px)}\\par"


def _emit_table(
    block: TableBlock,
    images: Mapping[str, bytes] | None,
    fonts: Mapping[str, int],
    colors: Mapping[str, int],
    warn: WarnCallback | None = None,
) -> list[str]:
    lines: list[str] = []
    for row in block.rows:
        column_count = max(1, len(row.cells))
        cell_width = max(600, round(9000 / column_count))
        row_parts = ["\\trowd"]
        for idx, cell in enumerate(row.cells):
            if cell.shading:
                color_index = colors.get(_hex_color(cell.shading) or "000000")
                if color_index is not None:
                    row_parts.append(f"\\clcbpat{color_index}")
            if cell.col_span and cell.col_span > 1:
                _warn(warn, "rtf-table-merge-dropped", "colspan")
            if cell.row_span and cell.row_span > 1:
                _warn(warn, "rtf-table-merge-dropped", "rowspan")
            if cell.borders is not None:
                _warn(warn, "rtf-cell-borders-dropped")
            row_parts.append(f"\\cellx{cell_width * (idx + 1)}")
        lines.append("".join(row_parts))
        for cell in row.cells:
            paragraphs = [child for child in cell.blocks if isinstance(child, Paragraph)]
            if not paragraphs:
                lines.append("\\pard\\intbl\\cell")
                continue
            cell_parts: list[str] = []
            for paragraph_index, paragraph in enumerate(paragraphs):
                align = _ALIGN_CMD.get(paragraph.style.align, "\\ql")
                runs = "".join(
                    _emit_run(run, images, fonts, colors, warn)
                    for run in paragraph.runs
                )
                if paragraph_index == 0:
                    cell_parts.append(f"\\pard\\intbl{align}{runs}")
                else:
                    cell_parts.append(f"\\par\\pard\\intbl{align}{runs}")
            lines.append("".join(cell_parts) + "\\cell")
        lines.append("\\row")
    return lines


def export_rtf(
    doc: Document,
    *,
    images: Mapping[str, bytes] | None = None,
    warn: WarnCallback | None = None,
) -> bytes:
    """Serialize a SolidWriting :class:`Document` to ASCII RTF bytes."""
    fonts, font_list, colors, color_list = _collect_tables(doc)
    lists = _collect_lists(doc)
    if doc.footnotes:
        _warn(warn, "rtf-notes-dropped", "footnotes")
    if doc.endnotes:
        _warn(warn, "rtf-notes-dropped", "endnotes")
    if doc.comments:
        _warn(warn, "rtf-comments-dropped")
    if doc.revisions:
        _warn(warn, "rtf-revisions-dropped")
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
        _warn(warn, "rtf-headers-footers-dropped")
    font_table = "{\\fonttbl" + "".join(
        f"{{\\f{idx} {_rtf_escape(name)};}}" for idx, name in enumerate(font_list)
    ) + "}"
    color_entries = []
    for color in color_list:
        red = int(color[0:2], 16)
        green = int(color[2:4], 16)
        blue = int(color[4:6], 16)
        color_entries.append(f"\\red{red}\\green{green}\\blue{blue};")
    color_table = "{\\colortbl;" + "".join(color_entries) + "}"
    lines: list[str] = [
        "{\\rtf1\\ansi\\deff0" + font_table + color_table + "\\uc1"
    ]
    for blk in doc.blocks:
        if isinstance(blk, Paragraph):
            lines.append(_emit_paragraph(blk, images, fonts, colors, lists, warn))
        elif isinstance(blk, ImageBlock):
            emitted = _emit_image_block(blk, images, warn)
            if emitted is not None:
                lines.append(emitted)
        elif isinstance(blk, TableBlock):
            lines.extend(_emit_table(blk, images, fonts, colors, warn))
        else:
            _warn(warn, "rtf-block-dropped", getattr(blk, "kind", type(blk).__name__))
    lines.append("}")
    return ("\n".join(lines)).encode("ascii", errors="replace")
