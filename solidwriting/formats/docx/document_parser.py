# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Decodes direct formatting only. Style references (w:pStyle, w:rStyle) are recorded in the IR
unresolved -:mod:`solidwriting.formats.docx.styles` resolves them into effective properties during
mapping. Everything the parser understands goes into the IR; ``map_to_model`` decides what the
model can hold."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from dataclasses import field as dc_field
from typing import Any, Final, Literal, cast

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.mathml import omml_to_mathml
from unified_libs.unicode_text.utf16 import u16_len
from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.entities import XML_WS_CLASS as _XML_WS_CLASS
from unified_libs.xml.entities import xml_trim

from solidwriting.formats.docx.borders import decode_borders, decode_shd_fill
from solidwriting.formats.docx.props import (
    decode_doc_grid,
    decode_line_numbering,
    decode_para_props,
    decode_run_props,
)
from solidwriting.formats.docx.svg_namespaces import namespaces, normalize_svg_nodes, svg_embed
from solidwriting.formats.docx.theme import EMPTY_THEME, Theme, outline_width_emu, theme_color
from solidwriting.formats.docx.types import (
    BandRefs,
    BookmarkMarker,
    CommentMarker,
    ImportError,
    IRAnchorFloat,
    IRBlock,
    IRCellMargin,
    IRColumnEntry,
    IRColumns,
    IRCrop,
    IRDocument,
    IRInline,
    IRInlineBreak,
    IRInlineImage,
    IRInlineMath,
    IRInlinePict,
    IRInlineRuby,
    IRInlineRun,
    IRInlineShape,
    IRMath,
    IRPageBorderEdge,
    IRPageBorders,
    IRParagraph,
    IRParaProps,
    IRPreferredWidthAbs,
    IRPreferredWidthPct,
    IRRunProps,
    IRSdtListItem,
    IRSdtProps,
    IRSdtStateSymbol,
    IRSection,
    IRShapeChild,
    IRShapeFill,
    IRShapeFillNone,
    IRShapeFillSolid,
    IRShapeGroup,
    IRShapeStroke,
    IRShapeStrokeNone,
    IRShapeStrokeSolid,
    IRSymbol,
    IRTable,
    IRTableCell,
    IRTableFloat,
    IRTableLook,
    IRTableRow,
    IRTableRowProps,
    IRWatermark,
    RevisionMarker,
    WarningSink,
)
from solidwriting.formats.docx.units import TwipsBox, _round_half_up, half_points_to_px
from solidwriting.formats.docx.xml import (
    BodyStreamInfo,
    XmlNode,
    _parse_number,
    attr,
    children,
    el,
    element_snippet,
    els,
    find_deep,
    has_element,
    iter_body_children,
    iter_body_children_stream,
    num_attr,
    on_off,
    opening_attributes,
    parse_xml,
    root_el,
    text_of,
    val,
)
from solidwriting.model.document import (
    CharStyle,
    FieldDef,
    FieldSpec,
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    ShapePath,
)
from solidwriting.model.field_eval import parse_field_spec
from solidwriting.model.fields import is_custom_field_instruction, parse_field_instruction
from solidwriting.model.missing import MISSING

__all__ = [
    "parse_document_xml",
    "parse_endnotes_xml",
    "parse_footnotes_xml",
    "parse_header_footer_xml",
]

# ---------------------------------------------------------------------------
# regex transcription (see the module docstring)

# ES `\s` set, inner (bracket-stripped) form: `io.xml.entities.XML_WS_CLASS`.
_WS_INNER = _XML_WS_CLASS[1:-1]
_WS_RUN = f"[{_WS_INNER}]+"  # \s+
_NOT_WS = f"[^{_WS_INNER}]"  # \S
# `\b` over the ASCII `\w` = [0-9A-Za-z_]. A Python `\b` treats every
# Unicode letter as a word character and so would miss `ページPAGE`.
_WB = r"(?<![0-9A-Za-z_])"
_WA = r"(?![0-9A-Za-z_])"

_RE_PAGEREF = re.compile(_WB + "PAGEREF" + _WS_RUN + r'("[^"]+"' + "|" + _NOT_WS + "+)")
_RE_HYPERLINK = re.compile(
    _WB + "HYPERLINK" + _WS_RUN + r"\\" + "l" + _WS_RUN + r'("[^"]+"' + "|" + _NOT_WS + "+)"
)
_RE_TOC = re.compile(_WB + "TOC" + _WA)
_RE_TOC_ANCHOR = re.compile(r"_Toc[0-9]+", re.IGNORECASE)
_RE_GD_FMLA = re.compile(r"val" + _WS_RUN + r"(-?[0-9]+)")
_RE_VML_SPT = re.compile(r"_t([0-9]+)")
_RE_VML_LEN = re.compile(r"(-?[0-9.]+)(pt|px|in|cm|mm|pc)?")
# Hexadecimal parser: skip whitespace, optional sign, optional 0x.
_RE_INT_HEX = re.compile(f"[{_WS_INNER}]*([+-]?)(?:0[xX])?([0-9a-fA-F]+)")


# ---------------------------------------------------------------------------
# Parse state


@dataclass(slots=True)
class FieldTrack:
    """
    Tracks custom (host-resolvable, non-built-in) complex fields at BLOCK
    scope - the per-paragraph :class:`FieldState` resets each paragraph, but a
    field's result can span many blocks (begin in block 1, end in block N).
    """

    # Global complex-field nesting depth (begin++/end--), spanning paragraphs.
    depth: int = 0
    # Instruction text of the current top-level (depth-1) field, accumulated.
    top_instr: str = ""
    # field id of the current top-level field IF it's a custom field, else None.
    open_id: str | None = None
    # field id to stamp on the block currently being built - the field open when
    # the block started, or one that opened during it (kept set through the
    # block that closes the field).
    mark_block: str | None = None
    next_id: int = 0
    registry: dict[str, FieldDef] = dc_field(default_factory=dict)


@dataclass(slots=True)
class ParseCtx:

    warnings: WarningSink
    # Header/footer mode: PAGE / NUMPAGES fields become live {page}/{pages}
    # tokens (the layout substitutes them per page). In the body, fields keep
    # their cached result text - a TOC's "page 5" should stay "5".
    field_tokens: bool
    # Content-control registry filled as w:sdt elements are parsed; shared
    # across body and band parts so ids never collide.
    sdts: dict[str, IRSdtProps]
    # Capture non-built-in complex fields into a model field registry + stamp
    # the result blocks' field_id. True for the body only - bands/footnotes keep
    # their cached result flattened (custom fields live in the body).
    track_fields: bool
    # Block-scoped complex-field tracker - survives across paragraphs.
    field_track: FieldTrack
    theme: Theme = EMPTY_THEME
    next_sdt: int = 0
    # Word's Design > Watermark, captured while walking a header's ``w:pict``
    # runs and hoisted OUT of the block stream (document-wide, not a body shape).
    # First one wins; mapped to ``Document.watermark``.
    watermark: IRWatermark | None = None
    # Ids of the block-level w:sdt ancestors currently open (outer→inner),
    # stamped onto each block as `sdt_path`.
    block_sdt_stack: list[str] = dc_field(default_factory=list)
    # Ids of the inline w:sdt ancestors currently open (outer→inner),
    # snapshotted onto each run created by `parse_run` as `sdt_path`.
    inline_sdt_stack: list[str] = dc_field(default_factory=list)
    # Bookmark names seen between paragraphs, attached to the NEXT paragraph.
    pending_bookmarks: list[str] = dc_field(default_factory=list)
    # Bookmark names collected inside the paragraph currently being walked.
    current_bookmarks: list[str] | None = None
    # Block-level bookmark markers, attached at offset 0 of the NEXT paragraph.
    pending_markers: list[BookmarkMarker] = dc_field(default_factory=list)
    # Bookmark markers (start/end + offset) inside the paragraph being walked.
    current_markers: list[BookmarkMarker] | None = None
    # Block-level comment range markers, attached at offset 0 of the NEXT
    # paragraph (Word closes the previous range and opens the next one between
    # the two paragraphs).
    pending_comment_markers: list[CommentMarker] = dc_field(default_factory=list)
    # Comment range markers inside the paragraph being walked.
    current_comment_markers: list[CommentMarker] | None = None
    # Block-level tracked-change markers, attached at offset 0 of the NEXT
    # paragraph (a w:ins/w:del that wraps whole paragraphs sits between them).
    pending_revision_markers: list[RevisionMarker] = dc_field(default_factory=list)
    # Tracked-change markers inside the paragraph being walked.
    current_revision_markers: list[RevisionMarker] | None = None
    # Open ``w:moveFromRangeStart``/``w:moveToRangeStart`` ids per side (0 =
    # moveFrom, 1 = moveTo), innermost last - the same nesting
    # ``move_range`` tracks. A move element takes the innermost open id of its
    # own side; the End marker closes the matching pair.
    open_move_ranges: list[list[str]] = dc_field(
        default_factory=lambda: [[], []]
    )


@dataclass(slots=True)
class FieldState:

    depth: int = 0
    instr: str = ""
    # True between "separate" and "end" when the field became a token - the
    # cached result runs must not ALSO be emitted.
    suppress_result: bool = False
    # Set between "separate" and "end" for a PAGEREF field: the bookmark it
    # points at. Its cached result runs (the page number) are tagged with this
    # in-document anchor so a TOC whose entries are plain text + a PAGEREF (no
    # surrounding hyperlink) still maps each entry to their heading.
    pageref_anchor: str | None = None
    # The verbatim instrText of a `TOC` field in this paragraph (first one
    # wins) - surfaced on IRParagraph.toc_field so a headless render can anchor
    # a built TOC.
    toc_instr: str | None = None
    # Set between "separate" and "end" for a built-in inline field whose cached
    # result we keep (DATE/TIME/IF): the field id stamped on those result runs.
    result_field_id: str | None = None
    # w:dirty from the BEGIN marker: the cached result is stale, so Word refreshes
    # it on open. Carried onto the FieldDef and re-emitted on the begin marker.
    dirty: bool = False


def _new_field_track() -> FieldTrack:
    return FieldTrack()


def _new_ctx(
    warnings: WarningSink,
    field_tokens: bool,
    sdts: dict[str, IRSdtProps],
    track_fields: bool,
    next_sdt: int = 0,
    theme: Theme = EMPTY_THEME,
) -> ParseCtx:
    return ParseCtx(
        warnings=warnings,
        field_tokens=field_tokens,
        sdts=sdts,
        track_fields=track_fields,
        field_track=_new_field_track(),
        next_sdt=next_sdt,
        theme=theme,
    )


def decide_custom_field(ctx: ParseCtx, dirty: bool = False) -> None:
    """
    Open a custom field if the just-completed top-level instruction is a
    non-built-in one (idempotent - only the first call per field, e.g. at
    `separate`, opens it).

    `dirty` is the w:dirty flag read off that field's own BEGIN marker, so a
    stale cached result is announced no matter which kind of field it is.
    """
    ft = ctx.field_track
    if ft.open_id is not None or not is_custom_field_instruction(ft.top_instr):
        return
    fid = f"field{ft.next_id}"
    ft.next_id += 1
    ft.registry[fid] = FieldDef(
        kind="custom",
        id=fid,
        instruction=ft.top_instr,
        name=parse_field_instruction(ft.top_instr).name,
        dirty=dirty,
    )
    ft.open_id = fid
    ft.mark_block = fid


def inline_offset(out: list[IRInline] | tuple[IRInline, ...]) -> int:
    """UTF-16 offset accumulated so far in a paragraph's inline list (runs count
    their text; a soft break occupies one offset; images contribute nothing).
    measured with :func:`unified_libs.unicode_text.utf16.u16_len`."""
    n = 0
    for inl in out:
        if isinstance(inl, IRInlineRun):
            n += u16_len(inl.text)
        elif isinstance(inl, IRInlineBreak):
            n += 1
    return n


# ---------------------------------------------------------------------------
# Document / band entry points


#: Top-level body children parsed per XML call. A bounded chunk keeps only a
#: few thousand blocks' nodes alive at once while preserving the walker's state
#: (fields, bookmarks, sdt nesting) across chunks. The character threshold is
#: checked after appending a complete child, which may itself exceed it.
_BODY_CHUNK_BLOCKS = 8_000
_BODY_CHUNK_CHARS = 4 * 1024 * 1024


def _document_source_from_text(xml_text: str) -> BodyStreamInfo:
    """The document-level facts a whole-part parse already has in hand."""
    info = BodyStreamInfo()
    info.body_found = True
    info.document_open = xml_text
    info.body_open = xml_text
    info.background = element_snippet(xml_text, "w:background")
    return info


def _parse_document_children(
    body_children: Iterable[tuple[str, str]],
    part_name: str,
    warnings: WarningSink,
    *,
    source: BodyStreamInfo,
    theme: Theme,
) -> IRDocument:
    """Walk body children into an :class:`IRDocument`.

    ``source`` is filled before the first child (whole-part parse) or by the
    streaming splitter as soon as ``w:body`` is found. It carries the opening
    tags used for SVG namespace bindings and the ``w:background`` snippet.
    """
    sdts: dict[str, IRSdtProps] = {}
    ctx = _new_ctx(warnings, field_tokens=False, sdts=sdts, track_fields=True, theme=theme)

    blocks: list[IRBlock] = []
    sect_pr: XmlNode | None = None
    chunk: list[str] = []
    chunk_chars = 0
    bindings: dict[str, str] | None = None

    def parse_chunk(raw: str) -> tuple[XmlNode, ...]:
        nonlocal bindings
        nodes = parse_xml(raw, part_name)
        if "svgBlip" in raw:
            if bindings is None:
                bindings = namespaces(opening_attributes(source.document_open, "w:document"))
                bindings = namespaces(opening_attributes(source.body_open, "w:body"), bindings)
            return tuple(normalize_svg_nodes(node, bindings) for node in nodes)
        return tuple(nodes)

    try:
        for tag, raw in body_children:
            if tag == "w:sectPr":
                if sect_pr is None:
                    nodes = parse_xml(raw, part_name)
                    if nodes:
                        sect_pr = nodes[0]
                continue
            chunk.append(raw)
            chunk_chars += len(raw)
            if len(chunk) >= _BODY_CHUNK_BLOCKS or chunk_chars >= _BODY_CHUNK_CHARS:
                walk_blocks(parse_chunk("".join(chunk)), blocks, ctx)
                chunk.clear()
                chunk_chars = 0
    except ValueError as e:
        # The streaming splitter must not turn a malformed body into an empty
        # document. Keep the MALFORMED_XML contract for truncated or unclosed
        # XML.
        raise ImportError("MALFORMED_XML", f"Failed to parse {part_name}: {e}") from None
    if not source.body_found:
        raise ImportError("MALFORMED_XML", f"{part_name} has no w:document/w:body root.")
    if chunk:
        walk_blocks(parse_chunk("".join(chunk)), blocks, ctx)

    section = parse_section(sect_pr, warnings) if sect_pr is not None else None

    # w:background is document-global (sibling of w:body) - the page fill color.
    bg_el: XmlNode | None = None
    if source.background is not None:
        bg_nodes = parse_xml(source.background, part_name)
        bg_el = bg_nodes[0] if bg_nodes else None
    bg_color = attr(bg_el, "w:color") if bg_el is not None else None
    # assigns ``out.pageColorHex`` afterwards - collect, then freeze.
    page_color_hex = bg_color if (bg_color and bg_color != "auto") else None

    fields = ctx.field_track.registry
    kwargs: dict[str, Any] = {}
    if fields:
        kwargs["fields"] = fields
    if page_color_hex:
        kwargs["page_color_hex"] = page_color_hex
    return IRDocument(blocks=tuple(blocks), section=section, sdts=sdts, **kwargs)


