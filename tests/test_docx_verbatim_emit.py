# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Byte-level verbatim round-trip for tracked-change and settings subtrees.

``stringify_verbatim`` exists so OOXML sees the exact bytes of a tracked-format
revision subtree (``w:pPrChange`` / ``w:rPrChange`` / ``w:tblPrChange`` /
``w:rPrChange`` / ``w:numberingChange``) and ``w:documentProtection`` on a
load/save cycle. The owned core never trims text children or attribute values,
always uses double-quoted attributes, and leaves processing instruction content
untouched. Comments (element nodes whose tag starts with ``!``) are dropped.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx
from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def node(
    tag: str,
    attributes: dict[str, str] | None = None,
    children: tuple[XmlNode | str, ...] = (),
) -> XmlNode:
    return XmlNode(tag, attributes or {}, children)


def test_text_children_keep_edge_whitespace() -> None:
    tree = node("w:t", {"xml:space": "preserve"}, ("  alpha  ",))
    assert stringify_verbatim(tree) == '<w:t xml:space="preserve">  alpha  </w:t>'


def test_whitespace_only_text_children_are_kept() -> None:
    tree = node("w:p", {}, ("   ", node("w:r", {}, ("x",)), "\n  "))
    assert stringify_verbatim(tree) == "<w:p>   <w:r>x</w:r>\n  </w:p>"


def test_attribute_values_keep_edge_whitespace() -> None:
    tree = node("w:ins", {"w:author": " Ada & Co ", "w:id": "7"})
    out = stringify_verbatim(tree)
    assert out == '<w:ins w:author=" Ada &amp; Co " w:id="7"></w:ins>'


def test_attribute_with_double_quote_is_encoded_not_requoted() -> None:
    tree = node("w:x", {"w:quote": 'a "quoted" value'})
    assert stringify_verbatim(tree) == '<w:x w:quote="a &quot;quoted&quot; value"></w:x>'


def test_valueless_attribute_round_trips_as_empty_string() -> None:
    # The owned core stores a valueless attribute as "" and always emits the
    # double-quoted form; there is no bare-attribute syntax by design.
    tree = node("w:x", {"w:standalone": ""})
    assert stringify_verbatim(tree) == '<w:x w:standalone=""></w:x>'


def test_attribute_ampersand_is_encoded_once() -> None:
    tree = node("w:x", {"w:author": "Ada & Co"})
    assert stringify_verbatim(tree) == '<w:x w:author="Ada &amp; Co"></w:x>'


def test_unknown_entity_reference_is_reEncoded_as_ampersand_entity() -> None:
    # The strict parser keeps unknown refs verbatim; re-encoding for export is
    # the correct fixed point (parse -> "&unknown;" -> emit "&amp;unknown;").
    tree = node("w:x", {"w:unknown": "&unknown;"})
    assert stringify_verbatim(tree) == '<w:x w:unknown="&amp;unknown;"></w:x>'


def test_processing_instruction_content_is_untouched() -> None:
    tree = node(
        "?xml",
        {"version": "1.0", "encoding": "UTF-8", "standalone": "yes"},
        ("  spaced content  ",),
    )
    assert (
        stringify_verbatim(tree)
        == '<?xml version="1.0" encoding="UTF-8" standalone="yes"   spaced content  ?>'
    )


def test_comment_nodes_are_dropped() -> None:
    tree = node("w:p", {}, (node("!--", {}, ("note",)), node("w:r", {}, ("x",))))
    assert stringify_verbatim(tree) == "<w:p><w:r>x</w:r></w:p>"


def hand_written(body: str) -> bytes:
    """A minimal package: Content_Types + document.xml."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    return make_docx(parts)


def read_part(result_bytes: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return zf.read(name).decode("utf-8")


def test_pPrChange_round_trip_preserves_edge_whitespace_and_entities() -> None:
    body = (
        "<w:p><w:pPr>"
        '<w:pStyle w:val="Normal"/>'
        '<w:pPrChange w:id="10" w:author=" Ada &amp; Co " w:date="2024-05-06T07:08:09Z">'
        '<w:pPr><w:jc w:val="center"/></w:pPr>'
        "</w:pPrChange>"
        "</w:pPr>"
        "<w:r><w:t>alpha</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    change_first = imported.doc.blocks[0].style.para_change_xml
    assert change_first is not None
    assert 'w:author=" Ada &amp; Co "' in change_first

    again = run_import(write_docx(imported.doc).bytes)
    change_second = again.doc.blocks[0].style.para_change_xml
    assert change_second == change_first


def test_document_protection_round_trip_keeps_verbatim_subtree() -> None:
    body = (
        "<w:p><w:pPr/><w:r><w:t>alpha</w:t></w:r></w:p>"
    )
    doc = run_import(hand_written(body)).doc
    protection = (
        '<w:documentProtection w:edit="forms" w:enforcement="1" '
        'w:cryptSpinCount="100000"/>'
    )
    object.__setattr__(doc, "document_protection_xml", protection)
    xml = read_part(write_docx(doc).bytes, "word/settings.xml")
    assert protection in xml
