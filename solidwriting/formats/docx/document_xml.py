# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
The inverse of the importer's ``document_parser`` + ``map_to_model``: each model
field maps back to the ``w:*`` element the decoder reads, so a written file
re-imports to an equal model.

Runs carry FULL direct formatting (every toggle explicit on/off, font, size,
color) so a paragraph's ``w:pStyle`` can't leak run properties back through the
cascade on re-import. Paragraph styles ride as ``w:pStyle`` only.

No Qt, no I/O.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.mathml.to_omml import mathml_to_omml
from unified_libs.unicode_text.utf16 import u16_index, u16_len, u16_offset, u16_slice
from unified_libs.xml.write import WML_NS, XML_DECL, el, escape_text, text_el

from solidwriting.formats.docx.mappings import border_edge_xml, hex_color
from solidwriting.formats.docx.media_pack import MediaManager
from solidwriting.formats.docx.rel_writer import REL, RelManager
from solidwriting.formats.docx.schema_order import (
    PPR_ORDER,
    SECTPR_ORDER,
    TCPR_ORDER,
    order_children,
)
from solidwriting.formats.docx.style_props import (
    para_borders_xml,
    para_core_xml,
    run_props_xml,
    shd_clear_xml,
    shd_fill_xml,
)
from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.export_units import (
    px_to_eighth_points,
    px_to_emu,
    px_to_half_points,
    px_to_twips,
)
from solidwriting.layout.block_registry import get_block_type
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    Block,
    CellBorder,
    CellBorders,
    CellMargin,
    CharStyle,
    ColumnsSpec,
    CustomBlock,
    EquationBlock,
    ImageBlock,
    PageBorderEdge,
    PageBorders,
    Paragraph,
    ParaStyle,
    RowProps,
    Run,
    SectionBreakType,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeGroup,
    ShapeGroupChild,
    ShapePath,
    ShapeStrokeNone,
    TableBlock,
    TableBorders,
    TableCell,
    TableCondOverrides,
    TableRow,
)
from solidwriting.model.sdt import SdtProps
from solidwriting.model.toc import in_range, parse_toc_instruction

__all__ = [
    "AddBandPart",
    "ExportBookmarkMark",
    "PartCtx",
    "block_xml",
    "build_document_xml",
    "emit_blocks",
    "emit_leaf_blocks",
    "field_region_xml",
    "iter_document_xml",
    "iter_emit_blocks",
    "iter_leaf_blocks",
    "iter_toc_field_xml",
    "image_paragraph_xml",
    "paragraph_xml",
    "run_content",
    "runs_xml",
    "sect_pr_xml",
    "toc_field_xml",
]

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Part context

@dataclass(frozen=True, slots=True)
class ExportBookmarkMark:
    """
    One start/end marker anchored at a UTF-16 offset of a model block.

    ``tag`` selects the OOXML spelling: ``"bookmark"`` (the default, so every
    existing call site keeps its meaning) emits ``w:bookmarkStart/End``, while
    ``"comment"`` emits ``w:commentRangeStart/End`` plus, for an end, the
    ``w:commentReference`` run Word requires to show the balloon. ``"ins"``
    brackets a tracked insertion with ``w:ins`` open/close tags and ``"del"``
    is a self-contained point that restores a tracked deletion in place;
    ``"moveTo"``/``"moveFrom"`` are the move-tracking pair with the same two
    shapes.
    """

    id: int
    kind: Literal["start", "end", "point"]
    offset: int
    name: str | None = None
    tag: Literal[
        "bookmark",
        "comment",
        "ins",
        "del",
        "moveTo",
        "moveFrom",
        "moveToRange",
        "moveFromRange",
    ] = "bookmark"
    # Tracked-change attribution (ins/del/moveTo/moveFrom) - ECMA-376
    # CT_TrackChange.
    author: str = ""
    date: str | None = None
    # Point payload (del / moveFrom): it is not part of the document, so the
    # record carries it and the writer re-emits it verbatim - as w:delText for
    # a deletion, as w:t for a move-out (its runs stay CT_R).
    text: str = ""
    # ``w:moveFromRangeStart``/``w:moveToRangeStart`` id for the range pair
    # that brackets this move. Word writes the two markers as siblings of the
    # move element and pairs them on this id.
    range_id: str | None = None


@dataclass(frozen=True, slots=True)
class PartCtx:
    """
    Everything one emitted part (the body, or one header/footer band) needs:
    its relationship/media managers, the shared id allocators, and the
    document-wide registries (bookmarks, numIds, seen para/drawing ids).
    """

    rels: RelManager
    media: MediaManager
    warn: Callable[[str, str | None], None]
    sdts: Mapping[str, SdtProps]
    # Doc-wide unique ids for w:bookmarkStart / w:footnoteReference fallbacks.
    nextId: Callable[[], int]  # noqa: N815
    # model blockId -> bookmark start/end markers anchored there (body + bands).
    bookmarks_by_block: dict[str, list[ExportBookmarkMark]]
    # model list id -> Word-valid integer numId (shared with numbering.xml).
    list_id_map: Mapping[str, int]
    # Doc-wide set of already-emitted w14:paraId values (unique per document).
    seen_para_ids: set[str]
    # Same, for wp14:anchorId (drawing identity).
    seen_drawing_ids: set[str]
    # Header/footer parts: {page}/{pages} run text becomes live PAGE/NUMPAGES
    # fields. In the body those tokens stay literal text.
    field_tokens: bool | None = None
    # Heading blockId → displayed page number, from a layout pass.
    toc_pages: Mapping[str, int] | None = None
    # Band-part registrar for mid-document section breaks inside w:pPr/w:sectPr.
    add_band: AddBandPart | None = None
    # Ensure the heading block has a bookmark (synthesizing one if needed) and
    # return its name; ``None`` when the target block doesn't exist.
    ensure_toc_bookmark: Callable[[str], str | None] | None = None
    # The document's preserved ``TOC`` field instruction, re-emitted verbatim.
    toc_instruction: str | None = None
    # Custom (non-built-in) fields keyed by id.
    fields: Mapping[str, object] | None = None
    # model blockId -> comment range start/end markers anchored there. Defaulted
    # and LAST so every existing positional construction keeps its meaning; a
    # header/footer band ctx (which never sees comments) simply leaves it None.
    comment_marks_by_block: dict[str, list[ExportBookmarkMark]] | None = None
    # model blockId -> tracked-change markers anchored there (body + bands).
    revision_marks_by_block: dict[str, list[ExportBookmarkMark]] | None = None


AddBandPart = Callable[[Sequence[Block], Literal["header", "footer"]], str]


# ---------------------------------------------------------------------------
# Runs


# Run text carries tab characters: "\t" = ordinary tab (stop chain),
# "\x02"/"\x03" = w:ptab sentinels from the importer (margin-center/right
# positioned tabs, header/footer chrome). Split on all three; each separator
# round-trips to its own element (C0 controls are illegal in XML text, so
# they can never collide with real content).
_RUN_SEP_RE = re.compile("([\t\x02\x03\u2028\u00ad])")  # capture group = split keeps separators
_RUN_SEP_ELS: dict[str, str] = {
    "\t": el("w:tab"),
    "\x02": el("w:ptab", {"w:relativeTo": "margin", "w:alignment": "center"}),
    "\x03": el("w:ptab", {"w:relativeTo": "margin", "w:alignment": "right"}),
    SOFT_LINE_BREAK: el("w:br"),
    "\u00ad": el("w:softHyphen"),
}


def run_content(text: str) -> str:
    if len(text) == 0:
        return ""
    out = ""
    for i, piece in enumerate(_RUN_SEP_RE.split(text)):
        if i % 2 == 1:
            # Odd-index parts are the separators themselves.
            out += _RUN_SEP_ELS[piece]
        elif len(piece) > 0:
            out += text_el(piece)
    return out


# Page-number tokens the layout substitutes per page ({page}, {page:roman}, …,
# {pages}). On export they become live PAGE/NUMPAGES fields - the inverse of the
# importer's field token contract.
PAGE_TOKEN_RE = re.compile(r"\{(page(?::(?:roman|Roman|alpha|Alpha))?|pages)\}")
PAGE_TOKEN_TEST = re.compile(r"\{(?:page(?::(?:roman|Roman|alpha|Alpha))?|pages)\}")

_PAGE_FMT: dict[str, str] = {
    "roman": " \\* roman",
    "Roman": " \\* ROMAN",
    "alpha": " \\* alphabetic",
    "Alpha": " \\* ALPHABETIC",
}


def field_instr(token: str) -> str:
    if token == "pages":
        return " NUMPAGES \\* MERGEFORMAT "
    fmt = token[token.index(":") + 1 :] if ":" in token else None
    return f" PAGE{_PAGE_FMT.get(fmt or '', '')} \\* MERGEFORMAT "


def run_body_with_fields(text: str, r_pr: str) -> str:
    """
    Serialize a run's text, emitting each page-number token as a
    ``w:fldSimple`` field (carrying the run's rPr) and the literal segments
    around it as plain runs.
    """
    out = ""
    last = 0
    for m in PAGE_TOKEN_RE.finditer(text):
        if m.start() > last:
            out += el("w:r", None, r_pr + run_content(text[last : m.start()]))
        out += el("w:fldSimple", {"w:instr": field_instr(m.group(1))}, el("w:r", None, r_pr))
        last = m.end()
    if last < len(text):
        out += el("w:r", None, r_pr + run_content(text[last:]))
    return out


