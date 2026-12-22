# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""NAME PAIRING (both modules exist on purpose, they do NOT collide)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from unified_libs.xml.write import XML_DECL, el

__all__ = ["REL", "Rel", "RelManager", "rels_xml"]

BASE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

REL: dict[str, str] = {
    "hyperlink": f"{BASE}/hyperlink",
    "image": f"{BASE}/image",
    "header": f"{BASE}/header",
    "footer": f"{BASE}/footer",
    "styles": f"{BASE}/styles",
    "fontTable": f"{BASE}/fontTable",
    "font": f"{BASE}/font",
    "numbering": f"{BASE}/numbering",
    "footnotes": f"{BASE}/footnotes",
    "endnotes": f"{BASE}/endnotes",
    "settings": f"{BASE}/settings",
    "comments": f"{BASE}/comments",
    "commentsExtended": f"{BASE}/commentsExtended",
    "commentsIds": f"{BASE}/commentsIds",
    "commentsExtensible": f"{BASE}/commentsExtensible",
    "people": f"{BASE}/people",
    "theme": f"{BASE}/theme",
    "officeDocument": f"{BASE}/officeDocument",
    # Package (root) relationships - docProps live on _rels/.rels, not on the
    # document part. coreProperties sits in the PACKAGE namespace, not officeDocument's.
    "appProperties": f"{BASE}/extended-properties",
    "customProperties": f"{BASE}/custom-properties",
    "coreProperties": (
        "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
    ),
}


@dataclass(frozen=True, slots=True)
class Rel:

    id: str
    type: str
    target: str
    external: bool | None = None


class RelManager:

    def __init__(self) -> None:
        self._rels: list[Rel] = []
        self._n = 0

    def add(self, type: str, target: str, external: bool | None = None) -> str:
        self._n += 1
        rid = f"rId{self._n}"
        self._rels.append(
            Rel(id=rid, type=type, target=target, external=external if external else None)
        )
        return rid

    def list_rels(self) -> list[Rel]:
        """Return a copy of the relationship list for callers that need to read it."""
        return [*self._rels]

    def is_empty(self) -> bool:
        return len(self._rels) == 0


def rels_xml(rels: Sequence[Rel]) -> str:
    entries = "".join(
        el(
            "Relationship",
            {
                "Id": r.id,
                "Type": r.type,
                "Target": r.target,
                "TargetMode": "External" if r.external else None,
            },
        )
        for r in rels
    )
    return XML_DECL + el(
        "Relationships",
        {"xmlns": "http://schemas.openxmlformats.org/package/2006/relationships"},
        entries,
    )