def parse_document_xml(
    xml_text: str, part_name: str, warnings: WarningSink, *, theme: Theme = EMPTY_THEME,
) -> IRDocument:
    if not has_element(xml_text, "w:body"):
        raise ImportError("MALFORMED_XML", f"{part_name} has no w:document/w:body root.")
    return _parse_document_children(
        iter_body_children(xml_text),
        part_name,
        warnings,
        source=_document_source_from_text(xml_text),
        theme=theme,
    )


def parse_document_stream(
    chunks_factory: Callable[[], Iterable[bytes]],
    part_name: str,
    warnings: WarningSink,
    *,
    theme: Theme = EMPTY_THEME,
) -> IRDocument:
    """Parse the main part from a fresh UTF-8 byte-chunk stream.

    ``chunks_factory`` is called once and must return an iterator over the
    part's bytes. This is the bounded-memory path for very large parts: the
    splitter decodes incrementally and drops consumed text, so the whole
    423 MB ``str`` never exists. Without the optional native scanner the
    splitter falls back to decoding the whole part, so behaviour is unchanged
    on a machine where the extension was not built.
    """
    info = BodyStreamInfo()
    return _parse_document_children(
        iter_body_children_stream(chunks_factory(), info),
        part_name,
        warnings,
        source=info,
        theme=theme,
    )


def parse_header_footer_xml(
    xml_text: str,
    part_name: str,
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps] | None = None,
    watermark_out: list[IRWatermark] | None = None,
    *,
    theme: Theme = EMPTY_THEME,
) -> list[IRBlock]:
    """Parse a header or footer part: the same block content under a
    ``w:hdr`` or ``w:ftr`` root.

    Pass the document's sdt registry so band controls join the same id space.

    ``watermark_out`` collects Word's text watermark found in this part (it is
    document-wide, so the caller keeps the first across all header parts).
    """
    registry: dict[str, IRSdtProps] = {} if sdts is None else sdts
    nodes = parse_xml(xml_text, part_name)
    if "svgBlip" in xml_text:
        nodes = [normalize_svg_nodes(node, {}) for node in nodes]
    root = root_el(nodes, "w:hdr")
    if root is None:
        root = root_el(nodes, "w:ftr")
    if root is None:
        raise ImportError("MALFORMED_XML", f"{part_name} has no w:hdr/w:ftr root.")
    ctx = _new_ctx(
        warnings,
        field_tokens=True,
        sdts=registry,
        track_fields=False,
        next_sdt=len(registry),
        theme=theme,
    )
    blocks: list[IRBlock] = []
    walk_blocks(children(root), blocks, ctx)
    if watermark_out is not None and ctx.watermark is not None:
        watermark_out.append(ctx.watermark)
    return blocks


# ---------------------------------------------------------------------------
# Block-level walk

# Word keeps its own scratch bookmarks in the file (`_GoBack`,
# `_Toc_Placeholder`) and hides them behind the Bookmark dialog's "Hidden
# bookmarks" box; keeps them in the model too and filters at display.
# Visible names are the ones that are not hidden and do not start with '_'.
# Dropping them here would lose them on every Word round trip, so they are
# imported and filtered by the Marks list instead.


def bookmark_name(node: XmlNode) -> str | None:
    name = attr(node, "w:name")
    return name if name else None


def math_para_jc(node: XmlNode) -> str | None:
    """
    Alignment of a display equation from ``m:oMathPara/m:oMathParaPr/m:jc``.
    Returns ``"left"``/``"center"``/``"right"``, or ``None`` for anything else.
    """
    pr = el(node, "m:oMathParaPr")
    jc = el(pr, "m:jc") if pr is not None else None
    v = attr(jc, "m:val") if jc is not None else None
    if v in ("left", "right"):
        return v
    if v in ("center", "centerGroup"):
        return "center"
    return None


def math_para_scale(p_node: XmlNode) -> float | None:
    """
    Uniform scale of a display equation from its paragraph's run font size
    (``w:p/w:pPr/w:rPr/w:sz``, half-points) relative to the base display size.
    Returns ``None`` when absent or ≈1 (the default size).
    """
    p_pr = el(p_node, "w:pPr")
    r_pr = el(p_pr, "w:rPr") if p_pr is not None else None
    sz = el(r_pr, "w:sz") if r_pr is not None else None
    hp = float("nan")
    if sz is not None:
        raw = attr(sz, "w:val")
        n = None if raw is None else _parse_number(raw)
        hp = float("nan") if n is None else n
    if not math.isfinite(hp) or hp <= 0:
        return None
    scale = half_points_to_px(hp) / EQUATION_DISPLAY_PX
    return None if abs(scale - 1) < 0.02 else scale


def math_uniform_run_size(math_para: XmlNode) -> float | None:
    """Return the explicit half-point size when every math run has the same size."""
    stack = [math_para]
    sizes: list[float] = []
    while stack:
        node = stack.pop()
        if node.tagName == "m:r":
            r_pr = el(node, "w:rPr")
            size_node = el(r_pr, "w:sz") if r_pr is not None else None
            raw = attr(size_node, "w:val") if size_node is not None else None
            size = _parse_number(raw) if raw is not None else None
            if size is None or not math.isfinite(size) or size <= 0:
                return None
            sizes.append(size)
        else:
            stack.extend(children(node))
    if not sizes or any(size != sizes[0] for size in sizes[1:]):
        return None
    return sizes[0]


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


BUILTIN_INLINE = frozenset({"PAGE", "NUMPAGES", "DATE", "TIME", "IF", "REF", "PAGEREF"})

FIELD_SPEC_STYLE = CharStyle(
    font_family="",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)


def page_token_for(spec: FieldSpec) -> str:
    """Return the layout token, with its format suffix inside the braces
    (``{page:Roman}``), that a page field expands to. Layout substitutes per page."""
    if spec.type == "NUMPAGES":
        return "{pages}"
    if spec.type == "PAGE":
        num_fmt = spec.num_fmt
        if num_fmt and num_fmt != "arabic":
            return f"{{page:{num_fmt}}}"
        return "{page}"
    return ""


def field_token(instr: str) -> str | None:
    """
    ``" PAGE \\* MERGEFORMAT "`` → ``"{page}"``. Layout substitutes per page.
    The number-format switch is carried into the token (``{page:Roman}`` and
    friends) so a roman/alpha page-number field keeps its format through the
    band path; NUMPAGES has no format token and always maps to ``{pages}``.
    The instruction is tokenized and keyed on its first keyword - a ``PAGE``
    appearing as a later argument (e.g. an IF comparison) is not a page field.
    """
    parsed = parse_field_instruction(instr)
    if parsed.name not in ("PAGE", "NUMPAGES"):
        return None
    spec = parse_field_spec(parsed, FIELD_SPEC_STYLE)
    if spec is None:
        return None
    return page_token_for(spec)


def anchor_from_instr(instr: str) -> str | None:
    """
    The in-document bookmark a TOC entry points at: `` PAGEREF _Toc12345 \\h ``
    or `` HYPERLINK \\l "_Toc12345" `` → ``"_Toc12345"``.
    """
    m = _RE_PAGEREF.search(instr)
    if m is None:
        m = _RE_HYPERLINK.search(instr)
    if m is None:
        return None
    token = m.group(1)
    if token.startswith('"'):
        token = token[1:]
    if token.endswith('"'):
        token = token[:-1]
    return token


def track_change_text(node: XmlNode) -> str:
    """
    Verbatim payload of a tracked change.

    A deletion keeps its run text in ``w:delText`` rather than ``w:t``, so a
    plain ``w:t`` walk would come back empty; tabs and soft breaks flatten to
    their character equivalents the same way run text is read. A DELETED FIELD
    CODE comes as ``w:delInstrText`` instead - same payload shape, and without
    it the instruction vanished from the point marker and the round trip
    emitted an empty ``<w:del/>`` (measured).
    """
    parts: list[str] = []

    def walk(n: XmlNode) -> None:
        tag = n.tagName
        if tag in ("w:delText", "w:t", "w:delInstrText"):
            parts.append(text_of(n))
            return
        if tag == "w:tab":
            parts.append("\t")
            return
        if tag in ("w:br", "w:cr"):
            parts.append("\n")
            return
        for child in children(n):
            walk(child)

    walk(node)
    return "".join(parts)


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
            # element, paired on their own w:id. Word writes them so an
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
                    # the paragraph's tab-stop chain (Word ignores stops for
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
                # Word wraps newer markup (drawings, groups) in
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


def handle_fld_char(
    node: XmlNode,
    run_props: IRRunProps,
    out: list[IRInline],
    ctx: ParseCtx,
    field: FieldState,
) -> None:
    ft = ctx.field_track
    kind = attr(node, "w:fldCharType")
    if kind == "begin":
        field.depth += 1
        if field.depth == 1:
            field.instr = ""
            field.suppress_result = False
            field.pageref_anchor = None
            field.result_field_id = None
        # w:dirty rides the BEGIN marker itself. ST_OnOff spellings: anything but
        # an explicit "0"/"false"/"off"/"none" (a bare attribute is ON).
        dirty = attr(node, "w:dirty")
        field.dirty = dirty is not None and dirty.lower() not in ("0", "false", "off", "none")
        if ctx.track_fields:
            ft.depth += 1
            if ft.depth == 1:
                ft.top_instr = ""
                ft.open_id = None
    elif kind == "separate":
        # Custom field's instruction is complete by `separate` - open it now so
        # its result blocks (which follow) get tagged with the field id.
        if ctx.track_fields and ft.depth == 1:
            decide_custom_field(ctx, field.dirty)
        if field.depth != 1:
            return
        # Built-in inline field → a field object (body only; bands keep the
        # token path below for back-compat). PAGE/NUMPAGES emit a tagged
        # {page}/{pages} token; DATE/TIME/IF keep their cached result runs,
        # tagged via resultFieldId.
        if ctx.track_fields:
            parsed = parse_field_instruction(field.instr)
            # A table formula's "keyword" is the formula itself, so it is
            # recognised by its leading `=` rather than by a fixed keyword set.
            if parsed.name in BUILTIN_INLINE or parsed.name.startswith("="):
                spec = parse_field_spec(parsed, FIELD_SPEC_STYLE)
                # A TOC entry's PAGEREF/REF (auto `_Toc…` anchor) belongs to
                # the tocEntry/pagerefAnchor path - capturing it as a cross-
                # reference field would freeze the TOC into un-regenerable
                # frozen references. Matched on the generated form only
                # (`_Toc` + digits), so a hand-made `_TocNotes` bookmark keeps
                # its editable field.
                is_toc_anchor = (
                    spec is not None
                    and spec.type in ("REF", "PAGEREF")
                    and _RE_TOC_ANCHOR.fullmatch(spec.bookmark) is not None
                )
                if spec is not None and not is_toc_anchor:
                    fid = f"field{ft.next_id}"
                    ft.next_id += 1
                    ft.registry[fid] = FieldDef(
                        kind="builtin",
                        id=fid,
                        instruction=field.instr,
                        name=parsed.name,
                        spec=spec,
                        dirty=field.dirty,
                    )
                    if spec.type in ("PAGE", "NUMPAGES"):
                        out.append(
                            IRInlineRun(
                                text=page_token_for(spec),
                                props=run_props,
                                field_id=fid,
                            )
                        )
                        field.suppress_result = True
                    else:
                        field.result_field_id = fid
                    return
        token = field_token(field.instr) if ctx.field_tokens else None
        if token:
            out.append(IRInlineRun(text=token, props=run_props))
            field.suppress_result = True  # the cached result would duplicate it
    elif kind == "end":
        if ctx.track_fields and ft.depth > 0:
            if ft.depth == 1:
                decide_custom_field(ctx)  # no `separate` → no cached result
                ft.open_id = None  # closed - but markBlock keeps this block
                ft.top_instr = ""
            ft.depth -= 1
        if field.depth > 0:
            field.depth -= 1
        if field.depth == 0:
            # Field without a "separate" (no cached result): emit the token now.
            if not field.suppress_result:
                token = field_token(field.instr) if ctx.field_tokens else None
                if token:
                    out.append(IRInlineRun(text=token, props=run_props))
            field.instr = ""
            field.suppress_result = False
            field.pageref_anchor = None
            field.result_field_id = None


