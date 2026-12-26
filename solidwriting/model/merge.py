# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Concatenate a SOURCE document's content after a DESTINATION's in the pure model: destination
ids are left untouched (caller-held ids stay valid) and every SOURCE id is remapped, so the
two documents can't collide or alias - the headless equivalent of OOXML's "insert file at
end", including its style import."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import Field, dataclass, replace
from typing import Any, ClassVar, Literal, Protocol, cast

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    BAND_CONTAINERS,
    Block,
    BookmarkRange,
    CharStyle,
    CommentDef,
    CustomBlock,
    Document,
    EquationBlock,
    FieldDef,
    FieldSpecIf,
    ImageBlock,
    NoteBlock,
    Paragraph,
    ParaStyle,
    RevisionDef,
    Run,
    SectionBreak,
    SectionBreakType,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ids import fresh_id
from solidwriting.model.lists import ListDefinition
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtProps, norm_sdt_path
from solidwriting.model.sections import band_attr
from solidwriting.model.stylesheet import Stylesheet
from solidwriting.model.table_styles import TableStyle

__all__ = [
    "StyleMergeMode",
    "MergeSectionBreak",
    "MergeOptions",
    "MergeIdMap",
    "MergeWarning",
    "MergeResult",
    "Reconciled",
    "reconcile_source",
    "fold_registries",
    "merge_documents",
    "merge_all",
]

StyleMergeMode = Literal["useDestination", "keepSource"]

MergeSectionBreak = Literal["nextPage", "evenPage", "oddPage", "continuous", "none"]


@dataclass(frozen=True, slots=True)
class MergeOptions:

    # How to reconcile named/table styles colliding with the destination.
    styles: StyleMergeMode | None = None
    section_break: MergeSectionBreak | None = None
    # Rename a source bookmark whose name already exists instead of dropping it.
    rename_bookmarks_on_collision: bool | None = None


@dataclass(frozen=True, slots=True)
class MergeIdMap:

    blocks: dict[str, str]
    styles: dict[str, str]
    lists: dict[str, str]
    table_styles: dict[str, str]
    sdts: dict[str, str]
    fields: dict[str, str]
    footnotes: dict[str, str]
    endnotes: dict[str, str]
    bookmarks: dict[str, str]

    def __post_init__(self) -> None:
        # Record fields: copy-on-construct, then treat as immutable (style contract 4).
        for name in (
            "blocks",
            "styles",
            "lists",
            "table_styles",
            "sdts",
            "fields",
            "footnotes",
            "endnotes",
            "bookmarks",
        ):
            object.__setattr__(self, name, dict(getattr(self, name)))


@dataclass(frozen=True, slots=True)
class MergeWarning:

    code: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class MergeResult:

    doc: Document
    id_map: MergeIdMap
    warnings: tuple[MergeWarning, ...]


# ---------------------------------------------------------------------------


def _unique_key(base: str, taken: set[str]) -> str:
    if base not in taken:
        return base
    n = 2
    while f"{base}__{n}" in taken:
        n += 1
    return f"{base}__{n}"


def _remap(map_: Mapping[str, str], id: str) -> str:
    return map_.get(id, id)


@dataclass(frozen=True, slots=True)
class _Ctx:

    blocks: Mapping[str, str]
    styles: Mapping[str, str]
    lists: Mapping[str, str]
    table_styles: Mapping[str, str]
    sdts: Mapping[str, str]
    fields: Mapping[str, str]
    footnotes: Mapping[str, str]
    endnotes: Mapping[str, str]


# ---- id collection (pass A) ------------------------------------------------


def _collect_block_ids(blocks: Sequence[Block], into: dict[str, str]) -> None:
    for b in blocks:
        into[b.id] = fresh_id()
        if isinstance(b, TableBlock):
            for row in b.rows:
                for cell in row.cells:
                    _collect_block_ids(cell.blocks, into)
        elif isinstance(b, Paragraph) and b.style.section_break is not None:
            for key in BAND_CONTAINERS:
                band = getattr(b.style.section_break.props, band_attr(key))
                if band:
                    _collect_block_ids(band, into)


# ---- content cloning (pass B) ----------------------------------------------


