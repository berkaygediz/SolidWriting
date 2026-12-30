# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Commands - the pure ``(state) -> Transaction | None`` editing surface."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal

from unified_libs.math.math_ast import MathEquation
from unified_libs.ooxml.charts import (
    DEFAULT_CHART_PALETTE,
    ChartAxis,
    ChartKind,
    ChartSeries,
    ChartSpec,
)
from unified_libs.ooxml.diagrams import (
    DEFAULT_DIAGRAM_PALETTE,
    DiagramLayoutKind,
    DiagramNode,
    DiagramSpec,
)
from unified_libs.table_formula import (
    FormulaError,
    FormulaTable,
    auto_formula_instr,
    parse_number,
)
from unified_libs.table_formula import (
    evaluate_field as evaluate_formula_field,
)
from unified_libs.unicode_text.segmenter import words
from unified_libs.unicode_text.utf16 import u16_len, u16_slice

from solidwriting.editor.state import (
    CellSelection,
    Command,
    EditorState,
    Transaction,
    TransactionOrigin,
)
from solidwriting.layout.page_groups import (
    delete_page_group_ops,
    pin_page_break_before_ops,
    reorder_page_groups_ops,
)
from solidwriting.model.clone import clone_blocks
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    BAND_CONTAINERS,
    MAX_TAB_STOPS,
    TAB_POS_EPS_PX,
    TAB_POS_MAX_PX,
    TAB_POS_MIN_PX,
    BandContainer,
    Block,
    BookmarkRange,
    CellBorder,
    CellBorders,
    CharStyle,
    ColumnsSpec,
    Document,
    EquationBlock,
    FieldDef,
    FieldSpec,
    FieldSpecFormula,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    NoteBlock,
    PageBorderEdge,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionBreak,
    SectionPatch,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePreset,
    ShapeStrokeSolid,
    ShapeTextBody,
    SymbolGlyph,
    TableBlock,
    TableBorders,
    TableCell,
    TablePreferredWidth,
    TableRow,
    TabStop,
)
from solidwriting.model.field_eval import (
    FieldEvalCtx,
    FieldEvalToken,
    FormulaAnchor,
    build_instruction,
    evaluate_field,
    field_name,
)
from solidwriting.model.ids import _to_base36, fresh_id
from solidwriting.model.lists import (
    DEFAULT_BULLET_LIST_ID,
    DEFAULT_MULTILEVEL_LIST_ID,
    DEFAULT_NUMBER_LIST_ID,
    ListDefinition,
    default_list_definition,
    multilevel_list_definition,
)
from solidwriting.model.missing import MISSING, MissingType, is_missing
from solidwriting.model.note_numbering import (
    NoteNumberFormat,
    absolute_note_number,
    first_note_numbering,
    format_note_number,
)
from solidwriting.model.ops import (
    BlockLocation,
    CellBlockLocation,
    CellImageLocation,
    Container,
    DeleteRangeOp,
    ImagePropsPatch,
    InsertBlockOp,
    InsertRunsOp,
    InsertTableColumnOp,
    InsertTableRowOp,
    InsertTextOp,
    MergeParagraphsOp,
    NoteImageLocation,
    Op,
    RemoveBlockOp,
    RemoveTableColumnOp,
    RemoveTableRowOp,
    SectionGeometry,
    SetBookmarkOp,
    SetCustomBlockDataOp,
    SetDocumentOp,
    SetEndnoteOp,
    SetEquationAlignOp,
    SetEquationOp,
    SetEquationScaleOp,
    SetFieldOp,
    SetFootnoteOp,
    SetImagePropsOp,
    SetListDefinitionOp,
    SetParaStyleOp,
    SetRowHeightOp,
    SetRunsOp,
    SetSdtPropsOp,
    SetSectionBandOp,
    SetSectionPropsOp,
    SetShapePropsOp,
    SetStylesheetOp,
    SetTableAlignOp,
    SetTableColFractionsOp,
    SetTablePreferredWidthOp,
    SetTablePropsOp,
    SetTableRowOp,
    SetTableStructureOp,
    SetTableStyleRefOp,
    SetTableStyleSheetOp,
    SetTocInstructionOp,
    SetWidthModeOp,
    ShapePropsPatch,
    SplitParagraphOp,
    TablePropsPatch,
    TopBlockLocation,
    TopImageLocation,
    _fallback_style,
    _with_container_blocks,
    apply_op,
    apply_style_patch_to_runs,
    container_blocks,
    container_of,
    delete_in_runs,
    effective_fractions,
    locate_block,
    locate_equation,
    locate_image,
    locate_shape,
    map_text_in_runs,
    normalize_runs,
    slice_runs,
    split_runs_at,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.sdt import (
    SdtProps,
    SdtType,
    ancestry_through,
    in_sdt,
    innermost_sdt_id,
    push_sdt,
    remove_sdt,
)
from solidwriting.model.sections import band_attr, resolve_sections
from solidwriting.model.stylesheet import (
    NamedStyle,
    NamedStyleType,
    Stylesheet,
    default_stylesheet,
    merge_duplicate_named_styles,
    resolve_char_style,
    resolve_style,
    style_by_id,
    style_type,
    would_cycle,
)
from solidwriting.model.table_grid import (
    GridRect,
    GridSlot,
    TableGrid,
    build_table_grid,
    cells_in_rect,
    delete_cells,
    grid_origin_of_cell,
    merge_rows,
    normalize_rect,
    rebuild_rows,
    split_rows,
    unmerge_rows,
)
from solidwriting.model.table_styles import DEFAULT_TBL_LOOK, TableStyle, bake_table_style_rows
from solidwriting.model.text import (
    BandLocation,
    CellLocation,
    EndnoteLocation,
    FootnoteLocation,
    ShapeLocation,
    TopLocation,
    block_by_id,
    block_index_of,
    body_paragraphs,
    container_list_of,
    is_hidden_paragraph,
    is_in_cell,
    locate_paragraph,
    next_grapheme,
    next_word_end,
    paragraphs_of,
    prev_grapheme,
    prev_word_start,
    style_at_runs,
    style_of_char_at,
    text_of_block,
    text_of_runs,
)
from solidwriting.model.toc import (
    TocLevelStyle,
    TocOptions,
    TocSwitches,
    TocTitleSpec,
    build_toc_instruction,
    build_toc_paragraphs,
    detect_toc_headings,
)
from solidwriting.model.units import pt_to_px

if TYPE_CHECKING:
    # Annotation-only: see in the module docstring.
    from solidwriting.input.clipboard import BlockFragment, DocFragment


# ---------------------------------------------------------------------------
# Shared helpers


def caret(block_id: str, offset: int) -> DocSelection:
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def fresh_block_id() -> str:
    """Return a new unique block identifier."""
    return fresh_id()


def _style_patch(style: ParaStyle | CharStyle) -> dict[str, Any]:
    return {
        f.name: getattr(style, f.name)
        for f in fields(style)
        if f.name != "inline_image" and getattr(style, f.name) is not None
    }


DEFAULT_CELL_CHAR: Final[CharStyle] = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)


def ordered_range(state: EditorState, sel: DocSelection) -> tuple[DocPosition, DocPosition]:
    ai = block_index_of(state.doc, sel.anchor.block_id)
    fi = block_index_of(state.doc, sel.focus.block_id)
    if ai < fi or (ai == fi and sel.anchor.offset <= sel.focus.offset):
        return sel.anchor, sel.focus
    return sel.focus, sel.anchor


@dataclass(slots=True)
class _SelectionDeleted:

    ops: list[Op]
    at: DocPosition
    #: Set when the ops are a single ``SetDocumentOp`` that already holds the
    #: deleted document, so a follow-up paste inserts into that model instead of
    #: replaying the deletes one op at a time.
    doc: Document | None = None


def delete_range_ops(
    state: EditorState, from_: DocPosition, to: DocPosition
) -> list[Op] | None:
    """Build the ops that delete the range from ``from_`` to ``to``.

    Within one block, text offsets trim a paragraph or the whole non-paragraph
    block is removed. Across blocks in one container, leading and trailing
    non-paragraph blocks and fully covered middle blocks are removed whole,
    the first and last paragraphs are trimmed at the range edges, and the two
    surviving end paragraphs are merged. Hidden paragraph anchors between the
    endpoints are preserved and suppress that final merge.

    Returns ``None`` for ranges spanning different containers, which cannot be
    merged structurally.
    """
    if from_.block_id == to.block_id:
        if from_.offset == to.offset:
            return []
        single_block = block_by_id(state.doc, from_.block_id)
        if single_block is not None and single_block.kind != "paragraph":
            return [RemoveBlockOp(block_id=from_.block_id)]
        return [
            DeleteRangeOp(block_id=from_.block_id, start=from_.offset, end=to.offset)
        ]

    start_container = container_of(state.doc, from_.block_id)
    end_container = container_of(state.doc, to.block_id)
    if (
        start_container is None
        or end_container is None
        or start_container.where != end_container.where
    ):
        return None
    blocks = container_blocks(state.doc, start_container.where)
    first_index = start_container.index
    last_index = end_container.index
    paragraph_indices = [
        index
        for index in range(first_index, last_index + 1)
        if blocks[index].kind == "paragraph"
    ]
    if not paragraph_indices:
        return [
            RemoveBlockOp(block_id=blocks[index].id)
            for index in range(first_index, last_index + 1)
        ]
    first_paragraph_index = paragraph_indices[0]
    last_paragraph_index = paragraph_indices[-1]
    ops: list[Op] = []
    ops.extend(
        RemoveBlockOp(block_id=blocks[index].id)
        for index in range(first_index, first_paragraph_index)
    )
    ops.extend(
        RemoveBlockOp(block_id=blocks[index].id)
        for index in range(last_paragraph_index + 1, last_index + 1)
    )

    first_paragraph = blocks[first_paragraph_index]
    first_start = (
        from_.offset if from_.block_id == first_paragraph.id else 0
    )
    first_length = u16_len(text_of_block(state.doc, first_paragraph.id))
    first_end = (
        to.offset
        if first_paragraph_index == last_paragraph_index
        and to.block_id == first_paragraph.id
        else first_length
    )
    if first_start < first_end:
        ops.append(
            DeleteRangeOp(
                block_id=first_paragraph.id, start=first_start, end=first_end
            )
        )

    last_paragraph = blocks[last_paragraph_index]
    if last_paragraph_index != first_paragraph_index:
        last_end = (
            to.offset
            if to.block_id == last_paragraph.id
            else u16_len(text_of_block(state.doc, last_paragraph.id))
        )
        if last_end > 0:
            ops.append(
                DeleteRangeOp(block_id=last_paragraph.id, start=0, end=last_end)
            )

    hidden_between = False
    for index in range(first_paragraph_index + 1, last_paragraph_index):
        middle_block = blocks[index]
        if middle_block.kind == "paragraph" and is_hidden_paragraph(middle_block):
            hidden_between = True
        else:
            ops.append(RemoveBlockOp(block_id=middle_block.id))
    if not hidden_between and first_paragraph_index != last_paragraph_index:
        ops.append(MergeParagraphsOp(first_block_id=first_paragraph.id))
    return ops


#: A range delete at or above this many ops takes the single-pass path. Below it
#: the op chain is cheap and its position mapping is already proven.
_BULK_DELETE_MIN_OPS: Final[int] = 32


def _bulk_delete_document(
    doc: Document, where: Container, ops: Sequence[Op]
) -> Document | None:
    """Replay a range-delete op list against one container in a single pass.

    ``delete_range_ops`` describes a delete as one op per affected block: trims at the two
    ends, whole removals in the middle, and a final merge. Applying those one at a time is
    O(ops * blocks) because ``apply_op`` rebuilds the document for every structural op, so
    Select-All -> Delete on a 192k-block document ran for minutes. The list is positional
    (each op names its block), so the same result can be built once: drop the named blocks,
    trim the named runs, merge the named pair - bumping ``revision`` exactly where the op path
    """
    trims: dict[str, tuple[int, int]] = {}
    drops: set[str] = set()
    merge_into: str | None = None
    for op in ops:
        if isinstance(op, DeleteRangeOp):
            trims[op.block_id] = (op.start, op.end)
        elif isinstance(op, RemoveBlockOp):
            drops.add(op.block_id)
        elif isinstance(op, MergeParagraphsOp):
            if merge_into is not None:
                return None
            merge_into = op.first_block_id
        else:
            return None
    blocks = container_blocks(doc, where)
    keep = [block.id not in drops for block in blocks]
    kept: list[Block] = []
    for block, survives in zip(blocks, keep, strict=True):
        if not survives:
            continue
        span = trims.get(block.id)
        if span is not None:
            if not isinstance(block, Paragraph):
                return None
            block = replace(
                block,
                runs=delete_in_runs(block.runs, span[0], span[1]),
                revision=block.revision + 1,
            )
        kept.append(block)
    merged_away: str | None = None
    head_len = 0
    if merge_into is not None:
        # The merge names the block that survives; its partner is the next block
        # that survived the removals, already trimmed (this is what the op chain
        # sees when it reaches ``MergeParagraphsOp``).
        for i, block in enumerate(kept):
            if block.id != merge_into:
                continue
            if not isinstance(block, Paragraph) or i + 1 >= len(kept):
                return None
            nxt = kept[i + 1]
            if not isinstance(nxt, Paragraph):
                return None
            head_len = u16_len(text_of_runs(block.runs))
            kept[i] = replace(
                block,
                runs=normalize_runs(
                    (*block.runs, *nxt.runs), _fallback_style(block.runs, head_len)
                ),
                revision=block.revision + 1,
            )
            merged_away = nxt.id
            del kept[i + 1]
            break
        else:
            return None
    if doc.bookmarks:
        rebased = _bulk_delete_bookmarks(
            doc.bookmarks, blocks, keep, trims, merged_away, merge_into, head_len
        )
        if rebased is None:
            return None
        doc = replace(doc, bookmarks=rebased)
    return _with_container_blocks(doc, where, tuple(kept))


def _bulk_delete_bookmarks(
    bookmarks: Mapping[str, BookmarkRange],
    blocks: Sequence[Block],
    keep: Sequence[bool],
    trims: Mapping[str, tuple[int, int]],
    merged_away: str | None,
    merge_into: str | None,
    head_len: int,
) -> dict[str, BookmarkRange] | None:
    """Sweep bookmark endpoints through the collapses the op chain performs.

    A removed block hands its positions to the next surviving block at offset 0
    (``RemoveBlockOp``'s map, cascaded through the chain of removals); a trimmed
    paragraph clamps into ``[start, end - (end - start)]``; the merged-away
    paragraph moves into the surviving one after its head. Returns ``None`` when
    every block went away, so the caller keeps the op path.
    """
    survivors: dict[str, str] = {}
    next_survivor = -1
    for i in range(len(blocks) - 1, -1, -1):
        if keep[i]:
            next_survivor = i
            continue
        forward = next_survivor
        if forward < 0:
            forward = i - 1
            while forward >= 0 and not keep[forward]:
                forward -= 1
        if forward < 0:
            return None
        survivors[blocks[i].id] = blocks[forward].id

    def mapped(p: DocPosition) -> DocPosition:
        survivor = survivors.get(p.block_id)
        if survivor is not None:
            p = DocPosition(block_id=survivor, offset=0)
        span = trims.get(p.block_id)
        if span is not None:
            start, end = span
            if p.offset >= end:
                p = DocPosition(block_id=p.block_id, offset=p.offset - (end - start))
            elif p.offset > start:
                p = DocPosition(block_id=p.block_id, offset=start)
        if merged_away is not None and merge_into is not None and p.block_id == merged_away:
            p = DocPosition(block_id=merge_into, offset=head_len + p.offset)
        return p

    out: dict[str, BookmarkRange] = {}
    for name, rng in bookmarks.items():
        start = mapped(rng.start)
        end = mapped(rng.end)
        out[name] = (
            rng if (start == rng.start and end == rng.end) else BookmarkRange(start=start, end=end)
        )
    return out


def _covered_note_refs(doc: Document, ops: Sequence[Op]) -> list[NoteAt]:
    """Notes whose marker runs a range delete is about to remove.

    OOXML treats the superscript mark as the note's existence, so a drag that
    swallows a marker must take the note with it. Markers are single runs; a
    ``DeleteRangeOp`` covers one when the run sits entirely inside its span
    and a ``RemoveBlockOp`` covers every marker of the dropped paragraph.
    """
    covered: list[NoteAt] = []
    seen: set[str] = set()
    for op in ops:
        span: tuple[int, int] | None
        if isinstance(op, DeleteRangeOp):
            block = block_by_id(doc, op.block_id)
            span = (op.start, op.end)
        elif isinstance(op, RemoveBlockOp):
            block = block_by_id(doc, op.block_id)
            span = None
        else:
            continue
        if block is None or block.kind != "paragraph":
            continue
        off = 0
        for r in block.runs:
            r_end = off + u16_len(r.text)
            ref_id = r.style.footnote_ref or r.style.endnote_ref
            if ref_id and ref_id not in seen and (
                span is None or (off >= span[0] and r_end <= span[1])
            ):
                kind: Literal["footnote", "endnote"] = (
                    "footnote" if r.style.footnote_ref else "endnote"
                )
                seen.add(ref_id)
                covered.append(NoteAt(kind=kind, id=ref_id))
            off = r_end
    return covered


def _note_cleanup_ops(doc: Document, ops: Sequence[Op]) -> list[Op]:
    """Registry drop + renumber for the refs a range delete covers.

    The renumber ``SetRunsOp``s are computed against the POST-delete document
    (the delete ops are replayed into a scratch copy), so the run indexes stay
    valid even when the range removed several markers at once.
    """
    covered = _covered_note_refs(doc, ops)
    if not covered:
        return []
    sim = doc
    for op in ops:
        sim = apply_op(sim, op).doc
    cleanup: list[Op] = []
    pairs: Sequence[
        tuple[
            Literal["footnote_ref", "endnote_ref"],
            dict[str, tuple[NoteBlock, ...]],
            Literal["footnote", "endnote"],
        ]
    ] = (
        ("footnote_ref", doc.footnotes or {}, "footnote"),
        ("endnote_ref", doc.endnotes or {}, "endnote"),
    )
    for ref_key, registry, kind in pairs:
        removed = {n.id for n in covered if n.kind == kind} & registry.keys()
        if not removed:
            continue
        for note_id in sorted(removed):
            if kind == "footnote":
                cleanup.append(SetFootnoteOp(note_id=note_id, paras=None))
            else:
                cleanup.append(SetEndnoteOp(note_id=note_id, paras=None))
        survivors = [
            r
            for r in note_refs_in(body_paragraphs(sim), ref_key)
            if r.id not in removed
        ]
        cfg = _note_numbering(sim, kind)
        edits: dict[str, dict[int, str]] = {}
        for index, ref in enumerate(survivors):
            edits.setdefault(ref.para.id, {})[ref.run_idx] = format_note_number(
                absolute_note_number(index + 1, cfg), cfg.num_fmt
            )
        for para_id, mapping in edits.items():
            para = block_by_id(sim, para_id)
            if para is None or para.kind != "paragraph":
                continue
            if all(para.runs[i].text == text for i, text in mapping.items()):
                continue
            runs = tuple(
                replace(run, text=mapping[i]) if i in mapping else run
                for i, run in enumerate(para.runs)
            )
            cleanup.append(SetRunsOp(block_id=para_id, runs=runs))
    return cleanup


def with_selection_deleted(state: EditorState) -> _SelectionDeleted | None:
    sel = state.selection
    if sel is None:
        return None
    if sel.is_collapsed:
        return _SelectionDeleted(ops=[], at=sel.focus)
    start, _end = ordered_range(state, sel)
    # Object blocks are absent from the paragraph-only ordering index. Order
    # top-level endpoints by their actual container positions instead.
    if block_index_of(state.doc, sel.anchor.block_id) < 0 or block_index_of(
        state.doc, sel.focus.block_id
    ) < 0:
        anchor_loc = container_of(state.doc, sel.anchor.block_id)
        focus_loc = container_of(state.doc, sel.focus.block_id)
        if anchor_loc is not None and focus_loc is not None and anchor_loc.where == focus_loc.where:
            if (anchor_loc.index, sel.anchor.offset) <= (focus_loc.index, sel.focus.offset):
                start, _end = sel.anchor, sel.focus
                first, last = anchor_loc, focus_loc
            else:
                start, _end = sel.focus, sel.anchor
                first, last = focus_loc, anchor_loc
            blocks = container_blocks(state.doc, first.where)
            first_block, last_block = blocks[first.index], blocks[last.index]
            if first_block.kind == "table" or last_block.kind == "table":
                # A partial table endpoint has ambiguous structural semantics.
                # Keep it atomic; Select All is the unambiguous exception.
                end_offset = (
                    u16_len(text_of_block(state.doc, last_block.id))
                    if last_block.kind == "paragraph"
                    else 0
                )
                if not (
                    first.index == 0
                    and last.index == len(blocks) - 1
                    and start.offset == 0
                    and _end.offset == end_offset
                ):
                    return None
    ops = delete_range_ops(state, start, _end)
    if ops is None:
        return None
    # Caret lands at the range start, but when the start is a NON-paragraph block
    # (image/shape) removed whole above, remap to the first surviving paragraph so
    # the caret never points at a deleted block.
    at = start
    c = container_of(state.doc, start.block_id)
    if c is not None:
        sb = container_blocks(state.doc, c.where)[c.index]
        if sb.kind != "paragraph":
            for b in container_blocks(state.doc, c.where)[c.index :]:
                if b.kind == "paragraph":
                    at = DocPosition(block_id=b.id, offset=0)
                    break
    # OOXML: deleting the MARK deletes the note. The range ops above drop the
    # marker text; the cleanup drops the note bodies and renumbers survivors,
    # so a drag-delete cannot orphan a footnote/endnote registry entry.
    notes = (
        _note_cleanup_ops(state.doc, ops)
        if state.doc.footnotes or state.doc.endnotes
        else []
    )
    # A large range delete is one pass over the container instead of one rebuild
    # per op. The bulk path rebases the bookmark ranges itself, so it also
    # covers documents that carry a table of contents' worth of bookmarks.
    if len(notes) == 0 and len(ops) >= _BULK_DELETE_MIN_OPS:
        loc = container_of(state.doc, start.block_id)
        if loc is not None:
            bulk_doc = _bulk_delete_document(state.doc, loc.where, ops)
            if bulk_doc is not None:
                return _SelectionDeleted(ops=[SetDocumentOp(doc=bulk_doc)], at=at, doc=bulk_doc)
    return _SelectionDeleted(ops=[*ops, *notes], at=at)


def tr(
    ops: list[Op], selection_after: DocSelection | None, origin: TransactionOrigin
) -> Transaction:
    return Transaction(ops=ops, selection_after=selection_after, origin=origin)


def _paragraphs_with_style(doc: Document, style_id: str) -> tuple[Paragraph, ...]:
    """Return every paragraph whose named style is ``style_id``."""
    return tuple(p for p in paragraphs_of(doc) if p.style.named_style == style_id)




def add_bookmark_cmd(name: str) -> Command:
    """
    Create or move a bookmark to cover the current selection (or caret = a point
    bookmark). Names are unique; re-adding an existing name moves it.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or len(name.strip()) == 0:
            return None
        start, end = ordered_range(state, sel)
        rng = BookmarkRange(start=start, end=end)
        return tr([SetBookmarkOp(name=name, range=rng)], sel, "command")

    return command


def remove_bookmark_cmd(name: str) -> Command:

    def command(state: EditorState) -> Transaction | None:
        bookmarks = state.doc.bookmarks
        if not bookmarks or name not in bookmarks:
            return None
        return tr([SetBookmarkOp(name=name, range=None)], state.selection, "command")

    return command


def rename_bookmark_cmd(old_name: str, new_name: str) -> Command:
    """
    Rename a bookmark, preserving its range (delete old + set new, one undo step).
    """

    def command(state: EditorState) -> Transaction | None:
        bookmarks = state.doc.bookmarks
        rng = bookmarks.get(old_name) if bookmarks else None
        taken = bool(bookmarks and new_name in bookmarks)
        if rng is None or len(new_name.strip()) == 0 or new_name == old_name or taken:
            return None
        return tr(
            [
                SetBookmarkOp(name=old_name, range=None),
                SetBookmarkOp(name=new_name, range=rng),
            ],
            state.selection,
            "command",
        )

    return command




def insert_text(text: str, origin: TransactionOrigin = "typing") -> Command:

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None or len(text) == 0:
            return None
        op = InsertTextOp(at=base.at, text=text)
        # A pending toggle at a collapsed caret styles the next typed text.
        if state.pending_style is not None:
            block = block_by_id(state.doc, base.at.block_id)
            inherited = style_at_runs(block.runs, base.at.offset) if block else None
            if inherited is not None:
                op = replace(op, style=replace(inherited, **dict(state.pending_style)))
        base.ops.append(op)
        # UTF-16: the caret lands after the inserted text's UTF-16 code units.
        return tr(base.ops, caret(base.at.block_id, base.at.offset + u16_len(text)), origin)

    return command


def _insert_fragment_bulk(
    doc: Document, at: DocPosition, fragment: DocFragment
) -> Transaction | None:
    """Splice a multi-block fragment at a collapsed top-level caret in one pass.

    Builds a fresh ``Document`` whose caret paragraph is split at ``at.offset`` and the
    fragment's blocks are spliced in between, then emits it as a single ``SetDocumentOp``.
    Mirrors the op-chain path's resulting paragraph geometry (head keeps the caret paragraph's
    id and style; intermediate blocks take the fragment's block style; the final fragment
    block shares a paragraph with the post-caret text so the caret sits between them). Returns
    ``None`` when the caret is not a top-level paragraph so the caller falls back to the op
    """
    loc = locate_paragraph(doc, at.block_id)
    if not isinstance(loc, TopLocation):
        return None
    para = doc.blocks[loc.bi]
    if not isinstance(para, Paragraph):
        return None
    head_runs, tail_runs = split_runs_at(para.runs, at.offset)
    carry = _fallback_style(para.runs, at.offset)
    n = len(fragment.blocks)
    head = replace(
        para,
        runs=normalize_runs([*head_runs, *fragment.blocks[0].runs], carry),
        revision=para.revision + 1,
    )
    pieces: list[Block] = [head]
    for i in range(1, n - 1):
        fb = fragment.blocks[i]
        pieces.append(
            Paragraph(
                id=fresh_block_id(),
                revision=0,
                runs=normalize_runs(fb.runs, carry),
                style=fb.style,
            )
        )
    last = fragment.blocks[n - 1]
    tail = Paragraph(
        id=fresh_block_id(),
        revision=0,
        runs=normalize_runs([*last.runs, *tail_runs], carry),
        style=para.style,
    )
    pieces.append(tail)
    blocks = (*doc.blocks[: loc.bi], *pieces, *doc.blocks[loc.bi + 1 :])
    new_doc = replace(doc, blocks=blocks)
    caret_after = caret(tail.id, u16_len(text_of_runs(last.runs)))
    return tr([SetDocumentOp(doc=new_doc)], caret_after, "paste")


def insert_fragment(fragment: DocFragment) -> Command:
    """
    Insert a (possibly multi-paragraph) fragment at the selection. Multi-block
    insertion avoids index-based ops entirely: split at the caret, then grow a
    chain of empty paragraphs by splitting the tail at offset 0 and filling each.

    A multi-block fragment at a collapsed top-level caret takes a bulk path: the
    whole splice is computed in one O(doc) pass and emitted as a single
    ``SetDocumentOp`` (O(1) apply, one undo step). The op-chain fallback below
    emits O(blocks) ops and ``apply_op`` is O(doc) per op, so a whole-document
    paste would be O(doc * blocks) - a full freeze at large scale.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None or len(fragment.blocks) == 0:
            return None
        ops = base.ops
        at = base.at
        # A bulk delete already built the post-delete document; splice into it
        # instead of replaying one RemoveBlockOp per deleted block.
        source = base.doc if base.doc is not None else state.doc
        first = fragment.blocks[0]

        if fragment.inline:
            # UTF-16: inline length is the fragment block's UTF-16 run text length.
            length = u16_len(text_of_runs(first.runs))
            if length == 0:
                return None
            ops.append(InsertRunsOp(at=at, runs=first.runs))
            return tr(ops, caret(at.block_id, at.offset + length), "paste")
        if len(fragment.blocks) > 1 and (base.doc is not None or not ops):
            bulk = _insert_fragment_bulk(source, at, fragment)
            if bulk is not None:
                return bulk
        if is_in_cell(source, at.block_id):
            return None  # multi-paragraph paste needs splits

        tail_ptr = fresh_block_id()
        ops.append(SplitParagraphOp(at=at, new_block_id=tail_ptr))
        if u16_len(text_of_runs(first.runs)) > 0:
            ops.append(InsertRunsOp(at=at, runs=first.runs))
        caret_after = caret(tail_ptr, 0)
        for i in range(1, len(fragment.blocks)):
            fb = fragment.blocks[i]
            is_last = i == len(fragment.blocks) - 1
            if not is_last:
                # ``tail`` currently holds the post-caret text; split it at 0 so
                # ``tail`` becomes an EMPTY paragraph we can fill, and the
                # post-caret text moves into a fresh tail.
                next_tail = fresh_block_id()
                ops.append(
                    SplitParagraphOp(
                        at=DocPosition(block_id=tail_ptr, offset=0), new_block_id=next_tail
                    )
                )
                if u16_len(text_of_runs(fb.runs)) > 0:
                    ops.append(
                        InsertRunsOp(
                            at=DocPosition(block_id=tail_ptr, offset=0), runs=fb.runs
                        )
                    )
                ops.append(SetParaStyleOp(block_id=tail_ptr, patch=_style_patch(fb.style)))
                tail_ptr = next_tail
            else:
                # UTF-16: the final tail caret sits after the block's UTF-16 length.
                length = u16_len(text_of_runs(fb.runs))
                if length > 0:
                    ops.append(
                        InsertRunsOp(
                            at=DocPosition(block_id=tail_ptr, offset=0), runs=fb.runs
                        )
                    )
                caret_after = caret(tail_ptr, length)
        return tr(ops, caret_after, "paste")

    return command


def _block_has_note_marker(block: Block) -> bool:
    """True when a footnote/endnote marker lives anywhere inside ``block``."""
    if isinstance(block, Paragraph):
        return any(
            run.style.footnote_ref is not None or run.style.endnote_ref is not None
            for run in block.runs
        )
    if isinstance(block, TableBlock):
        return any(
            _block_has_note_marker(child)
            for row in block.rows
            for cell in row.cells
            for child in cell.blocks
        )
    if isinstance(block, ShapeBlock) and block.text is not None:
        return any(_block_has_note_marker(p) for p in block.text.blocks)
    return False


def _splice_block_fragment(
    doc: Document, at: DocPosition, fragment: BlockFragment
) -> Transaction | None:
    """Insert whole blocks at ``at`` by rebuilding the container once.

    The caret paragraph is split at ``at.offset``. A non-empty head merges into the first
    pasted paragraph (which keeps the caret paragraph's identity and style, exactly like the
    paragraph splice), a non-empty tail merges into the last pasted paragraph; the pasted
    blocks in between are inserted verbatim with fresh ids. A paragraph at the very end of the
    body is appended when the fragment ends with a non-paragraph, so the document still
    satisfies OOXML's trailing-paragraph rule.
    """
    loc = container_of(doc, at.block_id)
    if loc is None:
        return None
    blocks = container_blocks(doc, loc.where)
    current = blocks[loc.index]
    if not isinstance(current, Paragraph):
        return None
    limit = u16_len(text_of_runs(current.runs))
    if at.offset < 0 or at.offset > limit:
        return None
    cloned = list(clone_blocks(fragment.blocks))
    if not cloned:
        return None

    head_runs = slice_runs(current.runs, 0, at.offset)
    tail_runs = slice_runs(current.runs, at.offset, limit)
    head_len = u16_len(text_of_runs(head_runs))
    pieces: list[Block] = []
    caret_id_used = False

    first = cloned[0]
    if head_runs:
        if isinstance(first, Paragraph):
            cloned[0] = replace(
                first,
                id=current.id,
                style=current.style,
                runs=normalize_runs(
                    (*head_runs, *first.runs), _fallback_style(head_runs, head_len)
                ),
                revision=current.revision + 1,
            )
        else:
            pieces.append(
                replace(
                    current,
                    runs=head_runs,
                    revision=current.revision + 1,
                )
            )
        caret_id_used = True
    elif isinstance(first, Paragraph):
        # The caret paragraph is fully in front of the paste: the first pasted
        # block takes its place (and its document identity), keeping the pasted
        # paragraph formatting instead of the empty shell's.
        cloned[0] = replace(first, id=current.id)
        caret_id_used = True
    pieces.extend(cloned)

    tail_before: int | None = None
    if tail_runs:
        last = pieces[-1]
        if isinstance(last, Paragraph):
            tail_before = u16_len(text_of_runs(last.runs))
            pieces[-1] = replace(
                last,
                runs=normalize_runs(
                    (*last.runs, *tail_runs), _fallback_style(last.runs, tail_before)
                ),
                style=current.style,
                revision=last.revision + 1,
            )
        else:
            tail_para = replace(
                current,
                id=fresh_block_id() if caret_id_used else current.id,
                runs=tail_runs,
                revision=current.revision + 1,
            )
            caret_id_used = True
            pieces.append(tail_para)

    last_block = loc.index + 1 == len(blocks)
    if loc.where == "body" and last_block and not isinstance(pieces[-1], Paragraph):
        # OOXML always keeps a final paragraph after a table/shape/image.
        pieces.append(
            Paragraph(
                id=fresh_block_id() if caret_id_used else current.id,
                revision=0,
                runs=(),
                style=current.style,
            )
        )
        caret_id_used = True

    caret_after: DocPosition | None = None
    if tail_runs and tail_before is not None:
        caret_after = DocPosition(block_id=pieces[-1].id, offset=tail_before)
    else:
        for piece in reversed(pieces):
            if isinstance(piece, Paragraph):
                caret_after = DocPosition(
                    block_id=piece.id, offset=u16_len(text_of_runs(piece.runs))
                )
                break
    if caret_after is None:
        return None

    if doc.bookmarks:
        tail_target = pieces[-1].id if tail_runs else None
        tail_base = (tail_before or 0) if tail_runs else 0
        rebased: dict[str, BookmarkRange] = {}
        for name, rng in doc.bookmarks.items():
            start = _move_after_caret(rng.start, current.id, at.offset, tail_target, tail_base)
            end = _move_after_caret(rng.end, current.id, at.offset, tail_target, tail_base)
            rebased[name] = (
                rng
                if (start == rng.start and end == rng.end)
                else BookmarkRange(start=start, end=end)
            )
        doc = replace(doc, bookmarks=rebased)

    new_blocks = (*blocks[: loc.index], *pieces, *blocks[loc.index + 1 :])
    new_doc = _with_container_blocks(doc, loc.where, tuple(new_blocks))
    after = caret(caret_after.block_id, caret_after.offset)
    return tr([SetDocumentOp(doc=new_doc)], after, "paste")


