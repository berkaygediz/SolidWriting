# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The PDF text emitter groups a plain left-to-right fragment's words.

A page draws thousands of short words. Each one would open its own PDF text
object, so the begin/end pair and reportlab's bidi probe were paid per word.
These tests pin that a plain fragment shares one text object while every word
still lands on its own absolute origin, and that a run needing bidi/shaping
keeps the per-run path.
"""

from __future__ import annotations

import re

from solidwriting.formats.pdf.pdf_document import PdfDocument

_TEXT_OBJECT = re.compile(rb"BT.*?ET", re.S)


def _sequence_pdf(runs: list[tuple[float, str]]) -> bytes:
    doc = PdfDocument(compress=False)
    doc.add_page(300, 120)
    doc.font("Helvetica").font_size(10).fill_color("#000000").text_sequence(runs, 60.0)
    return doc.end()


def _objects_holding(pdf: bytes, word: bytes) -> list[bytes]:
    return [obj for obj in _TEXT_OBJECT.findall(pdf) if word in obj]


def test_a_plain_sequence_draws_its_words_in_one_text_object() -> None:
    pdf = _sequence_pdf([(10.0, "alpha"), (80.0, "beta")])
    holders = _objects_holding(pdf, b"(alpha)")
    assert len(holders) == 1
    # Both words live in that one object, each with its own absolute origin.
    assert b"(beta)" in holders[0]
    assert holders[0].count(b" Tm") == 3  # initial origin + one per word
    assert holders[0].count(b"BT") == 1


def test_a_sequence_never_merges_two_words_into_one_string() -> None:
    pdf = _sequence_pdf([(10.0, "alpha"), (80.0, "beta")])
    assert b"(alphabeta)" not in pdf
    assert b"(alpha beta)" not in pdf


def test_a_run_that_needs_reordering_keeps_its_own_text_object() -> None:
    pdf = _sequence_pdf([(10.0, "\u05e9\u05dc\u05d5\u05dd"), (80.0, "beta")])
    # Hebrew takes reportlab's reordering path, so the two runs stay separate.
    holders = _objects_holding(pdf, b"(beta)")
    assert len(holders) == 1
    assert b"\xd7\xa9" not in holders[0]
