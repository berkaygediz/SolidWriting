# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.layout.prepare_cache."""

from __future__ import annotations

from dataclasses import replace

import pytest
from unified_libs.math.math_ast import MathEquation, MathRow
from unified_libs.textprep.rich_inline import RichInlineItem
from unified_libs.unicode_text.utf16 import u16_len

import solidwriting.layout.prepare_cache as pc
from solidwriting.layout.prepare_cache import (
    PrepareCache,
    apply_case_transforms,
    prepare_run_segment,
    prepare_runs,
    script_split_runs,
    segment_runs,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import Paragraph, Run

pytestmark = pytest.mark.usefixtures("_reset_prepare_cache_state")

STYLE = DEFAULT_CHAR_STYLE


@pytest.fixture
def _reset_prepare_cache_state():
    """Module-level fallback/locale state must not leak across tests."""
    yield
    pc.set_active_cjk_fallback(None)
    pc.set_active_arabic_fallback(None)
    pc.set_active_hangul_fallback(None)
    pc.set_active_hebrew_fallback(None)


# ---------------------------------------------------------------------------
# segmentRuns - the \v soft-break offset law.


def test_segment_runs_no_break_is_single_segment():
    runs = (Run(text="hello", style=STYLE),)
    segs = segment_runs(runs)
    assert len(segs) == 1
    assert segs[0].start_offset == 0
    assert segs[0].runs == runs


def test_segment_runs_splits_at_v_with_plus_one_offset():
    segs = segment_runs((Run(text="ab\vc", style=STYLE),))
    assert len(segs) == 2
    assert segs[0].start_offset == 0
    assert segs[0].runs == (Run(text="ab", style=STYLE),)
    # \v occupies one UTF-16 unit → segment 1 starts at 2 + 1.
    assert segs[1].start_offset == 3
    assert segs[1].runs == (Run(text="c", style=STYLE),)


def test_segment_runs_leading_v_yields_empty_first_segment():
    segs = segment_runs((Run(text="\vabc", style=STYLE),))
    assert len(segs) == 2
    assert segs[0].start_offset == 0
    assert segs[0].runs == ()
    assert segs[1].start_offset == 1
    assert segs[1].runs == (Run(text="abc", style=STYLE),)


def test_segment_runs_astral_counts_two_utf16_units():
    # 👍 is 2 UTF-16 units; \v sits at index 2, next segment starts at 3.
    segs = segment_runs((Run(text="\U0001F44D\vx", style=STYLE),))
    assert segs[0].start_offset == 0
    assert u16_len("\U0001F44D") == 2
    assert segs[1].start_offset == 3


def test_segment_runs_spans_run_boundaries():
    segs = segment_runs((Run(text="ab", style=STYLE), Run(text="c\vd", style=STYLE)))
    assert len(segs) == 2
    assert segs[0].runs == (Run(text="ab", style=STYLE), Run(text="c", style=STYLE))
    assert segs[0].start_offset == 0
    assert segs[1].runs == (Run(text="d", style=STYLE),)
    assert segs[1].start_offset == 4


def test_segment_runs_drops_v_from_run_text():
    segs = segment_runs((Run(text="a\vb", style=STYLE),))
    joined = "".join(r.text for seg in segs for r in seg.runs)
    assert "\v" not in joined
    assert joined == "ab"


# ---------------------------------------------------------------------------
# script_split_runs - fallback script boundaries.


def test_script_split_no_fallbacks_is_identity():
    runs = (Run(text="a你b", style=STYLE),)
    out = script_split_runs(runs)
    assert out is runs  


def test_script_split_empty_tuple():
    assert script_split_runs(()) == ()


def test_script_split_cjk_boundary_retargets_family():
    pc.set_active_cjk_fallback("FbCjk")
    run = Run(text="ab你cd", style=STYLE)
    out = script_split_runs((run,))
    assert [r.text for r in out] == ["ab", "你", "cd"]
    assert out[0].style is STYLE
    assert out[1].style.font_family == "FbCjk"
    assert out[2].style is STYLE
    # Offset-transparent: concatenated text unchanged.
    assert "".join(r.text for r in out) == run.text


def test_script_split_arabic_and_hebrew_boundaries():
    pc.set_active_arabic_fallback("FbArab")
    pc.set_active_hebrew_fallback("FbHebr")
    # Arabic (0600) then Hebrew (05D0) then Latin.
    run = Run(text="مאA", style=STYLE)
    out = script_split_runs((run,))
    assert [r.text for r in out] == ["م", "א", "A"]
    assert out[0].style.font_family == "FbArab"
    assert out[1].style.font_family == "FbHebr"
    assert out[2].style is STYLE


def test_script_split_skips_run_already_in_fallback_family():
    pc.set_active_cjk_fallback("FbCjk")
    style = replace(STYLE, font_family="FbCjk")
    run = Run(text="你", style=style)
    out = script_split_runs((run,))
    assert out == (run,)


def test_script_split_skips_run_without_matching_script():
    pc.set_active_cjk_fallback("FbCjk")
    run = Run(text="latin only", style=STYLE)
    out = script_split_runs((run,))
    assert out == (run,)


def test_script_split_empty_text_run_passes_through():
    pc.set_active_cjk_fallback("FbCjk")
    run = Run(text="", style=STYLE)
    out = script_split_runs((run,))
    assert out == (run,)


def test_script_split_arabic_presentation_forms_block():
    pc.set_active_arabic_fallback("FbArab")
    # U+FE8E ARABIC LETTER ALEF FINAL FORM (Presentation Forms-B, FE70-FEFF).
    run = Run(text="x\uFE8Ey", style=STYLE)
    out = script_split_runs((run,))
    assert [r.text for r in out] == ["x", "\uFE8E", "y"]
    assert out[1].style.font_family == "FbArab"


def test_fallback_setters_trim_and_treat_blank_as_none():
    pc.set_active_cjk_fallback("  FbCjk  ")
    assert pc._active_cjk_fallback == "FbCjk"
    pc.set_active_cjk_fallback("   ")
    assert pc._active_cjk_fallback is None
    pc.set_active_cjk_fallback(None)
    assert pc._active_cjk_fallback is None
    pc.set_active_arabic_fallback("")
    assert pc._active_arabic_fallback is None
    pc.set_active_hebrew_fallback(" FbHebr ")
    assert pc._active_hebrew_fallback == "FbHebr"


def test_apply_cjk_locale_is_idempotent_per_value(monkeypatch):
    calls: list[object] = []
    clears: list[int] = []
    monkeypatch.setattr(pc, "set_analysis_locale", lambda loc: calls.append(loc))
    monkeypatch.setattr(pc, "clear_analysis_caches", lambda: clears.append(1))
    # First call applies even if a previous test already applied something.
    pc._last_locale = None
    pc._last_locale_applied = False
    pc.apply_cjk_locale("zh")
    pc.apply_cjk_locale("zh")  # idempotent - no re-apply, no cache thrash
    assert calls == ["zh"]
    assert len(clears) == 1
    pc.apply_cjk_locale("ja")  # changed → applies again
    assert calls == ["zh", "ja"]
    assert len(clears) == 2


# ---------------------------------------------------------------------------
# applyCaseTransforms - w:caps / w:smallCaps (offset-transparent baking).


def test_case_no_flags_returns_same_tuple():
    runs = (Run(text="hello", style=STYLE),)
    assert apply_case_transforms(runs) is runs


def test_case_caps_uppercases_and_clears_flag():
    style = replace(STYLE, caps=True)
    out = apply_case_transforms((Run(text="hello WoRLD", style=style),))
    assert len(out) == 1
    assert out[0].text == "HELLO WORLD"
    assert out[0].style.caps is None
    assert out[0].style.small_caps is None


def test_case_caps_keeps_expanding_chars_as_authored():
    # The sharp s uppercases to "SS" (2 UTF-16 units), so substitution is
    # refused and offsets stay 1:1.
    style = replace(STYLE, caps=True)
    out = apply_case_transforms((Run(text="stra\u00DFe", style=style),))
    assert out[0].text == "STRA\u00DFE"
    assert u16_len(out[0].text) == u16_len("stra\u00DFe")


def test_case_caps_is_length_preserving_for_offsets():
    style = replace(STYLE, caps=True)
    text = "café \U0001F44D ÀÉÎÕÜ"
    out = apply_case_transforms((Run(text=text, style=style),))
    assert u16_len(out[0].text) == u16_len(text)


def test_case_small_caps_splits_reduced_and_full_runs():
    style = replace(STYLE, small_caps=True, font_size_px=10.0)
    out = apply_case_transforms((Run(text="HeLLo", style=style),))
    # H full / E reduced / LL full / O reduced (uppercased letters unchanged).
    assert [r.text for r in out] == ["H", "E", "LL", "O"]
    assert out[0].style.font_size_px == 10.0
    assert out[1].style.font_size_px == pc._r2(10.0 * pc.SMALL_CAPS_SCALE)
    assert out[2].style.font_size_px == 10.0
    assert out[3].style.font_size_px == pc._r2(10.0 * pc.SMALL_CAPS_SCALE)
    assert all(r.style.small_caps is None for r in out)
    assert "".join(r.text for r in out) == "HELLO"


def test_case_small_caps_all_lower_single_reduced_run():
    style = replace(STYLE, small_caps=True, font_size_px=20.0)
    out = apply_case_transforms((Run(text="hello", style=style),))
    assert len(out) == 1
    assert out[0].text == "HELLO"
    assert out[0].style.font_size_px == pc._r2(20.0 * pc.SMALL_CAPS_SCALE)  # 16.0


def test_case_small_caps_keeps_combining_mark_with_base():
    # Decomposed "ä" = a + U+0308: grapheme cluster stays one reduced piece so
    # the accent never detaches from its base letter.
    style = replace(STYLE, small_caps=True, font_size_px=20.0)
    out = apply_case_transforms((Run(text="a\u0308", style=style),))
    assert len(out) == 1
    assert out[0].text == "A\u0308"
    assert out[0].style.font_size_px == pc._r2(20.0 * pc.SMALL_CAPS_SCALE)


def test_case_small_caps_takes_precedence_over_caps():
    style = replace(STYLE, caps=True, small_caps=True, font_size_px=20.0)
    out = apply_case_transforms((Run(text="hi", style=style),))
    assert len(out) == 1
    assert out[0].text == "HI"
    assert out[0].style.font_size_px != 20.0  # reduced path won


def test_case_equation_runs_untouched():
    eq = MathEquation(root=MathRow(children=()), display=False)
    style = replace(STYLE, caps=True, small_caps=True, equation=eq)
    run = Run(text="x", style=style)
    assert apply_case_transforms((run,)) == (run,)


def test_case_empty_text_run_passes_through():
    style = replace(STYLE, caps=True)
    run = Run(text="", style=style)
    assert apply_case_transforms((run,)) == (run,)


def test_r2_rounds_half_up():
    # half-up rounding of 12.5 = 13 (banker's rounding would give 12).
    assert pc._r2(0.125) == 0.13
    assert pc._r2(10.0 * 0.78) == 7.8


# ---------------------------------------------------------------------------
# toItems via prepare_run_segment/prepare_runs - hidden, letterSpacing, equation.


def test_to_items_hidden_run_emits_empty_text_but_keeps_item():
    style = replace(STYLE, hidden=True, letter_spacing_px=3.0)
    items = pc._to_items((Run(text="secret", style=style), Run(text="shown", style=STYLE)))
    # Item count lines up with the run count (hidden runs stay in the list).
    assert len(items) == 2
    assert items[0].text == ""
    assert items[1].text == "shown"


def test_to_items_letter_spacing_forwarded_only_when_visible():
    style = replace(STYLE, letter_spacing_px=2.5)
    items = pc._to_items((Run(text="ab", style=style),))
    assert items[0].letter_spacing == 2.5
    hidden = replace(style, hidden=True)
    items_h = pc._to_items((Run(text="ab", style=hidden),))
    assert items_h[0].letter_spacing is None


def test_to_items_equation_is_atomic_with_signed_extra_width():
    from unified_libs.math.layout import equation_box

    from solidwriting.layout.clones import MATH_FONT_FAMILY, char_style_to_font
    from solidwriting.layout.metrics import measure_text_width

    eq = MathEquation(root=MathRow(children=()), display=False)
    style = replace(STYLE, equation=eq)
    run = Run(text="\uFFFC", style=style)
    item = pc._to_items((run,))[0]
    assert item.break_ == "never"
    font = char_style_to_font(style)
    box = equation_box(eq, MATH_FONT_FAMILY, style.font_size_px)
    sentinel_w = measure_text_width(run.text, font)
    # Signed delta - no max(0, …) clamp.
    assert item.extra_width == box.width - sentinel_w


def test_to_items_equation_hidden_falls_through_to_plain():
    eq = MathEquation(root=MathRow(children=()), display=False)
    style = replace(STYLE, equation=eq, hidden=True)
    item = pc._to_items((Run(text="\uFFFC", style=style),))[0]
    # Hidden → plain branch: empty text, no atomic break, no extra width.
    assert item.break_ is None
    assert item.extra_width is None
    assert item.text == ""


def _items_for(run: Run) -> tuple[RichInlineItem, ...]:
    """Build items through the real pipeline helpers (script/case first)."""
    return pc._to_items(script_split_runs(apply_case_transforms((run,))))


# ---------------------------------------------------------------------------
# prepare_run_segment - returns the split list callers must map against.


def test_prepare_run_segment_returns_case_split_runs():
    style = replace(STYLE, caps=True)
    res = prepare_run_segment((Run(text="ab", style=style),))
    assert res.runs[0].text == "AB"
    assert res.runs[0].style.caps is None
    assert len(res.prepared.items) == len(res.runs)


def test_prepare_run_segment_maps_items_to_returned_runs():
    pc.set_active_cjk_fallback("FbCjk")
    style = replace(STYLE, caps=True)
    res = prepare_run_segment((Run(text="a你", style=style),))
    # caps uppercases, then CJK split → two runs, two items.
    assert [r.text for r in res.runs] == ["A", "你"]
    assert len(res.prepared.items) == len(res.runs)
    assert res.prepared.items_by_source_item_index[1] is not None


def test_prepare_runs_returns_prepared_only():
    # prepare_runs = prepare_run_segment().prepared (tab-stop pieces path).
    a = prepare_runs((Run(text="ab", style=STYLE),))
    b = prepare_run_segment((Run(text="ab", style=STYLE),))
    assert len(a.items) == len(b.prepared.items)
    assert len(a.items) == 1


# ---------------------------------------------------------------------------
# PrepareCache - revision-keyed, evict/clear/retainOnly.


def _para(pid: str, revision: int, text: str = "hi") -> Paragraph:
    return Paragraph(
        id=pid, revision=revision, runs=(Run(text=text, style=STYLE),), style=DEFAULT_PARA_STYLE
    )


def test_cache_returns_prepared_segments():
    from solidwriting.layout.clones import char_style_to_font
    from solidwriting.layout.metrics import measure_text_width

    cache = PrepareCache()
    segs = cache.get(_para("p1", 1))
    assert len(segs) == 1
    assert segs[0].start_offset == 0
    item = segs[0].prepared.items[0]
    assert item.natural_width == measure_text_width("hi", char_style_to_font(STYLE))


def test_cache_hit_same_revision_is_cached_identity():
    cache = PrepareCache()
    p = _para("p1", 1)
    first = cache.get(p)
    second = cache.get(p)
    assert first is second  # same tuple object - no re-prepare.


def test_cache_revision_change_invalidates():
    cache = PrepareCache()
    from solidwriting.layout.clones import char_style_to_font
    from solidwriting.layout.metrics import measure_text_width

    cache.get(_para("p1", 1, "one"))
    segs = cache.get(_para("p1", 2, "two"))
    item = segs[0].prepared.items[0]
    assert item.natural_width == measure_text_width("two", char_style_to_font(STYLE))


def test_cache_segments_split_at_v_with_global_offsets():
    cache = PrepareCache()
    p = Paragraph(
        id="p1",
        revision=1,
        runs=(Run(text="ab\vc", style=STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    segs = cache.get(p)
    assert [s.start_offset for s in segs] == [0, 3]
    assert len(segs[0].prepared.items) == 1
    assert len(segs[1].prepared.items) == 1


def test_cache_evict_removes_single_entry():
    cache = PrepareCache()
    cache.get(_para("p1", 1))
    cache.get(_para("p2", 1))
    cache.evict("p1")
    a = cache.get(_para("p1", 1))
    b = cache.get(_para("p2", 1))
    assert a is not b  # p1 was evicted → re-prepared (new tuple).
    # p2 still cached:
    assert cache.get(_para("p2", 1)) is b


def test_cache_clear_drops_everything():
    cache = PrepareCache()
    before = cache.get(_para("p1", 1))
    cache.clear()
    after = cache.get(_para("p1", 1))
    assert after is not before  # re-prepared after clear (importer re-mint ids).


def test_cache_retain_only_bounds_to_live_blocks():
    cache = PrepareCache()
    cache.get(_para("p1", 1))
    cache.get(_para("p2", 1))
    kept = cache.get(_para("p2", 1))
    cache.retain_only({"p2"})
    assert cache.get(_para("p2", 1)) is kept  # p2 survived.
    stale = cache.get(_para("p1", 1))  # p1 was dropped → re-prepared.
    assert cache.get(_para("p1", 1)) is stale  # …and re-cached.
    assert cache.get(_para("p2", 1)) is kept


def test_cache_lru_cap_evicts_the_coldest_and_re_prepares_it():
    """The bounded map drops the oldest entry past the cap, not the newest."""
    cache = PrepareCache(max_entries=2)
    first = cache.get(_para("p1", 1))
    cache.get(_para("p2", 1))
    cache.get(_para("p3", 1))  # over cap → p1 (coldest) evicted.
    assert len(cache._map) == 2
    rebuilt = cache.get(_para("p1", 1))
    assert rebuilt is not first  # evicted → NEW tuple (identity contract).
    assert cache.get(_para("p3", 1)) is cache.get(_para("p3", 1))  # p3 cached.


def test_cache_a_hit_refreshes_recency_so_hot_entries_survive_the_cap():
    cache = PrepareCache(max_entries=2)
    hot = cache.get(_para("p1", 1))
    cache.get(_para("p2", 1))
    assert cache.get(_para("p1", 1)) is hot  # hit → p1 becomes newest.
    cache.get(_para("p3", 1))  # evicts p2 (now coldest), not p1.
    assert cache.get(_para("p1", 1)) is hot  # still cached.


def test_cache_no_cap_when_max_entries_is_none():
    cache = PrepareCache(max_entries=None)
    for i in range(10):
        cache.get(_para(f"p{i}", 1))
    assert len(cache._map) == 10  # unbounded opt-out keeps every entry.


# ---------------------------------------------------------------------------
# Hangul fallback - script split boundaries.


def test_script_split_hangul_boundary_retargets_family():
    pc.set_active_hangul_fallback("FbHang")
    run = Run(text="ab\ud55cbd", style=STYLE)
    out = script_split_runs((run,))
    assert [r.text for r in out] == ["ab", "\ud55c", "bd"]
    assert out[0].style is STYLE
    assert out[1].style.font_family == "FbHang"
    assert out[2].style is STYLE
    # Offset-transparent: concatenated text unchanged.
    assert "".join(r.text for r in out) == run.text


def test_script_split_hangul_compatibility_jamo_block():
    pc.set_active_hangul_fallback("FbHang")
    # U+3131 HANGUL LETTER KIYEOK (Hangul Compatibility Jamo, 3130-318F).
    run = Run(text="x\u3131y", style=STYLE)
    out = script_split_runs((run,))
    assert [r.text for r in out] == ["x", "\u3131", "y"]
    assert out[1].style.font_family == "FbHang"


def test_script_split_all_four_fallbacks_active_with_hangul():
    pc.set_active_cjk_fallback("FbCjk")
    pc.set_active_arabic_fallback("FbArab")
    pc.set_active_hangul_fallback("FbHang")
    pc.set_active_hebrew_fallback("FbHebr")
    # Latin, CJK, Latin, Hangul, Latin, Arabic, Latin, Hebrew, Latin.
    run = Run(text="a\u4E2Db\ud55Cc\u0645d\u05D0e", style=STYLE)
    out = script_split_runs((run,))
    assert [r.text for r in out] == [
        "a",
        "\u4E2D",
        "b",
        "\ud55c",
        "c",
        "\u0645",
        "d",
        "\u05D0",
        "e",
    ]
    families = [r.style.font_family for r in out]
    assert families[1] == "FbCjk"
    assert families[3] == "FbHang"
    assert families[5] == "FbArab"
    assert families[7] == "FbHebr"


def test_hangul_fallback_setter_trims_and_treats_blank_as_none():
    pc.set_active_hangul_fallback("  FbHang  ")
    assert pc._active_hangul_fallback == "FbHang"
    pc.set_active_hangul_fallback("   ")
    assert pc._active_hangul_fallback is None
    pc.set_active_hangul_fallback(None)
    assert pc._active_hangul_fallback is None
