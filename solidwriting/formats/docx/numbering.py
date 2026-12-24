# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility facade for shared WordprocessingML numbering parsing."""

from __future__ import annotations

from unified_libs.ooxml.wml.numbering import (
    EMPTY_NUMBERING,
    NumberingData,
    parse_level,
    parse_levels,
)
from unified_libs.ooxml.wml.numbering import parse_numbering_xml as _parse_numbering_xml
from unified_libs.ooxml.wml.xmlparse import WmlXmlError

from solidwriting.formats.docx.types import ImportError

__all__ = [
    "EMPTY_NUMBERING",
    "NumberingData",
    "parse_level",
    "parse_levels",
    "parse_numbering_xml",
]


def parse_numbering_xml(xml_text: str) -> NumberingData:
    try:
        return _parse_numbering_xml(xml_text)
    except WmlXmlError as exc:
        raise ImportError("MALFORMED_XML", str(exc)) from None
