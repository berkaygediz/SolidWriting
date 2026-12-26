# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Latent-styles round trip: the verbatim <w:latentStyles> subtree survives.

OOXML writes <w:latentStyles> on every load/save. SolidWriting never
interprets it, so it is carried as bytes: captured at import, re-emitted
second (right after docDefaults) in word/styles.xml on export. A file that
marks no styles quick and carries ONLY latentStyles still gets its styles
part written - a minimal sheet is emitted with the gallery left alone."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_BODY = "<w:p><w:r><w:t>a</w:t></w:r></w:p>"

# A marker attribute no conforming reader invents, so its presence after the
# round trip proves byte-for-byte carrying rather than re-emission.
_LATENT = (
    '<w:latentStyles w:defLockedState="0">'
    '<w:lsdException w:name="My Style" w:latentStyleLink="0" w:locked="1" w:uiPriority="9"/>'
    "</w:latentStyles>"
)


def _styles_part(styles_xml: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"{styles_xml}"
        "</w:styles>"
    )


_NORMAL = '<w:style w:type="paragraph" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'


def _styles_xml_of(result_bytes: bytes) -> str | None:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        try:
            return zf.read("word/styles.xml").decode("utf-8")
        except KeyError:
            return None


def test_latent_styles_re_emit_as_the_second_child_of_styles() -> None:
    raw = styled_docx(_BODY, styles_xml=_styles_part(_LATENT + _NORMAL))
    doc = run_import(raw).doc
    assert doc.stylesheet is not None
    assert doc.stylesheet.latent_styles_xml is not None
    out = write_docx(doc)
    xml = _styles_xml_of(out.bytes)
    assert xml is not None
    assert '<w:latentStyles w:defLockedState="0">' in xml  # verbatim marker survives
    assert '<w:lsdException w:name="My Style"' in xml
    # schema position: latentStyles precedes the named styles
    assert xml.index("<w:latentStyles") < xml.index("<w:style ")


def test_latent_styles_in_a_styles_only_file_still_writes_the_part() -> None:
    raw = styled_docx(_BODY, styles_xml=_styles_part(_LATENT))
    doc = run_import(raw).doc
    out = write_docx(doc)
    assert "word/styles.xml" in zipfile.ZipFile(io.BytesIO(out.bytes)).namelist()
