# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Structured document tags: ancestry, nesting, normalization, and membership
helpers for content-control paths."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.model.defaults import DEFAULT_PARA_STYLE
from solidwriting.model.document import CharStyle, Paragraph
from solidwriting.model.sdt import (
    ancestry_through,
    block_in_sdt,
    block_innermost_sdt_id,
    common_prefix_len,
    full_sdt_chain,
    in_sdt,
    innermost_sdt_id,
    norm_sdt_path,
    push_sdt,
    remove_sdt,
    sdt_path_eq,
)

_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16.0,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)


def _style_with(sdt_path: tuple[str, ...] | None = None) -> CharStyle:
    return replace(_CHAR, sdt_path=sdt_path)


def _block_with(sdt_path: tuple[str, ...] | None = None) -> Paragraph:
    return Paragraph(
        id="p",
        revision=0,
        runs=(),
        style=DEFAULT_PARA_STYLE,
        sdt_path=sdt_path,
    )


class TestInnermostSdtId:
    def test_returns_last_id_of_non_empty_inline_path(self) -> None:
        assert innermost_sdt_id(_style_with(("a", "b", "c"))) == "c"

    def test_returns_none_for_empty_or_absent_path(self) -> None:
        assert innermost_sdt_id(_style_with(())) is None
        assert innermost_sdt_id(_style_with(None)) is None


class TestBlockInnermostSdtId:
    def test_returns_last_id_of_block_path_none_when_absent(self) -> None:
        assert block_innermost_sdt_id(_block_with(("x", "y"))) == "y"
        assert block_innermost_sdt_id(_block_with(None)) is None


class TestFullSdtChain:
    def test_concatenates_block_prefix_then_inline_suffix(self) -> None:
        assert full_sdt_chain(_block_with(("b1", "b2")), _style_with(("i1",))) == (
            "b1",
            "b2",
            "i1",
        )

    def test_returns_inline_path_alone_without_block_path(self) -> None:
        assert full_sdt_chain(_block_with(None), _style_with(("i1", "i2"))) == ("i1", "i2")
        assert full_sdt_chain(None, _style_with(("i1",))) == ("i1",)

    def test_returns_fresh_tuple_not_aliasing_inline_path(self) -> None:
        style = _style_with(("i1",))
        out = full_sdt_chain(_block_with(None), style)
        assert out is not style.sdt_path

    def test_returns_empty_tuple_when_neither_has_a_path(self) -> None:
        assert full_sdt_chain(_block_with(None), _style_with(None)) == ()


class TestSdtPathEq:
    def test_treats_none_and_empty_as_equal(self) -> None:
        assert sdt_path_eq(None, []) is True
        assert sdt_path_eq([], None) is True
        assert sdt_path_eq(None, None) is True

    def test_compares_element_wise(self) -> None:
        assert sdt_path_eq(["a", "b"], ["a", "b"]) is True
        assert sdt_path_eq(["a", "b"], ["a", "c"]) is False
        assert sdt_path_eq(["a"], ["a", "b"]) is False


class TestCommonPrefixLen:
    def test_counts_shared_outer_prefix(self) -> None:
        assert common_prefix_len(["a", "b", "c"], ["a", "b", "z"]) == 2
        assert common_prefix_len(["a"], ["b"]) == 0
        assert common_prefix_len(["a", "b"], ["a", "b"]) == 2

    def test_is_bounded_by_shorter_path_length(self) -> None:
        assert common_prefix_len(["a", "b"], ["a", "b", "c"]) == 2
        assert common_prefix_len([], ["a"]) == 0


class TestInSdt:
    def test_detects_membership_at_any_nesting_level(self) -> None:
        assert in_sdt(_style_with(("a", "b", "c")), "b") is True
        assert in_sdt(_style_with(("a", "b", "c")), "z") is False
        assert in_sdt(_style_with(None), "a") is False

    def test_block_in_sdt_mirrors_in_sdt_for_block_paths(self) -> None:
        assert block_in_sdt(_block_with(("x", "y")), "x") is True
        assert block_in_sdt(_block_with(("x", "y")), "q") is False
        assert block_in_sdt(_block_with(None), "x") is False


class TestNormSdtPath:
    def test_none_for_empty_absent_and_fresh_copy_otherwise(self) -> None:
        assert norm_sdt_path(None) is None
        assert norm_sdt_path(()) is None
        src = ("a", "b")
        out = norm_sdt_path(src)
        assert out == ("a", "b")
        assert out is not src


class TestPushSdt:
    def test_appends_to_existing_path_without_mutating_it(self) -> None:
        src = ["a"]
        out = push_sdt(src, "b")
        assert out == ("a", "b")
        assert src == ["a"]

    def test_starts_new_single_element_path_from_empty_or_none(self) -> None:
        assert push_sdt(None, "a") == ("a",)
        assert push_sdt((), "a") == ("a",)


class TestRemoveSdt:
    def test_removes_a_single_id_preserving_the_rest(self) -> None:
        assert remove_sdt(("a", "b", "c"), "b") == ("a", "c")

    def test_returns_none_when_removal_empties_the_path(self) -> None:
        assert remove_sdt(("a",), "a") is None
        assert remove_sdt(None, "a") is None

    def test_removes_all_matching_occurrences(self) -> None:
        assert remove_sdt(("a", "b", "a"), "a") == ("b",)

    def test_returns_new_tuple_and_leaves_input_intact(self) -> None:
        src = ("a", "b")
        out = remove_sdt(src, "a")
        assert out == ("b",)
        assert src == ("a", "b")


class TestAncestryThrough:
    def test_returns_prefix_up_to_and_including_id(self) -> None:
        assert ancestry_through(("a", "b", "c"), "b") == ("a", "b")
        assert ancestry_through(("a", "b", "c"), "a") == ("a",)
        assert ancestry_through(("a", "b", "c"), "c") == ("a", "b", "c")

    def test_returns_none_when_id_absent_or_path_empty(self) -> None:
        assert ancestry_through(("a", "b"), "z") is None
        assert ancestry_through(None, "a") is None