def single_run(run: Run, ctx: PartCtx) -> str:
    s = run.style
    if s.inline_image is not None:
        image = s.inline_image
        block = ImageBlock(
            id="", revision=0, src=image.src, width_px=image.width_px,
            height_px=image.height_px, align="left", media_id=image.media_id,
            external_src=image.external_src, svg_src=image.svg_src,
            svg_media_id=image.svg_media_id, crop=image.crop, rotation=image.rotation,
            drawing_id=image.drawing_id,
        )
        drawing = image_paragraph_xml(
            block, ctx, inline=True, run_properties=run_props_xml(s, run.text)
        )
        if not drawing or not s.link:
            return drawing
        if s.link.startswith("#"):
            return el("w:hyperlink", {"w:anchor": s.link[1:]}, drawing)
        link_id = ctx.rels.add(REL["hyperlink"], s.link, True)
        return el("w:hyperlink", {"r:id": link_id}, drawing)
    # Inline equation: the run is a single U+FFFC carrying MathML; emit inline OMML
    # (m:oMath, a valid sibling of w:r in the paragraph) instead of a text run.
    if s.equation is not None:
        o_math = mathml_to_omml(replace(s.equation, display=False))
        if s.link:
            if s.link.startswith("#"):
                return el("w:hyperlink", {"w:anchor": s.link[1:]}, o_math)
            link_id = ctx.rels.add(REL["hyperlink"], s.link, True)
            return el("w:hyperlink", {"r:id": link_id}, o_math)
        return o_math
    # Ruby (w:ruby): the annotation subtree is kept verbatim on CharStyle.ruby_xml.
    # Re-emit it unchanged instead of a text run; Ruby island runs carry no field,
    # no sdt and no hyperlink, so flat grouping is undisturbed.
    if s.ruby_xml is not None:
        return s.ruby_xml
    # VML horizontal rule (w:pict, o:hr): the subtree is kept verbatim on
    # CharStyle.pict_xml. Re-emit it unchanged inside a run (the source
    # w:pict lives inside w:r); Pict runs carry no field, no sdt and no
    # hyperlink, so flat grouping is undisturbed.
    if s.pict_xml is not None:
        return el("w:r", None, s.pict_xml)
    r_pr = run_props_xml(s, run.text)
    if s.symbol is not None:
        # Symbol-font glyph: re-emit w:sym (font + hex code point) instead of w:t.
        return el(
            "w:r",
            None,
            r_pr + el("w:sym", {"w:font": s.symbol.font, "w:char": s.symbol.char}),
        )
    if s.footnote_ref:
        # model footnoteRef "fn<docxId>" -> w:footnoteReference w:id="<docxId>".
        docx_id = re.sub(r"^fn", "", s.footnote_ref)
        return el("w:r", None, r_pr + el("w:footnoteReference", {"w:id": docx_id}))
    if s.endnote_ref:
        # model endnoteRef "en<docxId>" -> w:endnoteReference w:id="<docxId>".
        docx_id = re.sub(r"^en", "", s.endnote_ref)
        return el("w:r", None, r_pr + el("w:endnoteReference", {"w:id": docx_id}))
    # Page-number tokens -> live PAGE/NUMPAGES fields (header/footer only). Skipped
    # inside hyperlinks so the wrapper logic below stays simple.
    if ctx.field_tokens and not s.link and PAGE_TOKEN_TEST.search(run.text):
        return run_body_with_fields(run.text, r_pr)
    r = el("w:r", None, r_pr + run_content(run.text))
    # Hyperlink wrapper. Anchor (#name) is in-document; otherwise an external rel.
    if s.link:
        if s.link.startswith("#"):
            return el("w:hyperlink", {"w:anchor": s.link[1:]}, r)
        link_id = ctx.rels.add(REL["hyperlink"], s.link, True)
        return el("w:hyperlink", {"r:id": link_id}, r)
    return r


def runs_xml(runs: Sequence[Run], ctx: PartCtx) -> str:
    return nest_run_sdt(runs, 0, ctx)


def _sdt_id_at(path: tuple[str, ...] | None, depth: int) -> str | None:
    if path is None or depth >= len(path):
        return None
    return path[depth]


def nest_run_sdt(runs: Sequence[Run], depth: int, ctx: PartCtx) -> str:
    out = ""
    i = 0
    while i < len(runs):
        path = runs[i].style.sdt_path
        if not path or len(path) <= depth:
            seg: list[Run] = []
            while i < len(runs) and len(runs[i].style.sdt_path or ()) <= depth:
                seg.append(runs[i])
                i += 1
            out += field_runs_xml(seg, ctx)
        else:
            sdt_id = path[depth]
            seg = []
            while i < len(runs) and _sdt_id_at(runs[i].style.sdt_path, depth) == sdt_id:
                seg.append(runs[i])
                i += 1
            props = ctx.sdts.get(sdt_id)
            out += el(
                "w:sdt",
                None,
                sdt_pr_xml(props) + el("w:sdtContent", None, nest_run_sdt(seg, depth + 1, ctx)),
            )
    return out


def fld_run(kind: Literal["begin", "separate", "end"], *, dirty: bool = False) -> str:
    attrs: dict[str, str] = {"w:fldCharType": kind}
    if dirty:
        # Word carries w:dirty on the BEGIN marker alone, spelled `true`.
        attrs["w:dirty"] = "true"
    return el("w:r", None, el("w:fldChar", attrs))


def instr_run(instr: str) -> str:
    return el(
        "w:r",
        None,
        el("w:instrText", {"xml:space": "preserve"}, escape_text(instr)),
    )


def field_runs_xml(runs: Sequence[Run], ctx: PartCtx) -> str:
    out = ""
    i = 0
    while i < len(runs):
        fid = runs[i].style.field_id
        fields = ctx.fields if ctx.fields is not None else {}
        defn = fields.get(fid) if fid else None  # noqa: A001
        if fid and defn is not None and getattr(defn, "kind", None) in ("builtin", "custom"):
            j = i
            seg: list[Run] = []
            while j < len(runs) and runs[j].style.field_id == fid:
                seg.append(runs[j])
                j += 1
            spec = getattr(defn, "spec", None)
            is_token = spec is not None and getattr(spec, "type", None) in ("PAGE", "NUMPAGES")
            result = "".join(
                el(
                    "w:r",
                    None,
                    run_props_xml(r.style, r.text) + ("" if is_token else run_content(r.text)),
                )
                for r in seg
            )
            out += (
                fld_run("begin", dirty=bool(getattr(defn, "dirty", False)))
                + instr_run(getattr(defn, "instruction", ""))
                + fld_run("separate")
                + result
                + fld_run("end")
            )
            i = j
        else:
            out += single_run(runs[i], ctx)
            i += 1
    return out


def sdt_pr_xml(props: SdtProps | None) -> str:
    if props is None:
        return el("w:sdtPr")
    c: list[str] = []
    if props.alias:
        c.append(el("w:alias", {"w:val": props.alias}))
    if props.tag:
        c.append(el("w:tag", {"w:val": props.tag}))
    # w:lock is a metadata child and MUST precede the control-type element.
    if props.lock_content or props.lock_control:
        if props.lock_content and props.lock_control:
            v = "sdtContentLocked"
        elif props.lock_content:
            v = "contentLocked"
        else:
            v = "sdtLocked"
        c.append(el("w:lock", {"w:val": v}))
    if props.placeholder:
        c.append(el("w:showingPlcHdr"))
    if props.type == "plainText":
        c.append(el("w:text"))
    elif props.type in ("dropDown", "comboBox"):
        items = "".join(
            el("w:listItem", {"w:displayText": it.display, "w:value": it.value})
            for it in (props.list_items or ())
        )
        c.append(el("w:dropDownList" if props.type == "dropDown" else "w:comboBox", None, items))
    elif props.type == "date":
        c.append(
            el(
                "w:date",
                None,
                el("w:dateFormat", {"w:val": props.date_format}) if props.date_format else "",
            )
        )
    elif props.type == "checkbox":
        box = [el("w14:checked", {"w14:val": "1" if props.checked else "0"})]
        if props.checked_symbol:
            box.append(
                el(
                    "w14:checkedState",
                    {"w14:font": props.checked_symbol.font, "w14:val": props.checked_symbol.val},
                )
            )
        if props.unchecked_symbol:
            box.append(
                el(
                    "w14:uncheckedState",
                    {
                        "w14:font": props.unchecked_symbol.font,
                        "w14:val": props.unchecked_symbol.val,
                    },
                )
            )
        c.append(el("w14:checkbox", None, "".join(box)))
    return el("w:sdtPr", None, "".join(c))


# ---------------------------------------------------------------------------
# Paragraphs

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
    if style.page_break_before:
        c.append(el("w:pageBreakBefore"))
    if style.keep_with_next:
        c.append(el("w:keepNext"))
    if style.keep_lines_together:
        c.append(el("w:keepLines"))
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
    c.extend(para_core_xml(style))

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

    # Word enforces CT_PPr's xsd:sequence - sort to the schema order.
    return el("w:pPr", None, "".join(order_children(c, PPR_ORDER)))


