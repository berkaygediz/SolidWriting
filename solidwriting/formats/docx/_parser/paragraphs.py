# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Paragraph and inline-content walking for the DOCX parser."""

from __future__ import annotations

from typing import Any, Literal

from unified_libs.math.mathml import omml_to_mathml
from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx._parser.fields import (
    BUILTIN_INLINE,
    FIELD_SPEC_STYLE,
    anchor_from_instr,
    field_token,
    page_token_for,
    track_change_text,
)
from solidwriting.formats.docx._parser.math import bookmark_name
from solidwriting.formats.docx._parser.runs import backfill_link, first_run_props, parse_run
from solidwriting.formats.docx._parser.sdt import parse_sdt_pr
from solidwriting.formats.docx._parser.state import (
    _RE_TOC,
    _RE_TOC_ANCHOR,
    FieldState,
    ParseCtx,
    inline_offset,
)
from solidwriting.formats.docx.props import decode_para_props
from solidwriting.formats.docx.types import (
    BookmarkMarker,
    CommentMarker,
    IRInline,
    IRInlineMath,
    IRInlineRuby,
    IRInlineRun,
    IRParagraph,
    IRParaProps,
    RevisionMarker,
)
from solidwriting.formats.docx.xml import XmlNode, attr, children, el
from solidwriting.model.document import FieldDef
from solidwriting.model.field_eval import parse_field_spec
from solidwriting.model.fields import is_custom_field_instruction, parse_field_instruction

# ---------------------------------------------------------------------------
# Paragraphs and inline content


def parse_paragraph(p: XmlNode, ctx: ParseCtx) -> IRParagraph:
    p_pr = el(p, "w:pPr")
    props = decode_para_props(p_pr, ctx.warnings) if p_pr is not None else IRParaProps()
    inlines: list[IRInline] = []
    # Bookmarks: block-level ones that preceded this paragraph, plus any
    # w:bookmarkStart found inside it (collected during walkInlines).
    bookmarks = ctx.pending_bookmarks
    ctx.pending_bookmarks = []
    ctx.current_bookmarks = bookmarks
    # Block-level markers (pending from before this paragraph) sit at its
    # start; inline markers accumulate during walkInlines. Comment range
    # markers follow the exact same staging.
    markers = ctx.pending_markers
    ctx.pending_markers = []
    ctx.current_markers = markers
    comment_markers = ctx.pending_comment_markers
    ctx.pending_comment_markers = []
    ctx.current_comment_markers = comment_markers
    revision_markers = ctx.pending_revision_markers
    ctx.pending_revision_markers = []
    ctx.current_revision_markers = revision_markers
    field = FieldState()
    walk_inlines(children(p), inlines, ctx, field)
    ctx.current_bookmarks = None
    ctx.current_markers = None
    ctx.current_comment_markers = None
    ctx.current_revision_markers = None
    # builds the literal then conditionally assigns bookmarks /
    # bookmarkMarkers / tocField / paraId / textId - collect, freeze.
    kwargs: dict[str, Any] = {}
    if bookmarks:
        kwargs["bookmarks"] = tuple(bookmarks)
    if markers:
        kwargs["bookmark_markers"] = tuple(markers)
    if comment_markers:
        kwargs["comment_markers"] = tuple(comment_markers)
    if revision_markers:
        kwargs["revision_markers"] = tuple(revision_markers)
    if field.toc_instr is not None:
        kwargs["toc_field"] = field.toc_instr
    para_id = attr(p, "w14:paraId")
    if para_id:
        kwargs["para_id"] = para_id
    text_id = attr(p, "w14:textId")
    if text_id:
        kwargs["text_id"] = text_id
    # An instruction phase open in THIS paragraph (field.depth) or still open
    # across a paragraph boundary from an earlier one (ctx.field_track.depth,
    # both begin/without-separate) means the paragraph content may be code only.
    instr_open = field.depth > 0 or (ctx.track_fields and ctx.field_track.depth > 0)
    if instr_open and not field.suppress_result and field.result_field_id is None:
        # Instruction-only paragraph: empty because its content was field
        # instruction code (begin..separate with no result text). Hide it so
        # layout takes no line.
        if not any(getattr(inl, "text", "") for inl in inlines):
            kwargs["mark_hidden"] = True
    return IRParagraph(props=props, inlines=tuple(inlines), **kwargs)


