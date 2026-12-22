# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The bounded-memory body splitter must match the whole-text splitter.

The streaming path exists so the 423 MB main part of a 64k-page document is
never decoded into one ``str``. It still hands every child to the same
``parse_xml``, so its output must be identical to ``parse_document_xml`` - the
tests below compare the two over chunk sizes from one byte up.
"""

from __future__ import annotations

import pytest

from solidwriting.formats.docx import xml as xml_module
from solidwriting.formats.docx.document_parser import (
    parse_document_stream,
    parse_document_xml,
)
from solidwriting.formats.docx.pipeline import WarningSink
from solidwriting.formats.docx.xml import (
    BodyStreamInfo,
    iter_body_children,
    iter_body_children_stream,
)

_DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:background w:color="FFEEDD"/>'
    "<w:body>"
    "<w:p><w:r><w:t>héllo — 你好 &#x1F600;</w:t></w:r></w:p>"
    "<w:p/>"
    "<w:tbl><w:tblPr/><w:tr><w:tc><w:p><w:r><w:t>cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    "<!-- a comment holding </w:p> must not close a child -->"
    "<w:p><w:r><w:t><![CDATA[x < y & z]]></w:t></w:r></w:p>"
    "<?pi data?>"
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
    "</w:body></w:document>"
)


def _chunks(data: bytes, step: int) -> list[bytes]:
    return [data[i : i + step] for i in range(0, len(data), step)]


def _stream_children_for(text: str, step: int) -> tuple[list[tuple[str, str]], BodyStreamInfo]:
    info = BodyStreamInfo()
    children = list(iter_body_children_stream(iter(_chunks(text.encode(), step)), info))
    return children, info


def _stream_children(step: int) -> tuple[list[tuple[str, str]], BodyStreamInfo]:
    return _stream_children_for(_DOCUMENT, step)


@pytest.mark.parametrize("step", [1, 2, 3, 7, 64, 1024])
def test_streamed_body_children_match_the_whole_text_splitter(step: int) -> None:
    expected = list(iter_body_children(_DOCUMENT))
    got, info = _stream_children(step)
    assert got == expected
    assert info.body_found
    assert info.body_open.startswith("<w:body")
    assert info.document_open.startswith('<?xml version="1.0"')
    assert info.background == '<w:background w:color="FFEEDD"/>'


def test_streamed_body_children_keep_a_split_body_tag_whole() -> None:
    # One-byte chunks split "<w:body" and every attribute of the opening tag;
    # the splitter must wait for the complete tag instead of matching a prefix.
    prefix = _DOCUMENT.split("<w:body", 1)[0]
    body_start = _DOCUMENT.index("<w:body")
    body_open = _DOCUMENT[body_start : xml_module._tag_end(_DOCUMENT, body_start) + 1]
    got, info = _stream_children(1)
    assert info.body_open == body_open
    assert len(got) == len(list(iter_body_children(_DOCUMENT)))
    assert info.document_open == prefix


def test_streamed_body_children_handle_a_child_larger_than_the_drop_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A single child spanning many chunks must stay whole across prefix drops;
    # the drop threshold is lowered so the drop path runs on a small fixture.
    monkeypatch.setattr(xml_module, "_STREAM_DROP_CHARS", 8)
    text = (
        "<w:document><w:body><w:p><w:r><w:t>"
        + "x" * 100
        + "</w:t></w:r></w:p><w:p/></w:body></w:document>"
    )
    expected = list(iter_body_children(text))
    got, info = _stream_children_for(text, 3)
    assert got == expected
    assert info.body_found


@pytest.mark.parametrize("step", [1, 5, 17, 4096])
def test_streamed_document_matches_the_whole_text_parse(step: int) -> None:
    expected = parse_document_xml(_DOCUMENT, "word/document.xml", WarningSink())
    got = parse_document_stream(
        lambda: iter(_chunks(_DOCUMENT.encode(), step)),
        "word/document.xml",
        WarningSink(),
    )
    assert got == expected
    assert got.page_color_hex == "FFEEDD"
    assert got.section is not None


def test_streamed_document_keeps_the_first_section_properties() -> None:
    text = (
        "<w:document><w:body><w:p/>"
        '<w:sectPr><w:pgSz w:w="1000" w:h="2000"/></w:sectPr>'
        '<w:sectPr><w:pgSz w:w="3000" w:h="4000"/></w:sectPr>'
        "</w:body></w:document>"
    )
    got = parse_document_stream(
        lambda: iter(_chunks(text.encode(), 3)),
        "word/document.xml",
        WarningSink(),
    )
    expected = parse_document_xml(text, "word/document.xml", WarningSink())
    assert got.section == expected.section
    assert got.section is not None
    assert got.section.page_width_twips == 1000


def test_streamed_document_reads_the_background_color() -> None:
    text = (
        "<w:document>"
        '<w:background w:color="AABBCC"/>'
        "<w:body><w:p/></w:body>"
        "</w:document>"
    )
    got = parse_document_stream(
        lambda: iter(_chunks(text.encode(), 4)),
        "word/document.xml",
        WarningSink(),
    )
    assert got.page_color_hex == "AABBCC"


def test_streamed_document_reports_a_missing_body_like_the_whole_text_parse() -> None:
    text = "<w:document><w:p/></w:document>"
    with pytest.raises(Exception) as whole:
        parse_document_xml(text, "word/document.xml", WarningSink())
    with pytest.raises(Exception) as streamed:
        parse_document_stream(
            lambda: iter(_chunks(text.encode(), 2)),
            "word/document.xml",
            WarningSink(),
        )
    assert getattr(whole.value, "code", None) == "MALFORMED_XML"
    assert getattr(streamed.value, "code", None) == "MALFORMED_XML"
    assert str(whole.value) == str(streamed.value)


def test_streamed_document_reports_an_unclosed_body() -> None:
    text = "<w:document><w:body><w:p/></w:document>"
    with pytest.raises(Exception) as whole:
        parse_document_xml(text, "word/document.xml", WarningSink())
    with pytest.raises(Exception) as streamed:
        parse_document_stream(
            lambda: iter(_chunks(text.encode(), 2)),
            "word/document.xml",
            WarningSink(),
        )
    assert getattr(streamed.value, "code", None) == "MALFORMED_XML"
    assert str(streamed.value) == str(whole.value)


def test_streamed_document_reports_an_unclosed_body_start_tag() -> None:
    text = "<w:document><w:body "
    with pytest.raises(Exception) as whole:
        parse_document_xml(text, "word/document.xml", WarningSink())
    with pytest.raises(Exception) as streamed:
        parse_document_stream(
            lambda: iter(_chunks(text.encode(), 2)),
            "word/document.xml",
            WarningSink(),
        )
    assert getattr(streamed.value, "code", None) == "MALFORMED_XML"
    assert str(streamed.value) == str(whole.value)


def test_streamed_document_accepts_the_owned_readers_tolerances() -> None:
    # An unknown entity and a valueless attribute are not well-formed XML, but
    # the owned reader keeps them; the streaming splitter must not reject the
    # part before the per-child parser gets its fallback.
    text = (
        "<w:document><w:body>"
        "<w:p w:unknown><w:r><w:t>a &unknown; b</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    expected = parse_document_xml(text, "word/document.xml", WarningSink())
    got = parse_document_stream(
        lambda: iter(_chunks(text.encode(), 1)),
        "word/document.xml",
        WarningSink(),
    )
    assert got == expected


def test_streamed_document_handles_a_self_closing_body() -> None:
    text = "<w:document><w:body/></w:document>"
    expected = parse_document_xml(text, "word/document.xml", WarningSink())
    got = parse_document_stream(
        lambda: iter(_chunks(text.encode(), 1)),
        "word/document.xml",
        WarningSink(),
    )
    assert got == expected
    assert got.blocks == ()


def test_streamed_body_children_fall_back_without_the_native_scanner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xml_module, "_native_body_child", None)
    expected = list(iter_body_children(_DOCUMENT))
    got, info = _stream_children(3)
    assert got == expected
    assert info.body_found
    assert info.background == '<w:background w:color="FFEEDD"/>'


def test_stream_parse_falls_back_without_the_native_scanner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(xml_module, "_native_body_child", None)
    expected = parse_document_xml(_DOCUMENT, "word/document.xml", WarningSink())
    got = parse_document_stream(
        lambda: iter(_chunks(_DOCUMENT.encode(), 5)),
        "word/document.xml",
        WarningSink(),
    )
    assert got == expected
