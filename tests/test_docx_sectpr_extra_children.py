# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip tests for verbatim sectPr children with no model home.

A source DOCX can carry sectPr children the model does not interpret (``w:bidi``,
``w:rtlGutter``, ``w:noEndnote``, ``w:paperSrc``, ``w:printerSettings``). Those children would
be silently dropped on import/export. They are now captured as verbatim subtrees at import
time and re-emitted in SECTPR_ORDER position on export. No engine semantics are claimed for
them: this is capture-only fidelity.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

# Source form (self-closing, like OOXML writes it).
_TRACKED_MARKERS = (
    "<w:bidi/>",
    "<w:rtlGutter/>",
    "<w:noEndnote/>",
    '<w:paperSrc w:first="1"/>',
    '<w:printerSettings r:id="rId9"/>',
)
# ``stringify_verbatim`` expands self-closing elements into explicit
# open/close pairs, so the exported XML never carries the source's
# self-closing form. Assertions target the expanded shape.
_TRACKED_EXPANDED = (
    "<w:bidi></w:bidi>",
    "<w:rtlGutter></w:rtlGutter>",
    "<w:noEndnote></w:noEndnote>",
    '<w:paperSrc w:first="1"></w:paperSrc>',
    '<w:printerSettings r:id="rId9"></w:printerSettings>',
)


def docx_with_note_free_extra_children(inline: bool) -> bytes:
    extras = "".join(_TRACKED_MARKERS)
    if inline:
        body = (
            "<w:p><w:pPr><w:sectPr><w:type w:val=\"continuous\"/>"
            + extras
            + "<w:cols w:num=\"2\"/></w:sectPr></w:pPr></w:p>"
            "<w:p><w:r><w:t>after</w:t></w:r></w:p>"
        )
    else:
        body = (
            "<w:p><w:r><w:t>body</w:t></w:r></w:p>"
            f"<w:sectPr>{extras}<w:pgSz w:w=\"12240\" w:h=\"15840\"/></w:sectPr>"
        )
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": _empty_rels(),
        }
    )


def _empty_rels() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>'
    )


def _exported_xml(doc) -> str:
    out = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def test_body_level_extra_children_survive_the_roundtrip() -> None:
    source = docx_with_note_free_extra_children(inline=False)
    doc = run_import(source).doc
    children = doc.section.extra_children
    assert len(children) == len(_TRACKED_MARKERS)
    xml = _exported_xml(doc)
    for marker in _TRACKED_EXPANDED:
        assert marker in xml


def test_inline_section_extra_children_survive_the_roundtrip() -> None:
    source = docx_with_note_free_extra_children(inline=True)
    doc = run_import(source).doc
    patches = [
        block.style.section_break
        for block in doc.blocks
        if getattr(block.style, "section_break", None) is not None
    ]
    assert len(patches) == 1
    patch = patches[0]
    assert patch is not None
    assert patch.props.extra_children
    xml = _exported_xml(doc)
    for marker in _TRACKED_EXPANDED:
        assert marker in xml


def test_absent_extra_children_emit_nothing() -> None:
    source = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                '<w:p><w:r><w:t>plain</w:t></w:r></w:p>'
                '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
            ),
            "word/_rels/document.xml.rels": _empty_rels(),
        }
    )
    doc = run_import(source).doc
    assert doc.section.extra_children == ()
    xml = _exported_xml(doc)
    for marker in _TRACKED_EXPANDED:
        assert marker not in xml

