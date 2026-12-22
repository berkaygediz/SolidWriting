# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the export WarningSink.

No Qt, no I/O."""

from __future__ import annotations

from solidwriting.formats.export_types import ExportWarning
from solidwriting.formats.export_warnings import WarningSink


def test_starts_empty() -> None:
    r"""
    "starts empty"
    """
    assert WarningSink().list() == ()


def test_records_a_single_warning_with_count_1() -> None:
    r"""
    "records a single warning with count 1"
    """
    sink = WarningSink()
    sink.warn("image-format-unsupported", "tiff")
    assert sink.list() == (ExportWarning(code="image-format-unsupported", detail="tiff", count=1),)


def test_records_a_warning_without_a_detail() -> None:
    r"""
    "records a warning without a detail (no detail key)"
    """
    sink = WarningSink()
    sink.warn("some-code")
    w = sink.list()[0]
    assert w == ExportWarning(code="some-code", count=1)
    assert w.detail is None


def test_bumps_count_for_a_repeated_code() -> None:
    r"""
    "bumps count for a repeated code instead of adding a new entry"
    """
    sink = WarningSink()
    sink.warn("dup")
    sink.warn("dup")
    sink.warn("dup")
    assert sink.list() == (ExportWarning(code="dup", count=3),)


def test_keeps_the_first_detail_when_later_repeats_differ() -> None:
    r"""
    "keeps the FIRST detail when later repeats supply a different one"
    """
    sink = WarningSink()
    sink.warn("img", "png")
    sink.warn("img", "gif")  # ignored - only count bumps
    assert sink.list() == (ExportWarning(code="img", detail="png", count=2),)


def test_does_not_add_a_detail_when_the_first_call_had_none() -> None:
    r"""
    "does NOT add a detail when the first call had none but a repeat does"
    """
    sink = WarningSink()
    sink.warn("x")  # no detail
    sink.warn("x", "late-detail")
    assert sink.list() == (ExportWarning(code="x", count=2),)


def test_keeps_distinct_codes_in_insertion_order() -> None:
    r"""
    "keeps distinct codes as separate entries in insertion order"
    """
    sink = WarningSink()
    sink.warn("b", "second")
    sink.warn("a", "first")
    sink.warn("b")  # bumps b
    assert sink.list() == (
        ExportWarning(code="b", detail="second", count=2),
        ExportWarning(code="a", detail="first", count=1),
    )
