# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python Markdown (CommonMark/GFM subset) reader and writer library."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from solidwriting.formats.builder import (
    DocumentBuilder,
    ImageOptions,
    ListItem,
    ListOptions,
)
from solidwriting.formats.builder.media import bytes_to_data_url
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    ImageBlock,
    InlineImage,
    Paragraph,
    Run,
    TableBlock,
)

__all__ = ["export_markdown", "run_markdown_import"]

WarnCallback = Callable[[str, str | None], None]


def _warn(warn: WarnCallback | None, code: str, detail: str | None = None) -> None:
    if warn is not None:
        warn(code, detail)


def _emit_document_warnings(doc: Document, warn: WarnCallback | None) -> None:
    if doc.footnotes:
        _warn(warn, "markdown-notes-dropped", "footnotes")
    if doc.endnotes:
        _warn(warn, "markdown-notes-dropped", "endnotes")
    if doc.comments:
        _warn(warn, "markdown-comments-dropped")
    if doc.revisions:
        _warn(warn, "markdown-revisions-dropped")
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
        _warn(warn, "markdown-headers-footers-dropped")
    for block in doc.blocks:
        if not isinstance(block, (Paragraph, ImageBlock, TableBlock)):
            _warn(warn, "markdown-block-dropped", getattr(block, "kind", type(block).__name__))
            continue
        if isinstance(block, Paragraph):
            for run in block.runs:
                if run.style.underline:
                    _warn(warn, "markdown-underline-dropped")
                if (
                    run.style.color
                    and run.style.color.lower() not in ("#000000", "#202124", "#000")
                ) or run.style.highlight_color:
                    _warn(warn, "markdown-color-dropped")
                if run.style.vertical_align:
                    _warn(warn, "markdown-vertical-align-dropped")
                if run.style.link and _is_safe_link(run.style.link) is None:
                    _warn(warn, "markdown-link-dropped", "unsafe link scheme")
                if run.style.equation is not None:
                    _warn(warn, "markdown-equation-dropped")
                image = run.style.inline_image
                if image is not None and _image_url(image.src, None) is None:
                    if image.src.startswith(("sw-media:", "sw-image:")):
                        _warn(warn, "markdown-image-unresolved")
        elif isinstance(block, TableBlock):
            for row in block.rows:
                for cell in row.cells:
                    if (cell.col_span or 1) > 1 or (cell.row_span or 1) > 1:
                        _warn(warn, "markdown-table-merge-dropped")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_BULLET_RE = re.compile(r"^([ \t]*)([-+*])\s+(.*)$")
_ORDERED_RE = re.compile(r"^([ \t]*)(\d+)[.)]\s+(.*)$")
_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")
_REF_DEF_RE = re.compile(r"^\[([^\]]+)\]:\s*(?:<([^>]+)>|(\S+))(?:\s+.*)?$")
_SETEXT_RE = re.compile(r"^(=+|-+)\s*$")
_HTML_BLOCK_RE = re.compile(
    r"^<(?:!--|/?(?:address|article|aside|base|basefont|blockquote|body|caption|"
    r"center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|"
    r"figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|"
    r"li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|pre|"
    r"script|search|section|style|summary|table|tbody|td|tfoot|th|thead|title|"
    r"tr|track|ul)(?:\s|>|/|$))",
    re.IGNORECASE,
)
_AUTOLINK_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:[^\s<>]+|[^@\s<>]+@[^@\s<>]+)$")
_BARE_URL_RE = re.compile(r"https?://[^\s<>]+")
_ESCAPE_CHARS = frozenset("\\`*_[]~|")
_BLOCK_START_RE = re.compile(r"^(?:#{1,6}\s|>|[-+*]\s|\d+[.)]\s|\|)")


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


def _image_url(src: str, images: Mapping[str, bytes] | None) -> str | None:
    if images is not None and src in images:
        data = images[src]
        return bytes_to_data_url(data, _guess_mime(data))
    if src.startswith("data:"):
        _header, sep, payload = src.partition(",")
        if sep and ";base64" in src[: src.find(",")]:
            try:
                data = base64.b64decode(payload)
            except (ValueError, TypeError):
                return None
            mime = src[5 : src.find(";")] or _guess_mime(data)
            return bytes_to_data_url(data, mime)
        return src
    if _is_safe_image_src(src):
        return src
    return None


