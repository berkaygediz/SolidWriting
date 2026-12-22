# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for sentinel + DocPosition/DocSelection contract tests."""

from __future__ import annotations

import dataclasses

import pytest

from solidwriting.model import MISSING, DocPosition, DocSelection, is_missing


class TestMissingSentinel:
    def test_singleton_identity(self) -> None:
        from solidwriting.model.missing import MissingType

        assert MISSING is MissingType()
        assert MissingType() is MissingType()

    def test_not_truthy(self) -> None:
        assert not MISSING
        assert bool(MISSING) is False

    def test_repr(self) -> None:
        assert repr(MISSING) == "MISSING"

    def test_is_missing(self) -> None:
        assert is_missing(MISSING)
        assert not is_missing(None)  
        assert not is_missing(0)
        assert not is_missing("")

    def test_eq_and_hash(self) -> None:
        assert MISSING == MISSING
        assert hash(MISSING) == hash(MISSING)


class TestDocPosition:
    def test_create_and_fields(self) -> None:
        p = DocPosition("b1", 5)
        assert p.block_id == "b1"
        assert p.offset == 5

    def test_immutable(self) -> None:
        p = DocPosition("b1", 0)
        with pytest.raises(dataclasses.FrozenInstanceError):
            p.offset = 3  # type: ignore[misc]

    def test_slots_no_dict(self) -> None:
        p = DocPosition("b1", 0)
        assert not hasattr(p, "__dict__")

    def test_negative_offset_rejected(self) -> None:
        with pytest.raises(ValueError):
            DocPosition("b1", -1)

    def test_equality_is_value_based(self) -> None:
        assert DocPosition("b1", 2) == DocPosition("b1", 2)
        assert DocPosition("b1", 2) != DocPosition("b1", 3)
        assert DocPosition("b1", 2) != DocPosition("b2", 2)

    def test_json_round_trip_camel_case(self) -> None:
        p = DocPosition("blk-1", 7)
        data = p.to_json()
        assert data == {"blockId": "blk-1", "offset": 7}
        assert DocPosition.from_json(data) == p

    def test_usable_as_dict_key(self) -> None:
        d = {DocPosition("b", 1): "x"}
        assert d[DocPosition("b", 1)] == "x"


class TestDocSelection:
    def test_collapsed(self) -> None:
        p = DocPosition("b1", 4)
        assert DocSelection(p, p).is_collapsed is True
        assert DocSelection(p, DocPosition("b1", 5)).is_collapsed is False

    def test_goal_x_default_none(self) -> None:
        p = DocPosition("b1", 0)
        assert DocSelection(p, p).goal_x is None
        assert DocSelection(p, p, goal_x=120.5).goal_x == 120.5

    def test_immutable(self) -> None:
        sel = DocSelection(DocPosition("b", 0), DocPosition("b", 1))
        with pytest.raises(dataclasses.FrozenInstanceError):
            sel.focus = DocPosition("b", 2)  # type: ignore[misc]

    def test_json_round_trip(self) -> None:
        sel = DocSelection(
            DocPosition("a", 1), DocPosition("b", 2), goal_x=64.0
        )
        data = sel.to_json()
        assert data == {
            "anchor": {"blockId": "a", "offset": 1},
            "focus": {"blockId": "b", "offset": 2},
            "goalX": 64.0,
        }
        assert DocSelection.from_json(data) == sel

    def test_json_omits_absent_goal_x(self) -> None:
        p = DocPosition("a", 0)
        assert "goalX" not in DocSelection(p, p).to_json()
