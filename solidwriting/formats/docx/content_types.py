# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""NAME PAIRING (both modules exist on purpose, they do NOT collide): this is the reading side
(``find_main_document_part``); the writing side - ``CTcontent_types_xml`` - lives
in:mod:`solidwriting.formats.docx.content_types_writer`. The writer function is also named
``content_types_xml``, which is the same identifier as this module's reader *parameter*;
import the writer explicitly from its module."""

from __future__ import annotations

from solidwriting.formats.docx.xml import attr, children, parse_xml, root_el

__all__ = ["find_main_document_part"]

_MAIN_CONTENT_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        "application/vnd.ms-word.document.macroEnabled.main+xml",
    }
)


def find_main_document_part(content_types_xml: str) -> str | None:
    types = root_el(parse_xml(content_types_xml, "[Content_Types].xml"), "Types")
    if types is None:
        return None
    for child in children(types):
        if child.tagName != "Override":
            continue
        content_type = attr(child, "ContentType")
        part_name = attr(child, "PartName")
        if content_type and part_name and content_type in _MAIN_CONTENT_TYPES:
            # OPC part names are /-rooted; zip entries aren't.
            return part_name[1:] if part_name.startswith("/") else part_name
    return None
