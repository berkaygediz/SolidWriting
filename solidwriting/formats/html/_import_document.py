# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build SolidWriting document models from parsed HTML blocks."""

from __future__ import annotations

from dataclasses import replace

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

from ._import_reader import _SemanticHtmlReader
from ._import_style import (
    _apply_char_patch,
    _ImageRecord,
    _normalize_segments,
    _sanitize_html_text,
    _segments_to_runs,
    _TableCellMeta,
    _TableData,
    _TextBlock,
)
from ._shared import _is_safe_image_src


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
