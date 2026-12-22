# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for custom field EXPORT round trip.

No Qt, no I/O."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx
from test_docx_fields import fld, instr, txt

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document

# ---------------------------------------------------------------------------

MYCHART = instr(' MYCHART "sales" ')
SINGLE = (
    '<w:p>' + fld("begin") + MYCHART + fld("separate") + txt("[chart]") + fld("end") + "</w:p>"
)


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def doc_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def field_defs(d: Document) -> list:
    return list((d.fields or {}).values())


def test_re_emits_a_single_paragraph_field_as_a_live_complex_field() -> None:
    r"""
    "re-emits a single-paragraph field as a live complex field"
    """
    a = run_import(simple_docx(SINGLE)).doc
    xml = doc_xml(a)
    assert '<w:instrText xml:space="preserve"> MYCHART "sales" </w:instrText>' in xml
    assert 'w:fldCharType="begin"' in xml
    assert 'w:fldCharType="separate"' in xml
    assert 'w:fldCharType="end"' in xml

    b = round_trip(a)
    assert len(field_defs(b)) == 1
    assert field_defs(b)[0].instruction == ' MYCHART "sales" '
    p = next(x for x in b.blocks if x.kind == "paragraph")
    assert p.field_id == field_defs(b)[0].id
    assert "".join(r.text for r in p.runs) == "[chart]"


def test_is_idempotent_across_a_second_round_trip_no_drift() -> None:
    r"""
    "is idempotent across a second round trip (no drift)"
    """
    a = run_import(simple_docx(SINGLE)).doc
    b = round_trip(a)
    c = round_trip(b)
    assert len(field_defs(c)) == 1
    assert field_defs(c)[0].instruction == ' MYCHART "sales" '
    # same number of body paragraphs both times - no synthetic blocks accreting
    bp = len([x for x in b.blocks if x.kind == "paragraph"])
    cp = len([x for x in c.blocks if x.kind == "paragraph"])
    assert cp == bp


def test_wraps_a_multi_block_field_result_paragraphs_in_one_field_region() -> None:
    r"""
    "wraps a multi-block field result (paragraphs) in one field region"
    """
    body = (
        f'<w:p>{fld("begin")}{instr(" WIDGET ")}{fld("separate")}{txt("L1")}</w:p>'
        f'<w:p>{txt("L2")}</w:p>'
        f'<w:p>{txt("L3")}{fld("end")}</w:p>'
    )
    a = run_import(simple_docx(body)).doc
    xml = doc_xml(a)
    # Exactly one begin/separate/end pair around the three result paragraphs.
    assert len(xml.split('w:fldCharType="begin"')) - 1 == 1
    assert len(xml.split('w:fldCharType="end"')) - 1 == 1

    b = round_trip(a)
    id_ = field_defs(b)[0].id
    ps = [x for x in b.blocks if x.kind == "paragraph"]
    assert len([p for p in ps if p.field_id == id_]) == 3
    assert ["".join(r.text for r in p.runs) for p in ps] == ["L1", "L2", "L3"]
