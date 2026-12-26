# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stateful bookkeeping, section mapping, and collectors for the DOCX mapper."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from solidwriting.formats.docx._model_mapping.converters import (
    NoteRef,
    TocFieldRef,
    ir_columns_to_model,
    ir_doc_grid_to_model,
    ir_line_numbering_to_model,
    ir_page_borders_to_model,
)
from solidwriting.formats.docx._model_mapping.defaults import (
    DEFAULT_SECTION,
    _page_margins,
)
from solidwriting.formats.docx._model_mapping.list_mapping import build_list_definition
from solidwriting.formats.docx._model_mapping.mapper_base import _MapperBase
from solidwriting.formats.docx._model_mapping.style_mapping import (
    map_char_style,
    map_para_style,
)
from solidwriting.formats.docx.types import (
    IRParaListRef,
    IRParaProps,
    IRRunProps,
    IRSection,
)
from solidwriting.formats.docx.units import round2, twips_to_px
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RevisionDef,
    Run,
    SectionPatch,
    SectionProps,
)
from solidwriting.model.lists import ListDefinition
from solidwriting.model.missing import MissingType
from solidwriting.model.note_numbering import (
    absolute_note_number,
    format_note_number,
)
from solidwriting.model.ordered_mapping import ordered_keys
from solidwriting.model.position import DocPosition


