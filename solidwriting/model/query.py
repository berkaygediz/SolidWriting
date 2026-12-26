# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Document query API - a read-only traversal layer over the flat ``Document``."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Final, Literal

from unified_libs.unicode_text.utf16 import u16_offset, u16_slice

from solidwriting.model.document import (
    BAND_CONTAINERS,
    BandContainer,
    Block,
    BookmarkRange,
    Document,
    FieldDef,
    ImageBlock,
    NoteBlock,
    Paragraph,
    Run,
    TableBlock,
    TableCell,
)
from solidwriting.model.lists import ListDefinition, marker_text
from solidwriting.model.ops import Container
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.sdt import SdtProps, SdtType, full_sdt_chain
from solidwriting.model.sections import ResolvedSection, band_attr, resolve_sections
from solidwriting.model.stylesheet import NamedStyle
from solidwriting.model.text import text_of_runs

__all__ = [
    "CellRef",
    "BlockContext",
    "BlockVisitor",
    "WalkOptions",
    "walk",
    "text_of_cell",
    "RunContext",
    "RunVisitor",
    "walk_runs",
    "text_of",
    "get_paragraphs",
    "get_tables",
    "get_images",
    "ParagraphMatch",
    "find_paragraphs",
    "get_block_by_id",
    "get_paragraph_by_id",
    "get_table_by_id",
    "get_image_by_id",
    "get_sections",
    "SdtMatch",
    "SdtNode",
    "get_sdt",
    "get_sdts",
    "get_sdts_by_tag",
    "get_sdts_by_alias",
    "get_sdt_nodes",
    "get_sdt_roots",
    "get_sdt_children",
    "get_sdt_ancestors",
    "get_sdt_descendants",
    "get_sdt_blocks",
    "sdt_text",
    "SdtValue",
    "get_sdt_value",
    "get_field",
    "get_fields",
    "get_fields_by_name",
    "get_field_blocks",
    "BookmarkEntry",
    "get_bookmark",
    "get_bookmarks",
    "NoteStory",
    "get_footnotes",
    "get_endnotes",
    "ListItem",
    "get_list_items",
    "get_styles",
    "get_style_by_id",
    "block_path",
    "range_text",
    "position_of_text",
]


@dataclass(frozen=True, slots=True)
class CellRef:

    table_id: str
    row: int
    col: int


@dataclass(frozen=True, slots=True)
class NoteRef:

    kind: Literal["footnote", "endnote"]
    id: str


@dataclass(frozen=True, slots=True)
class BlockContext:
    """Where a block sits in its story.

    ``cell`` and ``note`` are set when the block is nested below the top level.
    """

    # The top-level story this block belongs to (body or a header/footer band).
    # Note bodies report "body" and set ``note`` instead.
    container: Container
    # Set when the block lives inside a table cell (INNERMOST cell if nested).
    cell: CellRef | None = None
    # The full cell ancestry outer→inner, present ONLY for a block nested in a
    # TABLE-WITHIN-A-CELL (≥2 levels deep) - so single-cell blocks keep the simple
    # `{container, cell}` shape. Use this to answer "which outer table/cell".
    cell_path: tuple[CellRef, ...] | None = None
    # Set when the block belongs to a footnote/endnote body.
    note: NoteRef | None = None


BlockVisitor = Callable[[Block, BlockContext], None]


@dataclass(frozen=True, slots=True)
class WalkOptions:

    # Header/footer band stories on ``doc.section``.
    bands: bool | None = None
    # Footnote/endnote bodies.
    notes: bool | None = None
    # Descend into table cells (and any tables nested within them).
    cells: bool | None = None


@dataclass(frozen=True, slots=True)
class _ResolvedWalkOptions:

    bands: bool
    notes: bool
    cells: bool


def _resolve_options(options: WalkOptions | None) -> _ResolvedWalkOptions:
    if options is None:
        return _ResolvedWalkOptions(bands=True, notes=True, cells=True)
    return _ResolvedWalkOptions(
        bands=options.bands if options.bands is not None else True,
        notes=options.notes if options.notes is not None else True,
        cells=options.cells if options.cells is not None else True,
    )


