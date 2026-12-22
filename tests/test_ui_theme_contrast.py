# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""WCAG contrast regressions for the SolidWriting theme system and widgets.

Every theme's palette and semantic tokens must stay readable, including the
the seven workspace palettes from SolidWriting, including Light, Dark, High Contrast,
Frutiger Aero, Classic 98, Luna and Aqua.
These tests compute real WCAG 2.1 contrast ratios rather than pinning a handful
of hexes, so a future token change cannot quietly reintroduce white-on-white
text or an invisible component edge.
"""

from __future__ import annotations

import re
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QAbstractButton, QLabel, QPushButton

from solidwriting.ui.command_palette import (
    _EMPTY_TEXT,
    _HINT_TEXT,
    _HINT_TEXT_SEL,
    _ROW_SELECTED,
    _ROW_SELECTED_TEXT,
)
from solidwriting.ui.context_menu import _ACCENT_TEXT, _DISABLED_TEXT, _HEADER_TEXT
from solidwriting.ui.floating_format_bar import _button_palette
from solidwriting.ui.mini_toolbar import _btn_palette
from solidwriting.ui.native_theme import (
    THEME_NAMES,
    WCAG_AA_NON_TEXT,
    WCAG_AA_TEXT,
    colors_for,
    contrast_ratio,
    resolve_theme_name,
    scrollbar_stylesheet,
    theme_pick,
)
from solidwriting.ui.object_position_overlays import LiveDimensionHud
from solidwriting.ui.platform_profile import ANDROID_PROFILE
from solidwriting.ui.ribbon_tab_design import _StyleSetCard
from solidwriting.ui.theme import canvas_theme_for
from solidwriting.ui.ui_tokens import (
    accent_button_palette,
    contrast_failures,
    contrast_requirements,
    style_primary_button,
    tokens_for,
)


def test_every_theme_palette_and_token_pair_meets_wcag_contrast() -> None:
    """All palette and semantic-token pairs clear their WCAG thresholds."""
    assert set(THEME_NAMES) == {
        "light",
        "dark",
        "high_contrast",
        "frutiger_aero",
        "win98",
        "luna",
        "aqua",
    }
    for theme in THEME_NAMES:
        failures = contrast_failures(theme)
        assert failures == (), "\n".join(failures)
        assert contrast_requirements(theme)
        assert contrast_ratio(tokens_for(theme).ink_primary, tokens_for(theme).surface_window) >= (
            WCAG_AA_TEXT
        )


def test_light_theme_muted_disabled_and_placeholder_text_are_readable() -> None:
    """Light surfaces keep muted, disabled and placeholder copy above 4.5:1."""
    light = tokens_for("light")
    for surface in (
        light.surface_window,
        light.surface_card,
        light.surface_subtle,
        light.surface_rail,
        light.surface_hover,
    ):
        assert contrast_ratio(light.ink_muted, surface) >= WCAG_AA_TEXT, surface
        assert contrast_ratio(light.ink_secondary, surface) >= WCAG_AA_TEXT, surface
        assert contrast_ratio(light.disabled_ink, surface) >= WCAG_AA_TEXT, surface
        assert contrast_ratio(light.placeholder_ink, surface) >= WCAG_AA_TEXT, surface
    palette = colors_for("light")
    assert contrast_ratio(palette.disabled_text, palette.base) >= WCAG_AA_NON_TEXT
    assert contrast_ratio(palette.placeholder_text, palette.base) >= WCAG_AA_TEXT


def test_style_set_card_heading_is_not_white_on_white_in_light_and_warm_themes(
    qapp: Any,
) -> None:
    """The Design tab preview card's 'Heading 1' ink stays visible on its card."""
    for theme in THEME_NAMES:
        card = _StyleSetCard("Default", tokens_for(theme).accent_text, 4, theme)
        card.resize(84, 58)
        card.show()
        qapp.processEvents()
        try:
            image = card.grab().toImage()
            surface = tokens_for(theme).surface_card
            best = 1.0
            for y in range(16, 28):
                for x in range(7, 77):
                    pixel = image.pixelColor(x, y)
                    if pixel.alpha() == 0:
                        continue
                    best = max(best, contrast_ratio(pixel.name(), surface))
            assert best >= WCAG_AA_TEXT, f"{theme}: heading text contrast is only {best:.2f}:1"
        finally:
            card.close()