def _clone_char(style: CharStyle, ctx: _Ctx) -> CharStyle:
    return replace(
        style,
        sdt_path=_remap_path(style.sdt_path, ctx.sdts),
        field_id=_remap(ctx.fields, style.field_id) if style.field_id else style.field_id,
        footnote_ref=(
            _remap(ctx.footnotes, style.footnote_ref) if style.footnote_ref else style.footnote_ref
        ),
        endnote_ref=(
            _remap(ctx.endnotes, style.endnote_ref) if style.endnote_ref else style.endnote_ref
        ),
        char_style_id=(
            _remap(ctx.styles, style.char_style_id) if style.char_style_id else style.char_style_id
        ),
    )


def _clone_run(run: Run, ctx: _Ctx) -> Run:
    return Run(text=run.text, style=_clone_char(run.style, ctx))


def _clone_para_style(style: ParaStyle, ctx: _Ctx) -> ParaStyle:
    kwargs: dict[str, Any] = {}
    if style.named_style:
        kwargs["named_style"] = _remap(ctx.styles, style.named_style)
    if style.list is not None:
        kwargs["list"] = replace(style.list, list_id=_remap(ctx.lists, style.list.list_id))
    if style.toc_entry is not None:
        kwargs["toc_entry"] = replace(
            style.toc_entry, target_id=_remap(ctx.blocks, style.toc_entry.target_id)
        )
    if style.section_break is not None:
        kwargs["section_break"] = SectionBreak(
            type=style.section_break.type,
            props=_clone_section_patch(style.section_break.props, ctx),
        )
    return replace(style, **kwargs)


def _clone_section_patch(patch: SectionPatch, ctx: _Ctx) -> SectionPatch:
    kwargs: dict[str, Any] = {}
    for key in BAND_CONTAINERS:
        band = getattr(patch, band_attr(key))
        if band is not None:
            kwargs[band_attr(key)] = tuple(_clone_block(b, ctx) for b in band)
    return replace(patch, **kwargs)


def _remap_path(path: tuple[str, ...] | None, map_: Mapping[str, str]) -> tuple[str, ...] | None:
    return norm_sdt_path(tuple(_remap(map_, i) for i in path)) if path is not None else None


def _clone_cell(cell: TableCell, ctx: _Ctx) -> TableCell:
    return replace(
        cell,
        id=fresh_id(),
        blocks=tuple(_clone_block(b, ctx) for b in cell.blocks),
    )


def _clone_row(row: TableRow, ctx: _Ctx) -> TableRow:
    return replace(row, cells=tuple(_clone_cell(c, ctx) for c in row.cells))


def _clone_block(block: Block, ctx: _Ctx) -> Block:
    block_id = _remap(ctx.blocks, block.id)
    if isinstance(block, Paragraph):
        return replace(
            block,
            id=block_id,
            runs=tuple(_clone_run(r, ctx) for r in block.runs),
            style=_clone_para_style(block.style, ctx),
            field_id=_remap(ctx.fields, block.field_id) if block.field_id else block.field_id,
            sdt_path=_remap_path(block.sdt_path, ctx.sdts),
        )
    if isinstance(block, ImageBlock):
        # src + media_id (content-addressed) unchanged.
        return replace(
            block,
            id=block_id,
            field_id=_remap(ctx.fields, block.field_id) if block.field_id else block.field_id,
            sdt_path=_remap_path(block.sdt_path, ctx.sdts),
        )
    if isinstance(block, TableBlock):
        return replace(
            block,
            id=block_id,
            rows=tuple(_clone_row(r, ctx) for r in block.rows),
            style_id=_remap(ctx.table_styles, block.style_id) if block.style_id else block.style_id,
            field_id=_remap(ctx.fields, block.field_id) if block.field_id else block.field_id,
            sdt_path=_remap_path(block.sdt_path, ctx.sdts),
        )
    if isinstance(block, EquationBlock):
        # The equation AST is immutable - shared.
        return replace(
            block,
            id=block_id,
            field_id=_remap(ctx.fields, block.field_id) if block.field_id else block.field_id,
            sdt_path=_remap_path(block.sdt_path, ctx.sdts),
        )
    if isinstance(block, CustomBlock):
        # data is JSON-serializable by contract - deep-clone so the copy never
        # aliases the original payload.
        return replace(
            block,
            id=block_id,
            data=deepcopy(block.data),
            field_id=_remap(ctx.fields, block.field_id) if block.field_id else block.field_id,
            sdt_path=_remap_path(block.sdt_path, ctx.sdts),
        )
    if isinstance(block, ShapeBlock):
        # geometry/fill/stroke are immutable value objects - a shallow copy is safe.
        return replace(
            block,
            id=block_id,
            field_id=_remap(ctx.fields, block.field_id) if block.field_id else block.field_id,
            sdt_path=_remap_path(block.sdt_path, ctx.sdts),
        )
    raise AssertionError(f"unknown block kind: {block!r}")


