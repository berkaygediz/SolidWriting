# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Structural document diff, Track Changes (w:ins/w:del) builder, and 3-way merge."""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from solidwriting.model.change import UserInfo
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    Paragraph,
    ParaStyle,
    RevisionDef,
    Run,
    TableBlock,
)
from solidwriting.model.ids import fresh_id
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import ReviewAnchor, ReviewLayer, Suggestion
from solidwriting.model.text import text_of_runs

__all__ = [
    "BlockDiff",
    "ConflictStrategy",
    "DiffSummary",
    "DocumentDiff",
    "FormatChange",
    "MergeConflict",
    "TableCellDiff",
    "TextSpanDiff",
    "ThreeWayMergeResult",
    "build_tracked_changes_document",
    "diff_documents",
    "merge_three_way",
]

DiffKind = Literal["equal", "insert", "delete", "modify"]
SpanKind = Literal["equal", "insert", "delete"]
ConflictStrategy = Literal["mark", "ours", "theirs"]

_TOKEN_RE = re.compile(r"\S+|\s+")

_TRACKED_CHAR_ATTRS: tuple[str, ...] = (
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "font_family",
    "font_size_px",
    "color",
    "small_caps",
    "caps",
    "highlight_color",
    "kerning_min_px",
    "ligatures",
)

_TRACKED_PARA_ATTRS: tuple[str, ...] = (
    "align",
    "named_style",
    "indent_left_px",
    "indent_first_line_px",
    "space_before_px",
    "space_after_px",
)


@dataclass(frozen=True, slots=True)
class TextSpanDiff:
    kind: SpanKind
    text: str


@dataclass(frozen=True, slots=True)
class FormatChange:
    scope: Literal["paragraph", "run"]
    attribute: str
    before: Any
    after: Any


@dataclass(frozen=True, slots=True)
class TableCellDiff:
    row: int
    col: int
    kind: DiffKind
    before_text: str
    after_text: str
    spans: tuple[TextSpanDiff, ...] = ()


@dataclass(frozen=True, slots=True)
class BlockDiff:
    kind: DiffKind
    block_kind: str
    base_index: int | None
    revised_index: int | None
    base_block_id: str | None = None
    revised_block_id: str | None = None
    before_text: str = ""
    after_text: str = ""
    spans: tuple[TextSpanDiff, ...] = ()
    format_changes: tuple[FormatChange, ...] = ()
    cell_diffs: tuple[TableCellDiff, ...] = ()


@dataclass(frozen=True, slots=True)
class DiffSummary:
    equal_blocks: int
    inserted_blocks: int
    deleted_blocks: int
    modified_blocks: int
    word_insertions: int
    word_deletions: int
    format_changes: int
    table_cell_changes: int

    @property
    def identical(self) -> bool:
        return (
            self.inserted_blocks == 0
            and self.deleted_blocks == 0
            and self.modified_blocks == 0
        )


