# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``word/comments.xml`` round-trip: the package-side comment bodies and their
``w:commentRangeStart/End`` anchors.

The module under test closes a real data-loss gap - before it, opening a
commented OOXML file and saving it destroyed every comment silently."""

from __future__ import annotations

import io
import itertools
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    CommentDef,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition

CHAR = CharStyle(
    font_family="Times New Roman, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_n = itertools.count()


def para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc(*paragraphs: Paragraph, comments: dict[str, CommentDef] | None = None) -> Document:
    return Document(section=SECTION, blocks=tuple(paragraphs), comments=comments)


def hand_written(body: str, comments_part: str | None = None) -> bytes:
    """A minimal package: Content_Types + document.xml (+ comments when given)."""
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
    }
    if comments_part is not None:
        parts["word/comments.xml"] = comments_part
    return make_docx(parts)


def read_part(result_bytes: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return zf.read(name).decode("utf-8")


def part_names(result_bytes: bytes) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return set(zf.namelist())


COMMENTS_XML = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="{W_NS}">
  <w:comment w:id="0" w:author="Ada Lovelace" w:initials="AL" w:date="2024-05-06T07:08:09Z">
    <w:p><w:r><w:t>Looks good.</w:t></w:r></w:p>
  </w:comment>
</w:comments>"""


# ---------------------------------------------------------------------------
# Reading


def test_reads_a_comment_and_its_range_from_a_hand_written_package() -> None:
    body = (
        "<w:p><w:r><w:t>Hello </w:t></w:r>"
        '<w:commentRangeStart w:id="0"/>'
        "<w:r><w:t>world</w:t></w:r>"
        '<w:commentRangeEnd w:id="0"/>'
        '<w:r><w:commentReference w:id="0"/></w:r></w:p>'
    )
    result = run_import(hand_written(body, COMMENTS_XML)).doc
    comments = result.comments
    assert comments is not None
    only = comments["0"]
    assert only.author == "Ada Lovelace"
    assert only.initials == "AL"
    assert only.date == "2024-05-06T07:08:09Z"
    assert only.body == "Looks good."
    # Anchored: "Hello " is 6 UTF-16 units, "world" 5 more.
    assert only.start is not None and only.start.offset == 6
    assert only.end is not None and only.end.offset == 11
    assert only.start.block_id == only.end.block_id


def test_reads_a_comment_whose_producer_renames_the_namespace_prefixes() -> None:
    # OOXML makes prefixes remappable; a producer may default the w prefix away
    # entirely. Local-name matching must still see every field.
    part = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<ns0:comments xmlns:ns0="' + W_NS + '">'
        '<ns0:comment ns0:id="7" ns0:author="Grace" ns0:date="2020-01-02T00:00:00Z">'
        "<ns0:p><ns0:r><ns0:t>hi</ns0:t></ns0:r></ns0:p>"
        "</ns0:comment></ns0:comments>"
    )
    body = (
        '<w:p><w:commentRangeStart w:id="7"/><w:r><w:t>x</w:t></w:r>'
        '<w:commentRangeEnd w:id="7"/></w:p>'
    )
    result = run_import(hand_written(body, part)).doc
    assert result.comments is not None
    assert result.comments["7"].author == "Grace"
    assert result.comments["7"].date == "2020-01-02T00:00:00Z"
    assert result.comments["7"].start is not None


def test_a_malformed_comments_part_never_fails_the_import() -> None:
    body = "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
    for broken in (
        "<w:comments>",
        "",
        "not xml at all",
        "<a><b></a>",
    ):
        result = run_import(hand_written(body, broken)).doc
        assert result.comments in (None, {})


def test_an_absent_comments_part_leaves_the_model_untouched() -> None:
    body = "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
    assert run_import(hand_written(body, None)).doc.comments is None


def test_a_comment_without_anchor_markers_keeps_its_text_but_has_no_range() -> None:
    body = "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
    result = run_import(hand_written(body, COMMENTS_XML)).doc
    assert result.comments is not None
    only = result.comments["0"]
    assert only.body == "Looks good."
    assert only.start is None and only.end is None