def _mark_rank(m: ExportBookmarkMark) -> tuple[int, int]:
    """Order markers that share an offset. Within one offset a bookmark's END comes before an
    unrelated START, while a comment's START must come before its END - a zero-width comment
    range would otherwise emit its close before its open and Word would refuse the pairing.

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
        # Word needs the reference run right after the range end - without it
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


def drawing_id_attrs(drawing_id: object, ctx: PartCtx) -> dict[str, str]:
    anchor_id = getattr(drawing_id, "anchor_id", None)
    if not anchor_id or anchor_id in ctx.seen_drawing_ids:
        return {}
    ctx.seen_drawing_ids.add(anchor_id)
    a: dict[str, str] = {"wp14:anchorId": anchor_id}
    edit_id = getattr(drawing_id, "edit_id", None)
    if edit_id:
        a["wp14:editId"] = edit_id
    return a


# ---------------------------------------------------------------------------
# Tables


def borders_xml(tag: str, b: CellBorders | TableBorders) -> str:
    # CT_TblBorders / CT_TcBorders share the top/left/bottom/right prefix; the two
    # interior edges (insideH/insideV) follow and exist only on table-level borders.
    inner = (
        border_edge_xml("top", b.top)
        + border_edge_xml("left", b.left)
        + border_edge_xml("bottom", b.bottom)
        + border_edge_xml("right", b.right)
        + border_edge_xml("insideH", getattr(b, "inside_h", None))
        + border_edge_xml("insideV", getattr(b, "inside_v", None))
    )
    # Always emit the element when a borders object is present, even with no edges:
    # an empty <w:tcBorders/> is the author's explicit "no borders".
    return el(tag, None, inner)


def cell_xml(cell: TableCell, ctx: PartCtx, v_merge_restart: bool = False) -> str:
    pr: list[str] = []
    # w:tcW preferred width (precedes w:gridSpan per CT_TcPr). pct: px holds the
    # 0..1 fraction of the table width → fiftieths of a percent.
    if cell.preferred_width is not None:
        w = cell.preferred_width
        if w.type == "pct":
            pr.append(el("w:tcW", {"w:w": _round_half_up(w.px * 5000), "w:type": "pct"}))
        else:
            pr.append(el("w:tcW", {"w:w": px_to_twips(w.px), "w:type": "dxa"}))
    if cell.col_span and cell.col_span > 1:
        pr.append(el("w:gridSpan", {"w:val": cell.col_span}))
    # vMerge restart opens a vertical merge whose continue cells are synthesized in
    # the rows below (see table_xml). gridSpan precedes vMerge per CT_TcPr.
    if v_merge_restart:
        pr.append(el("w:vMerge", {"w:val": "restart"}))
    # A concrete fill wins; else an explicit clear.
    if cell.shading:
        pr.append(shd_fill_xml(cell.shading))
    elif cell.shading_cleared:
        pr.append(shd_clear_xml())
    if cell.borders is not None:
        pr.append(borders_xml("w:tcBorders", cell.borders))
    # w:noWrap (CT_OnOff) precedes w:tcMar per CT_TcPr.
    if cell.no_wrap:
        pr.append(el("w:noWrap"))
    # Cell padding (w:tcMar) - all four sides, or the importer shrinks every row.
    if cell.margin is not None:
        m = cell.margin
        pr.append(
            el(
                "w:tcMar",
                None,
                el("w:top", {"w:w": px_to_twips(m.top), "w:type": "dxa"})
                + el("w:left", {"w:w": px_to_twips(m.left), "w:type": "dxa"})
                + el("w:bottom", {"w:w": px_to_twips(m.bottom), "w:type": "dxa"})
                + el("w:right", {"w:w": px_to_twips(m.right), "w:type": "dxa"}),
            )
        )
    # w:textDirection + w:tcFitText follow w:tcMar and precede w:vAlign per CT_TcPr.
    if cell.text_direction:
        pr.append(el("w:textDirection", {"w:val": cell.text_direction}))
    if cell.fit_text:
        pr.append(el("w:tcFitText"))
    # w:vAlign - "top" is the default, so only center/bottom are emitted.
    if cell.v_align in ("center", "bottom"):
        pr.append(el("w:vAlign", {"w:val": cell.v_align}))
    # w:hideMark is the LAST child of CT_TcPr.
    if cell.hide_mark:
        pr.append(el("w:hideMark"))
    # w:cellIns / w:cellDel / w:cellMerge - the verbatim tracked-change blob,
    # emitted after w:hideMark and ranked by its first tag (cellIns).
    if cell.cell_mark_xml:
        pr.append(cell.cell_mark_xml)
    # w:cnfStyle -- conditional-formatting style id, verbatim; ranked before
    # w:tcW by the TCPR order.
    if cell.cnf_style:
        pr.append(el("w:cnfStyle", {"w:val": cell.cnf_style}))
    # Word enforces CT_TcPr's xsd:sequence.
    if cell.cell_change_xml:
        pr.append(cell.cell_change_xml)
    tc_pr = el("w:tcPr", None, "".join(order_children(pr, TCPR_ORDER)))
    # A cell must contain at least one paragraph.
    content = emit_blocks(cell.blocks, 0, ctx) if len(cell.blocks) > 0 else el("w:p")
    return el("w:tc", None, tc_pr + content)


@dataclass(slots=True)
class PendingMerge:

    remaining: int
    span: int
    borders: CellBorders | None


def continue_cell_xml(m: PendingMerge) -> str:
    pr: list[str] = []
    # gridSpan precedes vMerge per CT_TcPr.
    if m.span > 1:
        pr.append(el("w:gridSpan", {"w:val": m.span}))
    pr.append(el("w:vMerge", {"w:val": "continue"}))
    if m.borders is not None:
        is_final_band = m.remaining == 1  # last continue row owns the bottom edge
        edges: list[tuple[str, CellBorder | None]] = [
            ("left", m.borders.left),
            ("right", m.borders.right),
            ("bottom", m.borders.bottom if is_final_band else None),
        ]
        if any(e is not None for _, e in edges):
            b = CellBorders(
                top=None,
                right=m.borders.right,
                bottom=m.borders.bottom if is_final_band else None,
                left=m.borders.left,
            )
            pr.append(borders_xml("w:tcBorders", b))
    return el(
        "w:tc",
        None,
        el("w:tcPr", None, "".join(order_children(pr, TCPR_ORDER))) + el("w:p"),
    )


def row_prex_xml(props: RowProps | None) -> str:
    """
    ``w:tblPrEx`` carries the TABLE properties this row overrides. CT_Row puts
    it BEFORE ``w:trPr``, so it must be concatenated ahead of :func:`row_pr_xml`.
    It is re-emitted verbatim - only w:tblBorders is decoded, for rendering.
    """
    if props is None or not props.tbl_prex_xml:
        return ""
    return props.tbl_prex_xml


def _gap_width_xml(tag: str, w) -> str:
    """Emit a CT_TblWidth for the row gap widths (w:wBefore/w:wAfter).

    Follows the table-level conventions: pct carries the 0..100 percent
    directly as fiftieths of a percent; absolute widths are dxa (px_to_twips).
    """

    if w.type == "pct":
        return el(tag, {"w:w": _round_half_up(w.value * 50), "w:type": "pct"})
    return el(tag, {"w:w": px_to_twips(w.value), "w:type": "dxa"})


def row_gap_xml(row: TableRow) -> str:
    """Row gap elements (w:gridBefore/After, w:wBefore/wAfter), CT_TrPrBase order."""

    out: list[str] = []
    if row.grid_before is not None:
        out.append(el("w:gridBefore", {"w:val": row.grid_before}))
    if row.grid_after is not None:
        out.append(el("w:gridAfter", {"w:val": row.grid_after}))
    if row.grid_before_width is not None:
        out.append(_gap_width_xml("w:wBefore", row.grid_before_width))
    if row.grid_after_width is not None:
        out.append(_gap_width_xml("w:wAfter", row.grid_after_width))
    return "".join(out)


def row_pr_xml(props: RowProps | None, row: TableRow | None = None) -> str:
    pr: list[str] = []
    # CT_TrPrBase: row gaps precede cantSplit/trHeight/tblHeader.
    if row is not None:
        out = row_gap_xml(row)
        if out:
            pr.append(out)
    if props is None:
        return el("w:trPr", None, "".join(pr)) if pr else ""
    if props.cant_split:
        pr.append(el("w:cantSplit"))
    if props.height is not None:
        pr.append(
            el(
                "w:trHeight",
                {"w:val": px_to_twips(props.height.value), "w:hRule": props.height.rule},
            )
        )
    if props.repeat_header:
        pr.append(el("w:tblHeader"))
    # w:trPrChange is the LAST child of CT_TrPr.
    if props.row_change_xml:
        pr.append(props.row_change_xml)
    return el("w:trPr", None, "".join(pr)) if pr else ""


def table_xml(table: TableBlock, ctx: PartCtx) -> str:
    col_count = max(
        [1]
        + [
            (row.grid_before or 0)
            + sum(c.col_span or 1 for c in row.cells)
            + (row.grid_after or 0)
            for row in table.rows
        ],
    )
    fractions = table.col_fractions or tuple(1 / col_count for _ in range(col_count))
    fraction_total = sum(fractions) or 1.0
    # A fixed-layout table with an absolute (dxa) preferred width RE-EMITS its
    # grid at that width, not at a house constant: the fractions preserve the
    # proportions, preferred_width carries the absolute total from the source.
    fixed = (table.width_mode or "fixed") == "fixed"
    pref_total = table.preferred_width if fixed else None
    if pref_total is not None and pref_total.type == "px":
        grid_total = max(1, int(_round_half_up(px_to_twips(pref_total.value))))
    else:
        grid_total = 9000
    grid = "".join(
        el("w:gridCol", {"w:w": max(1, _round_half_up(f / fraction_total * grid_total))})
        for f in fractions
    )

    # Active vertical merges, indexed by their START column.
    pending: list[PendingMerge | None] = [None] * col_count

    def emit_continues(col: int, out: list[str]) -> int:
        while col < col_count:
            m = pending[col]
            if m is None or m.remaining <= 0:
                break
            out.append(continue_cell_xml(m))
            m.remaining -= 1
            if m.remaining <= 0:
                pending[col] = None
            col += m.span
        return col

    rows_xml: list[str] = []
    for row in table.rows:
        col = row.grid_before or 0
        out: list[str] = []
        for cell in row.cells:
            # Continue cells for merges still spanning down from a row above.
            col = emit_continues(col, out)
            span = cell.col_span or 1
            if cell.row_span and cell.row_span > 1:
                out.append(cell_xml(cell, ctx, True))
                pending[col] = PendingMerge(
                    remaining=cell.row_span - 1, span=span, borders=cell.borders
                )
            else:
                out.append(cell_xml(cell, ctx))
            col += span
        # Trailing columns still under a span.
        col = emit_continues(col, out)
        # CT_Row order: w:tblPrEx precedes w:trPr.
        rows_xml.append(
            el(
                "w:tr",
                None,
                row_prex_xml(row.props) + row_pr_xml(row.props, row) + "".join(out),
            )
        )

    # w:tblStyle must precede the rest of tblPr; w:tblLook records active bands.
    style_ref = el("w:tblStyle", {"w:val": table.style_id}) if table.style_id else ""
    look = (
        tbl_look_xml(table.cond_overrides)
        if table.cond_overrides is not None
        else ""
    )
    # Column-sizing strategy. Autofit is hint-based (see writeDocx's known limits).
    mode = table.width_mode or "fixed"
    pref = table.preferred_width if mode == "fixed" else None
    if mode == "autofitWindow":
        tbl_w_el = el("w:tblW", {"w:w": 5000, "w:type": "pct"})
    elif pref is not None and pref.type == "px":
        tbl_w_el = el("w:tblW", {"w:w": px_to_twips(pref.value), "w:type": "dxa"})
    elif pref is not None and pref.type == "pct":
        tbl_w_el = el("w:tblW", {"w:w": _round_half_up(pref.value * 50), "w:type": "pct"})
    else:
        tbl_w_el = el("w:tblW", {"w:w": 0, "w:type": "auto"})
    tbl_layout_el = el("w:tblLayout", {"w:type": "fixed" if mode == "fixed" else "autofit"})
    # w:jc sits between w:tblW and w:tblLayout in CT_TblPrBase's element order.
    jc_el = el("w:jc", {"w:val": table.align}) if table.align and table.align != "left" else ""
    # Table-level defaults: w:tblBorders / w:shd / w:tblCellMar.
    borders_el = (
        borders_xml("w:tblBorders", table.default_borders)
        if table.default_borders is not None
        else ""
    )
    shd_el = shd_fill_xml(table.default_shading) if table.default_shading else ""
    cell_mar_el = (
        tbl_cell_mar_xml(table.default_cell_margin)
        if table.default_cell_margin is not None
        else ""
    )
    # w:tblpPr: presence makes the table float. Emitted between w:tblStyle and
    # w:tblOverlap (CT_TblPrBase). Layout does not anchor floating tables yet;
    # the element round-trips verbatim so the table's floating semantics survive.
    float_el = ""
    if table.float_props is not None:
        f = table.float_props
        f_attrs: dict[str, str] = {}
        if f.horz_anchor is not None:
            f_attrs["w:horzAnchor"] = f.horz_anchor
        if f.vert_anchor is not None:
            f_attrs["w:vertAnchor"] = f.vert_anchor
        if f.left_offset_px is not None:
            f_attrs["w:tblpX"] = str(px_to_twips(f.left_offset_px))
        if f.top_offset_px is not None:
            f_attrs["w:tblpY"] = str(px_to_twips(f.top_offset_px))
        if f.left_align is not None:
            f_attrs["w:tblpXSpec"] = f.left_align
        if f.top_align is not None:
            f_attrs["w:tblpYSpec"] = f.top_align
        if f.left_from_text_px is not None:
            f_attrs["w:leftFromText"] = str(px_to_twips(f.left_from_text_px))
        if f.right_from_text_px is not None:
            f_attrs["w:rightFromText"] = str(px_to_twips(f.right_from_text_px))
        if f.top_from_text_px is not None:
            f_attrs["w:topFromText"] = str(px_to_twips(f.top_from_text_px))
        if f.bottom_from_text_px is not None:
            f_attrs["w:bottomFromText"] = str(px_to_twips(f.bottom_from_text_px))
        float_el = el("w:tblpPr", f_attrs)
    # Minor & advanced props.
    overlap_el = el("w:tblOverlap", {"w:val": table.overlap}) if table.overlap else ""
    bidi_el = el("w:bidiVisual") if table.bidi_visual else ""
    tbl_ind_el = (
        el("w:tblInd", {"w:w": px_to_twips(table.indent_px), "w:type": "dxa"})
        if table.indent_px
        else ""
    )
    caption_el = el("w:tblCaption", {"w:val": table.caption}) if table.caption else ""
    desc_el = el("w:tblDescription", {"w:val": table.description}) if table.description else ""
    # w:tblPrChange is the LAST child of CT_TblPr (after CT_TblPrBase's sequence).
    tbl_change_el = table.tbl_change_xml or ""
    tbl_pr = el(
        "w:tblPr",
        None,
        style_ref
        + float_el
        + overlap_el
        + bidi_el
        + tbl_w_el
        + jc_el
        + tbl_ind_el
        + borders_el
        + shd_el
        + tbl_layout_el
        + cell_mar_el
        + look
        + caption_el
        + desc_el
        + tbl_change_el,
    )
    return el("w:tbl", None, tbl_pr + el("w:tblGrid", None, grid) + "".join(rows_xml))


def tbl_cell_mar_xml(m: CellMargin) -> str:
    return el(
        "w:tblCellMar",
        None,
        el("w:top", {"w:w": px_to_twips(m.top), "w:type": "dxa"})
        + el("w:left", {"w:w": px_to_twips(m.left), "w:type": "dxa"})
        + el("w:bottom", {"w:w": px_to_twips(m.bottom), "w:type": "dxa"})
        + el("w:right", {"w:w": px_to_twips(m.right), "w:type": "dxa"}),
    )


def tbl_look_xml(o: TableCondOverrides) -> str:
    return el(
        "w:tblLook",
        {
            "w:firstRow": "1" if o.first_row else "0",
            "w:lastRow": "1" if o.last_row else "0",
            "w:firstColumn": "1" if o.first_col else "0",
            "w:lastColumn": "1" if o.last_col else "0",
            "w:noHBand": "0" if o.band_rows else "1",
            "w:noVBand": "0" if o.band_cols else "1",
        },
    )


# ---------------------------------------------------------------------------
# Blocks / sections


def block_xml(block: Block, ctx: PartCtx) -> str:
    if block.kind == "paragraph":
        return paragraph_xml(block, ctx)
    if block.kind == "table":
        return table_xml(block, ctx)
    if block.kind == "equation":
        return equation_paragraph_xml(block, ctx)
    if block.kind == "custom":
        return custom_block_xml(block, ctx)
    if block.kind == "shape":
        return shape_paragraph_xml(block, ctx)
    return image_paragraph_xml(block, ctx)


def custom_block_xml(block: CustomBlock, ctx: PartCtx) -> str:
    type_def = get_block_type(block.custom_type)
    to_ooxml = getattr(type_def, "to_ooxml", None) if type_def is not None else None
    if to_ooxml is not None:
        try:
            return to_ooxml(block.data)
        except Exception as exc:  # noqa: BLE001
            logger.error('[solidwriting] custom block "%s" toOOXML() threw', block.custom_type, exc)
    ctx.warn("custom-block-dropped", block.custom_type)
    return el("w:p")  # placeholder so surrounding block indices stay sane


def equation_paragraph_xml(block: EquationBlock, ctx: PartCtx) -> str:
    # ctx is unused (OMML needs no part context) - kept for dispatch parity.
    o_math = mathml_to_omml(replace(block.equation, display=False))
    scale = block.scale if block.scale is not None else 1
    p_pr = ""
    if scale != 1:
        sz = px_to_half_points(EQUATION_DISPLAY_PX * scale)
        run_pr = el("w:rPr", None, el("w:sz", {"w:val": sz}) + el("w:szCs", {"w:val": sz}))
        # The paragraph mark preserves the model scale on import; Word uses the
        # math runs' own character properties to size the visible equation.
        o_math = re.sub(r"(<m:r>(?:<m:rPr>.*?</m:rPr>)?)", lambda m: m[1] + run_pr, o_math)
        p_pr = el("w:pPr", None, run_pr)
    jc = "left" if block.align == "left" else "right" if block.align == "right" else "center"
    pr = el("m:oMathParaPr", None, el("m:jc", {"m:val": jc}))
    math_para = el("m:oMathPara", None, pr + o_math)
    # m:oMathPara is NOT a valid child of w:body - it must live inside a paragraph.
    return el("w:p", None, p_pr + math_para)


def iter_emit_blocks(
    blocks: Sequence[Block], depth: int, ctx: PartCtx
) -> Iterator[str]:
    """Yield top-level XML chunks instead of building one huge string.

    the 64k-page document's ``word/document.xml`` is 423 MB. The
    writer streams these chunks straight into the zip entry, so the full
    string never has to exist in memory.
    """
    i = 0
    while i < len(blocks):
        path = getattr(blocks[i], "sdt_path", None)
        if not path or len(path) <= depth:
            seg: list[Block] = []
            while i < len(blocks) and len(getattr(blocks[i], "sdt_path", None) or ()) <= depth:
                seg.append(blocks[i])
                i += 1
            yield from iter_leaf_blocks(seg, ctx)
        else:
            sdt_id = path[depth]
            seg = []
            while (
                i < len(blocks)
                and _sdt_id_at(getattr(blocks[i], "sdt_path", None), depth) == sdt_id
            ):
                seg.append(blocks[i])
                i += 1
            props = ctx.sdts.get(sdt_id)
            inner = "".join(iter_emit_blocks(seg, depth + 1, ctx))
            yield el(
                "w:sdt",
                None,
                sdt_pr_xml(props) + el("w:sdtContent", None, inner),
            )


def emit_blocks(blocks: Sequence[Block], depth: int, ctx: PartCtx) -> str:
    return "".join(iter_emit_blocks(blocks, depth, ctx))


def is_toc_entry(b: Block) -> bool:
    return b.kind == "paragraph" and bool(b.style.toc_entry)


def iter_leaf_blocks(blocks: Sequence[Block], ctx: PartCtx) -> Iterator[str]:
    i = 0
    while i < len(blocks):
        b = blocks[i]
        if is_toc_entry(b):
            group: list[Paragraph] = []
            while i < len(blocks) and is_toc_entry(blocks[i]):
                head = blocks[i]
                assert head.kind == "paragraph"
                group.append(head)
                i += 1
            yield from iter_toc_field_xml(group, ctx)
        elif b.field_id and ctx.fields and ctx.fields.get(b.field_id) is not None:
            field_id = b.field_id
            group_blocks: list[Block] = []
            while i < len(blocks) and blocks[i].field_id == field_id:
                group_blocks.append(blocks[i])
                i += 1
            yield field_region_xml(group_blocks, ctx)
        else:
            yield block_xml(b, ctx)
            i += 1


def emit_leaf_blocks(blocks: Sequence[Block], ctx: PartCtx) -> str:
    return "".join(iter_leaf_blocks(blocks, ctx))


# ---------------------------------------------------------------------------
# Live TOC field.


def pageref_field_xml(anchor: str, num_text: str, r_pr: str) -> str:
    return (
        fld_run("begin")
        + instr_run(f" PAGEREF {anchor} \\h ")
        + fld_run("separate")
        + el("w:r", None, r_pr + (text_el(num_text) if len(num_text) > 0 else ""))
        + fld_run("end")
    )


def iter_toc_field_xml(
    entries: Sequence[Paragraph], ctx: PartCtx
) -> Iterator[str]:
    """Yield one TOC entry paragraph at a time.

    The old whole-field string used ``out +=`` per entry, so a large TOC paid
    an O(n^2) copy and handed the streaming writer one multi-megabyte chunk
    (measured 4.7 MB / ~1s of GIL on the 707-page fixture). One paragraph per
    yield keeps the save loop responsive and lets the zip entry consume the
    field incrementally.
    """
    instr = (
        ctx.toc_instruction
        if ctx.toc_instruction is not None
        else ' TOC \\o "1-3" \\h \\z \\u '
    )
    sw = parse_toc_instruction(instr)
    # default TOC is \h when the document carried no preserved instruction
    hyperlink = sw.hyperlinks or ctx.toc_instruction is None
    last = len(entries) - 1
    for i, p in enumerate(entries):
        r_pr = run_props_xml(p.runs[0].style, p.runs[0].text) if p.runs else ""
        assert p.style.toc_entry is not None
        target_id = p.style.toc_entry.target_id
        level = p.style.toc_entry.level
        want_number = not in_range(sw.hide_page_number_range, level)
        anchor = (
            ctx.ensure_toc_bookmark(target_id)
            if (want_number or hyperlink) and ctx.ensure_toc_bookmark is not None
            else None
        )
        inner = ""
        if i == 0:
            inner += fld_run("begin") + instr_run(instr) + fld_run("separate")
        entry = runs_xml(p.runs, ctx)  # the entry label
        if anchor and want_number:
            page = ctx.toc_pages.get(target_id) if ctx.toc_pages is not None else None
            num_text = str(page) if page is not None else ""
            entry += el("w:r", None, r_pr + el("w:tab")) + pageref_field_xml(
                anchor, num_text, r_pr
            )
        if hyperlink and anchor:
            entry = el("w:hyperlink", {"w:anchor": anchor, "w:history": "1"}, entry)
        inner += entry
        if i == last:
            inner += fld_run("end")
        yield el("w:p", None, p_pr_xml(p.style, ctx) + inner)


def toc_field_xml(entries: Sequence[Paragraph], ctx: PartCtx) -> str:
    return "".join(iter_toc_field_xml(entries, ctx))


# ---------------------------------------------------------------------------
# Generic custom field.


def inject_after_p_pr(p_xml: str, frag: str) -> str:
    at = p_xml.find("</w:pPr>")
    if at >= 0:
        return p_xml[: at + 8] + frag + p_xml[at + 8 :]
    m = re.search(r"<w:p(?:\s[^>]*)?>", p_xml)
    if m:
        i = m.end()
        return p_xml[:i] + frag + p_xml[i:]
    return frag + p_xml


def inject_before_p_close(p_xml: str, frag: str) -> str:
    at = p_xml.rfind("</w:p>")
    return p_xml[:at] + frag + p_xml[at:] if at >= 0 else p_xml + frag


def field_region_xml(blocks: Sequence[Block], ctx: PartCtx) -> str:
    fields = ctx.fields if ctx.fields is not None else {}
    defn = fields.get(blocks[0].field_id) if blocks[0].field_id else None
    instruction = getattr(defn, "instruction", None) if defn is not None else None
    instr = instruction if instruction is not None else " "
    prefix = (
        fld_run("begin", dirty=bool(getattr(defn, "dirty", False)))
        + instr_run(instr)
        + fld_run("separate")
    )
    suffix = fld_run("end")
    rendered = [block_xml(b, ctx) for b in blocks]
    # The field boundary runs must live inside a paragraph; if the first/last result
    # block is a table/image, carry the boundary on a synthetic empty paragraph.
    head = ""
    tail = ""
    if blocks[0].kind == "paragraph":
        rendered[0] = inject_after_p_pr(rendered[0], prefix)
    else:
        head = el("w:p", None, prefix)
    last = len(rendered) - 1
    if blocks[last].kind == "paragraph":
        rendered[last] = inject_before_p_close(rendered[last], suffix)
    else:
        tail = el("w:p", None, suffix)
    return head + "".join(rendered) + tail


def _anchor_wrap_el(
    wrap: Literal["block", "square"] | None, wrap_xml: str | None = None
) -> str:
    """The single wrap child of a ``wp:anchor``.

    ECMA-376 wants exactly one ``wp:wrapX`` element between ``wp:extent`` and ``wp:docPr``, so
    the choice belongs to the object's own ``wrap`` and not to the mere presence of an anchor.
    ``wp:anchor`` names the POSITION reference and ``wp:wrapSquare`` the TEXT FLOW; they are
    orthogonal, which is why Word can keep an anchored picture beside its paragraph and still
    let the text flow round it. Emitting ``wp:wrapNone`` unconditionally - as this writer
    would - threw the wrap away on every round trip.
    """
    if wrap_xml:
        return wrap_xml
    if wrap == "square":
        return el("wp:wrapSquare", {"wrapText": "bothSides"})
    return el("wp:wrapNone")


def _doc_pr_attrs(
    ctx: PartCtx, name: str, alt_text: str | None
) -> dict[str, str | int]:
    attrs: dict[str, str | int] = {"id": ctx.nextId(), "name": name}
    if alt_text:
        attrs["descr"] = alt_text
    return attrs


def image_paragraph_xml(
    img: ImageBlock, ctx: PartCtx, *, inline: bool = False, run_properties: str = ""
) -> str:
    # Linked ("Link to File") image: no packed bytes - re-emit the external URL.
    if img.external_src:
        rel_id = ctx.rels.add(REL["image"], img.external_src, True)
    else:
        target = ctx.media.resolve(img.src)
        if target is None and img.media_id:
            target = ctx.media.resolve(f"sw-media:{img.media_id}")
        if target is None:
            ctx.warn("image-unresolved", img.src)
            return "" if inline else el("w:p")
        rel_id = ctx.rels.add(REL["image"], target)
    blip_attr: dict[str, str] = (
        {"r:link": rel_id} if img.external_src else {"r:embed": rel_id}
    )
    svg_extension = ""
    if img.svg_src or img.svg_media_id:
        svg_target = ctx.media.resolve(img.svg_src, svg=True) if img.svg_src else None
        if svg_target is None and img.svg_media_id:
            svg_target = ctx.media.resolve(f"sw-media:{img.svg_media_id}", svg=True)
        if svg_target is None:
            ctx.warn("image-svg-companion-unpreserved", "The SVG companion bytes are missing.")
        else:
            svg_id = ctx.rels.add(REL["image"], svg_target)
            svg_extension = el(
                "a:extLst",
                None,
                el(
                    "a:ext",
                    {"uri": "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"},
                    el(
                        "asvg:svgBlip",
                        {
                            "xmlns:asvg": "http://schemas.microsoft.com/office/drawing/2016/SVG/main",
                            "r:embed": svg_id,
                        },
                    ),
                ),
            )
    # wp14:anchorId/editId go on the wp:anchor|wp:inline container.
    id_attrs = drawing_id_attrs(img.drawing_id, ctx)
    cx = px_to_emu(img.width_px)
    cy = px_to_emu(img.height_px)
    # a:xfrm@rot - clockwise rotation in 60000ths of a degree (normalized 0..360).
    xfrm_attrs: dict[str, int] | None = None
    if img.rotation:
        xfrm_attrs = {"rot": _round_half_up((((img.rotation % 360) + 360) % 360) * 60000)}
    # a:srcRect crop (insets as 1/1000 of a percent); omitted when there's no crop.
    def pct(frac: float) -> int:
        return _round_half_up(frac * 100000)

    src_rect = (
        el(
            "a:srcRect",
            {
                "l": pct(img.crop.left),
                "t": pct(img.crop.top),
                "r": pct(img.crop.right),
                "b": pct(img.crop.bottom),
            },
        )
        if img.crop is not None
        else ""
    )
    graphic = el(
        "a:graphic",
        None,
        el(
            "a:graphicData",
            {"uri": "http://schemas.openxmlformats.org/drawingml/2006/picture"},
            el(
                "pic:pic",
                None,
                el(
                    "pic:nvPicPr",
                    None,
                    el("pic:cNvPr", {"id": 0, "name": "image"}) + el("pic:cNvPicPr"),
                )
                + el(
                    "pic:blipFill",
                    None,
                    el("a:blip", blip_attr, svg_extension)
                    + src_rect
                    + el("a:stretch", None, el("a:fillRect")),
                )
                + el(
                    "pic:spPr",
                    None,
                    el(
                        "a:xfrm",
                        xfrm_attrs,
                        el("a:off", {"x": 0, "y": 0}) + el("a:ext", {"cx": cx, "cy": cy}),
                    )
                    + el("a:prstGeom", {"prst": "rect"}, el("a:avLst")),
                ),
            ),
        ),
    )

    # Anchored behind/in-front image: re-emit as a wp:anchor, keeping its own wrap.
    if img.anchor is not None:
        a = img.anchor
        anchor = el(
            "wp:anchor",
            {
                **id_attrs,
                "distT": 0,
                "distB": 0,
                "distL": 0,
                "distR": 0,
                "simplePos": 0,
                # relativeHeight is an unsigned int in OOXML; clamp a negative z.
                "relativeHeight": max(0, _round_half_up(a.z if a.z is not None else 0)),
                "behindDoc": 1 if a.behind else 0,
                "locked": 0,
                "layoutInCell": 1,
                "allowOverlap": 1,
            },
            el("wp:simplePos", {"x": 0, "y": 0})
            + el(
                "wp:positionH",
                {"relativeFrom": a.rel_from_h},
                el("wp:posOffset", None, str(px_to_emu(a.offset_x_px))),
            )
            + el(
                "wp:positionV",
                {"relativeFrom": a.rel_from_v},
                el("wp:posOffset", None, str(px_to_emu(a.offset_y_px))),
            )
            + el("wp:extent", {"cx": cx, "cy": cy})
            + _anchor_wrap_el(img.wrap, img.wrap_xml)
            + el("wp:docPr", _doc_pr_attrs(ctx, "image", img.alt_text))
            + graphic,
        )
        return el("w:p", None, el("w:r", None, el("w:drawing", None, anchor)))

    drawing = el(
        "w:drawing",
        None,
        el(
            "wp:inline",
            {**id_attrs, "distT": 0, "distB": 0, "distL": 0, "distR": 0},
            el("wp:extent", {"cx": cx, "cy": cy})
            + el("wp:docPr", _doc_pr_attrs(ctx, "image", img.alt_text))
            + graphic,
        ),
    )
    if inline:
        return el("w:r", None, run_properties + drawing)
    align = "center" if img.align == "center" else "right" if img.align == "right" else "left"
    # Pin zero paragraph spacing + single line so Word lays the image flush.
    # w:spacing precedes w:jc in the CT_PPr schema sequence.
    spacing = el("w:spacing", {"w:before": 0, "w:after": 0, "w:line": 240, "w:lineRule": "auto"})
    return el(
        "w:p",
        None,
        el("w:pPr", None, spacing + el("w:jc", {"w:val": align}))
        + el("w:r", None, drawing),
    )


# EMU per point - a:ln@w (outline width) is in EMU.
EMU_PER_PT = 12700

# The path coordinate space a custom geometry is emitted in (a:path@w/@h).
CUSTOM_PATH_UNIT = 100000

WPS_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WPG_URI = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"


def cust_geom_xml(path: ShapePath) -> str:

    def pt(x: float, y: float) -> str:
        return el(
            "a:pt",
            {"x": _round_half_up(x * CUSTOM_PATH_UNIT), "y": _round_half_up(y * CUSTOM_PATH_UNIT)},
        )

    segs = ""
    for seg in path.segments:
        if seg.type == "moveTo":
            segs += el("a:moveTo", None, pt(seg.x, seg.y))
        elif seg.type == "lineTo":
            segs += el("a:lnTo", None, pt(seg.x, seg.y))
        elif seg.type == "cubicBezierTo":
            segs += el(
                "a:cubicBezTo",
                None,
                pt(seg.x1, seg.y1) + pt(seg.x2, seg.y2) + pt(seg.x, seg.y),
            )
        else:
            segs += el("a:close")
    return el(
        "a:custGeom",
        None,
        el("a:avLst")
        + el("a:gdLst")
        + el("a:ahLst")
        + el("a:cxnLst")
        + el("a:rect", {"l": 0, "t": 0, "r": CUSTOM_PATH_UNIT, "b": CUSTOM_PATH_UNIT})
        + el(
            "a:pathLst",
            None,
            el("a:path", {"w": CUSTOM_PATH_UNIT, "h": CUSTOM_PATH_UNIT}, segs),
        ),
    )


def wsp_xml(
    shape: ShapeBlock,
    ctx: PartCtx,
    off_x: float,
    off_y: float,
    ext_cx: float,
    ext_cy: float,
) -> str:
    # Fill: solid → a:solidFill; explicit none → a:noFill; absent → omit (default).
    # A capture-only gradFill/pattFill is re-emitted verbatim INSTEAD of a
    # modeled fill. A capture-only picture fill rebuilds its `a:blipFill` from
    # the content address with a fresh rId. Only one of the three is ever
    # set; prefer the modeled fill, then the verbatim subtree, then the picture.
    fill_xml = ""
    if shape.fill is not None:
        if isinstance(shape.fill, ShapeFillNone):
            fill_xml = el("a:noFill")
        else:
            fill_xml = el(
                "a:solidFill", None, el("a:srgbClr", {"val": hex_color(shape.fill.color)})
            )
    elif shape.fill_extra_xml is not None:
        fill_xml = shape.fill_extra_xml
    elif shape.fill_image_src or shape.fill_image_media_id:
        target = ctx.media.resolve(shape.fill_image_src) if shape.fill_image_src else None
        if target is None and shape.fill_image_media_id:
            target = ctx.media.resolve(f"sw-media:{shape.fill_image_media_id}")
        if target is None:
            ctx.warn(
                "shape-fill-picture-unpreserved",
                "The shape picture fill bytes were missing — the fill was not written out.",
            )
        else:
            rel_id = ctx.rels.add(REL["image"], target)
            fill_xml = el(
                "a:blipFill",
                None,
                el("a:blip", {"r:embed": rel_id})
                + el("a:stretch", None, el("a:fillRect")),
            )
    # Outline: a:ln with a width + solidFill + optional a:prstDash; explicit none →
    # a:noFill inside a:ln; absent → omit (default). w (EMU) rounds the point width.
    ln_xml = ""
    if shape.stroke is not None:
        if isinstance(shape.stroke, ShapeStrokeNone):
            ln_xml = el("a:ln", None, el("a:noFill"))
        else:
            dash_xml = el("a:prstDash", {"val": shape.stroke.dash}) if shape.stroke.dash else ""
            ln_xml = el(
                "a:ln",
                {"w": _round_half_up(shape.stroke.width_pt * EMU_PER_PT)},
                el("a:solidFill", None, el("a:srgbClr", {"val": hex_color(shape.stroke.color)}))
                + dash_xml,
            )
    # Effects: a capture-only a:effectLst/a:effectDag re-emitted verbatim
    # AFTER a:ln (the schema order inside a:spPr).
    effect_xml = shape.effect_extra_xml if shape.effect_extra_xml is not None else ""

    # a:avLst - the parametric adjust guides (name → `val N` formula).
    av_lst_xml = el(
        "a:avLst",
        None,
        "".join(
            el("a:gd", {"name": name, "fmla": f"val {_round_half_up(v)}"})
            for name, v in (shape.geometry.adjust or {}).items()
        ),
    )
    # a:xfrm@rot - clockwise rotation in 60000ths of a degree (normalized 0..360).
    xfrm_attrs: dict[str, int] | None = None
    if shape.rotation:
        xfrm_attrs = {"rot": _round_half_up((((shape.rotation % 360) + 360) % 360) * 60000)}
    # Geometry: a freeform a:custGeom when a custom path is present, else the preset.
    geom_xml = (
        cust_geom_xml(shape.geometry.custom)
        if shape.geometry.custom is not None
        else el("a:prstGeom", {"prst": shape.geometry.preset}, av_lst_xml)
    )
    sp_pr = el(
        "wps:spPr",
        None,
        el(
            "a:xfrm",
            xfrm_attrs,
            el("a:off", {"x": off_x, "y": off_y}) + el("a:ext", {"cx": ext_cx, "cy": ext_cy}),
        )
        + geom_xml
        + fill_xml
        + ln_xml
        + effect_xml,
    )
    # Text box body: wps:txbx → w:txbxContent (an empty w:p when the body is empty).
    txbx_xml = ""
    if shape.text is not None:
        inner = emit_blocks(shape.text.blocks, 0, ctx) if len(shape.text.blocks) > 0 else el("w:p")
        txbx_xml = el("wps:txbx", None, el("w:txbxContent", None, inner))
    body_attrs: dict[str, str | int] = {
        "rot": 0, "anchor": shape.text.vertical_anchor if shape.text else "ctr"
    }
    if shape.text is not None and shape.text.wrap_none:
        body_attrs["wrap"] = "none"
    if shape.text is not None and shape.text.insets_px is not None:
        for name, value in zip(("lIns", "tIns", "rIns", "bIns"), shape.text.insets_px, strict=True):
            if value is not None:
                body_attrs[name] = px_to_emu(value)
    return el(
        "wps:wsp",
        None,
        el("wps:cNvPr", {"id": ctx.nextId(), "name": "Shape"})
        + el("wps:cNvSpPr")
        + sp_pr
        + txbx_xml
        + el(
            "wps:bodyPr",
            body_attrs,
            el("a:spAutoFit") if shape.text is not None and shape.text.auto_fit else "",
        ),
    )


def group_child_xml(child: ShapeGroupChild, ctx: PartCtx) -> str:
    s = child.shape
    off_x = px_to_emu(child.x_px)
    off_y = px_to_emu(child.y_px)
    cx = px_to_emu(s.width_px)
    cy = px_to_emu(s.height_px)
    if s.group is not None:
        return group_shape_xml("wpg:grpSp", s, s.group, ctx, off_x, off_y, cx, cy)
    return wsp_xml(s, ctx, off_x, off_y, cx, cy)


def group_shape_xml(
    tag: Literal["wpg:wgp", "wpg:grpSp"],
    shape: ShapeBlock,
    group: ShapeGroup,
    ctx: PartCtx,
    off_x: float,
    off_y: float,
    ext_cx: float,
    ext_cy: float,
) -> str:
    rot_attrs: dict[str, int] | None = None
    if shape.rotation:
        rot_attrs = {"rot": _round_half_up((((shape.rotation % 360) + 360) % 360) * 60000)}
    grp_sp_pr = el(
        "wpg:grpSpPr",
        None,
        el(
            "a:xfrm",
            rot_attrs,
            el("a:off", {"x": off_x, "y": off_y})
            + el("a:ext", {"cx": ext_cx, "cy": ext_cy})
            + el(
                "a:chOff",
                {
                    "x": px_to_emu(group.child_offset_x_px),
                    "y": px_to_emu(group.child_offset_y_px),
                },
            )
            + el(
                "a:chExt",
                {
                    "cx": px_to_emu(group.child_extent_x_px),
                    "cy": px_to_emu(group.child_extent_y_px),
                },
            ),
        ),
    )
    children = "".join(group_child_xml(c, ctx) for c in group.children)
    return el(
        tag,
        None,
        el("wpg:cNvPr", {"id": ctx.nextId(), "name": "Group"})
        + el("wpg:cNvGrpSpPr")
        + grp_sp_pr
        + children,
    )


def shape_paragraph_xml(shape: ShapeBlock, ctx: PartCtx) -> str:
    id_attrs = drawing_id_attrs(shape.drawing_id, ctx)
    cx = px_to_emu(shape.width_px)
    cy = px_to_emu(shape.height_px)

    # The graphic payload: a group (wpg:wgp) or a single shape (wps:wsp).
    if shape.group is not None:
        payload = group_shape_xml("wpg:wgp", shape, shape.group, ctx, 0, 0, cx, cy)
    else:
        payload = wsp_xml(shape, ctx, 0, 0, cx, cy)
    graphic = el(
        "a:graphic",
        None,
        el("a:graphicData", {"uri": WPG_URI if shape.group else WPS_URI}, payload),
    )
    align = "center" if shape.align == "center" else "right" if shape.align == "right" else "left"

    # Anchored behind/in-front shape: mirrors the image anchor path,
    # and - like it - keeps the shape's own wrap instead of forcing wrapNone.
    if shape.anchor is not None:
        a = shape.anchor
        anchor = el(
            "wp:anchor",
            {
                **id_attrs,
                "distT": 0,
                "distB": 0,
                "distL": 0,
                "distR": 0,
                "simplePos": 0,
                "relativeHeight": max(0, _round_half_up(a.z if a.z is not None else 0)),
                "behindDoc": 1 if a.behind else 0,
                "locked": 0,
                "layoutInCell": 1,
                "allowOverlap": 1,
            },
            el("wp:simplePos", {"x": 0, "y": 0})
            + el(
                "wp:positionH",
                {"relativeFrom": a.rel_from_h},
                el("wp:posOffset", None, str(px_to_emu(a.offset_x_px))),
            )
            + el(
                "wp:positionV",
                {"relativeFrom": a.rel_from_v},
                el("wp:posOffset", None, str(px_to_emu(a.offset_y_px))),
            )
            + el("wp:extent", {"cx": cx, "cy": cy})
            + _anchor_wrap_el(shape.wrap, shape.wrap_xml)
            + el("wp:docPr", _doc_pr_attrs(ctx, "Shape", shape.alt_text))
            + graphic,
        )
        return el("w:p", None, el("w:r", None, el("w:drawing", None, anchor)))

    # Square-wrapped shape (text flows beside it) - round-trips wrap faithfully.
    if shape.wrap == "square":
        anchor = el(
            "wp:anchor",
            {
                **id_attrs,
                "distT": 0,
                "distB": 0,
                "distL": 45720,
                "distR": 45720,
                "simplePos": 0,
                "relativeHeight": 0,
                "behindDoc": 0,
                "locked": 0,
                "layoutInCell": 1,
                "allowOverlap": 1,
            },
            el("wp:simplePos", {"x": 0, "y": 0})
            + el("wp:positionH", {"relativeFrom": "margin"}, el("wp:align", None, align))
            + el("wp:positionV", {"relativeFrom": "paragraph"}, el("wp:posOffset", None, "0"))
            + el("wp:extent", {"cx": cx, "cy": cy})
            + _anchor_wrap_el(shape.wrap, shape.wrap_xml)
            + el("wp:docPr", _doc_pr_attrs(ctx, "Shape", shape.alt_text))
            + graphic,
        )
        return el("w:p", None, el("w:r", None, el("w:drawing", None, anchor)))

    drawing = el(
        "w:drawing",
        None,
        el(
            "wp:inline",
            {**id_attrs, "distT": 0, "distB": 0, "distL": 0, "distR": 0},
            el("wp:extent", {"cx": cx, "cy": cy})
            + el("wp:docPr", _doc_pr_attrs(ctx, "Shape", shape.alt_text))
            + graphic,
        ),
    )
    # Pin zero paragraph spacing + single line (like the image path) so Word lays
    # the shape flush.
    spacing = el("w:spacing", {"w:before": 0, "w:after": 0, "w:line": 240, "w:lineRule": "auto"})
    return el(
        "w:p",
        None,
        el("w:pPr", None, spacing + el("w:jc", {"w:val": align}))
        + el("w:r", None, drawing),
    )


def pg_borders_xml(b: PageBorders) -> str:

    def edge(name: str, e: PageBorderEdge | None) -> str:
        if e is None or e.style == "none":
            return ""
        space_px = e.space_px if e.space_px is not None else 0.0
        space_pt = min(31, max(0, _round_half_up(space_px * (72 / 96))))
        return el(
            "w:" + name,
            {
                "w:val": e.style,
                "w:sz": px_to_eighth_points(e.width_px),
                "w:space": space_pt,
                "w:color": hex_color(e.color),
            },
        )

    inner = (
        edge("top", b.top)
        + edge("left", b.left)
        + edge("bottom", b.bottom)
        + edge("right", b.right)
    )
    return el("w:pgBorders", {"w:offsetFrom": b.offset_from or "page"}, inner)


def ln_num_type_xml(ln: object) -> str:
    attrs: dict[str, str | int] = {}
    count_by = getattr(ln, "count_by", None)
    if count_by is not None:
        attrs["w:countBy"] = count_by
    start = getattr(ln, "start", None)
    if start is not None:
        attrs["w:start"] = start
    distance_px = getattr(ln, "distance_px", None)
    if distance_px is not None:
        attrs["w:distance"] = px_to_twips(distance_px)
    restart = getattr(ln, "restart", None)
    if restart is not None:
        attrs["w:restart"] = restart
    return el("w:lnNumType", attrs)


def _twips_attr(v: float) -> int | float:
    """
    OOXML twips attribute text. Integral values emit as integers (Word writes
    plain decimal), fractions stay floats - the model keeps the file's twips
    verbatim, so no unit conversion happens here.
    """
    return int(v) if float(v).is_integer() else v


def doc_grid_xml(grid: object) -> str:
    """
    ``w:docGrid`` - the typed document-grid element. Attributes are emitted in
    a fixed order (type, linePitch, charSpace). ``w:type="default"`` is
    written explicitly: the model stores it, and re-writing what the file
    stated is honest.
    """
    attrs: dict[str, str | int | float] = {"w:type": getattr(grid, "type", "default")}
    line_pitch = getattr(grid, "line_pitch_twips", None)
    if line_pitch is not None:
        attrs["w:linePitch"] = _twips_attr(line_pitch)
    char_space = getattr(grid, "char_space_twips", None)
    if char_space is not None:
        attrs["w:charSpace"] = _twips_attr(char_space)
    return el("w:docGrid", attrs)


def sect_pr_xml(
    s: SectionProps | SectionPatch,
    ctx: PartCtx,
    add_band: AddBandPart,
    is_body: bool,
    break_type: SectionBreakType = "nextPage",
) -> str:
    c: list[str] = []

    # Header/footer references (default/first/even).
    def band(blocks: Sequence[Block] | None, kind: Literal["header", "footer"], type_: str) -> None:
        if blocks is None:
            return
        rel_id = add_band(blocks, kind)
        c.append(el(f"w:{kind}Reference", {"w:type": type_, "r:id": rel_id}))

    band(s.header, "header", "default")
    band(s.header_first, "header", "first")
    band(s.header_even, "header", "even")
    band(s.footer, "footer", "default")
    band(s.footer_first, "footer", "first")
    band(s.footer_even, "footer", "even")
    if s.title_pg or s.header_first or s.footer_first:
        c.append(el("w:titlePg"))

    if s.page_width_px is not None and s.page_height_px is not None:
        # Dimensions are stored already-oriented (landscape = w > h).
        pg_sz: dict[str, str | int] = {
            "w:w": px_to_twips(s.page_width_px),
            "w:h": px_to_twips(s.page_height_px),
        }
        if s.page_width_px > s.page_height_px:
            pg_sz["w:orient"] = "landscape"
        c.append(el("w:pgSz", pg_sz))
    if s.margin_px:
        m = s.margin_px
        # Real header/footer band distances; 720 twips is Word's default.
        pg_mar_attrs: dict[str, str | int] = {
            "w:top": px_to_twips(m.top),
            "w:right": px_to_twips(m.right),
            "w:bottom": px_to_twips(m.bottom),
            "w:left": px_to_twips(m.left),
            "w:header": (
                px_to_twips(s.header_distance_px)
                if s.header_distance_px is not None
                else 720
            ),
            "w:footer": (
                px_to_twips(s.footer_distance_px)
                if s.footer_distance_px is not None
                else 720
            ),
        }
        # w:gutter - the binding margin. Word's default is 0, so a zero gutter is
        # left off the element entirely (an absent attribute re-imports as none).
        gutter_twips = px_to_twips(s.gutter_px or 0.0)
        if gutter_twips != 0:
            pg_mar_attrs["w:gutter"] = gutter_twips
        c.append(el("w:pgMar", pg_mar_attrs))
    columns = s.columns
    # A section has several columns only when ``columns`` exists and its count is
    # greater than 1: missing/None are falsy, so only a real ColumnsSpec reaches
    # the body.
    if isinstance(columns, ColumnsSpec) and columns.count > 1:
        attrs: dict[str, str | int] = {
            "w:num": columns.count,
            "w:space": px_to_twips(columns.gap_px),
        }
        if columns.sep:
            attrs["w:sep"] = "1"
        if columns.cols and len(columns.cols) == columns.count:
            # Explicit per-column widths → w:equalWidth="0" + a w:col per column.
            attrs["w:equalWidth"] = "0"
            inner = "".join(
                el(
                    "w:col",
                    {"w:w": px_to_twips(col.width_px), "w:space": px_to_twips(col.space_after_px)},
                )
                for col in columns.cols
            )
            c.append(el("w:cols", attrs, inner))
        else:
            c.append(el("w:cols", attrs))
    if s.page_borders is not None:
        c.append(pg_borders_xml(s.page_borders))
    # w:pgNumType - restart, numbering format, and a bare element that states
    # nothing but still belongs to the file. w:fmt is
    # written only when the file said so, so a restart-only section keeps the
    # shape it arrived in. SECTPR_ORDER places the element after w:lnNumType.
    pg_fmt = getattr(s, "page_number_format", None)
    pg_set = getattr(s, "page_number_set", False)
    if s.page_number_start is not None and pg_fmt is not None:
        c.append(el("w:pgNumType", {"w:start": s.page_number_start, "w:fmt": pg_fmt}))
    elif s.page_number_start is not None:
        c.append(el("w:pgNumType", {"w:start": s.page_number_start}))
    elif pg_fmt is not None:
        c.append(el("w:pgNumType", {"w:fmt": pg_fmt}))
    elif pg_set:
        c.append(el("w:pgNumType", None))
    if s.line_numbering is not None:
        c.append(ln_num_type_xml(s.line_numbering))
    # w:docGrid - the typed document grid. SECTPR_ORDER seats it after
    # w:rtlGutter and before w:printerSettings regardless of append order. A
    # present=False grid is the handcrafted "no element" marker: nothing is
    # written.
    doc_grid = getattr(s, "doc_grid", None)
    if doc_grid is not None and getattr(doc_grid, "present", True):
        c.append(doc_grid_xml(doc_grid))
    # A non-body sectPr (on a paragraph) always carries its break type. The body
    # sectPr omits w:type for the default (nextPage).
    if not is_body or break_type != "nextPage":
        c.append(el("w:type", {"w:val": break_type}))
    # w:formProt - the section's forms mode; SECTPR_ORDER slots it right after
    # w:cols, so appending here is enough. Absent (None) writes nothing - note
    # the explicit `is not None`, because False is a stated "off" worth writing.
    form_prot = getattr(s, "form_prot", None)
    if form_prot is not None:
        c.append(el("w:formProt", None if form_prot else {"w:val": "0"}))
    # w:textDirection - the section's text direction, only when the file said so
    # (an explicit "lrTb" included). SECTPR_ORDER places it after w:titlePg.
    text_direction = getattr(s, "text_direction", None)
    if text_direction is not None:
        c.append(el("w:textDirection", {"w:val": text_direction}))
    # w:vAlign - the section's vertical alignment. "top" is the default and
    # writes as nothing, so only the three real values are emitted (the same
    # rule as a cell's v_align); "both" is Word's "Justified". SECTPR_ORDER
    # places the element after w:formProt.
    valign = getattr(s, "valign", None)
    if valign is not None:
        c.append(el("w:vAlign", {"w:val": valign}))
    if sect_change := getattr(s, "sect_change_xml", None):
        # CT_SectPr's LAST child (SECTPR_ORDER places it): the previous
        # section properties, kept verbatim.
        c.append(sect_change)
    # w:footnotePr / w:endnotePr - the note configuration, kept verbatim.
    # SECTPR_ORDER seats them right after the header/footer references and
    # before w:type regardless of append order.
    footnote_pr = getattr(s, "footnote_pr_xml", None)
    if footnote_pr:
        c.append(footnote_pr)
    endnote_pr = getattr(s, "endnote_pr_xml", None)
    if endnote_pr:
        c.append(endnote_pr)
    # w:sectPr children with no model home — verbatim subtrees, kept as-is.
    # SECTPR_ORDER seats them in the right place regardless of append order.
    for child in getattr(s, "extra_children", ()) or ():
        c.append(child)
    # Word enforces CT_SectPr's xsd:sequence.
    return el("w:sectPr", None, "".join(order_children(c, SECTPR_ORDER)))


def _open_tag(tag: str, attrs: Mapping[str, str] | None = None) -> str:
    """The exact opening tag ``el`` would emit, without its children.

    ``el`` has no open/close split because every caller joins pre-serialized
    children. The NUL sentinel is internal to this call and never reaches the
    output; ``removesuffix`` strips it together with the generated close tag.
    """
    sentinel = "\x00"
    return el(tag, attrs, sentinel).removesuffix(sentinel + f"</{tag}>")


def iter_document_xml(
    blocks: Sequence[Block],
    section: SectionProps,
    ctx: PartCtx,
    add_band: AddBandPart,
) -> Iterator[str]:
    """Stream ``word/document.xml`` one top-level chunk at a time.

    The concatenation is byte-for-byte identical to :func:`build_document_xml`;
    the latter now delegates here. ``sect_pr_xml`` runs last because it calls
    ``add_band``, which registers header/footer parts in ``ctx`` while the
    section properties are serialized.
    """
    body_ctx = replace(ctx, add_band=add_band)
    yield XML_DECL
    yield _open_tag("w:document", WML_NS)
    # w:background is document-global (read only from the body section).
    if section.page_color_hex is not None:
        yield el("w:background", {"w:color": hex_color(section.page_color_hex)})
    yield "<w:body>"
    yield from iter_emit_blocks(blocks, 0, body_ctx)
    yield sect_pr_xml(
        section, body_ctx, add_band, True, section.break_type or "nextPage"
    )
    yield "</w:body></w:document>"


def build_document_xml(
    blocks: Sequence[Block],
    section: SectionProps,
    ctx: PartCtx,
    add_band: AddBandPart,
) -> str:
    return "".join(iter_document_xml(blocks, section, ctx, add_band))