def insert_block_fragment(fragment: BlockFragment) -> Command:
    """Paste whole blocks, keeping tables, images, shapes and equations.

    The paragraph clipboard fragment carries runs and a paragraph style only, so
    a paste through it drops every non-text block. This command splices the
    original blocks instead, cloning them with fresh ids, in a single
    ``SetDocumentOp`` (one undo step, O(doc) apply).

    It declines - returning ``None`` so the caller can fall back to the
    paragraph fragment - when the fragment carries footnote/endnote markers
    (their note bodies would be duplicated), or when the caret is not a
    top-level paragraph (inside a table cell, say).
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        if base.doc is not None:
            doc = base.doc
        else:
            # A small delete keeps its op chain; replaying it is cheap and gives
            # the same model a bulk delete would have handed over. Its position
            # maps also rebase the bookmarks, which the single ``SetDocumentOp``
            # below would otherwise leave pointing into deleted blocks.
            doc = state.doc
            maps: list[Callable[[DocPosition], DocPosition]] = []
            for op in base.ops:
                res = apply_op(doc, op)
                doc = res.doc
                maps.append(res.map_position)
            if doc.bookmarks:
                doc = replace(doc, bookmarks=_rebase_through(doc.bookmarks, maps))
        if any(_block_has_note_marker(block) for block in fragment.blocks):
            return None
        return _splice_block_fragment(doc, base.at, fragment)

    return command


def _rebase_through(
    bookmarks: Mapping[str, BookmarkRange],
    maps: Sequence[Callable[[DocPosition], DocPosition]],
) -> dict[str, BookmarkRange]:
    """Sweep every bookmark endpoint through a batch's position maps in order."""
    out: dict[str, BookmarkRange] = {}
    for name, rng in bookmarks.items():
        start, end = rng.start, rng.end
        for map_position in maps:
            start = map_position(start)
            end = map_position(end)
        out[name] = (
            rng if (start == rng.start and end == rng.end) else BookmarkRange(start=start, end=end)
        )
    return out


def _move_after_caret(
    p: DocPosition, block_id: str, offset: int, target: str | None, base: int
) -> DocPosition:
    """Move a position that sat after the caret into the pasted-over tail."""
    if p.block_id != block_id or p.offset <= offset or target is None:
        return p
    return DocPosition(block_id=target, offset=base + (p.offset - offset))


def _marker_covered(doc: Document, block_id: str, start: int, end: int) -> NoteAt | None:
    """The note whose marker run sits entirely inside ``[start, end)``.

    Markers are single superscript runs, so a grapheme delete over one is
    always a full cover; the check keeps plain text deletes untouched.
    """
    block = block_by_id(doc, block_id)
    if block is None or block.kind != "paragraph":
        return None
    off = 0
    for r in block.runs:
        r_end = off + u16_len(r.text)
        if off >= start and r_end <= end:
            if r.style.footnote_ref:
                return NoteAt(kind="footnote", id=r.style.footnote_ref)
            if r.style.endnote_ref:
                return NoteAt(kind="endnote", id=r.style.endnote_ref)
        off = r_end
    return None


def delete_backward() -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        if not sel.is_collapsed:
            # the Python model differ: body<->cell drags (solidwriting/input/selection_controller)
            # and stale block ids make `delete_range_ops` return None. Mirror the
            # `insert_text` guard and treat it as a no-op instead of asserting.
            base = with_selection_deleted(state)
            if base is None:
                return None
            return tr(base.ops, caret(base.at.block_id, base.at.offset), "typing")
        block_id = sel.focus.block_id
        offset = sel.focus.offset
        if offset > 0:
            start = prev_grapheme(text_of_block(state.doc, block_id), offset)
            # OOXML: deleting the MARK deletes the note. An exact marker grapheme
            # routes through delete_note_cmd (drop + renumber + registry in one
            # transaction) instead of leaving an orphaned note body behind.
            marker = _marker_covered(state.doc, block_id, start, offset)
            if marker is not None:
                noted = delete_note_cmd(marker.kind, marker.id)(state)
                if noted is not None:
                    return tr(noted.ops, caret(block_id, start), "typing")
            return tr(
                [DeleteRangeOp(block_id=block_id, start=start, end=offset)],
                caret(block_id, start),
                "typing",
            )
        # At paragraph start: merge with the previous block in the SAME container
        # (body or band story; cells merge only WITHIN their own cell).
        found = container_of(state.doc, block_id)
        if found is None:
            loc = locate_paragraph(state.doc, block_id)
            if isinstance(loc, CellLocation) and loc.pi > 0:
                table_block = container_blocks(state.doc, loc.where)[loc.bi]
                if not isinstance(table_block, TableBlock):
                    return None
                row = table_block.rows[loc.ri]
                cell = row.cells[loc.ci]
                prev_block = cell.blocks[loc.pi - 1]
                if prev_block.kind == "image":
                    # Backspace before an image inside a cell deletes the image.
                    cells = list(row.cells)
                    cells[loc.ci] = replace(
                        cell, blocks=tuple(b for b in cell.blocks if b.id != prev_block.id)
                    )
                    return tr(
                        [
                            SetTableRowOp(
                                table_id=table_block.id,
                                row_index=loc.ri,
                                row=replace(row, cells=tuple(cells)),
                            )
                        ],
                        caret(block_id, 0),
                        "command",
                    )
                if prev_block.kind != "paragraph":
                    return None
                return tr(
                    [MergeParagraphsOp(first_block_id=prev_block.id)],
                    caret(prev_block.id, u16_len(text_of_runs(prev_block.runs))),
                    "command",
                )
            if isinstance(loc, ShapeLocation) and loc.pi > 0:
                # Inside a shape's text box body: merge with the previous paragraph in
                # the SAME box; the box boundary stops backspace at its first
                # paragraph.
                shape_block = container_blocks(state.doc, loc.where)[loc.bi]
                if not isinstance(shape_block, ShapeBlock) or shape_block.text is None:
                    return None
                prev_block = shape_block.text.blocks[loc.pi - 1]
                return tr(
                    [MergeParagraphsOp(first_block_id=prev_block.id)],
                    caret(prev_block.id, u16_len(text_of_runs(prev_block.runs))),
                    "command",
                )
            if isinstance(loc, (FootnoteLocation, EndnoteLocation)) and loc.pi > 0:
                # Footnote and endnote paragraph merges; the op layer already
                # applies both, only this backspace branch was missing it, so
                # a line added inside a note could never be backspaced away.
                registry = (
                    state.doc.footnotes
                    if isinstance(loc, FootnoteLocation)
                    else state.doc.endnotes
                ) or {}
                note_paras = registry[loc.note_id]
                prev_note = note_paras[loc.pi - 1]
                if not isinstance(prev_note, Paragraph):
                    return None
                return tr(
                    [MergeParagraphsOp(first_block_id=prev_note.id)],
                    caret(prev_note.id, u16_len(text_of_runs(prev_note.runs))),
                    "command",
                )
            # first paragraph of a cell/text box: the boundary stops backspace
            return None
        # OOXML's ladder: list level/membership goes first...
        ladder = list_backspace_ladder(state)
        if ladder is not None:
            return ladder
        # ...then Backspace at the start of a page/column-break paragraph removes
        # the BREAK; the paragraphs merge only on the next press.
        here_blocks = container_blocks(state.doc, found.where)
        here = here_blocks[found.index] if found.index < len(here_blocks) else None
        if isinstance(here, Paragraph) and here.style.page_break_before is True:
            return tr(
                [SetParaStyleOp(block_id=block_id, patch={"page_break_before": False})],
                caret(block_id, 0),
                "command",
            )
        if isinstance(here, Paragraph) and here.style.column_break_before is True:
            return tr(
                [SetParaStyleOp(block_id=block_id, patch={"column_break_before": False})],
                caret(block_id, 0),
                "command",
            )
        # No previous block: guard instead of wrapping around.
        prev = here_blocks[found.index - 1] if found.index - 1 >= 0 else None
        if prev is None:
            return None
        if prev.kind == "image":
            # Backspace before an image deletes the image.
            return tr([RemoveBlockOp(block_id=prev.id)], caret(block_id, 0), "command")
        if prev.kind != "paragraph":
            return None  # table boundary: stop
        # UTF-16: merge caret offset is the previous block's UTF-16 run length.
        prev_len = u16_len(text_of_runs(prev.runs))
        return tr(
            [MergeParagraphsOp(first_block_id=prev.id)],
            caret(prev.id, prev_len),
            "command",  # structural deletes don't coalesce with typing
        )

    return command


def delete_word_backward() -> Command:
    """Delete from the caret back to the start of the previous word."""

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        if not sel.is_collapsed:
            return delete_backward()(state)
        block_id = sel.focus.block_id
        offset = sel.focus.offset
        if offset <= 0:
            return delete_backward()(state)
        text = text_of_block(state.doc, block_id)
        start = prev_word_start(text, offset)
        if start >= offset:
            return delete_backward()(state)
        marker = _marker_covered(state.doc, block_id, start, offset)
        if marker is not None:
            noted = delete_note_cmd(marker.kind, marker.id)(state)
            if noted is not None:
                return tr(noted.ops, caret(block_id, start), "command")
        return tr(
            [DeleteRangeOp(block_id=block_id, start=start, end=offset)],
            caret(block_id, start),
            "command",
        )

    return command


def delete_word_forward() -> Command:
    """Delete from the caret forward to the end of the next word."""

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        if not sel.is_collapsed:
            return delete_forward()(state)
        block_id = sel.focus.block_id
        offset = sel.focus.offset
        text = text_of_block(state.doc, block_id)
        if offset >= u16_len(text):
            return delete_forward()(state)
        end = next_word_end(text, offset)
        if end <= offset:
            return delete_forward()(state)
        marker = _marker_covered(state.doc, block_id, offset, end)
        if marker is not None:
            noted = delete_note_cmd(marker.kind, marker.id)(state)
            if noted is not None:
                return tr(noted.ops, caret(block_id, offset), "command")
        return tr(
            [DeleteRangeOp(block_id=block_id, start=offset, end=end)],
            caret(block_id, offset),
            "command",
        )

    return command


def delete_forward() -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        if not sel.is_collapsed:
            # yield no ops, so mirror the `insert_text` guard and no-op.
            base = with_selection_deleted(state)
            if base is None:
                return None
            return tr(base.ops, caret(base.at.block_id, base.at.offset), "typing")
        block_id = sel.focus.block_id
        offset = sel.focus.offset
        text = text_of_block(state.doc, block_id)
        # UTF-16: compare the caret offset against the block's UTF-16 length.
        if offset < u16_len(text):
            end = next_grapheme(text, offset)
            # OOXML: deleting the MARK deletes the note (same routing as backspace).
            marker = _marker_covered(state.doc, block_id, offset, end)
            if marker is not None:
                noted = delete_note_cmd(marker.kind, marker.id)(state)
                if noted is not None:
                    return tr(noted.ops, caret(block_id, offset), "typing")
            return tr(
                [DeleteRangeOp(block_id=block_id, start=offset, end=end)],
                caret(block_id, offset),
                "typing",
            )
        found = container_of(state.doc, block_id)
        if found is None:
            loc = locate_paragraph(state.doc, block_id)
            if isinstance(loc, CellLocation):
                table_block = container_blocks(state.doc, loc.where)[loc.bi]
                if isinstance(table_block, TableBlock):
                    row = table_block.rows[loc.ri]
                    cell = row.cells[loc.ci]
                    if loc.pi + 1 < len(cell.blocks):
                        next_block = cell.blocks[loc.pi + 1]
                        if next_block.kind == "image":
                            cells = list(row.cells)
                            cells[loc.ci] = replace(
                                cell,
                                blocks=tuple(
                                    b for b in cell.blocks if b.id != next_block.id
                                ),
                            )
                            return tr(
                                [
                                    SetTableRowOp(
                                        table_id=table_block.id,
                                        row_index=loc.ri,
                                        row=replace(row, cells=tuple(cells)),
                                    )
                                ],
                                caret(block_id, offset),
                                "command",
                            )
                        if next_block.kind == "paragraph":
                            return tr(
                                [MergeParagraphsOp(first_block_id=block_id)],
                                caret(block_id, offset),
                                "command",
                            )
            # Inside a shape's text box body: merge with the next paragraph in the box.
            if isinstance(loc, ShapeLocation):
                shape_block = container_blocks(state.doc, loc.where)[loc.bi]
                if (
                    isinstance(shape_block, ShapeBlock)
                    and shape_block.text is not None
                    and loc.pi + 1 < len(shape_block.text.blocks)
                ):
                    return tr(
                        [MergeParagraphsOp(first_block_id=block_id)],
                        caret(block_id, offset),
                        "command",
                    )
            return None
        following = here_after(container_blocks(state.doc, found.where), found.index)
        if following is None:
            return None
        if following.kind == "image":
            return tr(
                [RemoveBlockOp(block_id=following.id)], caret(block_id, offset), "command"
            )
        if following.kind != "paragraph":
            return None
        return tr(
            [MergeParagraphsOp(first_block_id=block_id)],
            caret(block_id, offset),
            "command",
        )

    return command


def here_after(blocks: tuple[Block, ...], index: int) -> Block | None:
    return blocks[index + 1] if index + 1 < len(blocks) else None


def _top_paragraph_at(doc: Document, block_id: str) -> tuple[int, Paragraph] | None:
    """Resolve a top-level body paragraph and its index in one linear pass.

    The first Enter after opening or clicking elsewhere has no edited-paragraph
    object to reuse. Building the whole paragraph id map for that one lookup
    costs ~1.7 s in profile on a 64k-page document; scanning the top-level
    blocks costs a fraction of that and also yields the block index the split
    op needs. Nested paragraphs (tables, shapes, bands) miss and fall back to
    ``block_by_id``.
    """
    for index, block in enumerate(doc.blocks):
        if block.id == block_id and isinstance(block, Paragraph):
            return index, block
    return None


def split_paragraph() -> Command:

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        # The runtime keeps the paragraph the previous local edit produced at
        # the caret. Resolving it again through block_by_id rebuilds the whole
        # id map after a structural edit (905k paragraphs at 64k pages) for an
        # id the edit just created; use the object when it still matches.
        split_block = state.focus_block
        at_index: int | None = None
        if split_block is not None and split_block.id == base.at.block_id:
            from solidwriting.model.text import warm_top_paragraph_index

            warm_idx = warm_top_paragraph_index(state.doc, split_block.id)
            if (
                warm_idx is not None
                and 0 <= warm_idx < len(state.doc.blocks)
                and state.doc.blocks[warm_idx] is split_block
            ):
                at_index = warm_idx
            else:
                # Fallback scan for cold documents or non-top-level paragraphs.
                for i in range(len(state.doc.blocks) - 1, -1, -1):
                    if state.doc.blocks[i] is split_block:
                        at_index = i
                        break
        else:
            # First Enter after opening or clicking elsewhere: one scan of the
            # top-level blocks replaces the full paragraph-index build.
            found = _top_paragraph_at(state.doc, base.at.block_id)
            if found is not None:
                at_index, split_block = found
            else:
                split_block = block_by_id(state.doc, base.at.block_id)
        # Enter on an EMPTY list paragraph exits the list instead of splitting (OOXML).
        if len(base.ops) == 0:
            if (
                split_block is not None
                and split_block.style.list is not None
                and u16_len(text_of_runs(split_block.runs)) == 0
            ):
                return tr(
                    [SetParaStyleOp(block_id=split_block.id, patch={"list": None})],
                    state.selection,
                    "command",
                )
        # Works everywhere: body, band stories, AND table cells (the op splices
        # within the cell's paragraph list) - multi-paragraph cells, like OOXML.
        # List membership is inherited by the split (style is cloned). A block-level
        # content control wrapping this paragraph is inherited too, so Enter inside a
        # block-level SDT keeps the new paragraph in the control (carry its sdt_path).
        new_block_id = fresh_block_id()
        base.ops.append(
            SplitParagraphOp(
                at=base.at,
                new_block_id=new_block_id,
                at_index=at_index,
                # conditional spread: only carried when the tail has a block path.
                new_sdt_path=(
                    split_block.sdt_path
                    if split_block is not None and split_block.sdt_path
                    else None
                ),
            )
        )
        return tr(base.ops, caret(new_block_id, 0), "command")

    return command




def selected_top_level_paragraphs(state: EditorState) -> tuple[Paragraph, ...]:
    """
    Paragraphs covered by the selection that can take a list: top-level body
    paragraphs and body table-cell paragraphs (OOXML numbers a list straight
    through cells in reading order). Bands and footnotes are excluded.
    """
    out: list[Paragraph] = []
    seen: set[str] = set()
    for seg in selected_segments(state):
        if seg.block.id in seen:
            continue
        seen.add(seg.block.id)
        loc = locate_paragraph(state.doc, seg.block.id)
        if isinstance(loc, TopLocation) or (
            isinstance(loc, CellLocation) and loc.where == "body"
        ):
            out.append(seg.block)
    return tuple(out)


def toggle_list_by_id(list_id: str, make_def: Callable[[], ListDefinition]) -> Command:
    """
    Toggle the covered paragraphs into (or out of) the list ``list_id``,
    materializing its definition on first use. Shared by the bullet /
    numbered / multilevel buttons.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        paragraphs = selected_top_level_paragraphs(state)
        if len(paragraphs) == 0:
            return None
        all_in = all(
            p.style.list is not None and p.style.list.list_id == list_id
            for p in paragraphs
        )
        ops: list[Op] = []
        if not all_in and not (state.doc.lists and list_id in state.doc.lists):
            ops.append(SetListDefinitionOp(list_id=list_id, def_=make_def()))
        for p in paragraphs:
            if all_in:
                patch: dict[str, Any] = {"list": None}
            else:
                level = p.style.list.level if p.style.list is not None else 0
                patch = {
                    "list": ParaListRef(list_id=list_id, level=level),
                    "indent_first_line_px": 0,
                }
            ops.append(SetParaStyleOp(block_id=p.id, patch=patch))
        return tr(ops, sel, "command")

    return command


def toggle_list(kind: Literal["bullet", "decimal"]) -> Command:
    list_id = DEFAULT_BULLET_LIST_ID if kind == "bullet" else DEFAULT_NUMBER_LIST_ID
    return toggle_list_by_id(list_id, lambda: default_list_definition(kind))


def restart_list_numbering() -> Command:
    """Restart the caret's list numbering while preserving its level definitions.

    The list definition is cloned under a fresh list id with its levels and
    style links copied unchanged, and the caret paragraph is repointed to the
    clone so the layout engine starts a new counter stack at each level's own
    start. A caret outside a list, or a list with no stored definition, is a
    no-op.
    """

    def command(state: EditorState) -> Transaction | None:
        selection = state.selection
        if selection is None:
            return None
        paragraph = block_by_id(state.doc, selection.focus.block_id)
        if paragraph is None or paragraph.style.list is None:
            return None
        source_id = paragraph.style.list.list_id
        definition = (state.doc.lists or {}).get(source_id)
        if definition is None:
            return None
        clone_id = fresh_id()
        clone = ListDefinition(
            id=clone_id,
            levels=definition.levels,
            style_link=definition.style_link,
            num_style_link=definition.num_style_link,
        )
        return tr(
            [
                SetListDefinitionOp(list_id=clone_id, def_=clone),
                SetParaStyleOp(
                    block_id=paragraph.id,
                    patch={
                        "list": ParaListRef(
                            list_id=clone_id,
                            level=paragraph.style.list.level,
                        )
                    },
                ),
            ],
            selection,
            "command",
        )

    return command


def apply_list_style_cmd(def_: ListDefinition) -> Command:
    """
    Apply a SPECIFIC list style (bullet glyph / number format) from the list
    pickers. Unlike toggle_list this always sets the style (re)materializing its
    definition - picking a style never toggles the list off.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        paragraphs = selected_top_level_paragraphs(state)
        if len(paragraphs) == 0:
            return None
        ops: list[Op] = [SetListDefinitionOp(list_id=def_.id, def_=def_)]
        for p in paragraphs:
            level = p.style.list.level if p.style.list is not None else 0
            ops.append(
                SetParaStyleOp(
                    block_id=p.id,
                    patch={
                        "list": ParaListRef(list_id=def_.id, level=level),
                        "indent_first_line_px": 0,
                    },
                )
            )
        return tr(ops, sel, "command")

    return command


def upsert_list_definition(def_: ListDefinition) -> Command:
    """
    Create or replace a list definition (the List style constructor). No content
    re-patch is needed: markers are read live from Document.lists at layout time.
    Undoable via the ``SetListDefinitionOp`` inverse.
    """

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetListDefinitionOp(list_id=def_.id, def_=def_)], state.selection, "command"
        )

    return command


def delete_list_definition(list_id: str) -> Command:
    """
    Delete a list definition. Paragraphs still referencing it fall back to the
    layout engine's default marker rendering.
    """

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetListDefinitionOp(list_id=list_id, def_=None)], state.selection, "command"
        )

    return command


def toggle_multilevel_list() -> Command:
    """
    Apply (or remove) a legal-style multilevel numbered list (1 / 1.1 / 1.1.1).
    """
    return toggle_list_by_id(DEFAULT_MULTILEVEL_LIST_ID, multilevel_list_definition)


def change_list_level(delta: Literal[1, -1]) -> Command:
    """
    Tab / Shift+Tab at the start of a list paragraph: demote / promote.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        paragraphs = tuple(
            p for p in selected_top_level_paragraphs(state) if p.style.list is not None
        )
        if len(paragraphs) == 0:
            return None
        ops: list[Op] = []
        for p in paragraphs:
            assert p.style.list is not None  # filtered above
            ref = p.style.list
            ops.append(
                SetParaStyleOp(
                    block_id=p.id,
                    patch={
                        "list": ParaListRef(
                            list_id=ref.list_id,
                            level=max(0, min(8, ref.level + delta)),
                        )
                    },
                )
            )
        return tr(ops, sel, "command")

    return command


def list_backspace_ladder(state: EditorState) -> Transaction | None:
    """
    Backspace at the start of a list paragraph: demote, then leave the list -
    OOXML's ladder, ahead of page-break removal and paragraph merging.
    """
    sel = state.selection
    if sel is None or not sel.is_collapsed or sel.focus.offset != 0:
        return None
    block = block_by_id(state.doc, sel.focus.block_id)
    if block is None:
        return None
    ref = block.style.list
    if ref is None:
        return None
    found = container_of(state.doc, block.id)
    if found is None or found.where != "body":
        return None
    patch: dict[str, Any]
    if ref.level > 0:
        patch = {"list": ParaListRef(list_id=ref.list_id, level=ref.level - 1)}
    else:
        patch = {"list": None}
    return tr([SetParaStyleOp(block_id=block.id, patch=patch)], sel, "command")




def _resolved_columns(props: SectionPatch, doc: Document) -> ColumnsSpec | None:
    """
    ``columns`` is the ONE tri-state SectionPatch field: MISSING inherits,
    ``None`` is the explicit "single column".
    """
    cols = props.columns
    if isinstance(cols, MissingType):
        return doc.section.columns
    return cols


def clone_columns(columns: ColumnsSpec | None) -> ColumnsSpec | None:
    if columns is None:
        return None
    if columns.cols is None:
        return replace(columns)
    return replace(columns, cols=tuple(replace(c) for c in columns.cols))


def section_geometry_at(doc: Document, from_index: int) -> SectionGeometry:
    """
    Page-setup geometry of the section containing top-level block ``from_index``:
    the first section-break paragraph at/after it terminates that section;
    none → the document-final section (``doc.section``).
    """
    for i in range(from_index, len(doc.blocks)):
        b = doc.blocks[i]
        if b.kind == "paragraph" and b.style.section_break is not None:
            br = b.style.section_break
            p = br.props
            return SectionGeometry(
                page_width_px=(
                    p.page_width_px
                    if p.page_width_px is not None
                    else doc.section.page_width_px
                ),
                page_height_px=(
                    p.page_height_px
                    if p.page_height_px is not None
                    else doc.section.page_height_px
                ),
                margin_px=replace(
                    p.margin_px if p.margin_px is not None else doc.section.margin_px
                ),
                columns=clone_columns(_resolved_columns(p, doc)),
                # restart is per-section, never inherited
                page_number_start=p.page_number_start,
                header_distance_px=(
                    p.header_distance_px
                    if p.header_distance_px is not None
                    else doc.section.header_distance_px
                ),
                footer_distance_px=(
                    p.footer_distance_px
                    if p.footer_distance_px is not None
                    else doc.section.footer_distance_px
                ),
                page_color_hex=(
                    p.page_color_hex
                    if p.page_color_hex is not None
                    else doc.section.page_color_hex
                ),
                page_borders=(
                    p.page_borders
                    if p.page_borders is not None
                    else doc.section.page_borders
                ),
                # The break type lives directly on the break paragraph (never inherited);
                # the default "nextPage" seeds the dialog's "Next page" option.
                break_type=br.type,
                line_numbering=replace(p.line_numbering) if p.line_numbering else None,
                gutter_px=(
                    p.gutter_px if p.gutter_px is not None else doc.section.gutter_px
                ),
                # w:vAlign - the break's own value, else inherit the document's.
                valign=p.valign if p.valign is not None else doc.section.valign,
            )
    return SectionGeometry(
        page_width_px=doc.section.page_width_px,
        page_height_px=doc.section.page_height_px,
        margin_px=replace(doc.section.margin_px),
        columns=clone_columns(doc.section.columns),
        page_number_start=doc.section.page_number_start,
        header_distance_px=doc.section.header_distance_px,
        footer_distance_px=doc.section.footer_distance_px,
        page_color_hex=doc.section.page_color_hex,
        page_borders=doc.section.page_borders,
        break_type=doc.section.break_type,
        line_numbering=replace(doc.section.line_numbering)
        if doc.section.line_numbering
        else None,
        gutter_px=doc.section.gutter_px,
        valign=doc.section.valign,
    )


def insert_section_break() -> Command:
    """
    Insert a next-page section break at the caret: split, then mark the FIRST
    half as the section terminator (OOXML sectPr placement). The break snapshots
    the current section's geometry so later page-setup changes to the following
    section don't retroactively reshape this one. Bands stay inherited.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        c = container_of(state.doc, base.at.block_id)
        if c is None or c.where != "body":
            return None  # top-level body paragraphs only
        block = block_by_id(state.doc, base.at.block_id)
        if block is None:
            return None
        geo = section_geometry_at(state.doc, c.index)
        # Build the SectionPatch field by field: only non-None geometry fields
        # are written.
        props = SectionPatch(
            page_width_px=geo.page_width_px,
            page_height_px=geo.page_height_px,
            margin_px=geo.margin_px,
            columns=geo.columns,
            page_number_start=geo.page_number_start,
            header_distance_px=geo.header_distance_px,
            footer_distance_px=geo.footer_distance_px,
            page_color_hex=geo.page_color_hex,
            page_borders=geo.page_borders,
            line_numbering=replace(geo.line_numbering) if geo.line_numbering else None,
            gutter_px=geo.gutter_px,
        )
        new_block_id = fresh_block_id()
        # The tail must not clone an existing section break (splitting the break
        # paragraph itself would otherwise duplicate the section).
        base.ops.append(
            SplitParagraphOp(
                at=base.at,
                new_block_id=new_block_id,
                new_style=replace(block.style, section_break=None),
            )
        )
        base.ops.append(
            SetParaStyleOp(
                block_id=base.at.block_id,
                patch={
                    "section_break": SectionBreak(type="nextPage", props=props)
                },
            )
        )
        return tr(base.ops, caret(new_block_id, 0), "command")

    return command


def _outside_body(loc: object) -> bool:
    if isinstance(loc, (BandLocation, FootnoteLocation, EndnoteLocation)):
        return True
    return isinstance(loc, CellLocation) and loc.where != "body"


# Page-setup limits in points: page sides 7.2..1584 pt, text
# room 36 pt, column gap 0..300 pt with widths >= 18 pt, line-number distance
# 0..MAX_PAGE_SIDE and start 1..32767 / count_by 1..100, page border width
# 0.25..6 pt and space 0..31 pt, page number start <= 100_000.
MIN_PAGE_SIDE_PX: Final[float] = pt_to_px(7.2)
MAX_PAGE_SIDE_PX: Final[float] = pt_to_px(1584.0)
MIN_TEXT_ROOM_PX: Final[float] = pt_to_px(36.0)
MAX_COLUMN_GAP_PX: Final[float] = pt_to_px(300.0)
MIN_COLUMN_WIDTH_PX: Final[float] = pt_to_px(18.0)
MIN_PAGE_BORDER_WIDTH_PX: Final[float] = pt_to_px(0.25)
MAX_PAGE_BORDER_WIDTH_PX: Final[float] = pt_to_px(6.0)
MAX_BORDER_SPACE_PX: Final[float] = pt_to_px(31.0)
MAX_COLUMN_COUNT: Final[int] = 12
MAX_PAGE_NUMBER_START: Final[int] = 100_000
MAX_LINE_NUMBER_START: Final[int] = 32_767
MAX_LINE_NUMBER_COUNT_BY: Final[int] = 100