def test_mini_toolbar_active_button_ink_is_readable_on_active_face_across_themes() -> None:
    """Active mini-toolbar buttons pair the subtle accent with accent text."""
    for theme in THEME_NAMES:
        palette = _btn_palette(theme, active=True)
        fg = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText)
        bg = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Button)
        assert contrast_ratio(fg.name(), bg.name()) >= WCAG_AA_TEXT, theme


def test_high_contrast_floating_format_bar_active_button_is_not_white_on_amber() -> None:
    """High contrast swaps the active face to amber and the ink to black."""
    palette = _button_palette("high_contrast", active=True)
    fg = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText)
    bg = palette.color(QPalette.ColorGroup.Active, QPalette.ColorRole.Button)
    assert bg.name() == "#f59e0b"
    assert contrast_ratio(fg.name(), bg.name()) >= WCAG_AA_TEXT


def test_live_dimension_hud_snapped_pair_clears_wcag_on_every_theme() -> None:
    """The snapped HUD's foreground/background pair is readable in every theme."""
    hud = LiveDimensionHud()
    try:
        for theme in THEME_NAMES:
            hud.show_hud("10 x 20", 10, 10, snapped=True, theme_mode=theme)
            style = hud.styleSheet()
            bg = re.search(r"background-color:\s*(#[0-9a-fA-F]{6})", style)
            fg = re.search(r"(?<!-)color:\s*(#[0-9a-fA-F]{6})", style)
            assert bg is not None and fg is not None, (theme, style)
            assert contrast_ratio(fg.group(1), bg.group(1)) >= WCAG_AA_TEXT, theme
    finally:
        hud.close()


def test_command_palette_hint_and_empty_text_clear_wcag_for_all_themes() -> None:
    """Command palette hints, selected hints, labels and empty state are readable."""
    for theme in THEME_NAMES:
        window = colors_for(theme).window
        assert contrast_ratio(_HINT_TEXT[theme], window) >= WCAG_AA_TEXT, theme
        assert contrast_ratio(_EMPTY_TEXT[theme], window) >= WCAG_AA_TEXT, theme
        assert (
            contrast_ratio(_HINT_TEXT_SEL[theme], _ROW_SELECTED[theme]) >= WCAG_AA_TEXT
        ), theme
        assert (
            contrast_ratio(_ROW_SELECTED_TEXT[theme], _ROW_SELECTED[theme]) >= WCAG_AA_TEXT
        ), theme


def test_context_menu_muted_meta_and_disabled_text_clear_contrast() -> None:
    """Context menu headers, shortcuts and disabled rows stay legible."""
    for theme in THEME_NAMES:
        panel = colors_for(theme).window
        assert contrast_ratio(_ACCENT_TEXT[theme], panel) >= WCAG_AA_TEXT, theme
        assert contrast_ratio(_HEADER_TEXT[theme], panel) >= WCAG_AA_TEXT, theme
        # Disabled rows are exempt from the AA text floor but must stay legible.
        assert contrast_ratio(_DISABLED_TEXT[theme], panel) >= WCAG_AA_NON_TEXT, theme


def test_scrollbar_handles_clear_three_to_one_against_tracks_for_all_themes() -> None:
    """Scrollbar thumb, hover and pressed handles stay distinct from their tracks."""
    for theme in THEME_NAMES:
        qss = scrollbar_stylesheet(theme)
        track = re.search(r"QScrollBar:vertical \{ background: (#[0-9a-fA-F]{6})", qss)
        thumb = re.search(r"QScrollBar::handle:vertical \{ background: (#[0-9a-fA-F]{6})", qss)
        hover = re.search(
            r"QScrollBar::handle:vertical:hover \{ background: (#[0-9a-fA-F]{6})", qss
        )
        pressed = re.search(
            r"QScrollBar::handle:vertical:pressed \{ background: (#[0-9a-fA-F]{6})", qss
        )
        assert track and thumb and hover and pressed, theme
        for name, match in (("thumb", thumb), ("hover", hover), ("pressed", pressed)):
            ratio = contrast_ratio(match.group(1), track.group(1))
            assert ratio >= WCAG_AA_NON_TEXT, f"{theme} {name} handle is {ratio:.2f}:1"


def test_ruler_ticks_and_labels_are_readable_in_every_canvas_theme() -> None:
    """Ruler numerals clear AA text contrast and ticks clear non-text contrast."""
    for theme in THEME_NAMES:
        ruler = canvas_theme_for(theme).ruler
        assert contrast_ratio(ruler.label, ruler.content) >= WCAG_AA_TEXT, theme
        assert contrast_ratio(ruler.line, ruler.content) >= WCAG_AA_NON_TEXT, theme