@dataclass(frozen=True, slots=True)
class DocumentDiff:
    blocks: tuple[BlockDiff, ...]
    summary: DiffSummary

    @property
    def identical(self) -> bool:
        return self.summary.identical

    def to_dict(self) -> dict[str, Any]:
        return {
            "identical": self.identical,
            "summary": {
                "equal_blocks": self.summary.equal_blocks,
                "inserted_blocks": self.summary.inserted_blocks,
                "deleted_blocks": self.summary.deleted_blocks,
                "modified_blocks": self.summary.modified_blocks,
                "word_insertions": self.summary.word_insertions,
                "word_deletions": self.summary.word_deletions,
                "format_changes": self.summary.format_changes,
                "table_cell_changes": self.summary.table_cell_changes,
            },
            "blocks": [
                {
                    "kind": b.kind,
                    "block_kind": b.block_kind,
                    "base_index": b.base_index,
                    "revised_index": b.revised_index,
                    "base_block_id": b.base_block_id,
                    "revised_block_id": b.revised_block_id,
                    "before_text": b.before_text,
                    "after_text": b.after_text,
                    "spans": [{"kind": s.kind, "text": s.text} for s in b.spans],
                    "format_changes": [
                        {
                            "scope": f.scope,
                            "attribute": f.attribute,
                            "before": f.before,
                            "after": f.after,
                        }
                        for f in b.format_changes
                    ],
                    "cell_diffs": [
                        {
                            "row": c.row,
                            "col": c.col,
                            "kind": c.kind,
                            "before_text": c.before_text,
                            "after_text": c.after_text,
                        }
                        for c in b.cell_diffs
                    ],
                }
                for b in self.blocks
                if b.kind != "equal"
            ],
        }

    def to_markdown(self) -> str:
        if self.identical:
            return "No differences found.\n"
        lines: list[str] = [
            "## Document Diff Summary",
            (
                f"- Blocks: +{self.summary.inserted_blocks} / "
                f"-{self.summary.deleted_blocks} / "
                f"~{self.summary.modified_blocks} "
                f"({self.summary.equal_blocks} unchanged)"
            ),
            (
                f"- Words: +{self.summary.word_insertions} / "
                f"-{self.summary.word_deletions}"
            ),
            (
                f"- Format changes: {self.summary.format_changes}, "
                f"Table cell changes: {self.summary.table_cell_changes}"
            ),
            "",
        ]
        for b in self.blocks:
            if b.kind == "equal":
                continue
            if b.kind == "insert":
                lines.append(f"- **[+]** `{b.block_kind}`: {b.after_text}")
            elif b.kind == "delete":
                lines.append(f"- **[-]** `{b.block_kind}`: ~~{b.before_text}~~")
            elif b.block_kind == "table":
                lines.append(f"- **[~]** `table` ({len(b.cell_diffs)} cell change(s)):")
                for c in b.cell_diffs:
                    lines.append(
                        f"  - R{c.row + 1}C{c.col + 1} ({c.kind}): "
                        f"`{c.before_text}` -> `{c.after_text}`"
                    )
            else:
                rendered: list[str] = []
                for span in b.spans:
                    if span.kind == "equal":
                        rendered.append(span.text)
                    elif span.kind == "insert":
                        rendered.append(f"**{{+{span.text}+}}**")
                    else:
                        rendered.append(f"~~{{-{span.text}-}}~~")
                lines.append(f"- **[~]** `paragraph`: {''.join(rendered)}")
                for fc in b.format_changes:
                    lines.append(
                        f"  - format ({fc.scope}.{fc.attribute}): {fc.before!r} -> {fc.after!r}"
                    )
        return "\n".join(lines) + "\n"


def _block_text(block: Block) -> str:
    if isinstance(block, Paragraph):
        return text_of_runs(block.runs)
    if isinstance(block, TableBlock):
        rows = []
        for row in block.rows:
            cells = []
            for cell in row.cells:
                cells.append(" ".join(_block_text(cb) for cb in cell.blocks))
            rows.append(" | ".join(cells))
        return "\n".join(rows)
    return f"<{block.kind}:{block.id}>"


def _block_signature(block: Block) -> str:
    if isinstance(block, Paragraph):
        return f"p:{text_of_runs(block.runs)}"
    if isinstance(block, TableBlock):
        return f"t:{_block_text(block)}"
    return f"{block.kind}:{block.id}"


def _diff_text_spans(before: str, after: str) -> tuple[TextSpanDiff, ...]:
    if before == after:
        return (TextSpanDiff("equal", before),) if before else ()
    a_tokens = _TOKEN_RE.findall(before)
    b_tokens = _TOKEN_RE.findall(after)
    sm = difflib.SequenceMatcher(a=a_tokens, b=b_tokens, autojunk=False)
    spans: list[TextSpanDiff] = []

    def _push(kind: SpanKind, piece: str) -> None:
        if not piece:
            return
        if spans and spans[-1].kind == kind:
            spans[-1] = TextSpanDiff(kind, spans[-1].text + piece)
        else:
            spans.append(TextSpanDiff(kind, piece))

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            _push("equal", "".join(a_tokens[i1:i2]))
        elif tag == "delete":
            _push("delete", "".join(a_tokens[i1:i2]))
        elif tag == "insert":
            _push("insert", "".join(b_tokens[j1:j2]))
        elif tag == "replace":
            _push("delete", "".join(a_tokens[i1:i2]))
            _push("insert", "".join(b_tokens[j1:j2]))
    return tuple(spans)


def _count_words(text: str) -> int:
    return len(text.split())


