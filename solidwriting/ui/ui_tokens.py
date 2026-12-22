# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared SolidWriting UI design tokens: typography, spacing, surfaces, and helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QWidget

from solidwriting.ui.native_theme import (
    WCAG_AA_NON_TEXT,
    WCAG_AA_TEXT,
    ThemeName,
    colors_for,
    contrast_ratio,
    palette_with,
)

__all__ = [
    "BTN_H",
    "CTRL_H",
    "AQUA_TOKENS",
    "DARK_TOKENS",
    "FONT_BODY",
    "FRUTIGER_AERO_TOKENS",
    "FONT_CAPTION",
    "FONT_HEADING",
    "FONT_MONO",
    "FONT_SECTION",
    "FONT_TITLE",
    "HIGH_CONTRAST_TOKENS",
    "LUNA_TOKENS",
    "LIGHT_TOKENS",
    "RADIUS_LG",
    "RADIUS_MD",
    "RADIUS_SM",
    "SPACE_LG",
    "SPACE_MD",
    "SPACE_SM",
    "SPACE_XL",
    "SPACE_XS",
    "TOUCH_MIN_H",
    "WIN98_TOKENS",
    "ContrastRequirement",
    "UiTokens",
    "accent_button_hover_palette",
    "accent_button_palette",
    "contrast_failures",
    "contrast_requirements",
    "make_divider",
    "style_primary_button",
    "style_section_heading",
    "tokens_for",
]

# Typography ladder (px)
FONT_TITLE: Final[int] = 18
FONT_HEADING: Final[int] = 14
FONT_SECTION: Final[int] = 12
FONT_BODY: Final[int] = 13
FONT_CAPTION: Final[int] = 11
FONT_MONO: Final[int] = 12

# Spacing scale (px)
SPACE_XS: Final[int] = 4
SPACE_SM: Final[int] = 8
SPACE_MD: Final[int] = 12
SPACE_LG: Final[int] = 16
SPACE_XL: Final[int] = 20

# Control sizing & radii (px)
CTRL_H: Final[int] = 30
BTN_H: Final[int] = 32
TOUCH_MIN_H: Final[int] = 38
RADIUS_SM: Final[int] = 4
RADIUS_MD: Final[int] = 6
RADIUS_LG: Final[int] = 8


@dataclass(frozen=True, slots=True, kw_only=True)
class UiTokens:
    """Semantic color tokens for one SolidWriting UI theme."""

    surface_window: str
    surface_card: str
    surface_subtle: str
    surface_rail: str
    surface_hover: str
    border_subtle: str
    border_strong: str
    ink_primary: str
    ink_secondary: str
    ink_muted: str
    disabled_ink: str
    placeholder_ink: str
    accent_fill: str
    accent_hover_fill: str
    accent_ink: str
    accent_disabled_ink: str
    accent_subtle: str
    accent_text: str
    focus_ring: str
    danger_ink: str
    danger_fill: str
    success_fill: str
    success_ink: str
    selection_fill: str
    selection_ink: str


LIGHT_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#f7f7f5",
    surface_card="#ffffff",
    surface_subtle="#f1f1ee",
    surface_rail="#f1f1ee",
    surface_hover="#ecece8",
    border_subtle="#d4d4d8",
    border_strong="#6e6e78",
    ink_primary="#18181b",
    ink_secondary="#52525b",
    ink_muted="#52525b",
    disabled_ink="#5e5e67",
    placeholder_ink="#52525b",
    accent_fill="#1d4ed8",
    accent_hover_fill="#1e40af",
    accent_ink="#ffffff",
    accent_disabled_ink="#dbeafe",
    accent_subtle="#e8f0fe",
    accent_text="#1e3a8a",
    focus_ring="#1d4ed8",
    danger_ink="#b23b34",
    danger_fill="#fdecea",
    success_fill="#137333",
    success_ink="#ffffff",
    selection_fill="#e8f0fe",
    selection_ink="#1e3a8a",
)

DARK_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#1e1f22",
    surface_card="#25272c",
    surface_subtle="#18191c",
    surface_rail="#18191c",
    surface_hover="#3b3f49",
    border_subtle="#3c4049",
    border_strong="#8a93a2",
    ink_primary="#dfe1e5",
    ink_secondary="#c4c9d2",
    ink_muted="#b0b7c3",
    disabled_ink="#b0b7c3",
    placeholder_ink="#b0b7c3",
    accent_fill="#548af7",
    accent_hover_fill="#6c9bff",
    accent_ink="#0b1220",
    accent_disabled_ink="#1a2438",
    accent_subtle="#2e436e",
    accent_text="#a9c7ff",
    focus_ring="#7cb0ff",
    danger_ink="#f29a93",
    danger_fill="#442628",
    success_fill="#137333",
    success_ink="#ffffff",
    selection_fill="#2e436e",
    selection_ink="#ffffff",
)

