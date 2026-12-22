# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for lists."""

from __future__ import annotations

from solidwriting.model.lists import bullet_list_definition, marker_text, number_list_definition


class TestBulletListDefinition:
    def test_uses_given_glyph_at_every_level(self) -> None:
        defn = bullet_list_definition("b", "▪")
        assert defn.id == "b"
        assert len(defn.levels) == 9
        assert marker_text(defn, 0, (1,)) == "▪"
        assert marker_text(defn, 3, (1, 1, 1, 1)) == "▪"


class TestNumberListDefinition:
    def test_renders_chosen_format_and_suffix(self) -> None:
        assert marker_text(number_list_definition("n", "decimal", ")"), 0, (3,)) == "3)"
        assert marker_text(number_list_definition("n", "lowerLetter", "."), 0, (1,)) == "a."
        assert marker_text(number_list_definition("n", "upperLetter", "."), 0, (2,)) == "B."
        assert marker_text(number_list_definition("n", "lowerRoman", "."), 0, (4,)) == "iv."
        assert marker_text(number_list_definition("n", "upperRoman", "."), 0, (9,)) == "IX."
