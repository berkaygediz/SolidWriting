# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for UTF-16 helper tests (emoji, CJK Ext-B, combining marks).

These lock the parity between UTF-16 string offsets (UTF-16 code units) and
Python's code-point strings."""

from __future__ import annotations

import pytest

from solidwriting.model import (
    u16_char_width,
    u16_index,
    u16_len,
    u16_offset,
    u16_slice,
)

EMOJI = "\U0001F600"  # 😀 astral = 1 code point, 2 UTF-16 units
EXT_B = "\U00020000"  # 𠀀 CJK Ext-B = 1 code point, 2 UTF-16 units
COMBINING = "e" + chr(0x0301)  # e + U+0301 = 2 code points, 2 UTF-16 units
FAMILY = "\U0001F468‍\U0001F469‍\U0001F466"  # 👨‍👩‍👧 ZWJ sequence


class TestU16Len:
    def test_ascii(self) -> None:
        assert u16_len("abc") == 3
        assert u16_len("") == 0

    def test_emoji_surrogate_pair(self) -> None:
        assert u16_len(EMOJI) == 2  # UTF-16: the emoji is two code units
        assert len(EMOJI) == 1  # Python code points differ - that's the point

    def test_cjk_ext_b(self) -> None:
        assert u16_len(EXT_B) == 2

    def test_combining_mark(self) -> None:
        # Combining sequences are BMP-only: units == code points here.
        assert u16_len(COMBINING) == 2
        assert len(COMBINING) == 2

    def test_mixed(self) -> None:
        s = f"a{EMOJI}b{EXT_B}"
        assert u16_len(s) == 1 + 2 + 1 + 2

    def test_zwj_family(self) -> None:
        # 👨 ZWJ 👩 ZWJ 👦 = 3 astral (2 units) + 2 ZWJ (1 unit) = 8
        assert u16_len(FAMILY) == 8

    def test_matches_the_expected_encode(self) -> None:
        for s in ("", "plain", EMOJI, COMBINING, FAMILY, f"x{EXT_B}y"):
            assert u16_len(s) == len(s.encode("utf-16-le")) // 2


class TestU16Slice:
    def test_basic(self) -> None:
        assert u16_slice("abcdef", 1, 3) == "bc"

    def test_emoji_whole(self) -> None:
        assert u16_slice(f"a{EMOJI}b", 1, 3) == EMOJI

    def test_cut_inside_surrogate_pair(self) -> None:
        # UTF-16: one code unit of the emoji is a lone high surrogate
        high = u16_slice(EMOJI, 0, 1)
        low = u16_slice(EMOJI, 1, 2)
        assert len(high) == 1 and ord(high) in range(0xD800, 0xDC00)
        assert len(low) == 1 and ord(low) in range(0xDC00, 0xE000)
        # round-trip must reassemble the original
        assert (high + low).encode("utf-16-le", errors="surrogatepass") == EMOJI.encode(
            "utf-16-le"
        )

    def test_clamps(self) -> None:
        assert u16_slice("abc", -10, 100) == "abc"
        assert u16_slice("abc", 5) == ""

    def test_negative_offsets(self) -> None:
        assert u16_slice("abc", -2) == "bc"
        assert u16_slice("abc", 1, -1) == "b"

    def test_empty_range(self) -> None:
        assert u16_slice("abc", 2, 2) == ""

    def test_start_after_end_is_empty(self) -> None:
        assert u16_slice("abc", 3, 1) == ""


class TestIndexRoundTrip:
    def test_ascii(self) -> None:
        assert u16_index("abc", 2) == 2
        assert u16_offset("abc", 2) == 2

    def test_offset_inside_pair_points_at_owner(self) -> None:
        # UTF-16: index of unit 1 in "😀" is 0 (high surrogate's char)
        assert u16_index(EMOJI, 1) == 0
        assert u16_index(f"a{EMOJI}b", 2) == 1  # low surrogate → emoji at cp 1
        assert u16_index(f"a{EMOJI}b", 3) == 2  # after pair → 'b'

    def test_offset_round_trip(self) -> None:
        s = f"a{EMOJI}b{EXT_B}c"
        # every code-point boundary round-trips exactly
        for cp in range(len(s) + 1):
            assert u16_index(s, u16_offset(s, cp)) == cp

    def test_offset_past_end(self) -> None:
        assert u16_index("ab", 99) == 2
        assert u16_offset("ab", 99) == 2

    def test_clamps_negative(self) -> None:
        assert u16_index("ab", -5) == 0
        assert u16_offset("ab", -5) == 0

    def test_combining_sequence_advances_per_code_point(self) -> None:
        # "e" + U+0301: both BMP, unit index == code point index
        assert u16_index(COMBINING, 1) == 1
        assert u16_offset(COMBINING, 1) == 1


class TestCharWidth:
    @pytest.mark.parametrize(
        ("ch", "width"),
        [
            ("a", 1),
            ("é", 1),  # combining acute: BMP
            (EMOJI, 2),
            (EXT_B, 2),
        ],
    )
    def test_widths(self, ch: str, width: int) -> None:
        assert u16_char_width(ch) == width
