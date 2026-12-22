# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression coverage for the legacy paragraph spacing compatibility flag."""

from dataclasses import replace

import pytest
from test_docx_settings_verbatim import _package, _part
from test_engine import doc_of, must_placed, para

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine


@pytest.mark.parametrize(("token", "expected"), [("", True), (' w:val="0"', False)])
def test_compat_html_spacing_flag_round_trip(token: str, expected: bool) -> None:
    data = _package(f"<w:compat><w:doNotUseHTMLParagraphAutoSpacing{token}/></w:compat>")
    doc = run_import(data).doc
    assert doc.compat_do_not_use_html_paragraph_auto_spacing is expected
    exported = write_docx(doc).bytes
    assert "w:doNotUseHTMLParagraphAutoSpacing" in _part(exported, "word/settings.xml")
    assert run_import(exported).doc.compat_do_not_use_html_paragraph_auto_spacing is expected


def test_compat_html_spacing_flag_invalidates_reused_flow() -> None:
    first = para("first", {"space_after_px": 8})
    second = para("second", {"space_before_px": 8})
    doc = doc_of(first, second)
    engine = create_layout_engine()
    plain = engine.layout(doc)
    enabled_doc = replace(doc, compat_do_not_use_html_paragraph_auto_spacing=True)
    enabled = engine.layout(enabled_doc)
    fresh = create_layout_engine().layout(enabled_doc)
    plain_y = must_placed(plain, second.id).pb.y
    enabled_y = must_placed(enabled, second.id).pb.y
    assert enabled_y == pytest.approx(plain_y + 8)
    assert enabled_y == pytest.approx(must_placed(fresh, second.id).pb.y)
    disabled = engine.layout(doc)
    assert must_placed(disabled, second.id).pb.y == pytest.approx(plain_y)


def test_compat_html_spacing_contextual_spacing_still_suppressed() -> None:
    style = {
        "space_before_px": 8,
        "space_after_px": 8,
        "contextual_spacing": True,
        "named_style": "Body",
    }
    first = para("first", style)
    second = para("second", style)
    doc = doc_of(first, second)
    engine = create_layout_engine()
    plain = engine.layout(doc)
    enabled = engine.layout(replace(doc, compat_do_not_use_html_paragraph_auto_spacing=True))
    assert must_placed(enabled, second.id).pb.y == pytest.approx(must_placed(plain, second.id).pb.y)


def test_compat_html_spacing_page_break_suppresses_space_before() -> None:
    first = para("first", {"space_after_px": 8})
    second = para("second", {"space_before_px": 8, "page_break_before": True})
    doc = doc_of(first, second)
    plain = create_layout_engine().layout(doc)
    enabled = create_layout_engine().layout(
        replace(doc, compat_do_not_use_html_paragraph_auto_spacing=True)
    )
    assert must_placed(enabled, second.id).pb.y == pytest.approx(must_placed(plain, second.id).pb.y)
