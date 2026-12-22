# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``06_cjk`` PDF text extraction (NUL-free + round-trip).

The bug: reportlab's ``TTFont.splitString`` routes any code point the face does not carry to
subset byte ``0`` (``ttfonts.py`` ), and ``makeToUnicodeCMap`` then emits ``<00> <0000>`` for
that slot. The bundled ``NotoSansSC-Regular.ttf`` genuinely lacks a handful of kanji, so every
one of them collapsed onto the SAME hidden byte - extracting the PDF produced NUL bytes
instead of the characters (the glyphs rendered as .notdef boxes either way, which is why
review saw only the boxes).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pymupdf
import pytest

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.persist_serialize import deserialize_document, from_json
from solidwriting.model.text import text_of_runs

#: The layout fixture with the missing-kanji paragraph set.
FIXTURE = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "layout" / "06_cjk.json"

#: Read every glyph on the page, not just the part inside the media box.
_WHOLE_PAGE = pymupdf.Rect(-1000, -1000, 10000, 10000)


@pytest.fixture(scope="module", autouse=True)
def _before_all() -> None:
    """Layout measures text - the same barrier every export suite installs."""
    install_measure_host()


def _doc():
    return deserialize_document(from_json(json.loads(FIXTURE.read_text(encoding="utf-8"))))


def _paragraph_texts() -> list[str]:
    return [text_of_runs(b.runs) for b in _doc().blocks if b.kind == "paragraph"]


def _extracted() -> str:
    result = run_export(_doc(), "pdf")
    doc = pymupdf.open(stream=result.bytes, filetype="pdf")
    try:
        # Real-advance wrapping puts the CJK paragraphs on page 2; read them all.
        return "".join(doc[i].get_text(clip=_WHOLE_PAGE) for i in range(doc.page_count))
    finally:
        doc.close()


def test_extracts_the_cjk_fixture_with_no_nul_bytes() -> None:
    """The 06_cjk PDF must not extract as U+0000 filler."""
    text = _extracted()
    assert "\x00" not in text, f"{text.count(chr(0))} NUL bytes survived extraction"
    # The bug's shape: a whole run of identical NULs where the missing kanji
    # were. Anything at all must come back as real characters.
    assert len(text) > 1000


def test_round_trips_every_source_paragraph_through_pdf_extraction() -> None:
    """Each 06_cjk paragraph comes back out of the PDF verbatim."""
    extracted = _extracted()
    flat = re.sub(r"\s+", "", extracted)
    sources = _paragraph_texts()
    assert len(sources) == 5
    for i, src in enumerate(sources):
        want = re.sub(r"\s+", "", src)
        assert want in flat, f"paragraph {i} did not round-trip"
    # …and nothing that was never in the document leaks in (the shape the NUL
    # bug produced was U+0000, which is not in any of them).
    assert not (set(flat) - set("".join(sources)))
