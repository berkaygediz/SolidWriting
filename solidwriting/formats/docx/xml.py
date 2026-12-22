# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Parse DOCX XML parts into lightweight element trees."""

from __future__ import annotations

import codecs
import math
import re
from collections.abc import Iterable, Iterator
from importlib import import_module

try:
    _native_body_child = import_module(
        "solidwriting.formats.docx.native._body_scanner"
    ).next_child
except ImportError:
    _native_body_child = None

from unified_libs.xml.entities import xml_trim
from unified_libs.xml.fastparse import parse_with_expat
from unified_libs.xml.model import XmlNode, is_element_node
from unified_libs.xml.reader import parse_strict

from solidwriting.formats.docx.types import ImportError

__all__ = [
    "BodyStreamInfo",
    "XmlNode",
    "attr",
    "children",
    "el",
    "els",
    "find_deep",
    "has_element",
    "index_children",
    "iter_body_children",
    "iter_body_children_stream",
    "num_attr",
    "on_off",
    "parse_xml",
    "root_el",
    "text_of",
    "val",
]


def _parse_xml_part(text: str) -> list[XmlNode | str]:
    """Parse a DOCX XML fragment with the owned strict reader.

    Pins today behaviour: raw CRLF survives user content, namespaces are not expanded,
    comments are dropped, CDATA text is kept verbatim without entity decoding, unknown
    entities are kept raw, attributes keep document order, a valueless attribute reads as an
    empty string, and strict rejection surfaces as MALFORMED_XML through parse_xml.
    """
    fast = parse_with_expat(text)
    if fast is not None:
        return fast
    return parse_strict(text)


def parse_xml(text: str, part_name: str) -> list[XmlNode]:
    try:
        return [n for n in _parse_xml_part(text) if is_element_node(n)]
    except Exception as e:
        raise ImportError("MALFORMED_XML", f"Failed to parse {part_name}: {e}") from None


def _tag_end(text: str, start: int) -> int:
    """Index of the ``>`` closing the tag at ``start``, respecting quotes."""
    cursor = start + 1
    while True:
        end = text.find(">", cursor)
        if end < 0:
            return -1
        single = text.find("'", cursor, end)
        double = text.find('"', cursor, end)
        if single < 0 and double < 0:
            return end
        quote = double if single < 0 else single if double < 0 else min(single, double)
        close = text.find(text[quote], quote + 1)
        if close < 0:
            return -1
        cursor = close + 1


def _self_closing(text: str, start: int, end: int) -> bool:
    i = end - 1
    while i > start and text[i] in " \t\r\n":
        i -= 1
    return text[i] == "/"


def _tag_name(text: str, start: int) -> str:
    """Qualified name of the tag starting at ``start`` (``<w:p ...``)."""
    i = start + 1
    n = len(text)
    if i < n and text[i] == "/":
        i += 1
    begin = i
    while i < n and text[i] not in " \t\r\n/>":
        i += 1
    return text[begin:i]


def _find_open_tag(text: str, tag: str, start: int = 0) -> int:
    """Find ``<tag`` whose name ends at a tag delimiter, not a prefix."""
    needle = "<" + tag
    i = text.find(needle, start)
    n = len(text)
    while i >= 0:
        after = i + len(needle)
        if after < n and text[after] in " \t\r\n/>":
            return i
        i = text.find(needle, i + 1)
    return -1


def has_element(text: str, tag: str) -> bool:
    """True when the part contains an element named ``tag``."""
    return _find_open_tag(text, tag) >= 0


def _element_end(text: str, start: int) -> int:
    """Index of the final ``>`` of the element at ``start`` (inclusive)."""
    open_end = _tag_end(text, start)
    if open_end < 0:
        return -1
    if _self_closing(text, start, open_end):
        return open_end
    depth = 1
    i = open_end + 1
    n = len(text)
    while i < n:
        lt = text.find("<", i)
        if lt < 0:
            return -1
        if text.startswith("<!--", lt):
            j = text.find("-->", lt + 4)
            if j < 0:
                return -1
            i = j + 3
            continue
        if text.startswith("<![CDATA[", lt):
            j = text.find("]]>", lt + 9)
            if j < 0:
                return -1
            i = j + 3
            continue
        if text.startswith("<?", lt):
            j = text.find("?>", lt + 2)
            if j < 0:
                return -1
            i = j + 2
            continue
        gt = _tag_end(text, lt)
        if gt < 0:
            return -1
        if text.startswith("</", lt):
            depth -= 1
            if depth == 0:
                return gt
        elif not text.startswith("<!", lt) and not _self_closing(text, lt, gt):
            depth += 1
        i = gt + 1
    return -1