def _dominant_char_style(p: Paragraph) -> CharStyle:
    for r in p.runs:
        if r.text:
            return r.style
    return p.runs[0].style if p.runs else DEFAULT_CHAR_STYLE


def _diff_paragraph_formats(base: Paragraph, revised: Paragraph) -> tuple[FormatChange, ...]:
    changes: list[FormatChange] = []
    for attr in _TRACKED_PARA_ATTRS:
        v1 = getattr(base.style, attr, None)
        v2 = getattr(revised.style, attr, None)
        if v1 != v2:
            changes.append(FormatChange("paragraph", attr, v1, v2))
    cs1 = _dominant_char_style(base)
    cs2 = _dominant_char_style(revised)
    for attr in _TRACKED_CHAR_ATTRS:
        v1 = getattr(cs1, attr, None)
        v2 = getattr(cs2, attr, None)
        if v1 != v2:
            changes.append(FormatChange("run", attr, v1, v2))
    return tuple(changes)


def _diff_tables(base: TableBlock, revised: TableBlock) -> tuple[TableCellDiff, ...]:
    max_rows = max(len(base.rows), len(revised.rows))
    diffs: list[TableCellDiff] = []
    for r in range(max_rows):
        b_row = base.rows[r] if r < len(base.rows) else None
        v_row = revised.rows[r] if r < len(revised.rows) else None
        max_cols = max(
            len(b_row.cells) if b_row else 0,
            len(v_row.cells) if v_row else 0,
        )
        for c in range(max_cols):
            b_cell = b_row.cells[c] if b_row and c < len(b_row.cells) else None
            v_cell = v_row.cells[c] if v_row and c < len(v_row.cells) else None
            b_txt = " ".join(_block_text(cb) for cb in b_cell.blocks) if b_cell else ""
            v_txt = " ".join(_block_text(cb) for cb in v_cell.blocks) if v_cell else ""
            if b_cell is None and v_cell is not None:
                diffs.append(
                    TableCellDiff(r, c, "insert", "", v_txt, _diff_text_spans("", v_txt))
                )
            elif b_cell is not None and v_cell is None:
                diffs.append(
                    TableCellDiff(r, c, "delete", b_txt, "", _diff_text_spans(b_txt, ""))
                )
            elif b_txt != v_txt:
                diffs.append(
                    TableCellDiff(
                        r, c, "modify", b_txt, v_txt, _diff_text_spans(b_txt, v_txt)
                    )
                )
    return tuple(diffs)


