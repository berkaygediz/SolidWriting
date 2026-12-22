# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for stylesheet."""

from __future__ import annotations

from typing import Any

from solidwriting.model.defaults import EditorTypography
from solidwriting.model.stylesheet import (
    NamedStyle,
    Stylesheet,
    default_stylesheet,
    descendants_of,
    make_default_stylesheet,
    merge_duplicate_named_styles,
    resolve_char_style,
    resolve_style,
    style_by_id,
    style_type,
    would_cycle,
)


def _style(id: str, **extra: Any) -> NamedStyle:
    base: dict[str, Any] = {"id": id, "name": id, "char": {}, "para": {}}
    base.update(extra)
    return NamedStyle(**base)


def _sheet(styles: tuple[NamedStyle, ...], default_style_id: str = "Normal") -> Stylesheet:
    return Stylesheet(styles=styles, default_style_id=default_style_id)


class TestStyleType:
    def test_defaults_untyped_legacy_styles_to_paragraph(self) -> None:
        assert style_type(_style("Normal")) == "paragraph"

    def test_returns_explicit_type_when_present(self) -> None:
        assert style_type(_style("Emph", type="character")) == "character"


class TestStyleById:
    def test_finds_style_by_id_none_when_absent(self) -> None:
        s = _sheet((_style("Normal"), _style("Heading1")))
        found = style_by_id(s, "Heading1")
        assert found is not None
        assert found.id == "Heading1"
        assert style_by_id(s, "Nope") is None


class TestResolveStyle:
    def test_walks_based_on_chain_root_to_leaf_leaf_overriding(self) -> None:
        s = _sheet(
            (
                _style(
                    "Normal",
                    char={"font_family": "Georgia", "font_size_px": 16.0, "color": "#000"},
                ),
                _style(
                    "Heading1",
                    based_on="Normal",
                    char={"font_size_px": 24.0, "bold": True},
                    para={"space_before_px": 18.0},
                ),
            )
        )
        r = resolve_style(s, "Heading1")
        assert r.char == {
            "font_family": "Georgia",
            "font_size_px": 24.0,
            "color": "#000",
            "bold": True,
        }
        assert r.para == {"space_before_px": 18.0}

    def test_ignores_none_valued_fields_so_they_do_not_clobber_base(self) -> None:
        child_char: dict[str, Any] = {"font_family": None, "bold": True}
        s = _sheet(
            (
                _style("Normal", char={"font_family": "Georgia"}),
                _style("Child", based_on="Normal", char=child_char),
            )
        )
        assert resolve_style(s, "Child").char == {"font_family": "Georgia", "bold": True}

    def test_returns_empty_deltas_for_unknown_id(self) -> None:
        r = resolve_style(_sheet((_style("Normal"),)), "Missing")
        assert r.char == {}
        assert r.para == {}

    def test_terminates_on_based_on_cycle_instead_of_looping(self) -> None:
        s = _sheet(
            (
                _style("A", based_on="B", char={"bold": True}),
                _style("B", based_on="A", char={"italic": True}),
            )
        )
        assert resolve_style(s, "A").char == {"bold": True, "italic": True}


class TestResolveCharStyle:
    def test_resolves_only_char_chain_for_character_styles(self) -> None:
        s = _sheet(
            (
                _style("Normal", char={"font_family": "Georgia", "color": "#000"}),
                _style(
                    "Emph",
                    type="character",
                    based_on="Normal",
                    char={"italic": True, "color": "#555"},
                ),
            )
        )
        assert resolve_char_style(s, "Emph") == {
            "font_family": "Georgia",
            "italic": True,
            "color": "#555",
        }


class TestDescendantsOf:
    def test_returns_every_transitive_descendant(self) -> None:
        s = _sheet(
            (
                _style("Normal"),
                _style("Heading1", based_on="Normal"),
                _style("Heading2", based_on="Heading1"),
                _style("Quote", based_on="Normal"),
            )
        )
        assert descendants_of(s, "Normal") == {"Heading1", "Heading2", "Quote"}
        assert descendants_of(s, "Heading1") == {"Heading2"}
        assert descendants_of(s, "Quote") == set()