def _clamp_setup(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


def _checked_page_setup(geometry: SectionGeometry) -> SectionGeometry | None:
    """Validate and clamp page-setup geometry to the supported ranges.

    Returns ``None`` when any numeric field is non-finite or when the margins
    and gutter leave less than the minimum text room on the page.
    """
    margins = geometry.margin_px
    columns = geometry.columns
    line_numbers = geometry.line_numbering
    borders = geometry.page_borders

    numeric_fields: list[float | None] = [
        geometry.page_width_px,
        geometry.page_height_px,
        margins.top,
        margins.bottom,
        margins.left,
        margins.right,
        geometry.gutter_px,
        geometry.header_distance_px,
        geometry.footer_distance_px,
        columns.gap_px if columns is not None else None,
        line_numbers.distance_px if line_numbers is not None else None,
    ]
    if columns is not None and columns.cols is not None:
        for entry in columns.cols:
            numeric_fields.extend((entry.width_px, entry.space_after_px))
    if borders is not None:
        for edge in (borders.top, borders.right, borders.bottom, borders.left):
            if edge is not None:
                numeric_fields.extend((edge.width_px, edge.space_px))
    if any(
        value is not None and not math.isfinite(value) for value in numeric_fields
    ):
        return None

    width = _clamp_setup(geometry.page_width_px, MIN_PAGE_SIDE_PX, MAX_PAGE_SIDE_PX)
    height = _clamp_setup(geometry.page_height_px, MIN_PAGE_SIDE_PX, MAX_PAGE_SIDE_PX)
    top = max(margins.top, 0.0)
    bottom = max(margins.bottom, 0.0)
    left = max(margins.left, 0.0)
    right = max(margins.right, 0.0)
    gutter = _clamp_setup(geometry.gutter_px, 0.0, MAX_PAGE_SIDE_PX)
    header = (
        None
        if geometry.header_distance_px is None
        else _clamp_setup(geometry.header_distance_px, 0.0, height)
    )
    footer = (
        None
        if geometry.footer_distance_px is None
        else _clamp_setup(geometry.footer_distance_px, 0.0, height)
    )

    minimum_width_room = min(MIN_TEXT_ROOM_PX, width)
    minimum_height_room = min(MIN_TEXT_ROOM_PX, height)
    if (
        left + right + gutter > width - minimum_width_room
        or top + bottom > height - minimum_height_room
    ):
        return None

    adjusted_columns: ColumnsSpec | None = None
    if columns is not None:
        gap = _clamp_setup(columns.gap_px, 0.0, MAX_COLUMN_GAP_PX)
        entries = list(columns.cols or ())[:MAX_COLUMN_COUNT]
        for index, entry in enumerate(entries):
            entries[index] = replace(
                entry,
                width_px=_clamp_setup(
                    entry.width_px, MIN_COLUMN_WIDTH_PX, MAX_PAGE_SIDE_PX
                ),
                space_after_px=_clamp_setup(
                    entry.space_after_px, 0.0, MAX_COLUMN_GAP_PX
                ),
            )
        if len(entries) > 1:
            adjusted_columns = replace(
                columns, count=len(entries), gap_px=gap, cols=tuple(entries)
            )
        else:
            count = min(max(columns.count, 1), MAX_COLUMN_COUNT)
            adjusted_columns = replace(columns, count=count, gap_px=gap, cols=None)

    adjusted_line_numbers = None
    if line_numbers is not None:
        count_by = line_numbers.count_by
        start = line_numbers.start
        distance = line_numbers.distance_px
        adjusted_line_numbers = replace(
            line_numbers,
            count_by=(
                None
                if count_by is None
                else min(max(count_by, 1), MAX_LINE_NUMBER_COUNT_BY)
            ),
            start=(
                None
                if start is None
                else min(max(start, 1), MAX_LINE_NUMBER_START)
            ),
            distance_px=(
                None
                if distance is None
                else _clamp_setup(distance, 0.0, MAX_PAGE_SIDE_PX)
            ),
        )

    adjusted_borders = None
    if borders is not None:

        def adjust_edge(edge: PageBorderEdge | None) -> PageBorderEdge | None:
            if edge is None:
                return None
            clamped_width = _clamp_setup(
                edge.width_px, MIN_PAGE_BORDER_WIDTH_PX, MAX_PAGE_BORDER_WIDTH_PX
            )
            space = edge.space_px
            return replace(
                edge,
                width_px=clamped_width,
                space_px=(
                    None
                    if space is None
                    else _clamp_setup(space, 0.0, MAX_BORDER_SPACE_PX)
                ),
            )

        adjusted_borders = replace(
            borders,
            top=adjust_edge(borders.top),
            right=adjust_edge(borders.right),
            bottom=adjust_edge(borders.bottom),
            left=adjust_edge(borders.left),
        )

    page_number_start = (
        None
        if geometry.page_number_start is None
        else min(geometry.page_number_start, MAX_PAGE_NUMBER_START)
    )

    return replace(
        geometry,
        page_width_px=width,
        page_height_px=height,
        margin_px=PageMargins(top=top, right=right, bottom=bottom, left=left),
        columns=adjusted_columns,
        page_number_start=page_number_start,
        header_distance_px=header,
        footer_distance_px=footer,
        page_borders=adjusted_borders,
        line_numbering=adjusted_line_numbers,
        gutter_px=gutter,
        valign=geometry.valign,
    )


def apply_page_setup(
    geometry: SectionGeometry, *, mirror_margins: bool | None = None
) -> Command:
    """Apply page-setup geometry to the section governing the caret.

    The target is the terminating section-break paragraph when one exists
    ahead of the caret, otherwise ``doc.section``. Passing ``mirror_margins``
    also sets the document-wide mirror flag in the same transaction; ``None``
    leaves that flag untouched.

    Geometry is validated and clamped by :func:`_checked_page_setup` first. A
    non-finite number or margins leaving no room for text makes the command a
    no-op.
    """
    checked = _checked_page_setup(geometry)
    if checked is None:

        def refused(state: EditorState) -> Transaction | None:
            del state
            return None

        return refused
    geometry = checked

    def command(state: EditorState) -> Transaction | None:
        selection = state.selection
        leading_ops: list[Op] = []
        if (
            mirror_margins is not None
            and state.doc.mirror_margins != mirror_margins
        ):
            leading_ops.append(
                SetDocumentOp(doc=replace(state.doc, mirror_margins=mirror_margins))
            )

        def finish(rest: list[Op]) -> Transaction | None:
            return tr(leading_ops + rest, selection, "command")

        start_index = 0
        if selection is not None:
            location = locate_paragraph(state.doc, selection.focus.block_id)
            if _outside_body(location):
                return finish([SetSectionPropsOp(geometry=geometry)])
            if isinstance(location, (TopLocation, CellLocation, ShapeLocation)):
                start_index = location.bi
        for index in range(start_index, len(state.doc.blocks)):
            block = state.doc.blocks[index]
            if block.kind == "paragraph" and block.style.section_break is not None:
                existing = block.style.section_break.props
                props = replace(
                    existing,
                    page_width_px=geometry.page_width_px,
                    page_height_px=geometry.page_height_px,
                    margin_px=geometry.margin_px,
                    columns=geometry.columns,
                    page_number_start=geometry.page_number_start,
                    header_distance_px=geometry.header_distance_px,
                    footer_distance_px=geometry.footer_distance_px,
                    page_color_hex=geometry.page_color_hex,
                    page_borders=geometry.page_borders,
                    line_numbering=geometry.line_numbering,
                    gutter_px=geometry.gutter_px,
                    valign=geometry.valign,
                )
                return finish(
                    [
                        SetParaStyleOp(
                            block_id=block.id,
                            patch={
                                "section_break": SectionBreak(
                                    type=geometry.break_type or "nextPage",
                                    props=props,
                                )
                            },
                        )
                    ]
                )
        return finish([SetSectionPropsOp(geometry=geometry)])

    return command


def page_setup_at(state: EditorState) -> SectionGeometry:
    sel = state.selection
    from_index = 0
    if sel is not None:
        loc = locate_paragraph(state.doc, sel.focus.block_id)
        if _outside_body(loc):
            from_index = len(state.doc.blocks)  # → doc.section
        elif isinstance(loc, (TopLocation, CellLocation, ShapeLocation)):
            from_index = loc.bi
    return section_geometry_at(state.doc, from_index)


def default_style_paragraphs(doc: Document) -> tuple[Paragraph, ...]:
    """
    Paragraphs on the document's default style chain - the target of OOXML's
    Design > Paragraph Spacing gallery. Everything styled (Heading 1, Title,
    Quote, Code, ...) keeps its own spacing: the gallery never flattens a
    heading either.

    Distinct from :func:`solidwriting.model.text.body_paragraphs`, which is
    every body paragraph regardless of style.
    """
    if doc.stylesheet is None:
        default_id = "Normal"
    else:
        default_id = doc.stylesheet.default_style_id
    return tuple(
        p
        for p in paragraphs_of(doc)
        if p.style.named_style is None or p.style.named_style == default_id
    )


def apply_paragraph_spacing_cmd(
    space_before_px: float, space_after_px: float
) -> Command:
    """
    Rewrite every body paragraph's before/after spacing as ONE undoable
    transaction. ``None`` when nothing would move, so re-picking the preset the
    document already uses is a no-op.
    """

    def command(state: EditorState) -> Transaction | None:
        ops: list[Op] = []
        for p in default_style_paragraphs(state.doc):
            if (
                p.style.space_before_px == space_before_px
                and p.style.space_after_px == space_after_px
            ):
                continue
            ops.append(
                SetParaStyleOp(
                    block_id=p.id,
                    patch={
                        "space_before_px": space_before_px,
                        "space_after_px": space_after_px,
                    },
                )
            )
        if not ops:
            return None
        return tr(ops, state.selection, "command")

    return command


def _tab_near(a: float, b: float) -> bool:
    return abs(a - b) < TAB_POS_EPS_PX


def _clear_tab_at(
    stops: list[TabStop], pos: float, inherited: Sequence[TabStop]
) -> None:
    """Drop direct stops near ``pos`` and mark a matching inherited stop cleared."""
    stops[:] = [stop for stop in stops if not _tab_near(stop.pos_px, pos)]
    if any(_tab_near(stop.pos_px, pos) for stop in inherited):
        stops.append(TabStop(pos_px=pos, cleared=True))


def _tab_positions_are_sane(positions: Sequence[float]) -> bool:
    if len(positions) > MAX_TAB_STOPS:
        return False
    return all(
        math.isfinite(position) and abs(position) <= TAB_POS_MAX_PX
        for position in positions
    )


def _inherited_tab_stops(doc: Document, p: Paragraph) -> tuple[TabStop, ...]:
    """Return tab stops contributed by the paragraph's named style chain.

    The stylesheet stores tab stops as a style delta merged along ``based_on``;
    paragraphs without a named style resolve through the stylesheet default.
    Explicit cleared markers belong to the paragraph and are not inherited.
    """
    sheet = doc.stylesheet
    if sheet is None:
        return ()
    style_id = p.style.named_style or sheet.default_style_id
    stops = resolve_style(sheet, style_id).para.get("tab_stops")
    if not stops:
        return ()
    return tuple(stop for stop in stops if not stop.cleared)


def set_tab_stops_cmd(
    *,
    replace_stops: Sequence[TabStop] | None = None,
    set_stops: Sequence[TabStop] = (),
    clear_positions: Sequence[float] = (),
    clear_all: bool = False,
    default_tab_px: float | None = None,
) -> Command:
    """Edit tab stops on the selected paragraphs in one transaction.

    ``replace_stops`` substitutes each paragraph's direct stop list. ``set_stops`` replaces
    any stop within tolerance and appends the new stop. ``clear_positions`` removes stops at
    those positions, recording an explicit clear marker when the named style still supplies
    one. ``clear_all`` empties the direct list and clears every inherited stop.
    ``default_tab_px`` updates the document-wide default interval in the same transaction,
    clamped to the allowed tab position range and emitted before paragraph edits.
    """

    def command(state: EditorState) -> Transaction | None:
        if replace_stops is not None and not _tab_positions_are_sane(
            [stop.pos_px for stop in replace_stops]
        ):
            return None
        if not _tab_positions_are_sane([stop.pos_px for stop in set_stops]):
            return None
        if not _tab_positions_are_sane(clear_positions):
            return None
        if (
            replace_stops is None
            and not set_stops
            and not clear_positions
            and not clear_all
            and default_tab_px is None
        ):
            return None

        document_ops: list[Op] = []
        if default_tab_px is not None and math.isfinite(default_tab_px):
            target = min(max(default_tab_px, TAB_POS_MIN_PX), TAB_POS_MAX_PX)
            if state.doc.default_tab_stop_px != target:
                document_ops.append(
                    SetDocumentOp(doc=replace(state.doc, default_tab_stop_px=target))
                )

        paragraph_ops: list[Op] = []
        for segment in selected_segments(state):
            paragraph = segment.block
            previous = tuple(paragraph.style.tab_stops or ())
            inherited = _inherited_tab_stops(state.doc, paragraph)
            updated = (
                list(replace_stops)
                if replace_stops is not None
                else list(previous)
            )
            if clear_all:
                updated.clear()
                for stop in inherited:
                    _clear_tab_at(updated, stop.pos_px, inherited)
            for position in clear_positions:
                _clear_tab_at(updated, position, inherited)
            for new_stop in set_stops:
                updated[:] = [
                    existing
                    for existing in updated
                    if not _tab_near(existing.pos_px, new_stop.pos_px)
                ]
                updated.append(new_stop)
            updated.sort(key=lambda stop: stop.pos_px)
            del updated[MAX_TAB_STOPS:]
            if tuple(updated) == previous:
                continue
            paragraph_ops.append(
                SetParaStyleOp(
                    block_id=paragraph.id,
                    patch={"tab_stops": tuple(updated) if updated else None},
                )
            )
        if not paragraph_ops and not document_ops:
            return None
        return tr(document_ops + paragraph_ops, state.selection, "command")

    return command


def set_band_variant_enabled(
    kind: Literal["first", "even"], enabled: bool
) -> Command:
    """
    OOXML's "Different first page" / "Different odd & even pages" checkboxes:
    enabling seeds EMPTY first/even bands (OOXML starts them blank); disabling
    removes them so pages fall back to the default header/footer. Acts on
    ``doc.section`` (the band store story editing targets).
    """

    def command(state: EditorState) -> Transaction | None:
        bands: tuple[BandContainer, BandContainer] = (
            ("headerFirst", "footerFirst") if kind == "first" else ("headerEven", "footerEven")
        )
        has = any(getattr(state.doc.section, band_attr(band)) is not None for band in bands)
        if enabled == has:
            return None

        def seed_style(
            base: Literal["header", "footer"],
        ) -> tuple[CharStyle, ParaStyle]:
            src_blocks = getattr(state.doc.section, band_attr(base)) or ()
            src = next((b for b in src_blocks if b.kind == "paragraph"), None)
            if src is None:
                char = replace(DEFAULT_CELL_CHAR, font_size_px=12, color="#5f6368")
                para = ParaStyle(
                    align="center" if base == "footer" else "left",
                    line_height=1.4,
                    space_before_px=0,
                    space_after_px=0,
                    indent_first_line_px=0,
                    indent_left_px=0,
                )
                return char, para
            char = src.runs[0].style if src.runs else replace(
                DEFAULT_CELL_CHAR, font_size_px=12, color="#5f6368"
            )
            return char, replace(src.style)

        ops: list[Op] = []
        for band in bands:
            if not enabled:
                ops.append(SetSectionBandOp(band=band, blocks=None))
                continue
            char, para = seed_style("header" if band.startswith("header") else "footer")
            ops.append(
                SetSectionBandOp(
                    band=band,
                    blocks=(
                        Paragraph(
                            id=fresh_block_id(),
                            revision=0,
                            runs=(Run(text="", style=char),),
                            style=para,
                        ),
                    ),
                )
            )
        return tr(ops, state.selection, "command")

    return command


def ensure_band_paragraph_cmd(band: BandContainer) -> Command:
    """
    Seed ONE empty paragraph in a header/footer band that has none, so the
    caret has somewhere to land when the ribbon enters story mode.

    Returns None when the band already carries content - an edit is not a
    seed - which is what keeps a second click on the same button a no-op.
    Seeding mirrors :func:`set_band_variant_enabled`'s look (12px grey, the
    footer centred) so a OOXML user sees the same blank band either way.
    """

    def command(state: EditorState) -> Transaction | None:
        if container_blocks(state.doc, band):
            return None
        char = replace(DEFAULT_CELL_CHAR, font_size_px=12, color="#5f6368")
        para = ParaStyle(
            align="center" if band.startswith("footer") else "left",
            line_height=1.4,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        )
        return tr(
            [
                SetSectionBandOp(
                    band=band,
                    blocks=(
                        Paragraph(
                            id=fresh_block_id(),
                            revision=0,
                            runs=(Run(text="", style=char),),
                            style=para,
                        ),
                    ),
                ),
            ],
            state.selection,
            "command",
        )

    return command


def remove_band_if_empty_cmd(band: BandContainer) -> Command:
    """Take a header/footer band away when it is still just one empty paragraph.
    A band seeded by a double-click and never typed in must not litter the
    document: that is what OOXML's own close does, and models it as
    closing an empty band -> ``new_empty_headers`` -> ``strip_headers``, which keeps only parts
    the session
    itself created and still reads as one blank paragraph. The caller does
    the "did we create it" half; this one only proves the band is empty.
    "Empty" is deliberately strict: one block, a paragraph, no text in any
    run, no field result. Anything else - a second paragraph, an image block,
    an unresolved field - means content, so the band stays and undo is the
    way back, never a silent drop on close."""

    def command(state: EditorState) -> Transaction | None:
        blocks = container_blocks(state.doc, band)
        block = blocks[0] if len(blocks) == 1 else None
        if block is None or block.kind != "paragraph":
            return None
        if block.field_id is not None:
            return None
        if any(run.text for run in block.runs):
            return None
        return tr([SetSectionBandOp(band=band, blocks=None)], state.selection, "command")

    return command




def toc_entry_blocks(doc: Document) -> tuple[Paragraph, ...]:
    out: list[Paragraph] = []
    for b in doc.blocks:
        if b.kind != "paragraph":
            continue
        if b.style.toc_entry is not None:
            out.append(b)
            continue
        # The generated title travels with the entries (regeneration replaces it).
        if b.style.named_style == "tocTitle":
            out.append(b)
    return tuple(out)


def toc_options_from_existing(doc: Document) -> TocOptions:
    """
    Derive TocOptions that REPRODUCE the document's current TOC look - its title
    (or none) and each level's char/para styling sampled from existing entries -
    so regenerating an imported TOC doesn't clobber it with the editor defaults.
    """
    blocks = toc_entry_blocks(doc)

    # Title: reuse the existing generated title, or suppress it entirely when the
    # TOC has none (the common imported case - OOXML's title is a separate heading
    # we don't touch). Without this, the default "Table of Contents" gets injected.
    title_para = next(
        (
            b
            for b in blocks
            if b.style.named_style == "tocTitle" and b.style.toc_entry is None
        ),
        None,
    )
    title: TocTitleSpec | None
    if title_para is not None:
        title = TocTitleSpec(
            text=text_of_runs(title_para.runs),
            char=_style_patch(title_para.runs[0].style) if title_para.runs else None,
            para=_style_patch(title_para.style),
            named_style=title_para.style.named_style,
        )
    else:
        title = None

    # Per-level styling: the first existing entry of each level supplies the look.
    # Strip the run's stale in-document `link` (each entry links to its OWN heading
    # via the TOC entry's target id; a copied "#anchor" would point every entry at one) - and,
    # when the sample WAS a link, its underline + link color AND its "Hyperlink"
    # character-style reference too: those come from the internal `\l` hyperlink OOXML
    # applies to TOC entries (imported as w:rStyle "Hyperlink", which sets both direct
    # formatting and a character style id), not an intentional look. Keeping them made a
    # regenerated TOC read as underlined blue links, and a retained character style id
    # would re-emit `w:rStyle` on export so OOXML reapplies the underline on reopen.
    # Dropping all
    # three matches a freshly-generated TOC.
    levels: dict[int, TocLevelStyle] = {}
    for b in blocks:
        te = b.style.toc_entry
        if te is None or te.level in levels:
            continue
        sample_char = b.runs[0].style if b.runs else None
        char: dict[str, Any] | None = None
        if sample_char is not None:
            char = _style_patch(sample_char)
            if char.get("link"):
                char.pop("underline", None)
                char.pop("color", None)
                char.pop("char_style_id", None)
            char.pop("link", None)
        levels[te.level] = TocLevelStyle(char=char, para=_style_patch(b.style))
    return TocOptions(
        title=title,
        levels=levels if len(levels) > 0 else None,
    )


def insert_toc_cmd(opts: TocOptions | None = None) -> Command:
    """
    Insert a TOC at the caret, or REGENERATE the existing one (OOXML's F9). When
    regenerating WITHOUT an explicit look, the existing TOC's title presence and
    per-level styling are preserved - so the ribbon's insert/update button no
    longer clobbers an imported TOC with the editor defaults. An explicit
    ``opts`` (the headless backend route) still wins.
    """

    def command(state: EditorState) -> Transaction | None:
        existing = toc_entry_blocks(state.doc)
        effective = (
            opts
            if opts is not None
            else (toc_options_from_existing(state.doc) if len(existing) > 0 else None)
        )
        fresh = build_toc_paragraphs(state.doc, effective)
        if not any(p.style.toc_entry is not None for p in fresh):
            return None  # no headings -> nothing to list
        ops: list[Op] = []
        insert_index: int
        if len(existing) > 0:
            insert_index = next(
                (i for i, b in enumerate(state.doc.blocks) if b.id == existing[0].id),
                -1,
            )
            for b in existing:
                ops.append(RemoveBlockOp(block_id=b.id))
        else:
            sel = state.selection
            loc = locate_paragraph(state.doc, sel.focus.block_id) if sel else None
            insert_index = (
                loc.bi
                if isinstance(loc, TopLocation)
                or (isinstance(loc, CellLocation) and loc.where == "body")
                else 0
            )
        for k, p in enumerate(fresh):
            ops.append(InsertBlockOp(index=insert_index + k, block=p))
        first = fresh[0]
        return tr(ops, caret(first.id, 0), "command")

    return command


def update_toc_field_cmd() -> Command:
    """
    Refresh an existing TOC in place (OOXML's F9): re-list headings + recompute
    page numbers while PRESERVING the current TOC's title presence and styling.
    Distinct from insert_toc_cmd, which (re)builds with the caller's/default look.
    """

    def command(state: EditorState) -> Transaction | None:
        return insert_toc_cmd(toc_options_from_existing(state.doc))(state)

    return command


def set_toc_switches_cmd(sw: TocSwitches) -> Command:
    """
    Apply edited TOC field switches (``\\o`` level range, ``\\h``, ``\\z``,
    ``\\u``, ``\\p``, …): persist them on ``doc.toc_instruction`` AND regenerate
    the entries so the change takes visible effect, preserving the current TOC's
    look. The instruction is the export source of truth, so this also round-trips
    to ``.docx``.
    """

    def command(state: EditorState) -> Transaction | None:
        instruction = build_toc_instruction(sw)
        set_instr: Op = SetTocInstructionOp(instruction=instruction)
        # build_toc_paragraphs reads toc_instruction for the level range, so regenerate
        # against a copy that already has the new instruction; the resulting block ops
        # are independent of it and ride in the same transaction after set_instr.
        with_instr = replace(state, doc=replace(state.doc, toc_instruction=instruction))
        regen = insert_toc_cmd(toc_options_from_existing(with_instr.doc))(with_instr)
        if regen is None:
            return tr([set_instr], state.selection, "command")
        return tr([set_instr, *regen.ops], regen.selection_after, "command")

    return command




@dataclass(frozen=True, slots=True)
class FieldAtToc:

    kind: Literal["toc"] = "toc"


@dataclass(frozen=True, slots=True)
class FieldAtCustom:

    kind: Literal["custom"] = "custom"
    def_: FieldDef = MISSING  # type: ignore[assignment] # overwritten below


def field_at_block(doc: Document, block_id: str) -> FieldAtToc | FieldAtCustom | None:
    """
    Classify the field (if any) the block at ``block_id`` belongs to - drives the
    "Update Field (…)" context-menu entry.
    """
    b = block_by_id(doc, block_id)
    if b is None:
        return None
    if b.style.toc_entry is not None or b.style.named_style == "tocTitle":
        return FieldAtToc()
    if b.field_id is not None and doc.fields and b.field_id in doc.fields:
        return FieldAtCustom(def_=doc.fields[b.field_id])
    return None


def replace_field_result_cmd(field_id: str, blocks: Sequence[Block]) -> Command:
    """
    Replace a custom field's result region with ``blocks`` (re-stamped with the
    field id, fresh ids so they never collide with the originals). The field's
    Document.fields entry is untouched, so the instruction round-trips.
    """

    def command(state: EditorState) -> Transaction | None:
        all_blocks = state.doc.blocks
        lo = next((i for i, b in enumerate(all_blocks) if b.field_id == field_id), -1)
        if lo < 0:
            return None
        hi = lo
        while hi + 1 < len(all_blocks) and all_blocks[hi + 1].field_id == field_id:
            hi += 1
        fresh = [replace(b, id=fresh_block_id(), field_id=field_id) for b in blocks]
        if len(fresh) == 0:
            return None
        ops: list[Op] = []
        for i in range(hi, lo - 1, -1):
            ops.append(RemoveBlockOp(block_id=all_blocks[i].id))
        for k, b in enumerate(fresh):
            ops.append(InsertBlockOp(index=lo + k, block=b))
        return tr(ops, caret(fresh[0].id, 0), "command")

    return command


# Placeholder text is gray and replaced WHOLE on first input (OOXML).


@dataclass(slots=True)
class SdtRange:

    block_id: str
    start: int
    end: int


def map_run_styles_in_range(
    runs: Sequence[Run], start: int, end: int, fn: Callable[[CharStyle], CharStyle]
) -> tuple[Run, ...]:
    """
    Re-style runs in ``[start, end)`` via ``fn`` (others pass through), splitting
    and renormalizing. Would add/remove a single sdt id on a sub-range when a
    uniform patch won't do (each run's path is transformed independently).
    """

    head, from_start = split_runs_at(runs, start)
    middle, tail = split_runs_at(from_start, end - start)
    styled = tuple(Run(text=r.text, style=fn(r.style)) for r in middle)
    if styled:
        fallback = styled[0].style
    elif head:
        fallback = head[0].style
    elif tail:
        fallback = tail[0].style
    elif runs:
        fallback = runs[0].style
    else:
        fallback = DEFAULT_CELL_CHAR
    return normalize_runs([*head, *styled, *tail], fallback)


def find_sdt_ranges(doc: Document, id: str) -> tuple[SdtRange, ...]:
    """
    Every contiguous span belonging to control ``id``, document order.
    Membership is path-aware: a run whose inline ``sdt_path`` contains ``id``
    (at any nesting level), or a run in a block whose block-level ``sdt_path``
    contains ``id`` (whole-paragraph block control).
    """
    out: list[SdtRange] = []
    for p in paragraphs_of(doc):
        block_member = bool(p.sdt_path and id in p.sdt_path)
        # UTF-16: paragraph offsets count UTF-16 code units.
        off = 0
        open_: SdtRange | None = None
        for r in p.runs:
            n = u16_len(r.text)
            if block_member or in_sdt(r.style, id):
                if open_ is not None:
                    open_.end = off + n
                else:
                    open_ = SdtRange(block_id=p.id, start=off, end=off + n)
            elif open_ is not None:
                out.append(open_)
                open_ = None
            off += n
        if open_ is not None:
            out.append(open_)
    return tuple(out)


def sdt_boundary_at_position(
    doc: Document, pos: DocPosition
) -> tuple[str | None, str | None]:
    """Return ``(before_sdt_id, after_sdt_id)`` for inline runs around ``pos``."""
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return (None, None)
    off = 0
    before: str | None = None
    after: str | None = None
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = innermost_sdt_id(r.style)
        if pos.offset >= off and pos.offset < end:
            after = innermost_sdt_id(r.style)
        off = end
    return (before, after)


def sdt_at_position(doc: Document, pos: DocPosition) -> str | None:
    """
    The control containing a position (the run at the caret, either side). An
    untagged spot inside a table a block-level control wraps - an empty cell, or
    a blank line in a cell, neither of which carries the control id on a run - still
    belongs to that control, so fall back to the table's wrapping control.
    """
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return None
    # UTF-16: run offsets count UTF-16 code units.
    off = 0
    before: str | None = None
    after: str | None = None
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = innermost_sdt_id(r.style)
        if pos.offset >= off and pos.offset < end:
            after = innermost_sdt_id(r.style)
        off = end
    direct = after if after is not None else before
    if direct:
        return direct
    # No inline control on the runs - a block-level control wrapping this paragraph?
    if block.sdt_path:
        return block.sdt_path[-1]
    loc = locate_paragraph(doc, pos.block_id)
    if not isinstance(loc, CellLocation):
        return None
    blocks = container_blocks(doc, loc.where)
    # Out-of-range indexes read as absent.
    table = blocks[loc.bi] if 0 <= loc.bi < len(blocks) else None
    if table is None or table.kind != "table":
        return None
    # A block-level control wrapping the whole table, else the dominant cell control.
    if table.sdt_path:
        return table.sdt_path[-1]
    return dominant_cell_sdt(table)


def link_at_position(doc: Document, pos: DocPosition) -> str | None:
    """
    The hyperlink URL on the run at ``pos`` (favouring the run the caret is
    entering, else the one it's leaving), or None. Position-based counterpart
    of the link lookup: links live on run styles (``run.style.link``), so this
    scans the caret paragraph's runs - would drive the hyperlink context
    toolbar.
    """
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return None
    # UTF-16: run offsets count UTF-16 code units.
    off = 0
    before: str | None = None
    after: str | None = None
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = r.style.link
        if pos.offset >= off and pos.offset < end:
            after = r.style.link
        off = end
    return after if after is not None else before


@dataclass(frozen=True, slots=True)
class NoteAt:

    kind: Literal["footnote", "endnote"]
    id: str


def note_at_position(doc: Document, pos: DocPosition) -> NoteAt | None:
    """
    The footnote/endnote whose superscript marker run sits at ``pos`` (favouring
    the run the caret is entering, else the one it's leaving), or None. Note
    markers are single superscript runs carrying ``footnote_ref``/``endnote_ref``;
    this scans the caret paragraph's runs the same way ``link_at_position`` scans
    for links, and drives the footnote/endnote context toolbar.
    """
    block = block_by_id(doc, pos.block_id)
    if block is None or block.kind != "paragraph":
        return None

    def note_of(r: Run) -> NoteAt | None:
        if r.style.footnote_ref:
            return NoteAt(kind="footnote", id=r.style.footnote_ref)
        if r.style.endnote_ref:
            return NoteAt(kind="endnote", id=r.style.endnote_ref)
        return None

    # UTF-16: run offsets count UTF-16 code units.
    off = 0
    before: NoteAt | None = None
    after: NoteAt | None = None
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = note_of(r)
        if pos.offset >= off and pos.offset < end:
            after = note_of(r)
        off = end
    return after if after is not None else before


def inline_sdt_at_position(doc: Document, pos: DocPosition) -> str | None:
    """
    The INLINE content control directly on the run at ``pos``, ignoring any
    block-level control wrapping the whole paragraph/table. Splitting a paragraph
    is only unsafe INSIDE an inline control (it can't span a paragraph break); a
    block-level control can legitimately hold many paragraphs, so Enter must work
    there. Used by the Enter handler to decide whether to allow the split.
    """
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return None
    # UTF-16: run offsets count UTF-16 code units.
    off = 0
    before: str | None = None
    after: str | None = None
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = innermost_sdt_id(r.style)
        if pos.offset >= off and pos.offset < end:
            after = innermost_sdt_id(r.style)
        off = end
    return after if after is not None else before


def sdt_stack_at_position(doc: Document, pos: DocPosition) -> tuple[str, ...]:
    """
    The full outer→inner content-control chain at a position: a containing
    table's block-level controls (when the position is in a cell), then the
    paragraph's block-level controls, then the run's inline controls. Empty when
    none. Drives the nested-control adornment (frames + breadcrumb).
    """
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return ()
    before: tuple[str, ...] | None = None
    after: tuple[str, ...] | None = None
    # UTF-16: run offsets count UTF-16 code units.
    off = 0
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = r.style.sdt_path
        if pos.offset >= off and pos.offset < end:
            after = r.style.sdt_path
        off = end
    inline = after if after is not None else (before if before is not None else ())
    block_path = block.sdt_path or ()
    table_path: tuple[str, ...] = ()
    loc = locate_paragraph(doc, pos.block_id)
    if isinstance(loc, CellLocation):
        blocks = container_blocks(doc, loc.where)
        table = blocks[loc.bi] if 0 <= loc.bi < len(blocks) else None
        if table is not None and table.kind == "table":
            table_path = table.sdt_path or ()
    return (*table_path, *block_path, *inline)




def find_field_ranges(doc: Document, id: str) -> tuple[SdtRange, ...]:
    """
    Every contiguous run span carrying this inline ``field_id``, document order.
    """
    out: list[SdtRange] = []
    for p in paragraphs_of(doc):
        # UTF-16: paragraph offsets count UTF-16 code units.
        off = 0
        open_: SdtRange | None = None
        for r in p.runs:
            n = u16_len(r.text)
            if r.style.field_id == id:
                if open_ is not None:
                    open_.end = off + n
                else:
                    open_ = SdtRange(block_id=p.id, start=off, end=off + n)
            elif open_ is not None:
                out.append(open_)
                open_ = None
            off += n
        if open_ is not None:
            out.append(open_)
    return tuple(out)


def field_at_position(doc: Document, pos: DocPosition) -> str | None:
    """
    The inline field id at a position (the run on either side of the caret), or
    None.
    """
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return None
    # UTF-16: run offsets count UTF-16 code units.
    off = 0
    before: str | None = None
    after: str | None = None
    for r in block.runs:
        end = off + u16_len(r.text)
        if pos.offset > off and pos.offset <= end:
            before = r.style.field_id
        if pos.offset >= off and pos.offset < end:
            after = r.style.field_id
        off = end
    return after if after is not None else before


def runs_text_len(runs: Sequence[Run]) -> int:
    # UTF-16: a run list's length is measured in UTF-16 code units.
    return sum(u16_len(r.text) for r in runs)


@dataclass(frozen=True, slots=True)
class CrossRefResolvers:
    """
    Resolvers a cross-reference field needs to materialize its result. REF text
    is pure (read from the model); PAGEREF's page needs layout, so the editor
    supplies it - absent, PAGEREF shows a ``?`` placeholder until Update Field.
    """

    ref_text: Callable[[str], str | None] | None = None
    page_ref: Callable[[str], int | None] | None = None


def bookmark_text(doc: Document, name: str) -> str | None:
    """
    The text a bookmark currently spans - a REF cross-reference's live result.
    Resolves single-block bookmarks exactly; a cross-block bookmark yields its
    start block's tail (best effort). None → caller falls back to the name.
    """
    bookmarks = doc.bookmarks
    rng = bookmarks.get(name) if bookmarks else None
    if rng is None:
        return None
    block = block_by_id(doc, rng.start.block_id)
    if block is None or block.kind != "paragraph":
        return None
    full = text_of_runs(block.runs)
    # UTF-16: bookmark offsets count UTF-16 code units.
    end = rng.end.offset if rng.end.block_id == rng.start.block_id else u16_len(full)
    text = u16_slice(full, rng.start.offset, end)
    return text if u16_len(text) > 0 else None


def field_eval_ctx(
    doc: Document,
    resolvers: CrossRefResolvers | None,
    formula: FormulaAnchor | None = None,
) -> FieldEvalCtx:
    """
    Field-eval context that always resolves REF text from ``doc``, plus any
    editor-supplied resolvers (e.g. a layout-backed PAGEREF page lookup). When
    the caller knows which cell a FORMULA field sits in, ``formula`` is what it
    reads; otherwise that field keeps its cached result.
    """

    def model_ref_text(bm: str) -> str | None:
        return bookmark_text(doc, bm)

    # Resolver keys are applied AFTER ``ref_text``, so a resolvers mapping
    # carrying ``ref_text`` overrides the model
    # default. Python's frozen record cannot tell an ABSENT key from ``None``,
    # so ``ref_text=None`` means "no override" and the model default stands.
    # A lambda, not the value: FieldEvalCtx.formula is resolved lazily so a
    # caller that has no anchor simply passes None and stays None.
    anchor = None if formula is None else (lambda: formula)
    if resolvers is None:
        return FieldEvalCtx(
            now=datetime.now(),
            ref_text=model_ref_text,
            page_ref=None,
            formula=anchor,
        )
    ref_text = resolvers.ref_text if resolvers.ref_text is not None else model_ref_text
    return FieldEvalCtx(
        now=datetime.now(),
        ref_text=ref_text,
        page_ref=resolvers.page_ref,
        formula=anchor,
    )


def formula_table_view(table: TableBlock) -> FormulaTable:
    """
    The table as a FORMULA field reads it: grid text for ABOVE/BELOW and for
    ranges, row-array text for LEFT/RIGHT, and the array -> grid column map so a
    merged cell addresses the column it actually starts at.
    """
    grid = build_table_grid(table)
    origins: dict[tuple[int, int], int] = {}
    for gr, row_slots in enumerate(grid.slots):
        for gc, slot in enumerate(row_slots):
            if slot is not None and slot.origin_row == gr and slot.origin_col == gc:
                origins[(slot.ri, slot.ci)] = gc
    row_count = len(table.rows)

    def at_grid(r: int, g: int) -> str | None:
        if not (0 <= r < grid.rows and 0 <= g < grid.cols):
            return None
        slot = grid.slots[r][g]
        return None if slot is None else _cell_text(slot.cell)

    def at_array(r: int, i: int) -> str:
        if not (0 <= r < row_count):
            return ""
        cells = table.rows[r].cells
        return _cell_text(cells[i]) if 0 <= i < len(cells) else ""

    def row_cells(r: int) -> int:
        return len(table.rows[r].cells) if 0 <= r < row_count else 0

    return FormulaTable(
        rows=row_count,
        grid_rows=grid.rows,
        grid_cols=grid.cols,
        at_grid=at_grid,
        at_array=at_array,
        row_cells=row_cells,
        grid_col_of=lambda r, i: origins.get((r, i)),
    )


def formula_anchor(doc: Document, at: DocPosition | None) -> FormulaAnchor | None:
    """
    The cell a FORMULA field at ``at`` lives in: its table view plus the array
    row/column and grid column of that cell. None when the position is not
    inside a table - which is where a formula has nothing to read.
    """
    if at is None:
        return None
    loc = locate_paragraph(doc, at.block_id)
    if not isinstance(loc, CellLocation):
        return None
    blocks = container_blocks(doc, loc.where)
    if not (0 <= loc.bi < len(blocks)):
        return None
    table = blocks[loc.bi]
    if not isinstance(table, TableBlock):
        return None
    view = formula_table_view(table)
    grid_col_of = view.grid_col_of
    origin = grid_col_of(loc.ri, loc.ci) if grid_col_of is not None else None
    return FormulaAnchor(
        table=view,
        row=loc.ri,
        col=loc.ci,
        grid_col=loc.ci if origin is None else origin,
    )


def suggested_formula(state: EditorState) -> str:
    """
    The text the Formula dialog opens with, built from the caret's
    neighbours: SUM(ABOVE) when the cell above the caret's
    cell holds a number, SUM(LEFT) when the cell to its left does, otherwise a
    bare ``=``. ARRAY coordinates follow the stored row/column order; outside
    a table there is nothing to suggest, so ``=`` again.
    """
    sel = state.selection
    anchor = formula_anchor(state.doc, sel.focus if sel is not None else None)
    if anchor is None:
        return "="
    above = anchor.table.at_array(anchor.row - 1, anchor.col).strip()
    if parse_number(above) is not None:
        return "=SUM(ABOVE)"
    left = anchor.table.at_array(anchor.row, anchor.col - 1).strip()
    if parse_number(left) is not None:
        return "=SUM(LEFT)"
    return "="


def field_result_runs(
    spec: FieldSpec,
    base_style: CharStyle,
    id: str,
    doc: Document,
    resolvers: CrossRefResolvers | None = None,
    at: DocPosition | None = None,
) -> tuple[Run, ...]:
    """
    Evaluate a field spec to its result runs, all tagged with the field id (a
    ``{token}`` run for PAGE/NUMPAGES, materialized text for DATE/TIME/IF/REF/
    PAGEREF).

    ``at`` is where the field will sit. It is what lets a FORMULA field find the
    table it reads; a formula with no cell to read has no result at all, so this
    returns no runs and the caller inserts/updates nothing.
    """
    if spec.type == "FORMULA":
        anchor = formula_anchor(doc, at)
        if anchor is None:
            return ()
    else:
        anchor = None
    res = evaluate_field(spec, base_style, field_eval_ctx(doc, resolvers, anchor))
    if isinstance(res, FieldEvalToken):
        base_runs: Sequence[Run] = (Run(text=res.token, style=base_style),)
    else:
        base_runs = res.runs
    # Replace only the tag; the rest of the run style carries over.
    return tuple(Run(text=r.text, style=replace(r.style, field_id=id)) for r in base_runs)


def field_base_style(doc: Document, block_id: str, offset: int) -> CharStyle | None:
    block = block_by_id(doc, block_id)
    if block is None:
        return None
    st = style_at_runs(block.runs, offset)
    if st is None:
        st = block.runs[0].style if block.runs else None
    if st is not None and st.inline_image is not None:
        st = replace(st, inline_image=None)
    return st


def insert_field_cmd(spec: FieldSpec, resolvers: CrossRefResolvers | None = None) -> Command:
    """
    Insert a built-in field at the caret: register its FieldDef and insert the
    field-id-tagged result runs.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        base_style = field_base_style(state.doc, base.at.block_id, base.at.offset)
        if base_style is None:
            return None
        id = fresh_block_id()
        def_ = FieldDef(
            kind="builtin",
            id=id,
            instruction=build_instruction(spec),
            name=field_name(spec),
            spec=spec,
        )
        runs = field_result_runs(spec, base_style, id, state.doc, resolvers, base.at)
        if len(runs) == 0:
            return None
        base.ops.append(SetFieldOp(id=id, def_=def_))
        base.ops.append(InsertRunsOp(at=base.at, runs=runs))
        # UTF-16: the caret lands after the inserted runs' UTF-16 length.
        return tr(
            base.ops,
            caret(base.at.block_id, base.at.offset + runs_text_len(runs)),
            "command",
        )

    return command


def edit_field_cmd(
    field_id: str, spec: FieldSpec, resolvers: CrossRefResolvers | None = None
) -> Command:
    """
    Re-define an existing inline field and replace its result in place.
    """

    def command(state: EditorState) -> Transaction | None:
        ranges = find_field_ranges(state.doc, field_id)
        if len(ranges) == 0:
            return None
        block_id = ranges[0].block_id
        same = [r for r in ranges if r.block_id == block_id]
        start = min(r.start for r in same)
        end = max(r.end for r in same)
        base_style = field_base_style(state.doc, block_id, start)
        if base_style is None:
            return None
        def_ = FieldDef(
            kind="builtin",
            id=field_id,
            instruction=build_instruction(spec),
            name=field_name(spec),
            spec=spec,
        )
        runs = field_result_runs(
            spec, base_style, field_id, state.doc, resolvers,
            DocPosition(block_id=block_id, offset=start),
        )
        if len(runs) == 0:
            # A formula that has lost the table it reads keeps the result it
            # already shows rather than being erased.
            return None
        ops: list[Op] = [
            SetFieldOp(id=field_id, def_=def_),
            DeleteRangeOp(block_id=block_id, start=start, end=end),
            InsertRunsOp(at=DocPosition(block_id=block_id, offset=start), runs=runs),
        ]
        # UTF-16: the caret lands after the inserted runs' UTF-16 length.
        return tr(ops, caret(block_id, start + runs_text_len(runs)), "command")

    return command


def update_field_cmd(field_id: str, resolvers: CrossRefResolvers | None = None) -> Command:
    """
    Recompute an existing field's result (OOXML's F9): DATE/TIME refresh to now,
    IF re-evaluates, REF/PAGEREF re-resolve their bookmark. PAGE/NUMPAGES are
    layout-resolved per page, so they're a no-op.
    """

    def command(state: EditorState) -> Transaction | None:
        fields = state.doc.fields
        def_ = fields.get(field_id) if fields else None
        if (
            def_ is None
            or def_.spec is None
            or def_.spec.type == "PAGE"
            or def_.spec.type == "NUMPAGES"
        ):
            return None
        if def_.spec.type == "FORMULA":
            # Re-read the cells; if the formula not works out (the table
            # went away, a cell went non-numeric) keep what is on the page - a
            # stale number beats a blanked field.
            try:
                return edit_field_cmd(field_id, def_.spec, resolvers)(state)
            except FormulaError:
                return None
        return edit_field_cmd(field_id, def_.spec, resolvers)(state)

    return command


def dominant_cell_sdt(table: TableBlock) -> str | None:
    """
    The control wrapping the most cells of a table - the block-level container,
    distinguished from a stray inline field that tags a single cell.
    """
    cells_with: dict[str, int] = {}
    for row in table.rows:
        for cell in row.cells:
            # the first cell to introduce an id fixes cells_with's key order
            # (which decides ties under the strict ``n > best_n`` below).
            ids: dict[str, None] = {}
            for b in cell.blocks:
                for bid in b.sdt_path or ():
                    ids.setdefault(bid, None)
                if b.kind == "paragraph":
                    for r in b.runs:
                        for sid in r.style.sdt_path or ():
                            ids.setdefault(sid, None)
            for i in ids:
                cells_with[i] = cells_with.get(i, 0) + 1
    best: str | None = None
    best_n = 0
    for i, n in cells_with.items():
        if n > best_n:
            best = i
            best_n = n
    return best


PLACEHOLDER_TEXT: Final[dict[SdtType, str]] = {
    "richText": "Click or tap here to enter text.",
    "plainText": "Click or tap here to enter text.",
    "checkbox": "\N{BALLOT BOX}",
    "dropDown": "Choose an item.",
    "comboBox": "Choose an item.",
    "date": "Click or tap to enter a date.",
}

SDT_PLACEHOLDER_COLOR: Final[str] = "#767676"

_sdt_counter = 0


def fresh_sdt_id() -> str:
    global _sdt_counter
    n = _sdt_counter
    _sdt_counter += 1
    # UTF-16: n/a - ids are ASCII; the time component is a millisecond epoch.
    return f"sdt_{_to_base36(time.time_ns() // 1_000_000)}_{n}"


def insert_content_control(type: SdtType, props: Mapping[str, Any] | None = None) -> Command:
    """
    Insert a content control at the caret (placeholder content) or wrap the
    selected text (becomes the control's content).
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        id = fresh_sdt_id()
        # ``{ type,...props }`` - the spread (later key) wins, type included.
        kwargs: dict[str, Any] = {"type": type, **(props or {})}
        full = SdtProps(**kwargs)
        if type == "checkbox":
            checked = full.checked
            full = replace(full, checked=False if checked is None else checked)
        ops: list[Op] = []
        if not sel.is_collapsed and type != "checkbox":
            # Wrap the selection: its text becomes real (non-placeholder) content.
            from_, to = ordered_range(state, sel)
            if from_.block_id != to.block_id:
                return None  # inline controls only
            block = block_by_id(state.doc, from_.block_id)
            if block is None:
                return None
            ops.append(SetSdtPropsOp(id=id, props=full))
            ops.append(
                SetRunsOp(
                    block_id=from_.block_id,
                    # Append to any existing inline ancestry so wrapping inside
                    # another control nests.
                    runs=map_run_styles_in_range(
                        block.runs,
                        from_.offset,
                        to.offset,
                        lambda s: replace(s, sdt_path=push_sdt(s.sdt_path, id)),
                    ),
                )
            )
            return tr(ops, sel, "command")
        # Collapsed caret: insert gray placeholder content (checkbox: the glyph).
        # Never blindly nest inside an existing inline control when inserting at
        # a collapsed caret (especially adjacent to a checkbox/dropdown).
        at = sel.focus if sel.is_collapsed else ordered_range(state, sel)[0]
        block = block_by_id(state.doc, at.block_id)
        if block is None:
            return None
        inherited = style_at_runs(block.runs, at.offset)
        if inherited is None:
            inherited = DEFAULT_CELL_CHAR
        is_checkbox = type == "checkbox"
        if not is_checkbox:
            full = replace(full, placeholder=True)
        ops.append(SetSdtPropsOp(id=id, props=full))
        base_path: tuple[str, ...] | None = None
        if not sel.is_collapsed:
            base_path = inherited.sdt_path
        # Clear the inherited link and footnote reference explicitly while
        # setting the placeholder colour and clean control path.
        style = replace(
            inherited,
            color=inherited.color if is_checkbox else SDT_PLACEHOLDER_COLOR,
            sdt_path=push_sdt(base_path, id),
            link=None,
            footnote_ref=None,
        )
        text = PLACEHOLDER_TEXT[type]
        ops.append(InsertTextOp(at=at, text=text, style=style))
        # UTF-16: the selected placeholder span counts UTF-16 code units.
        length = u16_len(text)
        if is_checkbox:
            # Place collapsed caret right after the checkbox so the user can
            # type label text immediately without getting trapped inside it.
            end_pos = DocPosition(block_id=at.block_id, offset=at.offset + length)
            selection = DocSelection(anchor=end_pos, focus=end_pos)
        else:
            selection = DocSelection(
                anchor=DocPosition(block_id=at.block_id, offset=at.offset),
                focus=DocPosition(block_id=at.block_id, offset=at.offset + length),
            )
        return tr(ops, selection, "command")

    return command


def wrap_image_in_content_control(
    block_id: str, type: SdtType = "richText", props: Mapping[str, Any] | None = None
) -> Command:
    """
    Wrap a SELECTED IMAGE OBJECT in a block-level content control. The text-based
    ``insert_content_control`` can't act on an object selection (its
    ``state.selection`` is None while an image is selected), so this is the
    object-side entry: tag the image block with a fresh control id - appended to any
    existing block-level ancestry, so it nests - and register the control's
    props. The image is the control's real content (no placeholder). Works for a
    top-level image and one inside a table cell.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None:
            return None
        id = fresh_sdt_id()
        kwargs: dict[str, Any] = {"type": type, **(props or {})}
        full = SdtProps(**kwargs)
        updated = replace(
            loc.image,
            sdt_path=push_sdt(loc.image.sdt_path, id),
            revision=loc.image.revision + 1,
        )
        ops: list[Op] = [SetSdtPropsOp(id=id, props=full)]
        if isinstance(loc, NoteImageLocation):
            registry = state.doc.footnotes if loc.kind == "footnote" else state.doc.endnotes
            blocks = list((registry or {})[loc.note_id])
            blocks[loc.index] = updated
            if loc.kind == "footnote":
                ops.append(SetFootnoteOp(note_id=loc.note_id, paras=tuple(blocks)))
            else:
                ops.append(SetEndnoteOp(note_id=loc.note_id, paras=tuple(blocks)))
        elif isinstance(loc, TopImageLocation):
            # No "set block sdt_path" op exists; remove+insert the same id is the
            # established block-rewrite pattern (cf. replace_sdt_block_span).
            ops.append(RemoveBlockOp(block_id=block_id))
            ops.append(InsertBlockOp(index=loc.index, block=updated, where=loc.where))
        else:
            table = state.doc.blocks[loc.bi]
            assert isinstance(table, TableBlock)  # cast
            row = table.rows[loc.ri]
            cells = tuple(
                replace(
                    c,
                    blocks=tuple(
                        updated if ii == loc.ii else b for ii, b in enumerate(c.blocks)
                    ),
                )
                if ci == loc.ci
                else c
                for ci, c in enumerate(row.cells)
            )
            ops.append(
                SetTableRowOp(table_id=table.id, row_index=loc.ri, row=replace(row, cells=cells))
            )
        # Keep the object selection (state.selection stays None) so the new control
        # chrome appears around the still-selected image.
        return tr(ops, state.selection, "command")

    return command


def set_sdt_content(
    id: str, text: str, patch: Mapping[str, Any] | None = None
) -> Command:
    """
    Replace a control's content with ``text`` (dropdown pick, date pick, first
    typed character into a placeholder). Clears the placeholder flag.
    """

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        props = sdts.get(id) if sdts else None
        range_ = find_sdt_ranges(state.doc, id)
        first_range = range_[0] if range_ else None
        if props is None or first_range is None:
            return None
        block = block_by_id(state.doc, first_range.block_id)
        if block is None:
            return None
        base = style_at_runs(
            block.runs,
            first_range.start + 1 if first_range.end > first_range.start else first_range.start,
        )
        if base is None:
            base = DEFAULT_CELL_CHAR
        # Preserve the control's full ancestry up to and including ``id``.
        path = ancestry_through(base.sdt_path, id)
        if path is None:
            path = (id,)
        ops: list[Op] = []
        for extra_rng in reversed(range_[1:]):
            if extra_rng.end > extra_rng.start:
                ops.append(
                    DeleteRangeOp(
                        block_id=extra_rng.block_id,
                        start=extra_rng.start,
                        end=extra_rng.end,
                    )
                )
        ops.extend(
            [
                DeleteRangeOp(
                    block_id=first_range.block_id,
                    start=first_range.start,
                    end=first_range.end,
                ),
                InsertTextOp(
                    at=DocPosition(block_id=first_range.block_id, offset=first_range.start),
                    text=text,
                    style=replace(
                        base,
                        color=DEFAULT_CHAR_STYLE.color if props.placeholder else base.color,
                        sdt_path=path,
                    ),
                ),
                SetSdtPropsOp(
                    id=id,
                    props=replace(props, **{**(patch or {}), "placeholder": False}),
                ),
            ]
        )
        # UTF-16: the caret lands after the inserted text's UTF-16 length.
        return tr(
            ops, caret(first_range.block_id, first_range.start + u16_len(text)), "command"
        )

    return command


def _checkbox_symbol_glyph(sym: Any, fallback: str) -> str:
    if sym is None:
        return fallback
    val = getattr(sym, "val", None)
    if isinstance(val, str) and val.strip():
        try:
            cp = int(val.strip(), 16)
            if 0 < cp <= 0x10FFFF:
                return chr(cp)
        except ValueError:
            pass
    return fallback


def toggle_sdt_checkbox(id: str) -> Command:

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        props = sdts.get(id) if sdts else None
        if props is None or props.type != "checkbox" or props.lock_content:
            return None
        checked = not (props.checked or False)
        if checked:
            glyph = _checkbox_symbol_glyph(
                getattr(props, "checked_symbol", None), "\N{BALLOT BOX WITH CHECK}"
            )
        else:
            glyph = _checkbox_symbol_glyph(
                getattr(props, "unchecked_symbol", None), "\N{BALLOT BOX}"
            )
        return set_sdt_content(id, glyph, {"checked": checked})(state)

    return command


def replace_sdt_content(id: str, fragment: DocFragment) -> Command:
    """
    Replace a control's whole content with an edited fragment (the inspector's
    Save). Reuses ``insert_fragment`` over the control's span so single- and
    multi-paragraph (body) controls both work; every inserted run is re-tagged
    with the control id so the control's membership survives. Returns None when the
    span can't be structurally replaced (e.g. multi-paragraph inside a cell).
    """

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        props = sdts.get(id) if sdts else None
        ranges = find_sdt_ranges(state.doc, id)
        if props is None or len(ranges) == 0:
            return None
        first = ranges[0]
        last = ranges[-1]
        # The ancestry the replaced content must carry (through ``id``), read from
        # the control's existing first run.
        orig_block = block_by_id(state.doc, first.block_id)
        base_style = (
            style_at_runs(orig_block.runs, first.start + 1) if orig_block is not None else None
        )
        path = ancestry_through(base_style.sdt_path if base_style else None, id)
        if path is None:
            path = (id,)
        # A copy of ``inline`` and ``blocks`` with re-tagged runs.
        tagged = replace(
            fragment,
            blocks=tuple(
                replace(
                    b,
                    runs=tuple(
                        replace(r, style=replace(r.style, sdt_path=path)) for r in b.runs
                    ),
                )
                for b in fragment.blocks
            ),
        )
        span_state = replace(
            state,
            selection=DocSelection(
                anchor=DocPosition(block_id=first.block_id, offset=first.start),
                focus=DocPosition(block_id=last.block_id, offset=last.end),
            ),
        )
        inner = insert_fragment(tagged)(span_state)
        if inner is None:
            return None
        # Editing real content clears the gray placeholder flag.
        if props.placeholder:
            ops: list[Op] = [
                *inner.ops,
                SetSdtPropsOp(id=id, props=replace(props, placeholder=False)),
            ]
        else:
            ops = list(inner.ops)
        return Transaction(ops=ops, selection_after=inner.selection_after, origin="command")

    return command


def replace_sdt_block_span(id: str, blocks: Sequence[Block]) -> Command:
    """
    Replace a BLOCK-LEVEL control's whole block span (paragraphs, images,
    tables, blank lines) with a new block list - the inspector's Save for
    controls whose content holds objects that insert_fragment can't round-trip.
    Paragraph runs are re-tagged with the control id (so the control survives) and
    given fresh ids; image/table blocks are inserted verbatim. The span is
    forced to begin and end with a tagged paragraph so ``find_sdt_ranges``
    recovers the full extent next time (objects at the very edges would
    otherwise be clipped out of the control).
    """

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        props = sdts.get(id) if sdts else None
        ranges = find_sdt_ranges(state.doc, id)
        if props is None or len(ranges) == 0:
            return None
        first = container_of(state.doc, ranges[0].block_id)
        last = container_of(state.doc, ranges[-1].block_id)
        if first is None or last is None or first.where != last.where:
            return None
        where = first.where
        span = container_blocks(state.doc, where)
        lo = first.index
        hi = last.index
        if lo > hi or lo < 0 or hi >= len(span):
            return None

        lo_block = span[lo]
        # Only a paragraph carries runs (unreachable for anything else:
        # ranges[0] always reports a paragraph).
        lo_runs = lo_block.runs if isinstance(lo_block, Paragraph) else ()
        base_style = style_at_runs(lo_runs, ranges[0].start + 1)
        if base_style is None:
            base_style = DEFAULT_CELL_CHAR
        # Block-level control membership lives on Block.sdt_path; preserve ancestry through `id`.
        block_path = ancestry_through(lo_block.sdt_path, id)
        if block_path is None:
            block_path = (id,)

        def tagged_para(p: Paragraph) -> Paragraph:
            # Runs keep their own inline sdt ancestry; the block carries the block-level path.
            runs = (
                tuple(Run(text=r.text, style=r.style) for r in p.runs)
                if len(p.runs) > 0
                else (Run(text="", style=base_style),)
            )
            return Paragraph(
                id=fresh_block_id(),
                revision=0,
                runs=runs,
                style=p.style,
                sdt_path=block_path,
            )

        # ``(span[lo] as Paragraph).style`` - span[lo] IS a paragraph (see above)
        # so the fallback is never reached; Python still needs a ParaStyle there.
        proto_style = lo_block.style if isinstance(lo_block, Paragraph) else DEFAULT_PARA_STYLE

        def empty_tagged() -> Paragraph:
            return tagged_para(
                Paragraph(id="", revision=0, runs=(), style=proto_style)
            )

        fresh: list[Block] = [
            tagged_para(b) if b.kind == "paragraph" else replace(b, sdt_path=block_path)
            for b in blocks
        ]
        # Guarantee tagged-paragraph bookends.
        if len(fresh) == 0 or fresh[0].kind != "paragraph":
            fresh.insert(0, empty_tagged())
        if fresh[-1].kind != "paragraph":
            fresh.append(empty_tagged())

        ops: list[Op] = []
        for i in range(hi, lo - 1, -1):
            ops.append(RemoveBlockOp(block_id=span[i].id))
        for k, b in enumerate(fresh):
            ops.append(InsertBlockOp(index=lo + k, block=b, where=where))
        if props.placeholder:
            ops.append(SetSdtPropsOp(id=id, props=replace(props, placeholder=False)))

        first_para = next(b for b in fresh if b.kind == "paragraph")
        assert isinstance(first_para, Paragraph)
        return tr(ops, caret(first_para.id, 0), "command")

    return command


def replace_sdt_cell_content(id: str, runs_per_range: Sequence[Sequence[Run]]) -> Command:
    """
    Replace a CELL-HOSTED control's content in place, one tagged range at a
    time. Used when the control's ranges span multiple table cells
    (insert_fragment can't replace a cross-cell selection).
    ``runs_per_range[i]`` is the new content for the i-th range in
    ``find_sdt_ranges`` order; a missing entry leaves that range as-is. Runs are
    re-tagged with the control id; the table grid (cells, rows) is untouched.
    """

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        props = sdts.get(id) if sdts else None
        ranges = find_sdt_ranges(state.doc, id)
        if props is None or len(ranges) == 0:
            return None

        # Group by block; within a block rewrite high→low so earlier offsets stay valid.
        by_block: dict[str, list[tuple[int, SdtRange]]] = {}
        for idx, r in enumerate(ranges):
            by_block.setdefault(r.block_id, []).append((idx, r))
        ops: list[Op] = []
        for block_id, items in by_block.items():
            block = block_by_id(state.doc, block_id)
            if block is None:
                continue
            items.sort(key=lambda pair: -pair[1].start)
            for idx, r in items:
                if idx >= len(runs_per_range):
                    continue  # untouched range
                provided = runs_per_range[idx]
                base = style_at_runs(block.runs, r.start + 1)
                if base is None:
                    base = style_at_runs(block.runs, r.start)
                if base is None:
                    base = DEFAULT_CELL_CHAR
                # Preserve the inline control's full ancestry up to and including `id`.
                path = ancestry_through(base.sdt_path, id)
                if path is None:
                    path = (id,)
                # The inspector has no font UI, so typography (family/size/color) stays
                # the cell's own; only the inline toggles the user can flip (B/I/U via
                # the inline controls, links) ride over from the edited runs.
                new_runs: list[Run] = [
                    Run(
                        text=rn.text,
                        style=replace(
                            base,
                            bold=rn.style.bold,
                            italic=rn.style.italic,
                            underline=rn.style.underline,
                            strikethrough=rn.style.strikethrough,
                            vertical_align=rn.style.vertical_align,
                            highlight_color=rn.style.highlight_color,
                            link=rn.style.link,
                            sdt_path=path,
                        ),
                    )
                    for rn in provided
                ]
                if len(new_runs) == 0 or all(u16_len(rn.text) == 0 for rn in new_runs):
                    new_runs = [Run(text="", style=replace(base, sdt_path=path))]
                ops.append(DeleteRangeOp(block_id=block_id, start=r.start, end=r.end))
                ops.append(
                    InsertRunsOp(
                        at=DocPosition(block_id=block_id, offset=r.start),
                        runs=tuple(new_runs),
                    )
                )
        if len(ops) == 0:
            return None
        if props.placeholder:
            ops.append(SetSdtPropsOp(id=id, props=replace(props, placeholder=False)))
        f = ranges[0]
        return tr(ops, caret(f.block_id, f.start), "command")

    return command


def remove_content_control(id: str, delete_contents: bool) -> Command:
    """
    Remove the control: strip the run markers; optionally delete its content.
    """

    def strip_block_sdt(blk: Block) -> Block:
        if blk.sdt_path and id in blk.sdt_path:
            path = remove_sdt(blk.sdt_path, id)
            return replace(blk, revision=blk.revision + 1, sdt_path=path)
        return blk

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        props = sdts.get(id) if sdts else None
        if props is None or props.lock_control:
            return None
        ranges = find_sdt_ranges(state.doc, id)
        ops: list[Op] = []
        # Back-to-front so earlier offsets stay valid when deleting.
        for r in reversed(ranges):
            if delete_contents:
                ops.append(
                    DeleteRangeOp(block_id=r.block_id, start=r.start, end=r.end)
                )
            else:
                block = block_by_id(state.doc, r.block_id)
                assert block is not None
                runs = map_run_styles_in_range(
                    block.runs,
                    r.start,
                    r.end,
                    lambda s: replace(s, sdt_path=remove_sdt(s.sdt_path, id)),
                )
                ops.append(SetRunsOp(block_id=r.block_id, runs=runs))
        # Strip block-level sdt_path across paragraphs, images, shapes, and tables
        # so removing a block-level control never leaves dangling control ids.
        if not delete_contents:
            for bi, b in enumerate(state.doc.blocks):
                if b.kind == "table":
                    table_changed = bool(b.sdt_path and id in b.sdt_path)
                    new_rows = []
                    for ri, row in enumerate(b.rows):
                        row_changed = any(
                            cb.sdt_path and id in cb.sdt_path
                            for c in row.cells
                            for cb in c.blocks
                        )
                        if row_changed:
                            cells = tuple(
                                replace(
                                    c,
                                    blocks=tuple(strip_block_sdt(cb) for cb in c.blocks),
                                )
                                for c in row.cells
                            )
                            new_row = replace(row, cells=cells)
                            new_rows.append(new_row)
                            if not table_changed:
                                ops.append(
                                    SetTableRowOp(
                                        table_id=b.id, row_index=ri, row=new_row
                                    )
                                )
                        else:
                            new_rows.append(row)
                    if table_changed:
                        stripped_tbl = replace(
                            b,
                            revision=b.revision + 1,
                            sdt_path=remove_sdt(b.sdt_path, id),
                            rows=tuple(new_rows),
                        )
                        ops.append(RemoveBlockOp(block_id=b.id))
                        ops.append(
                            InsertBlockOp(index=bi, block=stripped_tbl, where="body")
                        )
                elif b.sdt_path and id in b.sdt_path:
                    ops.append(RemoveBlockOp(block_id=b.id))
                    ops.append(
                        InsertBlockOp(
                            index=bi, block=strip_block_sdt(b), where="body"
                        )
                    )
        ops.append(SetSdtPropsOp(id=id, props=None))
        first = ranges[0] if ranges else None
        return tr(
            ops,
            caret(first.block_id, first.start) if first is not None else state.selection,
            "command",
        )

    return command


def update_sdt_props(id: str, props: SdtProps) -> Command:
    """Update properties (alias, tag, locks, date format, list items) of a content control."""

    def command(state: EditorState) -> Transaction | None:
        sdts = state.doc.sdts
        if not sdts or id not in sdts:
            return None
        return tr([SetSdtPropsOp(id=id, props=props)], state.selection, "command")

    return command



@dataclass(frozen=True, slots=True)
class NoteRefAt:

    # Host paragraph (may live in a table cell).
    para: Paragraph
    run_idx: int
    offset: int
    id: str


def note_refs_in(
    body: Sequence[Paragraph], ref_key: Literal["footnote_ref", "endnote_ref"]
) -> tuple[NoteRefAt, ...]:
    """
    Every footnote/endnote reference of one kind in document order, walking body
    AND table-cell paragraphs so numbering stays correct wherever a ref lives.
    Shared by the insert commands (renumber-on-insert) and ``delete_note_cmd``
    (renumber-on-delete). Callers that need document ORDER of arbitrary blocks
    keep ``body`` around separately for that lookup.
    """
    refs: list[NoteRefAt] = []
    for para in body:
        # UTF-16: paragraph offsets count UTF-16 code units.
        off = 0
        for run_idx, r in enumerate(para.runs):
            # The marker field is looked up dynamically from its snake_case name.
            id = getattr(r.style, ref_key)
            if id:
                refs.append(NoteRefAt(para=para, run_idx=run_idx, offset=off, id=id))
            off += u16_len(r.text)
    return tuple(refs)


def _note_numbering(doc: Document, kind: Literal["footnote", "endnote"]) -> NoteNumberFormat:
    """
    The document-global note numbering to format new marker runs with:
    the first section (resolve order) whose verbatim
    ``w:footnotePr``/``w:endnotePr`` declares one wins - the same rule the
    importer and the layout engine use. Absent or corrupt configs yield the
    decimal default.
    """
    sections = resolve_sections(doc)
    xmls = (
        s.props.footnote_pr_xml if kind == "footnote" else s.props.endnote_pr_xml
        for s in sections
    )
    return first_note_numbering(xmls)


def insert_footnote_cmd() -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or not sel.is_collapsed:
            return None
        at = sel.focus
        loc = locate_paragraph(state.doc, at.block_id)
        # Body paragraphs OR body table cells - not header/footer bands or notes.
        if not (
            isinstance(loc, TopLocation)
            or (isinstance(loc, CellLocation) and loc.where == "body")
        ):
            return None

        body = body_paragraphs(state.doc)
        refs = note_refs_in(body, "footnote_ref")
        fn_cfg = _note_numbering(state.doc, "footnote")

        def order_of(block_id: str) -> int:
            for i, p in enumerate(body):
                if p.id == block_id:
                    return i
            return -1  # absent from the body

        caret_order = order_of(at.block_id)
        idx = 0
        while idx < len(refs):
            r = refs[idx]
            ro = order_of(r.para.id)
            if ro < caret_order or (ro == caret_order and r.offset < at.offset):
                idx += 1
            else:
                break
        new_number_text = format_note_number(
            absolute_note_number(idx + 1, fn_cfg), fn_cfg.num_fmt
        )

        ops: list[Op] = []
        # Renumber subsequent refs (one SetRunsOp per affected paragraph).
        renumber: dict[str, dict[int, str]] = {}
        for k in range(idx, len(refs)):
            r = refs[k]
            m = renumber.setdefault(r.para.id, {})
            m[r.run_idx] = format_note_number(
                absolute_note_number(k + 2, fn_cfg), fn_cfg.num_fmt
            )
        for para_id, m in renumber.items():
            p = block_by_id(state.doc, para_id)
            assert p is not None  # cell-aware (refs may live in cells)
            runs = tuple(
                replace(r, text=m[i]) if i in m else r for i, r in enumerate(p.runs)
            )
            ops.append(SetRunsOp(block_id=para_id, runs=runs))

        note_id = f"fn_{fresh_block_id()}"
        block = block_by_id(state.doc, at.block_id)
        assert block is not None
        inherited = style_at_runs(block.runs, at.offset)
        if inherited is None:
            inherited = DEFAULT_CELL_CHAR
        # Clear link and set the superscript alignment with the footnote id.
        ops.append(
            InsertTextOp(
                at=at,
                text=new_number_text,
                style=replace(
                    inherited, vertical_align="super", footnote_ref=note_id, link=None
                ),
            )
        )
        note_para = Paragraph(
            id=fresh_block_id(),
            revision=0,
            runs=(
                Run(
                    text="",
                    style=replace(
                        inherited,
                        font_size_px=12,
                        vertical_align=None,
                        footnote_ref=None,
                        link=None,
                    ),
                ),
            ),
            style=ParaStyle(
                align="left",
                line_height=1.4,
                space_before_px=0,
                space_after_px=2,
                indent_first_line_px=0,
                indent_left_px=0,
            ),
        )
        ops.append(SetFootnoteOp(note_id=note_id, paras=(note_para,)))
        # OOXML drops the caret into the new note for immediate typing.
        return tr(ops, caret(note_para.id, 0), "command")

    return command




def insert_endnote_cmd() -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or not sel.is_collapsed:
            return None
        at = sel.focus
        loc = locate_paragraph(state.doc, at.block_id)
        # Body paragraphs OR body table cells - not header/footer bands or notes.
        if not (
            isinstance(loc, TopLocation)
            or (isinstance(loc, CellLocation) and loc.where == "body")
        ):
            return None

        body = body_paragraphs(state.doc)
        refs = note_refs_in(body, "endnote_ref")
        en_cfg = _note_numbering(state.doc, "endnote")

        def order_of(block_id: str) -> int:
            for i, p in enumerate(body):
                if p.id == block_id:
                    return i
            return -1  # absent from the body

        caret_order = order_of(at.block_id)
        idx = 0
        while idx < len(refs):
            r = refs[idx]
            ro = order_of(r.para.id)
            if ro < caret_order or (ro == caret_order and r.offset < at.offset):
                idx += 1
            else:
                break
        new_number_text = format_note_number(
            absolute_note_number(idx + 1, en_cfg), en_cfg.num_fmt
        )

        ops: list[Op] = []
        # Renumber subsequent refs (one SetRunsOp per affected paragraph).
        renumber: dict[str, dict[int, str]] = {}
        for k in range(idx, len(refs)):
            r = refs[k]
            m = renumber.setdefault(r.para.id, {})
            m[r.run_idx] = format_note_number(
                absolute_note_number(k + 2, en_cfg), en_cfg.num_fmt
            )
        for para_id, m in renumber.items():
            p = block_by_id(state.doc, para_id)
            assert p is not None  # cell-aware (refs may live in cells)
            runs = tuple(
                replace(r, text=m[i]) if i in m else r for i, r in enumerate(p.runs)
            )
            ops.append(SetRunsOp(block_id=para_id, runs=runs))

        note_id = f"en_{fresh_block_id()}"
        block = block_by_id(state.doc, at.block_id)
        assert block is not None
        inherited = style_at_runs(block.runs, at.offset)
        if inherited is None:
            inherited = DEFAULT_CELL_CHAR
        # style_at_runs can echo a preceding note marker's style, so drop BOTH ref
        # flags before composing the new endnote runs - neither the superscript
        # marker nor the seeded body may carry a stray footnote_ref/endnote_ref.
        base_note_style = replace(
            inherited,
            footnote_ref=None,
            endnote_ref=None,
            vertical_align=None,
            link=None,
        )
        ops.append(
            InsertTextOp(
                at=at,
                text=new_number_text,
                style=replace(base_note_style, vertical_align="super", endnote_ref=note_id),
            )
        )
        note_para = Paragraph(
            id=fresh_block_id(),
            revision=0,
            runs=(Run(text="", style=replace(base_note_style, font_size_px=12)),),
            style=ParaStyle(
                align="left",
                line_height=1.4,
                space_before_px=0,
                space_after_px=2,
                indent_first_line_px=0,
                indent_left_px=0,
            ),
        )
        ops.append(SetEndnoteOp(note_id=note_id, paras=(note_para,)))
        # OOXML drops the caret into the new note for immediate typing.
        return tr(ops, caret(note_para.id, 0), "command")

    return command


def delete_note_cmd(kind: Literal["footnote", "endnote"], note_id: str) -> Command:
    """
    Delete a footnote/endnote by id: drop its superscript marker run from the
    host paragraph, delete the note body (``SetFootnoteOp``/``SetEndnoteOp`` with no
    paras), and renumber every remaining ref of the same kind in one
    transaction - mirroring the insert commands' renumber pass in reverse.
    Drives the note context toolbar's Delete action. No-op if the note doesn't
    exist.
    """

    def command(state: EditorState) -> Transaction | None:
        doc = state.doc
        registry = doc.footnotes if kind == "footnote" else doc.endnotes
        if not registry or note_id not in registry:
            return None
        ref_key: Literal["footnote_ref", "endnote_ref"] = (
            "footnote_ref" if kind == "footnote" else "endnote_ref"
        )

        def note_op(id: str, paras: tuple[NoteBlock, ...] | None) -> Op:
            if kind == "footnote":
                return SetFootnoteOp(note_id=id, paras=paras)
            return SetEndnoteOp(note_id=id, paras=paras)

        # Every ref of this kind, document order (body + cell paragraphs).
        refs = note_refs_in(body_paragraphs(doc), ref_key)
        target = next((r for r in refs if r.id == note_id), None)
        # Orphan body (marker already gone) - just drop the dangling body.
        if target is None:
            return tr([note_op(note_id, None)], state.selection, "command")
        cfg = _note_numbering(doc, kind)

        # Per-paragraph run edits: drop the target marker run; renumber the rest by
        # their post-deletion document order (1-based). ``None`` → drop the run.
        edits: dict[str, dict[int, str | None]] = {}

        def edit_for(para_id: str) -> dict[int, str | None]:
            return edits.setdefault(para_id, {})

        edit_for(target.para.id)[target.run_idx] = None
        for i, r in enumerate(x for x in refs if x.id != note_id):
            edit_for(r.para.id)[r.run_idx] = format_note_number(
                absolute_note_number(i + 1, cfg), cfg.num_fmt
            )

        ops: list[Op] = []
        for para_id, m in edits.items():
            p = block_by_id(doc, para_id)
            assert p is not None  # cell-aware (refs may live in cells)
            runs: list[Run] = []
            for i, run in enumerate(p.runs):
                if i not in m:
                    runs.append(run)
                    continue
                v = m[i]
                if v is not None:
                    runs.append(replace(run, text=v))
            # A paragraph must keep at least one run; if dropping the marker emptied it,
            # seed an empty run carrying a cleaned style (no stray ref/superscript flags).
            if len(runs) == 0:
                if target.run_idx < len(p.runs):
                    base = p.runs[target.run_idx]
                else:
                    assert p.runs  # the first run must exist and carry a style
                    base = p.runs[0]
                runs.append(
                    Run(
                        text="",
                        style=replace(
                            base.style, footnote_ref=None, endnote_ref=None, vertical_align=None
                        ),
                    )
                )
            ops.append(SetRunsOp(block_id=para_id, runs=tuple(runs)))
        ops.append(note_op(note_id, None))
        # Collapse the caret to where the marker was.
        return tr(ops, caret(target.para.id, target.offset), "command")

    return command


def insert_page_break() -> Command:
    """
    Split at the caret; the new paragraph starts a fresh page.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        if is_in_cell(state.doc, base.at.block_id):
            return None  # no page breaks inside cells
        new_block_id = fresh_block_id()
        base.ops.append(SplitParagraphOp(at=base.at, new_block_id=new_block_id))
        base.ops.append(
            SetParaStyleOp(block_id=new_block_id, patch={"page_break_before": True})
        )
        return tr(base.ops, caret(new_block_id, 0), "command")

    return command


def insert_column_break() -> Command:
    """
    Split; the new paragraph starts the next newspaper column (a layout no-op in
    single-column sections, exactly like OOXML).
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        if is_in_cell(state.doc, base.at.block_id):
            return None
        new_block_id = fresh_block_id()
        base.ops.append(SplitParagraphOp(at=base.at, new_block_id=new_block_id))
        base.ops.append(
            SetParaStyleOp(block_id=new_block_id, patch={"column_break_before": True})
        )
        return tr(base.ops, caret(new_block_id, 0), "command")

    return command


def toggle_char_style(
    key: Literal[
        "bold", "italic", "underline", "strikethrough", "caps", "small_caps", "double_strikethrough"
    ],
) -> Command:
    """Toggles the named inline style over the selection: if every covered
    character already has it, remove it; otherwise apply it (OOXML behavior).
    Keys are the Python ``CharStyle`` field names."""

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or sel.is_collapsed:
            return None  # pending typing-style: milestone 5
        from_, to = ordered_range(state, sel)
        blocks = paragraphs_of(state.doc)
        fi = block_index_of(state.doc, from_.block_id)
        ti = block_index_of(state.doc, to.block_id)

        # Toggle semantics: if every covered character already has the style, remove
        # it; otherwise apply it (OOXML behavior).
        segments: list[tuple[Paragraph, int, int]] = []
        for i in range(fi, ti + 1):
            # access); Python would silently hand back the LAST block for a negative
            # index, so guard explicitly (unreachable: from/to are ordered paragraph
            # ids of this very list).
            if i < 0 or i >= len(blocks):
                break
            block = blocks[i]
            # UTF-16: paragraph length counts UTF-16 code units.
            length = u16_len(text_of_runs(block.runs))
            start = from_.offset if i == fi else 0
            end = to.offset if i == ti else length
            if end > start:
                segments.append((block, start, end))
        if len(segments) == 0:
            return None
        all_set = all(
            all(getattr(r.style, key) for r in slice_runs(block.runs, start, end))
            for block, start, end in segments
        )
        patch: dict[str, Any] = {key: not all_set}

        ops: list[Op] = [
            SetRunsOp(
                block_id=block.id,
                runs=apply_style_patch_to_runs(block.runs, start, end, patch),
            )
            for block, start, end in segments
        ]
        return tr(ops, sel, "command")  # selection is preserved (lengths unchanged)

    return command


def protected_block_key(doc: Document, block: Block) -> str | None:
    """
    A structured region the caret sits inside that insert-at-caret must NOT
    split: a TOC, a block-level field, or a block-level content control (SDT).
    Returns a stable key - contiguous blocks sharing it form the region - or
    None. Inline (run-level) field/SDT membership is handled separately by
    ``caret_inline_field_key``. Splitting one of these corrupts it, as
    reproduced live for the TOC.)
    """
    if block.kind == "paragraph":
        # A populated TOC's entries carry a TOC entry; an empty/placeholder TOC is
        # just the TOC anchor paragraph - treat both as one "toc" region.
        if block.style.toc_entry:
            return "toc"
        if doc.toc_anchor_block_id is not None and block.id == doc.toc_anchor_block_id:
            return "toc"
    if block.field_id is not None:
        return "field:" + block.field_id
    sdt = block.sdt_path
    if sdt and len(sdt) > 0:
        return "sdt:" + sdt[0]
    return None


def run_at_char_index(runs: Sequence[Run], char_index: int) -> Run | None:
    """
    The run covering the character at ``char_index`` (0-based) in a paragraph,
    or None when out of range.
    """
    if char_index < 0:
        return None
    # UTF-16: run lengths count UTF-16 code units.
    acc = 0
    for r in runs:
        length = u16_len(r.text)
        if char_index < acc + length:
            return r
        acc += length
    return None


def caret_inline_field_key(block: Block, offset: int) -> str | None:
    """
    The inline field/SDT the caret is strictly INSIDE, or None. The caret is
    inside a field when the characters on BOTH sides of it belong to the same
    field/SDT - so a caret at a field's outer edge (where a split is safe) is
    NOT flagged.
    """
    if block.kind != "paragraph":
        return None

    def key_of(r: Run | None) -> str | None:
        if r is None:
            return None
        if r.style.field_id is not None:
            return "field:" + r.style.field_id
        if r.style.sdt_path and len(r.style.sdt_path) > 0:
            return "sdt:" + r.style.sdt_path[0]
        return None

    before = key_of(run_at_char_index(block.runs, offset - 1))
    after = key_of(run_at_char_index(block.runs, offset))
    return before if before is not None and before == after else None


def insert_block_at_caret(
    state: EditorState, make_block: Callable[[], Block]
) -> Transaction | None:
    """
    Insert an atomic block (image/shape/table/equation) at a collapsed
    top-level caret: split the paragraph there and slot the block between head
    and tail. When the caret sits inside a field/TOC/SDT, splitting would
    corrupt it, so the block is REDIRECTED to just after the whole region
    instead of splitting the flow.
    """
    sel = state.selection
    if sel is None or not sel.is_collapsed:
        return None
    at = sel.focus
    blocks = state.doc.blocks
    bi = next((i for i, b in enumerate(blocks) if b.id == at.block_id), -1)
    if bi < 0:
        return None  # inside a cell
    block = make_block()

    # Keep a field, TOC or control whole: insert past the end of the region.
    region_key = protected_block_key(state.doc, blocks[bi])
    if region_key is None:
        region_key = caret_inline_field_key(blocks[bi], at.offset)
    if region_key is not None:
        end = bi
        while end + 1 < len(blocks) and protected_block_key(
            state.doc, blocks[end + 1]
        ) == region_key:
            end += 1
        after = blocks[end + 1] if end + 1 < len(blocks) else None
        # Land the caret at the start of the body paragraph after the region. If the region
        # ends the document, or the next block isn't a paragraph (a table/image/shape can't
        # hold a text caret), keep the caret where it was - the block still lands correctly.
        next_sel = (
            caret(after.id, 0) if after is not None and after.kind == "paragraph" else sel
        )
        return tr([InsertBlockOp(index=end + 1, block=block)], next_sel, "command")

    tail_id = fresh_block_id()
    ops: list[Op] = [
        SplitParagraphOp(at=at, new_block_id=tail_id),
        InsertBlockOp(index=bi + 1, block=block),
    ]
    return tr(ops, caret(tail_id, 0), "command")


def insert_image(
    src: str, width_px: float, height_px: float, media_id: str | None = None
) -> Command:

    def command(state: EditorState) -> Transaction | None:
        def make_image() -> ImageBlock:
            block = ImageBlock(
                id=fresh_block_id(),
                revision=0,
                src=src,
                width_px=width_px,
                height_px=height_px,
                align="center",
                # Content address (sha256) so the bytes survive serialize/export and resolve
                # from the shared media store after a commit-back from a child document.
                # The id is only set when truthy.
                media_id=media_id if media_id else None,
            )
            # Born on the floating layer, centred in the text column: a fresh
            # insert must be draggable, and an inline block never is.
            return replace(block, anchor=_seed_floating_anchor(state, block))

        return insert_block_at_caret(state, make_image)

    return command


SHAPE_DEFAULT_WIDTH_PX: Final[int] = 180
SHAPE_DEFAULT_HEIGHT_PX: Final[int] = 120


def insert_shape(preset: ShapePreset, shape_id: str | None = None) -> Command:
    """
    Insert a drawing shape (preset geometry) as its own block at the caret.
    Seeds a solid fill + solid outline so the shape is visible and immediately
    editable. A "line" preset gets no fill - OOXML prst="line" is the box
    diagonal, a stroke-only geometry - but keeps a full box so it stays
    selectable/resizable. The host may pass an explicit ``shape_id`` so it can
    select + reveal the new shape after dispatch; omitted, one is minted.
    """

    def command(state: EditorState) -> Transaction | None:
        def make_shape() -> ShapeBlock:
            shape = ShapeBlock(
                id=fresh_block_id() if shape_id is None else shape_id,
                revision=0,
                geometry=ShapeGeometry(preset=preset),
                width_px=SHAPE_DEFAULT_WIDTH_PX,
                height_px=SHAPE_DEFAULT_HEIGHT_PX,
                align="left",
                stroke=ShapeStrokeSolid(color="#1f77b4", width_pt=1),
            )
            if preset != "line":
                shape = replace(shape, fill=ShapeFillSolid(color="#bcd6ef"))
            # Born on the floating layer, centred in the text column: a fresh
            # insert must be draggable, and an inline block never is.
            return replace(shape, anchor=_seed_floating_anchor(state, shape))

        return insert_block_at_caret(state, make_shape)

    return command


def empty_shape_text_body(para_id: str) -> ShapeTextBody:
    """
    A fresh, empty text-box body: one empty paragraph (document-default styling)
    so a caret can land inside immediately and it exports as a wps:txbx carrying
    a single empty w:p - the shape of body the txbx round-trip already handles
