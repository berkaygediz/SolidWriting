# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Malformed internal relationships must not escape the package root."""

from io import BytesIO
from zipfile import ZipFile

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.relationships import parse_relationships


def test_relationship_rejects_root_escape() -> None:
    xml = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
      <Relationship Id="bad" Type="type" Target="../../outside.xml"/>
      <Relationship Id="rooted" Type="type" Target="/../outside.xml"/>
      <Relationship Id="good" Type="type" Target="../styles.xml"/>
      <Relationship Id="external" Type="type" Target="../../outside.xml" TargetMode="External"/>
    </Relationships>"""
    rels = parse_relationships(xml, "word/document.xml")
    assert set(rels) == {"good", "external"}
    assert rels["good"].target == "styles.xml"
    assert rels["external"].target == "../../outside.xml"
    assert rels["external"].external
    root_rels = parse_relationships(xml, "")
    assert set(root_rels) == {"external"}


def test_import_ignores_escaping_relationship() -> None:
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>hello</w:t></w:r></w:p></w:body></w:document>",
        )
        archive.writestr(
            "word/_rels/document.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="bad" Type="type" Target="../../outside.xml"/>'
            "</Relationships>",
        )
    assert run_import(data.getvalue()).doc is not None