def test_a_block_level_comment_range_marker_attaches_to_the_next_paragraph() -> None:
    # OOXML sometimes parks the markers between paragraphs rather than inside one.
    body = (
        '<w:p><w:r><w:t>first</w:t></w:r></w:p>'
        '<w:commentRangeStart w:id="0"/>'
        "<w:p><w:r><w:t>second</w:t></w:r></w:p>"
        '<w:commentRangeEnd w:id="0"/>'
    )
    result = run_import(hand_written(body, COMMENTS_XML)).doc
    assert result.comments is not None
    only = result.comments["0"]
    assert only.start is not None and only.start.offset == 0
    assert only.end is not None and only.end.offset == 0
    assert only.start.block_id == result.blocks[1].id


def test_a_multi_paragraph_comment_body_joins_on_newlines() -> None:
    part = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W_NS}">'
        '<w:comment w:id="0" w:author="Ada">'
        "<w:p><w:r><w:t>line one</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>line two</w:t></w:r></w:p>"
        "</w:comment></w:comments>"
    )
    body = '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>x</w:t></w:r></w:p>'
    result = run_import(hand_written(body, part)).doc
    assert result.comments is not None
    assert result.comments["0"].body == "line one\nline two"


def test_markup_inside_a_comment_body_is_flattened_to_text() -> None:
    part = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W_NS}">'
        '<w:comment w:id="0" w:author="Ada">'
        "<w:p><w:r><w:t>pre </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>bold</w:t></w:r>"
        "<w:r><w:tab/><w:t>post</w:t></w:r></w:p>"
        "</w:comment></w:comments>"
    )
    body = '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>x</w:t></w:r></w:p>'
    result = run_import(hand_written(body, part)).doc
    assert result.comments is not None
    assert result.comments["0"].body == "pre bold\tpost"


# ---------------------------------------------------------------------------
# Writing


