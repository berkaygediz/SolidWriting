# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Streaming body splitter used by the 423 MB document.xml import.

The splitter must yield every top-level ``w:body`` child verbatim while never
mistaking a ``<`` inside an attribute, a comment, a CDATA section or a
processing instruction for a tag. These are the exact failure modes a naive
``text.find("<")`` walk hits on real OOXML XML."""

from __future__ import annotations

import pytest

from solidwriting.formats.docx.xml import element_snippet, has_element, iter_body_children


def _body(inner: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{inner}</w:body></w:document>"
    )


def test_iter_body_children_yields_every_top_level_child_verbatim():
    inner = (
        '<w:p w:rsidR="00A1"/>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
        "<w:sectPr/>"
    )
    children = list(iter_body_children(_body(inner)))
    assert [tag for tag, _ in children] == ["w:p", "w:tbl", "w:sectPr"]
    assert children[0][1] == '<w:p w:rsidR="00A1"/>'
    assert children[1][1].startswith("<w:tbl>") and children[1][1].endswith("</w:tbl>")
    assert children[2][1] == "<w:sectPr/>"


def test_iter_body_children_ignores_gt_inside_an_attribute():
    raw = '<w:p w:val="a>b"><w:r><w:t>ok</w:t></w:r></w:p>'
    children = list(iter_body_children(_body(raw)))
    assert children == [("w:p", raw)]


def test_iter_body_children_nests_same_named_tags():
    raw = "<w:p><w:p><w:r><w:t>inner</w:t></w:r></w:p></w:p>"
    children = list(iter_body_children(_body(raw)))
    assert children == [("w:p", raw)]


def test_iter_body_children_skips_comments_cdata_and_processing_instructions():
    raw = (
        "<w:p>"
        "<!-- <w:p>not a tag</w:p> -->"
        "<w:t><![CDATA[<w:p>also not a tag</w:p>]]></w:t>"
        "<?pi <w:p>?>"
        "</w:p>"
    )
    children = list(iter_body_children(_body(raw)))
    assert children == [("w:p", raw)]


def test_iter_body_children_returns_empty_without_a_body():
    assert list(iter_body_children("<w:document/>")) == []


def test_iter_body_children_rejects_an_unclosed_body():
    # A truncated part must not silently import as an empty document.
    with pytest.raises(ValueError):
        list(iter_body_children("<w:document><w:body><w:p/>"))


def test_iter_body_children_rejects_an_unclosed_comment():
    with pytest.raises(ValueError):
        list(iter_body_children("<w:body><!-- never closed"))


def test_has_element_matches_the_whole_name_not_a_prefix():
    text = '<w:document><w:bodyPr/><w:body><w:p/></w:body></w:document>'
    assert has_element(text, "w:body") is True
    assert has_element(text, "w:bod") is False
    assert has_element("<w:document/>", "w:body") is False


def test_element_snippet_returns_the_first_complete_element():
    text = (
        '<w:document><w:background w:color="FFFFFF"/>'
        "<w:body><w:p/></w:body></w:document>"
    )
    assert element_snippet(text, "w:background") == '<w:background w:color="FFFFFF"/>'
    assert element_snippet(text, "w:p") == "<w:p/>"
    assert element_snippet(text, "w:missing") is None
