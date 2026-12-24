# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Streaming HTML parser that records semantic blocks, tables, and images."""

from __future__ import annotations

from dataclasses import replace
from html.parser import HTMLParser

from ._import_style import (
    _ImageRecord,
    _InlineStyle,
    _merge_style,
    _normalize_color,
    _normalize_segments,
    _parse_align,
    _parse_css,
    _parse_number,
    _Segment,
    _style_from_attrs,
    _TableCellMeta,
    _TableData,
    _TextBlock,
)
from ._shared import _is_safe_image_src, _is_safe_link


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
