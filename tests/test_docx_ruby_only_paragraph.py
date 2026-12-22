# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Ruby-only paragraphs retain their XML on export."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def test_ruby_only_paragraph_survives_docx_round_trip() -> None:
    ruby = (
        "<w:ruby><w:rubyPr/><w:rt><w:r><w:t>reading</w:t></w:r></w:rt>"
        "<w:rubyBase><w:r><w:t>base</w:t></w:r></w:rubyBase></w:ruby>"
    )
    doc = run_import(simple_docx(f"<w:p>{ruby}</w:p>")).doc
    output = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(output.bytes)) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    assert document.count("<w:ruby>") == 1
    assert "<w:rubyBase>" in document
    assert "reading" in document
    reopened = run_import(output.bytes).doc
    assert sum(
        run.style.ruby_xml is not None
        for block in reopened.blocks
        if block.kind == "paragraph"
        for run in block.runs
    ) == 1