.
    """
    return ShapeTextBody(
        blocks=(
            Paragraph(
                id=para_id,
                revision=0,
                runs=(Run(text="", style=DEFAULT_CHAR_STYLE),),
                style=DEFAULT_PARA_STYLE,
            ),
        )
    )


def insert_text_box(shape_id: str, para_id: str) -> Command:
    """
    Insert a TEXT BOX - a rectangle-geometry shape carrying an empty, editable
    text body - as its own block at the caret (Insert → Shapes → Text Box,
    ). Unlike ``insert_shape`` it seeds ``text`` with one empty
    paragraph so the host can drop the caret inside right away, and it
    round-trips as wps:txbx. A light fill + thin outline read like OOXML's
    default text box. The shape + first-paragraph ids are supplied by the
    caller so it can enter the new body deterministically after dispatch.
    """

    def command(state: EditorState) -> Transaction | None:
        shape = ShapeBlock(
            id=shape_id,
            revision=0,
            geometry=ShapeGeometry(preset="rect"),
            width_px=SHAPE_DEFAULT_WIDTH_PX,
            height_px=SHAPE_DEFAULT_HEIGHT_PX,
            align="left",
            fill=ShapeFillSolid(color="#ffffff"),
            stroke=ShapeStrokeSolid(color="#1f77b4", width_pt=1),
            text=empty_shape_text_body(para_id),
        )
        floating = replace(shape, anchor=_seed_floating_anchor(state, shape))
        return insert_block_at_caret(state, lambda: floating)

    return command


def add_shape_text(block_id: str, para_id: str) -> Command:
    """
    Start a text body on an existing text-LESS shape (the "Add text" gesture:
    double-click, right-click menu, or shape toolbar). TOP-LEVEL
    only: a cell-nested shape's text box is not in the locatable paragraph
    space, so it stays read-only. No-op if the shape already carries
    a non-empty body or isn't a top-level shape. Reuses ``SetShapePropsOp``'s ``text``
    patch (whose inverse clears the body, so one undo removes it).
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        if not isinstance(loc, TopBlockLocation):
            return None
        if loc.block.text and len(loc.block.text.blocks) > 0:
            return None
        return tr(
            [
                SetShapePropsOp(
                    block_id=block_id,
                    patch=ShapePropsPatch(text=empty_shape_text_body(para_id)),
                )
            ],
            state.selection,
            "command",
        )

    return command


