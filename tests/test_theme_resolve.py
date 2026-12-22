# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.theme`` - 's resolveTheme subset."""

from __future__ import annotations

from solidwriting.ui.theme import (
    DARK_CANVAS_THEME,
    DEFAULT_THEME,
    EditorTheme,
    RulerTheme,
    dark_canvas_theme,
    resolve_theme,
)


def test_returns_the_built_in_default_when_no_override_is_given() -> None:
    assert resolve_theme() == DEFAULT_THEME


def test_merges_a_partial_over_the_default_keeping_unspecified_fields() -> None:
    t = resolve_theme(EditorTheme(grid="#ff0000", canvas_background="#202124"))
    assert t.grid == "#ff0000"
    assert t.canvas_background == "#202124"
    # Untouched fields keep the built-in value.
    assert t.caret == DEFAULT_THEME.caret
    assert t.toc_leader == DEFAULT_THEME.toc_leader


def test_deep_merges_the_nested_ruler_object() -> None:
    t = resolve_theme(EditorTheme(ruler=RulerTheme(bg="#000000")))
    assert t.ruler.bg == "#000000"
    # Sibling ruler fields stay at the default.
    assert t.ruler.content == DEFAULT_THEME.ruler.content
    assert t.ruler.font == DEFAULT_THEME.ruler.font


def test_resolves_the_exported_dark_canvas_theme_preset() -> None:
    t = resolve_theme(dark_canvas_theme)
    assert t.canvas_background == "#1e1f22"
    assert t.ruler.bg == "#26282e"


def test_screaming_snake_alias_is_the_same_preset() -> None:
    """``DARK_CANVAS_THEME`` aliases ``dark_canvas_theme`` (both spellings export)."""
    assert DARK_CANVAS_THEME is dark_canvas_theme


def test_default_theme_carries_the_full_resolved_shape() -> None:
    """Every ResolvedTheme field is populated (no None leaks from the partial)."""
    resolved = resolve_theme(EditorTheme(accent="#123456"))
    for field in (
        "canvas_background",
        "grid",
        "grid_mesh",
        "external_link",
        "accent",
        "footnote_rule",
        "formatting_mark",
        "toc_leader",
        "image_placeholder",
        "column_separator",
        "caret",
        "search_highlight",
        "review_pin_resolved",
        "review_pin_stroke",
    ):
        value = getattr(resolved, field)
        assert isinstance(value, str) and value, field
    assert resolved.ruler.bg and resolved.ruler.font
    assert resolved.page_gap_px > 0
