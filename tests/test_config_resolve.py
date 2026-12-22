# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for ``solidwriting.ui.config`` beyond theme resolution."""

from __future__ import annotations

from solidwriting.layout.clones import (
    ARABIC_FONT_FAMILY,
    CJK_FONT_FAMILY,
    HANGUL_FONT_FAMILY,
    HEBREW_FONT_FAMILY,
)
from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
)
from solidwriting.model.defaults import EditorTypography
from solidwriting.ui.config import (
    DEFAULT_BEHAVIOR,
    DEFAULT_FLOATING_TOOLBAR_BUTTONS,
    DEFAULT_FONTS,
    CjkConfig,
    ContextToolbarSpec,
    EditorBehavior,
    EditorConfigInput,
    FloatingToolbarButtonSpec,
    FloatingToolbarOptions,
    ResolvedConfig,
    ResolvedFloatingToolbar,
    SettingsSurfaceConfig,
    resolve_behavior,
    resolve_cjk,
    resolve_config,
    resolve_context_toolbars,
    resolve_floating_toolbar,
    resolve_fonts,
    resolve_settings,
)
from solidwriting.ui.theme import DEFAULT_THEME
from solidwriting.ui.ui_constants import INDENT_STEP_PX, ZOOM_STEP

# ---------------------------------------------------------------------------


def test_defaults_then_overrides() -> None:
    """
    "defaults then overrides"
    """
    assert resolve_behavior() == DEFAULT_BEHAVIOR
    b = resolve_behavior(EditorBehavior(zoom_step=1.25))
    assert b.zoom_step == 1.25
    assert b.zoom_min == DEFAULT_BEHAVIOR.zoom_min
    assert b.indent_step_px == DEFAULT_BEHAVIOR.indent_step_px


# ---------------------------------------------------------------------------


def _normal_char(cfg: ResolvedConfig) -> dict[str, object]:
    style = next(s for s in cfg.stylesheet.styles if s.id == "Normal")
    return style.char


def test_builds_a_default_stylesheet_from_the_typography_override() -> None:
    """
    "builds a default stylesheet from the typography override"
    """
    cfg = resolve_config(
        EditorConfigInput(
            override_default_styles=EditorTypography(
                font_family="Times New Roman, serif",
                font_size_px=14,
            )
        )
    )
    normal = _normal_char(cfg)
    assert normal["font_family"] == "Times New Roman, serif"
    assert normal["font_size_px"] == 14
    assert cfg.typography.font_family == "Times New Roman, serif"


def test_with_no_input_reproduces_the_built_in_look() -> None:
    """
    "with no input reproduces the built-in look"
    """
    cfg = resolve_config()
    assert cfg.theme == DEFAULT_THEME
    assert cfg.behavior == DEFAULT_BEHAVIOR
    assert _normal_char(cfg)["font_family"] == "Georgia, serif"


def test_defaults_develop_mode_off_and_honors_the_override() -> None:
    """
    "defaults develop mode off and honors the override"
    """
    assert resolve_config().develop is False
    assert resolve_config(EditorConfigInput(develop=False)).develop is False
    assert resolve_config(EditorConfigInput(develop=True)).develop is True


def test_resolves_the_floating_toolbar_option_default_on_with_the_builtin_buttons() -> None:
    """
    "resolves the floatingToolbar option (default on, with the built-in buttons)"
    """
    ft = resolve_config().floating_toolbar
    assert ft.enabled is True
    assert ft.on_caret is False
    assert ft.buttons == DEFAULT_FLOATING_TOOLBAR_BUTTONS


# ---------------------------------------------------------------------------


def test_treats_absent_or_true_as_enabled_with_the_default_button_set() -> None:
    """
    Treats absent/true as enabled with the default button set.
    """
    for value in (None, True):
        assert resolve_floating_toolbar(value) == ResolvedFloatingToolbar(
            enabled=True,
            on_caret=False,
            buttons=DEFAULT_FLOATING_TOOLBAR_BUTTONS,
        )


def test_treats_false_as_disabled_still_carrying_the_default_buttons() -> None:
    """
    "treats false as disabled (still carrying the default buttons)"
    """
    r = resolve_floating_toolbar(False)
    assert r.enabled is False
    assert r.buttons == DEFAULT_FLOATING_TOOLBAR_BUTTONS


def test_honors_enabled_on_caret_and_a_custom_button_list() -> None:
    """
    "honors enabled/onCaret and a custom button list"
    """
    buttons = ("bold", "italic", "|", "color")
    r = resolve_floating_toolbar(FloatingToolbarOptions(on_caret=True, buttons=buttons))
    assert r.enabled is True
    assert r.on_caret is True
    assert r.buttons == buttons