def test_comment_avatar_ink_clears_wcag_for_author_tints() -> None:
    """Review comment initials pick black or white ink with AA contrast."""
    from solidwriting.model.change import color_for_id
    from solidwriting.ui.editor_panes import _avatar_ink

    for author_id in ("alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi"):
        tint = color_for_id(author_id)
        ink = _avatar_ink(tint)
        assert ink in ("#000000", "#ffffff")
        assert contrast_ratio(ink, tint) >= WCAG_AA_TEXT, (author_id, tint, ink)


def test_primary_button_disabled_ink_clears_wcag_on_accent_fill(qapp: Any) -> None:
    """Disabled primary buttons keep readable text on their accent face."""
    for theme in THEME_NAMES:
        palette = accent_button_palette(theme)
        ground = palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button)
        for role in (QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
            ink = palette.color(QPalette.ColorGroup.Disabled, role)
            assert contrast_ratio(ink.name(), ground.name()) >= WCAG_AA_TEXT, (theme, role)
        button = QPushButton("Apply")
        style_primary_button(button, theme)
        disabled_ink = button.palette().color(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText
        )
        assert (
            contrast_ratio(disabled_ink.name(), tokens_for(theme).accent_fill) >= WCAG_AA_TEXT
        ), theme
        button.deleteLater()


def test_mobile_shell_controls_and_ribbon_captions_clear_wcag_in_every_theme(
    build: Any, qapp: Any
) -> None:
    editor = build(
        doc=doc_of("Theme contrast phone shell"),
        ribbon=True,
        platform_profile=ANDROID_PROFILE,
    )
    try:
        editor.window.resize(360, 640)
        editor.window.show()
        qapp.processEvents()
        editor.apply_responsive_layout(360, 640, platform_profile=ANDROID_PROFILE)
        qapp.processEvents()
        toolbar = editor.toolbar
        for theme in THEME_NAMES:
            editor.set_theme(theme)
            qapp.processEvents()
            tokens = tokens_for(theme)
            for button in (
                toolbar.mobile_back_btn,
                toolbar.mobile_focus_btn,
                toolbar.mobile_documents_btn,
                toolbar.mobile_background_btn,
            ):
                palette = button.palette()
                ground = palette.color(QPalette.ColorRole.Window).name()
                for role in (
                    QPalette.ColorRole.ButtonText,
                    QPalette.ColorRole.WindowText,
                ):
                    ink = palette.color(role).name()
                    assert contrast_ratio(ink, ground) >= WCAG_AA_TEXT, (
                        theme,
                        button.text(),
                        role,
                        ink,
                        ground,
                    )
            captions = toolbar._bodies.findChildren(QLabel, "rib-label")
            assert captions
            for caption in captions:
                ink = caption.palette().color(QPalette.ColorRole.WindowText).name()
                assert contrast_ratio(ink, tokens.surface_window) >= WCAG_AA_TEXT, (
                    theme,
                    caption.text(),
                    ink,
                    tokens.surface_window,
                )
            for caption in captions:
                assert (
                    caption.palette()
                    .color(QPalette.ColorRole.WindowText)
                    .name()
                    .lower()
                    == tokens.ink_muted.lower()
                ), (theme, caption.text())

        home_panel = toolbar._panels["home"]
        style_cards = home_panel.findChildren(QAbstractButton, "style-card")
        assert style_cards
        for card in style_cards:
            assert card.accessibleName().strip()
        for button in home_panel.findChildren(QAbstractButton):
            if button.isVisibleTo(home_panel):
                assert button.accessibleName().strip(), (
                    button.objectName(),
                    button.text(),
                    button.toolTip(),
                )
    finally:
        editor.destroy()


def test_resolve_theme_name_and_theme_pick_handle_case_whitespace_and_aliases() -> None:
    assert resolve_theme_name("Dark") == "dark"
    assert resolve_theme_name("  aqua ") == "aqua"
    assert resolve_theme_name("Win98") == "win98"
    assert resolve_theme_name("LUNA") == "luna"
    assert resolve_theme_name("Frutiger_Aero") == "frutiger_aero"
    assert resolve_theme_name("High_Contrast") == "high_contrast"
    assert resolve_theme_name("slate") == "dark"
    assert resolve_theme_name("warm_paper") == "light"
    assert resolve_theme_name("unknown") == "light"

    mapping = {"light": "#fff", "dark": "#000"}
    assert theme_pick(mapping, "slate") == "#000"
    assert theme_pick(mapping, "Dark") == "#000"
    assert theme_pick(mapping, "warm_paper") == "#fff"
