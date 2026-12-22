# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve attribute and mixed-content conversion in the part parser."""

from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx.xml import _parse_xml_part


def test_attribute_conversion_preserves_values() -> None:
    text = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<root empty="" escaped="x&amp;y" w:name="é">'
        '<leaf/><child unknown="&unknown;">x<!--comment-->y<![CDATA[<z>]]></child>'
        '</root>'
    )
    assert _parse_xml_part(text) == [
        XmlNode("?xml", {"version": "1.0", "encoding": "utf-8"}, ()),
        XmlNode(
            "root",
            {"empty": "", "escaped": "x&y", "w:name": "é"},
            (
                XmlNode("leaf", {}, ()),
                XmlNode("child", {"unknown": "&unknown;"}, ("x", "y", "<z>")),
            ),
        ),
    ]