def _escape_md(text: str) -> str:
    return "".join("\\" + ch if ch in _ESCAPE_CHARS else ch for ch in text)


def _escape_line_start(line: str) -> str:
    if (
        _BLOCK_START_RE.match(line)
        or line in ("---", "***", "___")
        or line.startswith(("```", "~~~"))
    ):
        return "\\" + line
    return line


def _heading_level(paragraph: Paragraph) -> int | None:
    named = (paragraph.style.named_style or "").lower()
    if named.startswith("heading"):
        digits = "".join(ch for ch in named if ch.isdigit())
        if digits:
            return max(1, min(6, int(digits)))
        return 1
    outline = paragraph.style.outline_level
    if outline is not None and 0 <= outline <= 5:
        return outline + 1
    return None


def _render_inline(
    runs: tuple[Run, ...],
    images: Mapping[str, bytes] | None,
    *,
    suppress_bold: bool = False,
) -> str:
    parts: list[str] = []
    for run in runs:
        image = run.style.inline_image
        if image is not None:
            url = _image_url(image.src, images)
            if url:
                alt = _escape_md(image.alt_text or "")
                parts.append(f"![{alt}]({url})")
            continue
        text = run.text.replace("\r\n", "\n").replace("\r", "\n")
        if not text:
            continue
        style = run.style
        font = (style.font_family or "").lower()
        if "\n" in text:
            rendered = "\\\n".join(_escape_md(line) for line in text.split("\n"))
        elif ("courier" in font or "consolas" in font or "mono" in font) and "`" not in text:
            rendered = f"`{text}`"
        else:
            rendered = _escape_md(text)
        if style.italic:
            rendered = f"*{rendered}*"
        if style.bold and not suppress_bold:
            rendered = f"**{rendered}**"
        if style.strikethrough:
            rendered = f"~~{rendered}~~"
        link = _is_safe_link(style.link)
        if link:
            rendered = f"[{rendered}]({link})"
        parts.append(rendered)
    return "".join(parts)


def _list_kind(doc: Document, paragraph: Paragraph) -> tuple[str, str]:
    ref = paragraph.style.list
    if ref is None:
        return "bullet", ""
    definition = doc.lists.get(ref.list_id) if doc.lists else None
    if definition is not None and definition.levels:
        index = min(max(0, ref.level), len(definition.levels) - 1)
        if definition.levels[index].format != "bullet":
            return "number", ref.list_id
    if ref.list_id == "numbers":
        return "number", ref.list_id
    return "bullet", ref.list_id


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    buf: list[str] = []
    index = 0
    while index < len(stripped):
        if stripped[index] == "\\" and index + 1 < len(stripped) and stripped[index + 1] == "|":
            buf.append("|")
            index += 2
        elif stripped[index] == "|":
            cells.append("".join(buf).strip())
            buf = []
            index += 1
        else:
            buf.append(stripped[index])
            index += 1
    cells.append("".join(buf).strip())
    return cells


def _is_table_separator(line: str) -> bool:
    stripped = line.strip()
    if "|" not in stripped:
        return False
    cells = _split_table_row(stripped)
    return bool(cells) and all(re.fullmatch(r":?-+:?", cell.strip()) for cell in cells)


