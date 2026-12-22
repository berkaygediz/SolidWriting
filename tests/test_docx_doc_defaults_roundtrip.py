# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The import pass captures ``w:docDefaults`` verbatim; the writer re-emits it
as the lowest-priority layer of styles.xml. No Qt, no I/O beyond in-memory zips."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

DOC_DEFAULTS = (
    '<w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:asciiTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi"/>'
    '<w:sz w:val="23"/><w:color w:val="2A2A2A"/>'
    '</w:rPr></w:rPrDefault></w:docDefaults>'
)

_BODY = "<w:p><w:r><w:t>defaults probe</w:t></w:r></w:p>"


def _styles_xml_of(data: bytes) -> str | None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "word/styles.xml" not in zf.namelist():
            return None
        return zf.read("word/styles.xml").decode("utf-8")


def test_doc_defaults_re_emits_verbatim_before_named_styles() -> None:
    """A captured docDefaults subtree re-emits as the first child of w:styles."""
    raw = styled_docx(_BODY, styles_xml=styles_part_xml("", DOC_DEFAULTS))
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _styles_xml_of(out.bytes)
    assert xml is not None
    assert "<w:docDefaults>" in xml
    assert '<w:color w:val="2A2A2A"' in xml  # verbatim marker survives (shape-agnostic)
    if "<w:style " in xml:
        assert xml.index("<w:docDefaults>") < xml.index("<w:style ")


def test_doc_defaults_roundtrip_leaves_default_gallery_unchanged() -> None:
    """Import without docDefaults emits no docDefaults element."""
    raw = styled_docx(_BODY, styles_xml=styles_part_xml(""))
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _styles_xml_of(out.bytes)
    assert xml is None or "<w:docDefaults>" not in xml
