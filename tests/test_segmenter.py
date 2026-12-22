# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Unicode segmentation tests for unified_libs.unicode_text.segmenter."""

from __future__ import annotations

import pytest
from unified_libs.unicode_text.segmenter import (
    GraphemeSegmenter,
    WordSegmenter,
    graphemes,
    words,
)

from solidwriting.model import text as text_module

# (text, [(utf16 index, grapheme), ...], [(utf16 index, word, is_word_like), ...])
# ASCII-escaped on purpose: every string literal is pure ASCII.
ICU_CASES: list[tuple[str, list[tuple[int, str]], list[tuple[int, str, bool]]]] = [
    (
        '',
        [
        ],
        [
        ],
    ),
    (
        'abc',
        [
            (0, 'a'),
            (1, 'b'),
            (2, 'c'),
        ],
        [
            (0, 'abc', True),
        ],
    ),
    (
        'a\U0001f600b',
        [
            (0, 'a'),
            (1, '\U0001f600'),
            (3, 'b'),
        ],
        [
            (0, 'a', True),
            (1, '\U0001f600', False),
            (3, 'b', True),
        ],
    ),
    (
        '\U0001f468\u200d\U0001f469\u200d\U0001f467',
        [
            (0, '\U0001f468\u200d\U0001f469\u200d\U0001f467'),
        ],
        [
            (0, '\U0001f468\u200d\U0001f469\u200d\U0001f467', False),
        ],
    ),
    (
        '\U0001f468\u200d\U0001f469\u200d\U0001f467!',
        [
            (0, '\U0001f468\u200d\U0001f469\u200d\U0001f467'),
            (8, '!'),
        ],
        [
            (0, '\U0001f468\u200d\U0001f469\u200d\U0001f467', False),
            (8, '!', False),
        ],
    ),
    (
        '\U0001f1e9\U0001f1ea\U0001f1eb\U0001f1f7',
        [
            (0, '\U0001f1e9\U0001f1ea'),
            (4, '\U0001f1eb\U0001f1f7'),
        ],
        [
            (0, '\U0001f1e9\U0001f1ea', False),
            (4, '\U0001f1eb\U0001f1f7', False),
        ],
    ),
    (
        '\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f',
        [
            (0, '\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f'),
        ],
        [
            (0, '\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f', False),
        ],
    ),
    (
        'a\r\nb',
        [
            (0, 'a'),
            (1, '\r\n'),
            (3, 'b'),
        ],
        [
            (0, 'a', True),
            (1, '\r\n', False),
            (3, 'b', True),
        ],
    ),
    (
        'cafe\u0301',
        [
            (0, 'c'),
            (1, 'a'),
            (2, 'f'),
            (3, 'e\u0301'),
        ],
        [
            (0, 'cafe\u0301', True),
        ],
    ),
    (
        '\u0915\u094d\u0937',
        [
            (0, '\u0915\u094d\u0937'),
        ],
        [
            (0, '\u0915\u094d\u0937', True),
        ],
    ),
    (
        '\uc11c\uc6b8',
        [
            (0, '\uc11c'),
            (1, '\uc6b8'),
        ],
        [
            (0, '\uc11c\uc6b8', True),
        ],
    ),
    (
        'foo, bar',
        [
            (0, 'f'),
            (1, 'o'),
            (2, 'o'),
            (3, ','),
            (4, ' '),
            (5, 'b'),
            (6, 'a'),
            (7, 'r'),
        ],
        [
            (0, 'foo', True),
            (3, ',', False),
            (4, ' ', False),
            (5, 'bar', True),
        ],
    ),
    (
        'naive\u0308 2026',
        [
            (0, 'n'),
            (1, 'a'),
            (2, 'i'),
            (3, 'v'),
            (4, 'e\u0308'),
            (6, ' '),
            (7, '2'),
            (8, '0'),
            (9, '2'),
            (10, '6'),
        ],
        [
            (0, 'naive\u0308', True),
            (6, ' ', False),
            (7, '2026', True),
        ],
    ),
    (
        '\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd',
        [
            (0, '\u05e9'),
            (1, '\u05dc'),
            (2, '\u05d5'),
            (3, '\u05dd'),
            (4, ' '),
            (5, '\u05e2'),
            (6, '\u05d5'),
            (7, '\u05dc'),
            (8, '\u05dd'),
        ],
        [
            (0, '\u05e9\u05dc\u05d5\u05dd', True),
            (4, ' ', False),
            (5, '\u05e2\u05d5\u05dc\u05dd', True),
        ],
    ),
    (
        'a\u200db',
        [
            (0, 'a\u200d'),
            (2, 'b'),
        ],
        [
            (0, 'a\u200db', True),
        ],
    ),
    (
        '\U0001f441\ufe0f\u200d\U0001f5e8\ufe0f',
        [
            (0, '\U0001f441\ufe0f\u200d\U0001f5e8\ufe0f'),
        ],
        [
            (0, '\U0001f441\ufe0f\u200d\U0001f5e8\ufe0f', False),
        ],
    ),
]