def _clone_field(def_: FieldDef, new_id: str, ctx: _Ctx) -> FieldDef:
    spec = def_.spec
    if isinstance(spec, FieldSpecIf):
        spec = replace(
            spec,
            true_runs=tuple(_clone_run(r, ctx) for r in spec.true_runs),
            false_runs=tuple(_clone_run(r, ctx) for r in spec.false_runs),
        )
    return replace(def_, id=new_id, spec=spec)


def _clone_section(section: SectionProps, ctx: _Ctx) -> SectionProps:
    kwargs: dict[str, Any] = {}
    for key in BAND_CONTAINERS:
        band = getattr(section, band_attr(key))
        if band is not None:
            kwargs[band_attr(key)] = tuple(_clone_block(b, ctx) for b in band)
    return replace(section, **kwargs)


# ---- section seam ----------------------------------------------------------


def _section_props_to_patch(props: SectionProps) -> SectionPatch:
    """Build a section patch with every field set explicitly.

    Columns and all six bands are included; an empty band becomes an empty list.
    """
    return SectionPatch(
        page_width_px=props.page_width_px,
        page_height_px=props.page_height_px,
        margin_px=props.margin_px,
        # An absent columns value is an explicit null (it suppresses inherit).
        columns=props.columns,
        page_number_start=props.page_number_start,
        page_number_format=props.page_number_format,
        page_number_set=props.page_number_set,
        page_color_hex=props.page_color_hex,
        page_borders=props.page_borders,
        header_distance_px=props.header_distance_px,
        footer_distance_px=props.footer_distance_px,
        gutter_px=props.gutter_px,
        form_prot=props.form_prot,
        text_direction=props.text_direction,
        valign=props.valign,
        line_numbering=props.line_numbering,
        doc_grid=props.doc_grid,
        header=props.header if props.header is not None else (),
        footer=props.footer if props.footer is not None else (),
        header_first=props.header_first if props.header_first is not None else (),
        header_even=props.header_even if props.header_even is not None else (),
        footer_first=props.footer_first if props.footer_first is not None else (),
        footer_even=props.footer_even if props.footer_even is not None else (),
    )


def _seam_paragraph(dest_section: SectionProps, type_: SectionBreakType) -> Paragraph:
    return Paragraph(
        id=fresh_id(),
        revision=0,
        runs=(Run(text="", style=DEFAULT_CHAR_STYLE),),
        style=replace(
            DEFAULT_PARA_STYLE,
            section_break=SectionBreak(
                type=type_, props=_section_props_to_patch(dest_section)
            ),
        ),
    )


# ---- registry reconciliation (pass A) --------------------------------------


class _NamedEntity(Protocol):
    """
    Members are READ-ONLY (property form) plus the ``__dataclass_fields__``
    marker: the concrete implementors are frozen dataclasses, which mypy only
    accepts for read-only protocol members and for ``dataclasses.replace``'s
    ``DataclassInstance`` bound.
    """

    @property
    def id(self) -> str: ...

    @property
    def name(self) -> str: ...

    @property
    def based_on(self) -> str | None: ...

    __dataclass_fields__: ClassVar[dict[str, Field[Any]]]


def _merge_named_entities[ENT: _NamedEntity](
    dest: Sequence[ENT],
    source: Sequence[ENT],
    mode: StyleMergeMode,
    map_: dict[str, str],
    warnings: list[MergeWarning],
    warn_code: str,
) -> list[ENT]:
    out: list[ENT] = [replace(e) for e in dest]
    taken = {e.id for e in out}
    dest_id_by_name = {e.name: e.id for e in out}
    added: list[ENT] = []
    for e in source:
        if mode == "useDestination":
            dest_id = dest_id_by_name.get(e.name)
            if dest_id is not None:
                map_[e.id] = dest_id
                continue
        new_id = e.id
        if new_id in taken:
            new_id = _unique_key(e.id, taken)
            warnings.append(MergeWarning(code=warn_code, detail=f"{e.id} → {new_id}"))
        taken.add(new_id)
        map_[e.id] = new_id
        added.append(replace(e, id=new_id))
    # Second pass: every source id is in `map_` by now.
    for i, e in enumerate(added):
        if e.based_on is not None:
            added[i] = replace(e, based_on=_remap(map_, e.based_on))
    out.extend(added)
    return out


