# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map DOCX IR paragraphs and their inline content onto model blocks."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from unified_libs.math.math_ast import MathEquation
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.formats.docx._model_mapping.converters import _BookmarkStart
from solidwriting.formats.docx._model_mapping.defaults import (
    MATH_INLINE_GLYPH,
    LinkResolver,
)
from solidwriting.formats.docx._model_mapping.mapper_base import _MapperBase
from solidwriting.formats.docx._model_mapping.style_mapping import _clone_para_style
from solidwriting.formats.docx.media import MediaStore
from solidwriting.formats.docx.types import (
    IRInlineBreak,
    IRParagraph,
    IRRunProps,
)
from solidwriting.formats.docx.units import round2
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    Block,
    InlineImage,
    Paragraph,
    Run,
)
from solidwriting.model.ops import normalize_runs
from solidwriting.model.position import DocPosition


class _ParagraphsMixin(_MapperBase):
    """Paragraph splitting, inline runs, and marker-to-position anchoring."""

    # --- paragraphs -------------------------------------------------------------

    def _map_paragraph(
        self,
        ir: IRParagraph,
        media: MediaStore,
        resolve_link: LinkResolver,
        *,
        in_cell: bool = False,
        table_style_id: str | None = None,
        carry: dict[str, bool] | None = None,
        inline_textbox_images: bool = False,
        body_story: bool = False,
        defer_trailing_break: bool = False,
    ) -> list[Block]:
        """One IR paragraph maps to 1..N model blocks. Soft breaks split it; mixed body DrawingML
        pictures and text-box pictures can remain inline, while other images surface as
        ImageBlocks between text fragments.

        ``in_cell`` opts into the table-style paragraph spacing cascade.
        """
        style, list_level_indent_px = self._para_style_for(ir.props, in_cell, table_style_id)
        # Empty paragraphs take the paragraph MARK's formatting (w:pPr/w:rPr over
        # the style cascade) - that's what sizes the empty line in OOXML.
        mark_char = self._mark_char_for(ir.props.style_id, ir.props.mark_run_props)
        blocks: list[Block] = []
        runs: list[Run] = []
        inline_image_indices: set[int] = set()
        # Restrict conversion to uncomplicated mixed DrawingML paragraphs.
        # Other stories, breaks, anchored objects and VML retain their existing
        # block mapping.
        mixed_inline_images = (
            (body_story or in_cell)
            and any(inline.kind == "run" and inline.text.strip() for inline in ir.inlines)
            and any(inline.kind == "image" for inline in ir.inlines)
            and all(
                inline.kind == "run"
                or (inline.kind == "image" and inline.drawing_inline and not inline.anchored)
                for inline in ir.inlines
            )
        )
        trailing_break = False
        # Set by a page/column break; consumed by the NEXT emitted paragraph.
        # A break seeded here arrived from the PREVIOUS paragraph's unconsumed
        # break (story-level `carry`) - it rides this paragraph's first piece.
        pending_page_break = bool(carry and carry.get("page"))
        pending_column_break = bool(carry and carry.get("column"))
        paragraph_pieces = 0
        if carry is not None:
            carry["page"] = False
            carry["column"] = False

        def para_of(para_runs: Sequence[Run]) -> Paragraph:
            nonlocal pending_page_break, pending_column_break, paragraph_pieces
            # The style is per-IR-paragraph; pieces SHARE the instance in the
            # common path (the seam fixups below clone before mutating). Only
            # the rare break/mark-hidden paths need their own mutated copy up
            # front - mutating the shared instance would poison later pieces.
            continuation_break = paragraph_pieces > 0 and style.page_break_before is True
            if pending_page_break or pending_column_break or ir.mark_hidden or continuation_break:
                para_style = replace(style)
                if continuation_break:
                    object.__setattr__(para_style, "page_break_before", None)
                if pending_page_break:
                    object.__setattr__(para_style, "page_break_before", True)
                    pending_page_break = False
                if pending_column_break:
                    object.__setattr__(para_style, "column_break_before", True)
                    pending_column_break = False
                if ir.mark_hidden:
                    object.__setattr__(para_style, "mark_hidden", True)
            else:
                para_style = style
            paragraph_pieces += 1
            return Paragraph(
                id=self._id(),
                revision=0,
                runs=normalize_runs(tuple(para_runs), mark_char),
                style=para_style,
            )

        def flush_para() -> None:
            nonlocal runs
            if not runs:
                return
            blocks.append(para_of(runs))
            runs = []

        for inline_index, inline in enumerate(ir.inlines):
            if inline.kind == "break":
                if not inline.page and not inline.column:
                    break_props = (
                        inline.props if isinstance(inline, IRInlineBreak) else None
                    )
                    effective_break_props = self._run_effective_for(
                        ir.props.style_id,
                        break_props if break_props is not None else IRRunProps(),
                    )
                    runs.append(
                        self._map_run(
                            SOFT_LINE_BREAK,
                            effective_break_props,
                            resolve_link,
                            inline.sdt_path if isinstance(inline, IRInlineBreak) else None,
                            inline.field_id if isinstance(inline, IRInlineBreak) else None,
                        )
                    )
                    trailing_break = False
                else:
                    # A page/column break flushes any preceding text but emits NO empty
                    # line of its own - the pending break rides the NEXT emitted
                    # paragraph (pushing a blank "before" line strands an empty
                    # paragraph that becomes an entire blank page).
                    if runs:
                        flush_para()
                    if inline.page:
                        pending_page_break = True
                    if inline.column:
                        pending_column_break = True
                    trailing_break = True
            elif inline.kind == "image":
                image = self._map_image(inline, media, style.align)
                if image is not None:
                    if (inline_textbox_images or mixed_inline_images) and not inline.anchored:
                        props = inline.props if inline.props is not None else IRRunProps()
                        run = self._map_run(
                            "\ufffc", self._run_effective_for(ir.props.style_id, props),
                            resolve_link, inline.sdt_path, inline.field_id,
                        )
                        picture = InlineImage(
                            src=image.src, width_px=image.width_px, height_px=image.height_px,
                            media_id=image.media_id, external_src=image.external_src,
                            svg_src=image.svg_src, svg_media_id=image.svg_media_id,
                            crop=image.crop, rotation=image.rotation, drawing_id=image.drawing_id,
                        )
                        runs.append(replace(run, style=replace(run.style, inline_image=picture)))
                        inline_image_indices.add(inline_index)
                        trailing_break = False
                        continue
                    flush_para()
                    # An image can't carry a page/column break - give it a carrier.
                    if pending_page_break or pending_column_break:
                        blocks.append(para_of([]))
                    blocks.append(image)
                    trailing_break = False
            elif inline.kind == "shape":
                shape = self._map_shape(inline, style.align, media, resolve_link)
                if shape is not None:
                    flush_para()
                    # A shape can't carry a page/column break - give it a carrier.
                    if pending_page_break or pending_column_break:
                        blocks.append(para_of([]))
                    blocks.append(shape)
                    trailing_break = False
            elif inline.kind == "run":
                effective = self._run_effective_for(ir.props.style_id, inline.props)
                # Hidden text (w:vanish) is PRESERVED with style.hidden (set via
                # applyRunProps) - never displayed, never caret-reachable, protected
                # from deletion - so a round-trip re-emits it instead of losing it.
                runs.append(
                    self._map_run(
                        inline.text,
                        effective,
                        resolve_link,
                        inline.sdt_path,
                        inline.field_id,
                    )
                )
                trailing_break = False
            elif inline.kind == "ruby":
                # Ruby (w:ruby) has no layout inline; the annotation round-trips
                # VERBATIM in a zero-width Run carrying the serialized subtree on
                # CharStyle.ruby_xml, which the writer re-emits unchanged.
                effective = self._run_effective_for(ir.props.style_id, IRRunProps())
                ruby_run = self._map_run("", effective, resolve_link)
                ruby_run = replace(
                    ruby_run,
                    style=replace(ruby_run.style, ruby_xml=inline.xml),
                )
                runs.append(ruby_run)
                trailing_break = False
            elif inline.kind == "pict":
                # A VML horizontal rule has no layout inline we can model; the
                # subtree round-trips VERBATIM in a zero-width Run carrying the
                # serialized <w:pict> on CharStyle.pict_xml, which the writer
                # re-emits unchanged.
                effective = self._run_effective_for(ir.props.style_id, IRRunProps())
                pic_run = self._map_run("", effective, resolve_link)
                pic_run = replace(
                    pic_run,
                    style=replace(pic_run.style, pict_xml=inline.xml),
                )
                runs.append(pic_run)
                trailing_break = False
            else:  # mathInline
                # Inline equation → a single-U+FFFC run with CharStyle.equation. Pass
                # the inline props (e.g. linkRelId/linkAnchor from a w:hyperlink) so a
                # hyperlinked equation keeps its link via _map_run's resolve_link.
                inline_props = inline.props if inline.props is not None else IRRunProps()
                eq_run = self._map_run(
                    MATH_INLINE_GLYPH,
                    self._run_effective_for(ir.props.style_id, inline_props),
                    resolve_link,
                )
                eq_run = replace(
                    eq_run,
                    style=replace(
                        eq_run.style,
                        equation=MathEquation(root=inline.root, display=False),
                    ),
                )
                runs.append(eq_run)
                trailing_break = False

        flush_para()

        # Trailing soft break = an empty line after it. A paragraph with no
        # surviving content still occupies vertical space - but an image-only
        # paragraph shouldn't add a stray empty line.
        if not blocks and (pending_page_break or pending_column_break):
            # A break-ONLY paragraph (no text/image of its own). OOXML leaves this
            # empty paragraph WHERE it is and rides the break onto the NEXT
            # paragraph - consuming the break here would strand the blank line on
            # the new page ahead of the real content (an extra ~20px the next
            # paragraph then inherits). Emit the empty line WITHOUT consuming the
            # break, then carry it out to the story loop.
            keep_page, keep_column = pending_page_break, pending_column_break
            pending_page_break = False
            pending_column_break = False
            blocks.append(para_of([]))
            pending_page_break = keep_page
            pending_column_break = keep_column
        elif trailing_break and blocks and defer_trailing_break:
            # A trailing break after visible content is carried by the next real
            # paragraph when one exists. Do not synthesize an empty follower at
            # the top of the next page; that paragraph is not present in OOXML.
            pass
        elif trailing_break or not blocks:
            blocks.append(para_of([]))

        # Spacing belongs to the ORIGINAL paragraph: first split keeps the space
        # before, last keeps the space after, seams between splits hug.
        paragraphs = [b for b in blocks if isinstance(b, Paragraph)]
        if len(paragraphs) > 1:
            # Soft-break splits shared one style instance in para_of; give each
            # piece its own copy before the seam fixups mutate it.
            for p in paragraphs:
                object.__setattr__(p, "style", _clone_para_style(p.style))
        for i, p in enumerate(paragraphs):
            if i > 0:
                object.__setattr__(p.style, "space_before_px", 0)
            if i < len(paragraphs) - 1:
                object.__setattr__(p.style, "space_after_px", 0)
            # A soft break inside a list item is the SAME item: only the first split
            # is numbered. Continuation lines drop list membership and restore the
            # level indent so they align under the text.
            if i > 0 and p.style.list is not None:
                object.__setattr__(p.style, "list", None)
                object.__setattr__(
                    p.style,
                    "indent_left_px",
                    round2(p.style.indent_left_px + list_level_indent_px),
                )
        # w14:paraId/textId belong to the source <w:p> - give them to its FIRST model
        # paragraph; a soft-break split leaves continuation pieces without an id.
        if paragraphs:
            if ir.para_id:
                object.__setattr__(paragraphs[0], "para_id", ir.para_id)
            if ir.text_id:
                object.__setattr__(paragraphs[0], "text_id", ir.text_id)
        # Resolve this paragraph's bookmark markers to model positions. The home is
        # the first emitted block; offsets clamp to its text (exact for the common
        # single-block paragraph; a soft-break split anchors into the first block).
        if ir.bookmark_markers and len(ir.bookmark_markers) > 0 and blocks:
            home = blocks[0]
            home_len = (
                sum(u16_len(r.text) for r in home.runs) if isinstance(home, Paragraph) else 0
            )
            # Marker offsets were recorded in IR-inline coordinates; a footnote/endnote
            # reference is a 0-width IR run but paints its number in the model, and an
            # inline equation is 0-width in the IR but a single object char. Build the
            # cumulative IR→model width shift indexed BY INLINE POSITION.
            # shift_by_index[k] is the total expansion among the first k inlines.
            shift_by_index = [0]
            for inline_index, inline in enumerate(ir.inlines):
                delta = 0
                if inline.kind == "run":
                    if inline.props.footnote_id is not None:
                        delta = u16_len(self._footnote_number(inline.props.footnote_id))
                    elif inline.props.endnote_id is not None:
                        delta = u16_len(self._endnote_number(inline.props.endnote_id))
                elif inline.kind == "mathInline":
                    delta = 1  # U+FFFC object-replacement char
                elif inline_index in inline_image_indices:
                    delta = 1
                shift_by_index.append(shift_by_index[-1] + delta)

            def shift_for(idx: int | None) -> int:
                return shift_by_index[min(0 if idx is None else idx, len(ir.inlines))]

            for m in ir.bookmark_markers:
                pos = DocPosition(
                    block_id=home.id,
                    offset=min(m.offset + shift_for(m.inline_index), home_len),
                )
                if m.kind == "start" and m.name:
                    self._bookmark_starts[m.id] = _BookmarkStart(name=m.name, pos=pos)
                elif m.kind == "end":
                    self._bookmark_ends[m.id] = pos
        # Comment range markers ride the identical home/shift/clamp machinery -
        # they differ only in having no name to key on.
        if ir.comment_markers and len(ir.comment_markers) > 0 and blocks:
            home = blocks[0]
            home_len = (
                sum(u16_len(r.text) for r in home.runs) if isinstance(home, Paragraph) else 0
            )
            shift_by_index_c = [0]
            for inline_index, inline in enumerate(ir.inlines):
                delta_c = 0
                if inline.kind == "run":
                    if inline.props.footnote_id is not None:
                        delta_c = u16_len(self._footnote_number(inline.props.footnote_id))
                    elif inline.props.endnote_id is not None:
                        delta_c = u16_len(self._endnote_number(inline.props.endnote_id))
                elif inline.kind == "mathInline":
                    delta_c = 1  # U+FFFC object-replacement char
                elif inline_index in inline_image_indices:
                    delta_c = 1
                shift_by_index_c.append(shift_by_index_c[-1] + delta_c)

            def shift_for_c(idx: int | None) -> int:
                return shift_by_index_c[min(0 if idx is None else idx, len(ir.inlines))]

            for cm in ir.comment_markers:
                pos = DocPosition(
                    block_id=home.id,
                    offset=min(cm.offset + shift_for_c(cm.inline_index), home_len),
                )
                if cm.kind == "start":
                    self._comment_starts[cm.id] = pos
                else:
                    self._comment_ends[cm.id] = pos
        # Tracked changes ride the same machinery a third time - a point marker
        # (a deletion) resolves straight to its position and keeps its payload.
        if ir.revision_markers and len(ir.revision_markers) > 0 and blocks:
            home = blocks[0]
            home_len = (
                sum(u16_len(r.text) for r in home.runs) if isinstance(home, Paragraph) else 0
            )
            shift_by_index_r = [0]
            for inline_index, inline in enumerate(ir.inlines):
                delta_r = 0
                if inline.kind == "run":
                    if inline.props.footnote_id is not None:
                        delta_r = u16_len(self._footnote_number(inline.props.footnote_id))
                    elif inline.props.endnote_id is not None:
                        delta_r = u16_len(self._endnote_number(inline.props.endnote_id))
                elif inline.kind == "mathInline":
                    delta_r = 1  # U+FFFC object-replacement char
                elif inline_index in inline_image_indices:
                    delta_r = 1
                shift_by_index_r.append(shift_by_index_r[-1] + delta_r)

            def shift_for_r(idx: int | None) -> int:
                return shift_by_index_r[min(0 if idx is None else idx, len(ir.inlines))]

            for rev in ir.revision_markers:
                pos = DocPosition(
                    block_id=home.id,
                    offset=min(rev.offset + shift_for_r(rev.inline_index), home_len),
                )
                if rev.kind == "point":
                    self._revision_meta[rev.id] = rev
                    self._revision_starts[rev.id] = pos
                    self._revision_ends[rev.id] = pos
                elif rev.kind == "start":
                    self._revision_meta[rev.id] = rev
                    self._revision_starts[rev.id] = pos
                else:
                    self._revision_ends[rev.id] = pos
        if carry is not None:
            carry["page"] = pending_page_break
            carry["column"] = pending_column_break
        return blocks