def diff_documents(base: Document, revised: Document) -> DocumentDiff:
    """Compute a structural diff between ``base`` and ``revised`` documents."""
    base_blocks = base.blocks
    rev_blocks = revised.blocks
    a_sigs = [_block_signature(b) for b in base_blocks]
    b_sigs = [_block_signature(b) for b in rev_blocks]
    sm = difflib.SequenceMatcher(a=a_sigs, b=b_sigs, autojunk=False)

    out: list[BlockDiff] = []
    equal_blocks = inserted_blocks = deleted_blocks = modified_blocks = 0
    word_ins = word_del = format_changes = table_cell_changes = 0

    def _compare_pair(bi: int, ri: int) -> None:
        nonlocal equal_blocks, modified_blocks, word_ins, word_del
        nonlocal format_changes, table_cell_changes
        b_blk = base_blocks[bi]
        r_blk = rev_blocks[ri]
        if isinstance(b_blk, Paragraph) and isinstance(r_blk, Paragraph):
            bt = text_of_runs(b_blk.runs)
            rt = text_of_runs(r_blk.runs)
            spans = _diff_text_spans(bt, rt)
            fmts = _diff_paragraph_formats(b_blk, r_blk)
            if bt == rt and not fmts:
                equal_blocks += 1
                out.append(
                    BlockDiff(
                        kind="equal",
                        block_kind="paragraph",
                        base_index=bi,
                        revised_index=ri,
                        base_block_id=b_blk.id,
                        revised_block_id=r_blk.id,
                        before_text=bt,
                        after_text=rt,
                        spans=spans,
                    )
                )
            else:
                modified_blocks += 1
                for s in spans:
                    if s.kind == "insert":
                        word_ins += _count_words(s.text)
                    elif s.kind == "delete":
                        word_del += _count_words(s.text)
                format_changes += len(fmts)
                out.append(
                    BlockDiff(
                        kind="modify",
                        block_kind="paragraph",
                        base_index=bi,
                        revised_index=ri,
                        base_block_id=b_blk.id,
                        revised_block_id=r_blk.id,
                        before_text=bt,
                        after_text=rt,
                        spans=spans,
                        format_changes=fmts,
                    )
                )
        elif isinstance(b_blk, TableBlock) and isinstance(r_blk, TableBlock):
            cdiffs = _diff_tables(b_blk, r_blk)
            if not cdiffs:
                equal_blocks += 1
                out.append(
                    BlockDiff(
                        kind="equal",
                        block_kind="table",
                        base_index=bi,
                        revised_index=ri,
                        base_block_id=b_blk.id,
                        revised_block_id=r_blk.id,
                    )
                )
            else:
                modified_blocks += 1
                table_cell_changes += len(cdiffs)
                for cd in cdiffs:
                    for s in cd.spans:
                        if s.kind == "insert":
                            word_ins += _count_words(s.text)
                        elif s.kind == "delete":
                            word_del += _count_words(s.text)
                out.append(
                    BlockDiff(
                        kind="modify",
                        block_kind="table",
                        base_index=bi,
                        revised_index=ri,
                        base_block_id=b_blk.id,
                        revised_block_id=r_blk.id,
                        before_text=_block_text(b_blk),
                        after_text=_block_text(r_blk),
                        cell_diffs=cdiffs,
                    )
                )
        else:
            bt = _block_text(b_blk)
            rt = _block_text(r_blk)
            if b_blk.kind == r_blk.kind and bt == rt:
                equal_blocks += 1
                out.append(
                    BlockDiff(
                        kind="equal",
                        block_kind=b_blk.kind,
                        base_index=bi,
                        revised_index=ri,
                        base_block_id=b_blk.id,
                        revised_block_id=r_blk.id,
                        before_text=bt,
                        after_text=rt,
                    )
                )
            else:
                modified_blocks += 1
                word_del += _count_words(bt)
                word_ins += _count_words(rt)
                out.append(
                    BlockDiff(
                        kind="modify",
                        block_kind=r_blk.kind,
                        base_index=bi,
                        revised_index=ri,
                        base_block_id=b_blk.id,
                        revised_block_id=r_blk.id,
                        before_text=bt,
                        after_text=rt,
                        spans=_diff_text_spans(bt, rt),
                    )
                )

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                _compare_pair(i1 + offset, j1 + offset)
        elif tag == "delete":
            for bi in range(i1, i2):
                deleted_blocks += 1
                bt = _block_text(base_blocks[bi])
                word_del += _count_words(bt)
                out.append(
                    BlockDiff(
                        kind="delete",
                        block_kind=base_blocks[bi].kind,
                        base_index=bi,
                        revised_index=None,
                        base_block_id=base_blocks[bi].id,
                        before_text=bt,
                        spans=(TextSpanDiff("delete", bt),) if bt else (),
                    )
                )
        elif tag == "insert":
            for ri in range(j1, j2):
                inserted_blocks += 1
                rt = _block_text(rev_blocks[ri])
                word_ins += _count_words(rt)
                out.append(
                    BlockDiff(
                        kind="insert",
                        block_kind=rev_blocks[ri].kind,
                        base_index=None,
                        revised_index=ri,
                        revised_block_id=rev_blocks[ri].id,
                        after_text=rt,
                        spans=(TextSpanDiff("insert", rt),) if rt else (),
                    )
                )
        elif tag == "replace":
            paired = min(i2 - i1, j2 - j1)
            for offset in range(paired):
                b_blk = base_blocks[i1 + offset]
                r_blk = rev_blocks[j1 + offset]
                if b_blk.kind == r_blk.kind:
                    _compare_pair(i1 + offset, j1 + offset)
                else:
                    deleted_blocks += 1
                    inserted_blocks += 1
                    bt = _block_text(b_blk)
                    rt = _block_text(r_blk)
                    word_del += _count_words(bt)
                    word_ins += _count_words(rt)
                    out.append(
                        BlockDiff(
                            kind="delete",
                            block_kind=b_blk.kind,
                            base_index=i1 + offset,
                            revised_index=None,
                            base_block_id=b_blk.id,
                            before_text=bt,
                            spans=(TextSpanDiff("delete", bt),) if bt else (),
                        )
                    )
                    out.append(
                        BlockDiff(
                            kind="insert",
                            block_kind=r_blk.kind,
                            base_index=None,
                            revised_index=j1 + offset,
                            revised_block_id=r_blk.id,
                            after_text=rt,
                            spans=(TextSpanDiff("insert", rt),) if rt else (),
                        )
                    )
            for bi in range(i1 + paired, i2):
                deleted_blocks += 1
                bt = _block_text(base_blocks[bi])
                word_del += _count_words(bt)
                out.append(
                    BlockDiff(
                        kind="delete",
                        block_kind=base_blocks[bi].kind,
                        base_index=bi,
                        revised_index=None,
                        base_block_id=base_blocks[bi].id,
                        before_text=bt,
                        spans=(TextSpanDiff("delete", bt),) if bt else (),
                    )
                )
            for ri in range(j1 + paired, j2):
                inserted_blocks += 1
                rt = _block_text(rev_blocks[ri])
                word_ins += _count_words(rt)
                out.append(
                    BlockDiff(
                        kind="insert",
                        block_kind=rev_blocks[ri].kind,
                        base_index=None,
                        revised_index=ri,
                        revised_block_id=rev_blocks[ri].id,
                        after_text=rt,
                        spans=(TextSpanDiff("insert", rt),) if rt else (),
                    )
                )

    return DocumentDiff(
        blocks=tuple(out),
        summary=DiffSummary(
            equal_blocks=equal_blocks,
            inserted_blocks=inserted_blocks,
            deleted_blocks=deleted_blocks,
            modified_blocks=modified_blocks,
            word_insertions=word_ins,
            word_deletions=word_del,
            format_changes=format_changes,
            table_cell_changes=table_cell_changes,
        ),
    )


