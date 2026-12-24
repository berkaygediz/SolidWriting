# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compatibility facade for shared WordprocessingML style parsing and resolution."""

from __future__ import annotations

from unified_libs.ooxml.wml.styles import (
    EMPTY_STYLES,
    RUN_TOGGLES,
    ResolvedTableStyle,
    StyleDef,
    StyleResolver,
    StylesData,
    TblCondDef,
    create_style_resolver,
    merge_props,
    merge_run,
    resolve_table_style,
)
from unified_libs.ooxml.wml.styles import parse_styles_xml as _parse_styles_xml
from unified_libs.ooxml.wml.xmlparse import WmlXmlError

from solidwriting.formats.docx.types import ImportError, WarningSink

__all__ = [
    "EMPTY_STYLES",
    "RUN_TOGGLES",
    "ResolvedTableStyle",
    "StyleDef",
    "StyleResolver",
    "StylesData",
    "TblCondDef",
    "create_style_resolver",
    "merge_props",
    "merge_run",
    "parse_styles_xml",
    "resolve_table_style",
]


def parse_styles_xml(xml_text: str, warnings: WarningSink) -> StylesData:
    try:
        return _parse_styles_xml(xml_text, warnings)
    except WmlXmlError as exc:
        raise ImportError("MALFORMED_XML", str(exc)) from None
