# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""

Pure unit tests for :mod:`solidwriting.model.note_numbering` - the typed view
of ``w:footnotePr`` / ``w:endnotePr`` fragments and the ``(n, fmt) -> str``
marker mapping. No Qt, no layout, no document model.
"""

from __future__ import annotations

import pytest

from solidwriting.model.note_numbering import (
    KNOWN_NUM_FORMATS,
    NoteNumberFormat,
    absolute_note_number,
    first_note_numbering,
    format_note_number,
    parse_note_numbering,
)

# ---------------------------------------------------------------------------
# format_note_number - every allowlisted token
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("n", "expected"),
    [(1, "1"), (2, "2"), (9, "9"), (10, "10"), (42, "42"), (1000, "1000")],
)
def test_decimal(n: int, expected: str) -> None:
    assert format_note_number(n, "decimal") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [(1, "01"), (9, "09"), (10, "10"), (99, "99"), (100, "100"), (123, "123")],
)
def test_decimal_zero_pads_to_two(n: int, expected: str) -> None:
    assert format_note_number(n, "decimalZero") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, "a"),
        (25, "y"),
        (26, "z"),
        (27, "aa"),
        (28, "ab"),
        (51, "ay"),
        (52, "az"),
        (53, "ba"),
        (702, "zz"),
        (703, "aaa"),
    ],
)
def test_lower_letter_excel_column_cycle(n: int, expected: str) -> None:
    assert format_note_number(n, "lowerLetter") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, "A"),
        (26, "Z"),
        (27, "AA"),
        (28, "AB"),
        (52, "AZ"),
        (53, "BA"),
    ],
)
def test_upper_letter_excel_column_cycle(n: int, expected: str) -> None:
    assert format_note_number(n, "upperLetter") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, "i"),
        (3, "iii"),
        (4, "iv"),
        (9, "ix"),
        (14, "xiv"),
        (39, "xxxix"),
        (44, "xliv"),
        (90, "xc"),
        (400, "cd"),
        (1994, "mcmxciv"),
        (3999, "mmmcmxcix"),
    ],
)
def test_lower_roman(n: int, expected: str) -> None:
    assert format_note_number(n, "lowerRoman") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [(1, "I"), (4, "IV"), (9, "IX"), (39, "XXXIX"), (1994, "MCMXCIV"), (3999, "MMMCMXCIX")],
)
def test_upper_roman(n: int, expected: str) -> None:
    assert format_note_number(n, "upperRoman") == expected


def test_roman_falls_back_to_decimal_beyond_3999() -> None:
    assert format_note_number(4000, "lowerRoman") == "4000"
    assert format_note_number(4000, "upperRoman") == "4000"


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, "א"),
        (2, "ב"),
        (9, "ט"),
        (10, "י"),
        (11, "כ"),
        (17, "פ"),
        (22, "ת"),
        (23, "אא"),
        (24, "אב"),
    ],
)
def test_hebrew_letters(n: int, expected: str) -> None:
    assert format_note_number(n, "hebrew") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, "*"),
        (2, "†"),
        (3, "‡"),
        (4, "§"),
        (5, "¶"),
        (6, "‖"),
        (7, "**"),
        (8, "††"),
        (12, "‖‖"),
        (13, "***"),
    ],
)
def test_asterisk_cycles_word_sequence_with_doubling(n: int, expected: str) -> None:
    assert format_note_number(n, "asterisk") == expected


@pytest.mark.parametrize(("n", "expected"), [(1, "-1-"), (12, "-12-")])
def test_number_in_dash(n: int, expected: str) -> None:
    assert format_note_number(n, "numberInDash") == expected


@pytest.mark.parametrize(("n", "expected"), [(1, "(1)"), (7, "(7)"), (123, "(123)")])
def test_number_in_circle_falls_back_to_parenthesized(n: int, expected: str) -> None:
    # The circled digits need a font with the full range; the documented
    # fallback is parenthesized decimal.
    assert format_note_number(n, "numberInCircle") == expected


def test_unknown_token_falls_back_to_decimal() -> None:
    assert format_note_number(7, "klingon") == "7"
    assert format_note_number(7, "") == "7"
    assert format_note_number(7, "decimalFoo") == "7"


def test_absent_token_falls_back_to_decimal() -> None:
    assert format_note_number(3, None) == "3"


def test_non_positive_number_is_returned_as_decimal() -> None:
    assert format_note_number(0, "lowerLetter") == "0"
    assert format_note_number(-3, "lowerRoman") == "-3"


def test_every_allowlisted_token_is_implemented() -> None:
    # Guard against adding a token to the allowlist without a formatter.
    for token in KNOWN_NUM_FORMATS:
        assert format_note_number(2, token) != ""


# ---------------------------------------------------------------------------
# absolute_note_number - numStart offset application
# ---------------------------------------------------------------------------


def test_absolute_note_number_defaults_to_one_based_ordinal() -> None:
    cfg = NoteNumberFormat()
    assert absolute_note_number(1, cfg) == 1
    assert absolute_note_number(3, cfg) == 3


def test_absolute_note_number_applies_num_start() -> None:
    cfg = NoteNumberFormat(num_start=5)
    assert absolute_note_number(1, cfg) == 5
    assert absolute_note_number(3, cfg) == 7


def test_absolute_note_number_composes_with_format() -> None:
    cfg = NoteNumberFormat(num_fmt="lowerLetter", num_start=5)
    assert format_note_number(absolute_note_number(1, cfg), cfg.num_fmt) == "e"
    assert format_note_number(absolute_note_number(2, cfg), cfg.num_fmt) == "f"


# ---------------------------------------------------------------------------
# parse_note_numbering - the typed read of the verbatim fragment
# ---------------------------------------------------------------------------


def test_parse_full_footnote_pr() -> None:
    cfg = parse_note_numbering(
        '<w:footnotePr><w:numFmt w:val="lowerLetter"/>'
        '<w:numStart w:val="3"/>'
        '<w:numRestart w:val="eachSect"/>'
        '<w:pos w:val="beneathText"/></w:footnotePr>'
    )
    assert cfg == NoteNumberFormat(
        num_fmt="lowerLetter", num_start=3, num_restart="eachSect", pos="beneathText"
    )


def test_parse_endnote_pr_fragment() -> None:
    cfg = parse_note_numbering(
        '<w:endnotePr><w:numFmt w:val="upperRoman"/><w:numStart w:val="9"/>'
        "</w:endnotePr>"
    )
    assert cfg is not None
    assert cfg.num_fmt == "upperRoman"
    assert cfg.num_start == 9


def test_parse_none_and_empty_fragment_are_the_default() -> None:
    assert parse_note_numbering(None) == NoteNumberFormat()
    assert parse_note_numbering("") == NoteNumberFormat()
    assert parse_note_numbering("   ") == NoteNumberFormat()


def test_parse_bare_note_pr_is_a_declaration_with_defaults() -> None:
    cfg = parse_note_numbering("<w:footnotePr/>")
    assert cfg == NoteNumberFormat()


def test_parse_corrupt_fragment_returns_none() -> None:
    assert parse_note_numbering("<w:footnotePr><w:numFmt") is None
    assert parse_note_numbering("<w:footnotePr>not-closed") is None
    assert parse_note_numbering("plain text") is None


def test_parse_fragment_without_a_note_pr_element_returns_none() -> None:
    assert parse_note_numbering('<w:sectPr><w:numFmt w:val="decimal"/></w:sectPr>') is None
    assert parse_note_numbering("<w:numFmt w:val=\"decimal\"/>") is None


def test_unknown_num_fmt_keeps_the_raw_token_but_formats_as_decimal() -> None:
    cfg = parse_note_numbering('<w:footnotePr><w:numFmt w:val="klingon"/></w:footnotePr>')
    assert cfg is not None
    assert cfg.num_fmt == "klingon"
    assert format_note_number(4, cfg.num_fmt) == "4"


def test_non_integer_num_start_is_dropped_not_fatal() -> None:
    cfg = parse_note_numbering(
        '<w:footnotePr><w:numFmt w:val="lowerLetter"/><w:numStart w:val="x"/>'
        "</w:footnotePr>"
    )
    assert cfg is not None
    assert cfg.num_fmt == "lowerLetter"
    assert cfg.num_start is None


def test_invalid_restart_and_position_tokens_are_dropped() -> None:
    cfg = parse_note_numbering(
        '<w:footnotePr><w:numRestart w:val="hourly"/><w:pos w:val="sideways"/>'
        "</w:footnotePr>"
    )
    assert cfg is not None
    assert cfg.num_restart is None
    assert cfg.pos is None


def test_first_token_of_each_child_wins() -> None:
    cfg = parse_note_numbering(
        '<w:footnotePr><w:numFmt w:val="lowerLetter"/>'
        '<w:numFmt w:val="upperRoman"/></w:footnotePr>'
    )
    assert cfg is not None
    assert cfg.num_fmt == "lowerLetter"


# ---------------------------------------------------------------------------
# first_note_numbering - the document-global resolution
# ---------------------------------------------------------------------------


def test_first_declaring_fragment_wins() -> None:
    cfg = first_note_numbering(
        [
            '<w:footnotePr><w:numFmt w:val="lowerLetter"/></w:footnotePr>',
            '<w:footnotePr><w:numFmt w:val="upperRoman"/></w:footnotePr>',
        ]
    )
    assert cfg.num_fmt == "lowerLetter"


def test_corrupt_fragments_are_skipped() -> None:
    cfg = first_note_numbering(
        ["<w:footnotePr><w:numFmt", '<w:footnotePr><w:numFmt w:val="hebrew"/></w:footnotePr>']
    )
    assert cfg.num_fmt == "hebrew"


def test_no_declaration_yields_the_decimal_default() -> None:
    assert first_note_numbering([]) == NoteNumberFormat()
    assert first_note_numbering([None, ""]) == NoteNumberFormat()
    assert first_note_numbering(["<w:footnotePr><w:numFmt"]) == NoteNumberFormat()