class _CoreMixin(_MapperBase):
    """Id/list/note bookkeeping, cached style lookups, sections, and collectors."""

    # --- id / numbering bookkeeping -----------------------------------------

    def _id(self) -> str:
        value = f"i{self._next_n}"
        self._next_n += 1
        return value

    def _footnote_number(self, docx_id: str) -> str:
        num = self._footnote_num.get(docx_id)
        if num is None:
            num = format_note_number(
                absolute_note_number(len(self._footnote_num) + 1, self._footnote_numbering),
                self._footnote_numbering.num_fmt,
            )
            self._footnote_num[docx_id] = num
            self._footnote_order.append(docx_id)
        return num

    def _endnote_number(self, docx_id: str) -> str:
        num = self._endnote_num.get(docx_id)
        if num is None:
            num = format_note_number(
                absolute_note_number(len(self._endnote_num) + 1, self._endnote_numbering),
                self._endnote_numbering.num_fmt,
            )
            self._endnote_num[docx_id] = num
            self._endnote_order.append(docx_id)
        return num

    def _list_def_for(self, num_id: str) -> ListDefinition | None:
        cached = self._used_lists.get(num_id)
        if cached is not None:
            return cached
        ir = self._numbering.get(num_id)
        if ir is None:
            return None
        defn = build_list_definition(ir)
        self._used_lists[num_id] = defn
        return defn

    def empty_paragraph(self) -> Paragraph:
        return Paragraph(
            id=self._id(),
            revision=0,
            runs=(Run(text="", style=replace(self._document_char)),),
            style=replace(self._document_para),
        )

    def _apply_list_membership(
        self,
        style: ParaStyle,
        ref: IRParaListRef | None | MissingType,
        *,
        explicit_indent_left: bool = False,
    ) -> float:
        """The engine ADDS the list level's indent to the paragraph's own, so subtract the level
        indent here to avoid
        double-counting; the marker hang is handled by the level's hangingPx, so
        zero the paragraph's first-line indent. Returns the level indent (px) so
        soft-break continuation lines - which drop list membership - can restore
        it and stay aligned under the item."""
        # Tri-state: None = explicit numId=0 removal (opt out of an
        # inherited style list) - record the marker so export re-emits it; MISSING =
        # simply not in a list (inherit).
        if ref is None:
            object.__setattr__(style, "list_cleared", True)
            return 0.0
        if not isinstance(ref, IRParaListRef):
            # MISSING: simply not in a list (inherit).
            return 0.0
        if not ref.num_id:
            # A level with no series named anywhere up the chain: OOXML lets the
            # basedOn ancestors supply the numId, so an empty id that survives
            # to here means no numId was ever declared. Not a broken reference,
            # so no "list-missing" warning - just no list.
            return 0.0
        defn = self._list_def_for(ref.num_id)
        if defn is None:
            self._warnings.add(
                "list-missing",
                "A list reference had no matching definition — markers were dropped.",
            )
            return 0.0
        object.__setattr__(
            style,
            "list",
            ParaListRef(
                list_id=ref.num_id,
                level=ref.level,
                numbering_change_xml=ref.numbering_change_xml,
            ),
        )
        lvl = (
            defn.levels[min(ref.level, len(defn.levels) - 1)] if defn.levels else None
        )
        level_indent_px = lvl.indent_left_px if lvl is not None else 0.0
        delta_indent = round2(style.indent_left_px - level_indent_px)
        object.__setattr__(
            style,
            "indent_left_px",
            delta_indent if explicit_indent_left else max(0.0, delta_indent),
        )
        object.__setattr__(style, "indent_first_line_px", 0.0)
        return level_indent_px

    def _para_style_for(
        self, ir_props: IRParaProps, in_cell: bool, table_style_id: str | None = None
    ) -> tuple[ParaStyle, float]:
        """Paragraph props -> its mapped ParaStyle + list level indent.

        The resolver call, the style mapping and the list-membership pass all
        depend only on ``ir_props`` (plus mapper state fixed before mapping
        starts), so one id-keyed dict lookup skips the resolver's deep value
        hash and the whole style build: schema sample repeats 881 distinct inputs
        across 19,330 paragraphs (95.4%). The tuple holds the strong ref that
        keeps the id unique; the hit path re-checks identity. The shared
        instances are cloned at every cross-paragraph mutation site, exactly
        as they already did for within-paragraph sharing.
        """
        key = (in_cell, table_style_id, id(ir_props))
        hit = self._para_style_cache.get(key)
        if hit is not None and hit[0] is ir_props:
            # hit[0] is the strong ref on `ir_props` that keeps its id unique.
            return hit[1], hit[2]
        eff = (
            self._resolver.para_in_cell(ir_props, table_style_id)
            if in_cell
            else self._resolver.para(ir_props)
        )
        style = map_para_style(eff)
        level_indent_px = self._apply_list_membership(
            style,
            eff.list,
            explicit_indent_left=eff.indent_left_twips is not None,
        )
        self._para_style_cache[key] = (ir_props, style, level_indent_px)
        return style, level_indent_px

    def _run_effective_for(
        self, p_style_id: str | None, direct: IRRunProps
    ) -> IRRunProps:
        """Direct run props -> resolver-effective run props, memoized by id.

        ``StyleResolver.run`` dedupes ``(p_style_id, direct)`` by VALUE, but
        still pays the deep 29-field hash + dict probe on every call (measured
        own 0.195s = 2.4µs/call over schema sample's 81,853 calls). The decode memos
        hand out SHARED ``IRRunProps`` instances, so the same work repeats for
        just 6,079 distinct (style_id, id(direct)) pairs (92.6% id-repeat) and
        one dict lookup skips it. The tuple holds the strong ref on ``direct``
        (keeps its id unique); the hit path re-checks identity; the frozen
        effective result is shared read-only, as the resolver's own cache
        already shares it by value.
        """
        key = (p_style_id, id(direct))
        hit = self._effective_cache.get(key)
        if hit is not None and hit[0] is direct:
            # hit[0] is the strong ref on `direct` that keeps its id unique.
            return hit[1]
        effective = self._resolver.run(p_style_id, direct)
        self._effective_cache[key] = (direct, effective)
        return effective

    def _mark_char_for(
        self, style_id: str | None, mark_props: IRRunProps | None
    ) -> CharStyle:
        """Paragraph-mark CharStyle, memoized on the resolver's value key.

        ``StyleResolver.run`` dedupes ``(p_style_id, direct)`` by VALUE (its
        measured 96.9% hit rate) and the paragraph MARK's formatting repeats
        for almost every paragraph, so one tuple-keyed dict lookup skips the
        ``IRRunProps()`` default construction, the resolver round-trip and a
        whole ``map_char_style`` build. Keys hold the strong refs (as for
        ``_base_char_cache``); the CharStyle itself is frozen, so sharing the
        instance across paragraphs is read-only.
        """
        key = (style_id, mark_props)
        hit = self._mark_char_cache.get(key)
        if hit is not None:
            return hit
        out = map_char_style(
            self._resolver.run(
                style_id,
                mark_props if mark_props is not None else IRRunProps(),
            ),
            unsized_size_px=self._unsized_size_px,
        )
        if len(self._mark_char_cache) >= 16384:
            self._mark_char_cache.clear()
        self._mark_char_cache[key] = out
        return out

    def _is_heading(self, p_style_id: str | None) -> bool:
        """Heading check on the resolver, memoized by named-style id.

        ``StyleResolver.is_heading`` walks the style chain and runs regex
        label checks per call (measured 18,540 calls / 34 distinct ids on
        schema sample, ~50ms real). The stylesheet is static after load, so the
        result is a pure function of ``p_style_id``; one dict lookup is
        enough.
        """
        hit = self._heading_cache.get(p_style_id)
        if hit is not None:
            return hit
        out = self._resolver.is_heading(p_style_id)
        self._heading_cache[p_style_id] = out
        return out

    # --- section ----------------------------------------------------------------

    def map_section(self, ir: IRSection | None) -> SectionProps:
        kw: dict[str, Any]
        if ir is None:
            kw = {
                "page_width_px": DEFAULT_SECTION.page_width_px,
                "page_height_px": DEFAULT_SECTION.page_height_px,
                "margin_px": replace(DEFAULT_SECTION.margin_px),
            }
        else:
            kw = {
                "page_width_px": (
                    round2(twips_to_px(ir.page_width_twips))
                    if ir.page_width_twips is not None
                    else DEFAULT_SECTION.page_width_px
                ),
                "page_height_px": (
                    round2(twips_to_px(ir.page_height_twips))
                    if ir.page_height_twips is not None
                    else DEFAULT_SECTION.page_height_px
                ),
                "margin_px": (
                    _page_margins(ir.margin_twips)
                    if ir.margin_twips is not None
                    else replace(DEFAULT_SECTION.margin_px)
                ),
            }
            if ir.columns is not None:
                kw["columns"] = ir_columns_to_model(ir.columns)
            if ir.page_number_start is not None:
                kw["page_number_start"] = ir.page_number_start
            if ir.page_number_format is not None:
                kw["page_number_format"] = ir.page_number_format
            if ir.page_number_set:
                kw["page_number_set"] = True
            if ir.header_dist_twips is not None:
                kw["header_distance_px"] = round2(twips_to_px(ir.header_dist_twips))
            if ir.footer_dist_twips is not None:
                kw["footer_distance_px"] = round2(twips_to_px(ir.footer_dist_twips))
            if ir.gutter_twips is not None:
                kw["gutter_px"] = round2(twips_to_px(ir.gutter_twips))
            if ir.page_borders is not None:
                kw["page_borders"] = ir_page_borders_to_model(ir.page_borders)
            if ir.line_numbering is not None:
                kw["line_numbering"] = ir_line_numbering_to_model(ir.line_numbering)
            if ir.break_type is not None:
                kw["break_type"] = ir.break_type
            if ir.sect_change_xml is not None:
                kw["sect_change_xml"] = ir.sect_change_xml
            if ir.footnote_pr_xml is not None:
                kw["footnote_pr_xml"] = ir.footnote_pr_xml
            if ir.endnote_pr_xml is not None:
                kw["endnote_pr_xml"] = ir.endnote_pr_xml
            if ir.doc_grid is not None:
                kw["doc_grid"] = ir_doc_grid_to_model(ir.doc_grid)
            if getattr(ir, "extra_xml", None):
                kw["extra_children"] = ir.extra_xml
            if ir.form_prot is not None:
                kw["form_prot"] = ir.form_prot
            if ir.text_direction is not None:
                kw["text_direction"] = ir.text_direction
            if ir.valign is not None:
                kw["valign"] = ir.valign
            if ir.title_pg:
                kw["title_pg"] = True
        return SectionProps(**kw)

    # --- cross-story collectors -------------------------------------------------

    def lists(self) -> dict[str, ListDefinition]:
        for num_id in self._numbering:
            self._list_def_for(num_id)
        return {k: self._used_lists[k] for k in ordered_keys(self._used_lists)}

    def bookmarks(self) -> dict[str, BookmarkRange]:
        out: dict[str, BookmarkRange] = {}
        for key, start in self._bookmark_starts.items():
            end = self._bookmark_ends.get(key)
            out[start.name] = BookmarkRange(
                start=start.pos, end=start.pos if end is None else end
            )
        return out

    def comment_ranges(self) -> dict[str, tuple[DocPosition, DocPosition]]:
        """
        Comment id → its anchor range. A comment whose end never appeared (a
        malformed package, or a range still open at end of story) degrades to a
        zero-width range at its start so the package comment survives; a comment
        with no start at all has no anchor and is dropped from this record - the
        pipeline keeps its text anyway.
        """
        out: dict[str, tuple[DocPosition, DocPosition]] = {}
        for key, start in self._comment_starts.items():
            end = self._comment_ends.get(key)
            out[key] = (start, start if end is None else end)
        return out

    def revisions(self) -> dict[str, RevisionDef]:
        """
        Tracked change id → its record. An insertion whose end never appeared
        degrades to a point at its start (the text is already in the document,
        so the range is best-effort); a change with no start at all has no
        anchor and is dropped from this record.
        """
        out: dict[str, RevisionDef] = {}
        for key, start in self._revision_starts.items():
            meta = self._revision_meta.get(key)
            if meta is None:
                continue
            end = self._revision_ends.get(key)
            out[key] = RevisionDef(
                kind=meta.tag,
                author=meta.author,
                date=meta.date,
                text=meta.text,
                start=start,
                end=start if end is None else end,
                range_id=meta.range_id,
            )
        return out

    def footnote_refs(self) -> tuple[NoteRef, ...]:
        return tuple(
            NoteRef(docx_id=docx_id, note_id=f"fn{docx_id}")
            for docx_id in self._footnote_order
        )

    def endnote_refs(self) -> tuple[NoteRef, ...]:
        return tuple(
            NoteRef(docx_id=docx_id, note_id=f"en{docx_id}")
            for docx_id in self._endnote_order
        )

    def mid_section_bands(self) -> tuple[tuple[SectionPatch, Any, Any, bool], ...]:
        return tuple(self._mid_section_bands)

    def toc_field(self) -> TocFieldRef | None:
        return self._toc_anchor