def _table_alignments(line: str) -> list[str]:
    aligns: list[str] = []
    for cell in _split_table_row(line):
        token = cell.strip()
        if token.startswith(":") and token.endswith(":"):
            aligns.append("center")
        elif token.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def _parse_inline(
    text: str,
    base_style: CharStyle,
    refs: Mapping[str, str] | None = None,
) -> tuple[Run, ...]:
    runs: list[Run] = []

    def append(segment: str, style: CharStyle) -> None:
        if not segment:
            return
        if runs and runs[-1].style == style:
            runs[-1] = Run(text=runs[-1].text + segment, style=style)
        else:
            runs.append(Run(text=segment, style=style))

    def find_closer(source: str, marker: str, start: int) -> int:
        pos = start
        while True:
            found = source.find(marker, pos)
            if found == -1:
                return -1
            backslashes = 0
            walk = found - 1
            while walk >= 0 and source[walk] == "\\":
                backslashes += 1
                walk -= 1
            if backslashes % 2 == 1:
                pos = found + len(marker)
                continue
            if marker == "*":
                if (found + 1 < len(source) and source[found + 1] == "*") or (
                    found > 0 and source[found - 1] == "*"
                ):
                    pos = found + 1
                    continue
            return found

    def emit_link(label: str, href: str, style: CharStyle) -> None:
        safe = _is_safe_link(href)
        parse(label, replace(style, underline=True, link=safe) if safe else style)

    def parse(source: str, style: CharStyle) -> None:
        index = 0
        buf: list[str] = []

        def flush() -> None:
            if buf:
                append("".join(buf), style)
                buf.clear()

        while index < len(source):
            ch = source[index]
            if source.startswith("\\\n", index):
                flush()
                append("\n", style)
                index += 2
                continue
            if ch == "\\" and index + 1 < len(source):
                buf.append(source[index + 1])
                index += 2
                continue
            if ch == "`":
                end = source.find("`", index + 1)
                if end != -1:
                    flush()
                    append(
                        source[index + 1 : end],
                        replace(style, font_family="Courier New"),
                    )
                    index = end + 1
                    continue
            if source.startswith(("***", "___"), index):
                marker = source[index : index + 3]
                end = find_closer(source, marker, index + 3)
                if end != -1 and end > index + 3:
                    flush()
                    parse(source[index + 3 : end], replace(style, bold=True, italic=True))
                    index = end + 3
                    continue
            if source.startswith(("**", "__"), index):
                marker = source[index : index + 2]
                end = find_closer(source, marker, index + 2)
                if end != -1 and end > index + 2:
                    flush()
                    parse(source[index + 2 : end], replace(style, bold=True))
                    index = end + 2
                    continue
            if source.startswith("~~", index):
                end = find_closer(source, "~~", index + 2)
                if end != -1 and end > index + 2:
                    flush()
                    parse(source[index + 2 : end], replace(style, strikethrough=True))
                    index = end + 2
                    continue
            if ch in ("*", "_"):
                end = find_closer(source, ch, index + 1)
                if end != -1 and end > index + 1:
                    flush()
                    parse(source[index + 1 : end], replace(style, italic=True))
                    index = end + 1
                    continue
            if ch == "!" and index + 1 < len(source) and source[index + 1] == "[":
                close = source.find("]", index + 2)
                if close != -1 and close + 1 < len(source) and source[close + 1] == "(":
                    end_paren = source.find(")", close + 2)
                    if end_paren != -1:
                        src = source[close + 2 : end_paren].strip()
                        if _is_safe_image_src(src):
                            flush()
                            alt = source[index + 2 : close]
                            image_style = replace(
                                style,
                                inline_image=InlineImage(
                                    src=src,
                                    width_px=100.0,
                                    height_px=100.0,
                                    alt_text=alt or None,
                                ),
                            )
                            append("\ufffc", image_style)
                            index = end_paren + 1
                            continue
            if ch == "<":
                close = source.find(">", index + 1)
                if close != -1:
                    inner = source[index + 1 : close]
                    lowered = inner.lower()
                    if lowered in ("br", "br/", "br /"):
                        flush()
                        append("\n", style)
                        index = close + 1
                        continue
                    if _AUTOLINK_RE.match(inner):
                        href = _is_safe_link(inner)
                        if "@" in inner and ":" not in inner:
                            href = _is_safe_link(f"mailto:{inner}")
                        flush()
                        if href is not None:
                            append(
                                inner,
                                replace(style, underline=True, link=href),
                            )
                        else:
                            append(inner, style)
                        index = close + 1
                        continue
                    if re.match(r"^/?[A-Za-z][A-Za-z0-9-]*(?:\s[^>]*)?/?$", inner):
                        flush()
                        index = close + 1
                        continue
            if (
                style.link is None
                and source.startswith(("http://", "https://"), index)
                and (index == 0 or source[index - 1].isspace() or source[index - 1] in "([{")
            ):
                match = _BARE_URL_RE.match(source, index)
                if match:
                    url = match.group(0)
                    while url and url[-1] in ".,;:!?":
                        url = url[:-1]
                    while url.endswith(")") and url.count(")") > url.count("("):
                        url = url[:-1]
                    if url:
                        flush()
                        append(
                            url,
                            replace(style, underline=True, link=_is_safe_link(url)),
                        )
                        index += len(url)
                        continue
            if ch == "[":
                close = source.find("]", index + 1)
                if close != -1:
                    label = source[index + 1 : close]
                    if close + 1 < len(source) and source[close + 1] == "(":
                        end_paren = source.find(")", close + 2)
                        if end_paren != -1:
                            flush()
                            emit_link(
                                label,
                                source[close + 2 : end_paren].strip(),
                                style,
                            )
                            index = end_paren + 1
                            continue
                    if close + 1 < len(source) and source[close + 1] == "[":
                        ref_close = source.find("]", close + 2)
                        if ref_close != -1:
                            ref_key = source[close + 2 : ref_close].strip().lower()
                            if not ref_key:
                                ref_key = label.strip().lower()
                            href = (refs or {}).get(ref_key)
                            if href is not None:
                                flush()
                                emit_link(label, href, style)
                                index = ref_close + 1
                                continue
                    href = (refs or {}).get(label.strip().lower())
                    if href is not None:
                        flush()
                        emit_link(label, href, style)
                        index = close + 1
                        continue
            buf.append(ch)
            index += 1
        flush()

    parse(text, base_style)
    if not runs:
        runs.append(Run(text="", style=base_style))
    return tuple(runs)


