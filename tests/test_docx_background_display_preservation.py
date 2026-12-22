# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve the background-display setting independently of page color."""

from dataclasses import replace

import pytest
from test_docx_settings_verbatim import _package, _part

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


@pytest.mark.parametrize(("value", "expected"), [("0", False), ("1", True)])
def test_docx_background_display_setting_preserved(value: str, expected: bool) -> None:
    imported = run_import(_package(f'<w:displayBackgroundShape w:val="{value}"/>'))
    assert imported.doc.display_background_shape is expected
    doc = replace(imported.doc, section=replace(imported.doc.section, page_color_hex="#123456"))
    exported = write_docx(doc).bytes
    assert run_import(exported).doc.display_background_shape is expected
    assert "<w:displayBackgroundShape" in _part(exported, "word/settings.xml")


def test_docx_background_display_default_for_new_page_color() -> None:
    doc = run_import(_package()).doc
    assert doc.display_background_shape is None
    doc = replace(doc, section=replace(doc.section, page_color_hex="#123456"))
    assert run_import(write_docx(doc).bytes).doc.display_background_shape is True