def _merge_stylesheets(
    dest: Stylesheet | None,
    source: Stylesheet | None,
    mode: StyleMergeMode,
    style_id_map: dict[str, str],
    warnings: list[MergeWarning],
) -> Stylesheet | None:
    if source is None:
        return dest
    styles = _merge_named_entities(
        dest.styles if dest is not None else (),
        source.styles,
        mode,
        style_id_map,
        warnings,
        "style-id-renamed",
    )
    return Stylesheet(
        styles=tuple(styles),
        default_style_id=(
            dest.default_style_id if dest is not None else source.default_style_id
        ),
    )


def _merge_table_styles(
    dest: Mapping[str, TableStyle] | None,
    source: Mapping[str, TableStyle] | None,
    mode: StyleMergeMode,
    map_: dict[str, str],
    warnings: list[MergeWarning],
) -> dict[str, TableStyle]:
    merged = _merge_named_entities(
        list((dest or {}).values()),
        list((source or {}).values()),
        mode,
        map_,
        warnings,
        "table-style-id-renamed",
    )
    return {t.id: t for t in merged}


def _merge_keyed(
    dest: Mapping[str, Any] | None,
    source: Mapping[str, Any] | None,
    map_: dict[str, str],
) -> dict[str, Any]:
    """
    ``map_`` - callers copy the source VALUES themselves)."""
    out = dict(dest or {})
    taken = set(out)
    for key in source or {}:
        new_key = key
        if new_key in taken:
            new_key = _unique_key(key, taken)
        taken.add(new_key)
        map_[key] = new_key
    return out


def _empty_id_map() -> MergeIdMap:
    return MergeIdMap(
        blocks={},
        styles={},
        lists={},
        table_styles={},
        sdts={},
        fields={},
        footnotes={},
        endnotes={},
        bookmarks={},
    )


@dataclass(frozen=True, slots=True)
class Reconciled:
    """The result of reconciling a source document against a destination.

    Shared by ``merge_documents`` (append) and ``replace_sdt_content`` (splice).
    """

    stylesheet: Stylesheet | None
    lists: dict[str, ListDefinition]
    table_styles: dict[str, TableStyle]
    sdts: dict[str, SdtProps]
    fields: dict[str, FieldDef]
    footnotes: dict[str, tuple[NoteBlock, ...]]
    endnotes: dict[str, tuple[NoteBlock, ...]]
    bookmarks: dict[str, BookmarkRange]
    # Package comments carried over from the source (positions remapped, ids
    # re-keyed on collision) - keyed by the same opaque id Document.comments uses.
    comments: dict[str, CommentDef]
    revisions: dict[str, RevisionDef]
    custom_xml_parts: tuple[tuple[str, str, str], ...]
    custom_xml_roots: tuple[tuple[str, str], ...]
    # The source's body blocks, cloned through the new id maps (ready to place).
    source_blocks: tuple[Block, ...]
    # The source's section, cloned through the new id maps.
    source_section: SectionProps
    id_map: MergeIdMap
    warnings: tuple[MergeWarning, ...]

    def __post_init__(self) -> None:
        # Record fields: copy-on-construct, then treat as immutable.
        for name in (
            "lists",
            "table_styles",
            "sdts",
            "fields",
            "footnotes",
            "endnotes",
            "bookmarks",
            "comments",
            "revisions",
        ):
            object.__setattr__(self, name, dict(getattr(self, name)))


