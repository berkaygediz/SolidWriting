# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Block-level document walking for the DOCX parser."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.mathml import omml_to_mathml

from solidwriting.formats.docx._parser.math import (
    bookmark_name,
    math_para_jc,
    math_para_scale,
    math_uniform_run_size,
)
from solidwriting.formats.docx._parser.paragraphs import parse_paragraph
from solidwriting.formats.docx._parser.sdt import parse_sdt_pr
from solidwriting.formats.docx._parser.state import ParseCtx
from solidwriting.formats.docx.types import (
    BookmarkMarker,
    CommentMarker,
    IRBlock,
    IRMath,
    IRParagraph,
)
from solidwriting.formats.docx.units import half_points_to_px
from solidwriting.formats.docx.xml import XmlNode, attr, children, el, find_deep, val


def walk_blocks(nodes: tuple[XmlNode, ...], out: list[IRBlock], ctx: ParseCtx) -> None:
    for node in nodes:
        # A custom field open here marks the block being built; one that opens/
        # closes mid-block is captured during the parse (decideCustomField sets
        # markBlock).
        if ctx.track_fields:
            ctx.field_track.mark_block = ctx.field_track.open_id
        tag = node.tagName
        if tag == "w:p":
            # A display equation lives inside its own paragraph (<w:p><m:oMathPara
            # /></w:p>) - read it straight to a display EquationBlock rather than
            # a paragraph with a dropped math child.
            math_para = el(node, "m:oMathPara")
            if math_para is not None:
                # mutates `m` after the object literal.
                kwargs: dict[str, Any] = {}
                jc = math_para_jc(math_para)
                if jc is not None:
                    kwargs["align"] = jc
                p_pr = el(node, "w:pPr")
                style_id = val(p_pr, "w:pStyle") if p_pr is not None else None
                mark_pr = el(p_pr, "w:rPr") if p_pr is not None else None
                has_math_size = find_deep(math_para, "w:sz") is not None
                uniform_size = math_uniform_run_size(math_para) if has_math_size else None
                scale = (
                    half_points_to_px(uniform_size) / EQUATION_DISPLAY_PX
                    if uniform_size is not None
                    else math_para_scale(node)
                )
                if scale is not None and (style_id is None or has_math_size):
                    kwargs["scale"] = scale
                if (
                    style_id is not None
                    and not has_math_size
                ):
                    kwargs["paragraph_style_id"] = style_id
                elif (
                    style_id is None
                    and (mark_pr is None or el(mark_pr, "w:sz") is None)
                    and not has_math_size
                ):
                    kwargs["inherit_default_size"] = True
                if ctx.track_fields and ctx.field_track.mark_block:
                    kwargs["field_id"] = ctx.field_track.mark_block
                if ctx.block_sdt_stack:
                    kwargs["sdt_path"] = tuple(ctx.block_sdt_stack)
                out.append(
                    IRMath(root=omml_to_mathml(math_para), display=True, **kwargs)  # type: ignore[arg-type]
                )
                continue
            out.append(paragraph_block(parse_paragraph(node, ctx), ctx))
        elif tag == "w:tbl":
            from solidwriting.formats.docx._parser.tables import parse_table

            out.append(block_meta(parse_table(node, ctx), ctx))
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
                # No usable w:sdtPr - a transparent container; unwrap.
                ctx.warnings.add(
                    "sdt-unwrapped", "Content controls were unwrapped to their content."
                )
                walk_blocks(children(content), out, ctx)
                continue
            # Block-level control: push its id so contained blocks carry it as
            # part of their sdt_path ancestry (supports nesting).
            sdt_id = f"sdt{ctx.next_sdt}"
            ctx.next_sdt += 1
            ctx.sdts[sdt_id] = props
            ctx.block_sdt_stack.append(sdt_id)
            walk_blocks(children(content), out, ctx)
            ctx.block_sdt_stack.pop()
        elif tag == "w:customXml":
            ctx.warnings.add(
                "custom-xml-unwrapped",
                "Custom XML content was imported without its wrapper or binding metadata.",
            )
            walk_blocks(children(node), out, ctx)
        elif tag in ("w:ins", "w:del", "w:smartTag", "w:moveTo", "w:moveFrom"):
            # A tracked change (or a smart-tag wrapper) that wraps WHOLE
            # paragraphs sits at body level: the paragraphs inside it are the
            # document. Unwrapping keeps an inserted (or moved-in) paragraph
            # from vanishing on import; the paragraph-level range itself is not
            # recoverable here (it spans blocks), so only the content is
            # preserved.
            walk_blocks(children(node), out, ctx)
        elif tag == "w:bookmarkStart":
            # Block-level bookmark - attach to the start (offset 0) of the next
            # paragraph.
            name = bookmark_name(node)
            id_attr = attr(node, "w:id")
            if name:
                ctx.pending_bookmarks.append(name)
                if id_attr:
                    ctx.pending_markers.append(
                        BookmarkMarker(
                            id=id_attr,
                            name=name,
                            kind="start",
                            offset=0,
                            inline_index=0,
                        )
                    )
        elif tag == "w:bookmarkEnd":
            id_attr = attr(node, "w:id")
            if id_attr:
                ctx.pending_markers.append(
                    BookmarkMarker(id=id_attr, kind="end", offset=0, inline_index=0)
                )
        elif tag in ("w:commentRangeStart", "w:commentRangeEnd"):
            # Between-paragraph comment range marker - attach to the start
            # (offset 0) of the next paragraph, exactly like a bookmark.
            id_attr = attr(node, "w:id")
            if id_attr:
                ctx.pending_comment_markers.append(
                    CommentMarker(
                        id=id_attr,
                        kind="start" if tag == "w:commentRangeStart" else "end",
                        offset=0,
                        inline_index=0,
                    )
                )
        elif tag == "m:oMathPara":
            # Display (block) equation - convert OMML → MathML AST, carrying
            # alignment and the same field/control block metadata as w:p/w:tbl.
            kwargs_m: dict[str, Any] = {}
            jc_m = math_para_jc(node)
            if jc_m is not None:
                kwargs_m["align"] = jc_m
            if ctx.track_fields and ctx.field_track.mark_block:
                kwargs_m["field_id"] = ctx.field_track.mark_block
            if ctx.block_sdt_stack:
                kwargs_m["sdt_path"] = tuple(ctx.block_sdt_stack)
            out.append(
                IRMath(root=omml_to_mathml(node), display=True, **kwargs_m)  # type: ignore[arg-type]
            )
        # w:sectPr is handled by the caller; everything else (proofing marks,
        # markup wrappers, …) is ignored.


def paragraph_block(p: IRParagraph, ctx: ParseCtx) -> IRParagraph:
    kwargs: dict[str, Any] = {}
    if ctx.track_fields and ctx.field_track.mark_block:
        kwargs["field_id"] = ctx.field_track.mark_block
    if ctx.block_sdt_stack:
        kwargs["sdt_path"] = tuple(ctx.block_sdt_stack)
    return replace(p, **kwargs) if kwargs else p


def block_meta(block: IRBlock, ctx: ParseCtx) -> IRBlock:
    kwargs: dict[str, Any] = {}
    if ctx.track_fields and ctx.field_track.mark_block:
        kwargs["field_id"] = ctx.field_track.mark_block
    if ctx.block_sdt_stack:
        kwargs["sdt_path"] = tuple(ctx.block_sdt_stack)
    return replace(block, **kwargs) if kwargs else block
