# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility shim for :mod:`unified_libs.ooxml.theme`."""

from __future__ import annotations

from unified_libs.ooxml.theme import (
    EMPTY_THEME,
    Theme,
    apply_tint_shade,
    outline_width_emu,
    theme_color,
    theme_font,
)
from unified_libs.ooxml.theme import parse_theme_xml as _parse_theme_xml
from unified_libs.xml.reader import XmlError

from solidwriting.formats.docx.types import ImportError

__all__ = [
    "EMPTY_THEME",
    "Theme",
    "apply_tint_shade",
    "outline_width_emu",
    "parse_theme_xml",
    "theme_color",
    "theme_font",
]


def parse_theme_xml(xml_text: str) -> Theme:
    try:
        return _parse_theme_xml(xml_text)
    except XmlError as exc:
        raise ImportError("MALFORMED_XML", f"Failed to parse theme: {exc}") from None
