# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Comment ranges keep their offsets inside inline content controls."""

from test_docx_comments import COMMENTS_XML, hand_written

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def test_sdt_comment_range_offsets_preserved() -> None:
    body = (
        '<w:p><w:r><w:t>A</w:t></w:r><w:sdt><w:sdtPr>'
        '<w:tag w:val="control"/></w:sdtPr><w:sdtContent>'
        '<w:r><w:t>B</w:t></w:r><w:commentRangeStart w:id="0"/>'
        '<w:r><w:t>C</w:t></w:r><w:commentRangeEnd w:id="0"/>'
        '<w:r><w:commentReference w:id="0"/></w:r>'
        '</w:sdtContent></w:sdt><w:r><w:t>D</w:t></w:r></w:p>'
    )
    original = run_import(hand_written(body, COMMENTS_XML)).doc
    restored = run_import(write_docx(original).bytes).doc
    comment = restored.comments["0"]
    assert comment.start is not None and comment.end is not None
    assert (comment.start.offset, comment.end.offset) == (2, 3)
    assert comment.body == "Looks good."
