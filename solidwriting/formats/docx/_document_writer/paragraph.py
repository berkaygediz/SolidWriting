# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Paragraph and paragraph-property XML, including bookmark/track markers."""

from __future__ import annotations

from dataclasses import replace

from unified_libs.unicode_text.utf16 import u16_index, u16_len, u16_offset, u16_slice
from unified_libs.xml.write import el, escape_text

from solidwriting.formats.docx._document_writer.context import (
    ExportBookmarkMark,
    PartCtx,
    _sdt_id_at,
)
from solidwriting.formats.docx._document_writer.runs import (
    PAGE_TOKEN_TEST,
    field_runs_xml,
    runs_xml,
    sdt_pr_xml,
    single_run,
)
from solidwriting.formats.docx._document_writer.section import sect_pr_xml
from solidwriting.formats.docx.schema_order import PPR_ORDER, order_children
from solidwriting.formats.docx.style_props import (
    para_borders_xml,
    para_core_xml,
    run_props_xml,
    shd_clear_xml,
    shd_fill_xml,
)
from solidwriting.model.document import CharStyle, Paragraph, ParaStyle, Run

_P_ONOFF: tuple[tuple[str, str], ...] = (
    ("widow_control", "w:widowControl"),
    ("suppress_line_numbers", "w:suppressLineNumbers"),
    ("mirror_indents", "w:mirrorIndents"),
    ("adjust_right_ind", "w:adjustRightInd"),
    ("snap_to_grid", "w:snapToGrid"),
    ("suppress_auto_hyphens", "w:suppressAutoHyphens"),
    ("kinsoku", "w:kinsoku"),
    ("overflow_punct", "w:overflowPunct"),
    ("word_wrap", "w:wordWrap"),
    ("top_line_punct", "w:topLinePunct"),
    ("auto_space_de", "w:autoSpaceDE"),
    ("auto_space_dn", "w:autoSpaceDN"),
)


def p_pr_xml(style: ParaStyle, ctx: PartCtx, mark_run: CharStyle | None = None) -> str:
    c: list[str] = []
    if style.named_style:
        c.append(el("w:pStyle", {"w:val": style.named_style}))
    if style.list is not None:
        num_id = ctx.list_id_map.get(style.list.list_id, 0)
        num_inner = el("w:ilvl", {"w:val": style.list.level}) + el("w:numId", {"w:val": num_id})
        if style.list.numbering_change_xml:
            # CT_NumPr's LAST child: the marker BEFORE a tracked renumbering.
            num_inner += style.list.numbering_change_xml
        c.append(el("w:numPr", None, num_inner))
    elif style.list_cleared:
        # Explicit "remove numbering" - numId=0 overrides a list the
        # paragraph's named style would otherwise provide.
        c.append(el("w:numPr", None, el("w:numId", {"w:val": 0})))
    inherited = (
        ctx.inherited_para_by_style.get(style.named_style or "")
        if ctx.inherited_para_by_style is not None
        else None
    )
    if style.page_break_before:
        c.append(el("w:pageBreakBefore"))
    elif inherited and inherited.get("page_break_before") is True:
        c.append(el("w:pageBreakBefore", {"w:val": "0"}))
    if style.keep_with_next:
        c.append(el("w:keepNext"))
    elif inherited and inherited.get("keep_with_next") is True:
        c.append(el("w:keepNext", {"w:val": "0"}))
    if style.keep_lines_together:
        c.append(el("w:keepLines"))
    elif inherited and inherited.get("keep_lines_together") is True:
        c.append(el("w:keepLines", {"w:val": "0"}))
    # Minor paragraph props. Each on/off element is emitted whenever the
    # field is DEFINED; absent stays absent. w:textAlignment is the sole valued element.
    for snake, ooxml_tag in _P_ONOFF:
        v = getattr(style, snake)
        if v is not None:
            c.append(el(ooxml_tag, None if v else {"w:val": "0"}))
    if style.text_alignment:
        c.append(el("w:textAlignment", {"w:val": style.text_alignment}))
    # w:pBdr / w:shd precede spacing/ind/jc in the CT_PPr schema sequence.
    if style.borders is not None:
        c.append(para_borders_xml(style.borders))
    elif style.borders_cleared:
        c.append(el("w:pBdr"))
    if style.shading:
        c.append(shd_fill_xml(style.shading))
    elif style.shading_cleared:
        c.append(shd_clear_xml())

    # bidi / spacing / indent / contextualSpacing / jc / tabs - shared with the TOC
    # generator. :func:`para_core_xml` owns w:bidi (do NOT re-emit it here).
    c.extend(para_core_xml(style, inherited=inherited))

    # The paragraph mark's run props size empty lines on re-import.
    if mark_run is not None:
        c.append(run_props_xml(mark_run))

    # A mid-document section break rides the paragraph that ENDS the section.
    if style.section_break is not None:
        c.append(
            sect_pr_xml(
                style.section_break.props,
                ctx,
                ctx.add_band if ctx.add_band is not None else (lambda _b, _k: ""),
                False,
                style.section_break.type,
            )
        )

    # The format revision, verbatim: PPR_ORDER already lists w:pPrChange, so
    # the schema sort below places it - there is nothing to decode here.
    if style.para_change_xml:
        c.append(style.para_change_xml)

    # OOXML enforces CT_PPr's xsd:sequence - sort to the schema order.
    return el("w:pPr", None, "".join(order_children(c, PPR_ORDER)))


