# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Document and header/footer entry points for the DOCX parser."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from unified_libs.ooxml.chart_writer import ChartPayload
from unified_libs.ooxml.diagrams import DiagramPayload

from solidwriting.formats.docx._parser.blocks import walk_blocks
from solidwriting.formats.docx._parser.section import parse_section
from solidwriting.formats.docx._parser.state import _new_ctx
from solidwriting.formats.docx.svg_namespaces import namespaces, normalize_svg_nodes
from solidwriting.formats.docx.theme import EMPTY_THEME, Theme
from solidwriting.formats.docx.types import (
    ImportError,
    IRBlock,
    IRDocument,
    IRSdtProps,
    IRWatermark,
    WarningSink,
)
from solidwriting.formats.docx.xml import (
    BodyStreamInfo,
    XmlNode,
    attr,
    children,
    element_snippet,
    has_element,
    iter_body_children,
    iter_body_children_stream,
    opening_attributes,
    parse_xml,
    root_el,
)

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
    part_resolver: Callable[[str], str | None] | None = None,
    diagram_resolver: Callable[[str], str | None] | None = None,
    chart_package_resolver: Callable[[str], ChartPayload | None] | None = None,
    diagram_package_resolver: (
        Callable[[str, str | None, str | None, str | None], DiagramPayload | None] | None
    ) = None,
) -> IRDocument:
    """Walk body children into an :class:`IRDocument`.

    ``source`` is filled before the first child (whole-part parse) or by the
    streaming splitter as soon as ``w:body`` is found. It carries the opening
    tags used for SVG namespace bindings and the ``w:background`` snippet.
    """
    sdts: dict[str, IRSdtProps] = {}
    ctx = _new_ctx(
        warnings,
        field_tokens=False,
        sdts=sdts,
        track_fields=True,
        theme=theme,
        part_resolver=part_resolver,
        diagram_resolver=diagram_resolver,
        chart_package_resolver=chart_package_resolver,
        diagram_package_resolver=diagram_package_resolver,
    )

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
    xml_text: str,
    part_name: str,
    warnings: WarningSink,
    *,
    theme: Theme = EMPTY_THEME,
    part_resolver: Callable[[str], str | None] | None = None,
    diagram_resolver: Callable[[str], str | None] | None = None,
    chart_package_resolver: Callable[[str], ChartPayload | None] | None = None,
    diagram_package_resolver: (
        Callable[[str, str | None, str | None, str | None], DiagramPayload | None] | None
    ) = None,
) -> IRDocument:
    if not has_element(xml_text, "w:body"):
        raise ImportError("MALFORMED_XML", f"{part_name} has no w:document/w:body root.")
    return _parse_document_children(
        iter_body_children(xml_text),
        part_name,
        warnings,
        source=_document_source_from_text(xml_text),
        theme=theme,
        part_resolver=part_resolver,
        diagram_resolver=diagram_resolver,
        chart_package_resolver=chart_package_resolver,
        diagram_package_resolver=diagram_package_resolver,
    )


def parse_document_stream(
    chunks_factory: Callable[[], Iterable[bytes]],
    part_name: str,
    warnings: WarningSink,
    *,
    theme: Theme = EMPTY_THEME,
    part_resolver: Callable[[str], str | None] | None = None,
    diagram_resolver: Callable[[str], str | None] | None = None,
    chart_package_resolver: Callable[[str], ChartPayload | None] | None = None,
    diagram_package_resolver: (
        Callable[[str, str | None, str | None, str | None], DiagramPayload | None] | None
    ) = None,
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
        part_resolver=part_resolver,
        diagram_resolver=diagram_resolver,
        chart_package_resolver=chart_package_resolver,
        diagram_package_resolver=diagram_package_resolver,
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

    ``watermark_out`` collects OOXML's text watermark found in this part (it is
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
