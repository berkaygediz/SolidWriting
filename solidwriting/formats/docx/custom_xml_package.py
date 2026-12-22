# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve a bounded, self-contained custom XML package graph."""

from __future__ import annotations

import base64
import binascii
import posixpath
import re
from xml.etree import ElementTree as ET

from solidwriting.formats.docx.relationships import rels_part_for
from solidwriting.formats.docx.zip import Archive

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
CUSTOM_REL_TYPES = frozenset({
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml",
    "http://purl.oclc.org/ooxml/officeDocument/relationships/customXml",
})
_SAFE_PART = re.compile(r"customXml/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+")
_LIMIT = 16 * 1024 * 1024

# Each part carries its path, content type, and base64-encoded original bytes.
Parts = tuple[tuple[str, str, str], ...]
Roots = tuple[tuple[str, str], ...]


def _xml(data: bytes) -> ET.Element:
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("XML declarations are not supported")
    return ET.fromstring(data)


def _safe_part(path: str) -> bool:
    return bool(_SAFE_PART.fullmatch(path)) and all(
        component not in (".", "..") for component in path.split("/")
    )


def _resolve(source: str, target: str) -> str:
    if not target or any(c in target for c in ("\\", "%", "?", "#", ":")):
        raise ValueError("unsupported target")
    path = posixpath.normpath(
        target[1:] if target.startswith("/") else posixpath.join(posixpath.dirname(source), target)
    )
    if not _safe_part(path):
        raise ValueError("target outside custom XML namespace")
    return path


def _relationships(data: bytes) -> list[ET.Element]:
    root = _xml(data)
    if root.tag != f"{{{REL_NS}}}Relationships":
        raise ValueError("invalid relationships")
    ids: set[str] = set()
    result = []
    for child in root:
        if child.tag != f"{{{REL_NS}}}Relationship":
            raise ValueError("unknown relationship element")
        rid, kind, target = (child.get(k) for k in ("Id", "Type", "Target"))
        if not rid or rid in ids or not kind or not target:
            raise ValueError("invalid relationship")
        ids.add(rid)
        result.append(child)
    return result


def read_package(
    archive: Archive, main_part: str, content_types: str | None
) -> tuple[Parts, Roots] | None:
    """Return the complete supported graph, or None when it cannot be retained."""
    try:
        raw_rels = archive.part(rels_part_for(main_part))
        if raw_rels is None or content_types is None:
            raise ValueError("missing package metadata")
        root_rels = _relationships(raw_rels)
        roots: list[tuple[str, str]] = []
        for rel in root_rels:
            kind = rel.get("Type", "")
            if kind in CUSTOM_REL_TYPES:
                if rel.get("TargetMode", "Internal") != "Internal":
                    raise ValueError("external root")
                roots.append((kind, _resolve(main_part, rel.get("Target", ""))))
        if not roots:
            raise ValueError("no custom XML roots")
        types = _xml(content_types.encode("utf-8"))
        if types.tag != f"{{{CT_NS}}}Types":
            raise ValueError("invalid content types")
        defaults: dict[str, str] = {}
        overrides: dict[str, str] = {}
        for item in types:
            if item.tag == f"{{{CT_NS}}}Default":
                key, value = item.get("Extension", "").lower(), item.get("ContentType", "")
                table = defaults
            elif item.tag == f"{{{CT_NS}}}Override":
                key, value = item.get("PartName", "").lstrip("/"), item.get("ContentType", "")
                table = overrides
            else:
                raise ValueError("invalid content type entry")
            if not key or not value or key in table:
                raise ValueError("duplicate or empty content type")
            table[key] = value
        names = archive.names()
        if len(names) != len(set(names)):
            raise ValueError("duplicate package names")
        pending = [path for _, path in roots]
        parts: dict[str, tuple[str, str, str]] = {}
        total = 0
        while pending:
            path = pending.pop()
            if path in parts:
                continue
            if len(parts) >= 256 or not _safe_part(path):
                raise ValueError("unsupported graph size or path")
            if path not in names:
                raise ValueError("missing part")
            chunks: list[bytes] = []
            for chunk in archive.stream(path):
                total += len(chunk)
                if total > _LIMIT:
                    raise ValueError("custom XML exceeds size limit")
                chunks.append(chunk)
            raw = b"".join(chunks)
            ext = path.rsplit(".", 1)[-1].lower()
            ct = overrides.get(path, defaults.get(ext))
            if not ct:
                raise ValueError("missing content type")
            parts[path] = (path, ct, base64.b64encode(raw).decode("ascii"))
            rel_path = rels_part_for(path)
            if rel_path in names:
                rel_chunks: list[bytes] = []
                for chunk in archive.stream(rel_path):
                    total += len(chunk)
                    if total > _LIMIT:
                        raise ValueError("custom XML exceeds size limit")
                    rel_chunks.append(chunk)
                rel_data = b"".join(rel_chunks)
                rel_ct = overrides.get(rel_path, defaults.get("rels"))
                if rel_ct != "application/vnd.openxmlformats-package.relationships+xml":
                    raise ValueError("invalid relationships content type")
                for rel in _relationships(rel_data):
                    if rel.get("TargetMode", "Internal") != "Internal":
                        raise ValueError("external relationship")
                    pending.append(_resolve(path, rel.get("Target", "")))
                parts[rel_path] = (
                    rel_path, rel_ct, base64.b64encode(rel_data).decode("ascii")
                )
        if {n for n in names if n.startswith("customXml/")} != set(parts):
            raise ValueError("unconnected custom XML parts")
        return tuple(sorted(parts.values())), tuple(roots)
    except (ValueError, ET.ParseError, UnicodeError):
        return None


def decode_parts(parts: Parts, roots: Roots) -> dict[str, bytes] | None:
    """Validate model data before emitting it into a package."""
    try:
        data: dict[str, bytes] = {}
        content_types: dict[str, str] = {}
        if sum(len(encoded) for _, _, encoded in parts) > ((_LIMIT + 2) // 3) * 4 + 2048:
            return None
        for path, ct, encoded in parts:
            if not _safe_part(path) or not ct or path in data:
                return None
            data[path] = base64.b64decode(encoded, validate=True)
            content_types[path] = ct
        if sum(map(len, data.values())) > _LIMIT or len(data) > 512:
            return None
        if not roots or any(
            kind not in CUSTOM_REL_TYPES or target not in data for kind, target in roots
        ):
            return None
        # Recheck the relationship closure for untrusted snapshots.
        pending = [target for _, target in roots]
        visited: set[str] = set()
        while pending:
            path = pending.pop()
            if path in visited:
                continue
            if path not in data:
                return None
            visited.add(path)
            rel_path = rels_part_for(path)
            if rel_path in data:
                if content_types[rel_path] != (
                    "application/vnd.openxmlformats-package.relationships+xml"
                ):
                    return None
                visited.add(rel_path)
                for rel in _relationships(data[rel_path]):
                    if rel.get("TargetMode", "Internal") != "Internal":
                        return None
                    pending.append(_resolve(path, rel.get("Target", "")))
        return data if visited == set(data) else None
    except (ValueError, ET.ParseError, UnicodeError, binascii.Error):
        return None