def test_export_emits_the_range_anchors_and_the_reference_run() -> None:
    p = para("Hello world")
    out = write_docx(
        doc(
            p,
            comments={
                "0": CommentDef(
                    author="Ada Lovelace",
                    initials="AL",
                    date="2024-05-06T07:08:09Z",
                    body="Looks good.",
                    start=DocPosition(block_id=p.id, offset=6),
                    end=DocPosition(block_id=p.id, offset=11),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert '<w:commentRangeStart w:id="0"/>' in body_xml
    assert '<w:commentRangeEnd w:id="0"/>' in body_xml
    assert '<w:commentReference w:id="0"/>' in body_xml
    # The range sits INSIDE the paragraph, in offset order: start before end.
    assert body_xml.index("<w:commentRangeStart") < body_xml.index("<w:commentRangeEnd")


def test_export_declares_the_part_in_content_types_and_relationships() -> None:
    p = para("Hello world")
    out = write_docx(
        doc(p, comments={"0": CommentDef(author="Ada", body="Hi")})
    ).bytes
    types_xml = read_part(out, "[Content_Types].xml")
    assert "/word/comments.xml" in types_xml
    assert "wordprocessingml.comments+xml" in types_xml
    rels = read_part(out, "word/_rels/document.xml.rels")
    assert "/comments" in rels
    assert 'Target="comments.xml"' in rels
    assert "word/comments.xml" in part_names(out)


def test_an_export_without_comments_omits_the_part_entirely() -> None:
    out = write_docx(doc(para("Hello world"))).bytes
    names = part_names(out)
    assert "word/comments.xml" not in names
    assert "/word/comments.xml" not in read_part(out, "[Content_Types].xml")
    assert "/comments" not in read_part(out, "word/_rels/document.xml.rels")
    # …and nothing about the comment machinery leaked into the body either.
    assert "commentRange" not in read_part(out, "word/document.xml")


def test_optional_comment_attributes_are_only_written_when_present() -> None:
    out = write_docx(
        doc(para("Hello"), comments={"0": CommentDef(author="Ada", body="Hi")})
    ).bytes
    part = read_part(out, "word/comments.xml")
    assert 'w:author="Ada"' in part
    assert "w:initials" not in part
    assert "w:date" not in part


def test_a_multi_paragraph_comment_body_survives_the_round_trip() -> None:
    p = para("Hello world")
    original = doc(
        p,
        comments={
            "0": CommentDef(
                author="Ada",
                body="line one\nline two",
                start=DocPosition(block_id=p.id, offset=0),
                end=DocPosition(block_id=p.id, offset=5),
            )
        },
    )
    back = run_import(write_docx(original).bytes).doc
    assert back.comments is not None
    only = back.comments["0"]
    assert only.author == "Ada"
    assert only.body == "line one\nline two"
    assert only.start is not None and only.start.offset == 0
    assert only.end is not None and only.end.offset == 5


def test_round_trips_a_commented_document_end_to_end() -> None:
    first = para("Hello world")
    second = para("Second paragraph")
    original = doc(
        first,
        second,
        comments={
            "0": CommentDef(
                author="Ada Lovelace",
                initials="AL",
                date="2024-05-06T07:08:09Z",
                body="Anchor in the middle of the first line.",
                start=DocPosition(block_id=first.id, offset=6),
                end=DocPosition(block_id=first.id, offset=11),
            ),
            "1": CommentDef(
                author="Grace Hopper",
                body="Whole second paragraph.",
                start=DocPosition(block_id=second.id, offset=0),
                end=DocPosition(block_id=second.id, offset=16),
            ),
        },
    )
    back = run_import(write_docx(original).bytes).doc
    assert back.comments is not None
    assert set(back.comments) == {"0", "1"}
    zero = back.comments["0"]
    assert zero.author == "Ada Lovelace"
    assert zero.initials == "AL"
    assert zero.date == "2024-05-06T07:08:09Z"
    assert zero.body == "Anchor in the middle of the first line."
    assert zero.start is not None and zero.start.offset == 6
    assert zero.end is not None and zero.end.offset == 11
    one = back.comments["1"]
    assert one.author == "Grace Hopper"
    assert one.start is not None and one.start.offset == 0
    assert one.end is not None and one.end.offset == 16
    # Both anchors landed on the SAME paragraph pair they started on.
    assert zero.start.block_id == back.blocks[0].id
    assert one.start.block_id == back.blocks[1].id


def test_a_zero_width_comment_range_keeps_its_start_before_its_end() -> None:
    # A comment attached to an insertion point has start == end at one offset;
    # the writer must not close the range before it opens it.
    p = para("Hello")
    out = write_docx(
        doc(
            p,
            comments={
                "0": CommentDef(
                    author="Ada",
                    body="caret comment",
                    start=DocPosition(block_id=p.id, offset=5),
                    end=DocPosition(block_id=p.id, offset=5),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert body_xml.index("<w:commentRangeStart") < body_xml.index("<w:commentRangeEnd")
    back = run_import(out).doc
    assert back.comments is not None
    only = back.comments["0"]
    assert only.start is not None and only.end is not None
    assert only.start.offset == only.end.offset == 5


def test_an_endless_comment_range_degrades_to_a_point_at_its_start() -> None:
    # A package whose range never closes must not lose the comment's text.
    part = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W_NS}">'
        '<w:comment w:id="0" w:author="Ada"><w:p><w:r><w:t>open</w:t></w:r></w:p>'
        "</w:comment></w:comments>"
    )
    body = (
        "<w:p><w:r><w:t>only</w:t></w:r>"
        '<w:commentRangeStart w:id="0"/></w:p>'
        "<w:p><w:r><w:t>second</w:t></w:r></w:p>"
    )
    result = run_import(hand_written(body, part)).doc
    assert result.comments is not None
    only = result.comments["0"]
    assert only.body == "open"
    # The marker was inline, after "only" - so it anchors at offset 4.
    assert only.start is not None and only.start.offset == 4
    assert only.end == only.start
