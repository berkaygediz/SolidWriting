# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Automatic hyphenation: the committed break table, OOXML's rules, and the layout hook.

Inventory (9 tests): table answer (1), minimum run on each side (1), unknown word
(1), soft-hyphen insertion (1), committed data (1), settings decode (1), settings
round-trip (1), fragment offset mapping (1), measured-copy injection (1).
Skips: none.
"""

from __future__ import annotations

import pytest
from unified_libs.hyphenation import (
    MIN_LEFT,
    MIN_RIGHT,
    SOFT_HYPHEN,
    break_positions,
    hyphenate_text,
    table_word_count,
)

from solidwriting.formats.docx.pipeline import parse_settings
from solidwriting.formats.docx.settings_xml import SettingsXmlOptions, settings_xml
from solidwriting.layout.engine import _map_fragment_to_run
from solidwriting.model.document import Run
from tests.test_engine import CHAR


def test_breaks_a_word_at_the_points_the_table_lists():
    assert break_positions("position") == (4,)
    assert break_positions("standardization")[:2] == (5, 8)
    assert break_positions("record") == (3,)


def test_keeps_three_letters_on_each_side_of_a_break():
    for word in ("standardization", "international", "documentation"):
        for point in break_positions(word):
            assert point >= MIN_LEFT
            assert len(word) - point >= MIN_RIGHT


def test_answers_a_word_the_table_does_not_know_with_no_break():
    assert break_positions("zzqxjv") == ()
    assert break_positions("through") == ()


def test_inserts_a_soft_hyphen_into_a_copy_of_the_text():
    text = "There is no anchor position."
    assert hyphenate_text(text) == f"There is no anchor posi{SOFT_HYPHEN}tion."
    assert text == "There is no anchor position."
    # Nothing to break: the same string object comes back.
    assert hyphenate_text("a b c") == "a b c"


def test_the_committed_table_holds_the_declared_number_of_words():
    assert table_word_count() == 158713
    assert break_positions("a") == ()


def test_reads_the_documents_hyphenation_settings():
    parsed = parse_settings(
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:autoHyphenation/>"
        '<w:hyphenationZone w:val="425"/>'
        '<w:consecutiveHyphenLimit w:val="3"/>'
        "<w:doNotHyphenateCaps/>"
        "</w:settings>"
    )
    assert parsed.auto_hyphenation is True
    assert parsed.hyphenation_zone_px == pytest.approx(28.33, abs=0.01)
    assert parsed.consecutive_hyphen_limit == 3
    assert parsed.do_not_hyphenate_caps is True
    # The four children are modeled, so they never ride the verbatim capture.
    assert parsed.settings_extra_xml == ()


def test_writes_the_documents_hyphenation_settings_back():
    xml = settings_xml(
        SettingsXmlOptions(
            even_and_odd=False,
            auto_hyphenation=True,
            hyphenation_zone_px=28.33,
            consecutive_hyphen_limit=2,
            do_not_hyphenate_caps=True,
        )
    )
    parsed = parse_settings(xml)
    assert parsed.auto_hyphenation is True
    assert parsed.hyphenation_zone_px == pytest.approx(28.33, abs=0.01)
    assert parsed.consecutive_hyphen_limit == 2
    assert parsed.do_not_hyphenate_caps is True


def test_maps_a_discretionary_hyphen_fragment_to_the_words_continuation():
    # The line breaker appends the hyphen; the model text has none.
    start, end, mapped = _map_fragment_to_run("position.", 0, "posi-")
    assert (start, end) == (0, 4)
    assert mapped is not None
    # The continuation still starts at the model offset the break happened at.
    assert _map_fragment_to_run("position.", end, "tion.") == (4, 9, None)


def test_injects_breaks_into_the_measured_copy_of_a_run_only():
    from solidwriting.layout.prepare_cache import _to_items

    run = Run(text="standardization documentation representation", style=CHAR)
    items = _to_items((run,), hyphenate=True)
    assert SOFT_HYPHEN in items[0].text
    assert items[0].text.replace(SOFT_HYPHEN, "") == run.text
    assert _to_items((run,), hyphenate=False)[0].text == run.text
