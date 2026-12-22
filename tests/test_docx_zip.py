# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for openArchive magic sniffing."""

from __future__ import annotations

from collections.abc import Callable

from docx_fixture import make_docx

from solidwriting.formats.docx.types import ImportError
from solidwriting.formats.docx.zip import open_archive


def _err_code(fn: Callable[[], object]) -> str:
    try:
        fn()
    except ImportError as e:
        return e.code
    raise AssertionError("expected ImportError")


# ---------------------------------------------------------------------------


def test_reads_parts_from_a_real_zip():
    """
    "reads parts from a real zip"
    """
    archive = open_archive(make_docx({"word/document.xml": "<w:document/>"}))
    assert "word/document.xml" in archive.names()
    assert archive.text("word/document.xml") == "<w:document/>"
    assert archive.text("nope.xml") is None


def test_decodes_utf8_part_text():
    """
    "decodes UTF-8 part text"
    """
    archive = open_archive(make_docx({"a.xml": "<t>héllo — 你好</t>"}))
    assert archive.text("a.xml") == "<t>héllo — 你好</t>"
    raw = archive.part("a.xml")
    assert raw is not None
    assert raw.decode("utf-8", errors="replace") == "<t>héllo — 你好</t>"


def test_take_text_releases_the_raw_part():
    """The 423MB main part must not keep raw bytes and text alive."""
    archive = open_archive(
        make_docx({"word/document.xml": "<w:document/>", "small.xml": "x"})
    )
    assert archive.take_text("word/document.xml") == "<w:document/>"
    assert archive.part("word/document.xml") is None
    assert archive.take_text("nope.xml") is None
    assert archive.text("small.xml") == "x"


def test_rejects_non_zip_bytes_with_not_zip():
    """
    "rejects non-zip bytes with NOT_ZIP"
    """
    assert _err_code(lambda: open_archive(bytes([1, 2, 3, 4, 5]))) == "NOT_ZIP"


def test_detects_password_protected_ole_files_as_encrypted():
    """
    "detects password-protected (OLE) files as ENCRYPTED"
    """
    ole = bytearray(64)
    ole[0:4] = b"\xd0\xcf\x11\xe0"
    assert _err_code(lambda: open_archive(bytes(ole))) == "ENCRYPTED"
