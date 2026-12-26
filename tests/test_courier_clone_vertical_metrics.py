# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Vertical metrics for the Courier New substitution."""

import pytest

from solidwriting.layout.metrics import clear_metrics_cache, font_metrics


def test_arimo_clone_line_pitch_matches_word_controlled_baseline() -> None:
    clear_metrics_cache()
    metrics = font_metrics("13.333333px Arial")
    assert (metrics.ascent, metrics.descent) == (12, 3)
    assert metrics.gap == pytest.approx(13.333333 * 0.025)
    assert (metrics.ascent + metrics.descent + metrics.gap) * 0.75 == pytest.approx(11.5)


def test_arimo_line_pitch_is_one_and_fifteen_em_from_twelve_point() -> None:
    """Single-spaced Arimo lines use the measured 1.15em height, not rounded pixels."""
    clear_metrics_cache()
    metrics = font_metrics("16px Arial")
    total = metrics.ascent + metrics.descent + metrics.gap
    assert total == pytest.approx(18.4)
    assert total * 0.75 == pytest.approx(13.8)


def test_tinos_line_pitch_is_one_and_fifteen_em_from_twelve_point() -> None:
    """Times New Roman lines use the 1.15em face height, matching OOXML's 1.5 pitch."""
    clear_metrics_cache()
    metrics = font_metrics("16px Times New Roman")
    total = metrics.ascent + metrics.descent + metrics.gap
    assert total == pytest.approx(18.4)
    assert total * 0.75 == pytest.approx(13.8)


def test_courier_clone_line_pitch_matches_word_controlled_baseline() -> None:
    clear_metrics_cache()
    metrics = font_metrics("13.333333px Courier New")
    assert (metrics.ascent, metrics.descent) == (11, 4)
    assert metrics.gap == pytest.approx(13.333333 * 0.015)
    assert (metrics.ascent + metrics.descent + metrics.gap) * 0.75 == pytest.approx(11.4)