def test_falls_back_to_the_default_set_for_an_empty_buttons_array() -> None:
    """
    "falls back to the default set for an empty buttons array"
    """
    r = resolve_floating_toolbar(FloatingToolbarOptions(buttons=()))
    assert r.buttons == DEFAULT_FLOATING_TOOLBAR_BUTTONS


def test_keeps_a_custom_button_spec_verbatim_in_the_list() -> None:
    """
    "keeps a custom button spec verbatim in the list"
    """
    spec = FloatingToolbarButtonSpec(id="myco.upper", label="UP", on_click=lambda ctx: None)
    r = resolve_floating_toolbar(FloatingToolbarOptions(buttons=(spec, "|", "bold")))
    assert r.buttons[0] is spec
    assert r.buttons[2] == "bold"


# ---------------------------------------------------------------------------
# Extra resolvers with no model counterpart


def test_resolve_settings_defaults_every_pane_on_and_honors_overrides() -> None:
    """``resolveSettings``: everything shown by default; ``False`` panes stick."""
    assert resolve_settings() == resolve_settings(SettingsSurfaceConfig())
    r = resolve_settings(SettingsSurfaceConfig(enabled=False, theme=False))
    assert r.enabled is False
    assert r.theme is False
    assert r.chrome is True  # untouched pane keeps the default


def test_resolve_cjk_defaults_the_bundled_fallback_fonts() -> None:
    """``resolveCjk``: bundled CJK/Arabic/Hebrew faces; ``""`` opt-out preserved."""
    r = resolve_cjk()
    assert (r.fallback_font, r.arabic_fallback_font, r.hebrew_fallback_font) == (
        CJK_FONT_FAMILY,
        ARABIC_FONT_FAMILY,
        HEBREW_FONT_FAMILY,
    )
    assert r.locale is None
    opt_out = resolve_cjk(CjkConfig(locale="ja", fallback_font=""))
    assert opt_out.locale == "ja"
    assert opt_out.fallback_font == ""  # explicit "" is the opt-out, not a default
    assert opt_out.arabic_fallback_font == ARABIC_FONT_FAMILY


def test_resolve_cjk_defaults_the_hangul_fallback_font() -> None:
    """``resolveCjk``: the bundled Hangul face is the default; ``""`` opts out."""
    assert resolve_cjk().hangul_fallback_font == HANGUL_FONT_FAMILY
    assert (
        resolve_cjk(CjkConfig(hangul_fallback_font="MyKR")).hangul_fallback_font == "MyKR"
    )
    assert resolve_cjk(CjkConfig(hangul_fallback_font="")).hangul_fallback_font == ""


def test_resolve_fonts_clones_the_nested_faces_and_sizing() -> None:
    """``resolveFonts``: fresh instances (never the shared DEFAULT_FONTS object)."""
    assert resolve_fonts() == DEFAULT_FONTS
    assert resolve_fonts() is not DEFAULT_FONTS  
    original = CustomFontDef(
        family="MyFont",
        faces=CustomFontFaces(regular="a.ttf"),
        sizing=FontSizing(ascent=0.8, descent=0.2),
    )
    r = resolve_fonts(FontsConfig(disable_builtin=("Calibri",), fonts=(original,)))
    assert r is not DEFAULT_FONTS
    assert r.disable_builtin == ("Calibri",)
    cloned = r.fonts[0]
    assert cloned is not original
    assert cloned.faces is not original.faces
    assert cloned.sizing is not original.sizing
    assert cloned == original  # same values after the deep clone


def test_resolve_context_toolbars_returns_a_plain_copy() -> None:
    """``resolveContextToolbars``: a plain copy, ``()`` when absent."""
    spec = ContextToolbarSpec(id="myco.table", when=lambda ctx: True, buttons=())
    out = resolve_context_toolbars([spec])
    assert out == (spec,)
    assert out is not resolve_context_toolbars([spec])  # a fresh tuple each call
    assert resolve_context_toolbars() == ()


def test_resolve_config_defaults_the_shell_flags() -> None:
    """``resolveConfig``: organize/chrome defaults ( only pins develop)."""
    cfg = resolve_config()
    assert cfg.organize_pages is True
    assert cfg.chrome == "ribbon"
    assert cfg.settings.enabled is True
    assert cfg.context_toolbars == ()
    assert cfg == resolve_config(EditorConfigInput(organize_pages=True, chrome="ribbon"))


def test_default_behavior_seeds_from_the_ui_constants() -> None:
    """``DEFAULT_BEHAVIOR`` is seeded from (ZOOM_STEP / INDENT_STEP_PX)."""
    assert DEFAULT_BEHAVIOR.zoom_step == ZOOM_STEP
    assert DEFAULT_BEHAVIOR.indent_step_px == INDENT_STEP_PX
