# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Script detection covers ASCII fast paths and mixed-script input."""

from unified_libs.textprep.analysis import _contains_arabic_script, is_cjk

from solidwriting.layout.prepare_cache import _has_arabic, _has_hangul, _has_hebrew


def test_script_detection_ascii_and_mixed_unicode() -> None:
    for text in ("", "".join(map(chr, range(128))), "ordinary ASCII text"):
        assert not is_cjk(text)
        assert not _contains_arabic_script(text)

    for text, cjk, arabic in (
        ("latin é", False, False),
        ("prefix 中 suffix", True, False),
        ("prefix ع suffix", False, True),
        ("a 中 ع z", True, True),
        ("a \U00020000 z", True, False),
    ):
        assert is_cjk(text) is cjk
        assert _contains_arabic_script(text) is arabic


def test_run_script_scan_answers_ascii_without_a_character_walk() -> None:
    """The per-run Arabic/Hangul/Hebrew probes short-circuit on ASCII."""
    ascii_text = "plain ASCII text"
    assert not _has_arabic(ascii_text)
    assert not _has_hangul(ascii_text)
    assert not _has_hebrew(ascii_text)
    # Non-ASCII Latin still reaches the ranges and stays False.
    assert not _has_arabic("Größe café")
    assert not _has_hangul("Größe café")
    assert not _has_hebrew("Größe café")
    # Each script is still recognised next to Latin.
    assert _has_arabic("a ع z")
    assert _has_hangul("a 각 z")
    assert _has_hebrew("a א z")
    # A code point below the first Hangul block is not Hangul.
    assert not _has_hangul("a \u0fff z")
