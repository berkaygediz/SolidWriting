# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared warnings, constants, URL safety, and escaping helpers for Markdown."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping

from solidwriting.formats.builder.media import bytes_to_data_url
from solidwriting.model.document import Document, ImageBlock, Paragraph, TableBlock

WarnCallback = Callable[[str, str | None], None]


def _warn(warn: WarnCallback | None, code: str, detail: str | None = None) -> None:
    if warn is not None:
        warn(code, detail)


def _emit_document_warnings(doc: Document, warn: WarnCallback | None) -> None:
    if doc.footnotes:
        _warn(warn, "markdown-notes-dropped", "footnotes")
    if doc.endnotes:
        _warn(warn, "markdown-notes-dropped", "endnotes")
    if doc.comments:
        _warn(warn, "markdown-comments-dropped")
    if doc.revisions:
        _warn(warn, "markdown-revisions-dropped")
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
        _warn(warn, "markdown-headers-footers-dropped")
    for block in doc.blocks:
        if not isinstance(block, (Paragraph, ImageBlock, TableBlock)):
            _warn(warn, "markdown-block-dropped", getattr(block, "kind", type(block).__name__))
            continue
        if isinstance(block, Paragraph):
            for run in block.runs:
                if run.style.underline:
                    _warn(warn, "markdown-underline-dropped")
                if (
                    run.style.color
                    and run.style.color.lower() not in ("#000000", "#202124", "#000")
                ) or run.style.highlight_color:
                    _warn(warn, "markdown-color-dropped")
                if run.style.vertical_align:
                    _warn(warn, "markdown-vertical-align-dropped")
                if run.style.link and _is_safe_link(run.style.link) is None:
                    _warn(warn, "markdown-link-dropped", "unsafe link scheme")
                if run.style.equation is not None:
                    _warn(warn, "markdown-equation-dropped")
                image = run.style.inline_image
                if image is not None and _image_url(image.src, None) is None:
                    if image.src.startswith(("sw-media:", "sw-image:")):
                        _warn(warn, "markdown-image-unresolved")
        elif isinstance(block, TableBlock):
            for row in block.rows:
                for cell in row.cells:
                    if (cell.col_span or 1) > 1 or (cell.row_span or 1) > 1:
                        _warn(warn, "markdown-table-merge-dropped")

_ESCAPE_CHARS = frozenset("\\`*_[]~|")
_BLOCK_START_RE = re.compile(r"^(?:#{1,6}\s|>|[-+*]\s|\d+[.)]\s|\|)")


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


def _image_url(src: str, images: Mapping[str, bytes] | None) -> str | None:
    if images is not None and src in images:
        data = images[src]
        return bytes_to_data_url(data, _guess_mime(data))
    if src.startswith("data:"):
        _header, sep, payload = src.partition(",")
        if sep and ";base64" in src[: src.find(",")]:
            try:
                data = base64.b64decode(payload)
            except (ValueError, TypeError):
                return None
            mime = src[5 : src.find(";")] or _guess_mime(data)
            return bytes_to_data_url(data, mime)
        return src
    if _is_safe_image_src(src):
        return src
    return None


def _escape_md(text: str) -> str:
    return "".join("\\" + ch if ch in _ESCAPE_CHARS else ch for ch in text)


def _escape_line_start(line: str) -> str:
    if (
        _BLOCK_START_RE.match(line)
        or line in ("---", "***", "___")
        or line.startswith(("```", "~~~"))
    ):
        return "\\" + line
    return line
