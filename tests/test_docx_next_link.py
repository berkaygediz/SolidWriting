# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip for ``w:next`` and ``w:link`` style references.

``w:next`` names the style a new paragraph takes after this one ("Heading 1"
is followed by "Normal"); ``w:link`` names the linked twin styleId of the
paragraph/character pair. Both ride on ``StyleDef`` -> the model ``NamedStyle``
-> styles.xml emission, and both round-trip verbatim (by styleId, never
resolved). No Qt, no I/O beyond in-memory zips.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_BODY = "<w:p><w:r><w:t>next probe</w:t></w:r></w:p>"

_STYLES = (
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
    '<w:name w:val="Normal"/><w:qFormat/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading1">'
    '<w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
    '<w:next w:val="Normal"/><w:link w:val="HeadingChar"/><w:qFormat/></w:style>'
    '<w:style w:type="character" w:styleId="HeadingChar">'
    '<w:name w:val="Heading Char"/><w:link w:val="Heading1"/><w:qFormat/></w:style>'
)


def _styles_xml_of(data: bytes) -> str | None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "word/styles.xml" not in zf.namelist():
            return None
        return zf.read("word/styles.xml").decode("utf-8")


def test_next_and_link_survive_the_roundtrip() -> None:
    raw = styled_docx(_BODY, styles_xml=styles_part_xml(_STYLES))
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _styles_xml_of(out.bytes)
    assert xml is not None
    # Paragraph style keeps its next + link twin.
    assert '<w:style w:type="paragraph"' in xml
    assert 'w:styleId="Heading1"' in xml
    assert '<w:next w:val="Normal"/>' in xml
    assert '<w:link w:val="HeadingChar"/>' in xml
    # Character twin keeps its back-link.
    assert 'w:styleId="HeadingChar"' in xml
    assert '<w:link w:val="Heading1"/>' in xml
    # CT_Style order: next/link follow basedOn, before qFormat.
    hi = xml.index('w:styleId="Heading1"')
    tail = xml[hi:]
    assert tail.index("<w:basedOn") < tail.index("<w:next") < tail.index("<w:link")
    assert tail.index("<w:link") < tail.index("<w:qFormat")


def test_absent_next_and_link_emit_nothing() -> None:
    raw = styled_docx(_BODY, styles_xml=styles_part_xml(
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/></w:style>'
    ))
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _styles_xml_of(out.bytes)
    assert xml is not None
    assert "<w:next" not in xml
    assert "<w:link" not in xml