def reconcile_source(
    dest: Document,
    source: Document,
    opts: MergeOptions | None = None,
) -> Reconciled:
    """Reconcile every registry and id space, then clone the source through the maps.

    Pure: reads both documents and mutates neither.
    """
    options = MergeOptions() if opts is None else opts
    mode: StyleMergeMode = options.styles if options.styles is not None else "useDestination"
    rename_bookmarks = (
        True
        if options.rename_bookmarks_on_collision is None
        else options.rename_bookmarks_on_collision
    )
    warnings: list[MergeWarning] = []
    custom_parts = {part[0]: part for part in dest.custom_xml_parts}
    conflicts = any(
        part[0] in custom_parts and custom_parts[part[0]] != part
        for part in source.custom_xml_parts
    )
    if conflicts:
        warnings.append(MergeWarning(
            code="custom-xml-source-dropped",
            detail="Source custom XML parts conflict with destination package paths.",
        ))
        custom_roots = dest.custom_xml_roots
    else:
        custom_parts.update((part[0], part) for part in source.custom_xml_parts)
        custom_roots = tuple(dict.fromkeys((*dest.custom_xml_roots, *source.custom_xml_roots)))

    # ---- Pass A: allocate every id space (keys only; content cloned in pass B) ----
    block_id_map: dict[str, str] = {}
    _collect_block_ids(source.blocks, block_id_map)
    for key in BAND_CONTAINERS:
        band = getattr(source.section, band_attr(key))
        if band:
            _collect_block_ids(band, block_id_map)
    for paras in (source.footnotes or {}).values():
        _collect_block_ids(paras, block_id_map)
    for paras in (source.endnotes or {}).values():
        _collect_block_ids(paras, block_id_map)

    style_id_map: dict[str, str] = {}
    stylesheet = _merge_stylesheets(
        dest.stylesheet, source.stylesheet, mode, style_id_map, warnings
    )

    list_id_map: dict[str, str] = {}
    merged_lists = _merge_keyed(dest.lists, source.lists, list_id_map)
    for old_id, new_id in list_id_map.items():
        source_list = (source.lists or {})[old_id]
        group = source_list.counter_group
        merged_lists[new_id] = replace(
            source_list,
            id=new_id,
            counter_group=list_id_map.get(group, group) if group is not None else None,
        )

    table_style_id_map: dict[str, str] = {}
    merged_table_styles = _merge_table_styles(
        dest.table_styles, source.table_styles, mode, table_style_id_map, warnings
    )

    sdt_id_map: dict[str, str] = {}
    merged_sdts = _merge_keyed(dest.sdts, source.sdts, sdt_id_map)
    for old_id, new_id in sdt_id_map.items():
        merged_sdts[new_id] = (source.sdts or {})[old_id]

    field_id_map: dict[str, str] = {}
    _merge_keyed(dest.fields, source.fields, field_id_map)  # keys only; bodies below

    footnote_id_map: dict[str, str] = {}
    merged_footnotes: dict[str, tuple[NoteBlock, ...]] = dict(dest.footnotes or {})
    _merge_keyed(dest.footnotes, source.footnotes, footnote_id_map)

    endnote_id_map: dict[str, str] = {}
    merged_endnotes: dict[str, tuple[NoteBlock, ...]] = dict(dest.endnotes or {})
    _merge_keyed(dest.endnotes, source.endnotes, endnote_id_map)

    ctx = _Ctx(
        blocks=block_id_map,
        styles=style_id_map,
        lists=list_id_map,
        table_styles=table_style_id_map,
        sdts=sdt_id_map,
        fields=field_id_map,
        footnotes=footnote_id_map,
        endnotes=endnote_id_map,
    )

    # ---- Pass B: clone content through the now-complete maps ----
    merged_fields: dict[str, FieldDef] = dict(dest.fields or {})
    for old_id, new_id in field_id_map.items():
        merged_fields[new_id] = _clone_field((source.fields or {})[old_id], new_id, ctx)

    for old_id, new_id in footnote_id_map.items():
        merged_footnotes[new_id] = tuple(
            cast(NoteBlock, _clone_block(p, ctx)) for p in (source.footnotes or {})[old_id]
        )
    for old_id, new_id in endnote_id_map.items():
        merged_endnotes[new_id] = tuple(
            cast(NoteBlock, _clone_block(p, ctx)) for p in (source.endnotes or {})[old_id]
        )

    def remap_pos(pos: DocPosition) -> DocPosition:
        return DocPosition(block_id=_remap(block_id_map, pos.block_id), offset=pos.offset)

    bookmark_name_map: dict[str, str] = {}
    merged_bookmarks: dict[str, BookmarkRange] = dict(dest.bookmarks or {})
    taken_bookmarks = set(merged_bookmarks)
    for name, rng in (source.bookmarks or {}).items():
        new_name = name
        if new_name in taken_bookmarks:
            if not rename_bookmarks:
                warnings.append(MergeWarning(code="bookmark-dropped", detail=name))
                continue
            new_name = _unique_key(name, taken_bookmarks)
            warnings.append(
                MergeWarning(code="bookmark-renamed", detail=f"{name} → {new_name}")
            )
        taken_bookmarks.add(new_name)
        bookmark_name_map[name] = new_name
        merged_bookmarks[new_name] = BookmarkRange(
            start=remap_pos(rng.start), end=remap_pos(rng.end)
        )

    # Package comments keep their author/date/body verbatim; only the ANCHORS
    # follow the source blocks into their new ids, and the (opaque) comment key
    # is re-keyed on collision so an appended document can't shadow a resident
    # one.
    merged_comments: dict[str, CommentDef] = dict(dest.comments or {})
    taken_comments = set(merged_comments)
    for cid, comment in (source.comments or {}).items():
        new_cid = cid if cid not in taken_comments else _unique_key(cid, taken_comments)
        taken_comments.add(new_cid)
        merged_comments[new_cid] = replace(
            comment,
            start=remap_pos(comment.start) if comment.start is not None else None,
            end=remap_pos(comment.end) if comment.end is not None else None,
        )

    # Tracked changes travel the same way: the w:id is re-keyed on collision and
    # only the anchors move with the source blocks (a deletion's point anchor is
    # remapped too - its text lives on the record, not in the document).
    merged_revisions: dict[str, RevisionDef] = dict(dest.revisions or {})
    taken_revisions = set(merged_revisions)
    for rid, revision in (source.revisions or {}).items():
        new_rid = rid if rid not in taken_revisions else _unique_key(rid, taken_revisions)
        taken_revisions.add(new_rid)
        merged_revisions[new_rid] = replace(
            revision,
            start=remap_pos(revision.start) if revision.start is not None else None,
            end=remap_pos(revision.end) if revision.end is not None else None,
        )

    return Reconciled(
        stylesheet=stylesheet,
        lists=merged_lists,
        table_styles=merged_table_styles,
        sdts=merged_sdts,
        fields=merged_fields,
        footnotes=merged_footnotes,
        endnotes=merged_endnotes,
        bookmarks=merged_bookmarks,
        comments=merged_comments,
        revisions=merged_revisions,
        custom_xml_parts=tuple(custom_parts.values()),
        custom_xml_roots=custom_roots,
        source_blocks=tuple(_clone_block(b, ctx) for b in source.blocks),
        source_section=_clone_section(source.section, ctx),
        id_map=MergeIdMap(
            blocks=dict(block_id_map),
            styles=dict(style_id_map),
            lists=dict(list_id_map),
            table_styles=dict(table_style_id_map),
            sdts=dict(sdt_id_map),
            fields=dict(field_id_map),
            footnotes=dict(footnote_id_map),
            endnotes=dict(endnote_id_map),
            bookmarks=dict(bookmark_name_map),
        ),
        warnings=tuple(warnings),
    )


