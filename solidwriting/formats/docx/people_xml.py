# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Capture and re-emit ``word/people.xml`` verbatim.

The part pairs comment authors with the presence information OOXML keeps for
them (``w:person``/``w:presenceInfo``). None of it is content; it is presence
metadata the source author chose to persist, so the raw subtree is kept
as-is and written back verbatim on save — the same rule as the docDefaults
and latentStyles pass-throughs. OOXML opens an empty or reformatted part as
invalid only when the XML itself is not well-formed, so parse-validate once
on import and either carry the exact bytes or drop the part entirely.
"""

from __future__ import annotations

from solidwriting.formats.docx.xml import parse_xml

__all__ = [
    "PEOPLE_CT",
    "parse_people",
    "people_xml",
]

# [Content_Types].xml Override content type for the part.
PEOPLE_CT: str = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml"
)


def parse_people(text: str | None) -> str | None:
    """
    Validate ``word/people.xml`` and return it verbatim; malformed or absent
    input yields ``None`` so the package simply lacks the part.
    """
    if not text:
        return None
    try:
        parse_xml(text, "word/people.xml")
    except Exception:
        return None
    return text


def people_xml(text: str | None) -> str | None:
    """
    Bytes for the part: the captured subtree as-is; ``None`` when the source
    had none (or it failed validation), so the package does not grow a part
    it never had.
    """
    if not text:
        return None
    return text
