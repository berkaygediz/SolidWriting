# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip the OOXML update-fields-on-open setting."""

import pytest
from test_docx_settings_verbatim import _package, _part

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


@pytest.mark.parametrize(("value", "expected"), [("1", True), ("0", False)])
def test_docx_update_fields_import_preservation(value: str, expected: bool) -> None:
    imported = run_import(_package(f'<w:updateFields w:val="{value}"/>'))
    assert imported.doc.update_fields_on_open is expected
    exported = write_docx(imported.doc).bytes
    assert run_import(exported).doc.update_fields_on_open is expected
    assert "<w:updateFields" in _part(exported, "word/settings.xml")


def test_docx_update_fields_explicit_override() -> None:
    imported = run_import(_package('<w:updateFields w:val="0"/>'))
    exported = write_docx(imported.doc, update_fields=True).bytes
    assert run_import(exported).doc.update_fields_on_open is True


def test_docx_update_fields_absence_preserved() -> None:
    imported = run_import(_package())
    assert imported.doc.update_fields_on_open is None
    assert "<w:updateFields" not in _part(write_docx(imported.doc).bytes, "word/settings.xml")
