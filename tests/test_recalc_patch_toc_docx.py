# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for patch-in-place TOC recalc.

No Qt, no I/O (the .docx bytes are an in-memory zip)."""

from __future__ import annotations

import pytest
from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.recalc.patch_toc_docx import patch_toc_from_layout, patch_toc_page_numbers
from solidwriting.formats.recalc.zip_sync import unzip_sync
from solidwriting.model.document import Paragraph
from solidwriting.model.text import text_of_runs


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    install_measure_host()


def toc_docx(cached: str) -> bytes:
    r"""
    A TOC entry (nested HYPERLINK + PAGEREF) whose cached page number is
    ``cached``, plus a heading carrying the _Toc1 bookmark.
    """
    return simple_docx(
        "<w:p>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> HYPERLINK \\l "_Toc1" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Chapter One</w:t></w:r><w:r><w:tab/></w:r>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> PAGEREF _Toc1 \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        + cached
        + '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:p>"
        '<w:p><w:bookmarkStart w:id="1" w:name="_Toc1"/>'
        "<w:r><w:t>Chapter One</w:t></w:r>"
        '<w:bookmarkEnd w:id="1"/></w:p>'
    )


def doc_xml(docx_bytes: bytes) -> str:
    """
    (the decoded ``word/document.xml`` part).
    """
    return unzip_sync(docx_bytes)["word/document.xml"].decode("utf-8")


def entry_text(docx_bytes: bytes) -> str:
    block = run_import(docx_bytes).doc.blocks[0]
    assert isinstance(block, Paragraph)
    return text_of_runs(block.runs)


# ---------------------------------------------------------------------------


def test_rewrites_a_stale_cached_pageref_number_to_the_mapped_page() -> None:
    """
    "rewrites a stale cached PAGEREF number to the mapped page"
    """
    out = patch_toc_page_numbers(toc_docx("<w:r><w:t>9</w:t></w:r>"), {"_Toc1": "5"})
    assert out.changed == 1
    assert out.skipped == 0
    assert entry_text(out.bytes) == "Chapter One\t5"


def test_leaves_a_non_arabic_roman_cached_value_untouched_and_counts_it_skipped() -> None:
    """
    "leaves a non-arabic (roman) cached value untouched and counts it skipped"
    """
    out = patch_toc_page_numbers(toc_docx("<w:r><w:t>iv</w:t></w:r>"), {"_Toc1": "5"})
    assert out.changed == 0
    assert out.skipped == 1
    assert "<w:t>iv</w:t>" in doc_xml(out.bytes)


def test_handles_a_page_number_split_across_runs_sets_first_blanks_the_rest() -> None:
    """
    "handles a page number split across runs (sets first, blanks the rest)"
    """
    out = patch_toc_page_numbers(
        toc_docx("<w:r><w:t>1</w:t></w:r><w:r><w:t>2</w:t></w:r>"), {"_Toc1": "7"}
    )
    assert out.changed == 1
    assert entry_text(out.bytes) == "Chapter One\t7"


def test_is_a_no_op_when_the_number_is_already_current() -> None:
    """
    "is a no-op when the number is already current"
    """
    out = patch_toc_page_numbers(toc_docx("<w:r><w:t>5</w:t></w:r>"), {"_Toc1": "5"})
    assert out.changed == 0


def test_preserves_other_parts_byte_for_byte() -> None:
    """
    "preserves other parts byte-for-byte"
    """
    src = toc_docx("<w:r><w:t>9</w:t></w:r>")
    out = patch_toc_page_numbers(src, {"_Toc1": "5"})
    before = unzip_sync(src)
    after = unzip_sync(out.bytes)
    assert after["[Content_Types].xml"] == before["[Content_Types].xml"]


# ---------------------------------------------------------------------------


def test_computes_the_page_from_layout_and_patches_it_heading_on_page_1() -> None:
    """
    "computes the page from layout and patches it (heading on page 1)"
    """
    src = toc_docx("<w:r><w:t>9</w:t></w:r>")
    out = patch_toc_from_layout(src, run_import(src).doc)
    assert out.changed == 1
    assert entry_text(out.bytes) == "Chapter One\t1"
