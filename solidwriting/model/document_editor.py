# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stateful editing facade over the immutable document model."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, Self

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    BandContainer,
    Block,
    CharStyle,
    Document,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    TableCell,
    TableRow,
)
from solidwriting.model.ids import fresh_id
from solidwriting.model.merge import (
    MergeOptions,
    MergeResult,
    fold_registries,
    merge_documents,
    reconcile_source,
)
from solidwriting.model.missing import is_missing
from solidwriting.model.ops import (
    DeleteRangeOp,
    InsertBlockOp,
    InsertTableRowOp,
    InsertTextOp,
    Op,
    RemoveBlockOp,
    RemoveTableColumnOp,
    SetDocumentOp,
    SetParaStyleOp,
    SetRunsOp,
    SetSdtPropsOp,
    SetSectionBandOp,
    apply_op,
    apply_style_patch_to_runs,
    container_of,
    grid_column_count,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.query import (
    BlockContext,
    ParagraphMatch,
    find_paragraphs,
    get_block_by_id,
    get_paragraph_by_id,
    get_sdt,
    get_sdt_blocks,
    get_table_by_id,
    text_of_cell,
    walk,
)
from solidwriting.model.sdt import SdtProps, ancestry_through
from solidwriting.model.sdt import remove_sdt as strip_sdt_from_path
from solidwriting.model.sections import band_attr, resolve_sections
from solidwriting.model.stylesheet import resolve_style

__all__ = [
    "EditorError",
    "InsertParagraphOptions",
    "DocumentEditor",
]


class EditorError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class _Commit:
    """
    ops and their inverses in reverse-apply order, ready to replay for undo)."""

    forward: tuple[Op, ...]
    inverse: tuple[Op, ...]


_NON_INHERITED_STYLE_KEYS: Final[tuple[str, ...]] = (
    "section_break",
    "page_break_before",
    "column_break_before",
    "toc_entry",
)


@dataclass(frozen=True, slots=True)
class InsertParagraphOptions:

    # Insert before or after the reference block.
    position: Literal["before", "after"] | None = None
    # Paragraph style for the new block. Defaults to the reference paragraph's
    # style (minus structural markers); required when the reference is not a paragraph.
    style: ParaStyle | None = None
    # Character style for the inserted text run. Defaults to the reference
    # paragraph's first run style; required when neither is available.
    run_style: CharStyle | None = None


def _clone_insertable_style(style: ParaStyle) -> ParaStyle:
    """Clone a paragraph style for insertion, clearing non-inherited structural keys."""
    # dict[str, Any] keyed dynamically; mypy checks replace()'s **kwargs per field.
    kwargs: dict[str, Any] = {key: None for key in _NON_INHERITED_STYLE_KEYS}
    return replace(style, **kwargs)


def _strip_run_sdt(run: Run, id: str) -> Run:
    """Remove an inline control id from a run's control path, preserving nesting.

    The marker disappears entirely once the path is empty.
    """
    path = strip_sdt_from_path(run.style.sdt_path, id)
    return Run(text=run.text, style=replace(run.style, sdt_path=path))


def _strip_block_sdt(block: Block, id: str) -> Block:
    """Remove a control id from a block's control path, preserving nesting.

    The revision is bumped so caches invalidate.
    """
    path = strip_sdt_from_path(block.sdt_path, id)
    return replace(block, revision=block.revision + 1, sdt_path=path)


def _first_run_style(rows: Sequence[TableRow]) -> CharStyle | None:
    """Return the first run's character style in the rows, or ``None`` when every
    cell is empty.
    """
    for row in rows:
        for cell in row.cells:
            for block in cell.blocks:
                if isinstance(block, Paragraph) and block.runs:
                    return block.runs[0].style
    return None


def _replace_literal(text: str, pattern: str, replacement: str) -> str:
    if pattern == "":
        return replacement.join(text)
    return text.replace(pattern, replacement)


def _unsupported_member_message(ctx: BlockContext) -> str:
    """
    "a table cell" : `the ${ctx.container} band`` expression."""
    if ctx.note is not None:
        return "a note body"
    if ctx.cell is not None:
        return "a table cell"
    return f"the {ctx.container} band"


class DocumentEditor:

    __slots__ = ("_doc", "_undo_stack", "_redo_stack", "_last_inserted_id")

    def __init__(self, doc: Document) -> None:
        self._doc = doc
        self._undo_stack: list[_Commit] = []
        self._redo_stack: list[_Commit] = []
        self._last_inserted_id: str | None = None

    @property
    def doc(self) -> Document:
        return self._doc

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    @property
    def last_inserted_id(self) -> str | None:
        """
        ``insert_paragraph``, or None)."""
        return self._last_inserted_id

    # --- editing ------------------------------------------------------------

    def set_paragraph_text(
        self, block_id: str, text: str, style: CharStyle | None = None
    ) -> Self:
        """
        run of `text`. `style` defaults to the paragraph's current first-run style."""
        para = self._must_paragraph(block_id)
        runs: tuple[Run, ...] = ()
        if u16_len(text) > 0:
            run_style: CharStyle | None = (
                style if style is not None else (para.runs[0].style if para.runs else None)
            )
            if run_style is None:
                raise EditorError(
                    f"setParagraphText: paragraph {block_id} is empty; pass a style"
                )
            runs = (Run(text=text, style=run_style),)
        return self._commit((SetRunsOp(block_id=block_id, runs=runs),))

    def insert_text(
        self, block_id: str, offset: int, text: str, style: CharStyle | None = None
    ) -> Self:
        return self._commit(
            (
                InsertTextOp(
                    at=DocPosition(block_id=block_id, offset=offset), text=text, style=style
                ),
            )
        )

    def delete_text(self, block_id: str, start: int, end: int) -> Self:
        return self._commit((DeleteRangeOp(block_id=block_id, start=start, end=end),))

    def replace_text(
        self,
        block_id: str,
        start: int,
        end: int,
        text: str,
        style: CharStyle | None = None,
    ) -> Self:
        ops: list[Op] = [DeleteRangeOp(block_id=block_id, start=start, end=end)]
        if u16_len(text) > 0:
            ops.append(
                InsertTextOp(
                    at=DocPosition(block_id=block_id, offset=start), text=text, style=style
                )
            )
        return self._commit(tuple(ops))

    def set_paragraph_style(self, block_id: str, patch: Mapping[str, Any]) -> Self:
        """Set paragraph-style properties from a patch.

        The patch covers alignment, indents, spacing, list and borders. Keys are
        snake_case ParaStyle fields with tri-state semantics: a missing key
        leaves the value unchanged and ``None`` clears it.
        """
        filtered = {key: value for key, value in patch.items() if not is_missing(value)}
        return self._commit((SetParaStyleOp(block_id=block_id, patch=filtered),))

    def remove_block(self, block_id: str) -> Self:
        return self._commit((RemoveBlockOp(block_id=block_id),))

    def insert_paragraph(
        self,
        ref_block_id: str,
        text: str,
        options: InsertParagraphOptions | None = None,
    ) -> Self:
        """Insert a paragraph before or after the reference block.

        Returns the new paragraph's id via ``last_inserted_id``.
        """
        opts = InsertParagraphOptions() if options is None else options
        found = container_of(self._doc, ref_block_id)
        if found is None:
            raise EditorError(f"insertParagraph: {ref_block_id} is not a top-level block")
        block = get_block_by_id(self._doc, ref_block_id)
        ref_para = block if isinstance(block, Paragraph) else None
        if opts.style is not None:
            style = opts.style
        elif ref_para is not None:
            style = _clone_insertable_style(ref_para.style)
        else:
            style = None
        if style is None:
            raise EditorError(
                f"insertParagraph: reference {ref_block_id} is not a paragraph; pass options.style"
            )
        if opts.run_style is not None:
            run_style: CharStyle | None = opts.run_style
        elif ref_para is not None and ref_para.runs:
            run_style = ref_para.runs[0].style
        else:
            run_style = None
        if u16_len(text) > 0:
            if run_style is None:
                raise EditorError(
                    "insertParagraph: no run style available; pass options.runStyle"
                )
            runs: tuple[Run, ...] = (Run(text=text, style=run_style),)
        else:
            runs = ()
        id = fresh_id()
        paragraph = Paragraph(
            id=id,
            revision=0,
            runs=runs,
            style=style,
        )
        index = found.index if opts.position == "before" else found.index + 1
        self._last_inserted_id = id
        return self._commit(
            (InsertBlockOp(index=index, block=paragraph, where=found.where),)
        )

    # --- content controls (SDTs) - the primary templating surface ---------------

    def set_sdt_props(self, id: str, patch: Mapping[str, Any]) -> Self:
        """
        (alias, tag, checked, listItems, date format, locks…). The control must
        already exist. The ``type`` discriminant is NOT patchable - always
        preserved (skipped even from an untyped runtime caller). Patch keys are
        snake_case SdtProps fields: MISSING = leave, None = clear."""
        current = get_sdt(self._doc, id)
        if current is None:
            raise EditorError(f"setSdtProps: content control {id} not found")
        merged = current
        for key, value in patch.items():
            if key == "type" or is_missing(value):
                continue
            merged = replace(merged, **{key: value})
        return self._commit((SetSdtPropsOp(id=id, props=merged),))

    def set_checkbox(self, id: str, checked: bool) -> Self:
        """
        `id` is not a checkbox control."""
        current = get_sdt(self._doc, id)
        if current is None:
            raise EditorError(f"setCheckbox: content control {id} not found")
        if current.type != "checkbox":
            raise EditorError(
                f'setCheckbox: {id} is a "{current.type}" control, not a checkbox'
            )
        return self.set_sdt_props(id, {"checked": checked})

    def set_sdt_text(self, id: str, text: str) -> Self:
        """
        SINGLE paragraph (inline or one block-level paragraph). Preserves the
        control's ancestry (nesting survives) and clears any placeholder flag.
        Throws for multi-block controls or unknown ids."""
        current = get_sdt(self._doc, id)
        if current is None:
            raise EditorError(f"setSdtText: content control {id} not found")

        blocks = get_sdt_blocks(self._doc, id)
        if blocks:
            # Block-level control: require exactly one paragraph member.
            first = blocks[0]
            if len(blocks) > 1 or not isinstance(first, Paragraph):
                raise EditorError(
                    f"setSdtText: {id} spans {len(blocks)} block(s); "
                    "edit multi-block controls by block id"
                )
            para = first
            run_style = para.runs[0].style if para.runs else None
            # setRuns keeps Block.sdt_path (block-level membership) intact.
            if u16_len(text) > 0:
                if run_style is None:
                    raise EditorError(
                        f"setSdtText: block control {id} is empty; cannot infer a run style"
                    )
                runs: tuple[Run, ...] = (Run(text=text, style=run_style),)
            else:
                runs = ()
            return self._commit(
                self._with_placeholder_cleared(
                    id, current, (SetRunsOp(block_id=para.id, runs=runs),)
                )
            )

        # Inline control: find the single paragraph carrying tagged runs.
        hit = self._locate_inline_sdt(id)
        if hit is None:
            raise EditorError(
                f"setSdtText: content control {id} has no editable text region"
            )
        para, from_index, to_index, base_style = hit
        # Preserve the run's full ancestry up to and including `id` so outer
        # controls survive and the new content sits at this control's level.
        style = replace(
            base_style, sdt_path=ancestry_through(base_style.sdt_path, id) or (id,)
        )
        rebuilt = (
            *para.runs[:from_index],
            *((Run(text=text, style=style),) if u16_len(text) > 0 else ()),
            *para.runs[to_index:],
        )
        return self._commit(
            self._with_placeholder_cleared(
                id, current, (SetRunsOp(block_id=para.id, runs=rebuilt),)
            )
        )

    def set_sdt_value(self, id: str, value: str) -> Self:
        """Set a drop-down or combo-box control's value.

        A list item matches by value first, then by display, and the control's
        text becomes that item's display. A combo box accepts free text; a
        drop-down requires a listed option and throws otherwise.
        """
        props = get_sdt(self._doc, id)
        if props is None:
            raise EditorError(f"setSdtValue: content control {id} not found")
        if props.type != "dropDown" and props.type != "comboBox":
            raise EditorError(
                f'setSdtValue: {id} is a "{props.type}" control; '
                "use setSdtText or setCheckbox"
            )
        items = props.list_items or ()
        match = next((i for i in items if i.value == value), None)
        if match is None:
            match = next((i for i in items if i.display == value), None)
        if match is None and props.type == "dropDown":
            raise EditorError(f'setSdtValue: "{value}" is not an option of dropdown {id}')
        return self.set_sdt_text(id, match.display if match is not None else value)

    def remove_sdt(self, id: str, *, delete_contents: bool = False) -> Self:
        """
        its id from every member run (inline) and body block (block-level path) -
        so NESTED controls survive - and delete its properties. With
        ``delete_contents`` the wrapped content is deleted too. Inline controls
        are handled in any story; block-level controls only at the TOP LEVEL of
        the body (a member in a cell/band/note throws - remove it by block id)."""
        props = get_sdt(self._doc, id)
        if props is None:
            raise EditorError(f"removeSdt: content control {id} not found")
        body_index = {b.id: i for i, b in enumerate(self._doc.blocks)}

        # Gather members: inline paragraphs (a run carries id) and block-level members.
        inline_para_ids: list[str] = []
        block_members: list[Block] = []
        unsupported: str | None = None

        def visit(b: Block, ctx: BlockContext) -> None:
            nonlocal unsupported
            if b.sdt_path is not None and id in b.sdt_path:
                if (
                    ctx.container == "body"
                    and ctx.cell is None
                    and ctx.note is None
                    and b.id in body_index
                ):
                    block_members.append(b)
                elif unsupported is None:
                    unsupported = _unsupported_member_message(ctx)
            elif isinstance(b, Paragraph) and any(
                r.style.sdt_path is not None and id in r.style.sdt_path for r in b.runs
            ):
                inline_para_ids.append(b.id)

        walk(self._doc, visit)
        if unsupported is not None:
            raise EditorError(
                f"removeSdt: {id} has a block-level member in {unsupported}; "
                "not supported - remove it by block id"
            )

        def tagged(r: Run) -> bool:
            return r.style.sdt_path is not None and id in r.style.sdt_path

        ops: list[Op] = []
        # Inline members: rewrite each paragraph's runs (strip id, or drop tagged runs).
        for block_id in inline_para_ids:
            para = get_paragraph_by_id(self._doc, block_id)
            if para is None:
                continue  # unreachable: walk just found it
            if delete_contents:
                runs = tuple(r for r in para.runs if not tagged(r))
            else:
                runs = tuple(
                    _strip_run_sdt(r, id) if tagged(r) else r for r in para.runs
                )
            ops.append(SetRunsOp(block_id=block_id, runs=runs))
        # Block-level members (top-level body): remove, then re-insert stripped
        # unless deleting content. Descending index keeps each original index valid.
        for b in sorted(block_members, key=lambda x: body_index[x.id], reverse=True):
            index = body_index[b.id]
            ops.append(RemoveBlockOp(block_id=b.id))
            if not delete_contents:
                ops.append(
                    InsertBlockOp(index=index, block=_strip_block_sdt(b, id), where="body")
                )
        ops.append(SetSdtPropsOp(id=id, props=None))
        return self._commit(tuple(ops))

    # --- ergonomic bulk / structural edits --------------------------------------

    def replace_all_text(
        self, pattern: str | re.Pattern[str], replacement: str
    ) -> Self:
        """Replace every match across the document as one undoable step.

        A string replaces all occurrences; a compiled pattern is applied per run.
        Replacement happens within each run, so matches spanning a style boundary
        are not replaced and run styling is preserved.
        """
        ops: list[Op] = []

        def visit(b: Block, _ctx: BlockContext) -> None:
            if not isinstance(b, Paragraph):
                return
            changed = False
            out: list[Run] = []
            for r in b.runs:
                if isinstance(pattern, str):
                    text = _replace_literal(r.text, pattern, replacement)
                else:
                    text = pattern.sub(replacement, r.text)
                if text != r.text:
                    changed = True
                    out.append(Run(text=text, style=r.style))
                else:
                    out.append(r)
            if changed:
                ops.append(SetRunsOp(block_id=b.id, runs=tuple(out)))

        walk(self._doc, visit)
        return self._commit(tuple(ops))

    def set_style_by_name(self, block_id: str, style_name: str) -> Self:
        """
        (e.g. "Heading 1"), resolving it via the stylesheet and BAKING the
        resolved paragraph + run formatting onto the block (the model is
        concrete), plus the ``named_style`` reference. Throws when the document
        has no stylesheet or no style with that name."""
        sheet = self._doc.stylesheet
        style = (
            next((s for s in sheet.styles if s.name == style_name), None)
            if sheet is not None
            else None
        )
        if sheet is None or style is None:
            raise EditorError(f'setStyleByName: no style named "{style_name}"')
        para = self._must_paragraph(block_id)
        resolved = resolve_style(sheet, style.id)
        ops: list[Op] = [
            SetParaStyleOp(
                block_id=block_id, patch={**resolved.para, "named_style": style.id}
            )
        ]
        if resolved.char and para.runs:
            # sums r.text.length - UTF-16 code units (u16_len, never len).
            total = 0
            for r in para.runs:
                total += u16_len(r.text)
            ops.append(
                SetRunsOp(
                    block_id=block_id,
                    runs=apply_style_patch_to_runs(para.runs, 0, total, resolved.char),
                )
            )
        return self._commit(tuple(ops))

    def move_block(self, block_id: str, to_index: int) -> Self:
        """Move a top-level body block to a new index as one undoable step.

        ``to_index`` is the destination among the other blocks after removal,
        clamped to range. Same-index is a no-op (nothing committed) and a block
        that is not top-level throws.
        """
        from_index = next(
            (i for i, b in enumerate(self._doc.blocks) if b.id == block_id), -1
        )
        if from_index == -1:
            raise EditorError(f"moveBlock: {block_id} is not a top-level body block")
        block = self._doc.blocks[from_index]
        dest = max(0, min(to_index, len(self._doc.blocks) - 1))
        if dest == from_index:
            return self
        return self._commit(
            (
                RemoveBlockOp(block_id=block_id),
                InsertBlockOp(index=dest, block=block, where="body"),
            )
        )

    def insert_table_row_at(
        self, table_id: str, row_index: int, cell_texts: Sequence[str] = ()
    ) -> Self:
        """
        `cell_texts` fills the new cells left-to-right (missing/extra entries
        pad/trim to the column count); omit for an empty row. New cells inherit
        a run style from an existing table paragraph (or the document default)."""
        table = get_table_by_id(self._doc, table_id)
        if table is None:
            raise EditorError(f"insertTableRowAt: table {table_id} not found")
        # Span-aware column count; grid_column_count never returns 0, so a
        # brand-new EMPTY table falls back to the requested cell count.
        cols = grid_column_count(table) if table.rows else max(1, len(cell_texts))
        run_style = _first_run_style(table.rows) or DEFAULT_CHAR_STYLE
        cells: list[TableCell] = []
        for c in range(cols):
            text = cell_texts[c] if c < len(cell_texts) else ""
            paragraph = Paragraph(
                id=fresh_id(),
                revision=0,
                runs=(Run(text=text, style=run_style),) if u16_len(text) > 0 else (),
                style=DEFAULT_PARA_STYLE,
            )
            cells.append(TableCell(id=fresh_id(), blocks=(paragraph,)))
        at = max(0, min(row_index, len(table.rows)))
        return self._commit(
            (InsertTableRowOp(table_id=table_id, row_index=at, row=TableRow(cells=tuple(cells))),)
        )

    def delete_column_by_header(self, table_id: str, header_text: str) -> Self:
        """Delete the first table column whose first-row cell text equals
        ``header_text``.

        Throws when the table or a matching header is missing.
        """
        table = get_table_by_id(self._doc, table_id)
        if table is None:
            raise EditorError(f"deleteColumnByHeader: table {table_id} not found")
        header = table.rows[0] if table.rows else None
        col = -1
        if header is not None:
            col = next(
                (
                    i
                    for i, cell in enumerate(header.cells)
                    if text_of_cell(cell) == header_text
                ),
                -1,
            )
        if col == -1:
            raise EditorError(
                f'deleteColumnByHeader: no column headed "{header_text}" '
                f"in table {table_id}"
            )
        return self._commit((RemoveTableColumnOp(table_id=table_id, col_index=col),))

    # --- internals -------------------------------------------------------------

    def _must_paragraph(self, block_id: str) -> Paragraph:
        para = get_paragraph_by_id(self._doc, block_id)
        if para is None:
            raise EditorError(f"paragraph {block_id} not found")
        return para

    def _locate_inline_sdt(
        self, id: str
    ) -> tuple[Paragraph, int, int, CharStyle] | None:
        """Return the paragraph, run span and base style for an inline control id.

        Indices are run indices, not text offsets.
        """
        found: tuple[Paragraph, int, int, CharStyle] | None = None

        def visit(block: Block, _ctx: BlockContext) -> None:
            nonlocal found
            if found is not None or not isinstance(block, Paragraph):
                return
            from_index = -1
            to_index = -1
            for i, run in enumerate(block.runs):
                if run.style.sdt_path is not None and id in run.style.sdt_path:
                    if from_index == -1:
                        from_index = i
                    to_index = i + 1
            if from_index != -1:
                found = (block, from_index, to_index, block.runs[from_index].style)

        walk(self._doc, visit)
        return found

    def _with_placeholder_cleared(
        self, id: str, current: SdtProps, ops: tuple[Op, ...]
    ) -> tuple[Op, ...]:
        """Append an op that clears the placeholder flag, when set, so filling a
        control drops its grey styling.
        """
        if not current.placeholder:
            return ops
        return (*ops, SetSdtPropsOp(id=id, props=replace(current, placeholder=False)))

    # --- undo / redo ------------------------------------------------------------

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        commit = self._undo_stack.pop()
        doc = self._doc
        for op in commit.inverse:
            doc = apply_op(doc, op).doc
        self._doc = doc
        self._redo_stack.append(commit)
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        commit = self._redo_stack.pop()
        doc = self._doc
        for op in commit.forward:
            doc = apply_op(doc, op).doc
        self._doc = doc
        self._undo_stack.append(commit)
        return True

    def append(
        self, source: Document, options: MergeOptions | None = None
    ) -> MergeResult:
        """Append another document at the end as one undoable step.

        Every id space is reconciled. Returns the merge's id map and warnings;
        the merged document becomes ``self.doc``.
        """
        result = merge_documents(self._doc, source, options)
        self._commit((SetDocumentOp(doc=result.doc),))
        return result

    def replace_sdt_content(
        self,
        sdt_id: str,
        source_doc: Document,
        options: MergeOptions | None = None,
    ) -> MergeResult:
        """Replace a block-level content control's contents with another document.

        This is the templating primitive: splice in the source blocks, reconcile
        every id space and prepend the control's ancestry so nested controls
        survive. One undoable step; returns the merge's id map and warnings. The
        control must be top-level in the body - cell, band, note and inline
        placements throw.
        """
        if get_sdt(self._doc, sdt_id) is None:
            raise EditorError(f"replaceSdtContent: content control {sdt_id} not found")

        # Locate block-level members at the top level of the body; reject other placements.
        body_index = {b.id: i for i, b in enumerate(self._doc.blocks)}
        member_ids: list[str] = []
        ancestry: tuple[str, ...] | None = None
        unsupported: str | None = None
        inline = False

        def visit(b: Block, ctx: BlockContext) -> None:
            nonlocal ancestry, unsupported, inline
            if b.sdt_path is not None and sdt_id in b.sdt_path:
                if (
                    ctx.container == "body"
                    and ctx.cell is None
                    and ctx.note is None
                    and b.id in body_index
                ):
                    member_ids.append(b.id)
                    if ancestry is None:
                        ancestry = ancestry_through(b.sdt_path, sdt_id)
                elif unsupported is None:
                    unsupported = _unsupported_member_message(ctx)
            elif isinstance(b, Paragraph) and any(
                r.style.sdt_path is not None and sdt_id in r.style.sdt_path
                for r in b.runs
            ):
                inline = True

        walk(self._doc, visit)
        if inline:
            raise EditorError(
                f"replaceSdtContent: {sdt_id} is an inline control; use setSdtText"
            )
        if unsupported is not None:
            raise EditorError(
                f"replaceSdtContent: {sdt_id} has a block-level member in "
                f"{unsupported}; not supported"
            )
        if not member_ids:
            raise EditorError(
                f"replaceSdtContent: {sdt_id} has no block-level content in the body"
            )

        # Reconcile the source into this document; stamp the control's ancestry
        # onto its blocks (PREPENDED, so source nesting stays inside this one).
        r = reconcile_source(self._doc, source_doc, options)
        # The control now holds real content - clear any gray-placeholder state.
        target_props = r.sdts.get(sdt_id)
        if target_props is not None and target_props.placeholder:
            r.sdts[sdt_id] = replace(target_props, placeholder=False)
        chain = ancestry if ancestry is not None else (sdt_id,)
        stamped = tuple(
            replace(b, sdt_path=(*chain, *(b.sdt_path or ()))) for b in r.source_blocks
        )

        # Splice: replace the (contiguous) member blocks with the stamped source blocks.
        member_set = set(member_ids)
        first_index = body_index[member_ids[0]]
        new_blocks: list[Block] = []
        for i, b in enumerate(self._doc.blocks):
            if i == first_index:
                new_blocks.extend(stamped)
            if b.id not in member_set:
                new_blocks.append(b)

        new_doc = fold_registries(self._doc, r, self._doc.section, tuple(new_blocks))
        self._commit((SetDocumentOp(doc=new_doc),))
        return MergeResult(doc=new_doc, id_map=r.id_map, warnings=r.warnings)

    def set_section_band(
        self,
        section_index: int,
        band: BandContainer,
        blocks: Sequence[Block] | None,
    ) -> Self:
        """
        a specific section by its index. The final/body section stores its bands
        on the document; a mid-document section stores them on its break
        paragraph. One undoable step. Throws if `section_index` is out of range."""
        sections = resolve_sections(self._doc)
        if section_index < 0 or section_index >= len(sections):
            raise EditorError(
                f"section {section_index} out of range (0..{len(sections) - 1})"
            )
        # The last resolved section is the body section (bands live on the document).
        if section_index == len(sections) - 1:
            band_blocks = None if blocks is None else tuple(blocks)
            return self._commit((SetSectionBandOp(band=band, blocks=band_blocks),))
        # A mid-document section: bands live on the break paragraph that ends it.
        end_block = self._doc.blocks[sections[section_index].end_block]
        if not isinstance(end_block, Paragraph) or end_block.style.section_break is None:
            raise EditorError(
                f"section {section_index} has no section-break paragraph to carry a band"
            )
        sb = end_block.style.section_break
        # dict[str, Any] keyed dynamically (band wire name → model attr).
        band_kwargs: dict[str, Any] = {
            band_attr(band): None if blocks is None else tuple(blocks)
        }
        props = replace(sb.props, **band_kwargs)
        return self._commit(
            (
                SetParaStyleOp(
                    block_id=end_block.id,
                    patch={"section_break": SectionBreak(type=sb.type, props=props)},
                ),
            )
        )

    def set_section_footer(
        self, section_index: int, blocks: Sequence[Block] | None
    ) -> Self:
        return self.set_section_band(section_index, "footer", blocks)

    def set_section_header(
        self, section_index: int, blocks: Sequence[Block] | None
    ) -> Self:
        return self.set_section_band(section_index, "header", blocks)

    # --- convenience queries ----------------------------------------------------

    def find(self, pattern: str | re.Pattern[str]) -> tuple[ParagraphMatch, ...]:
        return find_paragraphs(self._doc, pattern)

    def get_paragraph(self, block_id: str) -> Paragraph | None:
        return get_paragraph_by_id(self._doc, block_id)

    # --- internals --------------------------------------------------------------

    def _commit(self, ops: Sequence[Op]) -> Self:
        """Apply the ops, record one undo entry and clear the redo stack.

        An empty list commits nothing and leaves the redo stack intact.
        """
        if not ops:
            return self
        inverse: list[Op] = []
        doc = self._doc
        for op in ops:
            result = apply_op(doc, op)
            doc = result.doc
            inverse.insert(0, result.inverse)  # reverse-apply order for undo
        self._doc = doc
        self._undo_stack.append(_Commit(forward=tuple(ops), inverse=tuple(inverse)))
        self._redo_stack.clear()
        return self
