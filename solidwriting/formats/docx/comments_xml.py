# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write the comment thread bodies in ``word/comments.xml``.

Companion parts (``word/commentsExtended.xml``, ``word/commentsIds.xml``,
``word/commentsExtensible.xml`` and the comments part's own
``word/_rels/comments.xml.rels``) are captured verbatim - as presence
metadata, not semantics - following the docDefaults/people/theme rule. A
malformed companion part reads as absent; it never blocks an import.
"""

from __future__ import annotations

from collections.abc import Mapping

from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.write import WML_NS, XML_DECL, el, text_el

from solidwriting.formats.docx.xml import XmlNode, children, parse_xml, text_of
from solidwriting.model.document import CommentDef

__all__ = [
    "COMMENTS_CT",
    "COMMENTS_EXTENDED_CT",
    "COMMENTS_IDS_CT",
    "COMMENTS_EXTENSIBLE_CT",
    "comments_xml",
    "parse_comments",
    "parse_comments_extended",
    "parse_comments_extensible",
    "parse_comments_ids",
    "parse_comments_rels",
]

# [Content_Types].xml Override content type for the part.
COMMENTS_CT: str = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
)
COMMENTS_EXTENDED_CT: str = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml"
)
COMMENTS_IDS_CT: str = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsIds+xml"
)
COMMENTS_EXTENSIBLE_CT: str = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtensible+xml"
)

_COMMENTS_ROOT = "comments"


def _local(name: str) -> str:
    """``w:comment`` / ``comment`` / ``ns0:comment`` -> ``comment``."""
    return name.rsplit(":", 1)[-1]


def _attr(node: XmlNode, name: str) -> str | None:
    """
    ``w:id`` first (the conventional prefix), then any prefix spelling it - the
    producer may have remapped ``w`` to ``ns0`` or defaulted it away.
    """
    value = node.attributes.get(name)
    if value is not None:
        return value
    for key, v in node.attributes.items():
        if key.rsplit(":", 1)[-1] == name.rsplit(":", 1)[-1]:
            return "" if v is None else v
    return None


def _safe(text: str) -> list[XmlNode]:
    # A comment thread is never worth failing an import over: unparsable XML
    # reads exactly like an absent part.
    try:
        return parse_xml(text, "word/comments.xml")
    except Exception:
        return []


def _deep_text(node: XmlNode) -> str:
    """
    Every ``w:t`` under ``node``, in document order, with ``w:tab``/``w:br``
    translated back to the characters they mean - a comment body must survive a
    round-trip through the model's plain string.
    """
    out: list[str] = []
    for child in children(node):
        tag = _local(child.tagName)
        if tag == "t":
            out.append(text_of(child))
        elif tag == "tab":
            out.append("\t")
        elif tag in ("br", "cr"):
            out.append("\n")
        else:
            out.append(_deep_text(child))
    return "".join(out)


def parse_comments(text: str | None) -> dict[str, CommentDef]:
    """
    ``word/comments.xml`` → ``{w:id: CommentDef}`` with author/initials/date/
    body set (no anchors - those come from the document marker walk). ``None``,
    malformed XML, or a part without comments all read as ``{}``.
    """
    if not text:
        return {}
    nodes = _safe(text)
    root = next((n for n in nodes if _local(n.tagName) == _COMMENTS_ROOT), None)
    if root is None:
        return {}
    out: dict[str, CommentDef] = {}
    for node in children(root):
        if _local(node.tagName) != "comment":
            continue
        # ``w:id`` keys the entry; a comment without one is unusable (the
        # range markers pair on it) and is dropped.
        id_attr = _attr(node, "w:id")
        if id_attr is None:
            continue
        paras = [c for c in children(node) if _local(c.tagName) == "p"]
        if paras:
            body = "\n".join(_deep_text(p) for p in paras)
        else:
            body = _deep_text(node)
        # Keep the body paragraphs verbatim for a byte-lossless round-trip -
        # inline formatting is lost otherwise. A capture failure (bizarre
        # content) degrades to the naive reconstruction, never blocks import.
        try:
            body_xml = "".join(stringify_verbatim(p) for p in paras) if paras else None
        except Exception:
            body_xml = None
        out[id_attr] = CommentDef(
            author=_attr(node, "w:author") or "",
            initials=_attr(node, "w:initials"),
            date=_attr(node, "w:date"),
            body=body,
            body_xml=body_xml,
        )
    return out


def comments_xml(comments: Mapping[int, CommentDef]) -> str | None:
    """
    ``word/comments.xml`` for the given comments keyed by their NEW (sequential,
    ``int``) OOXML ids, or ``None`` when there are none - in which case the
    package must not grow a part it never had.
    """
    if not comments:
        return None
    body = ""
    for docx_id, comment in comments.items():
        attrs: dict[str, str | int | float | bool | None] = {"w:id": str(docx_id)}
        # OOXML writes w:author on every comment; w:date/w:initials are optional
        # and only carried when the source actually had them.
        attrs["w:author"] = comment.author
        if comment.initials is not None:
            attrs["w:initials"] = comment.initials
        if comment.date is not None:
            attrs["w:date"] = comment.date
        inner = comment.body_xml if comment.body_xml is not None else "".join(
            el("w:p", None, el("w:r", None, text_el(line)))
            for line in comment.body.split("\n")
        )
        body += el("w:comment", attrs, inner)
    return XML_DECL + el("w:comments", WML_NS, body)


def _verbatim_xml(text: str | None, part: str) -> str | None:
    """
    Companion part: kept exactly as the package wrote it, provided it parses.
    ``None`` for an absent or malformed part - it must never block an import,
    and its companion state is only meaningful together with the comments part.
    """
    if not text:
        return None
    try:
        parse_xml(text, part)
    except Exception:
        return None
    return text


def parse_comments_extended(text: str | None) -> str | None:
    """``word/commentsExtended.xml`` - presence metadata, verbatim or absent."""
    return _verbatim_xml(text, "word/commentsExtended.xml")


def parse_comments_extensible(text: str | None) -> str | None:
    """``word/commentsExtensible.xml`` - presence metadata, verbatim or absent."""
    return _verbatim_xml(text, "word/commentsExtensible.xml")


def parse_comments_ids(text: str | None) -> str | None:
    """``word/commentsIds.xml`` - durable comment ids, verbatim or absent."""
    return _verbatim_xml(text, "word/commentsIds.xml")


def parse_comments_rels(text: str | None) -> str | None:
    """``word/_rels/comments.xml.rels`` - the comments part's own relationships."""
    return _verbatim_xml(text, "word/_rels/comments.xml.rels")