def build_tracked_changes_document(
    base: Document,
    revised: Document,
    *,
    author: str = "SolidWriting",
    date: str | None = None,
) -> tuple[Document, ReviewLayer]:
    """Produce a merged document carrying OOXML Track Changes (``w:ins``/``w:del``)
    and a matching :class:`ReviewLayer` of :class:`Suggestion` records.
    """
    diff = diff_documents(base, revised)
    iso_date = date or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    user = UserInfo(id="diff", first_name=author)

    blocks_out: list[Block] = []
    revisions: dict[str, RevisionDef] = {}
    suggestions: dict[str, Suggestion] = {}
    rev_counter = 1

    def _next_rev_id() -> str:
        nonlocal rev_counter
        rid = str(rev_counter)
        rev_counter += 1
        return rid

    def _record_insert(block_id: str, start_off: int, end_off: int, text: str) -> None:
        if not text:
            return
        start = DocPosition(block_id, start_off)
        end = DocPosition(block_id, end_off)
        revisions[_next_rev_id()] = RevisionDef(
            kind="ins",
            author=author,
            date=iso_date,
            text=text,
            start=start,
            end=end,
        )
        sid = fresh_id()
        suggestions[sid] = Suggestion(
            id=sid,
            kind="insert",
            anchor=ReviewAnchor(start=start, end=end),
            author=user,
            created_at=now_ms,
        )

    def _record_delete(block_id: str, offset: int, text: str) -> None:
        if not text:
            return
        pt = DocPosition(block_id, offset)
        revisions[_next_rev_id()] = RevisionDef(
            kind="del",
            author=author,
            date=iso_date,
            text=text,
            start=pt,
            end=pt,
        )
        sid = fresh_id()
        suggestions[sid] = Suggestion(
            id=sid,
            kind="delete",
            anchor=ReviewAnchor(start=pt, end=pt),
            author=user,
            created_at=now_ms,
        )

    def _apply_paragraph_spans(p: Paragraph, spans: tuple[TextSpanDiff, ...]) -> Paragraph:
        base_cs = _dominant_char_style(p)
        live_runs: list[Run] = []
        cursor = 0
        for span in spans:
            if span.kind == "equal":
                live_runs.append(Run(text=span.text, style=base_cs))
                cursor += len(span.text)
            elif span.kind == "insert":
                start_off = cursor
                live_runs.append(Run(text=span.text, style=base_cs))
                cursor += len(span.text)
                _record_insert(p.id, start_off, cursor, span.text)
            elif span.kind == "delete":
                _record_delete(p.id, cursor, span.text)
        if not live_runs:
            live_runs.append(Run(text="", style=base_cs))
        return replace(p, runs=tuple(live_runs))

    def _mark_table_inserted(table: TableBlock) -> TableBlock:
        for row in table.rows:
            for cell in row.cells:
                for cb in cell.blocks:
                    if isinstance(cb, Paragraph):
                        txt = text_of_runs(cb.runs)
                        if txt:
                            _record_insert(cb.id, 0, len(txt), txt)
        return table

    def _mark_table_deleted(table: TableBlock) -> TableBlock:
        new_rows = []
        for row in table.rows:
            new_cells = []
            for cell in row.cells:
                new_blocks: list[Block] = []
                for cb in cell.blocks:
                    if isinstance(cb, Paragraph):
                        txt = text_of_runs(cb.runs)
                        pid = fresh_id()
                        base_cs = _dominant_char_style(cb)
                        new_blocks.append(
                            Paragraph(
                                id=pid,
                                runs=(Run(text="", style=base_cs),),
                                style=cb.style,
                                revision=0,
                            )
                        )
                        if txt:
                            _record_delete(pid, 0, txt)
                    else:
                        new_blocks.append(cb)
                new_cells.append(replace(cell, blocks=tuple(new_blocks)))
            new_rows.append(replace(row, cells=tuple(new_cells)))
        return replace(table, rows=tuple(new_rows))

    def _mark_table_modified(
        r_table: TableBlock, cell_diffs: tuple[TableCellDiff, ...]
    ) -> TableBlock:
        by_coord = {(cd.row, cd.col): cd for cd in cell_diffs}
        new_rows = []
        for r_idx, row in enumerate(r_table.rows):
            new_cells = []
            for c_idx, cell in enumerate(row.cells):
                cd = by_coord.get((r_idx, c_idx))
                if cd is None:
                    new_cells.append(cell)
                    continue
                if cd.kind == "insert":
                    for cb in cell.blocks:
                        if isinstance(cb, Paragraph):
                            txt = text_of_runs(cb.runs)
                            if txt:
                                _record_insert(cb.id, 0, len(txt), txt)
                    new_cells.append(cell)
                    continue
                if cd.kind == "modify":
                    first_para_idx = next(
                        (i for i, cb in enumerate(cell.blocks) if isinstance(cb, Paragraph)),
                        None,
                    )
                    if first_para_idx is not None:
                        target_p = cell.blocks[first_para_idx]
                        assert isinstance(target_p, Paragraph)
                        updated_p = _apply_paragraph_spans(target_p, cd.spans)
                        new_blocks = list(cell.blocks)
                        new_blocks[first_para_idx] = updated_p
                        new_cells.append(replace(cell, blocks=tuple(new_blocks)))
                        continue
                new_cells.append(cell)
            new_rows.append(replace(row, cells=tuple(new_cells)))
        return replace(r_table, rows=tuple(new_rows))

    for bd in diff.blocks:
        if bd.kind == "equal":
            assert bd.revised_index is not None
            blocks_out.append(revised.blocks[bd.revised_index])
            continue

        if bd.kind == "insert":
            assert bd.revised_index is not None
            r_blk = revised.blocks[bd.revised_index]
            if isinstance(r_blk, Paragraph):
                blocks_out.append(r_blk)
                r_text = text_of_runs(r_blk.runs)
                if r_text:
                    _record_insert(r_blk.id, 0, len(r_text), r_text)
            elif isinstance(r_blk, TableBlock):
                blocks_out.append(_mark_table_inserted(r_blk))
            else:
                blocks_out.append(r_blk)
            continue

        if bd.kind == "delete":
            assert bd.base_index is not None
            b_blk = base.blocks[bd.base_index]
            if isinstance(b_blk, Paragraph):
                b_text = text_of_runs(b_blk.runs)
                pid = fresh_id()
                base_cs = _dominant_char_style(b_blk)
                # Keep an empty carrier paragraph for the point deletion marker
                # so OOXML emits <w:del><w:r><w:delText>...</w:delText></w:r></w:del>.
                blocks_out.append(
                    Paragraph(
                        id=pid,
                        runs=(Run(text="", style=base_cs),),
                        style=b_blk.style,
                        revision=0,
                    )
                )
                if b_text:
                    _record_delete(pid, 0, b_text)
            elif isinstance(b_blk, TableBlock):
                blocks_out.append(_mark_table_deleted(b_blk))
            else:
                blocks_out.append(b_blk)
            continue

        # bd.kind == "modify"
        assert bd.revised_index is not None
        r_blk = revised.blocks[bd.revised_index]
        if isinstance(r_blk, Paragraph):
            blocks_out.append(_apply_paragraph_spans(r_blk, bd.spans))
        elif isinstance(r_blk, TableBlock):
            blocks_out.append(_mark_table_modified(r_blk, bd.cell_diffs))
        else:
            blocks_out.append(r_blk)

    merged_doc = replace(
        revised,
        blocks=tuple(blocks_out),
        revisions=revisions if revisions else None,
    )
    return merged_doc, ReviewLayer(
        doc_id=fresh_id(),
        base_version=0,
        suggestions=tuple(suggestions.values()),
        threads=(),
    )