def element_snippet(text: str, tag: str) -> str | None:
    """The first complete ``<tag ...>...</tag>`` / ``<tag .../>``, or None."""
    start = _find_open_tag(text, tag)
    if start < 0:
        return None
    end = _element_end(text, start)
    return None if end < 0 else text[start : end + 1]


def opening_attributes(text: str, tag: str) -> dict[str, str]:
    """Read an opening tag's attributes without parsing the enclosing part."""
    start = _find_open_tag(text, tag)
    if start < 0:
        return {}
    end = _tag_end(text, start)
    if end < 0:
        return {}
    opening = text[start : end + 1]
    if not _self_closing(text, start, end):
        opening = opening[:-1] + "/>"
    nodes = parse_xml(opening, tag)
    return nodes[0].attributes if nodes else {}


def iter_body_children(text: str) -> Iterator[tuple[str, str]]:
    """Use the optional native scanner when available, otherwise pure Python."""
    if _native_body_child is None:
        yield from _iter_body_children_python(text)
        return
    start = _find_open_tag(text, "w:body")
    if start < 0:
        return
    end = _tag_end(text, start)
    if end < 0:
        raise ValueError("unclosed w:body start tag")
    if _self_closing(text, start, end):
        return
    pos = end + 1
    while True:
        span = _native_body_child(text, pos)
        if span is None:
            return
        lo, pos = span
        yield _tag_name(text, lo), text[lo:pos]


def _iter_body_children_python(text: str) -> Iterator[tuple[str, str]]:
    """Yield ``(tag, raw_xml)`` for every top-level child of ``w:body``.

    The 64k-page document.xml is 423 MB; parsing it whole builds a Python
    element tree mirror of every element (measured 5.9 GB RSS). The document
    parser only needs one top-level block at a time, so this splitter lets it
    parse a bounded chunk and drop the nodes before reading the next one.
    The scan is quote/CDATA/comment aware, so ``>`` inside an attribute or a
    text node cannot end a tag early.
    """
    start = _find_open_tag(text, "w:body")
    if start < 0:
        return
    open_end = _tag_end(text, start)
    if open_end < 0:
        raise ValueError("unclosed w:body start tag")
    if _self_closing(text, start, open_end):
        return
    depth = 0
    child_start = -1
    child_tag = ""
    i = open_end + 1
    n = len(text)
    while i < n:
        lt = text.find("<", i)
        if lt < 0:
            raise ValueError("unclosed w:body")
        if text.startswith("<!--", lt):
            j = text.find("-->", lt + 4)
            if j < 0:
                raise ValueError("unclosed comment in w:body")
            i = j + 3
            continue
        if text.startswith("<![CDATA[", lt):
            j = text.find("]]>", lt + 9)
            if j < 0:
                raise ValueError("unclosed CDATA in w:body")
            i = j + 3
            continue
        if text.startswith("<?", lt):
            j = text.find("?>", lt + 2)
            if j < 0:
                raise ValueError("unclosed processing instruction in w:body")
            i = j + 2
            continue
        gt = _tag_end(text, lt)
        if gt < 0:
            raise ValueError("unclosed tag in w:body")
        if text.startswith("</", lt):
            if depth > 0:
                depth -= 1
                if depth == 0 and child_start >= 0:
                    yield child_tag, text[child_start : gt + 1]
                    child_start = -1
            else:
                if _tag_name(text, lt) != "w:body":
                    raise ValueError("unexpected closing tag in w:body")
                return
            i = gt + 1
            continue
        if text.startswith("<!", lt):
            i = gt + 1
            continue
        self_closing = _self_closing(text, lt, gt)
        if depth == 0:
            child_start = lt
            child_tag = _tag_name(text, lt)
            if self_closing:
                yield child_tag, text[lt : gt + 1]
                child_start = -1
            else:
                depth = 1
        elif not self_closing:
            depth += 1
        i = gt + 1
    raise ValueError("unclosed w:body")


