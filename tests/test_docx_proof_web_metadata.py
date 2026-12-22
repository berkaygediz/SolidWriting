# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Proofing and web-view run metadata survive the DOCX and editing pipelines."""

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
    para = next(b for b in doc.blocks if isinstance(b, Paragraph))
    return doc, para.runs


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name).decode("utf-8")


def test_proof_web_metadata_direct_roundtrip_and_edit_boundaries() -> None:
    body = (
        '<w:p><w:r><w:rPr><w:noProof/><w:webHidden w:val="0"/></w:rPr>'
        '<w:t>a</w:t></w:r><w:r><w:rPr><w:noProof w:val="0"/>'
        '<w:webHidden/></w:rPr><w:t>b</w:t></w:r><w:r><w:t>c</w:t></w:r></w:p>'
    )
    doc, runs = _runs(styled_docx(body, styles_xml=styles_part_xml("")))
    assert [(r.style.no_proof, r.style.web_hidden) for r in runs] == [
        (True, False), (False, True), (None, None)
    ]
    assert not runs[1].style.hidden
    edited = insert_text_in_runs(runs, 1, "x")
    edited = apply_style_patch_to_runs(edited, 0, 1, {"bold": True})
    assert [(r.style.no_proof, r.style.web_hidden) for r in edited] == [
        (True, False), (True, False), (False, True), (None, None)
    ]
    data = write_docx(doc).bytes
    xml = _part(data, "word/document.xml")
    assert '<w:noProof w:val="0"/>' in xml
    assert '<w:webHidden w:val="0"/>' in xml
    _, again = _runs(data)
    assert [(r.style.no_proof, r.style.web_hidden) for r in again] == [
        (True, False), (False, True), (None, None)
    ]


def test_proof_web_metadata_inheritance_defaults_and_false_overrides() -> None:
    defaults = (
        "<w:docDefaults><w:rPrDefault><w:rPr><w:noProof/><w:webHidden/>"
        "</w:rPr></w:rPrDefault></w:docDefaults>"
    )
    styles = (
        '<w:style w:type="paragraph" w:styleId="Base"><w:name w:val="Base"/>'
        '<w:rPr><w:noProof w:val="0"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Child"><w:name w:val="Child"/>'
        '<w:basedOn w:val="Base"/><w:rPr><w:webHidden w:val="0"/>'
        '</w:rPr></w:style>'
        '<w:style w:type="character" w:styleId="Proof"><w:name w:val="Proof"/>'
        '<w:rPr><w:noProof/></w:rPr></w:style>'
    )
    body = (
        '<w:p><w:pPr><w:pStyle w:val="Child"/></w:pPr>'
        '<w:r><w:t>a</w:t></w:r><w:r><w:rPr><w:rStyle w:val="Proof"/>'
        '</w:rPr><w:t>b</w:t></w:r><w:r><w:rPr><w:rStyle w:val="Proof"/>'
        '<w:noProof w:val="0"/><w:webHidden/></w:rPr><w:t>c</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>d</w:t></w:r></w:p>'
    )
    doc, runs = _runs(styled_docx(body, styles_xml=styles_part_xml(styles, defaults)))
    expected = [(False, False), (True, False), (False, True)]
    assert [(r.style.no_proof, r.style.web_hidden) for r in runs] == expected
    assert isinstance(doc.blocks[1], Paragraph)
    assert doc.blocks[1].runs[0].style.no_proof is True
    assert doc.blocks[1].runs[0].style.web_hidden is True
    data = write_docx(doc).bytes
    xml = _part(data, "word/styles.xml")
    assert '<w:noProof w:val="0"/>' in xml
    assert '<w:webHidden w:val="0"/>' in xml
    again, reruns = _runs(data)
    assert [(r.style.no_proof, r.style.web_hidden) for r in reruns] == expected
    assert isinstance(again.blocks[1], Paragraph)
    assert again.blocks[1].runs[0].style.no_proof is True
    assert again.blocks[1].runs[0].style.web_hidden is True
