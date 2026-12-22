# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Resolve image sources reachable from the document."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import unquote_to_bytes

from solidwriting.formats.export_types import ImageBytes
from solidwriting.model.document import (
    Block,
    Document,
    ImageBlock,
    Paragraph,
    ShapeBlock,
    TableBlock,
)

__all__ = [
    "EXTERNAL_SRC",
    "FetchResponse",
    "ResolveImagesResult",
    "collect_image_srcs",
    "resolve_images",
]

EXTERNAL_SRC = re.compile(r"^https?://", re.IGNORECASE)


class FetchResponse(Protocol):
    """The part of an HTTP response the image loader reads."""

    ok: bool
    status: int

    def array_buffer(self) -> bytes:
        ...


@dataclass(slots=True)
class _DataResponse:
    """Default ``_fetch``'s response for a decodable ``data:`` URL."""

    payload: bytes
    ok: bool = True
    status: int = 200

    def array_buffer(self) -> bytes:
        return self.payload


@dataclass(frozen=True, slots=True)
class ResolveImagesResult:

    images: ImageBytes
    failed_external: list[str]


def _fetch(src: str) -> FetchResponse:
    if not src.startswith("data:"):
        raise ValueError(f"unsupported image src scheme: {src.split(',', 1)[0]!r}")
    header, sep, payload = src.partition(",")
    if not sep:
        raise ValueError("malformed data: URL (no comma)")
    if ";base64" in header:
        return _DataResponse(base64.b64decode(payload))
    return _DataResponse(unquote_to_bytes(payload))


def collect_image_srcs(doc: Document) -> list[str]:
    """
    Collect image sources in document order, including inline pictures, shape
    text and group children, tables, bands and notes.
    """
    seen: dict[str, None] = {}

    def walk_shape(shape: ShapeBlock) -> None:
        if shape.fill_image_src:
            seen.setdefault(shape.fill_image_src, None)
        if shape.text is not None:
            walk(shape.text.blocks)
        if shape.group is not None:
            for child in shape.group.children:
                walk_shape(child.shape)

    def walk(blocks: tuple[Block, ...] | None) -> None:
        if not blocks:
            return
        for b in blocks:
            if isinstance(b, ImageBlock):
                seen.setdefault(b.src, None)
                if b.svg_src:
                    seen.setdefault(b.svg_src, None)
            elif isinstance(b, TableBlock):
                for row in b.rows:
                    for cell in row.cells:
                        walk(cell.blocks)
            elif isinstance(b, ShapeBlock):
                walk_shape(b)
            elif isinstance(b, Paragraph):
                for run in b.runs:
                    image = run.style.inline_image
                    if image is not None:
                        seen.setdefault(image.src, None)
                        if image.svg_src:
                            seen.setdefault(image.svg_src, None)
                if b.style.section_break is not None:
                    p = b.style.section_break.props
                    walk(p.header)
                    walk(p.footer)
                    walk(p.header_first)
                    walk(p.header_even)
                    walk(p.footer_first)
                    walk(p.footer_even)

    walk(doc.blocks)
    s = doc.section
    walk(s.header)
    walk(s.footer)
    walk(s.header_first)
    walk(s.header_even)
    walk(s.footer_first)
    walk(s.footer_even)
    for blocks in (doc.footnotes or {}).values():
        walk(blocks)
    for blocks in (doc.endnotes or {}).values():
        walk(blocks)
    return list(seen)


def resolve_images(doc: Document) -> ResolveImagesResult:
    """
    Reads every reachable src through the :func:`_fetch` seam; a failed read of
    an EXTERNAL (``http(s)``) src is recorded in ``failed_external`` (the caller
    warns), everything else is left unresolved for the writer's placeholder.
    """
    images: ImageBytes = {}
    failed_external: list[str] = []
    for src in collect_image_srcs(doc):
        try:
            res = _fetch(src)
            if not res.ok:
                raise RuntimeError(f"HTTP {res.status}")
            images[src] = res.array_buffer()
        except Exception:  # noqa: BLE001
            # An external image that cannot be read stays a placeholder. Only
            # http(s) sources are subject to that, so only they are reported.
            if EXTERNAL_SRC.match(src):
                failed_external.append(src)
    return ResolveImagesResult(images=images, failed_external=failed_external)