# ---------------------------------------------------------------------------
# 3-Way Document Merge


@dataclass(frozen=True, slots=True)
class MergeConflict:
    block_index: int
    base_text: str
    ours_text: str
    theirs_text: str
    resolution: ConflictStrategy


@dataclass(frozen=True, slots=True)
class ThreeWayMergeResult:
    doc: Document
    conflicts: tuple[MergeConflict, ...]
    ours_changes: int
    theirs_changes: int
    auto_resolved: int

    @property
    def has_conflicts(self) -> bool:
        return len(self.conflicts) > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "has_conflicts": self.has_conflicts,
            "ours_changes": self.ours_changes,
            "theirs_changes": self.theirs_changes,
            "auto_resolved": self.auto_resolved,
            "conflicts": [
                {
                    "block_index": c.block_index,
                    "base_text": c.base_text,
                    "ours_text": c.ours_text,
                    "theirs_text": c.theirs_text,
                    "resolution": c.resolution,
                }
                for c in self.conflicts
            ],
        }


def _block_eq(a: Block, b: Block) -> bool:
    return _block_signature(a) == _block_signature(b)


def _conflict_paragraph(
    ours_text: str,
    theirs_text: str,
    author_ours: str,
    author_theirs: str,
    style: ParaStyle,
    char_style: CharStyle,
) -> Paragraph:
    marker_text = (
        f"<<<<<<< {author_ours}\n"
        f"{ours_text}\n"
        f"=======\n"
        f"{theirs_text}\n"
        f">>>>>>> {author_theirs}"
    )
    return Paragraph(
        id=fresh_id(),
        runs=(Run(text=marker_text, style=char_style),),
        style=style,
        revision=0,
    )