class BodyStreamInfo:
    """Document-level facts collected while a byte stream is split.

    ``document_open`` is the text before ``w:body`` (the XML declaration,
    ``w:document`` and ``w:background``), ``body_open`` the raw ``w:body``
    opening tag, and ``background`` the first ``w:background`` snippet. The
    streaming splitter fills these before it yields the first child, so the
    document parser can resolve SVG namespace bindings and the page fill
    without keeping the whole part.
    """

    __slots__ = ("background", "body_found", "body_open", "document_open")

    def __init__(self) -> None:
        self.background: str | None = None
        self.body_found = False
        self.body_open = ""
        self.document_open = ""


#: Drop the consumed prefix of the streaming buffer once it reaches this many
#: characters. One MiB keeps the rescan window small without copying the
#: buffer for every child.
_STREAM_DROP_CHARS = 1 << 20


def iter_body_children_stream(
    chunks: Iterable[bytes], info: BodyStreamInfo,
) -> Iterator[tuple[str, str]]:
    """Yield ``(tag, raw_xml)`` for body children from UTF-8 byte chunks.

    :func:`iter_body_children` needs the decoded ``str`` of the whole part, which is 846 MiB
    for the 423 MB main part of the 64k-page document. This variant keeps a bounded window
    instead: bytes are decoded incrementally, the optional native scanner finds complete
    children in the window, and the consumed prefix is dropped. A child that straddles a chunk
    boundary is rescanned once the next chunk arrives, so no tag is ever split.
    """
    if _native_body_child is None:
        text = b"".join(chunks).decode("utf-8", errors="replace")
        start = _find_open_tag(text, "w:body")
        if start >= 0:
            end = _tag_end(text, start)
            if end >= 0:
                info.body_found = True
                info.document_open = text[:start]
                info.body_open = text[start : end + 1]
                info.background = element_snippet(info.document_open, "w:background")
        yield from iter_body_children(text)
        return
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    buf = ""
    scan_pos = 0
    finished = False
    body_tag_seen = False

    for chunk in chunks:
        buf += decoder.decode(chunk)
        if not info.body_found:
            start = _find_open_tag(buf, "w:body")
            if start < 0:
                continue
            body_tag_seen = True
            end = _tag_end(buf, start)
            if end < 0:
                continue
            info.body_found = True
            info.document_open = buf[:start]
            info.body_open = buf[start : end + 1]
            info.background = element_snippet(info.document_open, "w:background")
            scan_pos = end + 1
            if _self_closing(buf, start, end):
                finished = True
        if finished:
            break
        while True:
            try:
                span = _native_body_child(buf, scan_pos)
            except ValueError as e:
                # A tag, comment or CDATA section that runs past the end of the
                # window is not an error yet - wait for the next chunk. Any
                # other scanner complaint is a real malformation and must
                # surface now instead of after the rest of the part is read.
                if not str(e).startswith("unclosed "):
                    raise
                break
            if span is None:
                finished = True
                break
            lo, hi = span
            yield _tag_name(buf, lo), buf[lo:hi]
            scan_pos = hi
        if finished:
            break
        if scan_pos >= _STREAM_DROP_CHARS:
            buf = buf[scan_pos:]
            scan_pos = 0

    if not info.body_found:
        if body_tag_seen:
            # The opening tag never closed before the input ended. Report the
            # same error the whole-text splitter reports for this shape.
            raise ValueError("unclosed w:body start tag")
        return
    if not finished:
        # End of input: flush the decoder and let the scanner report the real
        # problem (unclosed tag, comment, body, ...).
        buf += decoder.decode(b"", final=True)
        while True:
            span = _native_body_child(buf, scan_pos)
            if span is None:
                return
            lo, hi = span
            yield _tag_name(buf, lo), buf[lo:hi]
            scan_pos = hi