def default_chart_spec(kind: ChartKind = "col") -> ChartSpec:
    """Return a clean starter :class:`ChartSpec` for newly inserted charts."""
    cats = ("Q1", "Q2", "Q3", "Q4")
    series: tuple[ChartSeries, ...]
    if kind in ("pie", "doughnut"):
        series = (
            ChartSeries(
                name="Share",
                values=(34.0, 26.0, 22.0, 18.0),
                fill_color=DEFAULT_CHART_PALETTE[0],
            ),
        )
    elif kind == "scatter":
        series = (
            ChartSeries(
                name="Series 1",
                values=(2.4, 3.8, 4.5, 5.2),
                x_values=(1.0, 2.0, 3.0, 4.0),
                fill_color=DEFAULT_CHART_PALETTE[0],
                stroke_color=DEFAULT_CHART_PALETTE[0],
            ),
            ChartSeries(
                name="Series 2",
                values=(1.6, 2.9, 3.3, 4.8),
                x_values=(1.2, 2.4, 3.1, 4.2),
                fill_color=DEFAULT_CHART_PALETTE[1],
                stroke_color=DEFAULT_CHART_PALETTE[1],
            ),
        )
    else:
        series = (
            ChartSeries(
                name="Series 1",
                values=(4.3, 2.5, 3.5, 4.5),
                fill_color=DEFAULT_CHART_PALETTE[0],
                stroke_color=DEFAULT_CHART_PALETTE[0],
            ),
            ChartSeries(
                name="Series 2",
                values=(2.4, 4.4, 1.8, 2.8),
                fill_color=DEFAULT_CHART_PALETTE[1],
                stroke_color=DEFAULT_CHART_PALETTE[1],
            ),
            ChartSeries(
                name="Series 3",
                values=(2.0, 2.0, 3.0, 5.0),
                fill_color=DEFAULT_CHART_PALETTE[2],
                stroke_color=DEFAULT_CHART_PALETTE[2],
            ),
        )
    return ChartSpec(
        kind=kind,
        title="Chart Title",
        categories=cats,
        series=series,
        legend_pos="b",
        val_axis=ChartAxis(kind="val", position="l", show_gridlines=True),
    )


def default_diagram_spec(layout: DiagramLayoutKind = "process") -> DiagramSpec:
    """Return a clean starter :class:`DiagramSpec` for newly inserted diagrams."""
    nodes: tuple[DiagramNode, ...]
    if layout == "hierarchy":
        nodes = (
            DiagramNode(
                id="n1",
                text="Lead",
                children=(
                    DiagramNode(id="n2", text="Branch A"),
                    DiagramNode(id="n3", text="Branch B"),
                    DiagramNode(id="n4", text="Branch C"),
                ),
            ),
        )
    elif layout == "matrix":
        nodes = (
            DiagramNode(id="n1", text="Quadrant 1"),
            DiagramNode(id="n2", text="Quadrant 2"),
            DiagramNode(id="n3", text="Quadrant 3"),
            DiagramNode(id="n4", text="Quadrant 4"),
        )
    else:
        nodes = (
            DiagramNode(id="n1", text="Step 1"),
            DiagramNode(id="n2", text="Step 2"),
            DiagramNode(id="n3", text="Step 3"),
        )
    return DiagramSpec(layout=layout, nodes=nodes, palette=DEFAULT_DIAGRAM_PALETTE)


def insert_chart_cmd(
    spec: ChartSpec | None = None,
    *,
    width_px: float = 480.0,
    height_px: float = 288.0,
    block_id: str | None = None,
) -> Command:
    """Insert a live editable chart block at the caret."""

    def command(state: EditorState) -> Transaction | None:
        from solidwriting.formats.docx._parser.charts import build_live_chart_shape_block

        resolved = spec if spec is not None else default_chart_spec("col")

        def make_chart() -> ShapeBlock:
            bid = fresh_block_id() if block_id is None else block_id
            return build_live_chart_shape_block(
                resolved,
                width_px,
                height_px,
                bid,
                align="center",
            )

        return insert_block_at_caret(state, make_chart)

    return command


def update_chart_cmd(
    block_id: str,
    spec: ChartSpec,
    *,
    xlsx_bytes: bytes | None = None,
    style_xml: str | None = None,
    colors_xml: str | None = None,
    origin: TransactionOrigin = "command",
) -> Command:
    """Replace a live chart block with an updated spec and payload atomically."""

    def command(state: EditorState) -> Transaction | None:
        from solidwriting.formats.docx._parser.charts import build_live_chart_shape_block

        found = container_of(state.doc, block_id)
        if found is None:
            return None
        existing = container_blocks(state.doc, found.where)[found.index]
        if not isinstance(existing, ShapeBlock):
            return None
        old_payload = existing.chart
        updated = build_live_chart_shape_block(
            spec,
            existing.width_px,
            existing.height_px,
            existing.id,
            style_xml=(
                style_xml
                if style_xml is not None
                else (old_payload.style_xml if old_payload is not None else None)
            ),
            colors_xml=(
                colors_xml
                if colors_xml is not None
                else (old_payload.colors_xml if old_payload is not None else None)
            ),
            xlsx_bytes=xlsx_bytes,
            existing=existing,
        )
        return tr(
            [
                RemoveBlockOp(block_id=block_id),
                InsertBlockOp(index=found.index, block=updated, where=found.where),
            ],
            state.selection,
            origin,
        )

    return command


def insert_diagram_cmd(
    spec: DiagramSpec | None = None,
    *,
    width_px: float = 480.0,
    height_px: float = 240.0,
    block_id: str | None = None,
) -> Command:
    """Insert a live editable Diagram diagram block at the caret."""

    def command(state: EditorState) -> Transaction | None:
        from solidwriting.formats.docx._parser.charts import build_live_diagram_shape_block

        resolved = spec if spec is not None else default_diagram_spec("process")

        def make_diagram() -> ShapeBlock:
            bid = fresh_block_id() if block_id is None else block_id
            return build_live_diagram_shape_block(
                resolved,
                width_px,
                height_px,
                bid,
                align="center",
            )

        return insert_block_at_caret(state, make_diagram)

    return command


def update_diagram_cmd(
    block_id: str,
    spec: DiagramSpec,
    *,
    origin: TransactionOrigin = "command",
) -> Command:
    """Replace a live Diagram diagram block with an updated spec atomically."""

    def command(state: EditorState) -> Transaction | None:
        from solidwriting.formats.docx._parser.charts import build_live_diagram_shape_block

        found = container_of(state.doc, block_id)
        if found is None:
            return None
        existing = container_blocks(state.doc, found.where)[found.index]
        if not isinstance(existing, ShapeBlock):
            return None
        updated = build_live_diagram_shape_block(
            spec,
            existing.width_px,
            existing.height_px,
            existing.id,
            existing=existing,
        )
        return tr(
            [
                RemoveBlockOp(block_id=block_id),
                InsertBlockOp(index=found.index, block=updated, where=found.where),
            ],
            state.selection,
            origin,
        )

    return command


def insert_equation(equation: MathEquation) -> Command:

    def command(state: EditorState) -> Transaction | None:
        return insert_block_at_caret(
            state,
            lambda: EquationBlock(
                id=fresh_block_id(),
                revision=0,
                equation=equation,
                align="center",
            ),
        )

    return command


def edit_equation_cmd(block_id: str, equation: MathEquation) -> Command:

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetEquationOp(block_id=block_id, equation=equation)],
            state.selection,
            "command",
        )

    return command


def set_equation_align_cmd(
    block_id: str, align: Literal["left", "center", "right"]
) -> Command:
    """
    Set a display equation's horizontal alignment (left / center / right).
    Container-aware: resolves equations in the body, header/footer bands, or
    table cells (cf. the cell-aware reducer op).
    """

    def command(state: EditorState) -> Transaction | None:
        if locate_equation(state.doc, block_id) is None:
            return None
        return tr(
            [SetEquationAlignOp(block_id=block_id, align=align)],
            state.selection,
            "command",
        )

    return command


EQUATION_SCALE_MIN: Final[float] = 0.25
EQUATION_SCALE_MAX: Final[float] = 4


def set_equation_scale_cmd(block_id: str, scale: float) -> Command:
    """
    Set a display equation's uniform size multiplier (drag-to-resize, like an
    image). Clamps to [EQUATION_SCALE_MIN, EQUATION_SCALE_MAX]; a scale of ~1
    clears the field back to the default. Container-aware via locate_equation.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_equation(state.doc, block_id)
        if loc is None:
            return None
        if not math.isfinite(scale):
            return None
        clamped = min(EQUATION_SCALE_MAX, max(EQUATION_SCALE_MIN, scale))
        # Missing scale means 1.
        current = loc.block.scale if loc.block.scale is not None else 1
        if clamped == current:
            return None  # no-op - don't dirty history
        return tr(
            [SetEquationScaleOp(block_id=block_id, scale=clamped)],
            state.selection,
            "command",
        )

    return command


def insert_inline_equation(equation: MathEquation) -> Command:
    """
    Insert an inline equation (a single U+FFFC run carrying the MathML) at the
    caret, in the surrounding text style. Mirrors ``insert_field_cmd``.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        base_style = field_base_style(state.doc, base.at.block_id, base.at.offset)
        if base_style is None:
            return None
        runs = (
            Run(
                text="\N{OBJECT REPLACEMENT CHARACTER}",
                style=replace(base_style, equation=replace(equation, display=False)),
            ),
        )
        base.ops.append(InsertRunsOp(at=base.at, runs=runs))
        return tr(
            base.ops, caret(base.at.block_id, base.at.offset + 1), "command"
        )

    return command


def edit_inline_equation_cmd(
    block_id: str, offset: int, equation: MathEquation
) -> Command:
    """
    Replace an existing inline equation (the run at ``block_id``/``offset``)
    with new MathML, preserving the run's surrounding style.
    """

    def command(state: EditorState) -> Transaction | None:
        b = block_by_id(state.doc, block_id)
        if b is None or b.kind != "paragraph":
            return None
        # `offset` is the equation char's INDEX (the run AT it), not a caret position.
        style = style_of_char_at(b.runs, offset)
        if style is None or style.equation is None:
            return None
        ops: list[Op] = [
            DeleteRangeOp(block_id=block_id, start=offset, end=offset + 1),
            InsertRunsOp(
                at=DocPosition(block_id=block_id, offset=offset),
                runs=(
                    Run(
                        text="\N{OBJECT REPLACEMENT CHARACTER}",
                        style=replace(style, equation=replace(equation, display=False)),
                    ),
                ),
            ),
        ]
        return tr(ops, caret(block_id, offset + 1), "command")

    return command


_SYMBOL_HEX_PREFIX = re.compile(r"^\s*[+-]?(?:0[xX])?[0-9a-fA-F]+")


def decode_symbol_glyph(char_hex: str) -> str:
    m = _SYMBOL_HEX_PREFIX.match(char_hex)
    if m is None:
        return "\N{REPLACEMENT CHARACTER}"  # no hex prefix to decode
    token = m.group(0).strip()
    sign = -1 if token.startswith("-") else 1
    digits = token.lstrip("+-")
    if digits[:2].lower() == "0x":
        digits = digits[2:]
    cp = sign * int(digits, 16)
    # Reject non-positive values and anything past the Unicode limit.
    if cp > 0 and cp <= 0x10FFFF:
        return chr(cp)
    return "\N{REPLACEMENT CHARACTER}"


def insert_symbol_cmd(font: str, char_hex: str) -> Command:
    """
    Insert a symbol-font glyph at the caret (OOXML w:sym): a run whose ``text``
    is the decoded glyph, ``font_family`` is the symbol font (so it paints
    correctly without consulting the marker), and ``symbol`` carries the font +
    upper-case hex code point for a faithful docx round-trip. Mirrors
    insert_inline_equation / insert_field_cmd.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        base_style = field_base_style(state.doc, base.at.block_id, base.at.offset)
        if base_style is None:
            return None
        char = char_hex.upper()
        glyph = decode_symbol_glyph(char)
        runs = (
            Run(
                text=glyph,
                style=replace(
                    base_style,
                    font_family=f"{font}, sans-serif",
                    symbol=SymbolGlyph(font=font, char=char),
                ),
            ),
        )
        base.ops.append(InsertRunsOp(at=base.at, runs=runs))
        # UTF-16: the caret lands after the glyph's UTF-16 length.
        return tr(
            base.ops,
            caret(base.at.block_id, base.at.offset + u16_len(glyph)),
            "command",
        )

    return command


def remove_inline_equation_cmd(block_id: str, offset: int) -> Command:
    """
    Delete an inline equation (the single U+FFFC run at char index ``offset``).
    """

    def command(state: EditorState) -> Transaction | None:
        b = block_by_id(state.doc, block_id)
        if b is None or b.kind != "paragraph":
            return None
        style = style_of_char_at(b.runs, offset)
        if style is None or style.equation is None:
            return None
        return tr(
            [DeleteRangeOp(block_id=block_id, start=offset, end=offset + 1)],
            caret(block_id, offset),
            "command",
        )

    return command

def insert_table(rows: int, cols: int) -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        block = block_by_id(state.doc, sel.focus.block_id)
        style = (
            style_at_runs(block.runs, sel.focus.offset)
            if block is not None
            else None
        )
        if style is None:
            # inline literal (16px - NOT DEFAULT_CELL_CHAR's 14px).
            style = CharStyle(
                font_family="Georgia, serif",
                font_size_px=16,
                bold=False,
                italic=False,
                underline=False,
                strikethrough=False,
                color="#202124",
            )
        char_style = style

        def cell_para() -> Paragraph:
            return Paragraph(
                id=fresh_block_id(),
                revision=0,
                runs=(Run(text="", style=char_style),),
                style=ParaStyle(
                    align="left",
                    line_height=1.4,
                    space_before_px=0,
                    space_after_px=0,
                    indent_first_line_px=0,
                    indent_left_px=0,
                ),
            )

        def make_table() -> Block:
            return TableBlock(
                id=fresh_block_id(),
                revision=0,
                rows=tuple(
                    TableRow(
                        cells=tuple(
                            TableCell(id=fresh_block_id(), blocks=(cell_para(),))
                            for _ in range(cols)
                        )
                    )
                    for _ in range(rows)
                ),
            )

        return insert_block_at_caret(state, make_table)

    return command




@dataclass(frozen=True, slots=True)
class CellContext:

    table: TableBlock
    bi: int
    ri: int
    ci: int


def cell_context(state: EditorState) -> CellContext | None:
    sel = state.selection
    if sel is None:
        return None
    loc = locate_paragraph(state.doc, sel.focus.block_id)
    if not isinstance(loc, CellLocation):
        return None
    table = container_blocks(state.doc, loc.where)[loc.bi]
    assert isinstance(table, TableBlock)  # cast
    return CellContext(table=table, bi=loc.bi, ri=loc.ri, ci=loc.ci)


def first_cell_para(cell: TableCell | None) -> Paragraph | None:
    """
    First caret-capable paragraph of a cell (cells may lead with images now).
    """
    if cell is None:
        return None
    for b in cell.blocks:
        if isinstance(b, Paragraph):
            return b
    return None


def clone_cell_format(proto: TableCell | None) -> dict[str, Any]:
    """
    Carry a proto cell's VISUAL format (not its content, merges, or width) onto a
    freshly inserted cell, so a new row/column inherits the look of the
    row/column it grew from. Table-level defaults (borders/shading/cell margin)
    are baked onto every cell at import/build time, so without this a new cell
    falls back to the engine's bare defaults (light grid, no fill, default
    padding) instead of the table's. col_span/row_span/preferred_width are
    intentionally NOT copied.
    """
    if proto is None:
        return {}
    out: dict[str, Any] = {}
    if proto.shading is not None:
        out["shading"] = proto.shading
    if proto.borders is not None:
        out["borders"] = deepcopy(proto.borders)
    if proto.margin is not None:
        out["margin"] = replace(proto.margin)
    if proto.v_align is not None:
        out["v_align"] = proto.v_align
    if proto.text_direction is not None:
        out["text_direction"] = proto.text_direction
    if proto.no_wrap is not None:
        out["no_wrap"] = proto.no_wrap
    if proto.fit_text is not None:
        out["fit_text"] = proto.fit_text
    if proto.hide_mark is not None:
        out["hide_mark"] = proto.hide_mark
    return out


def empty_cell_para(proto: Paragraph | None) -> Paragraph:
    if proto is not None and proto.runs:
        run_style = proto.runs[0].style
    else:
        run_style = DEFAULT_CELL_CHAR
    if proto is not None:
        para_style = replace(proto.style)  # ``{...proto.style }``
    else:
        para_style = ParaStyle(
            align="left",
            line_height=1.35,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        )
    return Paragraph(
        id=fresh_block_id(), revision=0, runs=(Run(text="", style=run_style),), style=para_style
    )


def insert_table_row_cmd(side: Literal["above", "below"]) -> Command:

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        proto_row = ctx.table.rows[ctx.ri]
        row = TableRow(
            cells=tuple(
                TableCell(
                    id=fresh_block_id(),
                    blocks=(empty_cell_para(first_cell_para(c)),),
                    **clone_cell_format(c),
                )
                for c in proto_row.cells
            )
        )
        row_index = ctx.ri if side == "above" else ctx.ri + 1
        caret_cell = row.cells[min(ctx.ci, len(row.cells) - 1)]
        assert caret_cell.blocks  # the first block must exist for the caret
        return tr(
            [InsertTableRowOp(table_id=ctx.table.id, row_index=row_index, row=row)],
            caret(caret_cell.blocks[0].id, 0),
            "command",
        )

    return command


def insert_table_column_cmd(side: Literal["left", "right"]) -> Command:

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        col_index = ctx.ci if side == "left" else ctx.ci + 1

        def proto_of(row: TableRow) -> TableCell | None:
            # Ragged rows: an out-of-range column is absent.
            return row.cells[ctx.ci] if 0 <= ctx.ci < len(row.cells) else None

        cells = tuple(
            TableCell(
                id=fresh_block_id(),
                blocks=(empty_cell_para(first_cell_para(proto_of(row))),),
                **clone_cell_format(proto_of(row)),
            )
            for row in ctx.table.rows
        )
        caret_cell = cells[ctx.ri] if 0 <= ctx.ri < len(cells) else None
        assert caret_cell is not None  # the caret is always in a real cell
        assert caret_cell.blocks  # the new column always has a cell
        return tr(
            [InsertTableColumnOp(table_id=ctx.table.id, col_index=col_index, cells=cells)],
            caret(caret_cell.blocks[0].id, 0),
            "command",
        )

    return command


def caret_after_table(state: EditorState, bi: int) -> DocSelection | None:
    """
    Caret target for after a whole table (or its last row/col) disappears.
    """
    blocks = state.doc.blocks
    # Out-of-range neighbours are absent, so guard instead of wrapping around.
    neighbor: Block | None = None
    nxt = bi + 1
    if 0 <= nxt < len(blocks):
        neighbor = blocks[nxt]
    else:
        prev = bi - 1
        if 0 <= prev < len(blocks):
            neighbor = blocks[prev]
    if neighbor is not None and neighbor.kind == "paragraph":
        return caret(neighbor.id, 0)
    return None


def delete_table_row_cmd() -> Command:

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        if len(ctx.table.rows) <= 1:
            return delete_table_cmd()(state)
        target_row = ctx.table.rows[1 if ctx.ri == 0 else ctx.ri - 1]
        target_cells = target_row.cells
        idx = min(ctx.ci, len(target_cells) - 1)
        caret_para = first_cell_para(target_cells[idx] if 0 <= idx < len(target_cells) else None)
        if caret_para is None:
            for c in target_cells:
                found = first_cell_para(c)
                if found is not None:
                    caret_para = found
                    break
        return tr(
            [RemoveTableRowOp(table_id=ctx.table.id, row_index=ctx.ri)],
            caret(caret_para.id, 0) if caret_para is not None else state.selection,
            "command",
        )

    return command


def delete_table_column_cmd() -> Command:

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        col_count = max((len(r.cells) for r in ctx.table.rows), default=0)
        if col_count <= 1:
            return delete_table_cmd()(state)
        row = ctx.table.rows[ctx.ri]
        idx = 1 if ctx.ci == 0 else ctx.ci - 1
        caret_para = first_cell_para(
            row.cells[idx] if 0 <= idx < len(row.cells) else None
        )
        return tr(
            [RemoveTableColumnOp(table_id=ctx.table.id, col_index=ctx.ci)],
            caret(caret_para.id, 0) if caret_para is not None else state.selection,
            "command",
        )

    return command


@dataclass(frozen=True, slots=True)
class TableById:

    table: TableBlock
    where: Literal["body"] | BandContainer


def find_table_by_id(doc: Document, table_id: str) -> TableById | None:
    """
    Find a body- or band-level table by id (cell selections are body-only today,
    but a table can also live in a header/footer story).
    """
    wheres: tuple[Literal["body"], *tuple[BandContainer, ...]] = ("body", *BAND_CONTAINERS)
    for where in wheres:
        for b in container_list_of(doc, where):
            if b.kind == "table" and b.id == table_id:
                assert isinstance(b, TableBlock)
                return TableById(table=b, where=where)
    return None


def cell_range_from_state(
    state: EditorState, override: CellSelection | None = None
) -> tuple[TableBlock, GridRect] | None:
    """
    Resolve a rectangular cell range to act on: an explicit ``override`` (the
    modal passes the range it captured) or the live cell selection wins;
    otherwise a text selection straddling two cells of the same table is the
    rectangle between them. Returns grid-space coordinates.
    """
    cs = override if override is not None else state.cell_selection
    if cs is not None:
        found = find_table_by_id(state.doc, cs.table_id)
        if found is None:
            return None
        return (
            found.table,
            GridRect(
                r0=cs.anchor.row, c0=cs.anchor.col, r1=cs.focus.row, c1=cs.focus.col
            ),
        )
    sel = state.selection
    if sel is None:
        return None
    a = locate_paragraph(state.doc, sel.anchor.block_id)
    f = locate_paragraph(state.doc, sel.focus.block_id)
    if (
        not isinstance(a, CellLocation)
        or not isinstance(f, CellLocation)
        or a.where != f.where
        or a.bi != f.bi
    ):
        return None
    table = container_blocks(state.doc, a.where)[a.bi]
    assert isinstance(table, TableBlock)  # cast
    grid = build_table_grid(table)
    oa = grid_origin_of_cell(grid, a.ri, a.ci)
    of = grid_origin_of_cell(grid, f.ri, f.ci)
    if oa is None or of is None:
        return None
    return (table, GridRect(r0=oa.row, c0=oa.col, r1=of.row, c1=of.col))


def is_blank_para(b: Block) -> bool:
    """
    A block is "blank" if it's an empty paragraph. Would avoid stacking a pile
    of empty paragraphs when merging mostly-empty cells.
    """
    return b.kind == "paragraph" and all(u16_len(r.text) == 0 for r in b.runs)


def merged_blocks(cells: Sequence[TableCell]) -> tuple[Block, ...]:
    """
    Concatenate covered cells' content for a merge, dropping wholly-blank cells
    unless they're all blank (then keep the first cell's single paragraph).
    """
    non_blank = [c for c in cells if not all(is_blank_para(b) for b in c.blocks)]
    if len(non_blank) == 0:
        assert cells  # a table always has at least one cell
        return cells[0].blocks[:1]
    return tuple(b for c in non_blank for b in c.blocks)


def merge_cells_cmd() -> Command:
    """
    Merge any rectangular block of cells (horizontal, vertical, or 2-D) into one
    spanning cell. The rectangle is normalized so it can't bisect an existing
    merged cell. Content concatenates into the top-left; styling follows it.
    Emitted as one ``SetTableStructureOp`` (multiple rows change), invertible.
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        range_table, range_rect = found
        grid = build_table_grid(range_table)
        rect = normalize_rect(grid, range_rect)
        if rect.r0 == rect.r1 and rect.c0 == rect.c1:
            return None  # single cell - nothing to merge
        slot = grid.slots[rect.r0][rect.c0]
        assert slot is not None
        top_left = slot.cell
        col_span = rect.c1 - rect.c0 + 1
        row_span = rect.r1 - rect.r0 + 1
        kwargs: dict[str, Any] = {
            "id": top_left.id,
            "blocks": merged_blocks(tuple(s.cell for s in cells_in_rect(grid, rect))),
        }
        if col_span > 1:
            kwargs["col_span"] = col_span
        if row_span > 1:
            kwargs["row_span"] = row_span
        if top_left.shading is not None:
            kwargs["shading"] = top_left.shading
        if top_left.borders is not None:
            kwargs["borders"] = top_left.borders
        if top_left.margin is not None:
            kwargs["margin"] = top_left.margin
        if top_left.cell_change_xml is not None:
            kwargs["cell_change_xml"] = top_left.cell_change_xml
        if top_left.cell_mark_xml is not None:
            kwargs["cell_mark_xml"] = top_left.cell_mark_xml
        if top_left.cnf_style is not None:
            kwargs["cnf_style"] = top_left.cnf_style
        merged = TableCell(**kwargs)
        rows = merge_rows(grid, rect, merged)
        first_para = first_cell_para(merged)
        return tr(
            [structure_op(range_table, rows)],
            caret(first_para.id, 0) if first_para is not None else None,
            "command",
        )

    return command


@dataclass(frozen=True, slots=True)
class _UnmergeTarget:

    table: TableBlock
    row: int
    col: int
    cell: TableCell


