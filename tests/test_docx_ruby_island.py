# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Japanese/Chinese ruby (w:ruby) is kept verbatim — see tests/test_docx_ruby_island.py."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_RUBY = (
    "<w:ruby>"
    '<w:rubyPr><w:rubyAlign w:val="center"/></w:rubyPr>'
    "<w:rubyBase><w:r><w:t>日</w:t></w:r></w:rubyBase>"
    "<w:rt><w:r><w:t>にち</w:t></w:r></w:rt>"
    "</w:ruby>"
)


def test_ruby_island_round_trips_verbatim() -> None:
    raw = simple_docx(
        f"<w:p><w:r><w:t>before </w:t></w:r>{_RUBY}<w:r><w:t> after</w:t></w:r></w:p>"
    )
    result = run_import(raw)

    warning_codes = {w.code for w in result.warnings}
    assert "ruby-kept" in warning_codes
    assert "ruby-dropped" not in warning_codes

    ruby_runs = [
        r
        for p in result.doc.blocks
        if hasattr(p, "runs")
        for r in p.runs
        if r.style.ruby_xml is not None
    ]
    assert len(ruby_runs) == 1
    xml_island = ruby_runs[0].style.ruby_xml or ""
    assert "<w:ruby>" in xml_island
    assert "<w:rubyBase>" in xml_island
    assert "<w:rt>" in xml_island
    assert "日" in xml_island
    assert "にち" in xml_island

    out = write_docx(result.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        document = zf.read("word/document.xml").decode("utf-8")
    assert "<w:ruby>" in document
    assert "<w:rubyBase>" in document
    assert "にち" in document


def test_ruby_free_output_is_unchanged() -> None:
    raw = simple_docx("<w:p><w:r><w:t>plain</w:t></w:r></w:p>")
    result = run_import(raw)
    assert "ruby-kept" not in {w.code for w in result.warnings}
    out = write_docx(result.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        document = zf.read("word/document.xml").decode("utf-8")
    assert "ruby" not in document