_CYCLE_SHEET = _sheet(
    (
        _style("Normal"),
        _style("Heading1", based_on="Normal"),
        _style("Heading2", based_on="Heading1"),
    )
)


class TestWouldCycle:
    def test_false_for_none_new_based_on(self) -> None:
        assert would_cycle(_CYCLE_SHEET, "Heading1", None) is False

    def test_true_for_self_reference(self) -> None:
        assert would_cycle(_CYCLE_SHEET, "Heading1", "Heading1") is True

    def test_true_when_new_based_on_is_a_descendant(self) -> None:
        assert would_cycle(_CYCLE_SHEET, "Heading1", "Heading2") is True

    def test_false_for_non_descendant_target(self) -> None:
        assert would_cycle(_CYCLE_SHEET, "Heading1", "Normal") is False


class TestMergeDuplicateNamedStyles:
    def test_returns_sheet_unchanged_with_empty_remap_when_no_duplicates(self) -> None:
        s = _sheet((_style("Normal", char={"bold": True}), _style("Other", char={"italic": True})))
        r = merge_duplicate_named_styles(s)
        assert r.remap == {}
        assert r.sheet is s

    def test_collapses_same_signature_styles_keeping_first_as_survivor(self) -> None:
        s = _sheet(
            (
                _style("Normal", char={"font_size_px": 16.0}),
                _style("Dup1", name="Dup1", char={"italic": True}),
                _style("Dup2", name="Dup2-different-name", char={"italic": True}),
            )
        )
        r = merge_duplicate_named_styles(s)
        assert r.remap["Dup2"] == "Dup1"
        assert [x.id for x in r.sheet.styles] == ["Normal", "Dup1"]

    def test_promotes_default_style_as_survivor_even_if_appears_later(self) -> None:
        s = _sheet(
            (
                _style("First", char={"italic": True}),
                _style("Normal", char={"italic": True}),
            ),
            "Normal",
        )
        r = merge_duplicate_named_styles(s)
        assert r.remap["First"] == "Normal"
        assert r.sheet.default_style_id == "Normal"
        assert [x.id for x in r.sheet.styles] == ["Normal"]

    def test_rewrites_based_on_through_remap_dropping_self_references(self) -> None:
        s = _sheet(
            (
                _style("Normal", char={"font_size_px": 16.0}),
                _style("A", char={"bold": True}),
                _style("B", char={"bold": True}),  # dup of A → remapped to A
                _style("Child", based_on="B", char={"italic": True}),
            )
        )
        r = merge_duplicate_named_styles(s)
        child = next(x for x in r.sheet.styles if x.id == "Child")
        assert child.based_on == "A"


class TestMakeDefaultStylesheet:
    def test_produces_normal_defaulted_built_in_gallery(self) -> None:
        s = default_stylesheet()
        assert s.default_style_id == "Normal"
        assert [x.id for x in s.styles] == [
            "Normal",
            "Title",
            "Subtitle",
            "Heading1",
            "Heading2",
            "Quote",
            "Code",
        ]
        normal = style_by_id(s, "Normal")
        assert normal is not None
        assert normal.char["font_family"] == "Georgia, serif"
        assert normal.char["font_size_px"] == 16.0
        assert normal.char["color"] == "#202124"

    def test_applies_typography_overrides_to_normal_and_heading_font(self) -> None:
        s = make_default_stylesheet(
            EditorTypography(
                font_family="Times, serif",
                font_size_px=18.0,
                color="#111",
                line_height=2.0,
                heading_font_family="Helvetica",
            )
        )
        normal = style_by_id(s, "Normal")
        heading1 = style_by_id(s, "Heading1")
        assert normal is not None and heading1 is not None
        assert normal.char["font_family"] == "Times, serif"
        assert normal.char["font_size_px"] == 18.0
        assert normal.char["color"] == "#111"
        assert normal.para["line_height"] == 2.0
        assert heading1.char["font_family"] == "Helvetica"

    def test_zero_arg_matches_explicit_no_override_result(self) -> None:
        assert default_stylesheet() == make_default_stylesheet()