def _mark_rank(m: ExportBookmarkMark) -> tuple[int, int]:
    """Order markers that share an offset. Within one offset a bookmark's END comes before an
    unrelated START, while a comment's START must come before its END - a zero-width comment
    range would otherwise emit its close before its open and OOXML would refuse the pairing.

    A tracked insertion brackets a range too, so it opens AFTER every mark already sitting at
    that offset (those belong outside it) and closes AFTER a comment's end - a comment opened
    inside the insertion must close first - but BEFORE the next insertion opens, so two
    adjacent changes never fuse. A deletion (or a moved-out span) is self-contained (it
    """
    if m.tag in ("moveToRange", "moveFromRange"):
        return (m.offset, 0 if m.kind == "start" else 6)
    if m.tag in ("del", "moveFrom"):
        return (m.offset, 2)
    if m.tag in ("ins", "moveTo"):
        return (m.offset, 5 if m.kind == "start" else 4)
    if m.tag == "comment":
        return (m.offset, 0 if m.kind == "start" else 3)
    return (m.offset, 1 if m.kind == "start" else 0)


def _track_attrs(m: ExportBookmarkMark) -> dict[str, str | int | None]:
    """ECMA-376 CT_TrackChange attributes - w:date rides only when present."""
    attrs: dict[str, str | int | None] = {"w:id": m.id, "w:author": m.author}
    attrs["w:date"] = m.date
    return attrs


def bookmark_el(m: ExportBookmarkMark) -> str:
    if m.tag in ("moveToRange", "moveFromRange"):
        # The range pair that brackets a move: two empty markers sharing the
        # range id, written as SIBLINGS of the move element itself.
        name = "w:moveToRange" if m.tag == "moveToRange" else "w:moveFromRange"
        return el(f"{name}{'Start' if m.kind == 'start' else 'End'}", {"w:id": m.id})
    if m.tag in ("del", "moveFrom"):
        attrs = _track_attrs(m)
        name = "w:del" if m.tag == "del" else "w:moveFrom"
        if not m.text:
            return el(name, attrs)
        # The text never enters the document, so it is restored here, verbatim,
        # in the one run a point marker owns. A deletion spells it w:delText; a
        # moved-out span keeps CT_R, so its run stays w:t.
        return el(
            name,
            attrs,
            el(
                "w:r",
                None,
                el(
                    "w:delText" if m.tag == "del" else "w:t",
                    {"xml:space": "preserve"},
                    escape_text(m.text),
                ),
            ),
        )
    if m.tag in ("ins", "moveTo"):
        attrs = _track_attrs(m)
        name = "w:ins" if m.tag == "ins" else "w:moveTo"
        if m.kind == "start":
            # The builder can only build a BALANCED element, so build one around a
            # sentinel and keep its open half - attribute escaping stays in
            # the single place that owns it.
            return el(name, attrs, "\x00").split("\x00", 1)[0]
        return f"</{name}>"
    if m.tag == "comment":
        if m.kind == "start":
            return el("w:commentRangeStart", {"w:id": m.id})
        # OOXML needs the reference run right after the range end - without it
        # the comment never surfaces as a balloon.
        return el("w:commentRangeEnd", {"w:id": m.id}) + el(
            "w:r", None, el("w:commentReference", {"w:id": m.id})
        )
    if m.kind == "start":
        return el("w:bookmarkStart", {"w:id": m.id, "w:name": m.name or ""})
    return el("w:bookmarkEnd", {"w:id": m.id})