HIGH_CONTRAST_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#000000",
    surface_card="#0e0e0e",
    surface_subtle="#0a0a0a",
    surface_rail="#000000",
    surface_hover="#262626",
    border_subtle="#d4d4d4",
    border_strong="#ffffff",
    ink_primary="#ffffff",
    ink_secondary="#f0f0f0",
    ink_muted="#d4d4d4",
    disabled_ink="#d4d4d4",
    placeholder_ink="#d4d4d4",
    accent_fill="#f59e0b",
    accent_hover_fill="#ffb52e",
    accent_ink="#000000",
    accent_disabled_ink="#3a2e12",
    accent_subtle="#2e2408",
    accent_text="#f59e0b",
    focus_ring="#f59e0b",
    danger_ink="#ff7b7b",
    danger_fill="#3b0a0a",
    success_fill="#137333",
    success_ink="#ffffff",
    selection_fill="#f59e0b",
    selection_ink="#000000",
)

FRUTIGER_AERO_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#c6e2f0",
    surface_card="#fafdff",
    surface_subtle="#e8f5fc",
    surface_rail="#d0eefa",
    surface_hover="#b8e4f5",
    border_subtle="#87c3e1",
    border_strong="#3f7896",
    ink_primary="#123750",
    ink_secondary="#2e5a76",
    ink_muted="#2e5a76",
    disabled_ink="#2e5a76",
    placeholder_ink="#2e5a76",
    accent_fill="#006e9e",
    accent_hover_fill="#005f88",
    accent_ink="#ffffff",
    accent_disabled_ink="#d6ecf8",
    accent_subtle="#d6ecf8",
    accent_text="#0a4d6e",
    focus_ring="#005f8c",
    danger_ink="#9a2e28",
    danger_fill="#fdecea",
    success_fill="#137333",
    success_ink="#ffffff",
    selection_fill="#def2fc",
    selection_ink="#123750",
)

WIN98_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#c0c0c0",
    surface_card="#ffffff",
    surface_subtle="#d4d0c8",
    surface_rail="#c0c0c0",
    surface_hover="#d8d8d8",
    border_subtle="#808080",
    border_strong="#303030",
    ink_primary="#000000",
    ink_secondary="#202020",
    ink_muted="#202020",
    disabled_ink="#3a3a3a",
    placeholder_ink="#3a3a3a",
    accent_fill="#000080",
    accent_hover_fill="#00009a",
    accent_ink="#ffffff",
    accent_disabled_ink="#b8b8e8",
    accent_subtle="#dedef0",
    accent_text="#000080",
    focus_ring="#000080",
    danger_ink="#8b0000",
    danger_fill="#ffffff",
    success_fill="#006400",
    success_ink="#ffffff",
    selection_fill="#dedef0",
    selection_ink="#000080",
)

LUNA_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#ece9d8",
    surface_card="#ffffff",
    surface_subtle="#f3f1e4",
    surface_rail="#f3f1e4",
    surface_hover="#e6e2cc",
    border_subtle="#a09d8c",
    border_strong="#6b6550",
    ink_primary="#000000",
    ink_secondary="#4a4a3e",
    ink_muted="#4a4a3e",
    disabled_ink="#4a4a3e",
    placeholder_ink="#4a4a3e",
    accent_fill="#1556c5",
    accent_hover_fill="#0e46a8",
    accent_ink="#ffffff",
    accent_disabled_ink="#c9d9f5",
    accent_subtle="#e1ebfc",
    accent_text="#1556c5",
    focus_ring="#1556c5",
    danger_ink="#a42f26",
    danger_fill="#f5dedb",
    success_fill="#137333",
    success_ink="#ffffff",
    selection_fill="#e1ebfc",
    selection_ink="#1556c5",
)

AQUA_TOKENS: Final[UiTokens] = UiTokens(
    surface_window="#ececec",
    surface_card="#fafafc",
    surface_subtle="#f2f4f8",
    surface_rail="#e0e4ec",
    surface_hover="#cfd6e4",
    border_subtle="#aaacb6",
    border_strong="#626b7a",
    ink_primary="#141923",
    ink_secondary="#4a5362",
    ink_muted="#4a5362",
    disabled_ink="#4a5362",
    placeholder_ink="#4a5362",
    accent_fill="#0066cc",
    accent_hover_fill="#0055ad",
    accent_ink="#ffffff",
    accent_disabled_ink="#e0ecfc",
    accent_subtle="#dfecfc",
    accent_text="#004c99",
    focus_ring="#0055ad",
    danger_ink="#9e2f29",
    danger_fill="#fdecea",
    success_fill="#137333",
    success_ink="#ffffff",
    selection_fill="#dfecfc",
    selection_ink="#0066cc",
)