_IDS = [ascii(case[0]) for case in ICU_CASES]


class TestIcuParity:
    @pytest.mark.parametrize("text, expected, _word_expected", ICU_CASES, ids=_IDS)
    def test_grapheme_segments_match_icu(
        self, text: str, expected: list[tuple[int, str]], _word_expected: object
    ) -> None:
        got = [(s.index, s.segment) for s in graphemes.segment(text)]
        assert got == expected

    @pytest.mark.parametrize("text, _grapheme_expected, expected", ICU_CASES, ids=_IDS)
    def test_word_segments_match_icu(
        self, text: str, _grapheme_expected: object, expected: list[tuple[int, str, bool]]
    ) -> None:
        got = [(s.index, s.segment, s.is_word_like) for s in words.segment(text)]
        assert got == expected


class TestTextReExports:
    def test_text_module_reexports_the_segmenter_singletons(self) -> None:
        assert text_module.graphemes is graphemes
        assert text_module.words is words
        assert isinstance(graphemes, GraphemeSegmenter)
        assert isinstance(words, WordSegmenter)

    def test_utf16_offsets_cover_astral_characters(self) -> None:
        # "a" + grinning face + "b": the emoji starts at UTF-16 offset 1 and
        # spans TWO code units (UTF-16 length semantics).
        segs = list(graphemes.segment("a\U0001F600b"))
        assert [(s.index, s.segment) for s in segs] == [(0, "a"), (1, "\U0001F600"), (3, "b")]


class TestDocumentedDictionaryDeviation:
    """The one place our word breaking knowingly differs from a dictionary segmenter."""

    def test_han_splits_per_ideograph_where_icu_returns_one_word(self) -> None:
        # A dictionary segmenter: [(0, "\u65E5\u672C\u8A9E", True)] - private word list.
        got = [(s.index, s.segment, s.is_word_like) for s in words.segment("\u65E5\u672C\u8A9E")]
        assert got == [
            (0, "\u65E5", True),
            (1, "\u672C", True),
            (2, "\u8A9E", True),
        ]

    def test_hiragana_and_thai_letters_come_back_not_word_like(self) -> None:
        # Rule-based UAX #29 gives them WB class Other, so is_word_like is False
        # where a dictionary segment is word-like (external probe).
        hiragana = "\u3053\u3093\u306B\u3061\u306F"
        thai = "\u0E2A\u0E27\u0E31\u0E2A\u0E14\u0E35"
        assert not any(s.is_word_like for s in words.segment(hiragana))
        assert not any(s.is_word_like for s in words.segment(thai))
        # Grapheme boundaries are dictionary-free - these match the Unicode rules exactly.
        assert len(list(graphemes.segment(hiragana))) == 5
        assert [s.index for s in graphemes.segment(thai)] == [0, 1, 3, 4]