_BAND_ATTRS: Final[tuple[tuple[BandContainer, str], ...]] = tuple(
    (band, band_attr(band)) for band in BAND_CONTAINERS
)


def _walk_story(
    blocks: Sequence[Block],
    ctx: BlockContext,
    opts: _ResolvedWalkOptions,
    visit: BlockVisitor,
    cell_stack: Sequence[CellRef] = (),
) -> None:
    for block in blocks:
        visit(block, ctx)
        if opts.cells and isinstance(block, TableBlock):
            for row_index, row in enumerate(block.rows):
                for col_index, table_cell in enumerate(row.cells):
                    ref = CellRef(table_id=block.id, row=row_index, col=col_index)
                    stack = (*cell_stack, ref)
                    # Spread ctx so a table nested in a note body keeps its `note`
                    # membership. `cell_path` is attached only when nested ≥2 deep,
                    # so single-cell blocks keep the historical `{container, cell}`
                    # shape.
                    child_ctx = replace(ctx, cell=ref)
                    if len(stack) >= 2:
                        child_ctx = replace(child_ctx, cell_path=stack)
                    _walk_story(table_cell.blocks, child_ctx, opts, visit, stack)


def walk(
    doc: Document,
    visit: BlockVisitor,
    options: WalkOptions | None = None,
) -> None:
    """
    Visit every block in the document, descending (by default) into table cells,
    header/footer bands, and note bodies. The single traversal primitive the rest
    of this module builds on.
    """
    opts = _resolve_options(options)
    _walk_story(doc.blocks, BlockContext(container="body"), opts, visit)
    if opts.bands:
        for band, attr in _BAND_ATTRS:
            # `if (blocks)` - any array (even empty) skips nothing; only absent
            # (None) stories are skipped.
            blocks = getattr(doc.section, attr)
            if blocks is not None:
                _walk_story(blocks, BlockContext(container=band), opts, visit)
        # Bands can also be attached to an EARLIER section via its section-break
        # paragraph's props (see effectiveSection); those stories live nowhere
        # else, so visit any explicitly present here. Absent props inherit
        # doc.section, already visited above - so this never double-counts.
        for block in doc.blocks:
            if not isinstance(block, Paragraph) or block.style.section_break is None:
                continue
            props = block.style.section_break.props
            for band, attr in _BAND_ATTRS:
                blocks = getattr(props, attr)
                if blocks is not None:
                    _walk_story(blocks, BlockContext(container=band), opts, visit)
    if opts.notes:
        for note_id, paras in (doc.footnotes or {}).items():
            _walk_story(
                paras,
                BlockContext(container="body", note=NoteRef(kind="footnote", id=note_id)),
                opts,
                visit,
            )
        for note_id, paras in (doc.endnotes or {}).items():
            _walk_story(
                paras,
                BlockContext(container="body", note=NoteRef(kind="endnote", id=note_id)),
                opts,
                visit,
            )


def text_of_cell(cell: TableCell) -> str:
    """
    A table cell's text - its blocks' text joined by newlines, empties dropped.
    The single definition of cell-text joining (shared by ``text_of`` and the
    editor).
    """
    return "\n".join(t for t in (text_of(block) for block in cell.blocks) if t)


@dataclass(frozen=True, slots=True)
class RunContext(BlockContext):

    # The paragraph the run belongs to (kw_only: a required field cannot follow
    # the defaulted BlockContext fields positionally).
    block: Paragraph = field(kw_only=True)
    # Index of the run within its paragraph.
    run_index: int = field(kw_only=True)
    # Block and run control ids, outer to inner; empty when none.
    sdt_chain: tuple[str, ...] = field(kw_only=True)


RunVisitor = Callable[[Run, RunContext], None]


