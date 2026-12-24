# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Top-level ``word/document.xml`` streaming and string assembly."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace

from unified_libs.xml.write import WML_NS, XML_DECL, el

from solidwriting.formats.docx._document_writer.blocks import iter_emit_blocks
from solidwriting.formats.docx._document_writer.context import AddBandPart, PartCtx
from solidwriting.formats.docx._document_writer.section import sect_pr_xml
from solidwriting.formats.docx.mappings import hex_color
from solidwriting.model.document import Block, SectionProps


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
