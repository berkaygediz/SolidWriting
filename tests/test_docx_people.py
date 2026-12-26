# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""People.xml round trip: the verbatim <w:people> presence-info subtree survives.

OOXML pairs comment authors (w:person) with the provider/user identity it keeps
for presence (w:presenceInfo). SolidWriting never interprets it, so it is
carried as bytes: captured at import, re-emitted as word/people.xml on export.
A package without the part gains nothing; a malformed subtree is dropped
whole."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import RelSpec, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_BODY = "<w:p><w:r><w:t>a</w:t></w:r></w:p>"

_PEOPLE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:people xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:person w:author="Ceyda">'
    '<w:presenceInfo w:providerId="TestProvider" w:userId="U-42" w:disabled="1"/>'
    "</w:person>"
    "</w:people>"
)
_PEOPLE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/people"
_PEOPLE_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml"


def _doc(body: str = _BODY, people: str | None = _PEOPLE) -> bytes:
    parts: dict[str, str] = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            + (
                f'<Override PartName="/word/people.xml" ContentType="{_PEOPLE_CT}"/>'
                if people is not None
                else ""
            )
            + "</Types>"
        ),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body>{body}</w:body></w:document>"
        ),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec(id="rIdP1", type=_PEOPLE_REL, target="people.xml")]
        )
        if people is not None
        else rels_xml([]),
    }
    if people is not None:
        parts["word/people.xml"] = people
    return make_docx(parts)


def _read(data: bytes, name: str) -> str | None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        try:
            return zf.read(name).decode("utf-8")
        except KeyError:
            return None


def test_people_part_survives_the_round_trip() -> None:
    doc = run_import(_doc()).doc
    assert doc.people_xml is not None
    assert 'w:author="Ceyda"' in doc.people_xml
    out = write_docx(doc)
    xml = _read(out.bytes, "word/people.xml")
    assert xml is not None
    assert 'w:providerId="TestProvider"' in xml  # presence info preserved verbatim
    assert 'w:userId="U-42"' in xml
    ct = _read(out.bytes, "[Content_Types].xml")
    rels = _read(out.bytes, "word/_rels/document.xml.rels")
    assert ct is not None and _PEOPLE_CT in ct
    assert rels is not None and _PEOPLE_REL in rels


def test_absent_people_part_stays_absent() -> None:
    doc = run_import(_doc(people=None)).doc
    assert doc.people_xml is None
    out = write_docx(doc)
    assert _read(out.bytes, "word/people.xml") is None
    ct = _read(out.bytes, "[Content_Types].xml")
    assert ct is not None and _PEOPLE_CT not in ct


def test_malformed_people_part_is_dropped() -> None:
    raw = _doc(people="<w:people><w:person></w:people>")
    doc = run_import(raw).doc
    assert doc.people_xml is None
    out = write_docx(doc)
    assert _read(out.bytes, "word/people.xml") is None
    ct = _read(out.bytes, "[Content_Types].xml")
    assert ct is not None and _PEOPLE_CT not in ct