def walk_inlines(
    nodes: tuple[XmlNode, ...], out: list[IRInline], ctx: ParseCtx, field: FieldState
) -> None:
    for node in nodes:
        tag = node.tagName
        if tag == "w:r":
            parse_run(node, out, ctx, field)
        elif tag == "w:customXml":
            ctx.warnings.add(
                "custom-xml-unwrapped",
                "Custom XML content was imported without its wrapper or binding metadata.",
            )
            walk_inlines(children(node), out, ctx, field)
        elif tag == "w:hyperlink":
            # Tag the contained runs with the link target - r:id is an external
            # rel (URL, resolved in map_to_model), w:anchor an in-document
            # bookmark.
            rel_id = attr(node, "r:id")
            anchor = attr(node, "w:anchor")
            start = len(out)
            walk_inlines(children(node), out, ctx, field)
            if rel_id or anchor:
                backfill_link(out, start, rel_id, anchor)
        elif tag == "w:sdt":
            content = el(node, "w:sdtContent")
            if content is None:
                continue
            sdt_pr = el(node, "w:sdtPr")
            if sdt_pr is not None and el(sdt_pr, "w:dataBinding") is not None:
                ctx.warnings.add(
                    "sdt-data-binding-dropped",
                    "A content control data binding was not preserved.",
                )
            props = parse_sdt_pr(sdt_pr)
            if props is None:
                ctx.warnings.add(
                    "sdt-unwrapped", "Content controls were unwrapped to their content."
                )
                walk_inlines(children(content), out, ctx, field)
                continue
            # Inline control: push its id so runs created inside (via parseRun)
            # carry it on their sdt_path ancestry - recursion handles inline-in-
            # inline nesting.
            sdt_id = f"sdt{ctx.next_sdt}"
            ctx.next_sdt += 1
            ctx.sdts[sdt_id] = props
            ctx.inline_sdt_stack.append(sdt_id)
            walk_inlines(children(content), out, ctx, field)
            ctx.inline_sdt_stack.pop()
        elif tag == "w:fldSimple":
            raw = attr(node, "w:instr")
            instr = "" if raw is None else raw
            if ctx.field_tokens:
                # Bands keep the static-token path (back-compat).
                token = field_token(instr)
                if token:
                    out.append(IRInlineRun(text=token, props=first_run_props(node)))
                else:
                    walk_inlines(children(node), out, ctx, field)  # cached result runs
                continue
            # A simple field carries a COMPLETE instruction inline (begin + instr
            # + cached result + end collapsed into one element). Retain it instead
            # of dropping the instruction silently - mirror the begin/end path:
            # the cached result runs stay tagged with the field id, so export
            # re-wraps them in begin/separate/end markers on write. Note the
            # enclosing paragraph cannot be stamped from the inline walker (block
            # field_id is for BLOCK-enclosed fields), so an inline fldSimple is
            # editable at run granularity only.
            suppress_result = False
            prev_anchor = field.pageref_anchor
            prev_result = field.result_field_id
            prev_dirty = field.dirty
            anchor = anchor_from_instr(instr)
            if anchor:
                field.pageref_anchor = anchor
            if _RE_TOC.search(instr):
                field.toc_instr = field.toc_instr or instr
            dirty = attr(node, "w:dirty")
            field.dirty = (
                dirty is not None
                and dirty.lower() not in ("0", "false", "off", "none")
            )
            if ctx.track_fields:
                parsed = parse_field_instruction(instr)
                builtin = parsed.name in BUILTIN_INLINE or parsed.name.startswith("=")
                spec = parse_field_spec(parsed, FIELD_SPEC_STYLE) if builtin else None
                # A TOC entry's auto-anchored PAGEREF/REF is the TOC-entry path,
                # never a cross-reference field.
                is_toc_anchor = (
                    spec is not None
                    and spec.type in ("REF", "PAGEREF")
                    and _RE_TOC_ANCHOR.fullmatch(spec.bookmark) is not None
                )
                ft = ctx.field_track
                if builtin and spec is not None and not is_toc_anchor:
                    fid = f"field{ft.next_id}"
                    ft.next_id += 1
                    ft.registry[fid] = FieldDef(
                        kind="builtin",
                        id=fid,
                        instruction=instr,
                        name=parsed.name,
                        spec=spec,
                        dirty=field.dirty,
                    )
                    if spec.type in ("PAGE", "NUMPAGES"):
                        out.append(
                            IRInlineRun(
                                text=page_token_for(spec),
                                props=first_run_props(node),
                                field_id=fid,
                            )
                        )
                        suppress_result = True
                    else:
                        field.result_field_id = fid
                elif is_custom_field_instruction(instr):
                    fid = f"field{ft.next_id}"
                    ft.next_id += 1
                    ft.registry[fid] = FieldDef(
                        kind="custom",
                        id=fid,
                        instruction=instr,
                        name=parsed.name,
                        dirty=field.dirty,
                    )
                    field.result_field_id = fid
            if not suppress_result:
                walk_inlines(children(node), out, ctx, field)  # cached result runs
            field.pageref_anchor = prev_anchor
            field.result_field_id = prev_result
            field.dirty = prev_dirty
        elif tag in ("w:smartTag", "w:ins", "w:moveTo"):
            # w:ins / w:moveTo bracket a span whose text IS part of the document
            # - unwrap it, but remember the range so export can re-wrap it.
            revision_id = (
                attr(node, "w:id") if tag in ("w:ins", "w:moveTo") else None
            )
            revision_tag: Literal["ins", "moveTo"] = (
                "ins" if tag == "w:ins" else "moveTo"
            )
            if revision_id and ctx.current_revision_markers is not None:
                start_offset = inline_offset(out)
                start_index = len(out)
                author = attr(node, "w:author") or ""
                date = attr(node, "w:date")
                # The innermost open moveTo range of THIS side, if any.
                open_to = ctx.open_move_ranges[1]
                range_id = open_to[-1] if (tag == "w:moveTo" and open_to) else None
                ctx.current_revision_markers.append(
                    RevisionMarker(
                        id=revision_id,
                        kind="start",
                        offset=start_offset,
                        tag=revision_tag,
                        inline_index=start_index,
                        author=author,
                        date=date,
                        range_id=range_id,
                    )
                )
                walk_inlines(children(node), out, ctx, field)
                ctx.current_revision_markers.append(
                    RevisionMarker(
                        id=revision_id,
                        kind="end",
                        offset=inline_offset(out),
                        tag=revision_tag,
                        inline_index=len(out),
                        author=author,
                        date=date,
                        range_id=range_id,
                    )
                )
            else:
                walk_inlines(children(node), out, ctx, field)
        elif tag in ("w:del", "w:moveFrom"):
            # A tracked deletion (or a moved-out span) keeps its text OUT of the
            # document (import behaves as if the change were rejected) - stash
            # the verbatim text on one point marker so export can restore it in
            # place. ``w:moveFrom`` runs are ``w:t``, so track_change_text
            # reads both spellings.
            revision_id = attr(node, "w:id")
            point_tag: Literal["del", "moveFrom"] = (
                "del" if tag == "w:del" else "moveFrom"
            )
            if revision_id and ctx.current_revision_markers is not None:
                open_from = ctx.open_move_ranges[0]
                ctx.current_revision_markers.append(
                    RevisionMarker(
                        id=revision_id,
                        kind="point",
                        offset=inline_offset(out),
                        tag=point_tag,
                        inline_index=len(out),
                        text=track_change_text(node),
                        author=attr(node, "w:author") or "",
                        date=attr(node, "w:date"),
                        range_id=open_from[-1] if (tag == "w:moveFrom" and open_from) else None,
                    )
                )
            continue
        elif tag == "w:bookmarkStart":
            name = bookmark_name(node)
            id_attr = attr(node, "w:id")
            if name and ctx.current_bookmarks is not None:
                ctx.current_bookmarks.append(name)
            if name and id_attr and ctx.current_markers is not None:
                ctx.current_markers.append(
                    BookmarkMarker(
                        id=id_attr,
                        name=name,
                        kind="start",
                        offset=inline_offset(out),
                        inline_index=len(out),
                    )
                )
        elif tag == "w:bookmarkEnd":
            id_attr = attr(node, "w:id")
            if id_attr and ctx.current_markers is not None:
                ctx.current_markers.append(
                    BookmarkMarker(
                        id=id_attr,
                        kind="end",
                        offset=inline_offset(out),
                        inline_index=len(out),
                    )
                )
        elif tag in ("w:commentRangeStart", "w:commentRangeEnd"):
            id_attr = attr(node, "w:id")
            if id_attr and ctx.current_comment_markers is not None:
                ctx.current_comment_markers.append(
                    CommentMarker(
                        id=id_attr,
                        kind="start" if tag == "w:commentRangeStart" else "end",
                        offset=inline_offset(out),
                        inline_index=len(out),
                    )
                )
        elif tag in (
            "w:moveFromRangeStart",
            "w:moveFromRangeEnd",
            "w:moveToRangeStart",
            "w:moveToRangeEnd",
        ):
            # The range markers a move sits inside: SIBLINGS of the move
            # element, paired on their own w:id. OOXML writes them so an
            # accept/reject can tell WHICH move a paragraph belonged to; the
            # innermost open range of the move's own side is the one it takes.
            range_id = attr(node, "w:id")
            if range_id:
                side = 0 if "moveFrom" in tag else 1
                stack = ctx.open_move_ranges[side]
                if tag.endswith("Start"):
                    stack.append(range_id)
                elif range_id in stack:
                    # Close the matching pair and everything nested inside it.
                    for _ in range(len(stack) - 1, -1, -1):
                        if stack.pop() == range_id:
                            break
        elif tag == "m:oMath":
            # Inline equation → a single-U+FFFC run carrying the MathML AST.
            out.append(IRInlineMath(root=omml_to_mathml(node)))  # type: ignore[arg-type]
        elif tag == "w:ruby":
            # Japanese ruby annotation (base text + phonetic gloss). The model has
            # no ruby inline yet, so the element is kept VERBATIM: the writer
            # re-emits the captured subtree unchanged. Falls back to plain text
            # if capture fails.
            try:
                raw = stringify_verbatim(node)
                out.append(IRInlineRuby(xml=raw))
                ctx.warnings.add(
                    "ruby-kept",
                    "Japanese ruby annotations were kept verbatim; the interlinear "
                    "annotation round-trips as-is but does not render yet.",
                )
            except Exception:
                ctx.warnings.add(
                    "ruby-dropped",
                    "Japanese ruby annotations were kept as plain text; the interlinear "
                    "annotation structure did not survive the import.",
                )
                base = el(node, "w:rubyBase")
                if base is not None:
                    walk_inlines(children(base), out, ctx, field)
                rt = el(node, "w:rt")
                if rt is not None:
                    walk_inlines(children(rt), out, ctx, field)
        # default: w:pPr, w:proofErr, markup wrappers, … are ignored.
