# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for underline paint decisions.

Paint-decision layer for underline styles: ``run_paint`` resolves the line
style + colour both painters consume, and ``underline_plan`` /
``underline_wave_points`` turn a style into the concrete strokes the canvas
renderer and PDF painter share. These are the metric-neutral "what does the
rule look like" decisions - pure, so they pin double/dotted/dashed/wave without
a canvas."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.layout.paint_style import run_paint, underline_plan, underline_wave_points
from solidwriting.model.document import CharStyle

# --- builders --------------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)


# ---------------------------------------------------------------------------


def test_carries_the_runs_underline_style_and_follows_the_text_colour_by_default():
    """
    "carries the run's underline style and follows the text colour by default"
    """
    rp = run_paint(replace(CHAR, underline=True, underline_style="double"))
    assert rp.underline is True
    assert rp.underline_style == "double"
    assert rp.underline_color == "#202124"  # no explicit colour → text colour


def test_uses_an_explicit_underline_colour_when_set():
    """
    "uses an explicit underline colour when set"
    """
    rp = run_paint(
        replace(CHAR, underline=True, underline_style="wave", underline_color="#d93025")
    )
    assert rp.underline_color == "#d93025"


def test_defaults_a_styleless_underline_to_a_plain_single_line():
    """
    "defaults a styleless underline to a plain single line"
    """
    assert run_paint(replace(CHAR, underline=True)).underline_style == "single"


def test_keeps_the_runs_own_underline_on_external_links_for_word_parity():
    """
    "keeps the run's own underline on external links (OOXML parity)"

    OOXML paints an external link with the run's own style - no forced link
    affordance (COM: ``Font.Color = wdColorAutomatic``, no rStyle on the
    hyperlink runs) - so an explicit wave/colour survives untouched.
    """
    rp = run_paint(
        replace(
            CHAR,
            link="https://example.com",
            underline=True,
            underline_style="wave",
            underline_color="#d93025",
        )
    )
    assert rp.underline is True
    assert rp.underline_style == "wave"  # the run keeps its own rule style
    assert rp.underline_color == "#d93025"  # and its own colour
    assert rp.external_link  # the PDF still attaches the URI annotation


def test_adds_no_link_affordance_when_the_run_has_no_underline():
    """
    "adds no link affordance when the run has no underline (OOXML parity)"
    """
    rp = run_paint(replace(CHAR, link="https://example.com", underline=False))
    assert rp.underline is False  # OOXML would paint plain text here
    assert rp.color == CHAR.color  # and the model's own colour


# ---------------------------------------------------------------------------


def test_double_draws_two_parallel_solid_lines():
    """
    "double draws two parallel solid lines"
    """
    p = underline_plan("double", 16)
    assert p.double is True
    assert p.wave is False
    assert p.dash == ()


def test_dashed_and_dotted_produce_a_dash_pattern():
    """
    "dashed and dotted produce a dash pattern"
    """
    assert len(underline_plan("dash", 16).dash) > 0
    assert len(underline_plan("dotted", 16).dash) > 0


def test_dotdash_dotdotdash_alternate_dashes_and_dots():
    """
    "dotDash / dotDotDash alternate dashes and dots"
    """
    assert len(underline_plan("dotDash", 16).dash) == 4
    assert len(underline_plan("dotDotDash", 16).dash) == 6


def test_thick_is_at_least_2px_and_noticeably_heavier_than_single():
    """
    "thick is at least 2px and noticeably heavier than single"
    """
    assert underline_plan("thick", 16).thickness >= 2
    assert underline_plan("thick", 16).thickness > underline_plan("single", 16).thickness


def test_flags_a_sine_stroke_whose_sampled_points_oscillate():
    """
    "wave flags a sine stroke whose sampled points oscillate"
    """
    p = underline_plan("wave", 16)
    assert p.wave is True
    pts = underline_wave_points(0, 10, 40, 16)
    ys = [q.y for q in pts]
    assert max(ys) > 10  # crest above the centreline
    assert min(ys) < 10  # trough below it
