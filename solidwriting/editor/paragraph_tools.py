# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python document utilities for Stage 3: Paragraph Tools, Quick Tables,
Text-to-Table conversion, Citations/Bibliography formatting, and Document Compare.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from solidwriting.editor.commands import tr
from solidwriting.editor.state import EditorState, Transaction
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    Paragraph,
    ParaStyle,
    RowProps,
    Run,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ids import fresh_id
from solidwriting.model.ops import DeleteRangeOp, InsertRunsOp, Op, RemoveBlockOp, SetDocumentOp
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import style_at_runs

__all__ = [
    "CitationSource",
    "CitationStyle",
    "CompareDiffEntry",
    "QUICK_TABLE_PRESETS",
    "compare_documents",
    "convert_text_to_table_rows",
    "delete_blank_paragraphs",
    "export_builder_python_code",
    "format_bibliography_entry",
    "format_inline_citation",
    "join_soft_breaks_in_paragraph",
    "make_quick_table",
    "remove_extra_spaces",
    "remove_leading_spaces",
    "rows_to_table_block",
    "sort_paragraphs",
]

CitationStyle = Literal["APA", "MLA", "Chicago", "IEEE"]


def _para_text(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def _replace_para_text(p: Paragraph, new_text: str) -> Paragraph:
    base_style = (
        p.runs[0].style
        if p.runs
        else CharStyle(
            font_family="Calibri",
            font_size_px=14.67,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#000000",
        )
    )
    return replace(p, revision=p.revision + 1, runs=(Run(text=new_text, style=base_style),))


def delete_blank_paragraphs(
    doc: Document, scope_ids: frozenset[str] | None = None
) -> Document:
    """Remove empty/whitespace-only paragraphs (always keeping at least 1 block)."""
    kept = []
    for blk in doc.blocks:
        if isinstance(blk, Paragraph):
            in_scope = scope_ids is None or blk.id in scope_ids
            if in_scope and not _para_text(blk).strip():
                continue
        kept.append(blk)
    if not kept and doc.blocks:
        kept.append(doc.blocks[0])
    return replace(doc, blocks=tuple(kept))


def remove_leading_spaces(
    doc: Document, scope_ids: frozenset[str] | None = None
) -> Document:
    """Strip leading spaces/tabs from paragraphs in scope."""
    out: list[Block] = []
    for blk in doc.blocks:
        if isinstance(blk, Paragraph) and (scope_ids is None or blk.id in scope_ids):
            txt = _para_text(blk)
            stripped = txt.lstrip(" \t")
            out.append(_replace_para_text(blk, stripped) if stripped != txt else blk)
        else:
            out.append(blk)
    return replace(doc, blocks=tuple(out))


def remove_extra_spaces(
    doc: Document, scope_ids: frozenset[str] | None = None
) -> Document:
    """Collapse repeated horizontal spaces inside paragraphs in scope."""
    out: list[Block] = []
    for blk in doc.blocks:
        if isinstance(blk, Paragraph) and (scope_ids is None or blk.id in scope_ids):
            txt = _para_text(blk)
            collapsed = re.sub(r"[ \t]{2,}", " ", txt).strip()
            out.append(_replace_para_text(blk, collapsed) if collapsed != txt else blk)
        else:
            out.append(blk)
    return replace(doc, blocks=tuple(out))


def join_soft_breaks_in_paragraph(p: Paragraph) -> Paragraph:
    """Replace embedded newline/soft-break characters with single spaces."""
    txt = _para_text(p)
    joined = re.sub(r"[\r\n]+", " ", txt)
    return _replace_para_text(p, joined) if joined != txt else p


def sort_paragraphs(
    doc: Document,
    block_ids: tuple[str, ...] | None = None,
    *,
    descending: bool = False,
) -> Document:
    """Sort contiguous or selected paragraphs alphabetically (case-insensitive)."""
    target_set = set(block_ids) if block_ids is not None else None
    indices = [
        i
        for i, b in enumerate(doc.blocks)
        if isinstance(b, Paragraph) and (target_set is None or b.id in target_set)
    ]
    if len(indices) < 2:
        return doc
    selected_paras = [doc.blocks[i] for i in indices]
    sorted_paras = sorted(
        selected_paras,
        key=lambda b: _para_text(b).strip().casefold() if isinstance(b, Paragraph) else "",
        reverse=descending,
    )
    blocks_list = list(doc.blocks)
    for idx, para in zip(indices, sorted_paras, strict=True):
        blocks_list[idx] = para
    return replace(doc, blocks=tuple(blocks_list))


def paragraph_cleanup_transaction(state: EditorState, action: str) -> Transaction | None:
    """Build one undoable edit for a document-wide paragraph operation."""
    doc = state.doc
    selection = state.selection
    ops: list[Op] = []
    if action in ("sort_asc", "sort_desc"):
        sorted_doc = sort_paragraphs(doc, descending=action == "sort_desc")
        if sorted_doc != doc:
            ops.append(SetDocumentOp(doc=sorted_doc))
            if selection is not None and not selection.is_collapsed:
                selection = DocSelection(anchor=selection.focus, focus=selection.focus)
    elif action == "delete_blank":
        cleaned = delete_blank_paragraphs(doc)
        kept_ids = {block.id for block in cleaned.blocks}
        removed_ids = [block.id for block in doc.blocks if block.id not in kept_ids]
        ops.extend(RemoveBlockOp(block_id=block_id) for block_id in removed_ids)
        if selection is not None:
            if selection.focus.block_id in removed_ids:
                selection = None
            elif selection.anchor.block_id in removed_ids:
                selection = DocSelection(anchor=selection.focus, focus=selection.focus)
    elif action in ("remove_leading", "remove_extra"):
        for block in doc.blocks:
            if not isinstance(block, Paragraph):
                continue
            text = _para_text(block)
            matches = re.finditer(
                r"\A[ \t]+" if action == "remove_leading" else r"\A\s+|\s+\Z|[ \t]{2,}",
                text,
            )
            for match in reversed(list(matches)):
                start, end = match.span()
                inside = start > 0 and end < len(text)
                keep_first = inside and text[start] == " "
                ops.append(DeleteRangeOp(block_id=block.id, start=start + keep_first, end=end))
                if inside and not keep_first and (style := style_at_runs(block.runs, start)):
                    ops.append(InsertRunsOp(
                        at=DocPosition(block_id=block.id, offset=start),
                        runs=(Run(text=" ", style=style),),
                    ))
        if selection is not None:
            offset = selection.focus.offset
            for op in ops:
                if isinstance(op, DeleteRangeOp) and op.block_id == selection.focus.block_id:
                    offset -= max(0, min(offset, op.end) - op.start)
                if isinstance(op, InsertRunsOp) and op.at.block_id == selection.focus.block_id:
                    offset += offset > op.at.offset
            focus = replace(selection.focus, offset=offset)
            selection = DocSelection(anchor=focus, focus=focus)
    return tr(ops, selection, "command") if ops else None


def convert_text_to_table_rows(
    text: str, *, delimiter: str = "\t"
) -> tuple[tuple[str, ...], ...]:
    """Split multi-line text into rectangular table cell strings."""
    lines = [ln for ln in text.splitlines() if ln.strip() != ""]
    if not lines:
        return (("",),)
    raw_rows = [tuple(cell.strip() for cell in ln.split(delimiter)) for ln in lines]
    max_cols = max(len(r) for r in raw_rows)
    return tuple(r + ("",) * (max_cols - len(r)) for r in raw_rows)


QUICK_TABLE_PRESETS: dict[str, tuple[tuple[str, ...], ...]] = {
    "tabular_list": (
        ("Item", "Category", "Status"),
        ("Overview", "General", "Draft"),
        ("Deliverables", "Execution", "In Progress"),
        ("Sign-off", "Review", "Pending"),
    ),
    "matrix": (
        ("", "Q1", "Q2", "Q3", "Q4"),
        ("Planned", "100", "120", "140", "160"),
        ("Actual", "98", "125", "138", "165"),
    ),
    "calendar": (
        ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
        ("1", "2", "3", "4", "5", "6", "7"),
        ("8", "9", "10", "11", "12", "13", "14"),
        ("15", "16", "17", "18", "19", "20", "21"),
        ("22", "23", "24", "25", "26", "27", "28"),
    ),
}


def rows_to_table_block(
    rows_data: Sequence[Sequence[str]],
    *,
    header_row: bool = True,
) -> TableBlock:
    """Create a populated :class:`TableBlock` from a 2D sequence of cell strings."""
    normalized_rows = [tuple(str(cell) for cell in row) for row in rows_data] or [("",)]
    num_cols = max(1, max(len(r) for r in normalized_rows))
    col_fracs = tuple(1.0 / num_cols for _ in range(num_cols))
    base_char = CharStyle(
        font_family="Calibri",
        font_size_px=14.67,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    header_char = replace(base_char, bold=True)
    base_para = ParaStyle(
        align="left",
        line_height=1.15,
        space_before_px=0.0,
        space_after_px=2.0,
        indent_first_line_px=0.0,
        indent_left_px=0.0,
    )
    table_rows: list[TableRow] = []
    for r_idx, row_texts in enumerate(normalized_rows):
        padded = tuple(row_texts) + ("",) * (num_cols - len(row_texts))
        cells: list[TableCell] = []
        for txt in padded:
            style = header_char if (header_row and r_idx == 0) else base_char
            p = Paragraph(
                id=fresh_id(),
                revision=0,
                runs=(Run(text=txt, style=style),),
                style=base_para,
            )
            cells.append(TableCell(id=fresh_id(), blocks=(p,)))
        table_rows.append(
            TableRow(
                cells=tuple(cells),
                props=RowProps(repeat_header=True) if (header_row and r_idx == 0) else None,
            )
        )
    return TableBlock(
        id=fresh_id(),
        revision=0,
        rows=tuple(table_rows),
        col_fractions=col_fracs,
    )


def make_quick_table(preset: str) -> TableBlock:
    """Create a populated :class:`TableBlock` from a named Quick Table preset."""
    rows_data = QUICK_TABLE_PRESETS.get(preset, QUICK_TABLE_PRESETS["tabular_list"])
    return rows_to_table_block(rows_data, header_row=True)


@dataclass(frozen=True, slots=True)
class CitationSource:
    """A bibliographic source for Citations & Bibliography."""

    tag: str
    author: str
    title: str
    year: str
    publisher: str = ""
    city: str = ""


def format_inline_citation(
    source: CitationSource,
    style: CitationStyle = "APA",
    *,
    index: int = 1,
) -> str:
    """Format an inline citation string in APA, MLA, Chicago, or IEEE style."""
    surname = source.author.split(",")[0].split()[-1] if source.author.strip() else "Anon"
    if style == "IEEE":
        return f"[{index}]"
    if style == "MLA":
        return f"({surname})"
    if style == "Chicago":
        return f"({surname} {source.year})"
    return f"({surname}, {source.year})"


def format_bibliography_entry(
    source: CitationSource,
    style: CitationStyle = "APA",
    *,
    index: int = 1,
) -> str:
    """Format a full bibliography line in APA, MLA, Chicago, or IEEE style."""
    pub = f" {source.publisher}." if source.publisher else ""
    if style == "IEEE":
        return f'[{index}] {source.author}, "{source.title},"{pub} {source.year}.'

    def _sentence(text: str) -> str:
        value = text.strip()
        if not value:
            return ""
        return value if value[-1] in ".!?" else value + "."

    if style == "MLA":
        parts = [_sentence(source.author), _sentence(source.title)]
        if source.publisher:
            parts.append(_sentence(source.publisher))
        parts.append(_sentence(source.year))
        return " ".join(part for part in parts if part)
    if style == "Chicago":
        parts = [_sentence(source.author), _sentence(source.year), _sentence(source.title)]
        if source.publisher:
            parts.append(_sentence(source.publisher))
        return " ".join(part for part in parts if part)
    return f"{source.author} ({source.year}). {source.title}.{pub}"


@dataclass(frozen=True, slots=True)
class CompareDiffEntry:
    """One redline difference between an original and revised document."""

    kind: Literal["equal", "insert", "delete", "replace"]
    original_text: str
    revised_text: str


def compare_documents(original: Document, revised: Document) -> tuple[CompareDiffEntry, ...]:
    """Produce a paragraph-level redline diff between ``original`` and ``revised``."""
    orig_lines = [_para_text(b) for b in original.blocks if isinstance(b, Paragraph)]
    rev_lines = [_para_text(b) for b in revised.blocks if isinstance(b, Paragraph)]
    matcher = difflib.SequenceMatcher(a=orig_lines, b=rev_lines)
    out: list[CompareDiffEntry] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for ln in orig_lines[i1:i2]:
                out.append(CompareDiffEntry("equal", ln, ln))
        elif tag == "delete":
            for ln in orig_lines[i1:i2]:
                out.append(CompareDiffEntry("delete", ln, ""))
        elif tag == "insert":
            for ln in rev_lines[j1:j2]:
                out.append(CompareDiffEntry("insert", "", ln))
        elif tag == "replace":
            out.append(
                CompareDiffEntry(
                    "replace",
                    "\n".join(orig_lines[i1:i2]),
                    "\n".join(rev_lines[j1:j2]),
                )
            )
    return tuple(out)


def export_builder_python_code(doc: Document) -> str:
    """Generate executable Python code reconstructing ``doc`` via SolidWriting's builder."""
    lines: list[str] = [
        '"""Auto-generated SolidWriting document builder script."""',
        "",
        "from solidwriting.formats.builder import DocumentBuilder",
        "",
        "",
        "def build_document():",
        "    b = DocumentBuilder()",
    ]
    for blk in doc.blocks:
        if isinstance(blk, Paragraph):
            txt = _para_text(blk)
            lines.append(f"    b.add_paragraph({txt!r})")
        elif isinstance(blk, TableBlock):
            rows_repr = [
                [
                    _para_text(c.blocks[0])
                    if c.blocks and isinstance(c.blocks[0], Paragraph)
                    else ""
                    for c in row.cells
                ]
                for row in blk.rows
            ]
            lines.append(f"    b.add_table({rows_repr!r})")
    lines.append("    return b.build()")
    lines.append("")
    return "\n".join(lines)