def fold_registries(
    dest: Document, r: Reconciled, section: SectionProps, blocks: Sequence[Block]
) -> Document:
    """Build the merged document with the reconciled registries.

    The explicit section and block list are supplied by the caller.
    Document-level scalars follow the destination.
    """
    kwargs: dict[str, Any] = {}
    kwargs["custom_xml_parts"] = r.custom_xml_parts
    kwargs["custom_xml_roots"] = r.custom_xml_roots
    if r.stylesheet is not None:
        kwargs["stylesheet"] = r.stylesheet
    if r.lists:
        kwargs["lists"] = r.lists
    if r.table_styles:
        kwargs["table_styles"] = r.table_styles
    if r.footnotes:
        kwargs["footnotes"] = r.footnotes
    if r.endnotes:
        kwargs["endnotes"] = r.endnotes
    if r.sdts:
        kwargs["sdts"] = r.sdts
    if r.bookmarks:
        kwargs["bookmarks"] = r.bookmarks
    if r.comments:
        kwargs["comments"] = r.comments
    if r.revisions:
        kwargs["revisions"] = r.revisions
    if r.fields:
        kwargs["fields"] = r.fields
    # Document-level scalars: destination wins.
    if dest.toc_instruction is not None:
        kwargs["toc_instruction"] = dest.toc_instruction
    if dest.toc_anchor_block_id is not None:
        kwargs["toc_anchor_block_id"] = dest.toc_anchor_block_id
    if dest.default_tab_stop_px is not None:
        kwargs["default_tab_stop_px"] = dest.default_tab_stop_px
    # A plain bool has no "absent" state, so destination-wins means always copy it.
    kwargs["mirror_margins"] = dest.mirror_margins
    kwargs["even_and_odd_headers"] = dest.even_and_odd_headers
    kwargs["auto_hyphenation"] = dest.auto_hyphenation
    kwargs["do_not_hyphenate_caps"] = dest.do_not_hyphenate_caps
    if dest.hyphenation_zone_px is not None:
        kwargs["hyphenation_zone_px"] = dest.hyphenation_zone_px
    if dest.consecutive_hyphen_limit is not None:
        kwargs["consecutive_hyphen_limit"] = dest.consecutive_hyphen_limit
    if dest.compat_settings is not None:
        kwargs["compat_settings"] = dest.compat_settings
    if dest.compat_do_not_use_html_paragraph_auto_spacing is not None:
        kwargs["compat_do_not_use_html_paragraph_auto_spacing"] = (
            dest.compat_do_not_use_html_paragraph_auto_spacing
        )
    if dest.compat_legacy_flags:
        kwargs["compat_legacy_flags"] = dest.compat_legacy_flags
    if dest.update_fields_on_open is not None:
        kwargs["update_fields_on_open"] = dest.update_fields_on_open
    if dest.display_background_shape is not None:
        kwargs["display_background_shape"] = dest.display_background_shape
    if dest.settings_extra_xml:
        kwargs["settings_extra_xml"] = dest.settings_extra_xml
    if dest.properties is not None:
        kwargs["properties"] = dest.properties
    return Document(section=section, blocks=tuple(blocks), **kwargs)


