# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared helpers for the pure-Python semantic HTML reader and writer."""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping

from solidwriting.model.document import (
    Document,
    ImageBlock,
    Paragraph,
    TableBlock,
)

WarnCallback = Callable[[str, str | None], None]


def _warn(warn: WarnCallback | None, code: str, detail: str | None = None) -> None:
    if warn is not None:
        warn(code, detail)


def _emit_document_warnings(
    doc: Document,
    warn: WarnCallback | None,
    images: Mapping[str, bytes] | None = None,
) -> None:
    if doc.footnotes:
        _warn(warn, "html-notes-dropped", "footnotes")
    if doc.endnotes:
        _warn(warn, "html-notes-dropped", "endnotes")
    if doc.comments:
        _warn(warn, "html-comments-dropped")
    if doc.revisions:
        _warn(warn, "html-revisions-dropped")
    section = doc.section
    if any(
        band is not None
        for band in (
            section.header,
            section.footer,
            section.header_first,
            section.footer_first,
            section.header_even,
            section.footer_even,
        )
    ):
        _warn(warn, "html-headers-footers-dropped")
    for block in doc.blocks:
        if isinstance(block, ImageBlock):
            if _resolve_image(block.src, images) is None and block.src.startswith(
                ("sw-media:", "sw-image:")
            ):
                _warn(warn, "html-image-unresolved")
            if block.crop is not None or block.rotation:
                _warn(warn, "html-image-transform-dropped")
            continue
        if isinstance(block, TableBlock):
            continue
        if isinstance(block, Paragraph):
            for run in block.runs:
                if run.style.equation is not None:
                    _warn(warn, "html-equation-dropped")
                image = run.style.inline_image
                if image is not None:
                    if _resolve_image(image.src, images) is None and image.src.startswith(
                        ("sw-media:", "sw-image:")
                    ):
                        _warn(warn, "html-image-unresolved")
                    if image.crop is not None or image.rotation:
                        _warn(warn, "html-image-transform-dropped")
                if run.style.vertical_align:
                    _warn(warn, "html-vertical-align-dropped")
                if run.style.link and _is_safe_link(run.style.link) is None:
                    _warn(warn, "html-link-dropped", "unsafe link scheme")
            continue
        _warn(warn, "html-block-dropped", getattr(block, "kind", type(block).__name__))


def _is_safe_link(url: str | None) -> str | None:
    if not url:
        return None
    raw = url.strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return None
    colon = raw.find(":")
    if colon == -1:
        return raw
    slash = raw.find("/")
    hash_pos = raw.find("#")
    if (slash != -1 and slash < colon) or (hash_pos != -1 and hash_pos < colon):
        return raw
    scheme = raw[:colon].strip().lower()
    return raw if scheme in ("http", "https", "mailto") else None


def _is_safe_image_src(src: str | None) -> bool:
    if not src:
        return False
    raw = src.strip()
    if not raw or any(ord(ch) < 32 for ch in raw):
        return False
    lowered = raw.lower()
    if lowered.startswith("data:"):
        return lowered.startswith("data:image/")
    colon = raw.find(":")
    if colon == -1:
        return True
    slash = raw.find("/")
    if slash != -1 and slash < colon:
        return True
    return raw[:colon].strip().lower() in ("http", "https")


def _guess_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    text = data[:512].lstrip()
    if text.startswith(b"<svg") or (text.startswith(b"<?xml") and b"<svg" in data[:1024]):
        return "image/svg+xml"
    return "application/octet-stream"


def _resolve_image(
    src: str, images: Mapping[str, bytes] | None
) -> tuple[str, bytes] | None:
    if images is not None and src in images:
        data = images[src]
        return _guess_mime(data), data
    if src.startswith("data:"):
        header, sep, payload = src.partition(",")
        if sep and ";base64" in header:
            try:
                data = base64.b64decode(payload)
            except (ValueError, TypeError):
                return None
            mime = header[5:].split(";", 1)[0] or _guess_mime(data)
            return mime, data
    return None


_MIME_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/bmp": "bmp",
    "image/webp": "webp",
    "image/svg+xml": "svg",
}


def _render_image_src(
    src: str,
    images: Mapping[str, bytes] | None,
    *,
    embed_images: bool,
    asset_prefix: str,
    assets: dict[str, bytes],
    asset_names: dict[str, str],
) -> str | None:
    resolved = _resolve_image(src, images)
    if resolved is None:
        if _is_safe_image_src(src):
            return src
        return None
    mime, data = resolved
    if embed_images:
        encoded = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    if src in asset_names:
        return asset_names[src]
    prefix = asset_prefix.strip("/") or "assets"
    extension = _MIME_EXTENSIONS.get(mime, "bin")
    name = f"{prefix}/image-{len(asset_names) + 1}.{extension}"
    asset_names[src] = name
    assets[name] = data
    return name
