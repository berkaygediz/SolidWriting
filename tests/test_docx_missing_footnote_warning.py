# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Missing footnote bodies must not disappear without an import warning."""

import pytest
from docx_fixture import document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import


@pytest.mark.parametrize("part", [None, "empty", "other"])
def test_missing_footnote_body_warns_for_missing_part_and_id(part: str | None) -> None:
    files = {
        "word/document.xml": document_xml(
            '<w:p><w:r><w:footnoteReference w:id="2"/></w:r></w:p>'
        )
    }
    if part is not None:
        body = (
            '<w:footnote w:id="3"><w:p><w:r><w:t>other</w:t></w:r></w:p></w:footnote>'
            if part == "other"
            else ""
        )
        files["word/footnotes.xml"] = (
            '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/'
            f'wordprocessingml/2006/main">{body}</w:footnotes>'
        )
    imported = run_import(make_docx(files))
    assert any(warning.code == "footnote-missing" for warning in imported.warnings)