def symbol_glyph(char_hex: str) -> str:
    """
    Decode a w:sym/@w:char hex code point to its glyph. Word stores symbol-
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


# ---------------------------------------------------------------------------
# Images


@dataclass(frozen=True, slots=True)
class ParsedAnchor:

    # "square" for square/tight/through wrap, "block" otherwise.
    wrap: Literal["square", "block"]
    # True for an anchor whose wrap mode the model can't express (caller warns).
    unsupported: bool
    align: Literal["left", "right", "center"] | None = None
    valign: Literal["top", "center", "bottom"] | None = None
    float: IRAnchorFloat | None = None
    # Verbatim `wp:wrap*` child of the `wp:anchor`, when present — the wrap
    # is re-emitted as-is by the writer so `wrapText` sides and
    # wrapTight/wrapThrough polygons survive the round trip.
    wrap_xml: str | None = None


def parse_anchor_props(anchor: XmlNode) -> ParsedAnchor:
    """
    wp:anchor wrap + float extraction shared by the image and shape drawing
    paths. Square/tight/through wrap → the model's "square" float; wrapNone
    (behind/in-front of text) → an absolutely-positioned anchor; only
    topAndBottom/none-without-wrapNone fall back to block flow.
    """
    square = el(anchor, "wp:wrapSquare")
    if square is None:
        square = el(anchor, "wp:wrapTight")
    if square is None:
        square = el(anchor, "wp:wrapThrough")
    wrap_none = el(anchor, "wp:wrapNone")
    pos_h = el(anchor, "wp:positionH")
    pos_v = el(anchor, "wp:positionV")
    align_text = el(pos_h, "wp:align") if pos_h is not None else None
    align_val = text_of(align_text) if align_text is not None else None
    valign_text = el(pos_v, "wp:align") if pos_v is not None else None
    valign_val = text_of(valign_text) if valign_text is not None else None
    if square is not None:
        result = ParsedAnchor(wrap="square", unsupported=False)
    else:
        result = ParsedAnchor(wrap="block", unsupported=wrap_none is None)
    if align_val in ("left", "right", "center"):
        result = replace(
            result, align=cast(Literal["left", "right", "center"], align_val)
        )
    if valign_val in ("top", "center", "bottom"):
        result = replace(
            result, valign=cast(Literal["top", "center", "bottom"], valign_val)
        )
    # wp:positionH holds EITHER wp:align OR wp:posOffset, never both, and an
    # explicit anchor always names its position with the offset form while the
    # writer's own square-float payload aligns in the column instead. That is
    # what tells an anchored+wrapSquare drawing - a POSITION reference and a
    # TEXT FLOW at once - apart from a plain square float, so the anchor can
    # survive a round trip next to its wrap rather than one of the two.
    explicit = wrap_none is not None or (
        result.wrap == "square"
        and pos_h is not None
        and (
            el(pos_h, "wp:posOffset") is not None
            # Word also anchors a page-background float with wp:align alone -
            # no wp:posOffset (e.g. a full-page behindDoc picture aligned to
            # the page edge). behindDoc/anchorId name it an anchor; a bare
            # square float with align and neither signal stays a plain float.
            or (
                align_val is not None
                and (
                    attr(anchor, "behindDoc") == "1"
                    or attr(anchor, "wp14:anchorId")
                )
            )
        )
    )
    if explicit:
        dec = find_deep(anchor, "adec:decorative")
        z_n = num_attr(anchor, "relativeHeight")
        kwargs: dict[str, Any] = {
            "behind": attr(anchor, "behindDoc") == "1",
            "offset_x_emu": pos_offset_emu(pos_h),
            "offset_y_emu": pos_offset_emu(pos_v),
            "rel_from_h": rel_from_h(pos_h),
            "rel_from_v": rel_from_v(pos_v),
            "decorative": dec is not None and attr(dec, "val") != "0",
        }
        if z_n is not None:
            kwargs["z"] = int(z_n)
        result = replace(result, float=IRAnchorFloat(**kwargs))
    # Keep the wrap element verbatim: the writer re-emits it instead of
    # reconstructing `wp:wrapSquare/wp:wrapNone` from the coarse `wrap` kind,
    # so `wp:wrapTight`/`wp:wrapThrough` polygons and `wrapText` sides
    # survive the round trip.
    wrap_el = square
    if wrap_el is None:
        wrap_el = el(anchor, "wp:wrapTopAndBottom")
    if wrap_el is None:
        wrap_el = wrap_none
    if wrap_el is not None:
        try:
            result = replace(result, wrap_xml=stringify_verbatim(wrap_el))
        except Exception:
            # The wrap kind is still usable even without the verbatim
            # payload; never block the import on a cosmetic capture.
            pass
    return result


def pos_offset_emu(pos: XmlNode | None) -> float:
    """
    wp:positionH|V → wp:posOffset (EMU, signed). Absent/non-numeric → 0. Word
    wraps wp14 *percentage* positioning in ``mc:AlternateContent``, which
    pushes the absolute ``wp:posOffset`` down into ``mc:Fallback`` - recover it
    by descending (within a wp:positionH|V the only nested posOffset IS the
    fallback).
    """
    if pos is None:
        return 0.0
    off = el(pos, "wp:posOffset")
    if off is None:
        off = find_deep(pos, "wp:posOffset")
    if off is None:
        return 0.0
    n = _parse_number(text_of(off))
    return 0.0 if n is None else n


REL_FROM_H = frozenset(
    {"page", "margin", "column", "leftMargin", "rightMargin", "character"}
)
REL_FROM_V = frozenset({"page", "margin", "paragraph", "line", "topMargin", "bottomMargin"})

RelFromH = Literal["page", "margin", "column", "leftMargin", "rightMargin", "character"]
RelFromV = Literal["page", "margin", "paragraph", "line", "topMargin", "bottomMargin"]


def rel_from_h(pos: XmlNode | None) -> RelFromH:
    """
    wp:positionH/@relativeFrom - OOXML default is "column". Unknown → "column".
    """
    v = attr(pos, "relativeFrom") if pos is not None else None
    if v and v in REL_FROM_H:
        return cast(RelFromH, v)
    return "column"


def rel_from_v(pos: XmlNode | None) -> RelFromV:
    """
    wp:positionV/@relativeFrom - OOXML default is "paragraph".
    """
    v = attr(pos, "relativeFrom") if pos is not None else None
    if v and v in REL_FROM_V:
        return cast(RelFromV, v)
    return "paragraph"


def parse_drawing(drawing: XmlNode, ctx: ParseCtx) -> IRInline | None:
    """
    DrawingML: w:drawing → wp:inline|wp:anchor → … → a:blip r:embed. The exact
    nesting varies by producer, so the blip is found by deep search.
    """
    anchor = el(drawing, "wp:anchor")
    container = el(drawing, "wp:inline")
    if container is None:
        container = anchor
    if container is None:
        return None
    graphic_data = find_deep(container, "a:graphicData")
    if (
        graphic_data is not None
        and attr(graphic_data, "uri")
        == "http://schemas.openxmlformats.org/drawingml/2006/chart"
    ):
        ctx.warnings.add(
            "chart-skipped",
            "A chart drawing was skipped; chart import and rendering are not supported.",
        )
        return None
    # A grouped-shapes container (…/wordprocessingGroup → wpg:wgp) - a wps:wsp
    # lives INSIDE it, so this must be checked BEFORE the plain-shape branch.
    wgp = find_deep(container, "wpg:wgp")
    if wgp is not None:
        group = parse_shape_group_drawing(wgp, container, anchor, ctx)
        if group is not None:
            return group
        ctx.warnings.add(
            "shape-skipped",
            "A grouped drawing without any supported member shapes was skipped.",
        )
        return None
    # A DrawingML preset shape (…/wordprocessingShape → wps:wsp) has no a:blip.
    wsp = find_deep(container, "wps:wsp")
    if wsp is not None:
        shape = parse_shape_wsp(wsp, container, anchor, ctx)
        if shape is not None:
            return shape
        ctx.warnings.add(
            "shape-skipped",
            "A drawing shape without a supported geometry (no preset or custom"
            " path) was skipped.",
        )
        return None
    blip = find_deep(container, "a:blip")
    # r:embed = image bytes packaged inside the docx; r:link = a "Link to File"
    # image whose bytes live outside the package. Accept either - the media
    # store resolves an external rel to its URL.
    rel_id = None
    if blip is not None:
        rel_id = attr(blip, "r:embed")
        if rel_id is None:
            rel_id = attr(blip, "r:link")
    if not rel_id:
        ctx.warnings.add(
            "images-skipped", "A drawing without an embedded image reference was skipped."
        )
        return None
    extent = el(container, "wp:extent")
    # assigns widthEmu/heightEmu/crop/rotationDeg/anchor* onto
    # `image` after the literal - collect, then freeze.
    kwargs: dict[str, Any] = {
        "rel_id": rel_id,
        "anchored": anchor is not None,
        "drawing_inline": anchor is None,
    }
    if blip is not None:
        svg_rel_id = svg_embed(blip)
        if svg_rel_id:
            kwargs["svg_rel_id"] = svg_rel_id
        elif svg_rel_id is not None:
            ctx.warnings.add(
                "svg-companion-unresolved",
                "An SVG companion has no embedded image relationship.",
            )
    # wp14:anchorId/editId - Word's persistent drawing ids, on the container.
    apply_drawing_ids(kwargs, container)
    cx = num_attr(extent, "cx")
    if cx is not None:
        kwargs["width_emu"] = cx
    cy = num_attr(extent, "cy")
    if cy is not None:
        kwargs["height_emu"] = cy
    # a:srcRect - crop insets in 1/1000 of a percent (so 10% = 10000).
    # Normalize to a 0..1 fraction per edge; skip a degenerate rect.
    src_rect = find_deep(container, "a:srcRect")
    if src_rect is not None:

        def inset(name: str) -> float:
            v = num_attr(src_rect, name)
            return v / 100000 if (v is not None and math.isfinite(v)) else 0.0

        crop = IRCrop(
            left=inset("l"), top=inset("t"), right=inset("r"), bottom=inset("b")
        )
        if (
            (crop.left or crop.top or crop.right or crop.bottom)
            and crop.left + crop.right < 1
            and crop.top + crop.bottom < 1
        ):
            kwargs["crop"] = crop
    # pic spPr a:xfrm@rot - clockwise rotation in 60000ths of a degree.
    pic_sp_pr = find_deep(container, "pic:spPr")
    xfrm = el(pic_sp_pr, "a:xfrm") if pic_sp_pr is not None else None
    pic_rot = num_attr(xfrm, "rot")
    if pic_rot is not None and pic_rot != 0:
        kwargs["rotation_deg"] = pic_rot / 60000
    if anchor is not None:
        ap = parse_anchor_props(anchor)
        kwargs["anchor_wrap"] = ap.wrap
        if ap.align:
            kwargs["anchor_align"] = ap.align
        if ap.valign:
            kwargs["anchor_valign"] = ap.valign
        if ap.float is not None:
            kwargs["anchor_float"] = ap.float
        elif ap.unsupported:
            ctx.warnings.add(
                "images-anchored",
                "Some floating images (overlapping or top-and-bottom wrap) were"
                " placed in the text flow.",
            )
        if ap.wrap_xml:
            kwargs["wrap_xml"] = ap.wrap_xml
    return IRInlineImage(**kwargs)


# ---------------------------------------------------------------------------
# Custom geometry / DrawingML shapes


def parse_cust_geom(cust_geom: XmlNode, ctx: ParseCtx) -> ShapePath | None:
    """
    a:custGeom → a:pathLst/a:path into a normalized (0-1) ShapePath. Point
    coords are divided by the a:path @w/@h design space so the model path is
    box-independent. Unmodeled commands (a:arcTo / a:quadBezTo), malformed
    segments, and any a:path beyond the first are dropped - but never silently:
    a ``custom-path-simplified`` warning fires (warn-don't-drop contract).
    """
    path_lst = el(cust_geom, "a:pathLst")
    paths = els(path_lst, "a:path") if path_lst is not None else ()
    if not paths:
        return None
    path = paths[0]
    # Extra sub-paths (a:pathLst with >1 a:path) collapse to the first.
    simplified = len(paths) > 1
    w_n = num_attr(path, "w")
    h_n = num_attr(path, "h")
    w = 0.0 if w_n is None else w_n
    h = 0.0 if h_n is None else h_n
    if w <= 0 or h <= 0:
        return None  # no design space to normalize against

    def pt_of(node: XmlNode) -> tuple[float, float]:
        x_n = num_attr(node, "x")
        y_n = num_attr(node, "y")
        return ((0.0 if x_n is None else x_n) / w, (0.0 if y_n is None else y_n) / h)

    segments: list[Any] = []
    for cmd in children(path):
        tag = cmd.tagName
        if tag == "a:moveTo":
            p = el(cmd, "a:pt")
            if p is not None:
                x, y = pt_of(p)
                segments.append(PathMoveTo(x=x, y=y))
            else:
                simplified = True
        elif tag == "a:lnTo":
            p = el(cmd, "a:pt")
            if p is not None:
                x, y = pt_of(p)
                segments.append(PathLineTo(x=x, y=y))
            else:
                simplified = True
        elif tag == "a:cubicBezTo":
            pts = els(cmd, "a:pt")
            if len(pts) == 3:
                c1x, c1y = pt_of(pts[0])
                c2x, c2y = pt_of(pts[1])
                ex, ey = pt_of(pts[2])
                segments.append(
                    PathCubicBezierTo(x1=c1x, y1=c1y, x2=c2x, y2=c2y, x=ex, y=ey)
                )
            else:
                simplified = True  # a cubic needs exactly 3 points
        elif tag == "a:close":
            segments.append(PathClose())
        else:
            # a:arcTo / a:quadBezTo or any other command we can't represent.
            simplified = True
    if simplified:
        ctx.warnings.add(
            "custom-path-simplified",
            "A freeform shape's custom geometry used path commands we don't"
            " model (arcs, quadratic Béziers, malformed segments, or multiple"
            " sub-paths) — they were simplified out.",
        )
    return ShapePath(segments=tuple(segments)) if segments else None


@dataclass(frozen=True, slots=True)
class WspCore:
    """
    The geometry/style props shared by a leaf shape and a group member.
    """

    preset: str
    adjust: dict[str, float] | None = None
    custom: ShapePath | None = None
    rotation_deg: float | None = None
    fill: IRShapeFill | None = None
    stroke: IRShapeStroke | None = None
    # Verbatim `<a:gradFill>` / `<a:pattFill>` child of a:spPr. Capture-only;
    # the painter does not render it yet. Mutually exclusive with `fill` -
    # when this is set, `fill` is None.
    fill_extra_xml: str | None = None
    # Verbatim `<a:effectLst>` / `<a:effectDag>` child of a:spPr. Capture-only;
    # no effect rendering yet.
    effect_extra_xml: str | None = None
    # Relationship id of the `<a:blipFill>` picture fill's image part (the
    # `r:embed`/`r:link` on its `a:blip`), when the shape carries one and no
    # solid/none fill was decoded. The mapper resolves it through the media
    # store; the raw rId does not survive re-export.
    fill_image_rel_id: str | None = None
    # True only for the modeled plain `<a:stretch><a:fillRect/></a:stretch>`
    # form, without a source rectangle or tile mode.
    fill_image_stretch: bool = False
    text: tuple[IRBlock, ...] | None = None
    text_vertical_anchor: Literal["t", "ctr", "b"] | None = None
    text_insets_emu: tuple[float | None, float | None, float | None, float | None] | None = None
    # True when wps:bodyPr carries `<a:spAutoFit/>`: the box grows to its text.
    text_auto_fit: bool | None = None
    # True when wps:bodyPr carries wrap='none': the text body never wraps.
    text_wrap_none: bool | None = None


def parse_wsp_core(wsp: XmlNode, ctx: ParseCtx) -> WspCore | None:
    sp_pr = el(wsp, "wps:spPr")
    prst_geom = el(sp_pr, "a:prstGeom") if sp_pr is not None else None
    prst = attr(prst_geom, "prst") if prst_geom is not None else None
    cust_geom = el(sp_pr, "a:custGeom") if sp_pr is not None else None
    if prst is None and cust_geom is None:
        return None  # no geometry → not a shape we can place
    # A custom geometry has no preset; keep a "rect" fallback so the box maps.
    custom: ShapePath | None = None
    if cust_geom is not None:
        custom = parse_cust_geom(cust_geom, ctx)
    # a:avLst → a:gd @name/@fmla="val N": the parametric adjust handles.
    adjust: dict[str, float] = {}
    av_lst = el(prst_geom, "a:avLst") if prst_geom is not None else None
    if av_lst is not None:
        for gd in els(av_lst, "a:gd"):
            gd_name = attr(gd, "name")
            fmla = attr(gd, "fmla")
            m = None if fmla is None else _RE_GD_FMLA.fullmatch(fmla)
            if gd_name and m:
                n = _parse_number(m.group(1))
                adjust[gd_name] = 0.0 if n is None else n
    # a:xfrm@rot - clockwise rotation in 60000ths of a degree → degrees.
    xfrm = el(sp_pr, "a:xfrm") if sp_pr is not None else None
    rot = num_attr(xfrm, "rot")
    rotation_deg = None if (rot is None or rot == 0) else rot / 60000

    def srgb_val(parent: XmlNode | None) -> str | None:
        if parent is None:
            return None
        solid = el(parent, "a:solidFill")
        clr = el(solid, "a:srgbClr") if solid is not None else None
        return attr(clr, "val") if clr is not None else None

    fill: IRShapeFill | None = None
    stroke: IRShapeStroke | None = None
    fill_extra_xml: str | None = None
    effect_extra_xml: str | None = None
    fill_image_rel_id: str | None = None
    fill_image_stretch = False
    if sp_pr is not None:
        # Fill: spPr's DIRECT solidFill/noFill/blipFill (never descend into a:ln's fill).
        fill_val = srgb_val(sp_pr)
        if fill_val:
            fill = IRShapeFillSolid(color=f"#{fill_val}")
        elif el(sp_pr, "a:noFill") is not None:
            fill = IRShapeFillNone()
        # A picture fill (a:blipFill) is bound to its image relationship only
        # when no solid/none fill was decoded - the same rule the verbatim
        # gradFill/pattFill capture uses. The mapper resolves the relationship
        # through the media store: it captures the bytes (with the
        # shape-fill-picture-captured warning) when they resolve, and drops
        # the fill with the shape-fill-picture-dropped warning when they do
        # not. A modeled fill wins over a picture fill silently, like gradFill.
        blip_fill = el(sp_pr, "a:blipFill")
        if blip_fill is not None and fill is None:
            blip = el(blip_fill, "a:blip")
            rel_id = attr(blip, "r:embed") if blip is not None else None
            if rel_id is None and blip is not None:
                rel_id = attr(blip, "r:link")
            if rel_id:
                fill_image_rel_id = rel_id
                stretch = el(blip_fill, "a:stretch")
                stretch_children = () if stretch is None else children(stretch)
                fill_rect = el(stretch, "a:fillRect") if stretch is not None else None
                fill_image_stretch = (
                    len(stretch_children) == 1
                    and fill_rect is not None
                    and all(
                        attr(fill_rect, side) is None for side in ("l", "t", "r", "b")
                    )
                    and blip is not None
                    and not children(blip)
                    and el(blip_fill, "a:srcRect") is None
                    and el(blip_fill, "a:tile") is None
                )
            else:
                # Nothing to bind the picture to, so the fill cannot be
                # captured - say so here instead of dropping it silently.
                ctx.warnings.add(
                    "shape-fill-picture-dropped",
                    "A shape picture fill had no embedded image relationship —"
                    " the shape imported without its fill.",
                )
        # Unsupported fills (a:gradFill / a:pattFill): kept VERBATIM so the
        # subtree survives the round trip byte-for-byte; the painter does not
        # render it yet. Only when no solid/none fill was decoded - the model
        # carries exactly one of the two. On a stringify failure fall back to
        # the previous silent-drop behaviour.
        if fill is None:
            for fill_tag in ("a:gradFill", "a:pattFill"):
                extra = el(sp_pr, fill_tag)
                if extra is None:
                    continue
                try:
                    fill_extra_xml = stringify_verbatim(extra)
                except Exception:
                    fill_extra_xml = None
                if fill_extra_xml:
                    break
            else:
                fill_extra_xml = None
        # A text box (wps:cNvSpPr@txBox) with no fill element and no
        # wps:style reference is transparent: Word's text-box default is "no
        # fill", while a bare autoshape falls back to the theme's shape fill.
        if fill is None and fill_image_rel_id is None and fill_extra_xml is None:
            cnv_sp_pr = el(wsp, "wps:cNvSpPr")
            boxed = cnv_sp_pr is not None and attr(cnv_sp_pr, "txBox") in ("1", "true", "on")
            if boxed and el(wsp, "wps:style") is None:
                fill = IRShapeFillNone()
        # Effects (a:effectLst / a:effectDag): kept VERBATIM; no effect
        # rendering yet. On a stringify failure fall back to the previous
        # silent-drop behaviour.
        for effect_tag in ("a:effectLst", "a:effectDag"):
            extra_effect = el(sp_pr, effect_tag)
            if extra_effect is None:
                continue
            try:
                effect_extra_xml = stringify_verbatim(extra_effect)
            except Exception:
                effect_extra_xml = None
            if effect_extra_xml:
                break
        else:
            effect_extra_xml = None
        # Outline: a:ln → noFill (no outline) or solidFill (color) with @w
        # (EMU) width and an optional a:prstDash@val dash preset.
        ln = el(sp_pr, "a:ln")
        if ln is not None:
            if el(ln, "a:noFill") is not None:
                stroke = IRShapeStrokeNone()
            else:
                ln_val = srgb_val(ln)
                solid = el(ln, "a:solidFill")
                scheme = el(solid, "a:schemeClr") if solid is not None else None
                if ln_val is None and scheme is not None and not children(scheme):
                    slot = attr(scheme, "val")
                    ln_val = theme_color(ctx.theme, {
                        "tx1": "dk1", "tx2": "dk2", "bg1": "lt1", "bg2": "lt2",
                    }.get(slot or "", slot or ""))
                if ln_val is not None:
                    w_n = outline_width_emu(ln)
                    if w_n is None:
                        style = el(wsp, "wps:style")
                        ref = el(style, "a:lnRef") if style is not None else None
                        idx = num_attr(ref, "idx")
                        widths = ctx.theme.line_widths_emu
                        if idx is not None and 1 <= idx <= len(widths) and idx.is_integer():
                            w_n = widths[int(idx) - 1]
                    stroke_kwargs: dict[str, Any] = {
                        "color": f"#{ln_val}",
                        "width_pt": (1.0 if w_n is None else w_n / 12700),
                    }
                    prst_dash = el(ln, "a:prstDash")
                    dash = attr(prst_dash, "val") if prst_dash is not None else None
                    if dash:
                        stroke_kwargs["dash"] = dash
                    stroke = IRShapeStrokeSolid(**stroke_kwargs)
        # A text box with no a:ln and no wps:style reference has no outline,
        # the same text-box default that makes an unspecifed fill transparent.
        if stroke is None and ln is None:
            cnv_sp_pr = el(wsp, "wps:cNvSpPr")
            boxed = cnv_sp_pr is not None and attr(cnv_sp_pr, "txBox") in ("1", "true", "on")
            if boxed and el(wsp, "wps:style") is None:
                stroke = IRShapeStrokeNone()
    # Text box body: wps:txbx → w:txbxContent holds a block flow (paragraphs).
    # Parse it as a fresh block container (like a table cell) so any surrounding
    # field/control tracking never leaks into the nested paragraphs.
    txbx = el(wsp, "wps:txbx")
    txbx_content = el(txbx, "w:txbxContent") if txbx is not None else None
    text_blocks: tuple[IRBlock, ...] | None = None
    if txbx_content is not None:
        text_blocks = fresh_block_container(txbx_content, ctx)
    text_vertical_anchor: Literal["t", "ctr", "b"] | None = None
    text_insets_emu: tuple[float | None, float | None, float | None, float | None] | None = None
    text_auto_fit: bool | None = None
    text_wrap_none: bool | None = None
    if txbx_content is not None:
        body_pr = el(wsp, "wps:bodyPr")
        if body_pr is not None:
            text_insets_emu = (
                num_attr(body_pr, "lIns"), num_attr(body_pr, "tIns"),
                num_attr(body_pr, "rIns"), num_attr(body_pr, "bIns"),
            )
            if el(body_pr, "a:spAutoFit") is not None:
                text_auto_fit = True
            if attr(body_pr, "wrap") == "none":
                text_wrap_none = True
        anchor = attr(body_pr, "anchor") if body_pr is not None else None
        if anchor is None or anchor == "t":
            text_vertical_anchor = "t"
        elif anchor == "ctr":
            text_vertical_anchor = "ctr"
        elif anchor == "b":
            text_vertical_anchor = "b"
        else:
            ctx.warnings.add(
                "shape-text-anchor-unsupported",
                "A text box has an unsupported vertical anchor; top alignment is used.",
            )
            text_vertical_anchor = "t"
    return WspCore(
        preset="rect" if prst is None else prst,
        adjust=adjust if adjust else None,
        custom=custom,
        rotation_deg=rotation_deg,
        fill=fill,
        stroke=stroke,
        fill_extra_xml=fill_extra_xml,
        effect_extra_xml=effect_extra_xml,
        fill_image_rel_id=fill_image_rel_id,
        fill_image_stretch=fill_image_stretch,
        text=text_blocks,
        text_vertical_anchor=text_vertical_anchor,
        text_insets_emu=text_insets_emu,
        text_auto_fit=text_auto_fit,
        text_wrap_none=text_wrap_none,
    )


def fresh_block_container(container: XmlNode, ctx: ParseCtx) -> tuple[IRBlock, ...] | None:
    saved_stack = ctx.block_sdt_stack
    saved_track = ctx.track_fields
    ctx.block_sdt_stack = []
    ctx.track_fields = False
    blocks: list[IRBlock] = []
    walk_blocks(children(container), blocks, ctx)
    ctx.block_sdt_stack = saved_stack
    ctx.track_fields = saved_track
    return tuple(blocks) if blocks else None


def parse_shape_wsp(
    wsp: XmlNode, container: XmlNode, anchor: XmlNode | None, ctx: ParseCtx
) -> IRInlineShape | None:
    """
    DrawingML preset shape: wps:wsp → wps:spPr (a:prstGeom, a:solidFill/
    a:noFill, a:ln). Size comes from the container's wp:extent (like an image).
    """
    core = parse_wsp_core(wsp, ctx)
    if core is None:
        return None
    # assigns the extent/anchor/id fields after the literal.
    kwargs: dict[str, Any] = {
        "preset": core.preset,
        "adjust": core.adjust,
        "custom": core.custom,
        "rotation_deg": core.rotation_deg,
        "fill": core.fill,
        "stroke": core.stroke,
        "fill_extra_xml": core.fill_extra_xml,
        "effect_extra_xml": core.effect_extra_xml,
        "fill_image_rel_id": core.fill_image_rel_id,
        "fill_image_stretch": core.fill_image_stretch,
        "text": core.text,
        "text_vertical_anchor": core.text_vertical_anchor,
        "text_insets_emu": core.text_insets_emu,
        "text_auto_fit": core.text_auto_fit,
        "text_wrap_none": core.text_wrap_none,
    }
    extent = el(container, "wp:extent")
    cx = num_attr(extent, "cx")
    if cx is not None:
        kwargs["width_emu"] = cx
    cy = num_attr(extent, "cy")
    if cy is not None:
        kwargs["height_emu"] = cy
    if anchor is not None:
        apply_shape_anchor(kwargs, anchor, ctx)
    apply_drawing_ids(kwargs, container)
    return IRInlineShape(**kwargs)


def xfrm_rect(sp_pr: XmlNode | None) -> tuple[float, float, float | None, float | None]:
    """
    wps:wsp / wpg:grpSp @a:xfrm a:off/a:ext - a group member's local rect in
    the child coordinate space (EMU). Missing extents are distinct from zero.
    """
    xfrm = el(sp_pr, "a:xfrm") if sp_pr is not None else None
    off = el(xfrm, "a:off") if xfrm is not None else None
    ext = el(xfrm, "a:ext") if xfrm is not None else None
    return (
        num_attr(off, "x") or 0.0,
        num_attr(off, "y") or 0.0,
        num_attr(ext, "cx"),
        num_attr(ext, "cy"),
    )


@dataclass(frozen=True, slots=True)
class GroupXfrm:

    off_x: float
    off_y: float
    ext_cx: float
    ext_cy: float
    ch_off_x: float
    ch_off_y: float
    ch_ext_cx: float
    ch_ext_cy: float
    rot_deg: float | None = None


def parse_group_xfrm(wgp: XmlNode) -> GroupXfrm:
    """
    wpg:grpSpPr / a:xfrm - a group's own extent + child coordinate space
    (a:chOff / a:chExt), all in EMU.
    """
    grp_sp_pr = el(wgp, "wpg:grpSpPr")
    xfrm = el(grp_sp_pr, "a:xfrm") if grp_sp_pr is not None else None
    off = el(xfrm, "a:off") if xfrm is not None else None
    ext = el(xfrm, "a:ext") if xfrm is not None else None
    ch_off = el(xfrm, "a:chOff") if xfrm is not None else None
    ch_ext = el(xfrm, "a:chExt") if xfrm is not None else None
    rot = num_attr(xfrm, "rot")
    return GroupXfrm(
        off_x=num_attr(off, "x") or 0.0,
        off_y=num_attr(off, "y") or 0.0,
        ext_cx=num_attr(ext, "cx") or 0.0,
        ext_cy=num_attr(ext, "cy") or 0.0,
        ch_off_x=num_attr(ch_off, "x") or 0.0,
        ch_off_y=num_attr(ch_off, "y") or 0.0,
        ch_ext_cx=num_attr(ch_ext, "cx") or 0.0,
        ch_ext_cy=num_attr(ch_ext, "cy") or 0.0,
        rot_deg=None if (rot is None or rot == 0) else rot / 60000,
    )


def parse_shape_group_data(wgp: XmlNode, ctx: ParseCtx) -> IRShapeGroup | None:
    """
    A grouped-shapes container (wpg:wgp / wpg:grpSp): its child coordinate
    space and its member drawings (leaf wps:wsp shapes and nested wpg:grpSp
    groups). Returns ``None`` when no member has a supported geometry.
    """
    xf = parse_group_xfrm(wgp)
    kids: list[IRShapeChild] = []
    for node in children(wgp):
        if node.tagName == "wps:wsp":
            core = parse_wsp_core(node, ctx)
            if core is None:
                continue
            x_e, y_e, cx_e, cy_e = xfrm_rect(el(node, "wps:spPr"))
            kids.append(
                IRShapeChild(
                    x_emu=x_e,
                    y_emu=y_e,
                    width_emu=cx_e,
                    height_emu=cy_e,
                    preset=core.preset,
                    adjust=core.adjust,
                    custom=core.custom,
                    rotation_deg=core.rotation_deg,
                    fill=core.fill,
                    stroke=core.stroke,
                    fill_extra_xml=core.fill_extra_xml,
                    effect_extra_xml=core.effect_extra_xml,
                    fill_image_rel_id=core.fill_image_rel_id,
                    fill_image_stretch=core.fill_image_stretch,
                    text=core.text,
                    text_vertical_anchor=core.text_vertical_anchor,
                    text_insets_emu=core.text_insets_emu,
                    text_auto_fit=core.text_auto_fit,
                    text_wrap_none=core.text_wrap_none,
                )
            )
        elif node.tagName == "pic:pic":
            # A picture member (pic:pic) inside the group is not supported yet.
            # The group imports without it, so tell the user instead of dropping
            # an image silently.
            ctx.warnings.add(
                "shape-group-picture-dropped",
                "A picture inside a grouped drawing is not supported yet —"
                " the group was imported without it.",
            )
        elif node.tagName == "wpg:grpSp":
            nested = parse_shape_group_data(node, ctx)
            if nested is None:
                continue
            # A nested group's own a:xfrm carries its rect (a:off/a:ext) AND
            # its rotation (a:xfrm@rot) - read both so a rotated nested group
            # round-trips. Its geometry IS the group; a placeholder preset
            # marks it as a (nested) group container for the shape mapper.
            gx = parse_group_xfrm(node)
            kids.append(
                IRShapeChild(
                    x_emu=gx.off_x,
                    y_emu=gx.off_y,
                    width_emu=gx.ext_cx,
                    height_emu=gx.ext_cy,
                    preset="rect",
                    group=nested,
                    rotation_deg=gx.rot_deg,
                )
            )
    if not kids:
        return None
    return IRShapeGroup(
        child_off_x_emu=xf.ch_off_x,
        child_off_y_emu=xf.ch_off_y,
        child_ext_x_emu=xf.ch_ext_cx,
        child_ext_y_emu=xf.ch_ext_cy,
        children=tuple(kids),
    )


def parse_shape_group_drawing(
    wgp: XmlNode, container: XmlNode, anchor: XmlNode | None, ctx: ParseCtx
) -> IRInlineShape | None:
    """
    Top-level grouped shapes: wp:inline|wp:anchor → …/wordprocessingGroup →
    wpg:wgp. The container is a rect box; its preset is a placeholder (never
    painted - the paint layer draws the children when ``group`` is present).
    """
    group = parse_shape_group_data(wgp, ctx)
    if group is None:
        return None
    kwargs: dict[str, Any] = {
        "preset": "rect",
        "group": group,
        "rotation_deg": parse_group_xfrm(wgp).rot_deg,
    }
    extent = el(container, "wp:extent")
    cx = num_attr(extent, "cx")
    if cx is not None:
        kwargs["width_emu"] = cx
    cy = num_attr(extent, "cy")
    if cy is not None:
        kwargs["height_emu"] = cy
    if anchor is not None:
        apply_shape_anchor(kwargs, anchor, ctx)
    apply_drawing_ids(kwargs, container)
    return IRInlineShape(**kwargs)


def apply_shape_anchor(kwargs: dict[str, Any], anchor: XmlNode, ctx: ParseCtx) -> None:
    kwargs["anchored"] = True
    ap = parse_anchor_props(anchor)
    kwargs["anchor_wrap"] = ap.wrap
    if ap.align:
        kwargs["anchor_align"] = ap.align
    if ap.valign:
        kwargs["anchor_valign"] = ap.valign
    if ap.float is not None:
        kwargs["anchor_float"] = ap.float
    elif ap.unsupported:
        ctx.warnings.add(
            "shapes-anchored",
            "Some floating shapes (overlapping or top-and-bottom wrap) were"
            " placed in the text flow.",
        )
    if ap.wrap_xml:
        kwargs["wrap_xml"] = ap.wrap_xml


def apply_drawing_ids(kwargs: dict[str, Any], container: XmlNode) -> None:
    """Copy ``wp14:anchorId``, ``wp14:editId``, and ``wp:docPr/@descr`` from the container."""
    anchor_id = attr(container, "wp14:anchorId")
    if anchor_id:
        kwargs["anchor_id"] = anchor_id
    edit_id = attr(container, "wp14:editId")
    if edit_id:
        kwargs["edit_id"] = edit_id
    doc_pr = el(container, "wp:docPr")
    descr = attr(doc_pr, "descr") if doc_pr is not None else None
    if descr:
        kwargs["alt_text"] = descr


# ---------------------------------------------------------------------------
# Legacy VML (w:pict)


def parse_vml_pict(pict: XmlNode, ctx: ParseCtx) -> IRInline | None:
    """
    Legacy VML (w:pict). Two flavours: a picture (v:shape → v:imagedata r:id,
    checked first) and a drawn shape / text box, mapped read-only into the SAME
    ``kind:"shape"`` IR the DrawingML wps path emits.
    """
    imagedata = find_deep(pict, "v:imagedata")
    rel_id = attr(imagedata, "r:id") if imagedata is not None else None
    if rel_id:
        shape = find_deep(pict, "v:shape")
        style = vml_style(shape)
        # Word's picture watermark (Design > Watermark, id WordPictureWatermark…)
        # is position:absolute in the header, centred in the margin frame and
        # z-indexed behind the text. Anchor it: an absolute anchor contributes
        # no flow height (height 0 downstream), so the body keeps its top
        # margin exactly as Word lays it out instead of being pushed under the
        # full-page picture.
        absolute = style.get("position", "").strip().lower() == "absolute"
        kwargs: dict[str, Any] = {"rel_id": rel_id, "anchored": absolute}
        if absolute:
            kwargs["anchor_float"] = IRAnchorFloat(
                behind=style.get("z-index", "0").strip().lstrip("-").isdecimal()
                and int(style.get("z-index", "0") or 0) < 0,
                offset_x_emu=0.0,
                offset_y_emu=0.0,
                rel_from_h="margin",
                rel_from_v="margin",
                decorative=None,
            )
            if (
                style.get("mso-position-horizontal", "").strip().lower() == "center"
            ):
                kwargs["anchor_align"] = "center"
            # Word centres a picture watermark inside the MARGIN frame
            # vertically too (mso-position-vertical:center relative:margin) -
            # for a full-page picture that lands at the page top (COM reports
            # Top = -999995 = wdShapeCenter), not at the header distance.
            if style.get("mso-position-vertical", "").strip().lower() == "center":
                kwargs["anchor_valign"] = "center"
        w = vml_length_to_emu(style.get("width"))
        if w is not None:
            kwargs["width_emu"] = w
        h = vml_length_to_emu(style.get("height"))
        if h is not None:
            kwargs["height_emu"] = h
        return IRInlineImage(**kwargs)
    # Word's horizontal rule (Insert > Horizontal Line, and the rule one gets
    # from typing "---" + Enter) is a VML picture of a zero-width v:shape
    # family element marked o:hr="t". The model has no inline VML shape flow, so
    # the element round-trips VERBATIM in a zero-width Run (CharStyle.pict_xml)
    # rather than dissolving into a full-width shape block. Not rendered.
    hr = None
    for tag in ("v:rect", "v:roundrect", "v:oval", "v:line", "v:shape"):
        hr = find_deep(pict, tag)
        if hr is not None:
            break
    if hr is not None and vml_bool(attr(hr, "o:hr")) is True:
        try:
            raw = stringify_verbatim(pict)
            ctx.warnings.add(
                "vml-horizontal-rule-unsupported",
                "A VML horizontal rule was preserved verbatim (it round-trips) "
                "but is not rendered and its size/color are not modeled.",
            )
            return IRInlinePict(xml=raw)
        except Exception:
            ctx.warnings.add(
                "pict-skipped",
                "A VML horizontal rule whose XML could not be captured was skipped.",
            )
            return None
    # Word's text watermark (Design > Watermark) is document-wide, not a body
    # shape: capture it on the ctx (hoisted out of the block stream) and emit NO
    # block for it, so it is re-emitted as a VML shape in the headers on export.
    wm = vml_watermark(pict)
    if wm is not None:
        if ctx.watermark is None:
            ctx.watermark = wm
        return None
    shape_inline = parse_vml_shape(pict, ctx)
    if shape_inline is not None:
        return shape_inline
    # Neither a picture nor a recognized drawn shape - the pict carries content
    # we don't model (WordArt, an unplaceable group, an OLE preview, …).
    ctx.warnings.add(
        "pict-skipped",
        "A legacy VML drawing that isn't a picture or a recognized shape was skipped.",
    )
    return None


def vml_style(node: XmlNode | None) -> dict[str, str]:
    """
    Parse a VML ``style="k:v;…"`` declaration list into a lookup
    (keys lower-cased).
    """
    raw = ""
    if node is not None:
        style = attr(node, "style")
        raw = "" if style is None else style
    out: dict[str, str] = {}
    for decl in raw.split(";"):
        i = decl.find(":")
        if i < 0:
            continue
        k = decl[:i].strip().lower()
        if k:
            out[k] = decl[i + 1 :].strip()
    return out


EMU_PER = {
    "pt": 12700.0,
    "px": 9525.0,
    "in": 914400.0,
    "cm": 360000.0,
    "mm": 36000.0,
    "pc": 152400.0,
}


def vml_length_to_emu(raw: str | None) -> float | None:
    """
    A VML length ("72pt", "1in", "96px", ".5cm", bare number) → EMU. Bare
    numbers default to points - the unit Word emits for w:pict style
    width/height.
    """
    if raw is None:
        return None
    m = _RE_VML_LEN.fullmatch(xml_trim(raw))
    if m is None:
        return None
    n = _parse_number(m.group(1))
    if n is None:
        return None
    unit = m.group(2)
    factor = EMU_PER["pt"] if unit is None else EMU_PER[unit]
    return float(_round_half_up(n * factor))


VML_NAMED_COLORS = {
    "black": "000000",
    "white": "ffffff",
    "red": "ff0000",
    "green": "008000",
    "lime": "00ff00",
    "blue": "0000ff",
    "yellow": "ffff00",
    "gray": "808080",
    "grey": "808080",
    "silver": "c0c0c0",
}

_RE_VML_WS_SPLIT = re.compile(_WS_RUN)


def vml_color(raw: str | None) -> str | None:
    """
    A VML colour attribute → ``"#rrggbb"``. Accepts "#RRGGBB", "#RGB", a named
    colour, and Word's "#rrggbb [theme-index]" form (leading token).
    """
    if raw is None:
        return None
    parts = _RE_VML_WS_SPLIT.split(xml_trim(raw))
    tok = parts[0] if parts else ""
    if not tok:
        return None
    named = VML_NAMED_COLORS.get(tok.lower())
    hex_str = tok[1:] if tok.startswith("#") else named
    if not hex_str:
        return None
    if len(hex_str) == 3:
        hex_str = "".join(c + c for c in hex_str)
    if re.fullmatch(r"[0-9a-fA-F]{6}", hex_str):
        return f"#{hex_str.lower()}"
    return None


def vml_bool(raw: str | None) -> bool | None:
    """
    VML accepts several spellings: t/true/1/yes/on ⇒ True; f/false/0/no/off ⇒
    False; anything else (incl. absent) ⇒ ``None`` (leave the caller's default).
    """
    if raw is None:
        return None
    v = xml_trim(raw).lower()
    if v in ("t", "true", "1", "yes", "on"):
        return True
    if v in ("f", "false", "0", "no", "off"):
        return False
    return None


def _vml_style_value(style: str, key: str) -> str | None:
    """A single ``k:v`` lookup in a raw VML ``style`` string (case-insensitive key)."""
    for decl in style.split(";"):
        i = decl.find(":")
        if i < 0:
            continue
        if decl[:i].strip().lower() == key:
            return decl[i + 1 :].strip()
    return None


def _vml_fraction(raw: str | None) -> float | None:
    """
    A VML fraction (``opacity``): a number, a percentage, or 65536ths with an
    ``f`` suffix; clamped to 0..1.
    """
    if raw is None:
        return None
    v = xml_trim(raw)
    try:
        if v.endswith("f"):
            n = float(v[:-1].strip()) / 65536.0
        elif v.endswith("%"):
            n = float(v[:-1].strip()) / 100.0
        else:
            n = float(v)
    except ValueError:
        return None
    if n != n:  # NaN
        return None
    return max(0.0, min(1.0, n))


def vml_watermark(pict: XmlNode) -> IRWatermark | None:
    """
    Word's text watermark (Design > Watermark): a VML shape in a header whose
    ``v:textpath`` draws its ``string`` as text (ECMA-376 Part 4). Only Word's
    own watermark shape counts - its ``id`` is ``PowerPlusWaterMarkObject*``, or
    the shape is placed absolutely and centred both ways. Other header WordArt
    (a logo, a title) is NOT a watermark and returns ``None``.
    """
    shape = find_deep(pict, "v:shape")
    if shape is None:
        return None
    tp = find_deep(shape, "v:textpath")
    if tp is None:
        return None
    if vml_bool(attr(tp, "on")) is False:
        return None
    style = attr(shape, "style") or ""
    sid = attr(shape, "id") or ""
    word = sid.startswith("PowerPlusWaterMarkObject")

    def centred(key: str) -> bool:
        v = _vml_style_value(style, key)
        return v is not None and v.lower() == "center"

    placed = (
        (_vml_style_value(style, "position") or "").lower() == "absolute"
        and centred("mso-position-horizontal")
        and centred("mso-position-vertical")
    )
    if not word and not placed:
        return None
    text_raw = attr(tp, "string") or ""
    text = text_raw[:200]
    if not text.strip():
        return None
    # The textpath's font-family, unquoted; blank falls back to the default.
    tstyle = attr(tp, "style") or ""
    font = (_vml_style_value(tstyle, "font-family") or "").strip("'\" \t\r\n")
    if not font:
        font = "Calibri"
    color = vml_color(attr(shape, "fillcolor")) or "#c0c0c0"
    fill = find_deep(shape, "v:fill")
    opacity = _vml_fraction(attr(fill, "opacity") if fill is not None else None)
    # Diagonal = the shape is turned (rotation present and non-zero).
    rot = _vml_style_value(style, "rotation") or ""
    if rot.endswith("fd"):
        try:
            deg = float(rot[:-2].strip()) / 65536.0
        except ValueError:
            deg = 0.0
    else:
        try:
            deg = float(rot) if rot else 0.0
        except ValueError:
            deg = 0.0
    return IRWatermark(
        text=text,
        font=font[:100],
        color_hex=color,
        diagonal=deg != 0.0,
        semitransparent=(opacity is not None and opacity < 1.0),
    )


VML_SPT_PRESET = {
    "1": "rect",
    "2": "roundRect",
    "3": "ellipse",
    "4": "diamond",
    "5": "triangle",
    "6": "triangle",
    "13": "rightArrow",
    "20": "line",
    "21": "roundRect",      # plaque -> nearest rounded box
    "23": "ellipse",        # donut -> nearest ellipse
    "32": "line",           # straight connector -> corner-to-corner line
    "66": "leftArrow",
    "67": "downArrow",
    "68": "upArrow",
    "74": "heart",
    "93": "rightArrow",     # striped -> nearest right arrow
    "94": "rightArrow",     # notched -> nearest right arrow
    "110": "diamond",       # flowchart decision -> nearest diamond
    "116": "roundRect",     # flowchart terminator -> nearest rounded box
    "120": "ellipse",       # flowchart connector -> nearest ellipse
    "176": "roundRect",     # flowchart alternate process -> nearest rounded box
    "187": "star5",         # four-point -> nearest five-point star
    "202": "rect",  # text box
}


def vml_element_preset(tag_name: str) -> str | None:
    """
    The DrawingML preset for a concrete VML element tag (rect/oval/line/…).
    """
    return {
        "v:rect": "rect",
        "v:roundrect": "roundRect",
        "v:oval": "ellipse",
        "v:line": "line",
    }.get(tag_name)


VML_SHAPE_TAGS = frozenset({"v:rect", "v:roundrect", "v:oval", "v:line", "v:shape"})


def count_vml_shapes(node: XmlNode) -> int:
    """
    Count the drawn VML shapes anywhere under a node. >1 means a group
    (v:group) or several shapes share one w:pict - we only import the first.
    """
    n = 0
    for c in children(node):
        if c.tagName in VML_SHAPE_TAGS:
            n += 1
        n += count_vml_shapes(c)
    return n


def vml_point(raw: str | None) -> tuple[float, float] | None:
    if raw is None:
        return None
    parts = raw.split(",")
    if len(parts) != 2:
        return None
    x = vml_length_to_emu(parts[0])
    y = vml_length_to_emu(parts[1])
    return None if (x is None or y is None) else (x, y)


def parse_vml_shape(pict: XmlNode, ctx: ParseCtx) -> IRInlineShape | None:
    """
    Parse the first recognized VML drawn shape / text box in a w:pict into the
    shared ``kind:"shape"`` IR (geometry + fill + stroke + size + text body).
    Legacy float positioning (w10:wrap / absolute style) is NOT modelled - the
    shape lands in the text flow, matching the read-only scope.
    """
    # Prefer a concrete primitive; fall back to a generic v:shape (text boxes,
    # typed shapes). A v:shapetype is only a template - never a drawn instance.
    node: XmlNode | None = None
    for tag in ("v:rect", "v:roundrect", "v:oval", "v:line", "v:shape"):
        node = find_deep(pict, tag)
        if node is not None:
            break
    if node is None:
        return None
    if vml_bool(attr(node, "o:hr")) is True:
        ctx.warnings.add(
            "vml-horizontal-rule-unsupported",
            "A VML horizontal rule cannot be rendered or preserved accurately.",
        )
    # A group (or several shapes in one w:pict) flattens to just the first -
    # the model has no VML group container.
    if count_vml_shapes(pict) > 1:
        ctx.warnings.add(
            "vml-group-flattened",
            "A VML shape group (or multiple VML shapes in one drawing) was"
            " found; only the first shape was imported.",
        )

    preset = vml_element_preset(node.tagName)
    if preset is None:
        # v:shape - resolve the MSO shape type from @o:spt, else the `_tNNN`
        # suffix of its @type shapetype reference (Word encodes the spt there).
        spt = attr(node, "o:spt")
        if spt is None:
            # The shapetype the shape is drawn from carries the spt too.
            st = find_deep(pict, "v:shapetype")
            spt = attr(st, "o:spt") if st is not None else None
        if spt is None:
            type_ref = attr(node, "type")
            m = None if type_ref is None else _RE_VML_SPT.search(type_ref)
            spt = m.group(1) if m else None
        # Nearest-shape fallback: reads every MSOSPT number as the
        # closest shape it can draw; anything unlisted (freeform, WordArt,
        # picture frame, out-of-range) stays a rectangle box.
        preset = VML_SPT_PRESET.get(spt, "rect") if spt is not None else "rect"

    kwargs: dict[str, Any] = {"preset": preset}
    style = vml_style(node)
    width_emu = vml_length_to_emu(style.get("width"))
    height_emu = vml_length_to_emu(style.get("height"))
    if node.tagName == "v:line":
        # A line's box comes from its from/to endpoints; keep a small floor on
        # the degenerate axis of a horizontal/vertical line so the box stays
        # selectable.
        frm = vml_point(attr(node, "from")) or (0.0, 0.0)
        to = vml_point(attr(node, "to")) or (0.0, 0.0)
        if width_emu is None:
            width_emu = max(abs(to[0] - frm[0]), EMU_PER["pt"])
        if height_emu is None:
            height_emu = max(abs(to[1] - frm[1]), EMU_PER["pt"])
    if width_emu is not None:
        kwargs["width_emu"] = width_emu
    if height_emu is not None:
        kwargs["height_emu"] = height_emu

    # Fill: filled off (f/false/0/no/off) ⇒ no fill; else fillcolor (default
    # fill left to the model - VML's default fill is white, which the model
    # draws too).
    fill_color = vml_color(attr(node, "fillcolor"))
    if vml_bool(attr(node, "filled")) is False:
        kwargs["fill"] = IRShapeFillNone()
    elif fill_color:
        kwargs["fill"] = IRShapeFillSolid(color=fill_color)

    # Stroke: stroked off ⇒ no outline; otherwise VML shapes are stroked by
    # default - synthesize the default black 0.75pt border when the markup
    # omits both colour and weight (a bare shape still shows an outline).
    stroke_color = vml_color(attr(node, "strokecolor"))
    stroke_weight_emu = vml_length_to_emu(attr(node, "strokeweight"))
    if vml_bool(attr(node, "stroked")) is False:
        kwargs["stroke"] = IRShapeStrokeNone()
    else:
        kwargs["stroke"] = IRShapeStrokeSolid(
            color="#000000" if stroke_color is None else stroke_color,
            width_pt=(
                0.75
                if stroke_weight_emu is None
                else stroke_weight_emu / EMU_PER["pt"]
            ),
        )

    # Text box body: v:textbox → w:txbxContent (a paragraph flow). Parse it as
    # a fresh block container - mirrors parseShapeWsp.
    txbx_content = find_deep(node, "w:txbxContent")
    if txbx_content is None:
        txbx_content = find_deep(pict, "w:txbxContent")
    if txbx_content is not None:
        text_blocks = fresh_block_container(txbx_content, ctx)
        if text_blocks:
            kwargs["text"] = text_blocks
    return IRInlineShape(**kwargs)


# ---------------------------------------------------------------------------
# Tables


def decode_cell_margin(node: XmlNode | None) -> IRCellMargin | None:
    """
    w:tcMar / w:tblCellMar → per-side twips. Returns ``None`` when no side is
    present so the cascade can fall through.
    """
    if node is None:
        return None
    kwargs: dict[str, float] = {}
    for key, tag in (
        ("top", "w:top"),
        ("right", "w:right"),
        ("bottom", "w:bottom"),
        ("left", "w:left"),
    ):
        v = num_attr(el(node, tag), "w:w")
        if v is not None:
            kwargs[key] = v
    return IRCellMargin(**kwargs) if kwargs else None


def change_xml(node: XmlNode | None) -> str | None:
    """
    A tracked-format revision subtree (``w:tblPrChange`` / ``w:trPrChange`` /
    ``w:tcPrChange``) kept VERBATIM, exactly like ``w:pPrChange`` in
    :func:`decode_para_props`: Word records only what it changed, so decoding
    the old properties would silently fill in defaults the author never set.
    """
    if node is None:
        return None
    return stringify_verbatim(node)


def _decode_grid_width(
    node: XmlNode | None,
) -> IRPreferredWidthAbs | IRPreferredWidthPct | None:
    """Decode a CT_TblWidth (w:w + w:type): dxa/abs twips or pct (fiftieths of
    a percent). Absent or non-positive values return None."""
    if node is None:
        return None
    val = num_attr(node, "w:w")
    if val is None or val <= 0:
        return None
    kind = attr(node, "w:type")
    if kind == "pct":
        return IRPreferredWidthPct(frac=val / 5000)
    return IRPreferredWidthAbs(twips=val)


def _decode_grid_gap(tr_pr: XmlNode | None) -> dict[str, Any]:
    """Decode w:gridBefore / w:gridAfter / w:wBefore / w:wAfter out of w:trPr.

    gridBefore/gridAfter are plain column counts (absent val = 0); the widths
    follow CT_TblWidth. Absent attributes yield None so the model can tell
    'said nothing' from 'said zero'.
    """
    kwargs: dict[str, Any] = {}
    if tr_pr is None:
        return kwargs
    gb = el(tr_pr, "w:gridBefore")
    if gb is not None:
        v = num_attr(gb, "w:val")
        if v is not None:
            kwargs["grid_before"] = int(v)
    ga = el(tr_pr, "w:gridAfter")
    if ga is not None:
        v = num_attr(ga, "w:val")
        if v is not None:
            kwargs["grid_after"] = int(v)
    wb = _decode_grid_width(el(tr_pr, "w:wBefore"))
    if wb is not None:
        kwargs["grid_before_width"] = wb
    wa = _decode_grid_width(el(tr_pr, "w:wAfter"))
    if wa is not None:
        kwargs["grid_after_width"] = wa
    return kwargs


def parse_row_props(
    tr_pr: XmlNode | None, tbl_pr_ex: XmlNode | None = None
) -> IRTableRowProps | None:
    """w:trPr → row properties. w:trHeight carries a height (twips) + an hRule; an explicit
    "auto" rule is a pure content hint we drop, keeping only enforceable atLeast/exact
    heights. A MISSING hRule means Word's default atLeast - measured via Word COM on
    sample_7c9baca03316: every trHeight without an hRule attribute reports wdRowHeightAtLeast
    (trHeight rows without the attribute are imported as atLeast; rows with no trHeight at all
    stay heightless).

    ``tbl_pr_ex`` is the row's ``w:tblPrEx`` bag - the TABLE properties this row overrides
    """
    kwargs: dict[str, Any] = {}
    if tr_pr is not None:
        tr_h = el(tr_pr, "w:trHeight")
        if tr_h is not None:
            h = num_attr(tr_h, "w:val")
            rule = attr(tr_h, "w:hRule")
            if rule is None:
                # OOXML hRule absent = Word's default atLeast (Word COM:
                # every hRule-less trHeight reports wdRowHeightAtLeast).
                rule = "atLeast"
            # Only "atLeast"/"exact" pin the height; explicit "auto" leaves it to content.
            if h is not None and h > 0 and rule in ("atLeast", "exact"):
                kwargs["height_twips"] = h
                kwargs["height_rule"] = rule
        if on_off(el(tr_pr, "w:cantSplit")):
            kwargs["cant_split"] = True
        if on_off(el(tr_pr, "w:tblHeader")):
            kwargs["tbl_header"] = True
        row_change = change_xml(el(tr_pr, "w:trPrChange"))
        if row_change is not None:
            kwargs["row_change_xml"] = row_change
    if tbl_pr_ex is not None:
        prex_xml = change_xml(tbl_pr_ex)
        if prex_xml is not None:
            kwargs["tbl_prex_xml"] = prex_xml
        prex_borders = decode_borders(el(tbl_pr_ex, "w:tblBorders"))
        if prex_borders is not None:
            kwargs["row_borders"] = prex_borders
    return IRTableRowProps(**kwargs) if kwargs else None


def _h_merge_kind(value: str | None) -> str | None:
    if value is None:
        return None
    return "restart" if value.strip().lower() == "restart" else "continue"


def _apply_h_merge(
    cells: tuple[IRTableCell, ...], ctx: ParseCtx
) -> tuple[IRTableCell, ...]:
    """
    Collapse legacy ``w:hMerge`` groups into a single grid_span each.

    hMerge is a legacy spelling for the same horizontal merge Word encodes
    in ``w:gridSpan``; LibreOffice and old Word files still produce it. The
    restart cell's blocks survive; continuation cells are swallowed (their
    content is discarded, exactly what Word does). A continuation cell with
    no preceding restart is kept as-is - there is nothing to merge into.
    """
    out: list[IRTableCell] = []
    i = 0
    n = len(cells)
    while i < n:
        cell = cells[i]
        if _h_merge_kind(cell.h_merge) == "restart":
            span = max(1, cell.grid_span)
            j = i + 1
            while j < n and _h_merge_kind(cells[j].h_merge) == "continue":
                extra = max(1, cells[j].grid_span)
                if cells[j].blocks:
                    ctx.warnings.add(
                        "hmerge-dropped-content",
                        "A horizontal-merge continuation cell carried content; "
                        "Word ignores it, so it was dropped.",
                    )
                span += extra
                j += 1
            if span != cell.grid_span:
                cell = replace(cell, grid_span=span)
            out.append(cell)
            i = j
        else:
            out.append(cell)
            i += 1
    return tuple(out)


def _custom_xml_table_children(node: XmlNode, tag: str, ctx: ParseCtx) -> tuple[XmlNode, ...]:
    """Find direct table rows or cells through custom XML wrappers."""
    result: list[XmlNode] = []
    for child in children(node):
        if child.tagName == tag:
            result.append(child)
        elif child.tagName == "w:customXml":
            ctx.warnings.add(
                "custom-xml-unwrapped",
                "Custom XML content was imported without its wrapper or binding metadata.",
            )
            result.extend(_custom_xml_table_children(child, tag, ctx))
    return tuple(result)


def parse_table(tbl: XmlNode, ctx: ParseCtx) -> IRTable:
    rows: list[IRTableRow] = []
    for tr in _custom_xml_table_children(tbl, "w:tr", ctx):
        cells = _apply_h_merge(
            tuple(parse_cell(tc, ctx) for tc in _custom_xml_table_children(tr, "w:tc", ctx)),
            ctx,
        )
        row_tr_pr = el(tr, "w:trPr")
        row_kwargs = _decode_grid_gap(row_tr_pr)
        row_kwargs["props"] = parse_row_props(row_tr_pr, el(tr, "w:tblPrEx"))
        rows.append(IRTableRow(cells=cells, **row_kwargs))

    kwargs: dict[str, Any] = {}
    tbl_grid = el(tbl, "w:tblGrid")
    if tbl_grid is not None:
        widths = [
            w for w in (num_attr(col, "w:w") for col in els(tbl_grid, "w:gridCol"))
            if w is not None and w > 0
        ]
        if widths:
            kwargs["col_widths_twips"] = tuple(widths)
    tbl_pr = el(tbl, "w:tblPr")
    if tbl_pr is not None:
        style_id = val(tbl_pr, "w:tblStyle")
        if style_id:
            kwargs["style_id"] = style_id
        look = el(tbl_pr, "w:tblLook")
        if look is not None:

            def on(name: str) -> bool:
                v = attr(look, name)
                return v == "1" or v == "true"

            explicit = any(
                attr(look, name) is not None
                for name in (
                    "w:firstRow",
                    "w:lastRow",
                    "w:firstColumn",
                    "w:lastColumn",
                    "w:noHBand",
                    "w:noVBand",
                )
            )
            # Legacy bitmask: producers that only write the hex w:val carry the
            # same six flags in bits 0x0020..0x0400 (ECMA-376 ST_HexShortBitMask).
            hex_val: int | None = None
            if not explicit and attr(look, "w:val") is not None:
                try:
                    hex_val = int(attr(look, "w:val") or "", 16)  # type: ignore[arg-type]
                except ValueError:
                    hex_val = None

            def bit(mask: int, name: str) -> bool:
                if hex_val is not None:
                    return bool(hex_val & mask)
                return on(name)

            kwargs["look"] = IRTableLook(
                first_row=bit(0x0020, "w:firstRow"),
                last_row=bit(0x0040, "w:lastRow"),
                first_col=bit(0x0080, "w:firstColumn"),
                last_col=bit(0x0100, "w:lastColumn"),
                band_rows=not bit(0x0200, "w:noHBand"),
                band_cols=not bit(0x0400, "w:noVBand"),
            )
        if el(tbl_pr, "w:tblBorders") is not None:
            kwargs["borders_specified"] = True
        borders = decode_borders(el(tbl_pr, "w:tblBorders"))
        if borders is not None:
            kwargs["borders"] = borders
        # Tri-state: keep an explicit clear (None) so a table-
        # level "No Color" can override the table style's fill.
        shd = decode_shd_fill(el(tbl_pr, "w:shd"))
        if shd is not MISSING:
            kwargs["shd"] = shd
        cell_mar = decode_cell_margin(el(tbl_pr, "w:tblCellMar"))
        if cell_mar is not None:
            kwargs["cell_margin_twips"] = cell_mar
        # Column-sizing strategy (w:tblLayout + w:tblW). A table is autofit
        # ONLY when it explicitly declares so.
        layout_el = el(tbl_pr, "w:tblLayout")
        layout_type = attr(layout_el, "w:type") if layout_el is not None else None
        tbl_w = el(tbl_pr, "w:tblW")
        tbl_w_type = attr(tbl_w, "w:type") if tbl_w is not None else None
        tbl_w_val = num_attr(tbl_w, "w:w") if tbl_w is not None else None
        is_pct = tbl_w_type == "pct" and (tbl_w_val or 0) > 0
        width_mode: str | None = None
        auto_grid_total: float | None = None
        if layout_type == "autofit":
            width_mode = "autofitWindow" if is_pct else "autofitContents"
        elif layout_type != "fixed" and is_pct:
            width_mode = "autofitWindow"
        elif (
            tbl_w_type == "auto"
            and tbl_w_val in (None, 0)
            and layout_type != "fixed"
            and kwargs.get("col_widths_twips")
        ):
            # Word autofits a table that explicitly declares w:tblW type=auto
            # with no fixed w:tblLayout: the grid total is the starting target,
            # but an unbreakable cell may widen its column and page pressure may
            # shrink the others.  Treating it as fixed instead pinned every
            # column at the grid width (the MIME table stayed 144/144/144 while
            # Word measured 219.5/109.15/114.15).  A FIXED-layout auto table is
            # our own writer's "no preferred width" signal (write_docx always
            # emits w:tblLayout type=fixed) and keeps the unset-full-width
            # behaviour so round-trips do not drift a plain table into a
            # preferred width.
            grid_total = float(sum(kwargs["col_widths_twips"]))
            if grid_total > 0:
                width_mode = "autofitContents"
                auto_grid_total = grid_total
        if width_mode is not None:
            kwargs["width_mode"] = width_mode
        if auto_grid_total is not None:
            kwargs["preferred_width_twips"] = auto_grid_total
        # A fixed-layout table can still carry an explicit preferred TOTAL
        # width (w:tblW) - absolute (dxa) widths round-trip too.
        if width_mode is None:
            if tbl_w_type == "dxa" and tbl_w_val is not None and tbl_w_val > 0:
                kwargs["preferred_width_twips"] = tbl_w_val
            elif is_pct and layout_type == "fixed":
                kwargs["preferred_width_pct"] = (tbl_w_val or 0) / 50
        # Table-level alignment (w:jc on tblPr - distinct from a paragraph's).
        tbl_jc = el(tbl_pr, "w:jc")
        tbl_jc_val = attr(tbl_jc, "w:val") if tbl_jc is not None else None
        if tbl_jc_val == "center":
            kwargs["align"] = "center"
        elif tbl_jc_val in ("right", "end"):
            kwargs["align"] = "right"
        # w:tblInd - only dxa (twips) is meaningful for placement.
        tbl_ind = el(tbl_pr, "w:tblInd")
        if tbl_ind is not None:
            ind_type = attr(tbl_ind, "w:type")
            ind_val = num_attr(tbl_ind, "w:w")
            if ind_val is not None and ind_val != 0 and ind_type in ("dxa", None):
                kwargs["indent_twips"] = ind_val
        # w:bidiVisual - RTL visual column order (a CT_OnOff toggle).
        if on_off(el(tbl_pr, "w:bidiVisual")):
            kwargs["bidi_visual"] = True
        # w:tblpPr - its presence makes the table FLOAT. Layout does not anchor
        # floating tables yet; the element is captured only so it round-trips
        # instead of silently flattening the table into the flow. The decode is
        # lenient BY DESIGN: attributes outside the ST_* tokens (or unparsable
        # numbers) are dropped with one warning each, the rest is kept; element
        # presence itself is never lost.
        tbl_p_pr = el(tbl_pr, "w:tblpPr")
        if tbl_p_pr is not None:
            float_kwargs: dict[str, Any] = {}
            anchor_tokens = {
                "w:horzAnchor": ("horz_anchor", {"margin", "page", "text", "column"}),
                "w:vertAnchor": ("vert_anchor", {"text", "margin", "page"}),
            }
            for tag, (name, allowed) in anchor_tokens.items():
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    if raw in allowed:
                        float_kwargs[name] = raw
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            (
                                f"{tag}={raw!r} is not a valid token; "
                                "that float attribute was dropped."
                            ),
                        )
            offset_tokens = {
                "w:tblpX": "left_offset_twips",
                "w:tblpY": "top_offset_twips",
            }
            for tag, name in offset_tokens.items():
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    value = num_attr(tbl_p_pr, tag)
                    if value is not None:
                        float_kwargs[name] = value
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            f"{tag}={raw!r} is not a number; that float offset was dropped.",
                        )
            spec_tokens = {
                "w:tblpXSpec": ("left_align", {"left", "center", "right", "inside", "outside"}),
                "w:tblpYSpec": ("top_align", {"top", "center", "bottom", "inside", "outside"}),
            }
            for tag, (name, allowed) in spec_tokens.items():
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    if raw in allowed:
                        float_kwargs[name] = raw
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            f"{tag}={raw!r} is not a valid token; that float spec was dropped.",
                        )
            for tag, name in (
                ("w:leftFromText", "left_from_text_twips"),
                ("w:rightFromText", "right_from_text_twips"),
                ("w:topFromText", "top_from_text_twips"),
                ("w:bottomFromText", "bottom_from_text_twips"),
            ):
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    value = num_attr(tbl_p_pr, tag)
                    if value is not None:
                        float_kwargs[name] = value
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            f"{tag}={raw!r} is not a number; that float distance was dropped.",
                        )
            # Keep the element even when every attribute was rejected - Word
            # honors w:tblpPr presence (float with defaults), and dropping it
            # would silently change the table's layout semantics.
            kwargs["float_props"] = IRTableFloat(**float_kwargs)
        # w:tblOverlap - "overlap" is Word's default, so only "never" carries
        # information; an explicit "overlap" still round-trips.
        overlap_val = val(tbl_pr, "w:tblOverlap")
        if overlap_val in ("never", "overlap"):
            kwargs["overlap"] = overlap_val
        # w:tblCaption / w:tblDescription - accessibility title + alt text.
        caption = val(tbl_pr, "w:tblCaption")
        if caption:
            kwargs["caption"] = caption
        description = val(tbl_pr, "w:tblDescription")
        if description:
            kwargs["description"] = description
        tbl_change = change_xml(el(tbl_pr, "w:tblPrChange"))
        if tbl_change is not None:
            kwargs["tbl_change_xml"] = tbl_change
    return IRTable(rows=tuple(rows), **kwargs)


def parse_cell(tc: XmlNode, ctx: ParseCtx) -> IRTableCell:
    """
    Cell content is a full block story (paragraphs, images, nested tables) -
    same walk as the body.
    """
    tc_pr = el(tc, "w:tcPr")
    grid_span_n = num_attr(el(tc_pr, "w:gridSpan"), "w:val") if tc_pr is not None else None
    grid_span = 1 if grid_span_n is None else int(grid_span_n)
    h_merge_el = el(tc_pr, "w:hMerge") if tc_pr is not None else None
    h_merge = attr(h_merge_el, "w:val") if h_merge_el is not None else None
    h_merge = "continue" if h_merge_el is not None and h_merge is None else h_merge
    v_merge = el(tc_pr, "w:vMerge") if tc_pr is not None else None
    v_merge_val = attr(v_merge, "w:val") if v_merge is not None else None
    v_merge_continue = v_merge is not None and (
        "continue" if v_merge_val is None else v_merge_val
    ) == "continue"

    blocks: list[IRBlock] = []
    # Cell content is a fresh block container: any block-level control wrapping
    # the TABLE is carried on the table block itself, so cell blocks must NOT
    # re-inherit it. Block controls opened INSIDE the cell still nest normally
    # on this reset stack.
    saved_stack = ctx.block_sdt_stack
    ctx.block_sdt_stack = []
    walk_blocks(children(tc), blocks, ctx)
    ctx.block_sdt_stack = saved_stack

    kwargs: dict[str, Any] = {}
    if tc_pr is not None:
        if el(tc_pr, "w:tcBorders") is not None:
            kwargs["borders_specified"] = True
        borders = decode_borders(el(tc_pr, "w:tcBorders"))
        if borders is not None:
            kwargs["borders"] = borders
        # Tri-state: keep an explicit clear (None) so a cell
        # "No Color" overrides the table / table-style fill.
        shd = decode_shd_fill(el(tc_pr, "w:shd"))
        if shd is not MISSING:
            kwargs["shd"] = shd
        cell_mar = decode_cell_margin(el(tc_pr, "w:tcMar"))
        if cell_mar is not None:
            kwargs["margin_twips"] = cell_mar
        # w:tcW preferred cell width - abs (dxa twips) or pct (fiftieths of a
        # percent).
        tc_w = el(tc_pr, "w:tcW")
        tc_w_val = num_attr(tc_w, "w:w") if tc_w is not None else None
        if tc_w is not None and tc_w_val is not None and tc_w_val > 0:
            tc_w_type = attr(tc_w, "w:type")
            if tc_w_type == "pct":
                kwargs["preferred_width"] = IRPreferredWidthPct(frac=tc_w_val / 5000)
            elif tc_w_type in ("dxa", None):
                kwargs["preferred_width"] = IRPreferredWidthAbs(twips=tc_w_val)
        # w:vAlign - "top" is the default, so only center/bottom are carried.
        v_align_el = el(tc_pr, "w:vAlign")
        v_align = attr(v_align_el, "w:val") if v_align_el is not None else None
        if v_align in ("center", "bottom"):
            kwargs["v_align"] = v_align
        # w:textDirection - "lrTb" is the default when the element is ABSENT,
        # but an EXPLICIT lrTb is a statement: the file opted out of a
        # right-to-left layout, so it is kept and re-emitted instead of being
        # normalised away. Layout is unaffected -
        # _cell_rotation() only turns the five vertical spellings.
        text_dir = val(tc_pr, "w:textDirection")
        if text_dir in ("lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"):
            # assigns ``cell.textDirection`` after the literal.
            kwargs["text_direction"] = text_dir
        # w:noWrap / w:tcFitText / w:hideMark - CT_OnOff cell toggles.
        if on_off(el(tc_pr, "w:noWrap")):
            kwargs["no_wrap"] = True
        if on_off(el(tc_pr, "w:tcFitText")):
            kwargs["fit_text"] = True
        if on_off(el(tc_pr, "w:hideMark")):
            kwargs["hide_mark"] = True
        # w:cellIns / w:cellDel / w:cellMerge - tracked cell insertion/deletion
        # marks, kept verbatim as one blob in TCPR order. The writer ranks the
        # blob by its first tag (cellIns), which seats it between w:hideMark and
        # w:tcPrChange exactly where TCPR_ORDER wants it.
        mark_xml = "".join(
            stringify_verbatim(m)
            for m in (el(tc_pr, tag) for tag in ("w:cellIns", "w:cellDel", "w:cellMerge"))
            if m is not None
        )
        if mark_xml:
            kwargs["cell_mark_xml"] = mark_xml
        # w:cnfStyle -- conditional-formatting style id, verbatim.
        cnf_el = el(tc_pr, "w:cnfStyle")
        if cnf_el is not None:
            cnf = attr(cnf_el, "w:val")
            if cnf:
                kwargs["cnf_style"] = cnf
        cell_change = change_xml(el(tc_pr, "w:tcPrChange"))
        if cell_change is not None:
            kwargs["cell_change_xml"] = cell_change
    return IRTableCell(
        blocks=tuple(blocks),
        grid_span=grid_span,
        v_merge_continue=v_merge_continue,
        h_merge=h_merge,
        **kwargs
    )


# ---------------------------------------------------------------------------
# Content controls (w:sdt)


def parse_sdt_pr(pr: XmlNode | None) -> IRSdtProps | None:
    """
    w:sdtPr → IRSdtProps. Returns ``None`` when there are no properties at all
    (some producers emit bare w:sdt wrappers - those just unwrap).
    """
    if pr is None:
        return None
    kwargs: dict[str, Any] = {"type": "richText"}
    alias = el(pr, "w:alias")
    alias_val = attr(alias, "w:val") if alias is not None else None
    if alias_val:
        kwargs["alias"] = alias_val
    tag = el(pr, "w:tag")
    tag_val = attr(tag, "w:val") if tag is not None else None
    if tag_val:
        kwargs["tag"] = tag_val
    if el(pr, "w:text") is not None:
        kwargs["type"] = "plainText"
    lst = el(pr, "w:dropDownList")
    if lst is None:
        lst = el(pr, "w:comboBox")
    if lst is not None:
        kwargs["type"] = "dropDown" if lst.tagName == "w:dropDownList" else "comboBox"
        items: list[IRSdtListItem] = []
        for li in els(lst, "w:listItem"):
            display = attr(li, "w:displayText")
            if display is None:
                display = attr(li, "w:value")
            if display is None:
                display = ""
            value = attr(li, "w:value")
            if value is None:
                value = attr(li, "w:displayText")
            if value is None:
                value = ""
            items.append(IRSdtListItem(display=display, value=value))
        kwargs["list_items"] = tuple(items)
    date = el(pr, "w:date")
    if date is not None:
        kwargs["type"] = "date"
        fmt = el(date, "w:dateFormat")
        fmt_val = attr(fmt, "w:val") if fmt is not None else None
        if fmt_val:
            kwargs["date_format"] = fmt_val
    checkbox = el(pr, "w14:checkbox")
    if checkbox is not None:
        kwargs["type"] = "checkbox"
        checked = el(checkbox, "w14:checked")
        v = attr(checked, "w14:val") if checked is not None else None
        kwargs["checked"] = v == "1" or v == "true"

        def state_sym(name: str) -> IRSdtStateSymbol | None:
            s = el(checkbox, name)
            font = attr(s, "w14:font") if s is not None else None
            sym_val = attr(s, "w14:val") if s is not None else None
            return IRSdtStateSymbol(font=font, val=sym_val.upper()) if font and sym_val else None

        checked_sym = state_sym("w14:checkedState")
        if checked_sym is not None:
            kwargs["checked_symbol"] = checked_sym
        unchecked_sym = state_sym("w14:uncheckedState")
        if unchecked_sym is not None:
            kwargs["unchecked_symbol"] = unchecked_sym
    if el(pr, "w:showingPlcHdr") is not None:
        kwargs["placeholder"] = True
    lock = el(pr, "w:lock")
    lock_val = attr(lock, "w:val") if lock is not None else None
    if lock_val in ("contentLocked", "sdtContentLocked"):
        kwargs["lock_content"] = True
    if lock_val in ("sdtLocked", "sdtContentLocked"):
        kwargs["lock_control"] = True
    return IRSdtProps(**kwargs)


# ---------------------------------------------------------------------------
# Section properties


def parse_section(sect_pr: XmlNode, warnings: WarningSink) -> IRSection:
    kwargs: dict[str, Any] = {}
    pg_sz = el(sect_pr, "w:pgSz")
    w = num_attr(pg_sz, "w:w")
    if w is not None:
        kwargs["page_width_twips"] = w
    h = num_attr(pg_sz, "w:h")
    if h is not None:
        kwargs["page_height_twips"] = h
    pg_mar = el(sect_pr, "w:pgMar")
    if pg_mar is not None:
        top = num_attr(pg_mar, "w:top")
        right = num_attr(pg_mar, "w:right")
        bottom = num_attr(pg_mar, "w:bottom")
        left = num_attr(pg_mar, "w:left")
        if None not in (top, right, bottom, left):
            kwargs["margin_twips"] = TwipsBox(
                top=top, right=right, bottom=bottom, left=left  # type: ignore[arg-type]
            )
        header_dist = num_attr(pg_mar, "w:header")
        if header_dist is not None:
            kwargs["header_dist_twips"] = header_dist
        footer_dist = num_attr(pg_mar, "w:footer")
        if footer_dist is not None:
            kwargs["footer_dist_twips"] = footer_dist
        # w:gutter - the binding margin Word adds to the inside page edge.
        gutter = num_attr(pg_mar, "w:gutter")
        if gutter is not None and gutter != 0:
            kwargs["gutter_twips"] = gutter
    header_refs = band_refs(els(sect_pr, "w:headerReference"))
    if header_refs is not None:
        kwargs["header_refs"] = header_refs
    footer_refs = band_refs(els(sect_pr, "w:footerReference"))
    if footer_refs is not None:
        kwargs["footer_refs"] = footer_refs
    if el(sect_pr, "w:titlePg") is not None:
        kwargs["title_pg"] = True
    # w:formProt - forms mode for this section. on_off() is already tri-state,
    # so an absent element leaves the field at its None default (not False).
    form_prot = on_off(el(sect_pr, "w:formProt"))
    if form_prot is not None:
        kwargs["form_prot"] = form_prot
    # w:textDirection - which way the section's text runs. An explicit "lrTb"
    # is kept: the file stated the horizontal
    # direction outright instead of leaving it out.
    text_dir = val(sect_pr, "w:textDirection")
    if text_dir is not None:
        kwargs["text_direction"] = text_dir
    # w:vAlign - the section's vertical alignment. "top" is the default and
    # writes as nothing, so only the three real values are carried (the same
    # rule as a cell's v_align); "both" is Word's "Justified".
    v_align = val(sect_pr, "w:vAlign")
    if v_align in ("center", "both", "bottom"):
        kwargs["valign"] = v_align

    cols = el(sect_pr, "w:cols")
    if cols is not None:
        col_els = els(cols, "w:col")
        # count: explicit @w:num, else inferred from the w:col children.
        count_n = num_attr(cols, "w:num")
        if count_n is not None:
            count = count_n
        else:
            count = float(len(col_els)) if len(col_els) > 1 else 1.0
        if count > 1:
            col_kwargs: dict[str, Any] = {"count": int(count)}
            space = num_attr(cols, "w:space")
            if space is not None:
                col_kwargs["space_twips"] = space
            if attr(cols, "w:sep") in ("1", "true"):
                col_kwargs["sep"] = True
            # Unequal columns: w:equalWidth="0" + a w:col per column.
            if len(col_els) == count:
                entries = [
                    IRColumnEntry(
                        w_twips=num_attr(c, "w:w") or 0.0,
                        space_twips=num_attr(c, "w:space") or 0.0,
                    )
                    for c in col_els
                ]
                if any(e.w_twips > 0 for e in entries):
                    col_kwargs["cols"] = tuple(entries)
            kwargs["columns"] = IRColumns(**col_kwargs)

    pg_borders = el(sect_pr, "w:pgBorders")
    if pg_borders is not None:
        offset_from = attr(pg_borders, "w:offsetFrom")
        border_kwargs: dict[str, Any] = {
            "offset_from": "text" if offset_from == "text" else "page"
        }
        for name in ("top", "right", "bottom", "left"):
            e = el(pg_borders, f"w:{name}")
            if e is None:
                continue
            edge_kwargs: dict[str, Any] = {
                "style": attr(e, "w:val") if attr(e, "w:val") is not None else "single"
            }
            sz = num_attr(e, "w:sz")
            if sz is not None:
                edge_kwargs["sz"] = sz
            space = num_attr(e, "w:space")
            if space is not None:
                edge_kwargs["space"] = space
            color = attr(e, "w:color")
            if color is not None:
                edge_kwargs["color"] = color
            border_kwargs[name] = IRPageBorderEdge(**edge_kwargs)
        if any(border_kwargs.get(n) for n in ("top", "right", "bottom", "left")):
            kwargs["page_borders"] = IRPageBorders(**border_kwargs)

    pg_num = el(sect_pr, "w:pgNumType")
    if pg_num is not None:
        pg_num_start = num_attr(pg_num, "w:start")
        if pg_num_start is not None:
            kwargs["page_number_start"] = int(pg_num_start)
        # w:fmt - the numbering style, kept verbatim so it round-trips (decimal,
        # upperRoman, lowerLetter, ...). It is an ATTRIBUTE of w:pgNumType (val()
        # would look for a <w:fmt> child element, which the tag never has), and
        # dropping it loses the file's own choice.
        pg_num_fmt = attr(pg_num, "w:fmt")
        if pg_num_fmt is not None:
            kwargs["page_number_format"] = pg_num_fmt
        # A bare <w:pgNumType/> states nothing yet still belongs to the file, so it
        # is written back instead of being normalised away.
        kwargs["page_number_set"] = True
    ln_num = decode_line_numbering(el(sect_pr, "w:lnNumType"))
    if ln_num is not None:
        kwargs["line_numbering"] = ln_num
    body_type = val(sect_pr, "w:type")
    if body_type in ("evenPage", "oddPage", "continuous", "nextColumn"):
        kwargs["break_type"] = body_type
    sect_change = change_xml(el(sect_pr, "w:sectPrChange"))
    if sect_change is not None:
        kwargs["sect_change_xml"] = sect_change
    # w:footnotePr / w:endnotePr - verbatim note config; re-emitted as-is.
    for tag, key in (("w:footnotePr", "footnote_pr_xml"), ("w:endnotePr", "endnote_pr_xml")):
        note_pr = el(sect_pr, tag)
        if note_pr is not None:
            try:
                kwargs[key] = stringify_verbatim(note_pr)
            except Exception:
                pass  # verbatim capture is cosmetic - never block import
    # w:docGrid - the section document grid (typed). A present but
    # undecodable element (unknown ST_DocGrid w:type, unparsable number)
    # falls back to the verbatim capture below.
    grid_el = el(sect_pr, "w:docGrid")
    doc_grid = decode_doc_grid(grid_el)
    if doc_grid is not None:
        kwargs["doc_grid"] = doc_grid
    # w:sectPr children with no model home — keep the subtree, never drop it.
    # (w:chapStyle/w:chapSep are attributes of w:pgNumType, not sectPr children.)
    captured: list[str] = []
    for tag in (
        "w:bidi", "w:rtlGutter", "w:noEndnote",
        "w:paperSrc", "w:printerSettings",
    ):
        child = el(sect_pr, tag)
        if child is not None:
            try:
                captured.append(stringify_verbatim(child))
            except Exception:
                pass  # verbatim capture is cosmetic - never block import
    if grid_el is not None and doc_grid is None:
        try:
            captured.append(stringify_verbatim(grid_el))
        except Exception:
            pass  # verbatim capture is cosmetic - never block import
    if captured:
        kwargs["extra_xml"] = tuple(captured)
    return IRSection(**kwargs)


def band_refs(refs: tuple[XmlNode, ...]) -> BandRefs | None:
    """
    Collect w:headerReference / w:footerReference by w:type
    (default/first/even).
    """
    if not refs:
        return None
    out: dict[str, str] = {}
    for ref in refs:
        ref_id = attr(ref, "r:id")
        if not ref_id:
            continue
        kind = attr(ref, "w:type")
        kind = "default" if kind is None else kind
        if kind == "first":
            out["first"] = ref_id
        elif kind == "even":
            out["even"] = ref_id
        else:
            out["default"] = ref_id
    return BandRefs(**out) if out else None


# ---------------------------------------------------------------------------
# Footnotes (footnotes.xml) / endnotes (endnotes.xml)


def parse_footnotes_xml(
    xml_text: str,
    part_name: str,
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps] | None = None,
    extras_out: list[str] | None = None,
) -> dict[str, list[IRBlock]]:
    """Parse ``footnotes.xml`` into block stories keyed by footnote id.

    The standard separator and continuation pseudo-notes (negative ids or a
    type attribute) are skipped. Each note's leading ``w:footnoteRef``
    placeholder is dropped because the engine paints the number.

    ``extras_out``, when given, collects the raw XML of the skipped
    pseudo-notes verbatim (keeping node local-name, ``w:type`` and ``w:id``).
    Capture is cosmetic: if any entry fails to serialize, the whole list is
    abandoned so the export falls back to the synthesized minimal separator
    entries - exactly the behavior this had before capture existed.
    """
    registry: dict[str, IRSdtProps] = {} if sdts is None else sdts
    out: dict[str, list[IRBlock]] = {}
    root = root_el(parse_xml(xml_text, part_name), "w:footnotes")
    if root is None:
        return out
    ctx = _new_ctx(
        warnings,
        field_tokens=False,
        sdts=registry,
        track_fields=False,
        next_sdt=len(registry),
    )
    capture: list[str] | None = [] if extras_out is not None else None
    for note in els(root, "w:footnote"):
        fn_id = attr(note, "w:id")
        if fn_id is None:
            continue
        if attr(note, "w:type"):
            # Pseudo-notes ("separator" | "continuationSeparator" | ...), not
            # real footnotes. Keep them verbatim for the round trip; on any
            # serializer failure abandon the capture entirely (see docstring).
            if capture is not None:
                try:
                    capture.append(stringify_verbatim(note))
                except Exception:
                    capture = None  # verbatim capture is cosmetic - never block import
            continue
        blocks: list[IRBlock] = []
        walk_blocks(children(note), blocks, ctx)
        out[fn_id] = blocks
    if extras_out is not None and capture:
        extras_out.extend(capture)
    return out


def parse_endnotes_xml(
    xml_text: str,
    part_name: str,
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps] | None = None,
    extras_out: list[str] | None = None,
) -> dict[str, list[IRBlock]]:
    """Parse ``endnotes.xml`` into block stories keyed by endnote id.

    This mirrors :func:`parse_footnotes_xml`. Endnotes lay out at the end of
    the document rather than at each page bottom; the IR is identical.
    ``extras_out`` behaves exactly as it does in :func:`parse_footnotes_xml`.
    """
    registry: dict[str, IRSdtProps] = {} if sdts is None else sdts
    out: dict[str, list[IRBlock]] = {}
    root = root_el(parse_xml(xml_text, part_name), "w:endnotes")
    if root is None:
        return out
    ctx = _new_ctx(
        warnings,
        field_tokens=False,
        sdts=registry,
        track_fields=False,
        next_sdt=len(registry),
    )
    capture: list[str] | None = [] if extras_out is not None else None
    for note in els(root, "w:endnote"):
        en_id = attr(note, "w:id")
        if en_id is None:
            continue
        if attr(note, "w:type"):
            # Pseudo-notes, not real endnotes. Keep them verbatim for the round
            # trip; on any serializer failure abandon the capture entirely.
            if capture is not None:
                try:
                    capture.append(stringify_verbatim(note))
                except Exception:
                    capture = None  # verbatim capture is cosmetic - never block import
            continue
        blocks: list[IRBlock] = []
        walk_blocks(children(note), blocks, ctx)
        out[en_id] = blocks
    if extras_out is not None and capture:
        extras_out.extend(capture)
    return out