def root_el(nodes: list[XmlNode], tag_name: str) -> XmlNode | None:
    for n in nodes:
        if n.tagName == tag_name:
            return n
    return None


def children(node: XmlNode) -> tuple[XmlNode, ...]:
    """The element children, text nodes dropped.

    The ``isinstance`` check is written inline instead of calling
    :func:`is_element_node`: these helpers are probed hundreds of thousands of
    times per import, and one Python call per child was measurable.
    """
    return tuple(c for c in node.children if isinstance(c, XmlNode))


def el(node: XmlNode, tag_name: str) -> XmlNode | None:
    for c in node.children:
        if isinstance(c, XmlNode) and c.tagName == tag_name:
            return c
    return None


def els(node: XmlNode, tag_name: str) -> tuple[XmlNode, ...]:
    return tuple(
        c for c in node.children if isinstance(c, XmlNode) and c.tagName == tag_name
    )


def index_children(node: XmlNode) -> dict[str, XmlNode]:
    """
    One-pass child index for a property bag probed for many tags
    (w:rPr / w:pPr). The element lookup is a linear children scan per probe, and
    decode_run_props makes ~26 probes per run - the hottest import path. Build
    the map once, then each probe is O(1). Keeps the FIRST occurrence per tag,
    matching the lookup's semantics.
    """
    out: dict[str, XmlNode] = {}
    for c in node.children:
        if isinstance(c, XmlNode) and c.tagName not in out:
            out[c.tagName] = c
    return out


def attr(node: XmlNode, name: str) -> str | None:
    """
    ``None`` means the attribute is absent.
    """
    if name not in node.attributes:
        return None
    value = node.attributes[name]
    return "" if value is None else value


def find_deep(node: XmlNode, tag_name: str) -> XmlNode | None:
    """
    Used where the exact nesting is deep and producer-dependent (e.g. a:blip
    inside w:drawing).
    """
    for c in node.children:
        if not is_element_node(c):
            continue
        if c.tagName == tag_name:
            return c
        found = find_deep(c, tag_name)
        if found is not None:
            return found
    return None


def text_of(node: XmlNode) -> str:
    out = ""
    for c in node.children:
        if isinstance(c, str):
            out += c
    return out


def val(node: XmlNode, tag_name: str) -> str | None:
    child = el(node, tag_name)
    return attr(child, "w:val") if child is not None else None


def on_off(node: XmlNode | None) -> bool | None:
    """
    ``<w:b/>`` is on; w:val of 0/false/none/off is off; no node ÔåÆ None.
    """
    if node is None:
        return None
    v = attr(node, "w:val")
    if v is None:
        return True
    return v not in ("0", "false", "none", "off")


_PREFIXED_NUMBER_RE = re.compile(r"0([xX][0-9a-fA-F]+|[bB][01]+|[oO][0-7]+)\Z")


def _parse_number(v: str) -> float | None:
    """Parse a numeric attribute, returning None for non-finite input.

    The value is trimmed with the XML whitespace class. An empty string reads
    as zero; non-ASCII digits and ``_`` separators are rejected. Prefixed
    integers (``0x``, ``0b``, ``0o``) parse, but a sign before the prefix does
    not. NaN and infinities return None.
    """
    t = xml_trim(v)
    if t == "":
        return 0.0  # an empty attribute reads as zero
    if not t.isascii() or "_" in t:
        return None  # non-ASCII digits and separators are not numeric
    if len(t) > 2 and t[0] == "0" and t[1] in "xXbBoO" and _PREFIXED_NUMBER_RE.fullmatch(t):
        base = 16 if t[1] in "xX" else 2 if t[1] in "bB" else 8
        return float(int(t, base))
    try:
        n = float(t)
    except ValueError:
        return None  # unparsable text
    if not math.isfinite(n):
        return None
    return n


def num_attr(node: XmlNode | None, name: str) -> float | None:
    if node is None:
        return None
    v = attr(node, name)
    if v is None:
        return None
    return _parse_number(v)
