# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the ASCII-85 fast path installed over reportlab's Python encoder.

Assertion mapping: the shipped library answers the samples below byte for byte,
so the replacement reuses the same alphabet; a library that answers differently
keeps its own encoder.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator

import pytest
import reportlab.pdfbase.pdfdoc as pdfdoc

from solidwriting.formats.pdf import pdf_accel
from solidwriting.formats.pdf.pdf_accel import ascii_base85, install_fast_base85


@pytest.fixture
def restored_encoder() -> Iterator[None]:
    """Put the library's encoder and the install flag back after the test."""
    original = pdfdoc.asciiBase85Encode
    installed = pdf_accel._installed
    yield
    pdfdoc.asciiBase85Encode = original
    pdf_accel._installed = installed


def test_encodes_every_remainder_size_and_the_zero_word_the_pdf_way() -> None:
    assert ascii_base85(b"") == "~>"
    assert ascii_base85(b"x") == "GQ~>"
    assert ascii_base85(b"xy") == "G^0~>"
    assert ascii_base85(b"xyz") == "G^4T~>"
    assert ascii_base85(b"xyzw") == "G^4UZ~>"
    # An all-zero word is the one-character "z" form, not five "!" characters.
    assert ascii_base85(bytes(4)) == "z~>"
    assert ascii_base85(bytes(8)) == "zz~>"
    # The payload is the same alphabet CPython ships, so the two agree.
    long_blob = bytes(range(256)) * 5
    assert ascii_base85(long_blob) == base64.a85encode(long_blob).decode("ascii") + "~>"


def test_installs_itself_over_the_library_encoder(restored_encoder: None) -> None:
    pdf_accel._installed = False

    assert install_fast_base85() is True
    assert pdfdoc.asciiBase85Encode is ascii_base85
    # Installing again is a no-op rather than a second verification pass.
    assert install_fast_base85() is True


def test_leaves_a_library_encoder_in_place_when_it_answers_differently(
    restored_encoder: None,
) -> None:
    sentinel = lambda data: "different"  # noqa: E731
    pdfdoc.asciiBase85Encode = sentinel
    pdf_accel._installed = False

    assert install_fast_base85() is False
    assert pdfdoc.asciiBase85Encode is sentinel
