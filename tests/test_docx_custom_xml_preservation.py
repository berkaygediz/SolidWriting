# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip supported custom XML package parts and their relationships."""

import io
import json
import zipfile
from dataclasses import replace

from docx_fixture import CONTENT_TYPES_XML, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.merge import merge_documents
from solidwriting.model.persist_serialize import from_json, to_json

CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"
PROPS_CT = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"


def _package(value: str = "one", target: str = "itemProps1.xml") -> bytes:
    types = CONTENT_TYPES_XML.replace(
        "</Types>",
        f'<Override PartName="/customXml/itemProps1.xml" ContentType="{PROPS_CT}"/></Types>',
    )
    return make_docx({
        "[Content_Types].xml": types,
        "word/document.xml": document_xml("<w:p><w:r><w:t>Text</w:t></w:r></w:p>"),
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("custom", CUSTOM, "../customXml/item1.xml")
        ]),
        "customXml/item1.xml": f"<data>{value}</data>",
        "customXml/itemProps1.xml": "<properties/>",
        "customXml/_rels/item1.xml.rels": rels_xml([RelSpec("prop", PROPS, target)]),
    })


def test_custom_xml_package_graph_roundtrip() -> None:
    source = _package()
    result = run_import(source)
    assert "custom-xml-part-dropped" not in {w.code for w in result.warnings}
    output = write_docx(result.doc)
    assert "custom-xml-part-dropped" not in {w.code for w in output.warnings}
    with zipfile.ZipFile(io.BytesIO(source)) as original, zipfile.ZipFile(
        io.BytesIO(output.bytes)
    ) as saved:
        for name in original.namelist():
            if name.startswith("customXml/"):
                assert saved.read(name) == original.read(name)
        assert PROPS_CT.encode() in saved.read("[Content_Types].xml")
        assert CUSTOM.encode() in saved.read("word/_rels/document.xml.rels")
    reopened = run_import(output.bytes)
    assert reopened.doc.custom_xml_parts == result.doc.custom_xml_parts
    assert reopened.doc.custom_xml_roots == result.doc.custom_xml_roots


def test_custom_xml_graph_snapshot_and_merge() -> None:
    doc = run_import(_package()).doc
    restored = from_json(json.loads(json.dumps(to_json(doc)))).doc
    assert restored.custom_xml_parts == doc.custom_xml_parts
    assert restored.custom_xml_roots == doc.custom_xml_roots
    merged = merge_documents(doc, restored)
    assert merged.doc.custom_xml_parts == doc.custom_xml_parts
    assert not any(w.code == "custom-xml-source-dropped" for w in merged.warnings)
    conflict = merge_documents(doc, run_import(_package("other")).doc)
    assert conflict.doc.custom_xml_parts == doc.custom_xml_parts
    assert any(w.code == "custom-xml-source-dropped" for w in conflict.warnings)


def test_custom_xml_unsafe_graph_warns() -> None:
    result = run_import(_package(target="../../word/document.xml"))
    assert any(w.code == "custom-xml-part-dropped" for w in result.warnings)
    assert not result.doc.custom_xml_parts
    doc = run_import(_package()).doc
    invalid = replace(doc, custom_xml_roots=((CUSTOM, "word/document.xml"),))
    output = write_docx(invalid)
    assert any(w.code == "custom-xml-part-dropped" for w in output.warnings)