def _align_to_base(
    base: Sequence[Block], branch: Sequence[Block]
) -> dict[int, tuple[str, tuple[Block, ...]]]:
    """Map each base block index to how ``branch`` transformed it (plus leading inserts at -1)."""
    a_sigs = [_block_signature(b) for b in base]
    b_sigs = [_block_signature(b) for b in branch]
    sm = difflib.SequenceMatcher(a=a_sigs, b=b_sigs, autojunk=False)
    mapping: dict[int, tuple[str, tuple[Block, ...]]] = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                mapping[i1 + k] = ("equal", (branch[j1 + k],))
        elif tag == "delete":
            for bi in range(i1, i2):
                mapping[bi] = ("delete", ())
        elif tag == "replace":
            paired = min(i2 - i1, j2 - j1)
            for k in range(paired):
                mapping[i1 + k] = ("replace", (branch[j1 + k],))
            for bi in range(i1 + paired, i2):
                mapping[bi] = ("delete", ())
            if j1 + paired < j2:
                anchor = i2 - 1 if i2 > 0 else -1
                prev_tag, prev_blks = mapping.get(anchor, ("equal", ()))
                mapping[anchor] = (prev_tag, (*prev_blks, *branch[j1 + paired : j2]))
        elif tag == "insert":
            anchor = i1 - 1
            prev_tag, prev_blks = mapping.get(anchor, ("equal", ()))
            mapping[anchor] = (prev_tag, (*prev_blks, *branch[j1:j2]))
    return mapping


