# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip tests for custom footnote/endnote separator pseudo-notes.

A DOCX source may carry custom ``separator`` / ``continuationSeparator``
entries (``<w:footnote w:type="separator" w:id="-1">`` ...) in ``footnotes.xml``
or ``endnotes.xml``. SolidWriting does not model their contents: import keeps
them verbatim on the document, and export re-emits them in place of the
minimal synthesized separator entries.
"""

# ruff: noqa: E501 - verbatim XML fixture literals; one attribute per line.

from __future__ import annotations

import io
import zipfile

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _pseudo_xml(kind: str, separator_text: str, continuation_text: str) -> str:
    return (
        f'<w:{kind} w:id="-1" w:type="separator"><w:p><w:r><w:t>{separator_text}</w:t></w:r></w:p></w:{kind}>'
        f'<w:{kind} w:id="0" w:type="continuationSeparator"><w:p><w:r>'
        f'<w:t>{continuation_text}</w:t></w:r></w:p></w:{kind}>'
    )


def _real_note_xml(kind: str) -> str:
    return (
        f'<w:{kind} w:id="2"><w:p><w:r><w:{kind}Ref/></w:r>'
        f"<w:r><w:t>note text</w:t></w:r></w:p></w:{kind}>"
    )


def _notes_xml(kind: str, pseudo: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<w:{kind}s xmlns:w="{W}">{pseudo}{_real_note_xml(kind)}</w:{kind}s>'
    )


def _source(kind: str, notes_xml: str, referenced: bool = True) -> bytes:
    part = f"{kind}s"
    content_types = CONTENT_TYPES_XML.replace(
        "</Types>",
        f'<Override PartName="/word/{part}.xml" '
        f'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{part}+xml"/>'
        "</Types>",
    )
    body = (
        f'<w:p><w:r><w:{kind}Reference w:id="2"/></w:r></w:p>'
        if referenced
        else '<w:p><w:r><w:t>no note references here</w:t></w:r></w:p>'
    )
    return make_docx({
        "[Content_Types].xml": content_types,
        "word/document.xml": document_xml(body),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec("rN", getattr(REL_TYPES, part), f"{part}.xml")]
        ),
        f"word/{part}.xml": notes_xml,
    })


def _part(out: bytes, kind: str) -> str:
    with zipfile.ZipFile(io.BytesIO(out)) as archive:
        return archive.read(f"word/{kind}s.xml").decode("utf-8")


def test_footnote_custom_separators_survive_the_roundtrip() -> None:
    source = _source("footnote", _notes_xml("footnote", _pseudo_xml("footnote", "-----", ".....")))
    imported = run_import(source)
    doc = imported.doc
    captured = doc.footnote_pseudo_notes_xml
    assert len(captured) == 2
    assert '<w:footnote w:id="-1" w:type="separator"><w:p><w:r><w:t>-----</w:t></w:r></w:p></w:footnote>' == captured[0]
    assert (
        '<w:footnote w:id="0" w:type="continuationSeparator">'
        '<w:p><w:r><w:t>.....</w:t></w:r></w:p></w:footnote>'
    ) == captured[1]
    exported = write_docx(doc).bytes
    notes = _part(exported, "footnote")
    assert '<w:t>-----</w:t>' in notes
    assert '<w:t>.....</w:t>' in notes
    again = run_import(exported)
    assert again.doc.footnote_pseudo_notes_xml == captured
    assert _part(write_docx(again.doc).bytes, "footnote") == notes


def test_endnote_custom_separators_survive_the_roundtrip() -> None:
    source = _source("endnote", _notes_xml("endnote", _pseudo_xml("endnote", "-----", ".....")))
    imported = run_import(source)
    doc = imported.doc
    captured = doc.endnote_pseudo_notes_xml
    assert len(captured) == 2
    assert '<w:endnote w:id="-1" w:type="separator"><w:p><w:r><w:t>-----</w:t></w:r></w:p></w:endnote>' == captured[0]
    assert (
        '<w:endnote w:id="0" w:type="continuationSeparator">'
        '<w:p><w:r><w:t>.....</w:t></w:r></w:p></w:endnote>'
    ) == captured[1]
    exported = write_docx(doc).bytes
    notes = _part(exported, "endnote")
    assert '<w:t>-----</w:t>' in notes
    assert '<w:t>.....</w:t>' in notes
    again = run_import(exported)
    assert again.doc.endnote_pseudo_notes_xml == captured
    assert _part(write_docx(again.doc).bytes, "endnote") == notes


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_without_custom_pseudo_notes_the_synthesized_pair_is_kept(kind: str) -> None:
    source = _source(kind, _notes_xml(kind, ""))
    doc = run_import(source).doc
    assert getattr(doc, f"{kind}_pseudo_notes_xml") == ()
    notes = _part(write_docx(doc).bytes, kind)
    assert (
        f'<w:{kind} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:{kind}>'
        in notes
    )
    assert (
        f'<w:{kind} w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:{kind}>'
        in notes
    )


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_captured_pseudo_notes_appear_exactly_once(kind: str) -> None:
    source = _source(kind, _notes_xml(kind, _pseudo_xml(kind, "-----", ".....")))
    doc = run_import(source).doc
    notes = _part(write_docx(doc).bytes, kind)
    # w:id="-1" and w:id="0" each appear exactly once (the verbatim entries),
    # and the synthesized pair is not duplicated on top of them.
    assert notes.count('w:id="-1"') == 1
    assert notes.count('w:id="0"') == 1
    assert notes.count(f"<w:{kind} ") == 3
    assert "<w:separator/>" not in notes
    assert "<w:continuationSeparator/>" not in notes


def test_custom_pseudo_notes_without_note_references_still_write_the_part() -> None:
    source = _source(
        "footnote",
        _notes_xml("footnote", _pseudo_xml("footnote", "-----", ".....")),
        referenced=False,
    )
    doc = run_import(source).doc
    assert doc.footnotes is None
    assert len(doc.footnote_pseudo_notes_xml) == 2
    out = write_docx(doc).bytes
    with zipfile.ZipFile(io.BytesIO(out)) as archive:
        assert "word/footnotes.xml" in archive.namelist()
        notes = archive.read("word/footnotes.xml").decode("utf-8")
    assert '<w:t>-----</w:t>' in notes
    assert notes.count('w:id="-1"') == 1