@dataclass(slots=True)
class _MdBlock:
    kind: str
    text: str = ""
    level: int = 0
    list_kind: str = "bullet"
    rows: list[list[str]] = field(default_factory=list)
    aligns: list[str] = field(default_factory=list)
    alt: str = ""
    page_break: bool = False


def _setext_level(line: str) -> int | None:
    match = _SETEXT_RE.match(line.strip())
    if not match:
        return None
    return 1 if match.group(1).startswith("=") else 2


def _html_block_start(line: str) -> bool:
    stripped = line.strip()
    if not stripped.startswith("<") or stripped.startswith(("<http", "<mailto")):
        return False
    if stripped.startswith("<!--"):
        return True
    return bool(_HTML_BLOCK_RE.match(stripped))


def _starts_block(raw: str, lines: list[str], index: int) -> bool:
    stripped = raw.strip()
    if stripped.startswith(("```", "~~~")) or stripped in ("---", "***", "___"):
        return True
    if _HEADING_RE.match(stripped):
        return True
    if stripped.startswith(">"):
        return True
    if _REF_DEF_RE.match(stripped):
        return True
    if _html_block_start(raw):
        return True
    if (
        stripped.startswith("|")
        and index + 1 < len(lines)
        and _is_table_separator(lines[index + 1])
    ):
        return True
    if _BULLET_RE.match(raw) or _ORDERED_RE.match(raw):
        return True
    return bool(_IMAGE_LINE_RE.match(stripped))


def _join_paragraph_lines(lines: list[tuple[str, bool]]) -> str:
    parts: list[str] = []
    for idx, (content, hard_after) in enumerate(lines):
        parts.append(content)
        if idx + 1 < len(lines):
            parts.append("\n" if hard_after else " ")
    return "".join(parts)


