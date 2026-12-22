# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Update table-of-contents page numbers in place."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from solidwriting.formats.docx.content_types import find_main_document_part
from solidwriting.formats.recalc.recalc_toc import page_of_block_map
from solidwriting.formats.recalc.zip_sync import unzip_sync, zip_sync
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import Document

__all__ = [
    "PatchResult",
    "page_by_bookmark",
    "patch_toc_from_layout",
    "patch_toc_page_numbers",
]

_PAGEREF_RE = re.compile(r'\bPAGEREF\s+("[^"]+"|\S+)')
_TOKEN_RE = re.compile(
    r'<w:fldSimple\b[^>]*?\bw:instr="([^"]*)"[^>]*?>'
    r"|</w:fldSimple>"
    r'|<w:fldChar\b[^>]*?w:fldCharType="(begin|separate|end)"[^>]*?/?>'
    r"|<w:instrText\b[^>]*?>([\s\S]*?)</w:instrText>"
    r"|(<w:t\b[^>]*?>)([\s\S]*?)(</w:t>)"
)
_DIGITS_RE = re.compile(r"[0-9]+")
_STRIP_QUOTES_RE = re.compile(r'^"|"$')


@dataclass
class _Frame:

    instr: str = ""
    #: Set when the field is a PAGEREF (``anchor?: string``).
    anchor: str | None = None
    saw_separate: bool = False
    #: The first result run handled.
    done: bool = False
    #: We rewrote the number → blank any split remainder.
    replaced: bool = False
    #: True for a ``w:fldSimple`` frame (closed by ``</w:fldSimple>``).
    simple: bool = False


def page_by_bookmark(doc: Document, tree: LayoutTree) -> dict[str, str]:
    """Map a bookmark name to the displayed page number of the block it starts at.

    The PAGEREF instruction in the XML references the same bookmark name, so this
    is how the layout's per-block pages map onto the document's fields.
    """
    page_of_block = page_of_block_map(tree)
    out: dict[str, str] = {}
    bookmarks = doc.bookmarks or {}
    for name, rng in bookmarks.items():
        page = page_of_block.get(rng.start.block_id)
        if page is not None:
            out[name] = str(page)
    return out


@dataclass(frozen=True, slots=True)
class PatchResult:

    bytes: bytes
    #: PAGEREF cached numbers rewritten to a new value.
    changed: int
    #: PAGEREF results left untouched because the cached value was non-arabic.
    skipped: int


def _patch_xml(xml: str, pages: dict[str, str]) -> tuple[str, int, int]:
    stack: list[_Frame] = []
    out = ""
    cursor = 0
    changed = 0
    skipped = 0
    for m in _TOKEN_RE.finditer(xml):
        top = stack[-1] if stack else None
        replacement: str | None = None  # non-None → replace this match's slice

        if m.group(1) is not None:
            # w:fldSimple open - its result runs follow immediately.
            if not m.group(0).endswith("/>"):
                frame = _Frame(simple=True, saw_separate=True)
                frame.instr = html.unescape(m.group(1))
                pm = _PAGEREF_RE.search(frame.instr)
                if pm is not None:
                    frame.anchor = _STRIP_QUOTES_RE.sub("", pm.group(1))
                stack.append(frame)
        elif m.group(0) == "</w:fldSimple>":
            if stack and stack[-1].simple:
                stack.pop()
        elif m.group(2) is not None:
            # w:fldChar
            if m.group(2) == "begin":
                stack.append(_Frame())
            elif m.group(2) == "separate":
                if top is not None:
                    top.saw_separate = True
            elif stack:
                stack.pop()
        elif m.group(3) is not None:
            # w:instrText
            if top is not None:
                top.instr += html.unescape(m.group(3))
                pm = _PAGEREF_RE.search(top.instr)
                if pm is not None:
                    top.anchor = _STRIP_QUOTES_RE.sub("", pm.group(1))
        else:
            # w:t - group 4 open, 5 content, 6 close
            content = html.unescape(m.group(5))
            if top is not None and top.anchor and top.saw_separate:
                if not top.done:
                    if content == "":
                        pass  # an empty result run precedes the real number
                    elif _DIGITS_RE.fullmatch(content):
                        top.done = True
                        top.replaced = True
                        num = pages.get(top.anchor)
                        if num is not None and content != num:
                            replacement = m.group(4) + num + m.group(6)
                            changed += 1
                    elif content.strip():
                        top.done = True
                        num = pages.get(top.anchor)
                        if num is not None:
                            skipped += 1  # non-arabic cached value - leave it (unsupported)
                elif top.replaced and content != "":
                    # Split number ("1","2"): the full value went into the first
                    # run; blank the rest.
                    replacement = m.group(4) + m.group(6)

        if replacement is not None:
            out += xml[cursor : m.start()] + replacement
            cursor = m.end()
    out += xml[cursor:]
    return out, changed, skipped


def patch_toc_page_numbers(docx_bytes: bytes, pages: dict[str, str]) -> PatchResult:
    """
    Patch the cached TOC/cross-reference page numbers in a .docx, preserving
    every field and every other part. ``pages`` maps bookmark name → new page
    number.
    """
    parts = unzip_sync(docx_bytes)
    ct_xml = parts.get("[Content_Types].xml")
    found = (
        find_main_document_part(ct_xml.decode("utf-8", errors="replace"))
        if ct_xml is not None
        else None
    )
    main_part = found if found is not None else "word/document.xml"
    doc_part = parts.get(main_part)
    if doc_part is None:
        return PatchResult(bytes=docx_bytes, changed=0, skipped=0)

    xml, changed, skipped = _patch_xml(doc_part.decode("utf-8"), pages)
    if changed == 0:
        return PatchResult(bytes=docx_bytes, changed=0, skipped=skipped)

    parts[main_part] = xml.encode("utf-8")
    return PatchResult(bytes=zip_sync(parts), changed=changed, skipped=skipped)


def patch_toc_from_layout(docx_bytes: bytes, doc: Document) -> PatchResult:
    """
    Convenience: lay the doc out and patch the original bytes from it. The
    caller MUST have run ``install_measure_host()`` first (layout measures
    text) - see :func:`solidwriting.formats.recalc.recalc_toc.compute_toc_edits_with_layout`.
    """
    tree = create_layout_engine().layout(doc)
    return patch_toc_page_numbers(docx_bytes, page_by_bookmark(doc, tree))
