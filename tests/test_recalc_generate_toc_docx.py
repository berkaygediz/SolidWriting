# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for recalc generate TOC DOCX.

Measurement: ``install_measure_host()`` via the module-scoped fixture.

No Qt, no I/O (the .docx bytes are an in-memory zip)."""

from __future__ import annotations

import re

import pytest
from docx_fixture import simple_docx

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.recalc.generate_toc_docx import generate_toc_in_docx
from solidwriting.formats.recalc.zip_sync import unzip_sync


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


def heading(name: str, text: str, break_before: bool = False) -> str:
    id = re.sub(r"[^0-9]", "", name) or "1"  # unique per _TocN  (``re.sub(r"\D", "", ...)``)
    br = "<w:pageBreakBefore/>" if break_before else ""
    return (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:outlineLvl w:val="0"/>'
        + br
        + "</w:pPr>"
        + f'<w:bookmarkStart w:id="{id}" w:name="{name}"/>'
        + f"<w:r><w:t>{text}</w:t></w:r>"
        + f'<w:bookmarkEnd w:id="{id}"/></w:p>'
    )


def empty_toc_docx(instr: str = ' TOC \\o "1-3" \\h \\z \\u ') -> bytes:
    """Empty TOC field + two bookmarked headings, the 2nd forced onto page 2."""
    toc_field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText xml:space="preserve">{instr}</w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Press F9</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    return simple_docx(
        toc_field + heading("_Toc1", "Chapter One") + heading("_Toc2", "Chapter Two", True)
    )


def cached_num(xml: str, anchor: str) -> str | None:
    """Return the page number cached after the PAGEREF field, or ``None``."""
    i = xml.find(f"PAGEREF {anchor}")
    if i < 0:
        return None
    m = re.search(r"<w:t[^>]*>([0-9]+)</w:t>", xml[i:])
    return m.group(1) if m is not None else None


def document_xml_of(docx_bytes: bytes) -> str:
    return unzip_sync(docx_bytes)["word/document.xml"].decode("utf-8")


# ---------------------------------------------------------------------------


def test_generates_entries_with_correct_page_numbers_hyperlinks_and_a_leader() -> None:
    """generates entries with correct page numbers, hyperlinks, and a leader"""
    src = empty_toc_docx()
    out = generate_toc_in_docx(src)
    assert out.generated == 2
    assert out.headings == 2
    assert out.bookmarks_synthesized == 0  # headings already had _Toc bookmarks

    xml = document_xml_of(out.bytes)
    assert re.search(r"<w:instrText[^>]*>\s*TOC\b", xml) is not None  # TOC field preserved
    assert "PAGEREF _Toc1" in xml
    assert "PAGEREF _Toc2" in xml
    assert 'w:anchor="_Toc1"' in xml  # \h hyperlink
    assert 'w:leader="dot"' in xml  # dot leader tab stop

    # Cached PAGEREF numbers are the real pages (Chapter Two forced to page 2).
    assert cached_num(xml, "_Toc1") == "1"
    assert cached_num(xml, "_Toc2") == "2"


def test_is_drift_free_idempotent_re_running_yields_the_same_pages() -> None:
    """is drift-free / idempotent: re-running yields the same pages"""
    once = generate_toc_in_docx(empty_toc_docx()).bytes
    twice = generate_toc_in_docx(once)
    assert twice.generated == 2
    xml = document_xml_of(twice.bytes)
    assert cached_num(xml, "_Toc1") == "1"
    assert cached_num(xml, "_Toc2") == "2"


def test_honors_n_omit_page_numbers_no_pageref_for_the_hidden_level() -> None:
    """honors \n (omit page numbers) - no PAGEREF for the hidden level"""
    out = generate_toc_in_docx(empty_toc_docx(' TOC \\o "1-3" \\h \\n "1-3" '))
    xml = document_xml_of(out.bytes)
    assert "PAGEREF" not in xml
    assert out.generated == 2


def test_returns_the_doc_unchanged_when_there_is_no_toc_field() -> None:
    """returns the doc unchanged when there is no TOC field"""
    src = simple_docx("<w:p><w:r><w:t>no toc here</w:t></w:r></w:p>")
    out = generate_toc_in_docx(src)
    assert out.generated == 0
    assert out.headings == 0


def test_synthesizes_and_injects_a_bookmark_for_a_heading_that_lacks_one() -> None:
    """synthesizes + injects a bookmark for a heading that lacks one"""
    toc_field = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    no_bm_heading = (
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:outlineLvl w:val="0"/></w:pPr>'
        "<w:r><w:t>Lonely Heading</w:t></w:r></w:p>"
    )
    out = generate_toc_in_docx(simple_docx(toc_field + no_bm_heading))
    assert out.generated == 1
    assert out.bookmarks_synthesized == 1
    xml = document_xml_of(out.bytes)
    assert re.search(r'<w:bookmarkStart[^>]*w:name="_SwToc0"', xml) is not None
    assert "PAGEREF _SwToc0" in xml
