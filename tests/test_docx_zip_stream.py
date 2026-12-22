# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The archive streams a very large part instead of inflating it at open.

The 64k-page fixture's main part is 423 MB uncompressed. Keeping only its
``ZipInfo`` until the parser asks for it removes both the eager bytes and the
double allocation inside ``zipfile.read``; these tests pin the lazy read,
chunking, re-readability and the corrupt-part error contract.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from docx_fixture import make_docx

from solidwriting.formats.docx import zip as docx_zip
from solidwriting.formats.docx.zip import open_archive


def test_a_large_part_is_left_in_the_container(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docx_zip, "_EAGER_MAX_BYTES", 4)
    archive = open_archive(make_docx({"word/document.xml": "<w:document/>"}))
    assert "word/document.xml" not in archive._entries  # type: ignore[attr-defined]
    assert "word/document.xml" in archive._infos  # type: ignore[attr-defined]
    assert "word/document.xml" in archive.names()


def test_stream_yields_an_eager_part_as_one_chunk() -> None:
    archive = open_archive(make_docx({"a.xml": "hello"}))
    assert list(archive.stream("a.xml")) == [b"hello"]


def test_stream_yields_a_large_part_in_bounded_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(docx_zip, "_EAGER_MAX_BYTES", 4)
    monkeypatch.setattr(docx_zip, "_STREAM_CHUNK", 3)
    payload = b"abcdefghij"
    archive = open_archive(make_docx({"a.xml": payload}))
    chunks = list(archive.stream("a.xml"))
    assert b"".join(chunks) == payload
    assert len(chunks) > 1
    assert all(len(chunk) <= 3 for chunk in chunks)


def test_a_streamed_part_stays_readable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docx_zip, "_EAGER_MAX_BYTES", 4)
    payload = b"abcdefghij"
    archive = open_archive(make_docx({"a.xml": payload}))
    assert b"".join(archive.stream("a.xml")) == payload
    assert archive.part("a.xml") == payload


def test_take_text_reads_a_lazy_part(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docx_zip, "_EAGER_MAX_BYTES", 1)
    archive = open_archive(make_docx({"a.xml": "hello"}))
    assert archive.take_text("a.xml") == "hello"
    assert archive.part("a.xml") == b"hello"


def test_stream_of_a_missing_part_is_empty() -> None:
    archive = open_archive(make_docx({"a.xml": "x"}))
    assert list(archive.stream("nope.xml")) == []


def test_a_corrupt_large_part_reports_not_zip(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    payload = b"<w:document/>"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("word/document.xml", payload)
    data = bytearray(buf.getvalue())
    data[data.index(payload)] ^= 0xFF
    monkeypatch.setattr(docx_zip, "_EAGER_MAX_BYTES", 4)
    archive = open_archive(bytes(data))
    with pytest.raises(Exception) as excinfo:
        list(archive.stream("word/document.xml"))
    assert getattr(excinfo.value, "code", None) == "NOT_ZIP"
