# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for w:fldSimple field retention (P1#5).

No Qt, no I/O beyond in-memory zip write + re-import."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def _xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def test_fldsimple_custom_instruction_roundtrips_as_complex_field() -> None:
    """A custom fldSimple instruction survives import -> export as a complex field."""
    raw = simple_docx(
        '<w:p><w:fldSimple w:instr=" MYFIELD alpha &quot;two words&quot;">'
        "<w:r><w:t>cached-result</w:t></w:r>"
        "</w:fldSimple></w:p>"
    )
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _xml(out.bytes)
    assert "w:fldChar" in xml  # re-emitted as a begin/end pair
    assert "MYFIELD" in xml  # instruction preserved verbatim


def test_fldsimple_builtin_set_drops_instruction_like_the_complex_path() -> None:
    """SET is a model builtin that no spec parser covers; both paths drop it.

    Deliberate parity with the begin/separate/end path today: the cached result
    text survives import -> export as plain runs and the SET instruction is
    not retained. Pinned here so the behavior is explicit, not an oversight."""
    raw = simple_docx(
        '<w:p><w:fldSimple w:instr=" SET myvar &quot;bar&quot;">'
        "<w:r><w:t>cached-result</w:t></w:r>"
        "</w:fldSimple></w:p>"
    )
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _xml(out.bytes)
    assert "cached-result" in xml
    assert "SET myvar" not in xml


def test_fldsimple_builtin_field_keeps_cached_result_tagged() -> None:
    """A builtin fldSimple keeps its cached result runs under begin/separate/end."""
    raw = simple_docx(
        '<w:p><w:fldSimple w:instr=" REF bm1 \\h ">'
        "<w:r><w:t>cached-result</w:t></w:r>"
        "</w:fldSimple></w:p>"
    )
    doc = run_import(raw).doc
    out = write_docx(doc)
    xml = _xml(out.bytes)
    assert "REF bm1" in xml
    assert "cached-result" in xml
    assert "w:fldChar" in xml
