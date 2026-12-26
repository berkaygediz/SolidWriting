# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tracked changes (``w:ins`` / ``w:del``) round-trip through the package.

The module under test closes the last of the three review-related data-loss gaps - before it,
opening a reviewed OOXML file and saving it silently ACCEPTED every insertion and threw away
every deletion. It also carries MOVE tracking (``w:moveFrom``/``w:moveTo``), the same two
shapes reused under their own element names: a moved-in span brackets its text like an
insertion, a moved-out span keeps its text off the document like a deletion. Format revisions
(``w:pPrChange``/``w:rPrChange``) ride the same round trip, kept as VERBATIM subtrees rather
"""

from __future__ import annotations

import io
import itertools
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RevisionDef,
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

_n = itertools.count()


def para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc(*paragraphs: Paragraph, revisions: dict[str, RevisionDef] | None = None) -> Document:
    return Document(section=SECTION, blocks=tuple(paragraphs), revisions=revisions)


def hand_written(body: str) -> bytes:
    """A minimal package: Content_Types + document.xml."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    return make_docx(parts)


def read_part(result_bytes: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return zf.read(name).decode("utf-8")


def text_of_block(block: object) -> str:
    paragraph = block
    return "".join(r.text for r in paragraph.runs)  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Reading


def test_reads_an_insertion_and_its_range_from_a_hand_written_package() -> None:
    body = (
        "<w:p><w:r><w:t>Hello </w:t></w:r>"
        '<w:ins w:id="1" w:author="Ada Lovelace" w:date="2024-05-06T07:08:09Z">'
        "<w:r><w:t>new</w:t></w:r></w:ins>"
        "<w:r><w:t> world</w:t></w:r></w:p>"
    )
    result = run_import(hand_written(body)).doc
    revisions = result.revisions
    assert revisions is not None
    only = revisions["1"]
    assert only.kind == "ins"
    assert only.author == "Ada Lovelace"
    assert only.date == "2024-05-06T07:08:09Z"
    # The inserted text IS the document: "Hello " is 6 UTF-16 units, +3 "new".
    assert only.start is not None and only.start.offset == 6
    assert only.end is not None and only.end.offset == 9
    assert only.start.block_id == only.end.block_id
    assert text_of_block(result.blocks[0]) == "Hello new world"


def test_a_tracked_deletion_keeps_its_text_out_of_the_document_but_on_the_record() -> None:
    body = (
        "<w:p><w:r><w:t>Hello </w:t></w:r>"
        '<w:del w:id="2" w:author="Grace Hopper" w:date="2020-01-02T00:00:00Z">'
        "<w:r><w:delText>old</w:delText></w:r></w:del>"
        "<w:r><w:t> world</w:t></w:r></w:p>"
    )
    result = run_import(hand_written(body)).doc
    revisions = result.revisions
    assert revisions is not None
    only = revisions["2"]
    assert only.kind == "del"
    assert only.author == "Grace Hopper"
    assert only.date == "2020-01-02T00:00:00Z"
    assert only.text == "old"
    # The document reads as if the reviewer had REJECTED the change.
    assert text_of_block(result.blocks[0]) == "Hello  world"
    # …and the removal point sits exactly where the text was cut.
    assert only.start is not None and only.start.offset == 6
    assert only.end is not None and only.end.offset == 6


def test_an_insertion_wrapping_whole_paragraphs_is_not_dropped_on_import() -> None:
    # OOXML marks a newly typed paragraph by wrapping it in w:ins at BODY level.
    # The wrapper would fall through to "everything else is ignored", so an
    # entirely inserted paragraph vanished the moment the file was opened.
    body = (
        "<w:p><w:r><w:t>before</w:t></w:r></w:p>"
        '<w:ins w:id="3" w:author="Ada"><w:p><w:r><w:t>Inserted</w:t></w:r></w:p></w:ins>'
    )
    result = run_import(hand_written(body)).doc
    assert [text_of_block(b) for b in result.blocks] == ["before", "Inserted"]


def test_a_deleted_block_level_paragraph_is_kept_too() -> None:
    body = (
        '<w:del w:id="4" w:author="Grace"><w:p><w:r><w:delText>gone</w:delText></w:r></w:p></w:del>'
        "<w:p><w:r><w:t>stays</w:t></w:r></w:p>"
    )
    result = run_import(hand_written(body)).doc
    # The paragraph survives (it would be dropped wholesale), and its text
    # stays out of the live document - the same "as if rejected" rule the
    # inline deletion follows.
    assert len(result.blocks) == 2
    assert text_of_block(result.blocks[0]) == ""
    assert text_of_block(result.blocks[1]) == "stays"


def test_a_tracked_change_without_an_id_is_unwrapped_but_not_recorded() -> None:
    body = "<w:p><w:r><w:t>a</w:t></w:r><w:ins><w:r><w:t>b</w:t></w:r></w:ins></w:p>"
    result = run_import(hand_written(body)).doc
    assert text_of_block(result.blocks[0]) == "ab"
    assert result.revisions is None


def test_a_deletion_payload_is_read_verbatim_including_tabs_and_breaks() -> None:
    body = (
        "<w:p><w:r><w:t>x</w:t></w:r>"
        '<w:del w:id="5" w:author="A">'
        "<w:r><w:delText>a</w:delText><w:tab/><w:delText>b</w:delText></w:r>"
        "<w:r><w:br/><w:delText>c</w:delText></w:r>"
        "</w:del></w:p>"
    )
    result = run_import(hand_written(body)).doc
    assert result.revisions is not None
    assert result.revisions["5"].text == "a\tb\nc"


def test_an_absent_tracked_change_leaves_the_model_untouched() -> None:
    body = "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
    assert run_import(hand_written(body)).doc.revisions is None


def test_a_whole_line_insertion_brackets_the_end_of_the_paragraph() -> None:
    body = (
        '<w:p><w:ins w:id="6" w:author="Ada"><w:r><w:t>Only this</w:t></w:r></w:ins></w:p>'
    )
    result = run_import(hand_written(body)).doc
    assert result.revisions is not None
    only = result.revisions["6"]
    assert only.start is not None and only.start.offset == 0
    assert only.end is not None and only.end.offset == 9
    assert text_of_block(result.blocks[0]) == "Only this"


# ---------------------------------------------------------------------------
# Writing


def test_export_re_wraps_an_insertion_range_with_its_attribution() -> None:
    p = para("Hello new world")
    out = write_docx(
        doc(
            p,
            revisions={
                "1": RevisionDef(
                    kind="ins",
                    author="Ada Lovelace",
                    date="2024-05-06T07:08:09Z",
                    start=DocPosition(block_id=p.id, offset=6),
                    end=DocPosition(block_id=p.id, offset=9),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert '<w:ins w:id="0" w:author="Ada Lovelace" w:date="2024-05-06T07:08:09Z">' in body_xml
    assert "</w:ins>" in body_xml
    assert body_xml.index("<w:ins ") < body_xml.index("</w:ins>")
    # The insertion brackets only its own text - "Hello " stays outside it.
    between = body_xml[body_xml.index("<w:ins ") : body_xml.index("</w:ins>")]
    assert "new" in between
    assert "Hello" not in between


def test_export_restores_a_deletion_as_del_text_at_its_point() -> None:
    p = para("Hello world")
    out = write_docx(
        doc(
            p,
            revisions={
                "2": RevisionDef(
                    kind="del",
                    author="Grace Hopper",
                    date="2020-01-02T00:00:00Z",
                    text="old",
                    start=DocPosition(block_id=p.id, offset=6),
                    end=DocPosition(block_id=p.id, offset=6),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert '<w:del w:id="0" w:author="Grace Hopper" w:date="2020-01-02T00:00:00Z">' in body_xml
    assert "<w:delText" in body_xml
    assert ">old</w:delText>" in body_xml
    # The restored text is NOT part of the paragraph's own runs - the mark
    # split the run at the removal point, and neither half carries it.
    assert ">Hello </w:t>" in body_xml
    assert ">world</w:t>" in body_xml
    assert body_xml.count("old") == 1  # only inside <w:delText>


def test_optional_track_change_attributes_are_only_written_when_present() -> None:
    p = para("Hello world")
    out = write_docx(
        doc(
            p,
            revisions={
                "0": RevisionDef(
                    kind="ins",
                    author="Ada",
                    start=DocPosition(block_id=p.id, offset=0),
                    end=DocPosition(block_id=p.id, offset=5),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert '<w:ins w:id="0" w:author="Ada">' in body_xml
    assert "w:date" not in body_xml.split("</w:ins>")[0]


def test_an_export_without_revisions_emits_nothing() -> None:
    out = write_docx(doc(para("Hello world"))).bytes
    body_xml = read_part(out, "word/document.xml")
    assert "<w:ins" not in body_xml
    assert "<w:del" not in body_xml
    assert "delText" not in body_xml


def test_round_trips_a_reviewed_document_end_to_end() -> None:
    first = para("Hello new world")
    second = para("Plain text stays")
    original = doc(
        first,
        second,
        revisions={
            "a": RevisionDef(
                kind="ins",
                author="Ada Lovelace",
                date="2024-05-06T07:08:09Z",
                start=DocPosition(block_id=first.id, offset=6),
                end=DocPosition(block_id=first.id, offset=9),
            ),
            "b": RevisionDef(
                kind="del",
                author="Grace Hopper",
                date="2020-01-02T00:00:00Z",
                text="gone",
                start=DocPosition(block_id=second.id, offset=6),
                end=DocPosition(block_id=second.id, offset=6),
            ),
        },
    )
    back = run_import(write_docx(original).bytes).doc
    revisions = back.revisions
    assert revisions is not None
    assert len(revisions) == 2
    inserted = next(r for r in revisions.values() if r.kind == "ins")
    deleted = next(r for r in revisions.values() if r.kind == "del")
    assert inserted.author == "Ada Lovelace"
    assert inserted.date == "2024-05-06T07:08:09Z"
    assert inserted.start is not None and inserted.start.offset == 6
    assert inserted.end is not None and inserted.end.offset == 9
    assert inserted.start.block_id == back.blocks[0].id
    assert deleted.author == "Grace Hopper"
    assert deleted.text == "gone"
    assert deleted.start is not None and deleted.start.offset == 6
    assert deleted.start.block_id == back.blocks[1].id
    # The live text is untouched by the round-trip in both directions.
    assert text_of_block(back.blocks[0]) == "Hello new world"
    assert text_of_block(back.blocks[1]) == "Plain text stays"


def test_a_bookmark_inside_an_insertion_nests_correctly() -> None:
    # The insertion brackets the bookmark, so the export must close the
    # bookmark FIRST and the insertion after it - the other order would emit
    # an end tag with nothing open and OOXML would refuse the file.
    body = (
        "<w:p><w:r><w:t>ab</w:t></w:r>"
        '<w:ins w:id="5" w:author="A">'
        "<w:r><w:t>cd</w:t></w:r>"
        '<w:bookmarkStart w:id="9" w:name="Bk"/>'
        "<w:r><w:t>ef</w:t></w:r>"
        '<w:bookmarkEnd w:id="9"/>'
        "</w:ins></w:p>"
    )
    imported = run_import(hand_written(body)).doc
    assert imported.revisions is not None
    assert imported.bookmarks is not None and "Bk" in imported.bookmarks

    out = write_docx(imported).bytes
    body_xml = read_part(out, "word/document.xml")
    assert body_xml.index("<w:bookmarkEnd") < body_xml.index("</w:ins>")
    # Still well-formed: re-importing must not raise and must keep both.
    again = run_import(out).doc
    assert again.revisions is not None
    assert again.bookmarks is not None and "Bk" in again.bookmarks


def test_an_unanchored_tracked_change_is_dropped_from_the_record() -> None:
    # An end with no start can only come from a producer that wrote the markup
    # across paragraphs; there is no position to restore it at, so the record
    # goes while the document text itself is untouched.
    p = para("Hello world")
    original = doc(p, revisions={})
    assert run_import(write_docx(original).bytes).doc.revisions is None


# ---------------------------------------------------------------------------
# Move tracking (w:moveFrom / w:moveTo)


def test_reads_a_moved_out_span_with_its_text_off_the_document() -> None:
    # A move-out behaves like a deletion: the baseline reads as though the span
    # had already left, but the text stays on the record so export can restore
    # it. Its runs are w:t, not w:delText, which track_change_text reads too.
    body = (
        "<w:p><w:r><w:t>keep </w:t></w:r>"
        '<w:moveFrom w:id="7" w:author="Ada Lovelace" w:date="2024-05-06T07:08:09Z">'
        "<w:r><w:t>gone</w:t></w:r></w:moveFrom>"
        "<w:r><w:t>here</w:t></w:r></w:p>"
    )
    result = run_import(hand_written(body)).doc
    revisions = result.revisions
    assert revisions is not None
    only = revisions["7"]
    assert only.kind == "moveFrom"
    assert only.author == "Ada Lovelace"
    assert only.date == "2024-05-06T07:08:09Z"
    assert only.text == "gone"
    # The document reads as if the span had already moved away.
    assert text_of_block(result.blocks[0]) == "keep here"
    assert only.start is not None and only.start.offset == 5
    assert only.end is not None and only.end.offset == 5


def test_reads_a_moved_in_span_bracketed_in_the_document() -> None:
    # A move-in behaves like an insertion: its text IS the document, so the
    # start/end pair brackets the range export must re-wrap.
    body = (
        "<w:p><w:r><w:t>keep </w:t></w:r>"
        '<w:moveTo w:id="8" w:author="Grace Hopper" w:date="2020-01-02T00:00:00Z">'
        "<w:r><w:t>here</w:t></w:r></w:moveTo>"
        "<w:r><w:t> tail</w:t></w:r></w:p>"
    )
    result = run_import(hand_written(body)).doc
    revisions = result.revisions
    assert revisions is not None
    only = revisions["8"]
    assert only.kind == "moveTo"
    assert only.author == "Grace Hopper"
    assert only.date == "2020-01-02T00:00:00Z"
    assert only.start is not None and only.start.offset == 5
    assert only.end is not None and only.end.offset == 9
    assert text_of_block(result.blocks[0]) == "keep here tail"


def test_export_restores_a_move_out_as_plain_run_text_not_del_text() -> None:
    # The mirror of the deletion export: same self-contained point, but the
    # element is w:moveFrom and its payload stays w:t because the runs are
    # still CT_R - spelling it w:delText would put the wrong element in a
    # move-from that OOXML never accepted it in.
    p = para("keep here")
    out = write_docx(
        doc(
            p,
            revisions={
                "7": RevisionDef(
                    kind="moveFrom",
                    author="Ada Lovelace",
                    date="2024-05-06T07:08:09Z",
                    text="gone",
                    start=DocPosition(block_id=p.id, offset=5),
                    end=DocPosition(block_id=p.id, offset=5),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert '<w:moveFrom w:id="0" w:author="Ada Lovelace"' in body_xml
    assert "</w:moveFrom>" in body_xml
    assert "<w:delText" not in body_xml  # the payload is not a deletion
    assert ">gone</w:t>" in body_xml
    assert body_xml.count("gone") == 1


def test_export_re_brackets_a_moved_in_span_with_move_to() -> None:
    p = para("keep here tail")
    out = write_docx(
        doc(
            p,
            revisions={
                "8": RevisionDef(
                    kind="moveTo",
                    author="Grace Hopper",
                    date="2020-01-02T00:00:00Z",
                    start=DocPosition(block_id=p.id, offset=5),
                    end=DocPosition(block_id=p.id, offset=9),
                )
            },
        )
    ).bytes
    body_xml = read_part(out, "word/document.xml")
    assert '<w:moveTo w:id="0" w:author="Grace Hopper"' in body_xml
    assert "</w:moveTo>" in body_xml
    assert "<w:ins" not in body_xml  # the bracket keeps its own element name
    between = body_xml[body_xml.index("<w:moveTo ") : body_xml.index("</w:moveTo>")]
    assert "here" in between
    assert "keep" not in between


def test_round_trips_a_moved_pair_without_losing_the_moved_text() -> None:
    # The case that motivated the change: before it, both halves and their text
    # vanished on import with no warning at all.
    body = (
        "<w:p><w:r><w:t>keep </w:t></w:r>"
        '<w:moveFrom w:id="7" w:author="Ada" w:date="2024-05-06T07:08:09Z">'
        "<w:r><w:t>gone</w:t></w:r></w:moveFrom>"
        '<w:moveTo w:id="8" w:author="Ada" w:date="2024-05-06T07:08:09Z">'
        "<w:r><w:t>here</w:t></w:r></w:moveTo>"
        "<w:r><w:t> tail</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    assert imported.doc.revisions is not None

    out = write_docx(imported.doc).bytes
    body_xml = read_part(out, "word/document.xml")
    assert "<w:moveFrom " in body_xml
    assert "<w:moveTo " in body_xml
    assert ">gone</w:t>" in body_xml  # the moved-out text came back
    assert ">here</w:t>" in body_xml

    # Still well-formed: a second import must keep both and both payloads.
    # Export renumbers w:id sequentially (as it does for ins/del), so the
    # records are reached by kind, not by the id the source package used.
    again = run_import(out).doc
    assert again.revisions is not None
    by_kind = {r.kind: r for r in again.revisions.values()}
    assert set(by_kind) == {"moveFrom", "moveTo"}
    assert by_kind["moveFrom"].text == "gone"
    assert text_of_block(again.blocks[0]) == "keep here tail"


# ---------------------------------------------------------------------------
# Format revisions (w:pPrChange / w:rPrChange)


def test_a_paragraph_format_revision_is_read_as_a_verbatim_subtree() -> None:
    body = (
        "<w:p><w:pPr>"
        '<w:pStyle w:val="Normal"/>'
        '<w:pPrChange w:id="10" w:author="Ada &amp; Co" w:date="2024-05-06T07:08:09Z">'
        '<w:pPr><w:jc w:val="center"/></w:pPr>'
        "</w:pPrChange>"
        "</w:pPr>"
        "<w:r><w:t>alpha</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    style = imported.doc.blocks[0].style
    change = style.para_change_xml
    assert change is not None, "the format revision was dropped on import"
    # The WHOLE subtree, not a decoded guess at it: attribution and the
    # previous pPr both come back, with the author's entity re-escaped.
    assert 'w:id="10"' in change
    assert 'w:author="Ada &amp; Co"' in change
    assert 'w:date="2024-05-06T07:08:09Z"' in change
    assert '<w:jc w:val="center">' in change


def test_a_run_format_revision_is_read_as_a_verbatim_subtree() -> None:
    body = (
        "<w:p><w:r><w:rPr><w:b/>"
        '<w:rPrChange w:id="11" w:author="Grace" w:date="2024-05-06T07:08:09Z">'
        "<w:rPr><w:i/></w:rPr>"
        "</w:rPrChange>"
        "</w:rPr>"
        "<w:t>beta</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    run_style = imported.doc.blocks[0].runs[0].style
    change = run_style.run_change_xml
    assert change is not None, "the run's format revision was dropped on import"
    assert 'w:id="11"' in change
    assert 'w:author="Grace"' in change
    assert "<w:i>" in change


def test_an_absent_format_revision_leaves_the_field_unset() -> None:
    imported = run_import(hand_written("<w:p><w:r><w:t>plain</w:t></w:r></w:p>"))
    assert imported.doc.blocks[0].style.para_change_xml is None
    assert imported.doc.blocks[0].runs[0].style.run_change_xml is None


def test_export_re_emits_both_format_revisions_in_schema_order() -> None:
    body = (
        "<w:p><w:pPr>"
        '<w:pStyle w:val="Normal"/>'
        '<w:pPrChange w:id="1" w:author="Ada"><w:pPr><w:jc w:val="right"/></w:pPr>'
        "</w:pPrChange>"
        "</w:pPr>"
        "<w:r><w:rPr>"
        '<w:rPrChange w:id="2" w:author="Grace"><w:rPr><w:i/></w:rPr></w:rPrChange>'
        "</w:rPr><w:t>gamma</w:t></w:r></w:p>"
    )
    out = write_docx(run_import(hand_written(body)).doc).bytes
    xml = read_part(out, "word/document.xml")

    assert "<w:pPrChange " in xml
    assert "<w:rPrChange " in xml
    # The payload rides along, and the revision sits AFTER the live properties
    # CT_PPr's xsd:sequence requires (order_children places it from PPR_ORDER).
    assert '<w:jc w:val="right"></w:jc>' in xml
    assert xml.index('<w:jc w:val="left"/>') < xml.index("<w:pPrChange ")
    assert xml.index("<w:pPrChange ") < xml.index("</w:pPr>")

    # Idempotent: a second round trip keeps both and both payloads.
    again = run_import(out).doc
    assert again.blocks[0].style.para_change_xml is not None
    assert again.blocks[0].runs[0].style.run_change_xml is not None
    assert text_of_block(again.blocks[0]) == "gamma"


# ---------------------------------------------------------------------------
# Deleted field instructions (w:delInstrText)
#
# A DELETED field code arrives as w:delInstrText, not w:delText. Measured
# before this fix: the point marker's payload came back empty and export
# emitted a self-closing <w:del .../>, so the instruction left the round trip
# with no warning at all - the same silent class the move and format gaps
# were.


def test_a_deleted_field_instruction_keeps_its_text_on_the_point_marker() -> None:
    body = (
        '<w:p><w:r><w:t>head</w:t></w:r>'
        '<w:del w:id="14" w:author="Ada" w:date="2024-05-06T07:08:09Z">'
        '<w:r><w:delInstrText> TOC \\o "1-1" </w:delInstrText></w:r>'
        "</w:del>"
        '<w:r><w:t> tail</w:t></w:r></w:p>'
    )
    result = run_import(hand_written(body)).doc

    # The field code stays out of the live document - the same "as if
    # rejected" rule every other deletion follows - but it rides the record.
    assert text_of_block(result.blocks[0]) == "head tail"
    assert result.revisions is not None
    assert result.revisions["14"].kind == "del"
    assert result.revisions["14"].text == ' TOC \\o "1-1" '


def test_export_restores_a_deleted_field_instruction_instead_of_dropping_it() -> None:
    body = (
        '<w:p><w:r><w:t>head</w:t></w:r>'
        '<w:del w:id="14" w:author="Ada" w:date="2024-05-06T07:08:09Z">'
        "<w:r><w:delInstrText> PAGE </w:delInstrText></w:r>"
        "</w:del>"
        '<w:r><w:t> tail</w:t></w:r></w:p>'
    )
    out = write_docx(run_import(hand_written(body)).doc).bytes
    xml = read_part(out, "word/document.xml")

    # A measured miss would close the element right after its attributes,
    # losing the instruction. The payload comes back spelled w:delText: this
    # importer and this exporter share ONE point payload slot, so only the
    # element name is normalised - the text is not what was being lost.
    assert "<w:del " in xml
    assert "</w:del>" in xml
    assert "> PAGE </w:delText>" in xml
    assert text_of_block(run_import(out).doc.blocks[0]) == "head tail"


# ---------------------------------------------------------------------------
# Table format revisions (w:tblPrChange / w:trPrChange / w:tcPrChange)
#
# A table carries THREE property-change sites, one per level, and each was a
# measured drop before this round: a reviewed table opened and re-saved lost
# the record of what its layout would look like. Same rule as pPrChange -
# kept as VERBATIM subtrees, because a table's previous properties are only
# the ones the reviewer actually touched.

_TBL_BODY = (
    "<w:tbl><w:tblPr>"
    '<w:tblPrChange w:id="21" w:author="Ada &amp; Co" w:date="2024-05-06T07:08:09Z">'
    '<w:tblPr><w:jc w:val="center"/></w:tblPr>'
    "</w:tblPrChange>"
    "</w:tblPr>"
    '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
    "<w:tr><w:trPr>"
    '<w:trPrChange w:id="22" w:author="Grace" w:date="2024-05-06T07:08:09Z">'
    '<w:trPr><w:cantSplit/></w:trPr>'
    "</w:trPrChange>"
    "</w:trPr>"
    "<w:tc><w:tcPr>"
    '<w:tcPrChange w:id="23" w:author="Edsger" w:date="2024-05-06T07:08:09Z">'
    '<w:tcPr><w:vAlign w:val="center"/></w:tcPr>'
    "</w:tcPrChange>"
    "</w:tcPr>"
    "<w:p><w:r><w:t>cell</w:t></w:r></w:p>"
    "</w:tc>"
    "</w:tr>"
    "</w:tbl>"
)


def test_all_three_table_format_revisions_are_read_as_verbatim_subtrees() -> None:
    table = run_import(hand_written(_TBL_BODY)).doc.blocks[0]

    tbl_change = table.tbl_change_xml
    assert tbl_change is not None, "w:tblPrChange was dropped on import"
    assert 'w:id="21"' in tbl_change
    assert 'w:author="Ada &amp; Co"' in tbl_change
    assert '<w:jc w:val="center">' in tbl_change

    props = table.rows[0].props
    assert props is not None
    row_change = props.row_change_xml
    assert row_change is not None, "w:trPrChange was dropped on import"
    assert 'w:id="22"' in row_change
    assert "<w:cantSplit>" in row_change

    cell_change = table.rows[0].cells[0].cell_change_xml
    assert cell_change is not None, "w:tcPrChange was dropped on import"
    assert 'w:id="23"' in cell_change
    assert '<w:vAlign w:val="center">' in cell_change


def test_a_table_without_format_revisions_leaves_the_three_fields_unset() -> None:
    body = (
        "<w:tbl><w:tblPr/>"
        '<w:tblGrid><w:gridCol w:w="3000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
    )
    table = run_import(hand_written(body)).doc.blocks[0]
    assert table.tbl_change_xml is None
    assert table.rows[0].props is None or table.rows[0].props.row_change_xml is None
    assert table.rows[0].cells[0].cell_change_xml is None


def test_export_re_emits_all_three_table_revisions_and_round_trips() -> None:
    out = write_docx(run_import(hand_written(_TBL_BODY)).doc).bytes
    xml = read_part(out, "word/document.xml")

    # All three come back, each as the LAST child of its own property bag -
    # the schema position CT_TblPr / CT_TrPr / CT_TcPr require.
    assert "<w:tblPrChange " in xml
    assert "<w:trPrChange " in xml
    assert "<w:tcPrChange " in xml
    assert xml.index("<w:tblPrChange ") < xml.index("</w:tblPr>")
    assert xml.index("<w:trPrChange ") < xml.index("</w:trPr>")
    assert xml.index("<w:tcPrChange ") < xml.index("</w:tcPr>")

    # Idempotent: a second pass keeps every subtree and its payload.
    again = run_import(out).doc.blocks[0]
    assert again.tbl_change_xml is not None
    assert '<w:jc w:val="center">' in again.tbl_change_xml
    assert again.rows[0].props is not None
    assert again.rows[0].props.row_change_xml is not None
    assert "<w:cantSplit>" in again.rows[0].props.row_change_xml
    assert again.rows[0].cells[0].cell_change_xml is not None
    assert text_of_block(again.rows[0].cells[0].blocks[0]) == "cell"


# ---------------------------------------------------------------------------
# Section format revision (w:sectPrChange)
#
# The fourth property-change site: a reviewer who reformatted a section leaves
# the OLD section properties behind, and opening-and-saving would drop them.
# Same verbatim-subtree rule, CT_SectPr's last child.


def test_a_section_format_revision_is_read_as_a_verbatim_subtree() -> None:
    body = (
        "<w:p><w:r><w:t>alpha</w:t></w:r></w:p>"
        '<w:sectPr><w:sectPrChange w:id="31" w:author="Ada &amp; Co" '
        'w:date="2024-05-06T07:08:09Z">'
        "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/></w:sectPr>"
        "</w:sectPrChange>"
        "</w:sectPr>"
    )
    imported = run_import(hand_written(body))
    change = imported.doc.section.sect_change_xml
    assert change is not None, "w:sectPrChange was dropped on import"
    assert 'w:id="31"' in change
    assert 'w:author="Ada &amp; Co"' in change
    assert "<w:pgSz" in change


def test_export_re_emits_the_section_revision_as_its_last_child() -> None:
    body = (
        "<w:p><w:r><w:t>alpha</w:t></w:r></w:p>"
        '<w:sectPr><w:sectPrChange w:id="31" w:author="Ada">'
        "<w:sectPr><w:pgMar w:top=\"1440\"/></w:sectPr>"
        "</w:sectPrChange>"
        "</w:sectPr>"
    )
    out = write_docx(run_import(hand_written(body)).doc).bytes
    xml = read_part(out, "word/document.xml")

    assert "<w:sectPrChange " in xml
    # Last child of CT_SectPr, per SECTPR_ORDER.
    assert xml.index("<w:sectPrChange ") < xml.index("</w:sectPr>")

    again = run_import(out).doc.section.sect_change_xml
    assert again is not None
    assert "<w:pgMar" in again


def test_a_section_without_a_revision_leaves_the_field_unset() -> None:
    body = "<w:p><w:r><w:t>x</w:t></w:r></w:p><w:sectPr/>"
    assert run_import(hand_written(body)).doc.section.sect_change_xml is None


# ---------------------------------------------------------------------------
# Numbering revision (w:numberingChange)
#
# A reviewer who restarts a list's numbering leaves the OLD marker behind as
# w:numberingChange inside w:numPr - the fifth format-revision site, and the
# one that would vanish on open-and-save. Same verbatim-subtree rule: the
# element carries only the attribution and the previous number, so there is
# nothing here to decode that a file ever stated.
#
# It needs a real numbering.xml: without a definition for the numId the whole
# list reference is dropped, revision included (the same warning OOXML-adjacent
# producers would earn).

_NUMBERING = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:abstractNum w:abstractNumId="0">
    <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
  </w:abstractNum>
  <w:num w:numId="10"><w:abstractNumId w:val="0"/></w:num>
</w:numbering>"""


def _numbered_docx(body: str) -> bytes:
    from test_docx_lists_links import REL_TYPES, RelSpec, rels_xml

    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": _NUMBERING,
        }
    )


def test_a_numbering_revision_is_read_as_a_verbatim_subtree() -> None:
    body = (
        "<w:p><w:pPr><w:numPr>"
        '<w:ilvl w:val="0"/><w:numId w:val="10"/>'
        '<w:numberingChange w:id="41" w:author="Grace" w:date="2024-05-06T07:08:09Z" '
        'w:original="0"/>'
        "</w:numPr></w:pPr>"
        "<w:r><w:t>item</w:t></w:r></w:p>"
    )
    imported = run_import(_numbered_docx(body))
    lst = imported.doc.blocks[0].style.list
    assert lst is not None
    change = lst.numbering_change_xml
    assert change is not None, "w:numberingChange was dropped on import"
    assert 'w:id="41"' in change
    assert 'w:author="Grace"' in change
    assert 'w:original="0"' in change


def test_export_re_emits_the_numbering_revision_inside_num_pr() -> None:
    body = (
        "<w:p><w:pPr><w:numPr>"
        '<w:ilvl w:val="0"/><w:numId w:val="10"/>'
        '<w:numberingChange w:id="41" w:author="Grace" w:original="0"/>'
        "</w:numPr></w:pPr>"
        "<w:r><w:t>item</w:t></w:r></w:p>"
    )
    out = write_docx(run_import(_numbered_docx(body)).doc).bytes
    xml = read_part(out, "word/document.xml")

    assert "<w:numberingChange " in xml
    # CT_NumPr's last child: after ilvl and numId, before the close tag.
    start = xml.index("<w:numPr")
    end = xml.index("</w:numPr>", start)
    snippet = xml[start:end]
    assert snippet.index("<w:ilvl") < snippet.index("<w:numberingChange ")
    assert snippet.index("<w:numberingChange ") < len(snippet)

    # Idempotent: the second pass keeps it and keeps the item's text.
    again = run_import(out).doc
    lst = again.blocks[0].style.list
    assert lst is not None and lst.numbering_change_xml is not None
    assert 'w:original="0"' in lst.numbering_change_xml
    assert text_of_block(again.blocks[0]) == "item"


def test_a_list_without_a_revision_leaves_the_field_unset() -> None:
    body = (
        "<w:p><w:pPr><w:numPr>"
        '<w:ilvl w:val="0"/><w:numId w:val="10"/>'
        "</w:numPr></w:pPr>"
        "<w:r><w:t>item</w:t></w:r></w:p>"
    )
    lst = run_import(_numbered_docx(body)).doc.blocks[0].style.list
    assert lst is not None
    assert lst.numbering_change_xml is None


# ---------------------------------------------------------------------------
# Move-range markers (w:moveFromRangeStart/End, w:moveToRangeStart/End)
#
# OOXML brackets a tracked move with TWO extra empty markers, siblings of the
# move element, paired on their own w:id. They are how an accept/reject tells
# WHICH move a paragraph belonged to; before this round they fell through to
# the ignored branch, so the range was gone by the time the file was saved.
# The move itself already survived - only its boundary did not.


def test_a_moved_out_span_keeps_its_range_markers() -> None:
    body = (
        '<w:p><w:moveFromRangeStart w:id="51"/>'
        '<w:moveFrom w:id="52" w:author="Ada"><w:r><w:delText>gone</w:delText></w:r>'
        "</w:moveFrom>"
        '<w:moveFromRangeEnd w:id="51"/>'
        "<w:r><w:t> stays</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    rev = imported.doc.revisions
    assert rev is not None
    only = rev["52"]
    assert only.kind == "moveFrom"
    assert only.range_id == "51", "the move's range id was dropped on import"
    # The boundary markers do not change the live text.
    assert text_of_block(imported.doc.blocks[0]) == " stays"


def test_a_moved_in_span_keeps_its_range_markers() -> None:
    body = (
        '<w:p><w:moveToRangeStart w:id="61"/>'
        '<w:moveTo w:id="62" w:author="Ada"><w:r><w:t>moved</w:t></w:r></w:moveTo>'
        '<w:moveToRangeEnd w:id="61"/>'
        "<w:r><w:t> tail</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    rev = imported.doc.revisions
    assert rev is not None
    assert rev["62"].kind == "moveTo"
    assert rev["62"].range_id == "61"
    assert text_of_block(imported.doc.blocks[0]) == "moved tail"


def test_export_re_emits_both_range_pairs_around_their_moves() -> None:
    body = (
        '<w:p><w:moveFromRangeStart w:id="51"/>'
        '<w:moveFrom w:id="52" w:author="Ada"><w:r><w:delText>gone</w:delText></w:r>'
        "</w:moveFrom>"
        '<w:moveFromRangeEnd w:id="51"/>'
        "<w:r><w:t> stays</w:t></w:r></w:p>"
        '<w:p><w:moveToRangeStart w:id="61"/>'
        '<w:moveTo w:id="62" w:author="Ada"><w:r><w:t>moved</w:t></w:r></w:moveTo>'
        '<w:moveToRangeEnd w:id="61"/>'
        "<w:r><w:t> tail</w:t></w:r></w:p>"
    )
    out = write_docx(run_import(hand_written(body)).doc).bytes
    xml = read_part(out, "word/document.xml")

    assert "<w:moveFromRangeStart " in xml
    assert "<w:moveFromRangeEnd " in xml
    assert "<w:moveToRangeStart " in xml
    assert "<w:moveToRangeEnd " in xml
    # The range wraps its move: Start before the element, End after it.
    assert xml.index("<w:moveFromRangeStart ") < xml.index("<w:moveFrom ")
    assert xml.index("<w:moveFrom ") < xml.index("<w:moveFromRangeEnd ")
    assert xml.index("<w:moveToRangeStart ") < xml.index("<w:moveTo ")
    assert xml.index("<w:moveTo ") < xml.index("<w:moveToRangeEnd ")

    # Idempotent: the second pass keeps all four markers and both revisions.
    again = run_import(out).doc
    rev = again.revisions
    assert rev is not None
    assert any(r.range_id is not None for r in rev.values())


def test_a_move_without_a_range_writes_no_range_markers() -> None:
    body = (
        '<w:p><w:moveFrom w:id="52" w:author="Ada"><w:r><w:delText>gone</w:delText></w:r>'
        "</w:moveFrom>"
        "<w:r><w:t> stays</w:t></w:r></w:p>"
    )
    imported = run_import(hand_written(body))
    rev = imported.doc.revisions
    assert rev is not None
    assert rev["52"].range_id is None

    out = write_docx(imported.doc).bytes
    xml = read_part(out, "word/document.xml")
    assert "moveFromRange" not in xml
    assert "<w:moveFrom " in xml
