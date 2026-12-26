# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map DOCX IR block stories onto model blocks, including equations."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.math_ast import MathEquation
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.formats.docx._model_mapping.converters import (
    RefSectionOwn,
    TocFieldRef,
    ir_columns_to_model,
    ir_doc_grid_to_model,
    ir_line_numbering_to_model,
    ir_page_borders_to_model,
)
from solidwriting.formats.docx._model_mapping.defaults import (
    DEFAULT_CHAR,
    NO_LINKS,
    LinkResolver,
    _page_margins,
)
from solidwriting.formats.docx._model_mapping.mapper_base import _MapperBase
from solidwriting.formats.docx._model_mapping.mapper_helpers import _last_paragraph_of
from solidwriting.formats.docx._model_mapping.style_mapping import _clone_para_style
from solidwriting.formats.docx.media import MediaStore
from solidwriting.formats.docx.types import (
    IRBlock,
    IRParaProps,
    IRRunProps,
)
from solidwriting.formats.docx.units import half_points_to_px, round2, twips_to_px
from solidwriting.model.document import (
    Block,
    EquationBlock,
    ImageBlock,
    Paragraph,
    SectionBreak,
    SectionBreakType,
    SectionPatch,
    TableBlock,
)


class _BlocksMixin(_MapperBase):
    """Story block mapping, section-break reconciliation, and equation blocks."""

    # --- blocks ---------------------------------------------------------------

    def map_blocks(
        self,
        blocks: Sequence[IRBlock],
        media: MediaStore,
        resolve_link: LinkResolver | None = None,
        *,
        inline_textbox_images: bool = False,
        body_story: bool = False,
    ) -> list[Block]:
        """
        ``resolve_link`` resolves that part's hyperlink rels (body and bands
        have separate rels).
        """
        link: LinkResolver = NO_LINKS if resolve_link is None else resolve_link
        out: list[Block] = []
        # A paragraph carrying w:sectPr ends a section (OOXML: its props describe the
        # section ending there). A *distinct* section becomes a real
        # ParaStyle.section_break on that paragraph; same-geometry breaks FLOW -
        # unless the next section opens with a heading (a real chapter boundary),
        # which page-breaks. "continuous" never breaks.
        pending = False
        # The first page-type section break ends the title/cover page, which always
        # stands alone - force it even though its new section opens with an address
        # rather than a heading. Gated on the cover actually holding content.
        pending_force = False
        seen_page_section = False
        cover_has_content = False
        # Track where the current section began and its first visible line so, when
        # the section closes as page-type, the backward-attributed title break lands
        # on that title directly.
        section_start_bi = 0
        section_first_visible: Paragraph | None = None

        def has_real_content(bs: Sequence[Block]) -> bool:
            return any(
                not isinstance(b, Paragraph)
                or any(r.text.strip() != "" and not r.style.hidden for r in b.runs)
                for b in bs
            )

        def first_visible_para(bs: Sequence[Block]) -> Paragraph | None:
            for b in bs:
                if isinstance(b, Paragraph) and any(
                    r.text.strip() != "" and not r.style.hidden for r in b.runs
                ):
                    return b
            return None

        def next_section_own(after_index: int) -> RefSectionOwn:
            # The non-inheriting OWN properties (line numbering, page-number restart)
            # of the section that FOLLOWS the break ending at `after_index`. Only
            # PAGE-type breaks are materialized, so only a page break's OWN property
            # can bleed backward - hence the ``section_break == "page"`` gate.
            for i in range(after_index + 1, len(blocks)):
                b = blocks[i]
                if b.kind == "paragraph" and b.props.section_break == "page":
                    return RefSectionOwn(
                        line_numbering=b.props.section_line_numbering,
                        page_number_start=b.props.section_page_number_start,
                        header_dist_twips=b.props.section_header_dist_twips,
                        footer_dist_twips=b.props.section_footer_dist_twips,
                    )
            own = self._ref_section_own
            return RefSectionOwn(
                line_numbering=own.line_numbering if own is not None else None,
                page_number_start=own.page_number_start if own is not None else None,
                header_dist_twips=(
                    own.header_dist_twips if own is not None else None
                ),
                footer_dist_twips=(
                    own.footer_dist_twips if own is not None else None
                ),
            )

        def section_own_bleeds(props: IRParaProps, bi: int) -> bool:
            # Compare serialized line numbering and a nullable page-number
            # start. IRLineNumbering is a frozen dataclass with structural
            # equality, so ``!=`` compares the same values (both absent means
            # None == None).
            nxt = next_section_own(bi)
            return (
                props.section_line_numbering != nxt.line_numbering
                or props.section_page_number_start != nxt.page_number_start
                or props.section_header_dist_twips != nxt.header_dist_twips
                or props.section_footer_dist_twips != nxt.footer_dist_twips
            )

        def section_changes_geometry(props: IRParaProps) -> bool:
            sz = props.section_pg_size
            ref = self._ref_pg_size
            return (
                sz is not None
                and ref is not None
                and (sz.w != ref.w or sz.h != ref.h)
            )

        def section_is_distinct(props: IRParaProps) -> bool:
            ref_section = self._ref_section_own
            return (
                section_changes_geometry(props)
                or props.section_columns is not None
                or props.section_page_number_start is not None
                or props.section_pg_borders is not None
                or props.section_header_dist_twips
                != (
                    ref_section.header_dist_twips
                    if ref_section is not None
                    else None
                )
                or props.section_footer_dist_twips
                != (
                    ref_section.footer_dist_twips
                    if ref_section is not None
                    else None
                )
                or props.section_doc_grid is not None
                # An even/odd page-parity break or line numbering is a real,
                # page-breaking section even when the geometry is identical.
                or props.section_break_type == "evenPage"
                or props.section_break_type == "oddPage"
                or props.section_line_numbering is not None
                # A non-zero binding gutter changes where the text block starts.
                or props.section_gutter_twips is not None
                # A continuous break is a real section even on identical
                # geometry (columns, bands or numbering differ visually).
                # A nextColumn break stays real for the same reason: the
                # file asked for a column-advance boundary.
                or props.section_break_type == "continuous"
                or props.section_break_type == "nextColumn"
                or props.section_header_refs is not None
                or props.section_footer_refs is not None
            )

        def build_section_patch(props: IRParaProps) -> SectionPatch:
            kw: dict[str, Any] = {}
            if props.section_pg_size is not None:
                kw["page_width_px"] = round2(twips_to_px(props.section_pg_size.w))
                kw["page_height_px"] = round2(twips_to_px(props.section_pg_size.h))
            if props.section_margin_twips is not None:
                kw["margin_px"] = _page_margins(props.section_margin_twips)
            if props.section_columns is not None:
                kw["columns"] = ir_columns_to_model(props.section_columns)
            if props.section_page_number_start is not None:
                kw["page_number_start"] = props.section_page_number_start
            if props.section_page_number_format is not None:
                kw["page_number_format"] = props.section_page_number_format
            if props.section_page_number_set:
                kw["page_number_set"] = True
            if props.section_header_dist_twips is not None:
                kw["header_distance_px"] = round2(twips_to_px(props.section_header_dist_twips))
            if props.section_footer_dist_twips is not None:
                kw["footer_distance_px"] = round2(twips_to_px(props.section_footer_dist_twips))
            if props.section_gutter_twips is not None:
                kw["gutter_px"] = round2(twips_to_px(props.section_gutter_twips))
            if props.section_form_prot is not None:
                kw["form_prot"] = props.section_form_prot
            if props.section_text_direction is not None:
                kw["text_direction"] = props.section_text_direction
            if props.section_valign is not None:
                kw["valign"] = props.section_valign
            if props.section_footnote_pr_xml is not None:
                kw["footnote_pr_xml"] = props.section_footnote_pr_xml
            if props.section_endnote_pr_xml is not None:
                kw["endnote_pr_xml"] = props.section_endnote_pr_xml
            if props.section_doc_grid is not None:
                kw["doc_grid"] = ir_doc_grid_to_model(props.section_doc_grid)
            if getattr(props, "section_extra_xml", None):
                kw["extra_children"] = props.section_extra_xml
            if props.section_pg_borders is not None:
                kw["page_borders"] = ir_page_borders_to_model(props.section_pg_borders)
            if props.section_line_numbering is not None:
                kw["line_numbering"] = ir_line_numbering_to_model(props.section_line_numbering)
            if props.section_title_pg is not None:
                kw["title_pg"] = props.section_title_pg
            patch_obj = SectionPatch(**kw)
            if props.section_header_refs is not None or props.section_footer_refs is not None:
                self._mid_section_bands.append(
                    (
                        patch_obj,
                        props.section_header_refs,
                        props.section_footer_refs,
                        bool(props.section_title_pg),
                    )
                )
            return patch_obj

        def is_heading_led_section(after_index: int) -> bool:
            # Looking PAST blank/hidden lead-in paragraphs, does the section
            # beginning after `afterIndex` open with a real section title? OOXML always
            # bookmarks a section title for its TOC (_Toc<n> targets, or the TOC's own
            # _Part_TOC anchor). Hidden-anchor paragraphs are skipped via the IR's
            # vanish flag.
            for i in range(after_index + 1, len(blocks)):
                b = blocks[i]
                if b.kind != "paragraph":
                    return False  # opens with a table/image, not a title
                visible = any(
                    inl.kind == "run" and inl.text.strip() != "" and not inl.props.vanish
                    for inl in b.inlines
                )
                if not visible:
                    continue  # blank line or hidden anchor - keep looking
                if self._is_heading(b.props.style_id):
                    return True
                return any(re.search("toc", name, re.I) for name in (b.bookmarks or ()))
            return False

        # Story-level bridge for a page/column break that a break-ONLY paragraph
        # (no text/image) didn't consume: it rides into the NEXT paragraph.
        carry: dict[str, bool] = {"page": False, "column": False}

        for bi, ir_block in enumerate(blocks):
            if ir_block.kind == "paragraph":
                mapped: list[Block] = self._map_paragraph(
                    ir_block, media, link, carry=carry,
                    inline_textbox_images=inline_textbox_images,
                    body_story=body_story,
                    defer_trailing_break=(
                        bi + 1 < len(blocks) and blocks[bi + 1].kind == "paragraph"
                    ),
                )
            elif ir_block.kind == "math":
                mapped = [self._equation_block(ir_block)]
            else:
                mapped = [self._map_table(ir_block, media, link)]

            # An inline page/column break carried out of a break-only paragraph
            # rides the NEXT paragraph (page_break_before set inside
            # _map_paragraph). A non-paragraph block (table/equation) can't carry
            # it, so give it a carrier filler - the same shape a section break
            # uses - rather than letting the break slip PAST it. After a
            # paragraph call, `carry` survives untouched to the next iteration.
            if ir_block.kind != "paragraph" and (carry["page"] or carry["column"]):
                filler_style = replace(self._document_para)
                if carry["page"]:
                    object.__setattr__(filler_style, "page_break_before", True)
                if carry["column"]:
                    object.__setattr__(filler_style, "column_break_before", True)
                mapped.insert(0, replace(self.empty_paragraph(), style=filler_style))
                carry["page"] = False
                carry["column"] = False

            # Custom-field membership: an IR block in a field's result region stamps
            # its field_id onto every model block it produced (a paragraph may split).
            if ir_block.field_id:
                for b in mapped:
                    object.__setattr__(b, "field_id", ir_block.field_id)

            # Block-level content-control ancestry: stamp every produced model block.
            if ir_block.sdt_path:
                for b in mapped:
                    object.__setattr__(b, "sdt_path", ir_block.sdt_path)

            # TOC field anchor: record the real model block (first one this paragraph
            # produced) so a headless render places the built TOC exactly here.
            if (
                ir_block.kind == "paragraph"
                and ir_block.toc_field is not None
                and self._toc_anchor is None
            ):
                para = next((b for b in mapped if isinstance(b, Paragraph)), None)
                p = para if para is not None else (mapped[0] if mapped else None)
                if p is not None:
                    self._toc_anchor = TocFieldRef(
                        block_id=p.id, instruction=ir_block.toc_field
                    )

            # Resolve a pending (same-geometry) section break against this block.
            # Blank/hidden lead-in paragraphs are skipped so the break lands on the
            # section's first VISIBLE line (the title), not an empty anchor above it.
            if (
                ir_block.kind == "paragraph"
                and ir_block.props.section_break in ("page", "continuous")
                and ir_block.props.section_has_bands
                and ir_block.props.section_header_refs is None
                and ir_block.props.section_footer_refs is None
            ):
                self._warnings.add(
                    "section-bands-flattened",
                    "Per-section headers/footers on section breaks were not"
                    " applied (the document section's are used).",
                )
            if pending and mapped:
                first = mapped[0]
                # Hidden runs count as blank - a w:vanish anchor paragraph is invisible.
                empty = isinstance(first, Paragraph) and all(
                    len(r.text) == 0 or bool(r.style.hidden) for r in first.runs
                )
                if not empty:
                    heading = (
                        ir_block.kind == "paragraph"
                        and self._is_heading(ir_block.props.style_id)
                    )
                    if heading or pending_force:
                        if isinstance(first, Paragraph):
                            # Style instances are shared across paragraphs
                            # (_para_style_cache) - clone before mutating.
                            object.__setattr__(
                                first, "style", _clone_para_style(first.style)
                            )
                            object.__setattr__(first.style, "page_break_before", True)
                        else:
                            filler = replace(
                                self.empty_paragraph(),
                                style=replace(self._document_para, page_break_before=True),
                            )
                            mapped.insert(0, filler)
                        pending = False
                        pending_force = False
                    # empty paragraph: keep pending and look past it for the start

            elif ir_block.kind == "paragraph" and ir_block.props.section_break == "continuous":
                # A continuous/nextColumn section boundary never starts a
                # page: the engine keeps flowing, but a distinct section is
                # materialized so the following columns/bands/numbering
                # apply. Same-geometry bare continuous breaks are kept
                # deliberately - the file asked for a section, dropping it
                # is data loss, and the carrier re-emits the break on export.
                props = ir_block.props
                carrier = _last_paragraph_of(mapped)
                if carrier is None:
                    carrier = self.empty_paragraph()
                    mapped.append(carrier)
                carrier_type: SectionBreakType = (
                    props.section_break_type
                    if props.section_break_type is not None
                    else "continuous"
                )
                object.__setattr__(
                    carrier, "style", _clone_para_style(carrier.style)
                )
                object.__setattr__(
                    carrier.style,
                    "section_break",
                    SectionBreak(
                        type=carrier_type,
                        props=build_section_patch(props),
                    ),
                )
            # Does THIS paragraph end a (page-type) section?
            if ir_block.kind == "paragraph" and ir_block.props.section_break == "page":
                props = ir_block.props
                # Break THIS closing section's own title when it's titled - covers the
                # heading-led page section the forward `pending` misses behind a
                # preceding "continuous" break. Never the document's first section.
                if (
                    section_start_bi > 0
                    and section_first_visible is not None
                    and is_heading_led_section(section_start_bi - 1)
                ):
                    # Shared style instance - clone first (see above).
                    object.__setattr__(
                        section_first_visible,
                        "style",
                        _clone_para_style(section_first_visible.style),
                    )
                    object.__setattr__(
                        section_first_visible.style, "page_break_before", True
                    )
                if section_is_distinct(props) or section_own_bleeds(props, bi):
                    # Apply the section's geometry: section_break sits on the paragraph
                    # that ENDS the section (engine pages at the next block).
                    carrier = _last_paragraph_of(mapped)
                    if carrier is None:
                        carrier = self.empty_paragraph()
                        mapped.append(carrier)
                    break_type: SectionBreakType = (
                        props.section_break_type
                        if props.section_break_type is not None
                        else "nextPage"
                    )
                    # Shared style instance - clone first (see above).
                    object.__setattr__(
                        carrier, "style", _clone_para_style(carrier.style)
                    )
                    object.__setattr__(
                        carrier.style,
                        "section_break",
                        SectionBreak(type=break_type, props=build_section_patch(props)),
                    )
                    pending = False
                else:
                    pending = True
                    # Break out of the section when it's the cover→body boundary OR the
                    # new section opens with a real title - OOXML's Next Page behavior.
                    pending_force = (
                        (not seen_page_section and cover_has_content)
                        or is_heading_led_section(bi)
                    )
                seen_page_section = True
            # Section boundary (page OR continuous): the next block opens a new
            # section, so reset the title tracker; otherwise remember this section's
            # first visible line.
            if ir_block.kind == "paragraph" and ir_block.props.section_break is not None:
                section_start_bi = bi + 1
                section_first_visible = None
            elif section_first_visible is None:
                section_first_visible = first_visible_para(mapped)
            out.extend(mapped)
            if not seen_page_section:
                cover_has_content = cover_has_content or has_real_content(mapped)
        self._keep_heading_with_following_figure(out)
        return out

    def _keep_heading_with_following_figure(self, blocks: list[Block]) -> None:
        """
        Don't strand a section heading above its figure: when a heading is
        followed - through only blank lines and a short caption - by an image or
        table, mark the heading (and that caption) "keep with next" so the
        engine's keep-chain rides them to the figure's page. Bounded to a tight
        group so a heading above real body text (with a figure further down) is
        NOT pulled.
        """

        def is_figure(b: Block) -> bool:
            return isinstance(b, (ImageBlock, TableBlock))

        def is_blank(b: Block) -> bool:
            return isinstance(b, Paragraph) and all(
                r.text.strip() == "" or bool(r.style.hidden) for r in b.runs
            )

        def text_len(b: Block) -> int:
            if isinstance(b, Paragraph):
                return sum(u16_len(r.text) for r in b.runs)
            return 0

        i = 0
        while i < len(blocks):
            h = blocks[i]
            if (
                not isinstance(h, Paragraph)
                or not h.style.named_style
                or not self._is_heading(h.style.named_style)
            ):
                i += 1
                continue
            between: list[Paragraph] = []
            captions = 0
            figure_at = -1
            j = i + 1
            while j < len(blocks) and j <= i + 6:
                b = blocks[j]
                if is_figure(b):
                    figure_at = j
                    break
                if not isinstance(b, Paragraph):
                    break  # anything else ends the tight group
                if is_blank(b):
                    j += 1
                    continue  # blank spacer - the engine bridges it
                if captions >= 2 or text_len(b) > 300:
                    break  # real body content, not a caption
                captions += 1
                between.append(b)
                j += 1
            if figure_at >= 0:
                # Shared style instance - clone first (see above).
                object.__setattr__(h, "style", _clone_para_style(h.style))
                object.__setattr__(h.style, "keep_with_next", True)
                for cap in between:
                    object.__setattr__(cap, "style", _clone_para_style(cap.style))
                    object.__setattr__(cap.style, "keep_with_next", True)
            i += 1

    def _equation_block(self, b: Any) -> EquationBlock:
        scale = b.scale
        if b.paragraph_style_id is not None and scale is None:
            effective = self._resolver.run(b.paragraph_style_id, IRRunProps())
            size = (
                half_points_to_px(effective.size_half_points)
                if effective.size_half_points is not None
                else self._unsized_size_px or DEFAULT_CHAR.font_size_px
            )
            scale = size / EQUATION_DISPLAY_PX
        elif b.inherit_default_size and scale is None:
            effective = self._resolver.run(None, IRRunProps())
            if effective.size_half_points is not None:
                scale = half_points_to_px(effective.size_half_points) / EQUATION_DISPLAY_PX
        return EquationBlock(
            id=self._id(),
            revision=0,
            equation=MathEquation(root=b.root, display=b.display),
            align=b.align if b.align is not None else "center",
            scale=scale,
        )