def walk_runs(
    doc: Document,
    visit: RunVisitor,
    options: WalkOptions | None = None,
) -> None:
    """
    Visit every run in the document (only paragraphs have runs), in reading
    order, with its paragraph context and full sdt chain. The run-level companion
    to ``walk`` - the primitive behind inline content-control / field / bookmark
    text resolution. Descends into the same stories as ``walk``.
    """

    def visit_block(block: Block, ctx: BlockContext) -> None:
        if not isinstance(block, Paragraph):
            return
        for run_index, run in enumerate(block.runs):
            visit(
                run,
                RunContext(
                    container=ctx.container,
                    cell=ctx.cell,
                    cell_path=ctx.cell_path,
                    note=ctx.note,
                    block=block,
                    run_index=run_index,
                    sdt_chain=full_sdt_chain(block, run.style),
                ),
            )

    walk(doc, visit_block, options)


def text_of(block: Block) -> str:
    """
    The plain text of a block. Tables join cells with tabs and rows with
    newlines; images and equations have no text.
    """
    if isinstance(block, Paragraph):
        return text_of_runs(block.runs)
    if isinstance(block, TableBlock):
        # Preserve paragraph boundaries inside a cell (newline), columns with
        # tabs, rows with newlines. Empty blocks (images/equations) drop out so
        # they don't inject blank lines.
        return "\n".join(
            "\t".join(text_of_cell(cell) for cell in row.cells) for row in block.rows
        )
    return ""


def get_paragraphs(
    doc: Document,
    options: WalkOptions | None = None,
) -> tuple[Paragraph, ...]:
    out: list[Paragraph] = []

    def visit(b: Block, _ctx: BlockContext) -> None:
        if isinstance(b, Paragraph):
            out.append(b)

    walk(doc, visit, options)
    return tuple(out)


def get_tables(doc: Document, options: WalkOptions | None = None) -> tuple[TableBlock, ...]:
    out: list[TableBlock] = []

    def visit(b: Block, _ctx: BlockContext) -> None:
        if isinstance(b, TableBlock):
            out.append(b)

    walk(doc, visit, options)
    return tuple(out)


def get_images(doc: Document, options: WalkOptions | None = None) -> tuple[ImageBlock, ...]:
    out: list[ImageBlock] = []

    def visit(b: Block, _ctx: BlockContext) -> None:
        if isinstance(b, ImageBlock):
            out.append(b)

    walk(doc, visit, options)
    return tuple(out)


@dataclass(frozen=True, slots=True)
class ParagraphMatch:

    paragraph: Paragraph
    # The paragraph's concatenated run text (what was tested).
    text: str
    context: BlockContext


def find_paragraphs(
    doc: Document,
    pattern: str | re.Pattern[str],
    options: WalkOptions | None = None,
) -> tuple[ParagraphMatch, ...]:
    """Find paragraphs whose text matches. A string matches by substring; a RegExp
    is tested against the whole paragraph text."""

    def matches(text: str) -> bool:
        if isinstance(pattern, str):
            return pattern in text
        return pattern.search(text) is not None

    out: list[ParagraphMatch] = []

    def visit(block: Block, context: BlockContext) -> None:
        if not isinstance(block, Paragraph):
            return
        text = text_of_runs(block.runs)
        if matches(text):
            out.append(ParagraphMatch(paragraph=block, text=text, context=context))

    walk(doc, visit, options)
    return tuple(out)


