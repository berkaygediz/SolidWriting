# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for document change tracking."""

from __future__ import annotations

import re

from solidwriting.model.change import (
    Change,
    UserInfo,
    change_ops,
    color_for_id,
    deterministic_user_id,
    order_by_seq,
    user_display_name,
)
from solidwriting.model.ops import InsertTextOp
from solidwriting.model.position import DocPosition

# ---------------------------------------------------------------------------


def test_deterministic_user_id_is_stable_and_name_normalized() -> None:
    a = deterministic_user_id("Alice Smith")
    assert a == deterministic_user_id("alice smith")  # case-insensitive
    assert a == deterministic_user_id("  Alice   Smith  ")  # whitespace-normalized
    assert a != deterministic_user_id("Bob Jones")
    assert re.fullmatch(r"u[0-9a-f]{8}", a)


def test_deterministic_user_id_matches_fnv1a_vectors() -> None:
    # FNV-1a over UTF-16 code units with 32-bit integer folding.
    vectors = {
        "Alice Smith": "u0c2e7d10",
        "Bob Jones": "u02fd0f2b",
        "": "u811c9dc5",
        "Ünïcödé Nàme": "u670ad042",
        "😀 emoji": "u717a5bb6",
        "a": "ue40c292c",
        "longer name with  many spaces": "u7e71a5bf",
    }
    for name, expected in vectors.items():
        assert deterministic_user_id(name) == expected, name


def test_color_for_id_is_stable_per_id_and_valid_hex() -> None:
    assert color_for_id("u123") == color_for_id("u123")
    assert re.fullmatch(r"#[0-9a-f]{6}", color_for_id("u123"))
    assert color_for_id("u123") != color_for_id("u456")


def test_color_for_id_matches_the_hue_vectors() -> None:

    # paintable string is that hue converted to hex (the Qt canvas and QSS
    # do not parse hsl()).
    vectors = {
        "u123": "#2ac322",
        "u456": "#2263c3",
        "local-0": "#c38822",
        "sess1-0": "#2232c3",
        "": "#c32222",
    }
    for id, expected in vectors.items():
        assert color_for_id(id) == expected, id


def test_user_display_name_handles_missing_parts() -> None:
    assert user_display_name(UserInfo(id="u1", first_name="Alice", last_name="Smith")) == (
        "Alice Smith"
    )
    assert user_display_name(UserInfo(id="u1", first_name="Cher", last_name="")) == "Cher"
    assert user_display_name(UserInfo(id="u1", first_name="", last_name="")) == "Anonymous"

    assert user_display_name(UserInfo(id="u1", first_name="Cher")) == "Cher"


# ---------------------------------------------------------------------------



def _change(id: str, seq: int | None, ops: tuple = ()) -> Change:
    return Change(
        id=id,
        doc_id="d1",
        base_version=0,
        site_id="siteA",
        origin="typing",
        ts=0,
        ops=ops,
        seq=seq,
    )


def test_order_by_seq_sorts_numerically_missing_last_and_stably() -> None:
    late1, late2 = _change("late1", None), _change("late2", None)
    c1, c2, c5a, c5b = (
        _change("c1", 1),
        _change("c2", 2),
        _change("c5a", 5),
        _change("c5b", 5),
    )
    # Missing seq sorts last (Number.MAX_SAFE_INTEGER), ties keep input order
    # (c5b precedes c5a in the input, as do late1/late2).
    ordered = order_by_seq([late1, c5b, c2, c5a, late2, c1])
    assert [c.id for c in ordered] == ["c1", "c2", "c5b", "c5a", "late1", "late2"]


def test_change_ops_flattens_in_seq_order() -> None:
    def ins(text: str) -> InsertTextOp:
        return InsertTextOp(at=DocPosition(block_id="p", offset=0), text=text)

    a = _change("a", 2, (ins("c"),))
    b = _change("b", 1, (ins("a"), ins("b")))
    c = _change("c", None, (ins("z"),))  # unsequenced last
    ops = change_ops([a, c, b])
    assert [op.text for op in ops if isinstance(op, InsertTextOp)] == ["a", "b", "c", "z"]
