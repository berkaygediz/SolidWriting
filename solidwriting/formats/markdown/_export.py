# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Markdown exporter for SolidWriting documents."""

from __future__ import annotations

from collections.abc import Mapping

from solidwriting.model.document import Document, ImageBlock, Paragraph, Run, TableBlock

from ._shared import (
    WarnCallback,
    _emit_document_warnings,
    _escape_line_start,
    _escape_md,
    _image_url,
    _is_safe_link,
    _warn,
)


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
