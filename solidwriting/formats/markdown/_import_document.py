# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Block and document Markdown parser for importing into the document model."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from solidwriting.formats.builder import (
    DocumentBuilder,
    ImageOptions,
    ListItem,
    ListOptions,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    Document,
    Paragraph,
    Run,
    TableBlock,
)

from ._import_inline import _parse_inline
from ._shared import _is_safe_image_src, _is_safe_link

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
