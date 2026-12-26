# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run parsing, run-content dispatch, and run-property link backfill for the DOCX parser."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Final

from solidwriting.formats.docx._parser.drawing import parse_drawing
from solidwriting.formats.docx._parser.fields import anchor_from_instr, handle_fld_char
from solidwriting.formats.docx._parser.state import (
    _RE_INT_HEX,
    _RE_TOC,
    FieldState,
    ParseCtx,
)
from solidwriting.formats.docx._parser.vml import parse_vml_pict
from solidwriting.formats.docx.props import decode_run_props
from solidwriting.formats.docx.types import (
    IRInline,
    IRInlineBreak,
    IRInlineImage,
    IRInlineMath,
    IRInlineRun,
    IRRunProps,
    IRSymbol,
)
from solidwriting.formats.docx.xml import XmlNode, attr, children, el, find_deep, text_of

# Clone cache for link backfill: ``dataclasses.replace`` re-inits all 47
# fields (~8.7us) while schema sample shows only 6 distinct link-prop targets, so
# the field-value tuple is cached per target and one slot is overwritten
# (~2.7us = ~35ms saved per import). The strong ref keeps ``id()`` unique;
# IRRunProps is never mutated (clone-on-write everywhere), so cached
# tuples never go stale.
_PROPS_TPL_CACHE: dict[int, tuple[IRRunProps, tuple[Any, ...]]] = {}
_PROPS_TPL_MAX = 16384
_PROPS_FIELDS: Final = tuple(IRRunProps.__dataclass_fields__)
_PROPS_FIELD_IDX: Final = {name: i for i, name in enumerate(_PROPS_FIELDS)}


def _clone_run_props(target: IRRunProps, field: str, value: str | None) -> IRRunProps:
    """
    ``replace(target, field=value)`` without the 47-keyword rebuild: reuse
    the target's cached value tuple, overwrite one slot, construct
    positionally. Verbatim-equal to ``dataclasses.replace`` output.
    """
    key = id(target)
    hit = _PROPS_TPL_CACHE.get(key)
    if hit is not None and hit[0] is target:
        vals = list(hit[1])
    else:
        vals = [getattr(target, name) for name in _PROPS_FIELDS]
        if len(_PROPS_TPL_CACHE) >= _PROPS_TPL_MAX:
            _PROPS_TPL_CACHE.clear()
        _PROPS_TPL_CACHE[key] = (target, tuple(vals))
    vals[_PROPS_FIELD_IDX[field]] = value
    return IRRunProps(*vals)


def backfill_link(out: list[IRInline], start: int, rel_id: str | None, anchor: str | None) -> None:
    for i in range(start, len(out)):
        inl = out[i]
        target: IRRunProps | None
        if isinstance(inl, IRInlineRun):
            target = inl.props
        elif isinstance(inl, (IRInlineMath, IRInlineImage, IRInlineBreak)):
            target = inl.props
            if target is None:
                target = IRRunProps()
                out[i] = replace(inl, props=target)
        else:
            continue
        if target is None:
            continue
        if rel_id:
            out[i] = replace(inl, props=_clone_run_props(target, "link_rel_id", rel_id))
        elif anchor:
            out[i] = replace(inl, props=_clone_run_props(target, "link_anchor", anchor))


def first_run_props(container: XmlNode) -> IRRunProps:
    """
    Props of the first run inside a container - would style synthesized
    field-token runs like the field's visible result.
    """
    run = find_deep(container, "w:r")
    r_pr = el(run, "w:rPr") if run is not None else None
    return decode_run_props(r_pr) if r_pr is not None else IRRunProps()


# Shared props for runs without ``w:rPr`` (the majority: ~51k of 81.9k per
# document). Readers only ever consume values (frozen dataclass, no identity
# checks), so one instance stands in for all of them - decode instances are
# shared too (equal ``w:rPr`` content maps to one props memo entry), so both
# write sites below clone-on-write universally instead of stamping in place.
_EMPTY_RUN_PROPS: Final = IRRunProps()