def unmerge_target(state: EditorState) -> _UnmergeTarget | None:
    """
    The cell to unmerge: the top-left of an active cell selection, else the cell
    containing the caret.
    """
    cs = state.cell_selection
    if cs is not None:
        found = find_table_by_id(state.doc, cs.table_id)
        if found is None:
            return None
        grid = build_table_grid(found.table)
        rect = normalize_rect(
            grid,
            GridRect(
                r0=cs.anchor.row, c0=cs.anchor.col, r1=cs.focus.row, c1=cs.focus.col
            ),
        )
        slot_row = grid.slots[rect.r0] if 0 <= rect.r0 < len(grid.slots) else None
        slot = slot_row[rect.c0] if slot_row is not None and 0 <= rect.c0 < len(slot_row) else None
        if slot is None:
            return None
        return _UnmergeTarget(
            table=found.table, row=slot.origin_row, col=slot.origin_col, cell=slot.cell
        )
    ctx = cell_context(state)
    if ctx is None:
        return None
    grid = build_table_grid(ctx.table)
    origin = grid_origin_of_cell(grid, ctx.ri, ctx.ci)
    if origin is None:
        return None
    cell = ctx.table.rows[ctx.ri].cells[ctx.ci]
    return _UnmergeTarget(
        table=ctx.table, row=origin.row, col=origin.col, cell=cell
    )


def unmerge_cell_cmd() -> Command:
    """
    Split a merged cell back into a 1x1 grid of cells (content stays in the
    top-left; the freed slots become empty cells). Works for column spans, row
    spans, or both.
    """

    def command(state: EditorState) -> Transaction | None:
        target = unmerge_target(state)
        if target is None:
            return None
        table = target.table
        row = target.row
        col = target.col
        cell = target.cell
        col_span = cell.col_span if cell.col_span is not None else 1
        row_span = cell.row_span if cell.row_span is not None else 1
        if col_span <= 1 and row_span <= 1:
            return None
        grid = build_table_grid(table)
        kwargs: dict[str, Any] = {"id": cell.id, "blocks": cell.blocks}
        if cell.shading is not None:
            kwargs["shading"] = cell.shading
        if cell.borders is not None:
            kwargs["borders"] = cell.borders
        if cell.margin is not None:
            kwargs["margin"] = cell.margin
        if cell.cell_change_xml is not None:
            kwargs["cell_change_xml"] = cell.cell_change_xml
        if cell.cell_mark_xml is not None:
            kwargs["cell_mark_xml"] = cell.cell_mark_xml
        if cell.cnf_style is not None:
            kwargs["cnf_style"] = cell.cnf_style
        top_left = TableCell(**kwargs)

        def make_empty() -> TableCell:
            kwargs: dict[str, Any] = {
                "id": fresh_block_id(),
                "blocks": (empty_cell_para(first_cell_para(cell)),),
            }
            if cell.margin is not None:
                kwargs["margin"] = cell.margin
            return TableCell(**kwargs)

        rows = unmerge_rows(grid, row, col, top_left, make_empty)
        caret_para = first_cell_para(cell)
        return tr(
            [structure_op(table, rows)],
            caret(caret_para.id, 0) if caret_para is not None else None,
            "command",
        )

    return command


def split_cells_cmd(cols: int = 2, rows: int = 1) -> Command:
    """OOXML's "Split Cells": divide the picked cell - or EVERY cell of an active cell selection -
    into ``cols`` x ``rows`` pieces (OOXML's dialog numbers; no dialog yet, so the menu
    dispatches the fast 2-column default).

    Unlike merge, a split MAY change the grid: a 1x1 cell cut into two columns grows the table
    by a column INSIDE the selection, cells outside the pick stretch across the new band
    (OOXML's semantics - no row goes ragged), and the region's column width is shared equally
    by its new columns (``col_fractions`` still sums to 1). Content, ids, and styling stay in
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        table, range_rect = found
        grid = build_table_grid(table)
        rect = normalize_rect(grid, range_rect)
        slot_row = grid.slots[rect.r0] if 0 <= rect.r0 < len(grid.slots) else None
        slot = slot_row[rect.c0] if slot_row is not None and 0 <= rect.c0 < len(slot_row) else None
        if slot is None:
            return None
        proto = slot.cell

        def make_empty(src: TableCell) -> TableCell:
            kwargs: dict[str, Any] = {
                "id": fresh_block_id(),
                "blocks": (empty_cell_para(first_cell_para(src)),),
            }
            if src.margin is not None:
                kwargs["margin"] = src.margin
            return TableCell(**kwargs)

        plan = split_rows(grid, rect, cols, rows, make_empty)
        if plan is None:
            return None
        fractions = table.col_fractions
        if plan.col_insert > 0 and fractions is not None and len(fractions) == grid.cols:
            # The region's width, shared equally by its new columns: the old
            # column stays, the split carves its share out of it (OOXML).
            region_cols = rect.c1 - rect.c0 + 1 + plan.col_insert
            part = sum(fractions[rect.c0 : rect.c1 + 1]) / region_cols
            op: Op = SetTableStructureOp(
                table_id=table.id,
                rows=plan.rows,
                col_fractions=(
                    tuple(fractions[: rect.c0])
                    + (part,) * region_cols
                    + tuple(fractions[rect.c1 + 1 :])
                ),
            )
        else:
            # No growth (pure span carving) or no usable fractions: keep the
            # table's fractions exactly as structure_op would.
            op = structure_op(table, plan.rows)
        caret_para = first_cell_para(proto)
        return tr(
            [op],
            caret(caret_para.id, 0) if caret_para is not None else None,
            "command",
        )

    return command


# One 14px Georgia line at 1.35 leading: the engine's height for a row that
# lets its content decide, used as the stand-in when Distribute Rows meets a
# row with no explicit w:trHeight.
AUTO_ROW_HEIGHT_PX = 19.0


def distribute_rows_cmd() -> Command:
    """
    OOXML's "Distribute Rows Evenly": every row of the picked band takes ONE
    shared height - the band's combined height divided by its row count
    (OOXML keeps the total height and evens it out), rows without an explicit
    ``w:trHeight`` counted at ``AUTO_ROW_HEIGHT_PX``. One ``SetRowHeightOp`` per
    row, ONE transaction -> one Ctrl+Z step; all rows get the "atLeast" rule
    so a taller row still grows instead of clipping (distribute evens, it
    never amputates). None with no table under the pick or a band of fewer
    than two rows (nothing to even out).
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        table, range_rect = found
        grid = build_table_grid(table)
        rect = normalize_rect(grid, range_rect)
        if rect.r1 - rect.r0 < 1:
            return None
        heights: list[float] = []
        for r in range(rect.r0, rect.r1 + 1):
            props = table.rows[r].props
            h = props.height if props is not None else None
            heights.append(h.value if h is not None else AUTO_ROW_HEIGHT_PX)
        shared = sum(heights) / (rect.r1 - rect.r0 + 1)
        ops: list[Op] = [
            SetRowHeightOp(
                table_id=table.id,
                row_index=r,
                height=RowHeight(value=shared, rule="atLeast"),
            )
            for r in range(rect.r0, rect.r1 + 1)
        ]
        return tr(ops, state.selection, "command")

    return command


def distribute_columns_cmd() -> Command:
    """
    OOXML's "Distribute Columns Evenly": every column of the picked band
    takes an EQUAL share of the band's current width - the selection's
    combined width divided by its column count, the column-count mirror of
    Distribute Rows - written as ONE ``SetTableColFractionsOp`` whose fractions
    still sum to 1, so the table's physical width survives and one Ctrl+Z
    reverts everything. Widths are read through ``effective_fractions``: a
    grid sized by per-cell preferred widths (imported tables) rebases onto
    the shared fractions cleanly too. None with no table under the pick or a
    band of fewer than two columns.
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        table, range_rect = found
        grid = build_table_grid(table)
        rect = normalize_rect(grid, range_rect)
        n_c = rect.c1 - rect.c0 + 1
        if n_c < 2:
            return None
        cur = effective_fractions(table)
        if len(cur) != grid.cols:
            return None
        part = sum(cur[rect.c0 : rect.c1 + 1]) / n_c
        fractions = cur[: rect.c0] + (part,) * n_c + cur[rect.c1 + 1 :]
        return tr(
            [SetTableColFractionsOp(block_id=table.id, fractions=fractions)],
            state.selection,
            "command",
        )

    return command


def clear_cell_contents_cmd() -> Command:
    """Clear text contents of every cell in the active rectangular cell selection."""

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        table, range_rect = found
        grid = build_table_grid(table)
        rect = normalize_rect(grid, range_rect)
        ops: list[Op] = []
        seen: set[str] = set()
        for ri in range(rect.r0, rect.r1 + 1):
            for ci in range(rect.c0, rect.c1 + 1):
                slot = grid.slots[ri][ci]
                if slot is None or slot.origin_row != ri or slot.origin_col != ci:
                    continue
                for blk in slot.cell.blocks:
                    if isinstance(blk, Paragraph) and blk.id not in seen:
                        seen.add(blk.id)
                        n = u16_len(text_of_runs(blk.runs))
                        if n > 0:
                            ops.append(DeleteRangeOp(block_id=blk.id, start=0, end=n))
        if not ops:
            return None
        return tr(ops, state.selection, "command")

    return command


def delete_cells_cmd(
    mode: Literal["shift_left", "shift_up", "delete_rows", "delete_columns"] = "shift_left",
) -> Command:
    """OOXML's "Delete Cells" dialog - its four radio buttons as a command; the dialog itself is
    deliberately deferred (the menu row and the context toolbar dispatch the default "Shift
    cells left").

    ``shift_left`` / ``shift_up`` rebuild the grid through ``delete_cells`` (survivors pull
    into the gap, the vacated slots become blanks - one ``SetTableStructureOp``, row props
    zipped back on by index). ``delete_rows`` / ``delete_columns`` are whole-band removals
    riding the existing RemoveTableRow / RemoveTableColumn pair span-aware, one op per band
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        table, range_rect = found
        grid = build_table_grid(table)
        rect = normalize_rect(grid, range_rect)
        n_r = rect.r1 - rect.r0 + 1
        n_c = rect.c1 - rect.c0 + 1
        if mode == "delete_rows":
            if n_r >= len(table.rows):
                return delete_table_cmd()(state)
            return tr(
                [
                    RemoveTableRowOp(table_id=table.id, row_index=rect.r0)
                    for _ in range(n_r)
                ],
                state.selection,
                "command",
            )
        if mode == "delete_columns":
            if n_c >= grid.cols:
                return delete_table_cmd()(state)
            return tr(
                [
                    RemoveTableColumnOp(table_id=table.id, col_index=rect.c0)
                    for _ in range(n_c)
                ],
                state.selection,
                "command",
            )
        if mode == "shift_left" or mode == "shift_up":
            slot_row = grid.slots[rect.r0] if 0 <= rect.r0 < len(grid.slots) else None
            proto_slot = slot_row[rect.c0] if slot_row is not None else None
            proto = proto_slot.cell if proto_slot is not None else None

            def make_empty(src: TableCell) -> TableCell:
                kwargs: dict[str, Any] = {
                    "id": fresh_block_id(),
                    "blocks": (empty_cell_para(first_cell_para(src)),),
                }
                if src.margin is not None:
                    kwargs["margin"] = src.margin
                return TableCell(**kwargs)

            rows = delete_cells(grid, rect, mode, make_empty)
            if rows is None:
                return None
            # The rebuild emits cells-only rows (the split/merge family's
            # rule); a shift keeps every row, so props zip back on by index.
            rows = tuple(
                replace(row, props=src.props)
                for row, src in zip(rows, table.rows, strict=True)
            )
            caret_para = first_cell_para(proto) if proto is not None else None
            return tr(
                [structure_op(table, rows)],
                caret(caret_para.id, 0) if caret_para is not None else state.selection,
                "command",
            )
        return None

    return command


def _sort_number(text: str) -> float | None:
    """
    Locale-tolerant number for sorting: trims,
    drops grouping spaces/NBSP, and accepts either a comma or a point as the
    decimal separator - whichever appears LAST is the decimal point, so both
    ``1,234.5`` and ``1.234,5`` parse. Non-numbers and non-finite values return
    None so the text key decides instead.
    """
    t = text.replace("\u00a0", "").replace(" ", "").strip()
    if not t:
        return None
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):
            t = t.replace(".", "").replace(",", ".")
        else:
            t = t.replace(",", "")
    else:
        t = t.replace(",", ".")
    try:
        value = float(t)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _cell_text(cell: TableCell | None) -> str:
    """
    OOXML-facing text of a cell: every paragraph's runs joined by a newline (the
    same separator ``cell_text`` uses). A missing cell - a grid gap
    under a merge, say - is empty text, not an error.
    """
    if cell is None:
        return ""
    parts = [
        "".join(run.text for run in b.runs) for b in cell.blocks if isinstance(b, Paragraph)
    ]
    return "\n".join(parts)


def sort_table_cmd(
    column: int = 0, descending: bool = False, header: bool | None = None
) -> Command:
    """Sort the table body rows below the header by one column.

    Numeric cells sort numerically before text cells; text compares
    case-insensitively and equal keys preserve their original row order. The
    first row is kept in place when ``header`` is true, or when ``header`` is
    ``None`` and that row carries the table header flag (``w:tblHeader``).

    The command is a no-op when the caret is outside a table, fewer than two
    body rows exist, ``column`` is negative or absent from any body row, or any
    body cell is merged, since reordering a non-rectangular grid would corrupt
    the table.
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state)
        if found is None:
            return None
        table, _grid_rect = found
        rows = list(table.rows)
        if not rows:
            return None
        if header is None:
            first_props = rows[0].props
            keep_header = bool(first_props and first_props.repeat_header)
        else:
            keep_header = bool(header)
        header_count = min(1 if keep_header else 0, len(rows))
        body = rows[header_count:]
        if len(body) < 2 or column < 0:
            return None
        for row in body:
            for cell in row.cells:
                if (cell.col_span or 1) > 1 or (cell.row_span or 1) > 1:
                    return None
            if column >= len(row.cells):
                return None

        def row_key(row: TableRow) -> tuple[bool, float, str]:
            text = _cell_text(row.cells[column])
            number = _sort_number(text)
            if number is not None:
                return (False, number, "")
            return (True, 0.0, text.casefold())

        ordered = sorted(body, key=row_key, reverse=descending)
        new_rows = tuple(rows[:header_count]) + tuple(ordered)
        return tr([structure_op(table, new_rows)], None, "command")

    return command


def formula_table_cmd(formula: str) -> Command:
    """Insert a table formula field at the caret using current cell values.

    The formula instruction is canonicalized, evaluated immediately against
    the cell containing the caret, and stored with its formatted result. An
    evaluation error inserts nothing. Outside a table the command is a no-op.
    """

    def command(state: EditorState) -> Transaction | None:
        base = with_selection_deleted(state)
        if base is None:
            return None
        anchor = formula_anchor(state.doc, base.at)
        if anchor is None:
            return None
        try:
            instruction = auto_formula_instr(
                anchor.table, anchor.row, anchor.grid_col, formula
            )
            result_text = evaluate_formula_field(
                anchor.table, anchor.row, anchor.col, instruction
            )
        except FormulaError:
            return None
        base_style = field_base_style(state.doc, base.at.block_id, base.at.offset)
        if base_style is None:
            return None
        field_id = fresh_block_id()
        spec = FieldSpecFormula(formula=instruction, result=result_text)
        definition = FieldDef(
            kind="builtin",
            id=field_id,
            instruction=build_instruction(spec),
            name=field_name(spec),
            spec=spec,
        )
        runs = (
            Run(text=result_text, style=replace(base_style, field_id=field_id)),
        )
        base.ops.append(SetFieldOp(id=field_id, def_=definition))
        base.ops.append(InsertRunsOp(at=base.at, runs=runs))
        caret_offset = base.at.offset + runs_text_len(runs)
        return tr(
            base.ops,
            caret(base.at.block_id, caret_offset),
            "command",
        )

    return command


def structure_op(table: TableBlock, rows: Sequence[TableRow]) -> Op:
    """
    A ``SetTableStructureOp`` preserving the table's column fractions (cell merges
    and border edits never change the grid-column count). Split Cells grows the
    grid instead and builds its own op with fresh ``col_fractions``.
    """
    if table.col_fractions:
        return SetTableStructureOp(
            table_id=table.id, rows=tuple(rows), col_fractions=table.col_fractions
        )
    return SetTableStructureOp(table_id=table.id, rows=tuple(rows))




@dataclass(frozen=True, slots=True)
class BorderEdgeFlags:
    """
    Which roles of a cell-rectangle to target. Outer roles (top/right/bottom/
    left) are the selection's perimeter; ``inside_h``/``inside_v`` are the shared
    edges between selected cells. The modal's presets map onto these: All = every
    flag, Outside = the four sides, Inside = inside_h+inside_v, plus individual
    toggles.
    """

    top: bool | None = None
    right: bool | None = None
    bottom: bool | None = None
    left: bool | None = None
    inside_h: bool | None = None
    inside_v: bool | None = None


def set_cells_borders_cmd(
    spec: CellBorder | None,
    edges: BorderEdgeFlags,
    range: CellSelection | None = None,
) -> Command:
    """
    Apply (spec) or clear (spec=None) borders on the targeted edges of every
    cell in the range. Each cell's physical edge is an OUTER edge when it lies
    on the selection perimeter and an INTERIOR edge otherwise, so the same flag
    set drives any cell shape (incl. merged cells spanning several grid tracks).
    Touched cells keep a present borders object (never reverting to the default
    grid).
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state, range)
        if found is None:
            return None
        found_table, found_rect = found
        grid = build_table_grid(found_table)
        rect = normalize_rect(grid, found_rect)
        changed = False

        def apply_edge(borders: dict[str, Any], key: str, on: bool | None) -> None:
            if not on:
                return
            if spec is not None:
                borders[key] = replace(spec)  # ``{...spec }``
            else:
                borders.pop(key, None)  # ``delete borders[key]``

        def map_cell(cell: TableCell, s: GridSlot) -> TableCell:
            nonlocal changed
            top = s.origin_row
            bottom = s.origin_row + s.row_span - 1
            left = s.origin_col
            right = s.origin_col + s.col_span - 1
            # Outside the rectangle
            if top < rect.r0 or bottom > rect.r1 or left < rect.c0 or right > rect.c1:
                return cell
            target_top = edges.top if top == rect.r0 else edges.inside_h
            target_bottom = edges.bottom if bottom == rect.r1 else edges.inside_h
            target_left = edges.left if left == rect.c0 else edges.inside_v
            target_right = edges.right if right == rect.c1 else edges.inside_v
            if not (
                target_top or target_bottom or target_left or target_right
            ):
                return cell
            borders: dict[str, Any] = (
                {}
                if cell.borders is None
                else {
                    f.name: getattr(cell.borders, f.name)
                    for f in fields(cell.borders)
                }
            )
            apply_edge(borders, "top", target_top)
            apply_edge(borders, "bottom", target_bottom)
            apply_edge(borders, "left", target_left)
            apply_edge(borders, "right", target_right)
            changed = True
            return replace(cell, borders=CellBorders(**borders))

        rows = rebuild_rows(grid, map_cell)
        if not changed:
            return None
        return tr([structure_op(found_table, rows)], state.selection, "command")

    return command


def set_cells_shading_cmd(
    fill: str | None, range: CellSelection | None = None
) -> Command:
    """
    Set (fill) or clear (fill=None) the background shading of every cell in the
    range.
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_range_from_state(state, range)
        if found is None:
            return None
        found_table, found_rect = found
        grid = build_table_grid(found_table)
        rect = normalize_rect(grid, found_rect)
        changed = False

        def map_cell(cell: TableCell, s: GridSlot) -> TableCell:
            nonlocal changed
            if (
                s.origin_row < rect.r0
                or s.origin_row > rect.r1
                or s.origin_col < rect.c0
                or s.origin_col > rect.c1
            ):
                return cell
            changed = True
            if fill is None:
                if cell.shading is None:
                    return cell
                # rest-destructuring drops the key entirely (≡ Python None).
                return replace(cell, shading=None)
            return replace(cell, shading=fill)

        rows = rebuild_rows(grid, map_cell)
        if not changed:
            return None
        return tr([structure_op(found_table, rows)], state.selection, "command")

    return command


def delete_table_cmd() -> Command:

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        return tr(
            [RemoveBlockOp(block_id=ctx.table.id)],
            caret_after_table(state, ctx.bi),
            "command",
        )

    return command


def split_table_at_row() -> Command:
    """Split the active table into two tables at the current row with a paragraph between."""

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None or ctx.ri <= 0 or ctx.ri >= len(ctx.table.rows):
            return None
        top_table = replace(
            ctx.table,
            rows=ctx.table.rows[: ctx.ri],
            revision=ctx.table.revision + 1,
        )
        bot_table = replace(
            ctx.table,
            id=fresh_block_id(),
            rows=ctx.table.rows[ctx.ri :],
            revision=0,
        )
        sep_para = Paragraph(
            id=fresh_block_id(),
            revision=0,
            runs=(),
            style=DEFAULT_PARA_STYLE,
        )
        return tr(
            [
                RemoveBlockOp(block_id=ctx.table.id),
                InsertBlockOp(index=ctx.bi, block=top_table, where="body"),
                InsertBlockOp(index=ctx.bi + 1, block=sep_para, where="body"),
                InsertBlockOp(index=ctx.bi + 2, block=bot_table, where="body"),
            ],
            caret(sep_para.id, 0),
            "command",
        )

    return command




def all_tables(blocks: Sequence[Block]) -> tuple[TableBlock, ...]:
    out: list[TableBlock] = []

    def walk(bs: Sequence[Block]) -> None:
        for b in bs:
            if isinstance(b, TableBlock):
                out.append(b)
                for row in b.rows:
                    for cell in row.cells:
                        walk(cell.blocks)

    walk(blocks)
    return tuple(out)


def apply_table_style(style_id: str) -> Command:
    """
    Apply a table style to the table at the caret: set the reference + default
    ``w:tblLook`` and bake the effective cell formatting.
    """

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        styles = state.doc.table_styles if state.doc.table_styles else {}
        style = styles.get(style_id)
        if style is None:
            return None
        overrides = ctx.table.cond_overrides
        if overrides is None:
            overrides = DEFAULT_TBL_LOOK
        rows = bake_table_style_rows(ctx.table, style, styles, overrides)
        ops: list[Op] = [
            SetTableStyleRefOp(
                table_id=ctx.table.id, style_id=style_id, cond_overrides=overrides
            ),
            structure_op(ctx.table, rows),
        ]
        return tr(ops, state.selection, "command")

    return command


def table_style_chain_includes(
    styles: Mapping[str, TableStyle], id: str, target_id: str
) -> bool:
    """
    Whether table style ``id``'s based_on ancestry includes ``target_id``
    (cycle-guarded, like ``resolve_table_style``).
    """
    seen: set[str] = set()
    cur = styles.get(id)
    while cur is not None and cur.id not in seen:
        if cur.id == target_id:
            return True
        seen.add(cur.id)
        cur = styles.get(cur.based_on) if cur.based_on else None
    return False


def upsert_table_style(style: TableStyle) -> Command:
    """
    Create or replace a table style, then re-bake every table whose resolved
    style chain includes it - including tables referencing a style DERIVED from
    it via ``based_on``, whose baked cells would otherwise stay stale until
    reapplied. One undoable transaction (``SetTableStyleSheetOp`` + per-table
    structure ops).
    """

    def command(state: EditorState) -> Transaction | None:
        styles = {**(state.doc.table_styles if state.doc.table_styles else {}), style.id: style}
        ops: list[Op] = [SetTableStyleSheetOp(table_styles=styles)]
        for table in all_tables(state.doc.blocks):
            if not table.style_id:
                continue
            table_style = styles.get(table.style_id)
            if (
                table_style is None
                or not table_style_chain_includes(styles, table.style_id, style.id)
            ):
                continue
            overrides = table.cond_overrides
            if overrides is None:
                overrides = DEFAULT_TBL_LOOK
            # Bake with the table's OWN style (so its based_on chain resolves correctly),
            # not the edited style - they differ for based_on-derived references.
            ops.append(
                structure_op(
                    table, bake_table_style_rows(table, table_style, styles, overrides)
                )
            )
        return tr(ops, state.selection, "command")

    return command


def delete_table_style(style_id: str) -> Command:
    """
    Delete a table style; referencing tables keep their baked cells as direct
    formatting but drop the reference.
    """

    def command(state: EditorState) -> Transaction | None:
        styles = dict(state.doc.table_styles) if state.doc.table_styles else {}
        if style_id not in styles:
            return None
        del styles[style_id]
        ops: list[Op] = [SetTableStyleSheetOp(table_styles=styles)]
        for table in all_tables(state.doc.blocks):
            if table.style_id == style_id:
                ops.append(
                    SetTableStyleRefOp(
                        table_id=table.id, style_id=None, cond_overrides=None
                    )
                )
        return tr(ops, state.selection, "command")

    return command




def set_custom_block_data(
    block_id: str, data: Any, origin: TransactionOrigin = "command"
) -> Command:
    """
    Replace a registered custom block's ``data`` (undoable). Bumps the block's
    revision so only it re-lays-out/repaints. Powers async data (fetch → update).
    """

    def command(state: EditorState) -> Transaction | None:
        if locate_block(state.doc, block_id, "custom") is None:
            return None
        return tr(
            [SetCustomBlockDataOp(block_id=block_id, data=data)], state.selection, origin
        )

    return command


def set_image_props(
    block_id: str, patch: ImagePropsPatch, origin: TransactionOrigin = "command"
) -> Command:
    """
    Cell-aware: images inside table cells (common in content-control report
    templates) must resize/align too. The reducer's op already handles cells -
    a top-level-only ``doc.blocks`` guard here was what made them inert.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None:
            return None
        if isinstance(loc, NoteImageLocation) and (
            (not is_missing(patch.anchor) and patch.anchor is not None)
            or (not is_missing(patch.wrap) and patch.wrap == "square")
        ):
            return None
        return tr([SetImagePropsOp(block_id=block_id, patch=patch)], state.selection, origin)

    return command


def set_shape_props(
    block_id: str, patch: ShapePropsPatch, origin: TransactionOrigin = "command"
) -> Command:
    """
    Set a drawing shape's props (size / align / fill / stroke). Cell-aware, like
    ``set_image_props``: shapes in table cells resize + align through the
    reducer op.
    """

    def command(state: EditorState) -> Transaction | None:
        if locate_shape(state.doc, block_id) is None:
            return None
        return tr([SetShapePropsOp(block_id=block_id, patch=patch)], state.selection, origin)

    return command


def set_image_crop_cmd(
    block_id: str, crop: ImageCrop | None, origin: TransactionOrigin = "command"
) -> Command:
    """Set (or clear, with ``None``) the SELECTED image's crop insets (a:srcRect
    0..1 fractions). The interactive crop tool previews the new window purely in
    protocol as drag-to-resize. Reuses ``SetImagePropsOp`` (its inverse
    restores the prior crop), so no new op is needed."""

    def command(state: EditorState) -> Transaction | None:
        if locate_image(state.doc, block_id) is None:
            return None
        return tr(
            [SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(crop=crop))],
            state.selection,
            origin,
        )

    return command


def anchor_for(obj: ImageBlock | ShapeBlock, behind: bool) -> ImageAnchor:
    """
    Anchor for an image OR shape being lifted out of the flow into the
    behind/front layer: keep its existing anchor (just flip the layer) or seed
    one at the margin. Shapes reuse ImageBlock's anchor shape verbatim.
    """
    if obj.anchor is not None:
        return replace(obj.anchor, behind=behind)
    return ImageAnchor(
        behind=behind,
        offset_x_px=0,
        offset_y_px=0,
        rel_from_h="margin",
        rel_from_v="paragraph",
    )


def _seed_floating_anchor(state: EditorState, obj: ImageBlock | ShapeBlock) -> ImageAnchor:
    """
    Anchor for a freshly inserted image or shape: the in-front-of-text layer,
    seated at the caret's paragraph and centred in the text column, so the
    object can be grabbed and dragged from its first moment on the page.
    """
    sec = state.doc.section
    slack = sec.page_width_px - sec.margin_px.left - sec.margin_px.right - obj.width_px
    return replace(anchor_for(obj, behind=False), offset_x_px=max(0.0, slack / 2.0))


def anchor_z_range(doc: Document) -> tuple[int, int]:
    """
    z extremes (``(min, max)``) across every anchored image AND shape in the
    document (body + cells) - images and shapes share one stacking space, so
    "bring to front" lifts a shape above images too.
    """
    z_min = 0
    z_max = 0

    def walk(bs: Sequence[Block]) -> None:
        nonlocal z_min, z_max
        for b in bs:
            if (b.kind == "image" or b.kind == "shape") and b.anchor is not None:
                z = b.anchor.z if b.anchor.z is not None else 0
                if z < z_min:
                    z_min = z
                if z > z_max:
                    z_max = z
            elif b.kind == "table":
                for row in b.rows:
                    for cell in row.cells:
                        walk(cell.blocks)

    walk(doc.blocks)
    return z_min, z_max


def set_image_layer(block_id: str, behind: bool) -> Command:
    """
    Toggle an image between the behind-text and in-front-of-text layers (lifting
    an in-line image into an anchored one). Clears ``wrap`` - the two are
    exclusive.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None or isinstance(loc, NoteImageLocation):
            return None
        anchor = anchor_for(loc.image, behind)
        return tr(
            [SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(anchor=anchor, wrap=None))],
            state.selection,
            "command",
        )

    return command


def bring_image_to_front(block_id: str) -> Command:
    """
    Raise an image above every other object AND the text (in-front layer, top z).
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None or isinstance(loc, NoteImageLocation):
            return None
        _zmin, z_max = anchor_z_range(state.doc)
        anchor = replace(anchor_for(loc.image, False), z=z_max + 1)
        return tr(
            [SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(anchor=anchor, wrap=None))],
            state.selection,
            "command",
        )

    return command


def send_image_to_back(block_id: str) -> Command:
    """
    Drop an image below every other object AND the text (behind layer, bottom z).
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None or isinstance(loc, NoteImageLocation):
            return None
        z_min, _zmax = anchor_z_range(state.doc)
        anchor = replace(anchor_for(loc.image, True), z=z_min - 1)
        return tr(
            [SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(anchor=anchor, wrap=None))],
            state.selection,
            "command",
        )

    return command


def move_anchored_image(
    block_id: str,
    offset_x_px: float,
    offset_y_px: float,
    origin: TransactionOrigin = "command",
    rel_from: tuple[RelFromH, RelFromV] | None = None,
) -> Command:
    """
    Reposition an anchored image to absolute anchor offsets (drag-move). Pass
    origin "transient" for the live drag preview and "command" for the
    committed drop - the same revert-then-commit dance as resize keeps a drag =
    one undo step.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        # Only anchored (out-of-flow) images move.
        if loc is None or loc.image.anchor is None:
            return None
        anchor = loc.image.anchor
        if rel_from is not None:
            anchor = replace(anchor, rel_from_h=rel_from[0], rel_from_v=rel_from[1])
        anchor = replace(
            anchor,
            offset_x_px=offset_x_px,
            offset_y_px=offset_y_px,
            align=None,
            valign=None,
        )
        return tr(
            [SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(anchor=anchor))],
            state.selection,
            origin,
        )

    return command


#: The anchor's ``relative_from`` vocabulary, verbatim from ``ImageAnchor``
#: (model/document.py) - a cross-page drop of a flow-framed object lifts it to
#: a page frame, so the host names the axis it is rewriting and mypy can check
#: it against the model instead of a bare ``str``.
RelFromH = Literal["page", "margin", "column", "leftMargin", "rightMargin", "character"]
RelFromV = Literal["page", "margin", "paragraph", "line", "topMargin", "bottomMargin"]


def move_anchored_object_to_index(
    block_id: str,
    to_index: int,
    offset_x_px: float,
    offset_y_px: float,
    origin: TransactionOrigin = "command",
    rel_from: tuple[RelFromH, RelFromV] | None = None,
) -> Command:
    """Reposition an anchored object AND, when the drop lands on another page, re-sequence it so
    it lays out there.

    The PAGE an anchored object lives on is decided solely by where its block sits in document
    order - the engine appends it to whatever page is current when the block is reached, and
    its ``offset_y_px`` is measured from THAT page's top. A bigger offset therefore cannot
    move it down a page; it only runs the object off the bottom of its own page (measured:
    ``offset_y_px`` 2200 on a 1056px page still lands on the same page at y 2200, 1144px past
    """

    def command(state: EditorState) -> Transaction | None:
        doc = state.doc
        from_index = next((i for i, b in enumerate(doc.blocks) if b.id == block_id), -1)
        if from_index == -1:
            return None
        block = doc.blocks[from_index]
        img_loc = locate_image(doc, block_id)
        shp_loc = locate_shape(doc, block_id)
        if (img_loc is None or img_loc.image.anchor is None) and (
            shp_loc is None or shp_loc.block.anchor is None
        ):
            return None  # only anchored objects move
        dest = max(0, min(to_index, len(doc.blocks) - 1))
        ops: list[Op] = []
        if dest != from_index:
            ops += [RemoveBlockOp(block_id=block_id), InsertBlockOp(index=dest, block=block)]
        if img_loc is not None and img_loc.image.anchor is not None:
            anchor = img_loc.image.anchor
            if rel_from is not None:
                anchor = replace(anchor, rel_from_h=rel_from[0], rel_from_v=rel_from[1])
            anchor = replace(
                anchor,
                offset_x_px=offset_x_px,
                offset_y_px=offset_y_px,
                align=None,
                valign=None,
            )
            ops.append(SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(anchor=anchor)))
        elif shp_loc is not None and shp_loc.block.anchor is not None:
            anchor = shp_loc.block.anchor
            if rel_from is not None:
                anchor = replace(anchor, rel_from_h=rel_from[0], rel_from_v=rel_from[1])
            anchor = replace(
                anchor,
                offset_x_px=offset_x_px,
                offset_y_px=offset_y_px,
                align=None,
                valign=None,
            )
            ops.append(SetShapePropsOp(block_id=block_id, patch=ShapePropsPatch(anchor=anchor)))
        if not ops:
            return None
        return tr(ops, state.selection, origin)

    return command


def move_table_block_cmd(
    block_id: str, to_index: int, origin: TransactionOrigin = "command"
) -> Command:
    """Reorder a top-level table block - the commit behind the corner move handle.

    OOXML repositions a table by dropping it between two blocks; this document has no flow
    position to rewrite, so the drop is a block reorder: Remove + Insert of the SAME block as
    ONE transaction, which is what makes the move revertible by a single Ctrl+Z
    (``move_anchored_object_to_index`` builds the identical pair). ``to_index`` counts the
    OTHER blocks - the removal runs first - matching ``DocumentEditor.move_block``.
    """

    def command(state: EditorState) -> Transaction | None:
        doc = state.doc
        from_index = next((i for i, b in enumerate(doc.blocks) if b.id == block_id), -1)
        if from_index == -1:
            return None
        block = doc.blocks[from_index]
        if not isinstance(block, TableBlock):
            return None  # only tables move through this handle
        dest = max(0, min(to_index, len(doc.blocks) - 1))
        if dest == from_index:
            return None  # dropped back into its own slot: nothing to undo
        return tr(
            [RemoveBlockOp(block_id=block_id), InsertBlockOp(index=dest, block=block)],
            state.selection,
            origin,
        )

    return command


def set_shape_layer(block_id: str, behind: bool) -> Command:
    """
    Toggle a shape between the behind-text and in-front-of-text layers (lifting
    an in-flow shape into an anchored one). Clears ``wrap`` - the two are
    exclusive. Mirrors ``set_image_layer``.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        if loc is None:
            return None
        anchor = anchor_for(loc.block, behind)
        return tr(
            [
                SetShapePropsOp(
                    block_id=block_id,
                    patch=ShapePropsPatch(anchor=anchor, wrap=None),
                )
            ],
            state.selection,
            "command",
        )

    return command


def bring_shape_to_front(block_id: str) -> Command:
    """
    Raise a shape above every other object AND the text (in-front layer, top z).
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        if loc is None:
            return None
        _zmin, z_max = anchor_z_range(state.doc)
        anchor = replace(anchor_for(loc.block, False), z=z_max + 1)
        return tr(
            [
                SetShapePropsOp(
                    block_id=block_id,
                    patch=ShapePropsPatch(anchor=anchor, wrap=None),
                )
            ],
            state.selection,
            "command",
        )

    return command


