# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.renderer``'s change-detection helpers."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.layout.geometry import Rect
from solidwriting.ui.renderer import ReviewDecoBox, pages_of, paint_inputs_equal

R0 = Rect(page_index=0, x=10.0, y=20.0, width=30.0, height=40.0)


# --- paint_inputs_equal -----------------------------------------------------


def test_identity_short_circuits_to_true() -> None:
    """Identity short circuits to true."""
    assert paint_inputs_equal(R0, R0) is True


def test_equal_records_compare_true() -> None:
    """Two distinct records with equal fields recurse to True ."""
    assert paint_inputs_equal(R0, replace(R0)) is True
    assert paint_inputs_equal(R0, Rect(page_index=0, x=10, y=20, width=30, height=40)) is True


def test_one_differing_field_compares_false() -> None:
    """Any field difference repaints the page (over-inclusive on purpose)."""
    assert paint_inputs_equal(R0, replace(R0, x=11.0)) is False


def test_non_record_against_record_compares_false() -> None:
    """Non record against record compares false."""
    assert paint_inputs_equal(None, R0) is False
    assert paint_inputs_equal(R0, None) is False
    assert paint_inputs_equal(1, "1") is False


def test_different_record_types_compare_false() -> None:
    """A subclass with identical field VALUES is not equal (record identity)."""
    box = ReviewDecoBox(
        page_index=0, x=10.0, y=20.0, width=30.0, height=40.0, color="#fff"
    )
    assert paint_inputs_equal(R0, box) is False


def test_lists_compare_element_wise_with_length_check() -> None:
    """length first, then each element recursively."""
    a = [R0, replace(R0, x=99.0)]
    assert paint_inputs_equal(a, [R0, replace(R0, x=99.0)]) is True
    assert paint_inputs_equal(a, [R0]) is False  # length mismatch
    assert paint_inputs_equal(a, [R0, replace(R0, x=100.0)]) is False  # element diff
    assert paint_inputs_equal([], []) is True


def test_equal_scalars_compare_true() -> None:
    """Equal scalars compare true."""
    assert paint_inputs_equal(1, 1.0) is True
    assert paint_inputs_equal("#fff", "#fff") is True
    assert paint_inputs_equal("#fff", "#000") is False


# --- pages_of ---------------------------------------------------------------


def test_pages_of_deduplicates_in_first_appearance_order() -> None:
    """Pages of deduplicates in first appearance order."""
    rects = [
        Rect(page_index=2, x=0.0, y=0.0, width=1.0, height=1.0),
        Rect(page_index=0, x=0.0, y=0.0, width=1.0, height=1.0),
        Rect(page_index=2, x=5.0, y=5.0, width=1.0, height=1.0),
        Rect(page_index=1, x=0.0, y=0.0, width=1.0, height=1.0),
    ]
    assert pages_of(rects) == (2, 0, 1)


def test_pages_of_accepts_any_record_with_a_page_index() -> None:
    """Review pins/boxes and decoration rects share the same access shape."""
    pin = ReviewDecoBox(
        page_index=1, x=0.0, y=0.0, width=1.0, height=1.0, color="#f0f"
    )
    assert pages_of([pin]) == (1,)


def test_pages_of_an_empty_list_is_empty() -> None:
    """No rects -> no dirty pages."""
    assert pages_of([]) == ()