def merge_three_way(
    base: Document,
    ours: Document,
    theirs: Document,
    *,
    conflict_strategy: ConflictStrategy = "mark",
    author_ours: str = "Ours",
    author_theirs: str = "Theirs",
) -> ThreeWayMergeResult:
    """Three-way block-level merge of ``ours`` and ``theirs`` against common ``base``."""
    ours_map = _align_to_base(base.blocks, ours.blocks)
    theirs_map = _align_to_base(base.blocks, theirs.blocks)

    merged_blocks: list[Block] = []
    conflicts: list[MergeConflict] = []
    ours_changes = theirs_changes = auto_resolved = 0

    def _sigs(blks: Sequence[Block]) -> tuple[str, ...]:
        return tuple(_block_signature(b) for b in blks)

    # Leading insertions before base index 0.
    _, lead_o = ours_map.get(-1, ("equal", ()))
    _, lead_t = theirs_map.get(-1, ("equal", ()))
    if lead_o and not lead_t:
        merged_blocks.extend(lead_o)
        ours_changes += len(lead_o)
    elif lead_t and not lead_o:
        merged_blocks.extend(lead_t)
        theirs_changes += len(lead_t)
    elif lead_o and lead_t:
        if _sigs(lead_o) == _sigs(lead_t):
            merged_blocks.extend(lead_o)
            auto_resolved += 1
        else:
            merged_blocks.extend(lead_o)
            merged_blocks.extend(lead_t)
            ours_changes += len(lead_o)
            theirs_changes += len(lead_t)

    for bi, b_blk in enumerate(base.blocks):
        o_tag, o_blks = ours_map.get(bi, ("equal", (b_blk,)))
        t_tag, t_blks = theirs_map.get(bi, ("equal", (b_blk,)))
        o_changed = o_tag != "equal" or _sigs(o_blks) != (_block_signature(b_blk),)
        t_changed = t_tag != "equal" or _sigs(t_blks) != (_block_signature(b_blk),)

        if not o_changed and not t_changed:
            merged_blocks.append(b_blk)
        elif o_changed and not t_changed:
            merged_blocks.extend(o_blks)
            ours_changes += 1
        elif t_changed and not o_changed:
            merged_blocks.extend(t_blks)
            theirs_changes += 1
        elif _sigs(o_blks) == _sigs(t_blks):
            merged_blocks.extend(o_blks)
            auto_resolved += 1
        else:
            o_txt = "\n".join(_block_text(x) for x in o_blks)
            t_txt = "\n".join(_block_text(x) for x in t_blks)
            conflicts.append(
                MergeConflict(
                    block_index=bi,
                    base_text=_block_text(b_blk),
                    ours_text=o_txt,
                    theirs_text=t_txt,
                    resolution=conflict_strategy,
                )
            )
            if conflict_strategy == "ours":
                merged_blocks.extend(o_blks)
            elif conflict_strategy == "theirs":
                merged_blocks.extend(t_blks)
            else:
                p_style = b_blk.style if isinstance(b_blk, Paragraph) else DEFAULT_PARA_STYLE
                c_style = (
                    _dominant_char_style(b_blk)
                    if isinstance(b_blk, Paragraph)
                    else DEFAULT_CHAR_STYLE
                )
                merged_blocks.append(
                    _conflict_paragraph(
                        o_txt, t_txt, author_ours, author_theirs, p_style, c_style
                    )
                )

    if not merged_blocks:
        merged_blocks.append(
            Paragraph(
                id=fresh_id(),
                runs=(Run(text="", style=DEFAULT_CHAR_STYLE),),
                style=DEFAULT_PARA_STYLE,
                revision=0,
            )
        )

    merged_doc = replace(ours, blocks=tuple(merged_blocks))
    return ThreeWayMergeResult(
        doc=merged_doc,
        conflicts=tuple(conflicts),
        ours_changes=ours_changes,
        theirs_changes=theirs_changes,
        auto_resolved=auto_resolved,
    )