def send_shape_to_back(block_id: str) -> Command:
    """
    Drop a shape below every other object AND the text (behind layer, bottom z).
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        if loc is None:
            return None
        z_min, _zmax = anchor_z_range(state.doc)
        anchor = replace(anchor_for(loc.block, True), z=z_min - 1)
        return tr(
            [
                SetShapePropsOp(
                    block_id=block_id,
                    patch=ShapePropsPatch(anchor=anchor, wrap=None),
                )
            ],
            state.selection,
            "command",
        )

    return command


def anchor_image_at(block_id: str, x_px: float, y_px: float) -> Command:
    """
    Lift an in-flow image onto the in-front-of-text layer at the exact on-page
    position it already has (page-absolute anchor offsets), so a drag can grab
    an inline image without it jumping.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None or isinstance(loc, NoteImageLocation) or loc.image.anchor is not None:
            return None
        anchor = ImageAnchor(
            behind=False,
            offset_x_px=x_px,
            offset_y_px=y_px,
            rel_from_h="page",
            rel_from_v="page",
        )
        return tr(
            [
                SetImagePropsOp(
                    block_id=block_id,
                    patch=ImagePropsPatch(anchor=anchor, wrap=None),
                )
            ],
            state.selection,
            "command",
        )

    return command


def anchor_shape_at(block_id: str, x_px: float, y_px: float) -> Command:
    """
    Lift an in-flow shape onto the in-front-of-text layer at the exact on-page
    position it already has (page-absolute anchor offsets), so a drag can grab
    an inline shape without it jumping.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        if loc is None or loc.block.anchor is not None:
            return None
        anchor = ImageAnchor(
            behind=False,
            offset_x_px=x_px,
            offset_y_px=y_px,
            rel_from_h="page",
            rel_from_v="page",
        )
        return tr(
            [
                SetShapePropsOp(
                    block_id=block_id,
                    patch=ShapePropsPatch(anchor=anchor, wrap=None),
                )
            ],
            state.selection,
            "command",
        )

    return command


OFF_PAGE_KEEP_PX: Final[float] = 24


def clamp_anchor_offset_to_page(
    origin: Mapping[str, float],
    offset: Mapping[str, float],
    size: Mapping[str, float],
    page: Mapping[str, float],
    keep: float = OFF_PAGE_KEEP_PX,
) -> dict[str, float]:
    """
    Clamp a committed anchor offset so the object keeps a grabbable sliver
    on-page (F2). ``origin`` is the anchor's reference position in page coords,
    ``size`` the object box, ``page`` the page box; returns the clamped offset
    (``{ x, y }``). Pure: the host derives ``origin`` from the object's CURRENT
    laid-out rect minus its current offset (a consistent pair), so this works
    for any relative_from frame without re-running layout. Applied on the
    committed drop only - the live preview drags freely.
    """

    def clamp(v: float, lo: float, hi: float) -> float:
        return min(max(v, lo), hi)

    placed_x = clamp(origin["x"] + offset["x"], keep - size["width"], page["width"] - keep)
    placed_y = clamp(origin["y"] + offset["y"], keep - size["height"], page["height"] - keep)
    return {"x": placed_x - origin["x"], "y": placed_y - origin["y"]}


def move_anchored_shape(
    block_id: str,
    offset_x_px: float,
    offset_y_px: float,
    origin: TransactionOrigin = "command",
    rel_from: tuple[RelFromH, RelFromV] | None = None,
) -> Command:
    """
    Reposition an anchored shape to absolute anchor offsets (drag-move). Pass
    origin "transient" for the live drag preview and "command" for the
    committed drop - the same revert-then-commit dance as resize keeps a drag =
    one undo step. The host clamps the committed offset to the page (F2,
    ``clamp_anchor_offset_to_page``) before calling this. Mirrors
    ``move_anchored_image``.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        # Only anchored (out-of-flow) shapes move.
        if loc is None or loc.block.anchor is None:
            return None
        anchor = loc.block.anchor
        if rel_from is not None:
            anchor = replace(anchor, rel_from_h=rel_from[0], rel_from_v=rel_from[1])
        anchor = replace(
            anchor,
            offset_x_px=offset_x_px,
            offset_y_px=offset_y_px,
            align=None,
            valign=None,
        )
        return tr(
            [SetShapePropsOp(block_id=block_id, patch=ShapePropsPatch(anchor=anchor))],
            state.selection,
            origin,
        )

    return command


@dataclass(frozen=True, slots=True)
class GroupMemberRect:
    """
    One member of a to-be-grouped selection: the shape's block id plus its
    CURRENT absolute page-coordinate top-left (px). In-flow shapes have no
    stored absolute position, so the host resolves these from layout
    (object_rect) and passes them in - keeping the command a pure function of
    its inputs.
    """

    block_id: str
    x_px: float
    y_px: float


def group_shapes(members: Sequence[GroupMemberRect], group_id: str) -> Command:
    """Group 2+ top-level body shapes into a single ShapeGroup container (OOXML wpg:wgp) - the F5
    authoring gesture. The members are removed and replaced by ONE anchored (floating,
    in-front) group shape whose box is their union bounding box; each member becomes a child
    positioned in the group's child coordinate space with an IDENTITY mapping (child_offset 0,
    child_extent = group extent), so the round-trip group→ungroup is exact and resizing the
    group scales every child as one object (the group reuses the shape
    select/resize/anchor/z-order machinery verbatim - it *is* a shape). The caller mints
    ``group_id`` so it can select the new group after dispatch (mirrors insert_text_box).
    """

    def command(state: EditorState) -> Transaction | None:
        if len(members) < 2:
            return None
        ids = {m.block_id for m in members}
        if len(ids) != len(members):
            return None  # no duplicates
        rects: list[tuple[float, float, float, float, int, ShapeBlock]] = []
        for m in members:
            loc = locate_shape(state.doc, m.block_id)
            if not isinstance(loc, TopBlockLocation) or loc.where != "body":
                return None
            rects.append(
                (m.x_px, m.y_px, loc.block.width_px, loc.block.height_px, loc.index, loc.block)
            )
        min_x = min(r[0] for r in rects)
        min_y = min(r[1] for r in rects)
        max_x = max(r[0] + r[2] for r in rects)
        max_y = max(r[1] + r[3] for r in rects)
        gw = max(1.0, max_x - min_x)
        gh = max(1.0, max_y - min_y)
        children: list[ShapeGroupChild] = []
        for x, y, _w, _h, _index, block in rects:
            # A child's anchor/wrap/field/sdt are inert inside a group (model docs);
            # drop them so the child is a clean member drawing.
            child = replace(
                block, revision=0, anchor=None, wrap=None, field_id=None, sdt_path=None
            )
            children.append(
                ShapeGroupChild(x_px=x - min_x, y_px=y - min_y, shape=child)
            )
        group = ShapeBlock(
            id=group_id,
            revision=0,
            geometry=ShapeGeometry(preset="rect"),
            group=ShapeGroup(
                children=tuple(children),
                child_offset_x_px=0,
                child_offset_y_px=0,
                child_extent_x_px=gw,
                child_extent_y_px=gh,
            ),
            width_px=gw,
            height_px=gh,
            align="left",
            anchor=ImageAnchor(
                behind=False,
                offset_x_px=min_x,
                offset_y_px=min_y,
                rel_from_h="page",
                rel_from_v="page",
            ),
        )
        # Insert the group at the lowest member index, then remove each member.
        # RemoveBlockOp resolves its target by id (index-independent), so the
        # insert's shift is harmless and the whole thing is one undo step.
        insert_index = min(r[4] for r in rects)
        ops: list[Op] = [InsertBlockOp(index=insert_index, block=group, where="body")]
        ops.extend(RemoveBlockOp(block_id=m.block_id) for m in members)
        return tr(ops, None, "command")

    return command


def ungroup_shape(
    block_id: str, group_page_x_px: float, group_page_y_px: float
) -> Command:
    """
    Ungroup a ShapeGroup container back into its DIRECT children as top-level
    anchored shapes - the inverse authoring gesture. Each child is
    placed at its absolute page position (the group's page origin + the child's
    mapped local rect) and sized by the group's child→box scale, so the shapes
    stay exactly where they were drawn. Only one level is flattened (a
    nested-group child becomes a top-level group shape, matching OOXML). The host
    resolves the group's current page origin from layout and passes it in.
    Returns None if ``block_id`` isn't a top-level body group shape.
    """

    def command(state: EditorState) -> Transaction | None:
        loc = locate_shape(state.doc, block_id)
        if (
            not isinstance(loc, TopBlockLocation)
            or loc.where != "body"
            or loc.block.group is None
        ):
            return None
        g = loc.block.group
        sx = loc.block.width_px / (g.child_extent_x_px or 1)
        sy = loc.block.height_px / (g.child_extent_y_px or 1)
        insert_at = loc.index
        ops: list[Op] = []
        for i, c in enumerate(g.children):
            page_x = group_page_x_px + (c.x_px - g.child_offset_x_px) * sx
            page_y = group_page_y_px + (c.y_px - g.child_offset_y_px) * sy
            child = replace(
                c.shape,
                revision=0,
                width_px=max(1, c.shape.width_px * sx),
                height_px=max(1, c.shape.height_px * sy),
                anchor=ImageAnchor(
                    behind=False,
                    offset_x_px=page_x,
                    offset_y_px=page_y,
                    rel_from_h="page",
                    rel_from_v="page",
                ),
            )
            ops.append(InsertBlockOp(index=insert_at + i, block=child, where="body"))
        ops.append(RemoveBlockOp(block_id=block_id))
        return tr(ops, None, "command")

    return command


def remove_block_object(block_id: str) -> Command:
    """
    Remove a display-equation block object - wherever it lives (body,
    header/footer band, or table cell) - and park the caret on a neighbour. For
    images use ``delete_image`` (it also handles in-cell images).
    """

    def command(state: EditorState) -> Transaction | None:
        # Object-selectable non-image blocks: display equations, drawing shapes, and
        # registered custom blocks. All remove identically (top-level RemoveBlockOp, or a
        # row rewrite in a cell) - only the location matters, not the block type.
        loc: BlockLocation[Any] | None = locate_equation(state.doc, block_id)
        if loc is None:
            loc = locate_shape(state.doc, block_id)
        if loc is None:
            loc = locate_block(state.doc, block_id, "custom")
        if loc is None:
            return None
        if isinstance(loc, CellBlockLocation):
            # In-cell equations can't go through RemoveBlockOp (it scans top-level only);
            # rewrite the row with the equation filtered out, like the image delete path.
            table = container_blocks(state.doc, loc.where)[loc.bi]
            assert isinstance(table, TableBlock)  # cast
            row = table.rows[loc.ri]
            cell = row.cells[loc.ci]
            cells = list(row.cells)
            cells[loc.ci] = replace(
                cell, blocks=tuple(b for b in cell.blocks if b.id != block_id)
            )
            caret_para = first_cell_para(cells[loc.ci])
            return tr(
                [
                    SetTableRowOp(
                        table_id=table.id,
                        row_index=loc.ri,
                        row=replace(row, cells=tuple(cells)),
                    )
                ],
                caret(caret_para.id, 0) if caret_para is not None else state.selection,
                "command",
            )
        assert isinstance(loc, TopBlockLocation)
        blocks = container_blocks(state.doc, loc.where)
        # Prefer the next block, then the previous; out-of-range reads are absent.
        neighbour: Block | None = None
        nxt = loc.index + 1
        if 0 <= nxt < len(blocks):
            neighbour = blocks[nxt]
        else:
            prev = loc.index - 1
            if 0 <= prev < len(blocks):
                neighbour = blocks[prev]
        return tr(
            [RemoveBlockOp(block_id=block_id)],
            caret(neighbour.id, 0) if neighbour is not None else state.selection,
            "command",
        )

    return command


def delete_image(block_id: str) -> Command:

    def command(state: EditorState) -> Transaction | None:
        loc = locate_image(state.doc, block_id)
        if loc is None:
            return None
        if isinstance(loc, NoteImageLocation):
            registry = state.doc.footnotes if loc.kind == "footnote" else state.doc.endnotes
            story = (registry or {})[loc.note_id]
            blocks = story[:loc.index] + story[loc.index + 1:]
            nearest = next(
                (b for b in story[loc.index + 1:] if isinstance(b, Paragraph)),
                None,
            )
            if nearest is None:
                nearest = next(
                    (b for b in reversed(story[:loc.index]) if isinstance(b, Paragraph)),
                    None,
                )
            op: Op
            if loc.kind == "footnote":
                op = SetFootnoteOp(note_id=loc.note_id, paras=blocks)
            else:
                op = SetEndnoteOp(note_id=loc.note_id, paras=blocks)
            return tr(
                [op], caret(nearest.id, 0) if nearest is not None else state.selection, "command"
            )
        if isinstance(loc, CellImageLocation):
            table = state.doc.blocks[loc.bi]
            assert isinstance(table, TableBlock)  # cast
            row = table.rows[loc.ri]
            cell = row.cells[loc.ci]
            cells = list(row.cells)
            cells[loc.ci] = replace(
                cell, blocks=tuple(b for b in cell.blocks if b.id != block_id)
            )
            caret_para = first_cell_para(cells[loc.ci])
            return tr(
                [
                    SetTableRowOp(
                        table_id=table.id,
                        row_index=loc.ri,
                        row=replace(row, cells=tuple(cells)),
                    )
                ],
                caret(caret_para.id, 0) if caret_para is not None else state.selection,
                "command",
            )
        bi = next((i for i, b in enumerate(state.doc.blocks) if b.id == block_id), -1)
        return tr(
            [RemoveBlockOp(block_id=block_id)], caret_after_table(state, bi), "command"
        )

    return command


def insert_image_in_cell(
    src: str, width_px: float, height_px: float, media_id: str | None = None
) -> Command:
    """
    Insert an image INSIDE the caret's table cell (after the caret paragraph).
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or not sel.is_collapsed:
            return None
        loc = locate_paragraph(state.doc, sel.focus.block_id)
        if not isinstance(loc, CellLocation):
            return None
        table = container_blocks(state.doc, loc.where)[loc.bi]
        assert isinstance(table, TableBlock)  # cast
        row = table.rows[loc.ri]
        cell = row.cells[loc.ci]
        img = ImageBlock(
            id=fresh_block_id(),
            revision=0,
            src=src,
            width_px=width_px,
            height_px=height_px,
            align="center",
            # Content address so the bytes survive serialize/export.
            # The id is only set when truthy.
            media_id=media_id if media_id else None,
        )
        blocks = list(cell.blocks)
        blocks.insert(loc.pi + 1, img)
        cells = list(row.cells)
        cells[loc.ci] = replace(cell, blocks=tuple(blocks))
        return tr(
            [
                SetTableRowOp(
                    table_id=table.id,
                    row_index=loc.ri,
                    row=replace(row, cells=tuple(cells)),
                )
            ],
            sel,
            "command",
        )

    return command


def set_table_col_fractions_cmd(
    table_id: str,
    fractions: Sequence[float],
    origin: TransactionOrigin = "command",
) -> Command:

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetTableColFractionsOp(block_id=table_id, fractions=tuple(fractions))],
            state.selection,
            origin,
        )

    return command


def set_row_height_cmd(
    table_id: str,
    row_index: int,
    height: RowHeight | None,
    origin: TransactionOrigin = "command",
) -> Command:
    """
    Set (or clear, with ``None``) a single row's fixed/min height (w:trHeight).
    Drives the interactive row-boundary drag - "transient" for live preview
    frames, then a final committed op - mirroring set_table_col_fractions_cmd.
    """

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetRowHeightOp(table_id=table_id, row_index=row_index, height=height)],
            state.selection,
            origin,
        )

    return command


def set_table_width_mode_cmd(
    table_id: str,
    mode: Literal["fixed", "autofitContents", "autofitWindow"] | None,
    freeze_fractions: Sequence[float] | None = None,
    origin: TransactionOrigin = "command",
) -> Command:
    """
    Set a table's column-sizing mode. When switching to "fixed" (or cancelling
    autofit via a column drag), pass ``freeze_fractions`` to pin the
    currently-rendered widths in the SAME transaction, so one undo reverts both.
    """

    def command(state: EditorState) -> Transaction | None:
        ops: list[Op] = []
        if freeze_fractions is not None:
            ops.append(
                SetTableColFractionsOp(
                    block_id=table_id, fractions=tuple(freeze_fractions)
                )
            )
        ops.append(SetWidthModeOp(block_id=table_id, mode=mode))
        return tr(ops, state.selection, origin)

    return command


def set_table_width_and_mode_cmd(
    table_id: str,
    mode: Literal["fixed", "autofitContents", "autofitWindow"] | None,
    fractions: Sequence[float],
    preferred_px: float | None,
    origin: TransactionOrigin = "command",
) -> Command:
    """Commit a table's OUTER-border (grip) resize as ONE transaction: the new column fractions,
    the preferred total width they were derived from, and - when the table was on AutoFit -
    the switch back to "fixed". OOXML applies all three as one resize (drag the right border of
    an autofit table and a single Ctrl+Z restores the AutoFit mode AND the old widths), so
    they must share one undo entry.

    ``mode=None`` leaves the current layout mode alone (a table already in "fixed" keeps it);
    ``preferred_px`` writes a px w:tblW, which the engine lays out verbatim
    """

    def command(state: EditorState) -> Transaction | None:
        ops: list[Op] = [
            SetTableColFractionsOp(block_id=table_id, fractions=tuple(fractions))
        ]
        if mode is not None:
            ops.append(SetWidthModeOp(block_id=table_id, mode=mode))
        if preferred_px is not None:
            ops.append(
                SetTablePreferredWidthOp(
                    block_id=table_id,
                    width=TablePreferredWidth(type="px", value=preferred_px),
                )
            )
        return tr(ops, state.selection, origin)

    return command


def resize_table_corner_cmd(
    table_id: str,
    fractions: Sequence[float] | None,
    preferred_px: float | None,
    mode: Literal["fixed", "autofitContents", "autofitWindow"] | None,
    row_heights: Sequence[tuple[int, RowHeight]] | None,
    origin: TransactionOrigin = "command",
) -> Command | None:
    """Commit a table's bottom-CORNER (diagonal) resize as ONE transaction.

    A corner drag is the one gesture that resizes the WHOLE table: the grid (new fractions +
    the preferred px total they were derived from, exactly what the outer-border grip writes)
    AND every row's height (scaled by the same ratio, one ``SetRowHeightOp`` each). OOXML
    applies the whole resize as a single undo step, so all of it must share one transaction.
    """

    def command(state: EditorState) -> Transaction | None:
        ops: list[Op] = []
        if fractions is not None:
            ops.append(
                SetTableColFractionsOp(block_id=table_id, fractions=tuple(fractions))
            )
        if mode is not None:
            ops.append(SetWidthModeOp(block_id=table_id, mode=mode))
        if preferred_px is not None:
            ops.append(
                SetTablePreferredWidthOp(
                    block_id=table_id,
                    width=TablePreferredWidth(type="px", value=preferred_px),
                )
            )
        for row_index, height in row_heights or ():
            ops.append(
                SetRowHeightOp(table_id=table_id, row_index=row_index, height=height)
            )
        if not ops:
            return None
        return tr(ops, state.selection, origin)

    return command


def set_table_width_mode_at_selection_cmd(
    mode: Literal["fixed", "autofitContents", "autofitWindow"] | None
) -> Command:
    """
    Set the column-sizing mode of the table containing the caret (ribbon/menu).
    """

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        return tr(
            [SetWidthModeOp(block_id=ctx.table.id, mode=mode)],
            state.selection,
            "command",
        )

    return command


def set_table_preferred_width_at_selection_cmd(
    width: TablePreferredWidth | None,
) -> Command:
    """
    Set the preferred total width of the table containing the caret. A preferred
    width only applies in fixed layout, so this also switches the table to
    "fixed" (cancelling any AutoFit) in the SAME transaction - one undo reverts
    both. Pass None to clear the preference and span the full content width
    again.
    """

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        ops: list[Op] = []
        # Width is copied only when a width mode is present and is not "fixed".
        if (
            width is not None
            and ctx.table.width_mode is not None
            and ctx.table.width_mode != "fixed"
        ):
            ops.append(SetWidthModeOp(block_id=ctx.table.id, mode="fixed"))
        ops.append(SetTablePreferredWidthOp(block_id=ctx.table.id, width=width))
        return tr(ops, state.selection, "command")

    return command


def set_table_align_at_selection_cmd(
    align: Literal["left", "center", "right"] | None,
) -> Command:
    """
    Set the horizontal alignment of the table containing the caret
    (left/center/right).
    """

    def command(state: EditorState) -> Transaction | None:
        ctx = cell_context(state)
        if ctx is None:
            return None
        return tr(
            [SetTableAlignOp(block_id=ctx.table.id, align=align)],
            state.selection,
            "command",
        )

    return command


def table_at_selection(state: EditorState) -> TableBlock | None:
    """
    The table the caret/cell-selection sits in, or None. Lets the UI reflect the
    current table's state (e.g. tick the active AutoFit mode).
    """
    ctx = cell_context(state)
    return ctx.table if ctx is not None else None




@dataclass(frozen=True, slots=True)
class CellRect:

    table: TableBlock
    rect: GridRect


@dataclass(frozen=True, slots=True)
class RowRange:

    table: TableBlock
    r0: int
    r1: int


def rebuild_rows_keep_props(
    table: TableBlock,
    grid: TableGrid,
    map_cell: Callable[[TableCell, GridSlot], TableCell],
) -> tuple[TableRow, ...]:
    """Rebuild the grid rows, keeping each source row's ``props``.

    The shared rebuild helper emits cells only, so cell-property edits would
    otherwise drop a row's height, cant-split flag or repeat-header flag.
    Grid rows map one-to-one to table rows.
    """
    out = rebuild_rows(grid, map_cell)
    rows: list[TableRow] = []
    for ri, row in enumerate(out):
        props = table.rows[ri].props if ri < len(table.rows) else None
        rows.append(replace(row, props=props) if props is not None else row)
    return tuple(rows)


def _row_props_present(props: RowProps) -> dict[str, Any]:
    return {
        f.name: getattr(props, f.name)
        for f in fields(props)
        if getattr(props, f.name) is not None
    }


def cell_rect_at_selection(
    state: EditorState, override: CellSelection | None = None
) -> CellRect | None:
    """
    The grid rectangle to act on: an explicit ``override`` / live cell-selection
    / straddling text selection (via cell_range_from_state), else the single cell at
    the caret.
    """
    found = cell_range_from_state(state, override)
    if found is not None:
        return CellRect(table=found[0], rect=found[1])
    ctx = cell_context(state)
    if ctx is None:
        return None
    grid = build_table_grid(ctx.table)
    origin = grid_origin_of_cell(grid, ctx.ri, ctx.ci)
    if origin is None:
        return None
    return CellRect(
        table=ctx.table,
        rect=GridRect(
            r0=origin.row, c0=origin.col, r1=origin.row, c1=origin.col
        ),
    )


def selected_row_range(
    state: EditorState, override: CellSelection | None = None
) -> RowRange | None:
    """
    The inclusive table-row range covered by the selection (grid rows == table
    rows), or the caret's single row.
    """
    found = cell_rect_at_selection(state, override)
    if found is None:
        return None
    grid = build_table_grid(found.table)
    rect = normalize_rect(grid, found.rect)
    return RowRange(table=found.table, r0=rect.r0, r1=rect.r1)


def set_cell_v_align_cmd(
    v_align: Literal["top", "center", "bottom"] | None,
    range: CellSelection | None = None,
) -> Command:
    """
    Set (or clear, with ``None``/"top") the vertical alignment of every cell in
    the range - w:tcPr/w:vAlign. "top" is OOXML's default, so it clears the field.
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_rect_at_selection(state, range)
        if found is None:
            return None
        grid = build_table_grid(found.table)
        rect = normalize_rect(grid, found.rect)
        changed = False
        clear = v_align is None or v_align == "top"

        def map_cell(cell: TableCell, s: GridSlot) -> TableCell:
            nonlocal changed
            if (
                s.origin_row < rect.r0
                or s.origin_row > rect.r1
                or s.origin_col < rect.c0
                or s.origin_col > rect.c1
            ):
                return cell
            if clear:
                if cell.v_align is None:
                    return cell
                changed = True
                return replace(cell, v_align=None)
            if cell.v_align == v_align:
                return cell
            changed = True
            return replace(cell, v_align=v_align)

        rows = rebuild_rows_keep_props(found.table, grid, map_cell)
        if not changed:
            return None
        return tr([structure_op(found.table, rows)], state.selection, "command")

    return command


def set_cell_text_direction_cmd(
    dir: Literal["lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"] | None,
    range: CellSelection | None = None,
) -> Command:
    """
    Set (or clear, with ``None``/"lrTb") the text-flow direction of every cell in
    the range - w:tcPr/w:textDirection. "lrTb" is the default, so it clears.
    """

    def command(state: EditorState) -> Transaction | None:
        found = cell_rect_at_selection(state, range)
        if found is None:
            return None
        grid = build_table_grid(found.table)
        rect = normalize_rect(grid, found.rect)
        changed = False
        clear = dir is None or dir == "lrTb"

        def map_cell(cell: TableCell, s: GridSlot) -> TableCell:
            nonlocal changed
            if (
                s.origin_row < rect.r0
                or s.origin_row > rect.r1
                or s.origin_col < rect.c0
                or s.origin_col > rect.c1
            ):
                return cell
            if clear:
                if cell.text_direction is None:
                    return cell
                changed = True
                return replace(cell, text_direction=None)
            if cell.text_direction == dir:
                return cell
            changed = True
            return replace(cell, text_direction=dir)

        rows = rebuild_rows_keep_props(found.table, grid, map_cell)
        if not changed:
            return None
        return tr([structure_op(found.table, rows)], state.selection, "command")

    return command


def set_row_props_cmd(
    patch: Mapping[str, bool],
    range: CellSelection | None = None,
) -> Command:
    """
    Toggle the boolean row props (w:cantSplit / w:tblHeader) on every row the
    selection covers. A falsy patch value clears the flag; an empty resulting
    ``props`` object is dropped. Reuses ``SetTableStructureOp`` (cells are untouched, so
    carets survive).
    """

    def command(state: EditorState) -> Transaction | None:
        rr = selected_row_range(state, range)
        if rr is None:
            return None
        changed = False
        rows: list[TableRow] = []
        for ri, row in enumerate(rr.table.rows):
            if ri < rr.r0 or ri > rr.r1:
                rows.append(row)
                continue
            props: dict[str, Any] = (
                {} if row.props is None else _row_props_present(row.props)
            )
            row_changed = False
            for key in patch:
                want = True if patch[key] else None
                if want is None:
                    if key in props:
                        del props[key]
                        row_changed = True
                elif props.get(key) is not True:
                    props[key] = True
                    row_changed = True
            if not row_changed:
                rows.append(row)
                continue
            changed = True
            if len(props) == 0:
                rows.append(replace(row, props=None))
            else:
                rows.append(replace(row, props=RowProps(**props)))
        if not changed:
            return None
        return tr([structure_op(rr.table, rows)], state.selection, "command")

    return command


def set_row_height_at_selection_cmd(
    height: RowHeight | None,
    range: CellSelection | None = None,
) -> Command:
    """
    Set (or clear, with ``None``) the fixed/min height of every row the selection
    covers - one ``SetRowHeightOp`` per row in a single undoable transaction.
    """

    def command(state: EditorState) -> Transaction | None:
        rr = selected_row_range(state, range)
        if rr is None:
            return None

        def same_height(a: RowHeight | None, b: RowHeight | None) -> bool:
            if a is b:
                return True
            if a is None or b is None:
                return False
            return a.value == b.value and a.rule == b.rule

        ops: list[Op] = []
        # ``range`` shadows the builtin here - iterate by hand.
        ri = rr.r0
        while ri <= rr.r1:
            row = rr.table.rows[ri] if ri < len(rr.table.rows) else None
            cur = row.props.height if row is not None and row.props is not None else None
            if not same_height(cur, height):
                ops.append(
                    SetRowHeightOp(table_id=rr.table.id, row_index=ri, height=height)
                )
            ri += 1
        if not ops:
            return None
        return tr(ops, state.selection, "command")

    return command


def table_for_props_edit(state: EditorState) -> TableBlock | None:
    """
    Resolve the table for a table-level prop edit: the caret's cell, else the live
    cell selection's table.
    """
    ctx = cell_context(state)
    if ctx is not None:
        return ctx.table
    cs = state.cell_selection
    if cs is None:
        return None
    found = find_table_by_id(state.doc, cs.table_id)
    return found.table if found is not None else None


def set_table_props_at_selection_cmd(patch: TablePropsPatch) -> Command:
    """
    Patch table-LEVEL props (indent + cascade defaults) of the caret/selection's
    table - w:tblPr/w:tblInd, w:tblBorders, w:shd, w:tblCellMar. One
    ``SetTablePropsOp``; ``None`` in the patch clears a field.
    """

    def command(state: EditorState) -> Transaction | None:
        if all(is_missing(getattr(patch, f.name)) for f in fields(patch)):
            return None
        table = table_for_props_edit(state)
        if table is None:
            return None
        return tr(
            [SetTablePropsOp(block_id=table.id, patch=patch)],
            state.selection,
            "command",
        )

    return command


def set_table_defaults_at_selection_cmd(patch: TablePropsPatch) -> Command:
    """Apply (or clear) the table-LEVEL defaults - ``w:tblBorders``/``w:shd``/ ``w:tblCellMar`` -
    AND bake the cascade onto every cell, so the edit is VISIBLE on the canvas.

    Why the bake: the renderer paints each cell's OWN ``borders``/``shading``/ ``margin``. The
    import pipeline collapses the OOXML cascade onto the cells (``io.docx.map_to_model``), and
    ``model.sample_doc.table_defaults_table`` bakes the same way ("the cascade of the
    table-level default onto each cell, so the canvas renderer draws the blue grid"); the
    table-level ``default_*`` fields are the OOXML EXPORT carrier only. Patching them alone
    """

    def command(state: EditorState) -> Transaction | None:
        keys = ("default_borders", "default_shading", "default_cell_margin")
        carrier: dict[str, Any] = {
            key: getattr(patch, key) for key in keys if not is_missing(getattr(patch, key))
        }
        if not carrier:
            return None
        table = table_for_props_edit(state)
        if table is None:
            return None
        grid = build_table_grid(table)
        last_row = grid.rows - 1
        last_col = grid.cols - 1
        db = carrier.get("default_borders", MISSING)
        ds = carrier.get("default_shading", MISSING)
        dm = carrier.get("default_cell_margin", MISSING)
        changed = False

        def bake(cell: TableCell, slot: GridSlot) -> TableCell:
            nonlocal changed
            rep: dict[str, Any] = {}
            if not is_missing(db):
                spec: TableBorders | None = db  # type: ignore[assignment]
                if spec is None:
                    borders: CellBorders = CellBorders()  # the "None" preset shape
                else:
                    top_edge = spec.top if slot.origin_row == 0 else spec.inside_h
                    bottom_edge = (
                        spec.bottom
                        if slot.origin_row + slot.row_span - 1 >= last_row
                        else spec.inside_h
                    )
                    left_edge = spec.left if slot.origin_col == 0 else spec.inside_v
                    right_edge = (
                        spec.right
                        if slot.origin_col + slot.col_span - 1 >= last_col
                        else spec.inside_v
                    )
                    borders = CellBorders(
                        top=top_edge,
                        bottom=bottom_edge,
                        left=left_edge,
                        right=right_edge,
                    )
                rep["borders"] = borders
            if not is_missing(ds):
                rep["shading"] = ds
                if ds is not None:
                    # An explicit fill beats a prior "No Color" cancel; on clear
                    # a cell's OWN shading_cleared marker is left untouched
                    # (matches set_cells_shading_cmd(None)).
                    rep["shading_cleared"] = None
            if not is_missing(dm):
                rep["margin"] = dm
            next_cell = replace(cell, **rep) if rep else cell
            if next_cell != cell:
                changed = True
            return next_cell

        ops: list[Op] = [
            SetTablePropsOp(block_id=table.id, patch=TablePropsPatch(**carrier))
        ]
        rows = rebuild_rows_keep_props(table, grid, bake)
        if changed:
            ops.append(structure_op(table, rows))
        return tr(ops, state.selection, "command")

    return command




@dataclass(frozen=True, slots=True)
class SelectedSegment:
    """
    ``{ block, start, end }`` (run-range inside one covered paragraph)."""

    block: Paragraph
    start: int
    end: int


def selected_segments(state: EditorState) -> tuple[SelectedSegment, ...]:
    """
    Paragraphs covered by the selection, with the run-range inside each.
    """
    sel = state.selection
    if sel is None:
        return ()
    from_, to = ordered_range(state, sel)
    blocks = paragraphs_of(state.doc)
    fi = block_index_of(state.doc, from_.block_id)
    ti = block_index_of(state.doc, to.block_id)
    if fi < 0 or ti < 0:
        return ()
    out: list[SelectedSegment] = []
    for i in range(fi, ti + 1):
        # this very list); Python would wrap a negative index, so guard.
        if i < 0 or i >= len(blocks):
            break
        block = blocks[i]
        # UTF-16: paragraph length counts UTF-16 code units.
        length = u16_len(text_of_runs(block.runs))
        out.append(
            SelectedSegment(
                block=block,
                start=from_.offset if i == fi else 0,
                end=to.offset if i == ti else length,
            )
        )
    return tuple(out)


def set_char_style(patch: Mapping[str, Any]) -> Command:
    """
    Absolute character-style patch over the selection (font, size, color...).
    Collapsed carets are handled by the wiring layer via ``pending_style``.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or sel.is_collapsed:
            return None
        segments = [s for s in selected_segments(state) if s.end > s.start]
        if not segments:
            return None
        ops: list[Op] = [
            SetRunsOp(
                block_id=s.block.id,
                runs=apply_style_patch_to_runs(s.block.runs, s.start, s.end, patch),
            )
            for s in segments
        ]
        return tr(ops, sel, "command")

    return command


def clear_char_formatting() -> Command:
    """
    Reset character formatting over the selection to plain text: drop the
    toggleable runs of style (bold/italic/…), colour and highlight, baseline
    shift, letter spacing and link. Font family/size are left alone - OOXML's
    "Clear All Formatting" also reverts the paragraph to Normal, which the caller
    pairs with apply_named_style("Normal"). No-op on a collapsed caret.
    """
    return set_char_style(
        {
            "bold": False,
            "italic": False,
            "underline": False,
            "strikethrough": False,
            "color": "#202124",
            "highlight_color": None,
            "vertical_align": None,
            "letter_spacing_px": 0,
            "link": None,
        }
    )


CaseMode = Literal["upper", "lower", "sentence", "title", "toggle"]


def apply_case(s: str, mode: CaseMode) -> str:
    if mode == "upper":
        return s.upper()
    if mode == "lower":
        return s.lower()
    if mode == "toggle":
        return "".join(
            c.upper() if c == c.lower() else c.lower() for c in s
        )
    if mode == "title":
        # Title case: uppercase the first letter of each word and lowercase the
        # rest; apostrophes stay inside a word.
        out: list[str] = []
        i = 0
        while i < len(s):
            if s[i].isalpha():
                j = i + 1
                while j < len(s) and (s[j].isalpha() or s[j] in "'’"):
                    j += 1
                word = s[i:j]
                out.append(word[0].upper() + word[1:].lower())
                i = j
            else:
                out.append(s[i])
                i += 1
        return "".join(out)
    # sentence
    lower = s.lower()
    # Sentence case: capitalise the first letter, and the first letter after
    # . ! ? …
    out2: list[str] = []
    i = 0
    while i < len(lower):
        if lower[i].isalpha():
            out2.append(lower[i].upper() if _sentence_capital_at(lower, i) else lower[i])
            i += 1
        else:
            out2.append(lower[i])
            i += 1
    return "".join(out2)


def _sentence_capital_at(lower: str, i: int) -> bool:
    if i == 0:
        return True
    # regex needs ``\\s+`` (at least one) between punctuation and the letter, so
    # an adjacent letter (j == i - 1) never matches.
    j = i - 1
    while j >= 0 and lower[j].isspace():
        j -= 1
    if j == i - 1:
        return False
    return j >= 0 and lower[j] in ".!?…"


def change_case_cmd(mode: CaseMode) -> Command:
    """
    Transform the case of the selected text, preserving every run's style.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or sel.is_collapsed:
            return None
        segments = [s for s in selected_segments(state) if s.end > s.start]
        if not segments:
            return None
        ops: list[Op] = [
            SetRunsOp(
                block_id=s.block.id,
                runs=map_text_in_runs(
                    s.block.runs, s.start, s.end, lambda t: apply_case(t, mode)
                ),
            )
            for s in segments
        ]
        return tr(ops, sel, "command")

    return command