def paragraph_xml(p: Paragraph, ctx: PartCtx) -> str:
    is_empty = all(len(r.text) == 0 for r in p.runs) and not any(
        r.style.footnote_ref or r.style.ruby_xml is not None or r.style.pict_xml is not None
        for r in p.runs
    )
    mark_run = p.runs[0].style if is_empty and p.runs else None
    p_pr = p_pr_xml(p.style, ctx, mark_run)
    runs = () if is_empty else p.runs
    # Bookmark and comment range markers share one offset-ordered stream: they
    # never collide (different ids), and mixing them lets a comment range and a
    # bookmark both split the same run exactly once.
    marks: list[ExportBookmarkMark] = list(ctx.bookmarks_by_block.get(p.id) or ())
    if ctx.comment_marks_by_block:
        marks.extend(ctx.comment_marks_by_block.get(p.id) or ())
    if ctx.revision_marks_by_block:
        marks.extend(ctx.revision_marks_by_block.get(p.id) or ())
    if marks:
        text = "".join(run.text for run in runs)
        text_units = u16_len(text)
        safe_marks: list[ExportBookmarkMark] = []
        for mark in marks:
            if 0 <= mark.offset <= text_units:
                index = u16_index(text, mark.offset)
                before = u16_offset(text, index)
                if before != mark.offset:
                    # XML cannot split a supplementary character. Expand a
                    # range outwards; point markers attach before the character.
                    offset = u16_offset(text, index + 1) if mark.kind == "end" else before
                    ctx.warn("marker-surrogate-boundary-adjusted", p.id)
                    mark = replace(mark, offset=offset)
            safe_marks.append(mark)
        marks = safe_marks
    p_attrs = para_id_attrs(p, ctx)

    if not marks:
        return el("w:p", p_attrs, p_pr + runs_xml(runs, ctx))
    # A paragraph whose runs join an sdt content control can't have markers spliced
    # between its runs - bracket the whole paragraph at block level instead.
    has_inline_sdt = any(r.style.sdt_path for r in runs)
    simple_sdt_ranges = has_inline_sdt and all(
        m.tag in ("bookmark", "comment") for m in marks
    ) and all(not r.style.field_id for r in runs)
    if has_inline_sdt and not simple_sdt_ranges:
        # A point mark (a tracked deletion) is self-contained, so it brackets
        # the paragraph as a whole too rather than vanishing from the stream.
        pre = "".join(bookmark_el(m) for m in marks if m.kind != "end")
        post = "".join(bookmark_el(m) for m in marks if m.kind == "end")
        return pre + el("w:p", p_attrs, p_pr + runs_xml(runs, ctx)) + post
    # Offset-aware: emit each run, inserting markers at run boundaries.
    bookmark_starts = {
        (mark.id, mark.offset) for mark in marks if mark.tag == "bookmark" and mark.kind == "start"
    }
    point_bookmarks = {
        (mark.id, mark.offset)
        for mark in marks
        if mark.tag == "bookmark"
        and mark.kind == "end"
        and (mark.id, mark.offset) in bookmark_starts
    }

    def marker_rank(mark: ExportBookmarkMark) -> tuple[int, int]:
        if mark.tag == "bookmark" and (mark.id, mark.offset) in point_bookmarks:
            # A point bookmark's own start must precede its end, while
            # unrelated ranges ending here retain the normal end-first order.
            return (mark.offset, 1 if mark.kind == "start" else 2)
        return _mark_rank(mark)

    sorted_marks = sorted(marks, key=marker_rank)
    if simple_sdt_ranges:
        # Keep range offsets inside their inline controls. At a control
        # boundary the common ancestry places the marker outside the control
        # being entered or left, while retaining its position in the paragraph.
        tokens: list[tuple[tuple[str, ...], str]] = []
        mi = 0
        cum = 0
        previous: tuple[str, ...] = ()
        for run in runs:
            path = run.style.sdt_path or ()
            common = 0
            while common < min(len(previous), len(path)) and previous[common] == path[common]:
                common += 1
            while mi < len(sorted_marks) and sorted_marks[mi].offset <= cum:
                tokens.append((previous[:common], bookmark_el(sorted_marks[mi])))
                mi += 1
            end = cum + u16_len(run.text)
            pos = cum
            atomic = bool(
                run.style.inline_image or run.style.equation or run.style.symbol
                or run.style.footnote_ref or run.style.endnote_ref
                or run.style.ruby_xml or run.style.pict_xml
                or (ctx.field_tokens and PAGE_TOKEN_TEST.search(run.text))
            )
            while not atomic and mi < len(sorted_marks) and sorted_marks[mi].offset < end:
                at = sorted_marks[mi].offset
                if at > pos:
                    tokens.append((path, single_run(
                        replace(run, text=u16_slice(run.text, pos - cum, at - cum)), ctx
                    )))
                tokens.append((path, bookmark_el(sorted_marks[mi])))
                mi += 1
                pos = at
            if pos < end or not run.text:
                piece = run if atomic or not run.text else replace(
                    run, text=u16_slice(run.text, pos - cum)
                )
                tokens.append((path, single_run(piece, ctx)))
            cum = end
            previous = path
        while mi < len(sorted_marks):
            tokens.append(((), bookmark_el(sorted_marks[mi])))
            mi += 1

        def emit_tokens(items: list[tuple[tuple[str, ...], str]], depth: int) -> str:
            out = ""
            i = 0
            while i < len(items):
                path, xml = items[i]
                if len(path) <= depth:
                    out += xml
                    i += 1
                    continue
                sdt_id = path[depth]
                j = i + 1
                while j < len(items) and _sdt_id_at(items[j][0], depth) == sdt_id:
                    j += 1
                out += el(
                    "w:sdt", None,
                    sdt_pr_xml(ctx.sdts.get(sdt_id))
                    + el("w:sdtContent", None, emit_tokens(items[i:j], depth + 1)),
                )
                i = j
            return out

        return el("w:p", p_attrs, p_pr + emit_tokens(tokens, 0))
    body = p_pr
    cum = 0
    mi = 0

    def flush(upto: int) -> None:
        nonlocal body, mi
        while mi < len(sorted_marks) and sorted_marks[mi].offset <= upto:
            body += bookmark_el(sorted_marks[mi])
            mi += 1

    ri = 0
    while ri < len(runs):
        flush(cum)
        # Keep inline fields whole: emit the contiguous field_id-tagged runs
        # as one complex field (begin/instr/separate/result/end) via fieldRunsXml.
        fid = runs[ri].style.field_id
        fields = ctx.fields if ctx.fields is not None else {}
        defn = fields.get(fid) if fid else None  # noqa: A001
        if fid and defn is not None and getattr(defn, "kind", None) in ("builtin", "custom"):
            seg: list[Run] = []
            while ri < len(runs) and runs[ri].style.field_id == fid:
                seg.append(runs[ri])
                cum += u16_len(runs[ri].text)
                ri += 1
            body += field_runs_xml(seg, ctx)
        else:
            run = runs[ri]
            end = cum + u16_len(run.text)
            # Split a plain run at any bookmark marker that falls strictly inside it.
            # Atomic runs are never split - a marker inside a field, equation, symbol,
            # note reference, or page-number token flushes at the boundary.
            s = run.style
            atomic = bool(
                s.equation
                or s.symbol
                or s.footnote_ref
                or s.endnote_ref
                or s.inline_image
                or (ctx.field_tokens and PAGE_TOKEN_TEST.search(run.text))
            )
            if not atomic and mi < len(sorted_marks) and sorted_marks[mi].offset < end:
                pos = cum
                while mi < len(sorted_marks) and sorted_marks[mi].offset < end:
                    at = sorted_marks[mi].offset
                    if at > pos:
                        body += single_run(
                            replace(run, text=u16_slice(run.text, pos - cum, at - cum)), ctx
                        )
                    flush(at)  # emit the marker(s) exactly at this offset, mid-run
                    pos = at
                if pos < end:
                    body += single_run(replace(run, text=u16_slice(run.text, pos - cum)), ctx)
            else:
                body += single_run(run, ctx)
            cum = end
            ri += 1
    flush(cum)
    while mi < len(sorted_marks):  # trailing markers past text end
        body += bookmark_el(sorted_marks[mi])
        mi += 1
    return el("w:p", p_attrs, body)


def para_id_attrs(p: Paragraph, ctx: PartCtx) -> dict[str, str] | None:
    if not p.para_id or p.para_id in ctx.seen_para_ids:
        return None
    ctx.seen_para_ids.add(p.para_id)
    a: dict[str, str] = {"w14:paraId": p.para_id}
    if p.text_id:
        a["w14:textId"] = p.text_id
    return a
