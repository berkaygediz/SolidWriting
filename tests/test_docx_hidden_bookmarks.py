# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""OOXML's own bookmarks are imported and filtered at display time.

solidwriting would drop ``_GoBack`` and ``_Toc_Placeholder`` at PARSE time
(``document_parser.BOOKMARK_IGNORE``), so they were silently lost on every OOXML
round trip and no "Hidden bookmarks" control could ever show them.  They are
now imported and filtered by the Marks list instead."""

from __future__ import annotations

import zipfile
from io import BytesIO

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    BookmarkRange,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition
from solidwriting.ui.editor_panes import (
    is_hidden_bookmark,
    sorted_bookmark_names,
    visible_bookmark_names,
)

SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
)
PSTYLE = ParaStyle("left", 1.5, 0.0, 0.0, 0.0, 0.0)
CSTYLE = CharStyle("Times New Roman", 16.0, False, False, False, False, "#000000")


def para(block_id: str, text: str) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=[Run(text=text, style=CSTYLE)],
        style=PSTYLE,
    )


def exported(doc: Document) -> str:
    with zipfile.ZipFile(BytesIO(write_docx(doc).bytes)) as z:
        return z.read("word/document.xml").decode("utf-8")


# ---------------------------------------------------------------------------
# 1. OOXML's scratch bookmarks reach the model and come back out
# ---------------------------------------------------------------------------


def test_underscore_prefixed_bookmarks_are_word_s_own_so_they_are_recognised() -> None:
    assert is_hidden_bookmark("_GoBack") is True
    assert is_hidden_bookmark("_Toc_Placeholder") is True
    assert is_hidden_bookmark("Introduction") is False
    assert is_hidden_bookmark("Intro_2") is False  # only a LEADING underscore


def test_a_file_carrying_word_s_scratch_bookmark_keeps_it() -> None:
    """Regression: BOOKMARK_IGNORE would drop it on the way in."""
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                "<w:p>"
                '<w:bookmarkStart w:id="0" w:name="_GoBack"/>'
                "<w:r><w:t>alpha</w:t></w:r>"
                '<w:bookmarkEnd w:id="0"/>'
                "</w:p>"
                + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
            ),
        }
    )
    doc = run_import(data).doc
    assert "_GoBack" in (doc.bookmarks or {})

    xml = exported(doc)
    assert 'w:name="_GoBack"' in xml  # and it comes back OUT of the file


def test_the_marks_list_hides_word_s_own_bookmarks_until_they_are_asked_for() -> None:
    doc = Document(
        section=SECTION,
        blocks=(para("p0", "alpha"), para("p1", "beta")),
        bookmarks={
            "Introduction": BookmarkRange(
                start=DocPosition("p0", 0), end=DocPosition("p0", 4)
            ),
            "_GoBack": BookmarkRange(start=DocPosition("p1", 0), end=DocPosition("p1", 0)),
        },
    )
    assert sorted_bookmark_names(doc) == ["Introduction", "_GoBack"]  # still listed
    assert visible_bookmark_names(doc) == ["Introduction"]  # not drawn
    assert visible_bookmark_names(doc, hidden=True) == ["Introduction", "_GoBack"]


# ---------------------------------------------------------------------------
# 2. Sort by Name or Location
# ---------------------------------------------------------------------------


def test_sorting_by_location_walks_the_document_not_the_alphabet() -> None:
    """The dialog's "Sort by Name or Location" pair."""
    doc = Document(
        section=SECTION,
        blocks=(para("p0", "alpha"), para("p1", "beta")),
        bookmarks={
            # Alphabetically Beta < Zulu; in document order Zulu comes first.
            "Zulu": BookmarkRange(start=DocPosition("p0", 0), end=DocPosition("p0", 1)),
            "Beta": BookmarkRange(start=DocPosition("p1", 0), end=DocPosition("p1", 1)),
        },
    )
    assert sorted_bookmark_names(doc) == ["Beta", "Zulu"]
    assert sorted_bookmark_names(doc, by_location=True) == ["Zulu", "Beta"]


def test_sorting_by_location_puts_a_marker_it_cannot_place_last() -> None:
    doc = Document(
        section=SECTION,
        blocks=(para("p0", "alpha"),),
        bookmarks={
            "Lost": BookmarkRange(start=DocPosition("nope", 0), end=DocPosition("nope", 1)),
            "Here": BookmarkRange(start=DocPosition("p0", 0), end=DocPosition("p0", 1)),
        },
    )
    assert sorted_bookmark_names(doc, by_location=True) == ["Here", "Lost"]
