# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic tests for numbering level overrides."""

from solidwriting.formats.docx.numbering import parse_numbering_xml


def test_numbering_override_defines_missing_levels() -> None:
    xml = """<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:abstractNum w:abstractNumId="0">
        <w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl>
        <w:lvl w:ilvl="2"><w:numFmt w:val="upperRoman"/></w:lvl>
      </w:abstractNum>
      <w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
      <w:num w:numId="2"><w:abstractNumId w:val="0"/>
        <w:lvlOverride w:ilvl="1">
          <w:startOverride w:val="7"/>
          <w:lvl w:ilvl="1"><w:start w:val="3"/><w:numFmt w:val="lowerLetter"/>
            <w:lvlText w:val="%1.%2)"/>
            <w:pPr><w:ind w:left="1440" w:hanging="360"/></w:pPr>
          </w:lvl>
        </w:lvlOverride>
        <w:lvlOverride w:ilvl="4">
          <w:lvl w:ilvl="4"><w:numFmt w:val="bullet"/><w:lvlText w:val="*"/></w:lvl>
        </w:lvlOverride>
      </w:num>
    </w:numbering>"""
    data = parse_numbering_xml(xml)
    assert data["1"].levels[1] is None
    assert len(data["1"].levels) == 3
    levels = data["2"].levels
    assert levels[1] is not None
    assert levels[1].format == "lowerLetter"
    assert levels[1].lvl_text == "%1.%2)"
    assert levels[1].start == 7
    assert levels[1].indent_left_twips == 1440
    assert levels[1].hanging_twips == 360
    assert levels[2] is not None and levels[2].format == "upperRoman"
    assert levels[3] is None
    assert levels[4] is not None and levels[4].lvl_text == "*"