_TOKENS_BY_THEME: Final[dict[ThemeName, UiTokens]] = {
    "light": LIGHT_TOKENS,
    "dark": DARK_TOKENS,
    "high_contrast": HIGH_CONTRAST_TOKENS,
    "frutiger_aero": FRUTIGER_AERO_TOKENS,
    "win98": WIN98_TOKENS,
    "luna": LUNA_TOKENS,
    "aqua": AQUA_TOKENS,
}


def tokens_for(theme: ThemeName) -> UiTokens:
    """Return the semantic :class:`UiTokens` table for ``theme``."""
    return _TOKENS_BY_THEME.get(theme, LIGHT_TOKENS)


@dataclass(frozen=True, slots=True)
class ContrastRequirement:
    """One foreground/background pair and the WCAG ratio it must clear."""

    label: str
    foreground: str
    background: str
    minimum: float


def contrast_requirements(theme: ThemeName) -> tuple[ContrastRequirement, ...]:
    """Every contrast pair the palette and semantic tokens promise for ``theme``.

    Text pairs use the WCAG AA 4.5:1 threshold; non-text boundaries and focus
    rings use the 3:1 threshold; disabled palette text is held to the 3:1
    non-text floor while :attr:`UiTokens.disabled_ink` keeps the full 4.5:1
    text contrast for explicitly styled disabled labels.
    """
    palette = colors_for(theme)
    t = tokens_for(theme)
    surfaces = {
        "window": t.surface_window,
        "card": t.surface_card,
        "subtle": t.surface_subtle,
        "rail": t.surface_rail,
        "hover": t.surface_hover,
    }
    checks: list[ContrastRequirement] = [
        ContrastRequirement(
            "palette window text on window", palette.window_text, palette.window, WCAG_AA_TEXT
        ),
        ContrastRequirement(
            "palette window text on alternate base",
            palette.window_text,
            palette.alternate_base,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement("palette text on base", palette.text, palette.base, WCAG_AA_TEXT),
        ContrastRequirement(
            "palette text on alternate base", palette.text, palette.alternate_base, WCAG_AA_TEXT
        ),
        ContrastRequirement(
            "palette button text on button",
            palette.button_text,
            palette.button,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement(
            "palette placeholder on base",
            palette.placeholder_text,
            palette.base,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement(
            "palette placeholder on window",
            palette.placeholder_text,
            palette.window,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement(
            "palette highlighted text on highlight",
            palette.highlighted_text,
            palette.highlight,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement("palette link on base", palette.link, palette.base, WCAG_AA_TEXT),
        ContrastRequirement("palette link on window", palette.link, palette.window, WCAG_AA_TEXT),
        ContrastRequirement(
            "palette tooltip text on tooltip base",
            palette.tool_tip_text,
            palette.tool_tip_base,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement(
            "palette disabled text on base",
            palette.disabled_text,
            palette.base,
            WCAG_AA_NON_TEXT,
        ),
        ContrastRequirement(
            "palette disabled text on window",
            palette.disabled_text,
            palette.window,
            WCAG_AA_NON_TEXT,
        ),
        ContrastRequirement(
            "palette disabled text on button",
            palette.disabled_text,
            palette.button,
            WCAG_AA_NON_TEXT,
        ),
        ContrastRequirement("accent ink on accent fill", t.accent_ink, t.accent_fill, WCAG_AA_TEXT),
        ContrastRequirement(
            "accent ink on accent hover fill",
            t.accent_ink,
            t.accent_hover_fill,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement(
            "disabled accent ink on accent fill",
            t.accent_disabled_ink,
            t.accent_fill,
            WCAG_AA_TEXT,
        ),
        ContrastRequirement(
            "accent text on accent subtle", t.accent_text, t.accent_subtle, WCAG_AA_TEXT
        ),
        ContrastRequirement(
            "accent text on surface card", t.accent_text, t.surface_card, WCAG_AA_TEXT
        ),
        ContrastRequirement(
            "danger ink on danger fill", t.danger_ink, t.danger_fill, WCAG_AA_TEXT
        ),
        ContrastRequirement(
            "success ink on success fill", t.success_ink, t.success_fill, WCAG_AA_TEXT
        ),
        ContrastRequirement(
            "selection ink on selection fill", t.selection_ink, t.selection_fill, WCAG_AA_TEXT
        ),
    ]
    ink_roles = {
        "primary": t.ink_primary,
        "secondary": t.ink_secondary,
        "muted": t.ink_muted,
        "placeholder": t.placeholder_ink,
        "disabled": t.disabled_ink,
        "danger": t.danger_ink,
    }
    for surface_name, surface in surfaces.items():
        for ink_name, ink in ink_roles.items():
            checks.append(
                ContrastRequirement(
                    f"{ink_name} ink on {surface_name} surface",
                    ink,
                    surface,
                    WCAG_AA_TEXT,
                )
            )
        checks.append(
            ContrastRequirement(
                f"strong border on {surface_name} surface",
                t.border_strong,
                surface,
                WCAG_AA_NON_TEXT,
            )
        )
        checks.append(
            ContrastRequirement(
                f"focus ring on {surface_name} surface",
                t.focus_ring,
                surface,
                WCAG_AA_NON_TEXT,
            )
        )
    return tuple(checks)


def contrast_failures(theme: ThemeName) -> tuple[str, ...]:
    """Human-readable WCAG failures for ``theme`` (empty when every pair passes)."""
    out: list[str] = []
    for check in contrast_requirements(theme):
        ratio = contrast_ratio(check.foreground, check.background)
        if ratio < check.minimum:
            out.append(
                f"{theme}: {check.label} is {ratio:.2f}:1 "
                f"({check.foreground} on {check.background}; needs {check.minimum:.1f}:1)"
            )
    return tuple(out)


def accent_button_palette(theme: ThemeName) -> QPalette:
    """Palette for a filled accent/primary button with a readable disabled state.

    ``palette_with`` mutes named text roles in the disabled group to the window's
    disabled ink; over a filled accent that ink loses contrast, so the accent face
    keeps its own readable ``accent_disabled_ink`` in the disabled group.
    """
    t = tokens_for(theme)
    palette = palette_with(
        theme,
        {
            QPalette.ColorRole.Button: t.accent_fill,
            QPalette.ColorRole.Window: t.accent_fill,
            QPalette.ColorRole.ButtonText: t.accent_ink,
            QPalette.ColorRole.WindowText: t.accent_ink,
            QPalette.ColorRole.Light: t.accent_fill,
            QPalette.ColorRole.Mid: t.accent_fill,
            QPalette.ColorRole.Dark: t.accent_fill,
        },
    )
    disabled_ink = QColor(t.accent_disabled_ink)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled_ink)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled_ink)
    return palette


def accent_button_hover_palette(theme: ThemeName) -> QPalette:
    """Hover palette for a filled accent/primary button."""
    t = tokens_for(theme)
    return palette_with(
        theme,
        {
            QPalette.ColorRole.Button: t.accent_hover_fill,
            QPalette.ColorRole.Window: t.accent_hover_fill,
            QPalette.ColorRole.ButtonText: t.accent_ink,
            QPalette.ColorRole.WindowText: t.accent_ink,
            QPalette.ColorRole.Light: t.accent_hover_fill,
            QPalette.ColorRole.Mid: t.accent_hover_fill,
            QPalette.ColorRole.Dark: t.accent_hover_fill,
        },
    )


def style_primary_button(button: QPushButton, theme: ThemeName) -> None:
    """Apply the theme's primary action button palette and height."""
    button.setAutoFillBackground(True)
    button.setMinimumHeight(BTN_H)
    button.setPalette(accent_button_palette(theme))
    font = button.font()
    font.setWeight(QFont.Weight.DemiBold)
    button.setFont(font)


def style_section_heading(label: QLabel, theme: ThemeName) -> None:
    """Style a section title consistently across dialogs and panes."""
    t = tokens_for(theme)
    font = label.font()
    font.setPixelSize(FONT_SECTION)
    font.setWeight(QFont.Weight.DemiBold)
    label.setFont(font)
    label.setPalette(palette_with(theme, {QPalette.ColorRole.WindowText: t.ink_secondary}))


def make_divider(
    theme: ThemeName,
    *,
    horizontal: bool = True,
    parent: QWidget | None = None,
) -> QFrame:
    """Create a subtle 1px themed hairline divider."""
    t = tokens_for(theme)
    line = QFrame(parent)
    line.setFrameShape(QFrame.Shape.HLine if horizontal else QFrame.Shape.VLine)
    line.setFrameShadow(QFrame.Shadow.Plain)
    if horizontal:
        line.setFixedHeight(1)
    else:
        line.setFixedWidth(1)
    line.setAutoFillBackground(True)
    line.setPalette(palette_with(theme, {QPalette.ColorRole.Window: t.border_subtle}))
    return line