def parse_run(r: XmlNode, out: list[IRInline], ctx: ParseCtx, field: FieldState) -> None:
    """
    A single w:r can hold many content children (w:t, w:tab, w:br, …). Text
    accumulates into one IR run; breaks flush and emit a break marker.
    """
    r_pr = el(r, "w:rPr")
    props = decode_run_props(r_pr) if r_pr is not None else _EMPTY_RUN_PROPS
    # Snapshot the open inline-control ancestry onto every run this w:r
    # produces.
    start_idx = len(out)
    sdt_path = tuple(ctx.inline_sdt_stack) if ctx.inline_sdt_stack else None
    text = ""

    def flush() -> None:
        nonlocal text, props
        if len(text) > 0:
            # Tag a PAGEREF's cached result (the page number) with its
            # in-document anchor so TOC entries lacking a surrounding
            # hyperlink still map to their heading. A real hyperlink wrapper
            # overrides this afterwards (same target).
            if (
                field.pageref_anchor is not None
                and props.link_anchor is None
                and props.link_rel_id is None
            ):
                # object in place so the anchor reaches every run the w:r
                # produced - including ones flushed before the anchor was
                # known. Props instances are shared across w:r's with equal
                # content (props memo) and with this module's empty singleton,
                # so clone instead: this w:r's appends are moved onto the
                # clone so they see the same value, while other w:r's keep the
                # unstamped original.
                original = props
                props = replace(props, link_anchor=field.pageref_anchor)
                for i in range(start_idx, len(out)):
                    inl = out[i]
                    if isinstance(inl, IRInlineRun) and inl.props is original:
                        out[i] = replace(inl, props=props)
            out.append(
                IRInlineRun(
                    text=text,
                    props=props,
                    field_id=field.result_field_id if field.result_field_id else None,
                )
            )
        text = ""

    def walk_content(nodes: tuple[XmlNode, ...]) -> None:
        nonlocal text
        for node in nodes:
            tag = node.tagName
            if tag == "w:t":
                if not field.suppress_result:
                    text += text_of(node)
            elif tag == "w:tab":
                if not field.suppress_result:
                    # policy (fixed spaces) applied in map_to_model
                    text += "\t"
            elif tag == "w:ptab":
                if not field.suppress_result:
                    # Positioned tab (header/footer chrome): anchors the text
                    # that follows to the margin center/right edge instead of
                    # the paragraph's tab-stop chain (OOXML ignores stops for
                    # these). Margin-relative alignments become C0 sentinels
                    # (\x02 = center, \x03 = right) - real w:t text can never
                    # contain them - and the layout/export sides resolve the
                    # sentinels back; left/indent-relative degrades to a tab.
                    if attr(node, "w:relativeTo") != "margin":
                        text += "\t"
                    elif attr(node, "w:alignment") == "right":
                        text += "\x03"
                    else:
                        text += "\x02"
            elif tag == "w:br":
                if field.depth > 0 and not field.suppress_result and field.result_field_id is None:
                    continue
                flush()
                br_type = attr(node, "w:type")
                if br_type == "page":
                    out.append(
                        IRInlineBreak(
                            page=True,
                            props=props,
                            sdt_path=sdt_path,
                            field_id=field.result_field_id or None,
                        )
                    )
                elif br_type == "column":
                    out.append(
                        IRInlineBreak(
                            column=True,
                            props=props,
                            sdt_path=sdt_path,
                            field_id=field.result_field_id or None,
                        )
                    )
                else:
                    out.append(
                        IRInlineBreak(
                            props=props,
                            sdt_path=sdt_path,
                            field_id=field.result_field_id or None,
                        )
                    )
            elif tag == "w:cr":
                if field.depth > 0 and not field.suppress_result and field.result_field_id is None:
                    continue
                flush()
                out.append(
                    IRInlineBreak(
                        props=props,
                        sdt_path=sdt_path,
                        field_id=field.result_field_id or None,
                    )
                )
            elif tag == "w:noBreakHyphen":
                text += "‑"
            elif str.__eq__(tag, "w:softHyphen") is True:
                if not field.suppress_result:
                    text += "\u00ad"
            elif tag == "w:sym":
                # A symbol-font glyph (font + hex code point). Flush pending
                # text, then emit a standalone run carrying the symbol marker.
                font = attr(node, "w:font")
                char_hex = attr(node, "w:char")
                if font and char_hex:
                    flush()
                    out.append(
                        IRInlineRun(
                            text=symbol_glyph(char_hex),
                            props=replace(
                                props, symbol=IRSymbol(font=font, char=char_hex.upper())
                            ),
                            field_id=(
                                field.result_field_id if field.result_field_id else None
                            ),
                        )
                    )
            elif tag == "w:drawing":
                flush()
                image = parse_drawing(node, ctx)
                if image is not None:
                    if isinstance(image, IRInlineImage):
                        image = replace(
                            image, props=props, sdt_path=sdt_path,
                            field_id=field.result_field_id,
                        )
                    out.append(image)
            elif tag == "w:pict":
                flush()
                image = parse_vml_pict(node, ctx)
                if image is not None:
                    if isinstance(image, IRInlineImage):
                        image = replace(
                            image, props=props, sdt_path=sdt_path,
                            field_id=field.result_field_id,
                        )
                    out.append(image)
            elif tag == "w:object":
                ctx.warnings.add("objects-skipped", "Embedded OLE objects are not imported.")
            elif tag == "w:instrText":
                if field.depth > 0:
                    field.instr += text_of(node)
                    # A TOC entry's HYPERLINK/PAGEREF target - remember it so
                    # the cached result runs (label + page number) get tagged
                    # as in-document links, even when nested.
                    anchor = anchor_from_instr(field.instr)
                    if anchor:
                        field.pageref_anchor = anchor
                    # The paragraph's own TOC field instruction (first wins).
                    t = text_of(node)
                    if field.toc_instr is None and _RE_TOC.search(t) is not None:
                        field.toc_instr = t
                # Block-scoped custom-field tracker: accumulate the TOP-level
                # field's instruction (nested fields' instrText belongs to
                # them, not the field whose result region we're capturing).
                if ctx.track_fields and ctx.field_track.depth == 1:
                    ctx.field_track.top_instr += text_of(node)
            elif tag == "w:fldChar":
                handle_fld_char(node, props, out, ctx, field)
            elif tag == "mc:AlternateContent":
                # OOXML wraps newer markup (drawings, groups) in
                # AlternateContent: mc:Choice carries the real content,
                # mc:Fallback a legacy stand-in.
                choice = el(node, "mc:Choice")
                if choice is None:
                    choice = el(node, "mc:Fallback")
                if choice is not None:
                    walk_content(children(choice))
            elif tag == "w:footnoteReference":
                # The marker run: text becomes the note number in map_to_model.
                fn_id = attr(node, "w:id")
                if fn_id is not None:
                    flush()
                    out.append(
                        IRInlineRun(text="", props=replace(props, footnote_id=fn_id))
                    )
            elif tag == "w:endnoteReference":
                # The marker run: text becomes the note number in map_to_model.
                en_id = attr(node, "w:id")
                if en_id is not None:
                    flush()
                    out.append(
                        IRInlineRun(text="", props=replace(props, endnote_id=en_id))
                    )
            # w:footnoteRef / w:endnoteRef - the auto-number placeholder inside
            # a note BODY; the engine paints it. w:rPr and
            # w:lastRenderedPageBreak are ignored.

    nodes = children(r)
    if (
        len(nodes) == 2
        and type(nodes[0]) is XmlNode
        and type(nodes[1]) is XmlNode
        and type(nodes[0].tagName) is str
        and type(nodes[1].tagName) is str
        and nodes[0].tagName == "w:rPr"
        and nodes[1].tagName == "w:t"
    ):
        if not field.suppress_result:
            text += text_of(nodes[1])
    else:
        walk_content(nodes)
    flush()
    if sdt_path is not None:
        # stamps ``inl.sdt_path`` on the runs already pushed
        # - rebuild them instead (they were all created above, so
        # none can share an sdt_path from a nested call).
        for i in range(start_idx, len(out)):
            inl = out[i]
            if isinstance(inl, IRInlineRun):
                out[i] = replace(inl, sdt_path=sdt_path)


def symbol_glyph(char_hex: str) -> str:
    """
    Decode a w:sym/@w:char hex code point to its glyph. OOXML stores symbol-
    font glyphs in the Private-Use range (e.g. "F0E0"). Falls back to a
    replacement char for an unparseable code.
    """
    cp = parse_int_hex(char_hex)
    # Guard the full valid code-point range; a malformed w:char above 0x10FFFF
    # must fall back instead of aborting.
    if cp is None or cp <= 0 or cp > 0x10FFFF:
        return "�"
    return chr(cp)


def parse_int_hex(text: str) -> int | None:
    """Parse a base-16 integer; ``None`` when the text holds no digits.
    Faithful to V8: leading ES whitespace, an optional sign, an optional
    ``0x``/``0X`` prefix, then digits up to the first non-digit."""
    m = _RE_INT_HEX.match(text)
    if m is None:
        return None
    value = int(m.group(2), 16)
    return -value if m.group(1) == "-" else value