def merge_documents(
    dest: Document, source: Document, opts: MergeOptions | None = None
) -> MergeResult:
    """Merge another document into this one, reconciling every id space.

    Pure: returns a new document and does not mutate the inputs.
    """
    options = MergeOptions() if opts is None else opts
    seam: MergeSectionBreak = (
        options.section_break if options.section_break is not None else "nextPage"
    )

    # Nothing to append - return the destination as a fresh top-level object.
    if not source.blocks:
        return MergeResult(
            doc=replace(dest),
            id_map=_empty_id_map(),
            warnings=(MergeWarning(code="empty-source"),),
        )

    r = reconcile_source(dest, source, options)

    # ---- seam + block assembly ----
    blocks: tuple[Block, ...]
    section: SectionProps
    warnings: tuple[MergeWarning, ...] = r.warnings
    if not dest.blocks:
        blocks = r.source_blocks
        section = r.source_section  # adopt the source's section wholesale
    elif seam == "continuous" or seam == "none":
        blocks = (*dest.blocks, *r.source_blocks)
        section = dest.section  # destination governs the trailing (now-extended) section
        warnings = (*r.warnings, MergeWarning(code="source-section-dropped", detail=seam))
    else:
        # seam ∈ {nextPage, evenPage, oddPage} - the SectionBreakType payload.
        seam_type = cast(SectionBreakType, seam)
        blocks = (*dest.blocks, _seam_paragraph(dest.section, seam_type), *r.source_blocks)
        section = r.source_section  # source governs its own tail section

    return MergeResult(
        doc=fold_registries(dest, r, section, blocks),
        id_map=r.id_map,
        warnings=warnings,
    )


def merge_all(
    docs: Sequence[Document], opts: MergeOptions | None = None
) -> MergeResult:
    """
    ``merge_all([a, b, c])`` ≡ merge(merge(a, b), c)). Returns the FINAL merge's
    id map and the accumulated warnings. Raises on an empty list."""
    if not docs:
        raise ValueError("mergeAll requires at least one document")
    doc = docs[0]
    id_map = _empty_id_map()
    warnings: list[MergeWarning] = []
    for i in range(1, len(docs)):
        r = merge_documents(doc, docs[i], opts)
        doc = r.doc
        id_map = r.id_map
        warnings.extend(r.warnings)
    return MergeResult(doc=doc, id_map=id_map, warnings=tuple(warnings))