def get_block_by_id(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> Block | None:
    found: Block | None = None

    def visit(b: Block, _ctx: BlockContext) -> None:
        nonlocal found
        if found is None and b.id == id:
            found = b

    walk(doc, visit, options)
    return found


def get_paragraph_by_id(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> Paragraph | None:
    b = get_block_by_id(doc, id, options)
    return b if isinstance(b, Paragraph) else None


def get_table_by_id(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> TableBlock | None:
    b = get_block_by_id(doc, id, options)
    return b if isinstance(b, TableBlock) else None


def get_image_by_id(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> ImageBlock | None:
    b = get_block_by_id(doc, id, options)
    return b if isinstance(b, ImageBlock) else None


def get_sections(doc: Document) -> tuple[ResolvedSection, ...]:
    """
    Enumerate the document's sections (page size, margins, columns, header/footer
    distances…) with the top-level block range each one covers. A single-section
    document returns one entry. Thin friendly alias over ``resolveSections``.
    """
    return resolve_sections(doc)


# ---------------------------------------------------------------------------
# Content controls (OOXML w:sdt) - the primary templating surface.
# Properties for every control live in `doc.sdts` keyed by id. Membership is an
# ORDERED ANCESTRY PATH (outer→inner): block-level controls put their ids on
# Block-level controls live on the block, inline controls on the run style; a run's full enclosing
# chain is the block path followed by the run path. Because membership is a path,
# controls NEST - these helpers expose both the flat list (by id/tag/alias) and
# the nesting tree (roots/children/ancestors/descendants), plus the wrapped
# blocks and text.


@dataclass(frozen=True, slots=True)
class SdtMatch:

    id: str
    props: SdtProps


@dataclass(frozen=True, slots=True)
class SdtNode(SdtMatch):

    # The control DIRECTLY wrapping this one, or None for a top-level control
    # (kw_only: a defaulted field may not precede the required ones positionally).
    parent_id: str | None = field(default=None, kw_only=True)
    # Direct child controls, in first-appearance order.
    child_ids: tuple[str, ...]
    # Full ancestry outer→inner ENDING at this id (`[this]` for a root).
    path: tuple[str, ...]
    # Nesting depth: 0 for a root, 1 for its children… (== `path.length - 1`).
    depth: int


def get_sdt(doc: Document, id: str) -> SdtProps | None:
    return (doc.sdts or {}).get(id)


def get_sdts(doc: Document) -> tuple[SdtMatch, ...]:
    """Return every declared content control in insertion order.

    Insertion order is close to, but not guaranteed to be, reading order.
    """
    return tuple(SdtMatch(id=sdt_id, props=props) for sdt_id, props in (doc.sdts or {}).items())


def get_sdts_by_tag(doc: Document, tag: str) -> tuple[SdtMatch, ...]:
    return tuple(s for s in get_sdts(doc) if s.props.tag == tag)


def get_sdts_by_alias(doc: Document, alias: str) -> tuple[SdtMatch, ...]:
    return tuple(s for s in get_sdts(doc) if s.props.alias == alias)


def _sdt_relations(doc: Document) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Return the parent map and child lists derived from every control path."""
    parent_of: dict[str, str] = {}
    children_of: dict[str, list[str]] = {}
    seen_edge: set[tuple[str, str]] = set()

    def record(path: tuple[str, ...] | None) -> None:
        if path is None or len(path) < 2:
            return
        for i in range(1, len(path)):
            parent, child = path[i - 1], path[i]
            if child not in parent_of:
                parent_of[child] = parent
            edge = (parent, child)
            if edge in seen_edge:
                continue
            seen_edge.add(edge)
            children_of.setdefault(parent, []).append(child)

    def visit(block: Block, _ctx: BlockContext) -> None:
        record(block.sdt_path)
        if isinstance(block, Paragraph):
            for run in block.runs:
                record(full_sdt_chain(block, run.style))

    walk(doc, visit)
    return parent_of, children_of


def _sdt_node_map(doc: Document) -> dict[str, SdtNode]:
    """Build the control node map from the membership paths.

    Path ids missing from ``doc.sdts`` are ignored.
    """
    sdts = doc.sdts or {}

    def has(sdt_id: str) -> bool:
        return sdt_id in sdts

    parent_of, children_of = _sdt_relations(doc)

    def path_of(sdt_id: str) -> tuple[str, ...]:
        # Ancestry via parent walk, cycle-guarded; stop at the first parent not
        # declared.
        chain = [sdt_id]
        seen = {sdt_id}
        current = parent_of.get(sdt_id)
        while current is not None and has(current) and current not in seen:
            chain.insert(0, current)
            seen.add(current)
            current = parent_of.get(current)
        return tuple(chain)

    nodes: dict[str, SdtNode] = {}
    for sdt_id, props in sdts.items():
        raw_parent = parent_of.get(sdt_id)
        parent_id = raw_parent if raw_parent is not None and has(raw_parent) else None
        child_ids = tuple(c for c in children_of.get(sdt_id, ()) if has(c))
        path = path_of(sdt_id)
        nodes[sdt_id] = SdtNode(
            id=sdt_id,
            props=props,
            parent_id=parent_id,
            child_ids=child_ids,
            path=path,
            depth=len(path) - 1,
        )
    return nodes


def get_sdt_nodes(doc: Document) -> tuple[SdtNode, ...]:
    return tuple(_sdt_node_map(doc).values())


def get_sdt_roots(doc: Document) -> tuple[SdtNode, ...]:
    return tuple(n for n in get_sdt_nodes(doc) if n.parent_id is None)


def get_sdt_children(doc: Document, id: str) -> tuple[SdtNode, ...]:
    nodes = _sdt_node_map(doc)
    self_node = nodes.get(id)
    if self_node is None:
        return ()
    return tuple(nodes[c] for c in self_node.child_ids if c in nodes)


def get_sdt_ancestors(doc: Document, id: str) -> tuple[SdtNode, ...]:
    """Return the control's ancestors from the root down, excluding ``id`` itself."""
    nodes = _sdt_node_map(doc)
    self_node = nodes.get(id)
    if self_node is None:
        return ()
    return tuple(nodes[a] for a in self_node.path[:-1] if a in nodes)


def get_sdt_descendants(doc: Document, id: str) -> tuple[SdtNode, ...]:
    nodes = _sdt_node_map(doc)
    out: list[SdtNode] = []

    def visit(sdt_id: str) -> None:
        holder = nodes.get(sdt_id)
        child_ids = holder.child_ids if holder is not None else ()
        for child in child_ids:
            node = nodes.get(child)
            if node is None:
                continue
            out.append(node)
            visit(child)

    if id in nodes:
        visit(id)
    return tuple(out)


def get_sdt_blocks(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> tuple[Block, ...]:
    """
    The blocks a block-level control wraps (their ``sdt_path`` includes ``id``).
    Empty for a purely inline control (its content is runs - see ``sdt_text``).
    Blocks wrapped by controls NESTED under ``id`` are included too, since
    membership is by path containment.
    """
    out: list[Block] = []

    def visit(b: Block, _ctx: BlockContext) -> None:
        if b.sdt_path is not None and id in b.sdt_path:
            out.append(b)

    walk(doc, visit, options)
    return tuple(out)


def sdt_text(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> str:
    """
    The plain text a control encloses. Covers block-level membership (whole
    blocks whose ``sdt_path`` includes ``id``) and inline membership (the matching
    runs of a paragraph whose ``style.sdt_path`` includes ``id``). Text inside
    NESTED controls is naturally included (membership is by path containment).
    Blocks join with newlines.
    """
    parts: list[str] = []

    def visit(b: Block, _ctx: BlockContext) -> None:
        if b.sdt_path is not None and id in b.sdt_path:
            t = text_of(b)
            if t:
                parts.append(t)
            return
        if isinstance(b, Paragraph):
            runs = tuple(
                r for r in b.runs if r.style.sdt_path is not None and id in r.style.sdt_path
            )
            if runs:
                parts.append(text_of_runs(runs))

    walk(doc, visit, options)
    return "\n".join(parts)


@dataclass(frozen=True, slots=True)
class SdtValue:

    type: SdtType
    text: str
    checked: bool | None = None
    selected: str | None = None


def get_sdt_value(doc: Document, id: str) -> SdtValue | None:
    """
    A control's value, read in the shape its ``type`` implies. ``text`` is always
    the enclosed text; ``checked`` is set for checkboxes; ``selected`` is set for
    dropDown/comboBox - the VALUE of the listItem whose display matches the
    current text. When nothing matches, a combo box (free text) reports the raw
    text, while a dropdown (a closed option set) leaves ``selected`` unset
    (None). None when the control does not exist.
    """
    props = (doc.sdts or {}).get(id)
    if props is None:
        return None
    value = SdtValue(type=props.type, text=sdt_text(doc, id))
    if props.type == "checkbox":
        checked = props.checked if props.checked is not None else False
        value = replace(value, checked=checked)
    if props.type == "dropDown" or props.type == "comboBox":
        match = next((i for i in props.list_items or () if i.display == value.text), None)
        # A dropdown is a closed set: an unmatched value is not a valid selection,
        # so leave it unset. A combo box accepts free text, so echo the raw text.
        if match is not None:
            value = replace(value, selected=match.value)
        elif props.type == "comboBox":
            value = replace(value, selected=value.text)
    return value


# ---------------------------------------------------------------------------
# Fields (OOXML complex fields) - definitions live in `doc.fields`; the result
# region is the blocks (or runs) carrying the id as `field_id`.


def get_field(doc: Document, id: str) -> FieldDef | None:
    return (doc.fields or {}).get(id)


def get_fields(doc: Document) -> tuple[FieldDef, ...]:
    return tuple((doc.fields or {}).values())


def get_fields_by_name(doc: Document, name: str) -> tuple[FieldDef, ...]:
    want = name.upper()
    return tuple(f for f in get_fields(doc) if f.name.upper() == want)


def get_field_blocks(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> tuple[Block, ...]:
    """
    The blocks forming a region field's result (their ``field_id`` == id). Empty
    for a purely inline field (its result is runs, not blocks).
    """
    out: list[Block] = []

    def visit(b: Block, _ctx: BlockContext) -> None:
        if b.field_id == id:
            out.append(b)

    walk(doc, visit, options)
    return tuple(out)


# ---------------------------------------------------------------------------
# Bookmarks - name → character range (may span paragraphs).


@dataclass(frozen=True, slots=True)
class BookmarkEntry:

    name: str
    range: BookmarkRange


def get_bookmark(doc: Document, name: str) -> BookmarkRange | None:
    return (doc.bookmarks or {}).get(name)


def get_bookmarks(doc: Document) -> tuple[BookmarkEntry, ...]:
    return tuple(
        BookmarkEntry(name=name, range=r) for name, r in (doc.bookmarks or {}).items()
    )


# ---------------------------------------------------------------------------
# Footnote / endnote stories, keyed by their reference id.


@dataclass(frozen=True, slots=True)
class NoteStory:

    id: str
    paragraphs: tuple[Paragraph, ...]
    blocks: tuple[NoteBlock, ...] = ()

    def __post_init__(self) -> None:
        if not self.blocks:
            object.__setattr__(self, "blocks", self.paragraphs)


def get_footnotes(doc: Document) -> tuple[NoteStory, ...]:
    return tuple(
        NoteStory(id=i, paragraphs=tuple(b for b in p if isinstance(b, Paragraph)), blocks=p)
        for i, p in (doc.footnotes or {}).items()
    )


def get_endnotes(doc: Document) -> tuple[NoteStory, ...]:
    return tuple(
        NoteStory(id=i, paragraphs=tuple(b for b in p if isinstance(b, Paragraph)), blocks=p)
        for i, p in (doc.endnotes or {}).items()
    )


# ---------------------------------------------------------------------------
# List items - the paragraphs bound to one list definition, in body reading
# order, each with its resolved marker. Mirrors the layout engine's numbering
# pass (per-level counters; incrementing a level resets deeper ones) but purely.
# Counting runs over the BODY (incl. table cells) only - exactly like the engine.


@dataclass(frozen=True, slots=True)
class ListItem:

    paragraph: Paragraph
    # 0-based list level (OOXML w:ilvl).
    level: int
    # Resolved marker text ("1.", "a.", "•", …); "" for an unknown list.
    marker: str
    context: BlockContext


def _filled_counters(defn: ListDefinition, stack: Sequence[int | None]) -> tuple[int, ...]:
    """
    ``marker_text`` as the counter, then the reference level start, then 1;
    Python lists have no holes and :func:`solidwriting.model.lists.marker_text`
    has no ``None`` concept, so pre-fill each hole with that fallback."""
    out: list[int] = []
    for i, value in enumerate(stack):
        if value is None:
            index = min(i, len(defn.levels) - 1)
            out.append(defn.levels[index].start if defn.levels and index >= 0 else 1)
        else:
            out.append(value)
    return tuple(out)


def get_list_items(doc: Document, list_id: str) -> tuple[ListItem, ...]:
    defn: ListDefinition | None = (doc.lists or {}).get(list_id)
    stack: list[int | None] = []
    out: list[ListItem] = []

    def visit(block: Block, context: BlockContext) -> None:
        if not isinstance(block, Paragraph):
            return
        ref = block.style.list
        if ref is None or ref.list_id != list_id:
            return
        lvl = None
        if defn is not None and defn.levels:
            index = min(ref.level, len(defn.levels) - 1)
            lvl = defn.levels[index] if index >= 0 else None
        prev = stack[ref.level] if ref.level < len(stack) else None
        default = (lvl.start if lvl is not None else 1) - 1
        while len(stack) <= ref.level:
            stack.append(None)
        stack[ref.level] = (default if prev is None else prev) + 1
        del stack[ref.level + 1 :]  # stack.length = ref.level + 1 → deeper counters reset
        marker = (
            marker_text(defn, ref.level, _filled_counters(defn, stack))
            if defn is not None
            else ""
        )
        out.append(ListItem(paragraph=block, level=ref.level, marker=marker, context=context))

    walk(doc, visit, WalkOptions(bands=False, notes=False))
    return tuple(out)


# ---------------------------------------------------------------------------
# Stylesheet enumeration (OOXML's style gallery).


def get_styles(doc: Document) -> tuple[NamedStyle, ...]:
    return doc.stylesheet.styles if doc.stylesheet is not None else ()


def get_style_by_id(doc: Document, style_id: str) -> NamedStyle | None:
    if doc.stylesheet is None:
        return None
    return next((s for s in doc.stylesheet.styles if s.id == style_id), None)


# ---------------------------------------------------------------------------
# "Where is this block?" - the resolved container/cell/note context of a block
# by id, for a nested block. None when no block carries the id.


def block_path(
    doc: Document,
    id: str,
    options: WalkOptions | None = None,
) -> BlockContext | None:
    found: BlockContext | None = None

    def visit(b: Block, ctx: BlockContext) -> None:
        nonlocal found
        if found is None and b.id == id:
            found = ctx

    walk(doc, visit, options)
    return found


# ---------------------------------------------------------------------------
# Range / text addressing. Offsets are UTF-16 code-unit indices into a block's
# text (a paragraph's concatenated run text; a table's `textOf`).


def _block_text(block: Block) -> str:
    return text_of_runs(block.runs) if isinstance(block, Paragraph) else text_of(block)


def range_text(doc: Document, selection: DocSelection) -> str:
    """
    The text covered by a selection. A collapsed or single-block selection slices
    that block's text (works in any story). A multi-block selection is supported
    across TOP-LEVEL BODY blocks - first/last blocks sliced at the caret, whole
    blocks between, joined by newlines; it returns "" if an endpoint is not a
    top-level body block. Endpoints are ordered automatically, so anchor/focus
    direction does not matter. Offsets are UTF-16 code units (``u16_slice``).
    """
    anchor, focus = selection.anchor, selection.focus
    if anchor.block_id == focus.block_id:
        b = get_block_by_id(doc, anchor.block_id)
        if b is None:
            return ""
        lo = min(anchor.offset, focus.offset)
        hi = max(anchor.offset, focus.offset)
        return u16_slice(_block_text(b), lo, hi)
    index = {block.id: i for i, block in enumerate(doc.blocks)}
    ai = index.get(anchor.block_id)
    fi = index.get(focus.block_id)
    if ai is None or fi is None:
        return ""
    start, end, si, ei = (anchor, focus, ai, fi) if ai <= fi else (focus, anchor, fi, ai)
    parts: list[str] = []
    for i in range(si, ei + 1):
        full = _block_text(doc.blocks[i])
        if i == si:
            parts.append(u16_slice(full, start.offset))
        elif i == ei:
            parts.append(u16_slice(full, 0, end.offset))
        else:
            parts.append(full)
    return "\n".join(parts)


def position_of_text(
    doc: Document,
    needle: str,
    options: WalkOptions | None = None,
) -> DocPosition | None:
    found: DocPosition | None = None

    def visit(b: Block, _ctx: BlockContext) -> None:
        nonlocal found
        if found is not None or not isinstance(b, Paragraph):
            return
        text = text_of_runs(b.runs)
        at = text.find(needle)
        if at >= 0:
            found = DocPosition(block_id=b.id, offset=u16_offset(text, at))

    walk(doc, visit, options)
    return found
