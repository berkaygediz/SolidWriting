# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.ribbon`` - ribbon ordering helpers."""

from __future__ import annotations

from solidwriting.ui.ribbon import RibbonAnchor, anchor_before_id, resolve_insert_index

ORDER = ("a", "b", "c")


# ---------------------------------------------------------------------------


def test_appends_when_no_anchor_is_given() -> None:
    """
    "appends when no anchor is given"
    """
    assert resolve_insert_index(ORDER) == 3
    assert resolve_insert_index(ORDER, RibbonAnchor()) == 3


def test_inserts_before_an_existing_anchor() -> None:
    """
    "inserts before an existing anchor"
    """
    assert resolve_insert_index(ORDER, RibbonAnchor(before="b")) == 1
    assert resolve_insert_index(ORDER, RibbonAnchor(before="a")) == 0


def test_inserts_after_an_existing_anchor() -> None:
    """
    "inserts after an existing anchor"
    """
    assert resolve_insert_index(ORDER, RibbonAnchor(after="b")) == 2
    assert resolve_insert_index(ORDER, RibbonAnchor(after="c")) == 3


def test_prefers_before_over_after_when_both_given() -> None:
    """
    "prefers before over after when both given"
    """
    assert resolve_insert_index(ORDER, RibbonAnchor(before="a", after="c")) == 0


def test_appends_when_the_anchor_id_is_unknown() -> None:
    """
    "appends when the anchor id is unknown"
    """
    assert resolve_insert_index(ORDER, RibbonAnchor(before="nope")) == 3
    assert resolve_insert_index(ORDER, RibbonAnchor(after="nope")) == 3


# ---------------------------------------------------------------------------


def test_returns_the_id_to_insert_before_or_none_to_append() -> None:
    """
    Returns the id to insert before, or None to append.
    """
    assert anchor_before_id(ORDER, RibbonAnchor(before="b")) == "b"
    assert anchor_before_id(ORDER, RibbonAnchor(after="c")) is None
    assert anchor_before_id(ORDER, None) is None


def test_excludes_the_moving_id_so_a_move_targets_the_post_removal_list() -> None:
    """
    "excludes the moving id so a move targets the post-removal list"
    """
    # Moving "a" to after "b": with "a" removed the list is [b,c]; after b → index 1 → "c".
    assert anchor_before_id(ORDER, RibbonAnchor(after="b"), "a") == "c"
    # Moving "a" to the end: list without a is [b,c]; after c, append → None.
    assert anchor_before_id(ORDER, RibbonAnchor(after="c"), "a") is None
    # Moving "c" to before "b": list without c is [a,b]; before b → "b".
    assert anchor_before_id(ORDER, RibbonAnchor(before="b"), "c") == "b"
