# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Japanese ruby (furigana) is kept verbatim and re-emitted on export.

The annotation does not render in the layout engine yet; the subtree round-trips
as an island Run carrying CharStyle.ruby_xml. See tests/test_docx_ruby_island.py
for the round-trip shape; this test pins the import-side contract only.
"""

from __future__ import annotations

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import

_RUBY = (
    "<w:ruby>"
    '<w:rubyPr><w:rubyAlign w:val="center"/></w:rubyPr>'
    "<w:rubyBase><w:r><w:t>日</w:t></w:r></w:rubyBase>"
    "<w:rt><w:r><w:t>にち</w:t></w:r></w:rt>"
    "</w:ruby>"
)


def test_ruby_annotations_round_trip_verbatim_with_a_warning() -> None:
    raw = simple_docx(
        f"<w:p><w:r><w:t>before </w:t></w:r>{_RUBY}<w:r><w:t> after</w:t></w:r></w:p>"
    )
    result = run_import(raw)
    doc = result.doc

    warning_codes = {w.code for w in result.warnings}
    assert "ruby-kept" in warning_codes
    assert "ruby-dropped" not in warning_codes

    ruby_runs = [
        r
        for p in doc.blocks
        if hasattr(p, "runs")
        for r in p.runs
        if r.style.ruby_xml is not None
    ]
    assert len(ruby_runs) == 1
    island = ruby_runs[0].style.ruby_xml or ""
    assert "日" in island
    assert "にち" in island
