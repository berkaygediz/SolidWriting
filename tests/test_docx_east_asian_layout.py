# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""w:eastAsianLayout (warichu / tate-chu-yoko) round-trips and edits survive."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph
from solidwriting.model.ops import apply_style_patch_to_runs, insert_text_in_runs


def _runs(data: bytes):
    doc = run_import(data).doc
    return doc, next(b for b in doc.blocks if isinstance(b, Paragraph)).runs


def _part(data: bytes, name: str) -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(name).decode("utf-8")


def test_east_asian_layout_direct_run_roundtrip() -> None:
    body = (
        '<w:p><w:r><w:rPr><w:lang w:val="en-US"/>'
        '<w:eastAsianLayout w:id="7" w:combine="1" '
        'w:combineBrackets="square" w:vert="1" w:vertCompress="1"/>'
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    doc, runs = _runs(styled_docx(body))
    eal = runs[0].style.east_asian_layout
    assert eal is not None
    assert eal.id == 7
    assert eal.combine is True
    assert eal.combine_brackets == "square"
    assert eal.vert is True
    assert eal.vert_compress is True
    data = write_docx(doc).bytes
    xml = _part(data, "word/document.xml")
    expected_eal = (
        '<w:eastAsianLayout w:id="7" w:combine="1" w:combineBrackets="square" '
        'w:vert="1" w:vertCompress="1"/>'
    )
    assert expected_eal in xml
    assert xml.index("<w:lang") < xml.index("<w:eastAsianLayout")
    again, again_runs = _runs(data)
    eal2 = again_runs[0].style.east_asian_layout
    assert eal2 is not None
    assert eal2 == eal


def test_east_asian_layout_invalid_attrs_are_dropped() -> None:
    body = (
        '<w:p><w:r><w:rPr><w:eastAsianLayout w:id="2147483648" '
        'w:combine="bogus" w:combineBrackets="wide" w:vert="yes" w:vertCompress="0"/>'
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    doc, runs = _runs(styled_docx(body))
    eal = runs[0].style.east_asian_layout
    assert eal is not None
    assert eal.id is None  # i32 out-of-range
    assert eal.combine is None  # not an ST_OnOff token
    assert eal.combine_brackets is None  # not an ST_CombineBrackets token
    assert eal.vert is None  # not an ST_OnOff token
    assert eal.vert_compress is False
    data = write_docx(doc).bytes
    xml = _part(data, "word/document.xml")
    assert 'w:vertCompress="0"' in xml
    assert 'w:id=' not in xml
    assert 'w:combineBrackets=' not in xml


def test_east_asian_layout_all_invalid_treated_as_absent() -> None:
    body = (
        '<w:p><w:r><w:rPr><w:eastAsianLayout w:id="abc" w:combine="bogus" '
        'w:combineBrackets="wide" w:vert="yes" w:vertCompress="no"/>'
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    doc, runs = _runs(styled_docx(body))
    assert runs[0].style.east_asian_layout is None
    data = write_docx(doc).bytes
    xml = _part(data, "word/document.xml")
    assert "<w:eastAsianLayout" not in xml


def test_east_asian_layout_explicit_off_roundtrip() -> None:
    body = (
        '<w:p><w:r><w:rPr><w:eastAsianLayout w:vert="0" w:id="-3"/>'
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    doc, runs = _runs(styled_docx(body))
    eal = runs[0].style.east_asian_layout
    assert eal is not None
    assert eal.vert is False
    assert eal.id == -3
    data = write_docx(doc).bytes
    xml = _part(data, "word/document.xml")
    assert 'w:vert="0"' in xml
    again, again_runs = _runs(data)
    assert again_runs[0].style.east_asian_layout == eal


def test_east_asian_layout_inheritance_and_edit_boundaries() -> None:
    styles = (
        '<w:style w:type="character" w:styleId="EAL"><w:name w:val="EAL"/>'
        '<w:rPr><w:eastAsianLayout w:combineBrackets="angle" w:vertCompress/>'
        "</w:rPr></w:style>"
    )
    body = (
        '<w:p><w:r><w:rPr><w:rStyle w:val="EAL"/></w:rPr><w:t>a</w:t></w:r>'
        '<w:r><w:rPr><w:rStyle w:val="EAL"/>'
        '<w:eastAsianLayout w:combineBrackets="round"/>'
        "</w:rPr><w:t>b</w:t></w:r></w:p>"
    )
    doc, runs = _runs(styled_docx(body, styles_xml=styles_part_xml(styles)))
    first = runs[0].style.east_asian_layout
    second = runs[1].style.east_asian_layout
    assert first is not None
    assert first.combine_brackets == "angle"
    assert first.vert_compress is True
    assert second is not None
    assert second.combine_brackets == "round"
    # The direct eastAsianLayout element shadows the character style's element
    # wholesale (elements do not merge attribute-by-attribute).
    assert second.vert_compress is None
    data = write_docx(doc).bytes
    style_xml = _part(data, "word/styles.xml")
    assert 'w:combineBrackets="angle"' in style_xml
    edited = insert_text_in_runs(runs, 1, "x")
    edited = apply_style_patch_to_runs(edited, 0, 1, {"bold": True})
    assert edited[1].style.east_asian_layout is not None
    assert edited[1].style.east_asian_layout.vert_compress is True