def adjust_indent_cmd(delta_px: float) -> Command:
    """
    Add (or remove, with a negative delta) left indent on every covered
    paragraph, clamped at zero. Mirrors OOXML's Increase/Decrease Indent.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        ops: list[Op] = []
        for s in selected_segments(state):
            cur = s.block.style.indent_left_px
            # Clamp the accumulated indent at zero.
            left = max(0.0, (0.0 if cur is None else cur) + delta_px)
            ops.append(
                SetParaStyleOp(block_id=s.block.id, patch={"indent_left_px": left})
            )
        return tr(ops, sel, "command") if ops else None

    return command


def toggle_char_value(key: str, value: Any) -> Command:
    """
    Toggle one char-style VALUE over the selection: if every covered character
    already has it, clear it; otherwise set it (highlight, sub/super, ...).
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or sel.is_collapsed:
            return None
        segments = [s for s in selected_segments(state) if s.end > s.start]
        if not segments:
            return None
        all_set = all(
            all(getattr(r.style, key) == value for r in slice_runs(s.block.runs, s.start, s.end))
            for s in segments
        )
        patch: dict[str, Any] = {key: None if all_set else value}
        ops: list[Op] = [
            SetRunsOp(
                block_id=s.block.id,
                runs=apply_style_patch_to_runs(s.block.runs, s.start, s.end, patch),
            )
            for s in segments
        ]
        return tr(ops, sel, "command")

    return command


def toggle_highlight(color: str = "#ffeb3b") -> Command:
    return toggle_char_value("highlight_color", color)


def toggle_vertical_align(which: Literal["sub", "super"]) -> Command:
    return toggle_char_value("vertical_align", which)


def set_link_cmd(url: str | None) -> Command:
    """
    Set (url) or remove (None) a hyperlink. A collapsed caret expands to the word
    under it.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        patch: dict[str, Any] = {"link": url}
        if not sel.is_collapsed:
            return set_char_style(patch)(state)
        block = block_by_id(state.doc, sel.focus.block_id)
        if block is None:
            return None
        # UTF-16: segment indices and the caret offset are UTF-16 code units.
        text = text_of_runs(block.runs)
        start = 0
        end = 0
        for s in words.segment(text):
            s_end = s.index + u16_len(s.segment)
            if s.is_word_like and s.index <= sel.focus.offset <= s_end:
                start = s.index
                end = s_end
                break
        if end <= start:
            return None
        return tr(
            [
                SetRunsOp(
                    block_id=block.id,
                    runs=apply_style_patch_to_runs(block.runs, start, end, patch),
                )
            ],
            sel,
            "command",
        )

    return command


@dataclass(frozen=True, slots=True)
class LinkTargets:
    """``link.targets``: what Place in This Document lists."""

    headings: tuple[tuple[str, int, str], ...]
    bookmarks: tuple[str, ...]


def link_targets(doc: Document) -> LinkTargets:
    """List headings and visible bookmarks available for internal links.

    Headings appear in document order with levels 1 through 9 and trimmed
    text. Bookmarks whose names start with ``_`` are internal anchors such as
    synthesized ``_Toc`` entries and are omitted from the visible list.
    """
    headings = tuple(
        (heading.block.id, heading.level, text_of_runs(heading.block.runs).strip())
        for heading in detect_toc_headings(doc, max_level=9)
    )
    bookmarks = tuple(
        name for name in (doc.bookmarks or {}) if not name.startswith("_")
    )
    return LinkTargets(headings=headings, bookmarks=bookmarks)


def _toc_bookmark_for(doc: Document, block_id: str) -> str:
    """The ``_Toc`` bookmark on a heading - reused when one is already there
    (as in OOXML), else the next free ``_Toc#########``."""
    bookmarks = doc.bookmarks or {}
    for name, rng in bookmarks.items():
        if name.startswith("_Toc") and rng.start.block_id == block_id:
            return name
    nxt = 0
    for name in bookmarks:
        suffix = name[4:] if name.startswith("_Toc") else ""
        if suffix.isdigit():
            nxt = max(nxt, int(suffix))
    return f"_Toc{nxt + 1:09d}"


def insert_link_to_place_cmd(
    *,
    top: bool = False,
    bookmark: str | None = None,
    heading: str | None = None,
    text: str | None = None,
) -> Command:
    """
    ``insert.link`` with a Place in This Document target:
    link to the top of the document, a bookmark or a heading. A heading gets
    a hidden ``_Toc`` bookmark (reused when one is already there, as in
    OOXML); the text to display follows the choice until it is typed over.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        doc = state.doc
        ops: list[Op] = []
        if top:
            url, label = "#_top", "Top of the Document"
        elif bookmark is not None:
            if bookmark not in (doc.bookmarks or {}):
                return None
            url, label = f"#{bookmark}", bookmark
        elif heading is not None:
            para = block_by_id(doc, heading)
            if not isinstance(para, Paragraph):
                return None
            name = _toc_bookmark_for(doc, heading)
            if name not in (doc.bookmarks or {}):
                ops.append(
                    SetBookmarkOp(
                        name=name,
                        range=BookmarkRange(
                            start=DocPosition(block_id=heading, offset=0),
                            end=DocPosition(
                                block_id=heading,
                                offset=u16_len(text_of_runs(para.runs)),
                            ),
                        ),
                    )
                )
            url, label = f"#{name}", text_of_runs(para.runs).strip()
        else:
            return None
        if not sel.is_collapsed:
            base = set_link_cmd(url)(state)
            if base is None:
                return None
            return tr([*ops, *base.ops], base.selection_after, "command")
        block = block_by_id(doc, sel.focus.block_id)
        if not isinstance(block, Paragraph):
            return None
        at = sel.focus
        inherited = style_at_runs(block.runs, at.offset)
        style = replace(
            inherited if inherited is not None else DEFAULT_CHAR_STYLE, link=url
        )
        shown = label if text is None else text
        ops.append(InsertRunsOp(at=at, runs=(Run(text=shown, style=style),)))
        return tr(ops, caret(at.block_id, at.offset + u16_len(shown)), "command")

    return command


def replace_back_and_insert(delete_count: int, text: str) -> Command:
    """
    AutoCorrect helper: replace N chars before the collapsed caret + insert.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if (
            sel is None
            or not sel.is_collapsed
            or sel.focus.offset < delete_count
        ):
            return None
        block_id = sel.focus.block_id
        offset = sel.focus.offset
        at = offset - delete_count
        return tr(
            [
                DeleteRangeOp(block_id=block_id, start=at, end=offset),
                InsertTextOp(at=DocPosition(block_id=block_id, offset=at), text=text),
            ],
            caret(block_id, at + u16_len(text)),
            "typing",  # coalesces with the keystroke that triggered it
        )

    return command


def set_para_props(patch: Mapping[str, Any]) -> Command:
    """
    Paragraph-property patch (line spacing, indents...) over covered paragraphs.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        ops: list[Op] = [
            SetParaStyleOp(block_id=s.block.id, patch=dict(patch))
            for s in selected_segments(state)
        ]
        return tr(ops, sel, "command") if ops else None

    return command


# --- Line and Page Breaks --------------------------------------------------
# `Home | Paragraph | Line and Page Breaks`. The four flags already
# round-trip through DOCX - keep-with-next, keep-lines-together,
# `w:page_break_before` and widow-control flags are read in `io/docx/props.py`
# and written back in
# `io/docx/document_xml.py` - so only the editor's front door was missing.
PARA_BREAK_FLAGS: Final[tuple[str, ...]] = (
    "keep_with_next",
    "keep_lines_together",
    "page_break_before",
    "widow_control",
)

# Each flag needs its own "is it in force?" rule: `w:widowControl` absent means
# ON (OOXML's own default, see the model comment), the other three absent means
# OFF.
_PARA_BREAK_ON: Final[dict[str, Any]] = {
    "keep_with_next": lambda v: v is True,
    "keep_lines_together": lambda v: v is True,
    "page_break_before": lambda v: v is True,
    "widow_control": lambda v: v is not False,
}


def covered_paragraphs(
    doc: Document, selection: DocSelection | None
) -> tuple[Paragraph, ...]:
    if selection is None:
        return ()
    if selection.anchor.block_id == selection.focus.block_id:
        paragraph = block_by_id(doc, selection.anchor.block_id)
        return (paragraph,) if paragraph is not None else ()
    ai = block_index_of(doc, selection.anchor.block_id)
    fi = block_index_of(doc, selection.focus.block_id)
    if ai <= fi:
        lo, hi = ai, fi
    else:
        lo, hi = fi, ai
    blocks = paragraphs_of(doc)
    if not blocks:
        return ()
    return tuple(blocks[i] for i in range(max(lo, 0), min(hi, len(blocks) - 1) + 1))


def para_break_on(block: Paragraph, flag: str) -> bool:
    """Whether a Line-and-Page-Breaks flag is in force on one paragraph."""
    return bool(_PARA_BREAK_ON[flag](getattr(block.style, flag, None)))


def para_break_value(doc: Document, selection: DocSelection | None, flag: str) -> bool:
    """
    What the ribbon's pressed state shows: ON only when every covered paragraph
    carries the flag, so a mixed selection reads as off and one click turns the
    whole span on.
    """
    covered = covered_paragraphs(doc, selection)
    return bool(covered) and all(para_break_on(b, flag) for b in covered)


def toggle_para_flag(flag: str) -> Command:
    """
    Turn a Line-and-Page-Breaks flag on or off across the covered paragraphs.

    Same reading as ``tog(s, v, |p| p.keep_next,...)``: the new
    value comes from the document itself, so a span that is partly on is pushed
    fully on rather than left mixed.
    """

    if flag not in _PARA_BREAK_ON:
        raise ValueError(f"not a Line-and-Page-Breaks flag: {flag}")

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        covered = covered_paragraphs(state.doc, state.selection)
        if not covered:
            return None
        value = not all(para_break_on(b, flag) for b in covered)
        ops: list[Op] = [
            SetParaStyleOp(block_id=b.id, patch={flag: value}) for b in covered
        ]
        return tr(ops, sel, "command")

    return command




@dataclass(frozen=True, slots=True)
class NamedStyleSpec:
    """
    A style definition the UI hands to upsert_named_style. ``id`` present ⇒
    update in place; absent ⇒ create (id derived from the name). Python orders
    the required fields (``name``, ``type``) before the optional ones.
    """

    name: str
    type: NamedStyleType
    id: str | None = None
    based_on: str | None = None
    char: Mapping[str, Any] | None = None
    para: Mapping[str, Any] | None = None


def paragraphs_with_char_style(doc: Document, style_id: str) -> tuple[Paragraph, ...]:
    return tuple(
        p for p in paragraphs_of(doc) if any(r.style.char_style_id == style_id for r in p.runs)
    )


def sheet_of(state: EditorState) -> Stylesheet:
    sheet = state.doc.stylesheet
    return default_stylesheet() if sheet is None else sheet


def restyle_ops(
    block: Paragraph,
    char: Mapping[str, Any],
    para: Mapping[str, Any],
    style_id: str | None = None,
) -> list[Op]:
    """
    Restyle one paragraph to a style's RESOLVED templates: para props the style
    defines are set (plus the named style reference); char fields the style defines are
    patched onto every run - direct formatting on other fields survives (OOXML).
    """
    para_patch = dict(para)
    if style_id is not None:
        para_patch["named_style"] = style_id
    ops: list[Op] = [SetParaStyleOp(block_id=block.id, patch=para_patch)]
    if char:
        # UTF-16: the run range covers the whole UTF-16 length.
        length = u16_len(text_of_runs(block.runs))
        if length == 0:
            base = block.runs[0].style if block.runs else DEFAULT_CELL_CHAR
            runs: tuple[Run, ...] = (Run(text="", style=replace(base, **char)),)
        else:
            runs = apply_style_patch_to_runs(block.runs, 0, length, char)
        ops.append(SetRunsOp(block_id=block.id, runs=runs))
    return ops


def apply_named_style(
    style_id: str, origin: TransactionOrigin = "command"
) -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        sheet = sheet_of(state)
        if style_by_id(sheet, style_id) is None:
            return None
        resolved = resolve_style(sheet, style_id)
        ops: list[Op] = []
        seen: set[str] = set()
        for s in selected_segments(state):
            if s.block.id in seen:
                continue
            seen.add(s.block.id)
            ops.extend(restyle_ops(s.block, resolved.char, resolved.para, style_id))
        return tr(ops, sel, origin) if ops else None

    return command


def apply_char_style(
    style_id: str, origin: TransactionOrigin = "command"
) -> Command:
    """
    Apply a CHARACTER style to the selected run range only (not the paragraph):
    bake the style's resolved char props over the runs and tag them with its id
    (w:rStyle). No-op on a collapsed caret or a non-character style.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or sel.is_collapsed:
            return None
        sheet = sheet_of(state)
        st = style_by_id(sheet, style_id)
        if st is None or style_type(st) != "character":
            return None
        patch = dict(resolve_char_style(sheet, style_id))
        patch["char_style_id"] = style_id
        segments = [s for s in selected_segments(state) if s.end > s.start]
        if not segments:
            return None
        ops: list[Op] = [
            SetRunsOp(
                block_id=s.block.id,
                runs=apply_style_patch_to_runs(s.block.runs, s.start, s.end, patch),
            )
            for s in segments
        ]
        return tr(ops, sel, origin)

    return command


@dataclass(frozen=True, slots=True)
class ParaSnapshot:
    """
    A captured paragraph (id + full para style + runs) - the unit a hover style
    preview snapshots before applying transiently, then restores on mouse-out.
    """

    id: str
    style: ParaStyle
    runs: tuple[Run, ...]


def restore_paragraphs_cmd(
    snaps: Sequence[ParaSnapshot], origin: TransactionOrigin = "transient"
) -> Command:
    """
    Restore captured paragraphs to their exact pre-preview state. Would revert a
    non-destructive style hover-preview (dispatched with the "transient" origin so
    it never touches the undo stack). Clears any para key the preview added by
    first unsetting every current key, then re-applying the snapshot's style;
    ``SetRunsOp`` fully replaces the runs, so the restore is exact.
    """

    def command(state: EditorState) -> Transaction | None:
        ops: list[Op] = []
        for snap in snaps:
            cur = block_by_id(state.doc, snap.id)
            if cur is None:
                continue
            # Clear every style field, then overlay the snapshot's values.
            patch: dict[str, Any] = {f.name: None for f in fields(cur.style)}
            # Own fields of the snapshot replace the cleared defaults.
            patch.update({f.name: getattr(snap.style, f.name) for f in fields(snap.style)})
            ops.append(SetParaStyleOp(block_id=snap.id, patch=patch))
            ops.append(SetRunsOp(block_id=snap.id, runs=snap.runs))
        return tr(ops, state.selection, origin) if ops else None

    return command


@dataclass(frozen=True, slots=True)
class StyleInstanceRange:
    """A block id with a start and end offset range."""

    block_id: str
    start: int
    end: int


def style_instance_ranges(
    doc: Document, style_id: str
) -> tuple[StyleInstanceRange, ...]:
    """
    Every range referencing a named style, for "select all instances" + counts.
    Paragraph styles → each whole paragraph; character styles → each contiguous
    run range carrying the style's id. Empty when the style is unknown/unused.
    """
    sheet = doc.stylesheet
    if sheet is None:
        sheet = default_stylesheet()
    st = style_by_id(sheet, style_id)
    if st is None:
        return ()
    out: list[StyleInstanceRange] = []
    if style_type(st) == "character":
        for p in paragraphs_of(doc):
            # UTF-16: run offsets count UTF-16 code units.
            offset = 0
            run_start: int | None = None
            for r in p.runs:
                match = r.style.char_style_id == style_id
                if match and run_start is None:
                    run_start = offset
                if not match and run_start is not None:
                    out.append(
                        StyleInstanceRange(block_id=p.id, start=run_start, end=offset)
                    )
                    run_start = None
                offset += u16_len(r.text)
            if run_start is not None:
                out.append(StyleInstanceRange(block_id=p.id, start=run_start, end=offset))
    else:
        for p in _paragraphs_with_style(doc, style_id):
            # UTF-16: whole-paragraph length counts UTF-16 code units.
            out.append(
                StyleInstanceRange(
                    block_id=p.id, start=0, end=u16_len(text_of_runs(p.runs))
                )
            )
    return tuple(out)


# Char keys that count as "direct formatting" - a run value here that differs from
# its resolved named/char style is a local override (drives the panel's chip).
DIRECT_FORMAT_KEYS: Final[tuple[str, ...]] = (
    "bold",
    "italic",
    "underline",
    "underline_style",
    "strikethrough",
    "double_strikethrough",
    "color",
    "font_family",
    "font_size_px",
    "highlight_color",
    "vertical_align",
    "small_caps",
    "caps",
)


def has_direct_formatting_at(doc: Document, pos: DocPosition) -> bool:
    """
    Does the caret/position carry direct character formatting overriding its named
    (+ character) style? Compares the run's concrete style against the style baked
    from the stylesheet. Drives the "direct formatting" override chip.
    """
    block = block_by_id(doc, pos.block_id)
    if block is None:
        return False
    run_style = style_at_runs(block.runs, pos.offset)
    if run_style is None:
        return False
    sheet = doc.stylesheet
    if sheet is None:
        sheet = default_stylesheet()
    style_id = block.style.named_style
    if style_id is None:
        style_id = sheet.default_style_id
    char_style_id = run_style.char_style_id
    # Defaults overlaid with the resolved style's character properties.
    base: dict[str, Any] = {
        f.name: getattr(DEFAULT_CHAR_STYLE, f.name) for f in fields(DEFAULT_CHAR_STYLE)
    }
    base.update(resolve_style(sheet, style_id).char)
    if char_style_id:
        base.update(resolve_char_style(sheet, char_style_id))
    # Direct run formatting overlaid on the defaults.
    cur: dict[str, Any] = {
        f.name: getattr(DEFAULT_CHAR_STYLE, f.name) for f in fields(DEFAULT_CHAR_STYLE)
    }
    cur.update({f.name: getattr(run_style, f.name) for f in fields(run_style)})
    return any(cur[k] != base[k] for k in DIRECT_FORMAT_KEYS)


def restyle_char_runs(
    block: Paragraph, char: Mapping[str, Any], style_id: str
) -> Op:
    """
    Re-patch only the runs of ``block`` that reference character style
    ``style_id``, merging the resolved ``char`` over them (leaving the paragraph
    and other runs untouched). The ``char_style_id`` marker is preserved.
    """
    runs = tuple(
        replace(r, style=replace(r.style, **{**char, "char_style_id": style_id}))
        if r.style.char_style_id == style_id
        else r
        for r in block.runs
    )
    return SetRunsOp(block_id=block.id, runs=runs)


def upsert_named_style(spec: NamedStyleSpec) -> Command:
    """
    Create-or-update a named style from a spec, then RE-BAKE every piece of
    content referencing it so the visible formatting tracks the (re)definition -
    paragraphs for paragraph styles, runs for character styles. The whole thing is
    one undoable transaction (``SetStylesheetOp`` plus the re-patch ops). The
    single generalized creator; the create-from-selection and
    update-to-selection wrappers are thin wrappers over it.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        name = spec.name.strip()
        if len(name) == 0:
            return None
        sheet = sheet_of(state)
        is_character = spec.type == "character"
        existing = style_by_id(sheet, spec.id) if spec.id else None
        # Derive an id from the display name by removing whitespace.
        style_id = spec.id if spec.id is not None else re.sub(r"\s+", "", name)
        if existing is None and style_by_id(sheet, style_id) is not None:
            return None  # creating but id taken
        if would_cycle(sheet, style_id, spec.based_on):
            return None

        style = NamedStyle(
            id=style_id,
            name=name,
            type=spec.type,
            char=dict(spec.char or {}),
            para={} if is_character else dict(spec.para or {}),
            # Copy ``based_on`` only when the spec carries it.
            based_on=spec.based_on or None,
        )
        styles = (
            tuple(style if s.id == style_id else s for s in sheet.styles)
            if existing is not None
            else (*sheet.styles, style)
        )
        stylesheet = replace(sheet, styles=styles)

        ops: list[Op] = [SetStylesheetOp(stylesheet=stylesheet)]
        if is_character:
            char = resolve_char_style(stylesheet, style_id)
            for p in paragraphs_with_char_style(state.doc, style_id):
                ops.append(restyle_char_runs(p, char, style_id))
        else:
            resolved = resolve_style(stylesheet, style_id)
            seen: set[str] = set()
            for p in _paragraphs_with_style(state.doc, style_id):
                seen.add(p.id)
                ops.extend(restyle_ops(p, resolved.char, resolved.para))
            # A brand-new paragraph style also applies to the current selection
            # (like OOXML's "New style from selection").
            if existing is None and sel is not None:
                for s in selected_segments(state):
                    if s.block.id in seen:
                        continue
                    seen.add(s.block.id)
                    ops.extend(
                        restyle_ops(s.block, resolved.char, resolved.para, style_id)
                    )
        return tr(ops, sel, "command")

    return command


def update_style_to_selection(style_id: str) -> Command:
    """
    OOXML's "Update <style> to Match Selection": redefine the style from the caret
    formatting (self-contained - drops its based_on link), then re-bake referencing
    content.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        sheet = sheet_of(state)
        existing = style_by_id(sheet, style_id)
        if existing is None:
            return None
        block = block_by_id(state.doc, sel.focus.block_id)
        if block is None:
            return None
        char = style_at_runs(block.runs, sel.focus.offset)
        if char is None:
            return None
        # Copy the style without its named_style.
        para = {
            f.name: getattr(block.style, f.name)
            for f in fields(block.style)
            if f.name != "named_style" and getattr(block.style, f.name) is not None
        }
        if style_type(existing) == "character":
            return upsert_named_style(
                NamedStyleSpec(
                    id=style_id, name=existing.name, type="character", char=_style_patch(char)
                )
            )(state)
        return upsert_named_style(
            NamedStyleSpec(
                id=style_id,
                name=existing.name,
                type="paragraph",
                char=_style_patch(char),
                para=para,
            )
        )(state)

    return command


def create_style_from_selection(name: str) -> Command:
    """
    Create a new paragraph style from the caret's formatting and apply it.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None or len(name.strip()) == 0:
            return None
        block = block_by_id(state.doc, sel.focus.block_id)
        if block is None:
            return None
        char = style_at_runs(block.runs, sel.focus.offset)
        if char is None:
            return None
        # Copy the style without its named_style.
        para = {
            f.name: getattr(block.style, f.name)
            for f in fields(block.style)
            if f.name != "named_style" and getattr(block.style, f.name) is not None
        }
        return upsert_named_style(
            NamedStyleSpec(
                name=name, type="paragraph", char=_style_patch(char), para=para
            )
        )(state)

    return command


def rename_named_style(style_id: str, new_name: str) -> Command:
    """
    Rename a style's display name only. The id is the docx key referenced by
    content, so it never changes - no re-patch needed.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        sheet = sheet_of(state)
        existing = style_by_id(sheet, style_id)
        trimmed = new_name.strip()
        if existing is None or len(trimmed) == 0:
            return None
        stylesheet = replace(
            sheet,
            styles=tuple(
                replace(s, name=trimmed) if s.id == style_id else s for s in sheet.styles
            ),
        )
        return tr([SetStylesheetOp(stylesheet=stylesheet)], sel, "command")

    return command


def set_default_style(style_id: str) -> Command:
    """
    Make ``style_id`` the document's default (OOXML's w:default="1").
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        sheet = sheet_of(state)
        if style_by_id(sheet, style_id) is None:
            return None
        if sheet.default_style_id == style_id:
            return None
        return tr(
            [SetStylesheetOp(stylesheet=replace(sheet, default_style_id=style_id))],
            sel,
            "command",
        )

    return command


def delete_named_style(style_id: str) -> Command:
    """
    Delete a named style. Content referencing it falls back to the style's
    based_on (if a still-present style of the same type) else the default style,
    and is RE-PATCHED so its visible formatting matches the new reference.
    based_on chains pointing at the deleted style are rewritten to its parent.
    The default
    style cannot be deleted.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        sheet = sheet_of(state)
        victim = style_by_id(sheet, style_id)
        if victim is None or sheet.default_style_id == style_id:
            return None

        parent = style_by_id(sheet, victim.based_on) if victim.based_on else None
        # Same-type fallback keeps semantics (a paragraph keeps a paragraph style).
        fallback_id = (
            parent.id
            if parent is not None and style_type(parent) == style_type(victim)
            else sheet.default_style_id
        )

        styles: list[NamedStyle] = []
        for s in sheet.styles:
            if s.id == style_id:
                continue
            # Reparent any child that based on the victim onto the victim's parent.
            styles.append(
                s if s.based_on != style_id else replace(s, based_on=victim.based_on)
            )
        stylesheet = replace(sheet, styles=tuple(styles))

        ops: list[Op] = [SetStylesheetOp(stylesheet=stylesheet)]
        if style_type(victim) == "character":
            # Strip the reference from runs that carried it (formatting stays
            # baked).
            for block in paragraphs_of(state.doc):
                if not any(r.style.char_style_id == style_id for r in block.runs):
                    continue
                runs = tuple(
                    replace(r, style=replace(r.style, char_style_id=None))
                    if r.style.char_style_id == style_id
                    else r
                    for r in block.runs
                )
                ops.append(SetRunsOp(block_id=block.id, runs=runs))
        else:
            resolved = resolve_style(stylesheet, fallback_id)
            for p in _paragraphs_with_style(state.doc, style_id):
                ops.extend(restyle_ops(p, resolved.char, resolved.para, fallback_id))
        return tr(ops, sel, "command")

    return command


def merge_duplicate_styles() -> Command:
    """
    Collapse named styles that are identical except for their name (e.g. importer
    duplicates), remapping content references to the surviving style. Since merged
    styles share identical formatting, only the references move - no re-bake
    needed. No-op (returns None) when there are no duplicates. One undoable
    transaction.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        sheet = sheet_of(state)
        result = merge_duplicate_named_styles(sheet)
        if not result.remap:
            return None
        ops: list[Op] = [SetStylesheetOp(stylesheet=result.sheet)]
        for p in paragraphs_of(state.doc):
            ns = p.style.named_style
            if ns is not None and ns in result.remap:
                ops.append(
                    SetParaStyleOp(
                        block_id=p.id, patch={"named_style": result.remap[ns]}
                    )
                )
            if any(
                r.style.char_style_id is not None
                and r.style.char_style_id in result.remap
                for r in p.runs
            ):
                runs = tuple(
                    replace(
                        r,
                        style=replace(
                            r.style, char_style_id=result.remap[r.style.char_style_id]
                        ),
                    )
                    if r.style.char_style_id is not None
                    and r.style.char_style_id in result.remap
                    else r
                    for r in p.runs
                )
                ops.append(SetRunsOp(block_id=p.id, runs=runs))
        return tr(ops, sel, "command")

    return command


def set_alignment(
    align: Literal["left", "center", "right", "justify"]
) -> Command:

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        from_, to = ordered_range(state, sel)
        fi = block_index_of(state.doc, from_.block_id)
        ti = block_index_of(state.doc, to.block_id)
        blocks = paragraphs_of(state.doc)
        ops: list[Op] = []
        i = fi
        while i <= ti:
            # ``blocks[i]!`` - guard instead of Python's negative-index wrap.
            if i < 0 or i >= len(blocks):
                break
            ops.append(
                SetParaStyleOp(block_id=blocks[i].id, patch={"align": align})
            )
            i += 1
        return tr(ops, sel, "command")

    return command


def set_direction(direction: Literal["ltr", "rtl"]) -> Command:
    """
    Set the base writing direction (LTR/RTL, OOXML w:bidi) on the selected
    paragraphs. RTL right-aligns by default and lays text out right-to-left.
    """

    def command(state: EditorState) -> Transaction | None:
        sel = state.selection
        if sel is None:
            return None
        from_, to = ordered_range(state, sel)
        fi = block_index_of(state.doc, from_.block_id)
        ti = block_index_of(state.doc, to.block_id)
        blocks = paragraphs_of(state.doc)
        ops: list[Op] = []
        i = fi
        while i <= ti:
            # ``blocks[i]!`` - guard instead of Python's negative-index wrap.
            if i < 0 or i >= len(blocks):
                break
            ops.append(
                SetParaStyleOp(block_id=blocks[i].id, patch={"direction": direction})
            )
            i += 1
        return tr(ops, sel, "command")

    return command




def reorder_page_group_cmd(
    first_id: str, last_id: str, anchor_id: str | None
) -> Command:
    """
    Move the movable unit [first_id..last_id] so it lands immediately before
    ``anchor_id`` (or the document end when None). No-op transaction for an
    in-place or invalid move.
    """

    def command(state: EditorState) -> Transaction | None:
        ops = reorder_page_groups_ops(state.doc, first_id, last_id, anchor_id)
        return tr(list(ops), state.selection, "command") if ops else None

    return command


def delete_page_group_cmd(first_id: str, last_id: str) -> Command:
    """
    Delete the movable unit [first_id..last_id] (its whole block range). No-op when
    that would empty the document. Clears the selection since it may have pointed
    into the removed blocks.
    """

    def command(state: EditorState) -> Transaction | None:
        ops = delete_page_group_ops(state.doc, first_id, last_id)
        return tr(list(ops), None, "command") if ops else None

    return command


def pin_page_break_before_cmd(block_id: str) -> Command:
    """
    Pin a page break before a paragraph - the "Organize Pages" repair pass uses
    this on a group that merged onto the previous page after a reorder. No-op if
    the block isn't a paragraph or already breaks.
    """

    def command(state: EditorState) -> Transaction | None:
        ops = pin_page_break_before_ops(state.doc, block_id)
        return tr(list(ops), state.selection, "command") if ops else None

    return command


__all__: Final[list[str]] = [
    'BorderEdgeFlags', 'CaseMode', 'CrossRefResolvers', 'EQUATION_SCALE_MAX',
    'EQUATION_SCALE_MIN', 'GroupMemberRect', 'LinkTargets', 'NamedStyleSpec', 'OFF_PAGE_KEEP_PX',
    'ParaSnapshot', 'SHAPE_DEFAULT_HEIGHT_PX', 'SHAPE_DEFAULT_WIDTH_PX', 'SdtRange',
    'add_bookmark_cmd', 'add_shape_text', 'adjust_indent_cmd', 'apply_char_style',
    'apply_list_style_cmd', 'apply_named_style', 'apply_page_setup', 'apply_table_style',
    'bring_image_to_front', 'bring_shape_to_front', 'change_case_cmd', 'change_list_level',
    'clamp_anchor_offset_to_page', 'clear_char_formatting', 'covered_paragraphs',
    'create_style_from_selection',
    'default_chart_spec', 'default_diagram_spec',
    'delete_backward', 'delete_forward', 'delete_image', 'delete_list_definition',
    'delete_word_backward', 'delete_word_forward',
    'delete_named_style', 'delete_note_cmd', 'delete_page_group_cmd', 'delete_table_cmd',
    'delete_table_column_cmd', 'delete_table_row_cmd', 'delete_table_style',
    'edit_equation_cmd', 'edit_field_cmd', 'edit_inline_equation_cmd', 'field_at_block',
    'field_at_position', 'find_field_ranges', 'find_sdt_ranges', 'find_table_by_id',
    'formula_anchor', 'formula_table_cmd', 'formula_table_view',
    'group_shapes', 'has_direct_formatting_at', 'inline_sdt_at_position',
    'insert_chart_cmd', 'insert_column_break',
    'insert_content_control', 'insert_endnote_cmd', 'insert_equation', 'insert_field_cmd',
    'insert_footnote_cmd', 'insert_fragment', 'insert_image', 'insert_image_in_cell',
    'insert_inline_equation', 'insert_link_to_place_cmd', 'insert_page_break',
    'insert_section_break', 'insert_shape', 'insert_diagram_cmd',
    'insert_symbol_cmd', 'insert_table', 'insert_table_column_cmd', 'insert_table_row_cmd',
    'insert_text', 'insert_text_box', 'insert_toc_cmd', 'link_at_position', 'link_targets',
    'list_backspace_ladder', 'merge_cells_cmd', 'merge_duplicate_styles', 'move_anchored_image',
    'move_anchored_object_to_index', 'move_anchored_shape', 'move_table_block_cmd',
    'note_at_position', 'para_break_value', 'page_setup_at', 'pin_page_break_before_cmd',
    'remove_block_object', 'remove_bookmark_cmd', 'remove_content_control',
    'remove_inline_equation_cmd', 'rename_bookmark_cmd', 'rename_named_style',
    'reorder_page_group_cmd', 'replace_back_and_insert', 'replace_field_result_cmd',
    'replace_sdt_block_span', 'replace_sdt_cell_content', 'replace_sdt_content',
    'resize_table_corner_cmd',
    'restore_paragraphs_cmd', 'sdt_at_position', 'sdt_stack_at_position', 'send_image_to_back',
    'send_shape_to_back', 'set_alignment', 'set_band_variant_enabled',
    'set_cell_text_direction_cmd', 'set_cell_v_align_cmd', 'set_cells_borders_cmd',
    'set_cells_shading_cmd', 'set_char_style', 'set_custom_block_data', 'set_default_style',
    'set_direction', 'set_equation_align_cmd', 'set_equation_scale_cmd', 'set_image_crop_cmd',
    'set_image_layer', 'set_image_props', 'set_link_cmd', 'set_para_props',
    'set_row_height_at_selection_cmd', 'set_row_height_cmd', 'set_row_props_cmd',
    'set_sdt_content', 'set_shape_layer', 'set_shape_props', 'set_tab_stops_cmd',
    'set_table_align_at_selection_cmd',
    'set_table_col_fractions_cmd', 'set_table_preferred_width_at_selection_cmd',
    'set_table_props_at_selection_cmd', 'set_table_width_and_mode_cmd',
    'set_table_width_mode_at_selection_cmd',
    'set_table_width_mode_cmd', 'set_toc_switches_cmd', 'split_paragraph',
    'style_instance_ranges', 'suggested_formula', 'table_at_selection', 'toggle_char_style',
    'toggle_highlight',
    'toggle_list', 'toggle_multilevel_list', 'toggle_para_flag', 'toggle_sdt_checkbox',
    'toggle_vertical_align',
    'ungroup_shape', 'unmerge_cell_cmd', 'update_chart_cmd', 'update_field_cmd',
    'update_diagram_cmd', 'update_style_to_selection',
    'update_toc_field_cmd', 'upsert_list_definition', 'upsert_named_style',
    'upsert_table_style', 'wrap_image_in_content_control',
]

