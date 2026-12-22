# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The standard text-relative table anchor survives DOCX round-trip."""

from test_docx_rt_table_float import SECTION, exported_xml, float_table, round_trip, table_of

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Document


def test_float_text_anchor_ooxml_roundtrip() -> None:
    result = run_import(float_table('<w:tblpPr w:horzAnchor="text" w:tblpXSpec="inside"/>'))
    table = table_of(result.doc)
    assert table.float_props is not None
    assert table.float_props.horz_anchor == "text"
    assert not any(warning.code == "tblppr-attr-dropped" for warning in result.warnings)
    doc = Document(section=SECTION, blocks=(table,))
    assert 'w:horzAnchor="text"' in exported_xml(doc)
    restored = table_of(round_trip(doc))
    assert restored.float_props == table.float_props
