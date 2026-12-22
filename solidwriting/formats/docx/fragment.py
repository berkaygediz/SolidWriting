# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The fragment is a sequence of w:p / w:tbl (or a whole w:document); we wrap it in a minimal
docx (content types + document part) and run the FULL import pipeline so styling, tables,
lists and the rest decode exactly as they would from a real file."""
# ruff: noqa: E501

from __future__ import annotations

import io
import re
import zipfile

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Block

__all__ = ["parse_ooxml_fragment", "wrap_document_xml"]

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" \
ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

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
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("word/document.xml", wrap_document_xml(ooxml))
    return run_import(buf.getvalue()).doc.blocks
