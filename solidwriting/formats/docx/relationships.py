# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""NAME PAIRING (both modules exist on purpose, they do NOT collide): this is the reading side
(``parse_relationships``); the writing side - ``RelRelManager`` (``list_rels``), ``rels_xml``
- lives in:mod:`solidwriting.formats.docx.rel_writer`."""

from __future__ import annotations

from dataclasses import dataclass

from solidwriting.formats.docx.xml import attr, children, parse_xml, root_el

__all__ = [
    "Relationship",
    "Relationships",
    "find_by_type",
    "parse_relationships",
    "rels_part_for",
]


@dataclass(frozen=True, slots=True)
class Relationship:

    id: str
    # Full relationship type URI; match with find_by_type() on the trailing segment.
    type: str
    # Internal: resolved zip part name. External: the raw target (URL/path) -
    # hyperlinks always, but also linked ("Link to File") images and OLE objects.
    target: str
    # TargetMode="External" - target lives outside the package.
    external: bool


Relationships = dict[str, Relationship]


def parse_relationships(rels_xml: str, source_part: str) -> Relationships:
    """
    ``source_part`` is the part these rels belong to, e.g.
    "word/document.xml" - relative targets resolve against its directory.
    """
    if "/" in source_part:
        base_dir = source_part[: source_part.rfind("/")]
    else:
        base_dir = ""
    out: Relationships = {}
    root = root_el(parse_xml(rels_xml, f"{source_part} rels"), "Relationships")
    if root is None:
        return out
    for rel in children(root):
        if rel.tagName != "Relationship":
            continue
        id_ = attr(rel, "Id")
        type_ = attr(rel, "Type")
        target = attr(rel, "Target")
        if not id_ or not type_ or not target:
            continue
        external = attr(rel, "TargetMode") == "External"
        resolved = target if external else _resolve_target(base_dir, target)
        if resolved is None:
            continue
        out[id_] = Relationship(
            id=id_,
            type=type_,
            target=resolved,
            external=external,
        )
    return out


def _resolve_target(base_dir: str, target: str) -> str | None:
    """
    "/word/styles.xml" is package-rooted; "styles.xml" or "../x.xml" is relative.
    """
    parts: list[str] = [] if target.startswith("/") or not base_dir else base_dir.split("/")
    for seg in target.split("/"):
        if seg == "..":
            if not parts:
                return None
            parts.pop()
        elif seg != "." and seg != "":
            parts.append(seg)
    return "/".join(parts)


def find_by_type(rels: Relationships, kind: str) -> Relationship | None:
    """
    Relationship types share a URI prefix; the trailing segment is the kind.
    """
    for rel in rels.values():
        if rel.type.endswith(f"/{kind}"):
            return rel
    return None


def rels_part_for(part_name: str) -> str:
    slash = part_name.rfind("/")
    dir_ = part_name[: slash + 1] if slash >= 0 else ""
    name = part_name[slash + 1 :] if slash >= 0 else part_name
    return f"{dir_}_rels/{name}.rels"
