# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The fragment is a sequence of w:p / w:tbl (or a whole w:document); we wrap it in a minimal
docx (content types + document part) and run the FULL import pipeline so styling, tables,
lists and the rest decode exactly as they would from a real file."""
# ruff: noqa: E501

from __future__ import annotations

import re

from unified_libs.opc.content_types_writer import CT, content_types_xml
from unified_libs.opc.zip_sync import zip_sync

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Block

__all__ = ["parse_ooxml_fragment", "wrap_document_xml"]

WML_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

_DOCUMENT_TAG = re.compile(r"<w:document[\s>]")


def wrap_document_xml(ooxml: str) -> str:
    """
    Wrap a body OOXML fragment into a full document.xml part: an existing
    w:document passes through (given an XML declaration), anything else becomes
    the body of a minimal ``<w:document>``.
    """
    t = ooxml.strip()
    if _DOCUMENT_TAG.search(t) is not None:
        return t if t.startswith("<?xml") else f"{XML_DECL}\n{t}"
    return f'{XML_DECL}\n<w:document xmlns:w="{WML_NS}"><w:body>{t}</w:body></w:document>'


def parse_ooxml_fragment(ooxml: str) -> tuple[Block, ...]:
    """Builds a two-part docx in memory and hands it to the full import pipeline."""
    parts = {
        "[Content_Types].xml": content_types_xml(
            [("/word/document.xml", CT["document"])], []
        ).encode("utf-8"),
        "word/document.xml": wrap_document_xml(ooxml).encode("utf-8"),
    }
    return run_import(zip_sync(parts)).doc.blocks
