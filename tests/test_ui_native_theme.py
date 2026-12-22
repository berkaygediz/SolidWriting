# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Tests for solidwriting.ui.native_theme - the QPalette themes of the native shell.

native theming replaces the per-dialog stylesheets: the dialog builds its widgets, puts
a theme palette on them and paints from Qt instead of from a stylesheet. This
module pins the foundation that every converted dialog stands on:

- ``build_palette`` paints every role the shell uses, in all three color
  groups, from the hex values the old sheets carried.
- ``palette_with`` repaints only the roles a dialog names and keeps the
  disabled text roles muted.
- ``apply_native_theme`` makes one theme the application-wide default."""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from solidwriting.ui.native_theme import (
    DARK_COLORS,
    LIGHT_COLORS,
    apply_native_theme,
    build_palette,
    colors_for,
    contrast_ratio,
    palette_with,
)

#: One hex per role, in the order the module docstring documents them.
_LIGHT_ROLES: tuple[tuple[QPalette.ColorRole, str], ...] = (
    (QPalette.ColorRole.Window, "#f7f7f5"),
    (QPalette.ColorRole.Base, "#ffffff"),
    (QPalette.ColorRole.Button, "#ffffff"),
    (QPalette.ColorRole.WindowText, "#18181b"),
    (QPalette.ColorRole.Text, "#18181b"),
    (QPalette.ColorRole.ButtonText, "#18181b"),
    (QPalette.ColorRole.AlternateBase, "#fafaf8"),
    (QPalette.ColorRole.Highlight, "#e8f0fe"),
    (QPalette.ColorRole.HighlightedText, "#1e3a8a"),
    (QPalette.ColorRole.Link, "#1d4ed8"),
    (QPalette.ColorRole.PlaceholderText, "#52525b"),
    (QPalette.ColorRole.Light, "#ffffff"),
    (QPalette.ColorRole.Midlight, "#f1f1ee"),
    (QPalette.ColorRole.Mid, "#d4d4d8"),
    (QPalette.ColorRole.Dark, "#6e6e78"),
    (QPalette.ColorRole.Shadow, "#18181b"),
)

_DARK_ROLES: tuple[tuple[QPalette.ColorRole, str], ...] = (
    (QPalette.ColorRole.Window, "#1e1f22"),
    (QPalette.ColorRole.Base, "#1e1f22"),
    (QPalette.ColorRole.Button, "#30333b"),
    (QPalette.ColorRole.WindowText, "#dfe1e5"),
    (QPalette.ColorRole.Text, "#dfe1e5"),
    (QPalette.ColorRole.ButtonText, "#dfe1e5"),
    (QPalette.ColorRole.AlternateBase, "#25272c"),
    (QPalette.ColorRole.Highlight, "#2e436e"),
    (QPalette.ColorRole.HighlightedText, "#ffffff"),
    (QPalette.ColorRole.Link, "#a9c7ff"),
    (QPalette.ColorRole.PlaceholderText, "#b0b7c3"),
    (QPalette.ColorRole.Light, "#4a4f5a"),
    (QPalette.ColorRole.Midlight, "#3b3f49"),
    (QPalette.ColorRole.Mid, "#34373e"),
    (QPalette.ColorRole.Dark, "#101113"),
    (QPalette.ColorRole.Shadow, "#000000"),
)


#: Text roles the disabled group paints muted instead of full contrast.
_TEXT_ROLES: frozenset[QPalette.ColorRole] = frozenset(
    {
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.PlaceholderText,
        QPalette.ColorRole.Link,
    }
)


def _groups() -> tuple[QPalette.ColorGroup, ...]:
    return (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    )


def _assert_theme_table(
    palette: QPalette,
    table: tuple[tuple[QPalette.ColorRole, str], ...],
    disabled_text: str,
) -> None:
    """``table`` holds in the live groups; the disabled group mutes text only."""
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        for role, hex_value in table:
            assert palette.color(group, role).name() == hex_value, (group, role)
    for role, hex_value in table:
        expected = disabled_text if role in _TEXT_ROLES else hex_value
        assert (
            palette.color(QPalette.ColorGroup.Disabled, role).name() == expected
        ), (QPalette.ColorGroup.Disabled, role)


def test_build_palette_light_matches_the_stylesheet_hexes() -> None:
    """The light theme paints the hexes the inactive light sheets carried."""
    _assert_theme_table(build_palette("light"), _LIGHT_ROLES, LIGHT_COLORS.disabled_text)


def test_build_palette_dark_matches_the_stylesheet_hexes() -> None:
    """The dark theme paints the hexes the inactive dark sheets carried."""
    _assert_theme_table(build_palette("dark"), _DARK_ROLES, DARK_COLORS.disabled_text)


def test_palette_with_recolours_only_the_named_roles() -> None:
    """A dialog repaints the roles it names and inherits the rest."""
    accent = "#1a73e8"
    palette = palette_with("light", {QPalette.ColorRole.Button: accent})
    for group in _groups():
        assert palette.color(group, QPalette.ColorRole.Button).name() == accent
    # Every other role keeps the theme's value, in every group.
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        for role, hex_value in _LIGHT_ROLES:
            if role == QPalette.ColorRole.Button:
                continue
            assert palette.color(group, role).name() == hex_value, (group, role)
    # A named *text* role keeps the muted colour in the disabled group.
    muted = palette_with("light", {QPalette.ColorRole.WindowText: "#605e5c"})
    assert (
        muted.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText).name()
        == LIGHT_COLORS.disabled_text
    )
    # A named surface role does take the new colour in the disabled group too.
    surface = palette_with("light", {QPalette.ColorRole.Button: accent})
    assert (
        surface.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button).name()
        == accent
    )


def test_apply_native_theme_replaces_the_application_palette() -> None:
    """``apply_native_theme`` swaps the app-wide default and restores nothing.

    The test puts the previous palette back so the rest of the session keeps
    the platform default it started with.
    """
    app = QApplication.instance()
    assert app is not None
    previous: Any = app.palette()
    try:
        apply_native_theme(app, "dark")
        assert app.palette().color(QPalette.ColorRole.Window).name() == DARK_COLORS.window
        apply_native_theme(app)
        assert (
            app.palette().color(QPalette.ColorRole.Window).name() == LIGHT_COLORS.window
        )
    finally:
        app.setPalette(previous)


def test_colors_for_returns_the_theme_table_of_record() -> None:
    """``colors_for`` is the single lookup the palette builders share."""
    assert colors_for("dark") is DARK_COLORS
    assert colors_for("light") is LIGHT_COLORS


def test_contrast_ratio_matches_wcag_reference_values() -> None:
    # WCAG 2.1 published reference pairs.
    assert contrast_ratio("#000000", "#ffffff") == 21.0
    assert contrast_ratio("#ffffff", "#000000") == 21.0
    assert contrast_ratio("#202124", "#ffffff") > 4.5
    assert contrast_ratio("#e6e6e6", "#1e1f22") > 4.5
    # A colour against itself is exactly 1:1.
    assert contrast_ratio("#cfe3fb", "#cfe3fb") == 1.0


def test_text_and_selection_pairs_clear_the_wcag_aa_threshold() -> None:
    # Text on a body surface, and the inverse pairs, in both themes.
    assert contrast_ratio(LIGHT_COLORS.text, LIGHT_COLORS.base) >= 4.5
    assert contrast_ratio(DARK_COLORS.text, DARK_COLORS.base) >= 4.5
    assert contrast_ratio(LIGHT_COLORS.highlighted_text, LIGHT_COLORS.highlight) >= 3.0
    assert contrast_ratio(DARK_COLORS.highlighted_text, DARK_COLORS.highlight) >= 3.0
    # Window paint roles pair with their text roles the same way.
    assert contrast_ratio(LIGHT_COLORS.window_text, LIGHT_COLORS.window) >= 4.5
    assert contrast_ratio(DARK_COLORS.window_text, DARK_COLORS.window) >= 4.5


def test_disabled_text_is_documented_below_full_contrast() -> None:
    # The disabled group is intentionally muted; the ratio is pinned as a
    # floor-to-floor contract, not an AA claim, and must stay legible (> 1.6).
    for theme in (LIGHT_COLORS, DARK_COLORS):
        ratio = contrast_ratio(theme.disabled_text, theme.base)
        assert ratio > 1.6
        assert ratio >= 4.5