def run_markdown_import(data: bytes) -> Document:
    """Parse Markdown bytes into a SolidWriting :class:`Document`."""
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    refs: dict[str, str] = {}
    in_fence = False
    fence_marker = ""
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
            continue
        if in_fence:
            continue
        match = _REF_DEF_RE.match(stripped)
        if match:
            label = match.group(1).strip().lower()
            href = (match.group(2) or match.group(3) or "").strip()
            safe = _is_safe_link(href)
            if label and safe is not None:
                refs[label] = safe

    records: list[_MdBlock] = []
    index = 0
    list_indents: list[int] = []

    def nest_level(raw_indent: str) -> int:
        columns = len(raw_indent.expandtabs(4))
        if not list_indents:
            list_indents.append(columns)
            return 0
        if columns > list_indents[-1]:
            list_indents.append(columns)
            return min(8, len(list_indents) - 1)
        while list_indents and columns < list_indents[-1]:
            list_indents.pop()
        if not list_indents:
            list_indents.append(columns)
            return 0
        if columns > list_indents[-1]:
            list_indents.append(columns)
            return min(8, len(list_indents) - 1)
        return min(8, len(list_indents) - 1)

    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            index += 1
            code_lines: list[str] = []
            while index < len(lines):
                if lines[index].strip().startswith(fence):
                    index += 1
                    break
                code_lines.append(lines[index])
                index += 1
            list_indents = []
            records.append(_MdBlock(kind="code", text="\n".join(code_lines)))
            continue
        if stripped.startswith(">"):
            quote_parts: list[str] = []
            quote_level = 1
            while index < len(lines):
                current = lines[index].strip()
                if not current.startswith(">"):
                    break
                level = 0
                rest = current
                while rest.startswith(">"):
                    level += 1
                    rest = rest[1:]
                    if rest.startswith(" "):
                        rest = rest[1:]
                quote_level = max(quote_level, level)
                if rest.strip():
                    quote_parts.append(rest.strip())
                index += 1
            list_indents = []
            records.append(
                _MdBlock(kind="quote", level=quote_level, text=" ".join(quote_parts))
            )
            continue
        if _html_block_start(raw):
            html_lines: list[str] = []
            while index < len(lines):
                current = lines[index]
                if html_lines and not current.strip():
                    break
                if (
                    html_lines
                    and _starts_block(current, lines, index)
                    and not _html_block_start(current)
                ):
                    break
                html_lines.append(current)
                index += 1
            list_indents = []
            records.append(_MdBlock(kind="html", text="\n".join(html_lines)))
            continue
        if (
            stripped.startswith("|")
            and index + 1 < len(lines)
            and _is_table_separator(lines[index + 1])
        ):
            rows = [_split_table_row(stripped)]
            aligns = _table_alignments(lines[index + 1])
            index += 2
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(_split_table_row(lines[index].strip()))
                index += 1
            list_indents = []
            records.append(_MdBlock(kind="table", rows=rows, aligns=aligns))
            continue
        if stripped in ("---", "***", "___"):
            list_indents = []
            records.append(_MdBlock(kind="break"))
            index += 1
            continue
        if _REF_DEF_RE.match(stripped):
            index += 1
            continue
        heading = _HEADING_RE.match(stripped)
        if heading:
            list_indents = []
            records.append(
                _MdBlock(
                    kind="heading",
                    level=len(heading.group(1)),
                    text=heading.group(2).strip(),
                )
            )
            index += 1
            continue
        if index + 1 < len(lines):
            setext = _setext_level(lines[index + 1])
            if setext is not None and not _starts_block(raw, lines, index):
                list_indents = []
                records.append(_MdBlock(kind="heading", level=setext, text=stripped))
                index += 2
                continue
        bullet = _BULLET_RE.match(raw)
        if bullet:
            records.append(
                _MdBlock(
                    kind="list",
                    list_kind="bullet",
                    level=nest_level(bullet.group(1)),
                    text=bullet.group(3).strip(),
                )
            )
            index += 1
            continue
        ordered = _ORDERED_RE.match(raw)
        if ordered:
            records.append(
                _MdBlock(
                    kind="list",
                    list_kind="number",
                    level=nest_level(ordered.group(1)),
                    text=ordered.group(3).strip(),
                )
            )
            index += 1
            continue
        image = _IMAGE_LINE_RE.match(stripped)
        if image:
            list_indents = []
            records.append(
                _MdBlock(kind="image", alt=image.group(1), text=image.group(2))
            )
            index += 1
            continue
        paragraph_lines: list[tuple[str, bool]] = []
        setext_heading: int | None = None
        while index < len(lines):
            current_raw = lines[index]
            following_stripped = current_raw.strip()
            if not following_stripped:
                break
            if paragraph_lines and _setext_level(current_raw) is not None:
                setext_heading = _setext_level(current_raw)
                index += 1
                break
            if paragraph_lines and _starts_block(current_raw, lines, index):
                break
            raw_no_newline = current_raw.rstrip("\r\n")
            trailing_spaces = len(raw_no_newline) - len(raw_no_newline.rstrip(" "))
            right_trimmed = raw_no_newline.rstrip()
            hard_break = trailing_spaces >= 2 or right_trimmed.endswith("\\")
            content = right_trimmed.strip()
            if hard_break and content.endswith("\\"):
                content = content[:-1].rstrip()
            paragraph_lines.append((content, hard_break))
            index += 1
        list_indents = []
        if setext_heading is not None and paragraph_lines:
            heading_text = " ".join(content for content, _ in paragraph_lines)
            records.append(
                _MdBlock(kind="heading", level=setext_heading, text=heading_text)
            )
        elif paragraph_lines:
            records.append(
                _MdBlock(kind="paragraph", text=_join_paragraph_lines(paragraph_lines))
            )

    builder = DocumentBuilder.create()
    meta: list[tuple[str, _MdBlock]] = []
    pending_break = False
    for record in records:
        if record.kind == "break":
            pending_break = True
            continue
        if record.kind == "image":
            if _is_safe_image_src(record.text):
                builder.image(
                    record.text, ImageOptions(width_px=100.0, height_px=100.0)
                )
                meta.append(("image", record))
                pending_break = False
            continue
        if record.kind == "html":
            from solidwriting.formats.html import run_html_import

            html_doc = run_html_import(record.text.encode("utf-8"))
            for block in html_doc.blocks:
                builder.blocks.append(block)
                meta.append(("prebuilt", record))
            pending_break = False
            continue
        if record.kind == "table":
            if not record.rows:
                continue
            builder.table(record.rows)
            meta.append(("table", record))
        elif record.kind == "heading":
            builder.paragraph(
                record.text,
                style={
                    "bold": True,
                    "font_size_px": max(16.0, 28.0 - (record.level - 1) * 2.5),
                },
            )
            meta.append(("heading", record))
        elif record.kind == "list":
            builder.list(
                [ListItem(text=record.text, level=record.level)],
                opts=ListOptions(kind="number" if record.list_kind == "number" else "bullet"),
            )
            meta.append(("list", record))
        elif record.kind == "code":
            builder.paragraph(record.text, style={"font_family": "Courier New"})
            meta.append(("code", record))
        elif record.kind == "quote":
            builder.paragraph(record.text, style={"italic": True})
            meta.append(("quote", record))
        else:
            builder.paragraph(record.text)
            meta.append(("paragraph", record))
        record.page_break = pending_break
        pending_break = False

    doc = builder.build()
    out_blocks: list[Block] = []
    for block_index, block in enumerate(doc.blocks):
        if block_index >= len(meta):
            out_blocks.append(block)
            continue
        kind, record = meta[block_index]
        if kind == "prebuilt":
            out_blocks.append(block)
            continue
        if isinstance(block, Paragraph):
            base_style = block.runs[0].style if block.runs else DEFAULT_CHAR_STYLE
            new_runs: tuple[Run, ...]
            if kind == "code":
                new_runs = (Run(text=record.text, style=base_style),)
            else:
                new_runs = _parse_inline(record.text, base_style, refs=refs)
            style = block.style
            if kind == "heading":
                style = replace(
                    style,
                    named_style=f"Heading{record.level}",
                    outline_level=record.level - 1,
                )
            elif kind == "code":
                style = replace(style, named_style="Code")
            elif kind == "quote":
                style = replace(
                    style,
                    named_style="Quote",
                    indent_left_px=max(style.indent_left_px, record.level * 24.0),
                )
            if record.page_break:
                style = replace(style, page_break_before=True)
            out_blocks.append(replace(block, runs=new_runs, style=style))
        elif isinstance(block, TableBlock):
            new_rows = []
            for row_index, table_row in enumerate(block.rows):
                new_cells = []
                for cell_index, table_cell in enumerate(table_row.cells):
                    cell_text = (
                        record.rows[row_index][cell_index]
                        if row_index < len(record.rows)
                        and cell_index < len(record.rows[row_index])
                        else ""
                    )
                    cell_align = (
                        record.aligns[cell_index]
                        if cell_index < len(record.aligns)
                        else "left"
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
                    cell_runs = _parse_inline(cell_text, base_char, refs=refs)
                    para_style = replace(
                        base_para.style if base_para is not None else DEFAULT_PARA_STYLE,
                        align=cell_align,  # type: ignore[arg-type]
                    )
                    if base_para is not None:
                        paragraph = replace(base_para, runs=cell_runs, style=para_style)
                    else:
                        paragraph = Paragraph(
                            id=f"{table_cell.id}-p0",
                            revision=0,
                            runs=cell_runs,
                            style=para_style,
                        )
                    new_cells.append(replace(table_cell, blocks=(paragraph,)))
                new_rows.append(replace(table_row, cells=tuple(new_cells)))
            out_blocks.append(replace(block, rows=tuple(new_rows)))
        else:
            out_blocks.append(block)
    return replace(doc, blocks=tuple(out_blocks))


def _escape_cell_text(paragraphs: list[Paragraph], images: Mapping[str, bytes] | None) -> str:
    rendered = []
    for paragraph in paragraphs:
        rendered.append(
            _render_inline(paragraph.runs, images).replace("\n", " ").replace("\r", " ")
        )
    return "<br>".join(part for part in rendered if part)


def _cell_align(paragraphs: list[Paragraph]) -> str | None:
    for paragraph in paragraphs:
        if paragraph.style.align in ("center", "right"):
            return paragraph.style.align
    return None


def export_markdown(
    doc: Document,
    *,
    images: Mapping[str, bytes] | None = None,
    warn: WarnCallback | None = None,
) -> bytes:
    """Serialize a SolidWriting :class:`Document` to UTF-8 Markdown bytes."""
    _emit_document_warnings(doc, warn)
    blocks = list(doc.blocks)
    out: list[str] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if isinstance(block, ImageBlock):
            url = _image_url(block.src, images)
            if url:
                alt = _escape_md(block.alt_text or "")
                out.append(f"![{alt}]({url})")
            else:
                _warn(warn, "markdown-image-unresolved")
            index += 1
            continue
        if isinstance(block, TableBlock):
            table_lines: list[str] = []
            aligns: list[str | None] = []
            if block.rows:
                for cell in block.rows[0].cells:
                    paragraphs = [
                        child for child in cell.blocks if isinstance(child, Paragraph)
                    ]
                    aligns.append(_cell_align(paragraphs))
            for row_index, row in enumerate(block.rows):
                cells: list[str] = []
                for cell in row.cells:
                    paragraphs = [
                        child for child in cell.blocks if isinstance(child, Paragraph)
                    ]
                    cells.append(_escape_cell_text(paragraphs, images))
                table_lines.append("| " + " | ".join(cells) + " |")
                if row_index == 0:
                    markers = []
                    for col_index in range(len(cells)):
                        align = aligns[col_index] if col_index < len(aligns) else None
                        if align == "center":
                            markers.append(":---:")
                        elif align == "right":
                            markers.append("---:")
                        else:
                            markers.append("---")
                    table_lines.append("| " + " | ".join(markers) + " |")
            if table_lines:
                out.append("\n".join(table_lines))
            index += 1
            continue
        if not isinstance(block, Paragraph):
            index += 1
            continue
        if block.style.list is not None:
            list_lines: list[str] = []
            counters: dict[tuple[str, int], int] = {}
            while index < len(blocks):
                current = blocks[index]
                if not isinstance(current, Paragraph) or current.style.list is None:
                    break
                kind, list_id = _list_kind(doc, current)
                current_level = max(0, current.style.list.level)
                if kind == "number":
                    key = (list_id, current_level)
                    counters[key] = counters.get(key, 0) + 1
                    marker = f"{counters[key]}. "
                else:
                    marker = "- "
                line = _escape_line_start(_render_inline(current.runs, images))
                list_lines.append(("  " * current_level) + marker + line)
                index += 1
            if list_lines:
                out.append("\n".join(list_lines))
            continue
        if block.style.page_break_before:
            out.append("---")
        named = (block.style.named_style or "").lower()
        if named == "code":
            code_text = "".join(run.text for run in block.runs)
            out.append(f"```\n{code_text}\n```")
            index += 1
            continue
        if named == "quote":
            level = max(1, round((block.style.indent_left_px or 0) / 24.0))
            line = _render_inline(block.runs, images)
            prefix = "> " * level
            out.append(prefix + line)
            index += 1
            continue
        heading_level = _heading_level(block)
        if heading_level is not None:
            line = _render_inline(block.runs, images, suppress_bold=True)
            out.append(f"{'#' * heading_level} {line}".rstrip())
        else:
            out.append(_escape_line_start(_render_inline(block.runs, images)))
        index += 1
    body = "\n\n".join(part for part in out if part != "")
    return (body + "\n").encode("utf-8")
