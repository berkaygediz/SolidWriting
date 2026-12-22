# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bookmarks retain their paragraph offsets within inline controls."""

import pytest
from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def test_sdt_bookmark_offsets_preserved() -> None:
    body = (
        '<w:p><w:r><w:t>A</w:t></w:r><w:sdt><w:sdtPr>'
        '<w:tag w:val="control"/></w:sdtPr><w:sdtContent>'
        '<w:r><w:t>B</w:t></w:r><w:bookmarkStart w:id="7" w:name="spot"/>'
        '<w:r><w:t>C</w:t></w:r><w:bookmarkEnd w:id="7"/>'
        '</w:sdtContent></w:sdt><w:r><w:t>D</w:t></w:r></w:p>'
    )
    original = run_import(simple_docx(body)).doc
    restored = run_import(write_docx(original).bytes).doc
    bookmark = restored.bookmarks["spot"]
    assert (bookmark.start.offset, bookmark.end.offset) == (2, 3)
    assert len(restored.sdts) == 1


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("<w:bookmarkStart w:id=\"7\" w:name=\"spot\"/>", "", (0, 3)),
        ("", "<w:bookmarkEnd w:id=\"7\"/>", (1, 4)),
    ],
)
def test_sdt_nested_bookmark_crosses_control_boundary(
    start: str, end: str, expected: tuple[int, int]
) -> None:
    start_inside = "" if start else '<w:bookmarkStart w:id="7" w:name="spot"/>'
    end_inside = "" if end else '<w:bookmarkEnd w:id="7"/>'
    body = (
        f'<w:p>{start}<w:r><w:t>A</w:t></w:r><w:sdt><w:sdtPr>'
        '<w:tag w:val="outer"/></w:sdtPr><w:sdtContent>'
        f'{start_inside}<w:r><w:t>B</w:t></w:r><w:sdt><w:sdtPr>'
        '<w:tag w:val="inner"/></w:sdtPr><w:sdtContent>'
        f'<w:r><w:t>C</w:t></w:r>{end_inside}</w:sdtContent></w:sdt>'
        '</w:sdtContent></w:sdt><w:r><w:t>D</w:t></w:r>'
        f'{end}</w:p>'
    )
    original = run_import(simple_docx(body)).doc
    restored = run_import(write_docx(original).bytes).doc
    bookmark = restored.bookmarks["spot"]
    assert (bookmark.start.offset, bookmark.end.offset) == expected
    assert len(restored.sdts) == 2
