# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Per-instance editor configuration - typography, behavior, and toolbars."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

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
    ResolvedFontsConfig,
)
from solidwriting.model.defaults import EditorTypography
from solidwriting.model.position import DocSelection
from solidwriting.model.stylesheet import Stylesheet, make_default_stylesheet
from solidwriting.ui.current_format import CurrentFormat
from solidwriting.ui.floating_bar_position import AnchorRect
from solidwriting.ui.theme import EditorTheme, ResolvedTheme, resolve_theme
from solidwriting.ui.ui_constants import INDENT_STEP_PX, ZOOM_MAX, ZOOM_MIN, ZOOM_STEP

__all__ = [
    "ChromePreset",
    "CjkConfig",
    "ContextToolbarSpec",
    "CustomFontDef",
    "CustomFontFaces",
    "DEFAULT_BEHAVIOR",
    "DEFAULT_FLOATING_TOOLBAR_BUTTONS",
    "DEFAULT_FONTS",
    "DefaultStyleOverrides",
    "EditorBehavior",
    "EditorConfigInput",
    "FloatingToolbarBuiltin",
    "FloatingToolbarButtonSpec",
    "FloatingToolbarConfig",
    "FloatingToolbarItem",
    "FloatingToolbarOptions",
    "FontsConfig",
    "ResolvedBehavior",
    "ResolvedConfig",
    "ResolvedFloatingToolbar",
    "ResolvedFontsConfig",
    "ResolvedSettings",
    "SettingsSurfaceConfig",
    "ToolbarContext",
    "resolve_behavior",
    "resolve_cjk",
    "resolve_config",
    "resolve_context_toolbars",
    "resolve_floating_toolbar",
    "resolve_fonts",
    "resolve_settings",
]

#: The type behind the ``overrideDefaultStyles`` option. Overrides the
#: LIBRARY's built-in default run/paragraph styles for NEW/blank documents and
#: the fallback stylesheet - NOT a loaded .docx's own w:docDefaults / Normal.
DefaultStyleOverrides = EditorTypography

#: Chrome preset (critique Move 1). ``"ribbon"`` is the classic OOXML-style tabbed
#: ribbon; ``"minimal"`` demotes it to a quiet ~44px command bar with everything
#: else reaching the user through the contextual bar, the Inspector and the
#: command palette.
ChromePreset = Literal["ribbon", "minimal"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingsSurfaceConfig:
    """In-editor Settings surface (File ▸ Settings + the "Settings" command).

    optional; omit to keep it on. A hidden pane also means the embedder's own
    ``theme``/``chrome`` config wins and the user's persisted choice is ignored.
    """

    #: Show the Settings surface at all (File ▸ Settings + the palette command). Default true.
    enabled: bool | None = None
    #: Show Appearance ▸ Theme (Light / Dark / Match system). Default true.
    theme: bool | None = None
    #: Show Appearance ▸ Chrome (Ribbon / Minimal). Default true.
    chrome: bool | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedSettings:
    """Fully-populated settings-surface config the editor app reads.

    """

    enabled: bool
    theme: bool
    chrome: bool


def resolve_settings(input: SettingsSurfaceConfig | None = None) -> ResolvedSettings:
    """Normalize the public partial ``settings`` option.

    """
    if input is None:
        return ResolvedSettings(enabled=True, theme=True, chrome=True)
    return ResolvedSettings(
        enabled=input.enabled if input.enabled is not None else True,
        theme=input.theme if input.theme is not None else True,
        chrome=input.chrome if input.chrome is not None else True,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class CjkConfig:
    """East-Asian / CJK + Arabic + Hebrew tuning.

    CJK characters and the kinsoku rules work out of the box; these settings
    only tune the edge cases and the fonts used for non-Latin scripts.
    Hangul uses its bundled KR fallback when an explicit value is not set.
    """

    #: BCP-47 locale passed to the text analyzer (for example "ja", "ko",
    #: "zh"). It tunes locale-specific breaking such as Korean word-keep.
    #: Absent means language-neutral. The analyzer locale is process-global,
    #: so the last editor to mount wins when several use different locales.
    locale: str | None = None
    #: Family name of the font to use for CJK runs. Defaults to the bundled CJK
    #: fallback (``Noto Sans SC``); set a registered custom family to override, or
    #: ``""`` to opt out and keep the system on-screen fallback.
    fallback_font: str | None = None
    #: Family name of the font to use for Arabic runs. Defaults to the bundled
    #: Arabic fallback (``Noto Sans Arabic``); ``""`` opts out.
    arabic_fallback_font: str | None = None
    #: Family name of the font to use for Hangul runs. Defaults to the bundled
    #: Hangul fallback (``Noto Sans KR``); ``""`` opts out.
    hangul_fallback_font: str | None = None
    #: Family name of the font to use for Hebrew runs. Defaults to the bundled
    #: Hebrew fallback (``Noto Sans Hebrew``); ``""`` opts out.
    hebrew_fallback_font: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class EditorBehavior:
    """Editor behavior tuning - every field optional."""

    #: Multiplicative zoom step for +/- and Ctrl+wheel. Default 1.1.
    zoom_step: float | None = None
    #: Absolute minimum zoom. Default 0.25.
    zoom_min: float | None = None
    #: Absolute maximum zoom. Default 5.
    zoom_max: float | None = None
    #: Indent / outdent step in px per toolbar press. Default 36.
    indent_step_px: float | None = None
    #: Default drawing-grid spacing in px (view.gridSpacingPx still overrides). Default 24.
    grid_spacing_px: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedBehavior:
    """Fully-populated behavior.

    """

    zoom_step: float
    zoom_min: float
    zoom_max: float
    indent_step_px: float
    grid_spacing_px: float


#: The library's built-in behavior.
DEFAULT_BEHAVIOR: ResolvedBehavior = ResolvedBehavior(
    zoom_step=ZOOM_STEP,
    zoom_min=ZOOM_MIN,
    zoom_max=ZOOM_MAX,
    indent_step_px=INDENT_STEP_PX,
    grid_spacing_px=24.0,
)


def resolve_behavior(b: EditorBehavior | None = None) -> ResolvedBehavior:
    """Merge a partial behavior over the built-in default.

    """
    if b is None:
        return DEFAULT_BEHAVIOR
    d = DEFAULT_BEHAVIOR
    return ResolvedBehavior(
        zoom_step=b.zoom_step if b.zoom_step is not None else d.zoom_step,
        zoom_min=b.zoom_min if b.zoom_min is not None else d.zoom_min,
        zoom_max=b.zoom_max if b.zoom_max is not None else d.zoom_max,
        indent_step_px=b.indent_step_px if b.indent_step_px is not None else d.indent_step_px,
        grid_spacing_px=b.grid_spacing_px if b.grid_spacing_px is not None else d.grid_spacing_px,
    )


# ---- floating format toolbar (OOXML's selection mini-toolbar) ----------------

#: A built-in floating-toolbar control. ``"|"`` renders a separator.
FloatingToolbarBuiltin = Literal[
    "font",
    "font_size",
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "color",
    "highlight",
    "clearFormat",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatingToolbarButtonSpec:
    """A custom floating-toolbar button.
    ``onClick`` receives the same ``RibbonActionContext`` a custom ribbon
    button gets (editor handle + macro helpers), so the two customization
    the shell stage, hence the ellipsis callable."""

    #: Stable id (namespace it to avoid clashes, e.g. "myco.upper").
    id: str
    #: Button face: an SVG string, emoji, or text.
    icon: str | None = None
    #: Text label (used when ``icon`` is omitted).
    label: str | None = None
    #: Hover tooltip.
    tooltip: str | None = None
    #: Invoked on click with the editor handle + macro helpers.
    on_click: Callable[..., None]
    #: Optional pressed-state predicate, re-evaluated on every selection change.
    active: Callable[[CurrentFormat], bool] | None = None


#: One entry in the floating toolbar: a built-in control id, a ``"|"`` separator,
#: or a custom button.
FloatingToolbarItem = FloatingToolbarBuiltin | Literal["|"] | FloatingToolbarButtonSpec


@dataclass(frozen=True, slots=True, kw_only=True)
class FloatingToolbarOptions:
    """The object form of the ``floatingToolbar`` option (the boolean is
    shorthand for ``{ enabled }``).

    """

    #: Show the toolbar at all. Default true.
    enabled: bool | None = None
    #: Also show it at a collapsed caret (no selection), not only over a range -
    #: OOXML only shows it on selection, so this is off by default.
    on_caret: bool | None = None
    #: Which controls to show, in order (built-in ids, ``"|"`` separators, and
    #: custom buttons). Omit for the full built-in set. An empty tuple falls back
    #: to the default set.
    buttons: tuple[FloatingToolbarItem, ...] | None = None


#: The public ``floatingToolbar`` option: ``False``/``True`` toggles the default
#: set, an object customizes it.
FloatingToolbarConfig = bool | FloatingToolbarOptions


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedFloatingToolbar:
    """Fully-populated floating-toolbar config the editor app reads.

    """

    enabled: bool
    on_caret: bool
    buttons: tuple[FloatingToolbarItem, ...]


#: The built-in control order (OOXML-like: font · size · B/I/U/S · colour ·
#: highlight · clear).
DEFAULT_FLOATING_TOOLBAR_BUTTONS: tuple[FloatingToolbarItem, ...] = (
    "font",
    "|",
    "font_size",
    "|",
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "|",
    "color",
    "highlight",
    "|",
    "clearFormat",
)


def resolve_floating_toolbar(
    input: bool | FloatingToolbarOptions | None = None,
) -> ResolvedFloatingToolbar:
    """Normalize the public partial ``floatingToolbar`` option.

    map to enabled/disabled with the default button set; an empty ``buttons``
    tuple falls back to the default set (a fully-empty bar is never useful).
    """
    if input is None or isinstance(input, bool):
        return ResolvedFloatingToolbar(
            enabled=True if input is None else input,
            on_caret=False,
            buttons=DEFAULT_FLOATING_TOOLBAR_BUTTONS,
        )
    return ResolvedFloatingToolbar(
        enabled=input.enabled if input.enabled is not None else True,
        on_caret=input.on_caret if input.on_caret is not None else False,
        buttons=input.buttons if input.buttons else DEFAULT_FLOATING_TOOLBAR_BUTTONS,
    )


# ---- contextual floating toolbars (public embedder API) ---------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolbarContext:
    """What an embedder-registered context toolbar sees to decide whether to show.

    signals the built-in bars use.
    """

    #: Character/paragraph format + context flags at the caret (imageSelected,
    #: inTable, inContentControl, …).
    format: CurrentFormat
    #: The live selection, or null when the editor isn't focused.
    selection: DocSelection | None
    #: True when a non-empty range is selected (vs a bare caret).
    has_range: bool
    #: The hyperlink URL at the caret, or null.
    link_url: str | None
    #: Viewport anchor rect of the selection start line / caret (the default anchor).
    selection_rect: Callable[[], AnchorRect | None]
    #: Viewport anchor rect of the selected image, or null.
    object_rect: Callable[[], AnchorRect | None]


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextToolbarSpec:
    """A custom contextual floating toolbar an embedder registers.

    the selection) whenever ``when(ctx)`` is true and no higher-priority
    toolbar is active.
    """

    #: Stable id (namespace it, e.g. "myco.table").
    id: str
    #: Show predicate over the current context.
    when: Callable[[ToolbarContext], bool]
    #: Buttons - the same custom-button shape as ``floatingToolbar`` / the ribbon.
    buttons: tuple[FloatingToolbarButtonSpec, ...]
    #: Higher wins when several contexts are active. Built-ins use image=30,
    #: hyperlink=25, text=20; default 15 keeps custom bars below them.
    priority: int | None = None
    #: Anchor rect resolver; defaults to the selection anchor (``ctx.selection_rect()``).
    anchor: Callable[[ToolbarContext], AnchorRect | None] | None = None


def resolve_context_toolbars(
    input: Sequence[ContextToolbarSpec] | None = None,
) -> tuple[ContextToolbarSpec, ...]:
    """Normalize the ``contextToolbars`` option.

    copy - nothing to default at the array level; per-spec ``priority``/
    ``anchor`` defaults are applied at wiring time (the manager side is
    :mod:`solidwriting.ui.context_toolbar`).
    """
    return tuple(input) if input else ()


# ---- custom fonts ----------------------------------------------------------

#: The library's built-in (empty) fonts config.
DEFAULT_FONTS: ResolvedFontsConfig = ResolvedFontsConfig(disable_builtin=(), fonts=())


def resolve_fonts(f: FontsConfig | None = None) -> ResolvedFontsConfig:
    """Normalize the public partial ``fonts`` option.
    ``faces``/``sizing`` (and never returns the shared DEFAULT_FONTS object)
    so later mutation of the caller's ``fonts`` option can't desync the
    already-loaded editor fonts from the export-side config - Python's frozen
    dataclasses can't be mutated, but the fresh instances keep the identity"""
    if f is None:
        return ResolvedFontsConfig(disable_builtin=(), fonts=())
    return ResolvedFontsConfig(
        disable_builtin=tuple(f.disable_builtin) if f.disable_builtin else (),
        fonts=(
            tuple(replace(d, faces=replace(d.faces), sizing=replace(d.sizing)) for d in f.fonts)
            if f.fonts
            else ()
        ),
    )


# ---- the resolved, instance-scoped config ----------------------------------


@dataclass(frozen=True, slots=True, kw_only=True)
class ResolvedConfig:
    """The resolved, instance-scoped configuration the editor app threads downward.

    """

    theme: ResolvedTheme
    behavior: ResolvedBehavior
    #: Typography overrides (for new/blank docs + the fallback stylesheet).
    typography: DefaultStyleOverrides
    #: The default stylesheet generated from ``typography`` - used for new/blank
    #: documents and as the fallback when a document carries none.
    stylesheet: Stylesheet
    #: Custom fonts + toolbar disables (per-instance toolbar; global font registry).
    fonts: ResolvedFontsConfig
    #: CJK locale + fallback-font tuning (applied to the global analyzer at mount).
    cjk: CjkConfig
    #: Develop mode: when true, reveal the "Developer" ribbon tab whose Document-tree
    #: inspector lets a developer browse the parsed model. Off by default.
    develop: bool
    #: Show the "Organize Pages" ribbon button (Layout tab) that opens the visual
    #: page-reorder overlay. Default true; set false to hide it for an embed.
    organize_pages: bool
    #: Chrome preset: the classic tabbed ``"ribbon"`` or the quiet ``"minimal"``
    #: command bar (critique Move 1). Default ``"ribbon"``.
    chrome: ChromePreset
    #: In-editor Settings surface (File ▸ Settings + palette command).
    settings: ResolvedSettings
    #: Floating mini-toolbar (quick formatting above a text selection): whether it's
    #: shown, whether it appears at a bare caret, and which controls it carries.
    floating_toolbar: ResolvedFloatingToolbar
    #: Embedder-registered contextual floating toolbars (in addition to the built-in
    #: image / hyperlink / text bars).
    context_toolbars: tuple[ContextToolbarSpec, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class EditorConfigInput:
    """The public partial options bag.

    """

    theme: EditorTheme | None = None
    override_default_styles: DefaultStyleOverrides | None = None
    behavior: EditorBehavior | None = None
    fonts: FontsConfig | None = None
    #: CJK locale + fallback font.
    cjk: CjkConfig | None = None
    #: Reveal the "Developer" ribbon tab + Document-tree inspector. Default False.
    develop: bool | None = None
    #: Show the "Organize Pages" reorder overlay button. Default True.
    organize_pages: bool | None = None
    #: Chrome preset - ``"ribbon"`` (classic tabbed ribbon, default) or ``"minimal"``.
    chrome: ChromePreset | None = None
    #: In-editor Settings surface. Hide the whole surface or an individual pane.
    settings: SettingsSurfaceConfig | None = None
    #: Floating mini-toolbar above a text selection: ``True``/``False`` to toggle, or
    #: an object to customize which controls appear, their order, and caret behavior.
    floating_toolbar: FloatingToolbarConfig | None = None
    #: Register custom contextual floating toolbars (shown for your own contexts,
    #: alongside the built-in image / hyperlink / text bars).
    context_toolbars: Sequence[ContextToolbarSpec] | None = None


def resolve_config(input: EditorConfigInput | None = None) -> ResolvedConfig:
    """Resolve the public partial options into the fully-populated internal config.

    default ``{}`` (a frozen dataclass can't be a mutable default arg, so the
    empty bag is built here - B008-safe).
    """
    inp = input if input is not None else EditorConfigInput()
    typography = (
        inp.override_default_styles
        if inp.override_default_styles is not None
        else EditorTypography()
    )
    return ResolvedConfig(
        theme=resolve_theme(inp.theme),
        behavior=resolve_behavior(inp.behavior),
        typography=typography,
        stylesheet=make_default_stylesheet(typography),
        fonts=resolve_fonts(inp.fonts),
        cjk=resolve_cjk(inp.cjk),
        develop=False if inp.develop is None else inp.develop,
        organize_pages=True if inp.organize_pages is None else inp.organize_pages,
        chrome="ribbon" if inp.chrome is None else inp.chrome,
        settings=resolve_settings(inp.settings),
        floating_toolbar=resolve_floating_toolbar(inp.floating_toolbar),
        context_toolbars=resolve_context_toolbars(inp.context_toolbars),
    )


def resolve_cjk(c: CjkConfig | None = None) -> CjkConfig:
    """Resolve the public partial ``cjk`` option.

    Arabic, Hangul and Hebrew fallback fonts to their bundled faces so non-Latin
    text renders out of the box. An explicit ``""`` is preserved (the
    opt-out: keeps the screen host's system fallback visible).
    """
    base = c if c is not None else CjkConfig()
    arabic = base.arabic_fallback_font
    hangul = base.hangul_fallback_font
    hebrew = base.hebrew_fallback_font
    return CjkConfig(
        locale=base.locale,
        fallback_font=base.fallback_font if base.fallback_font is not None else CJK_FONT_FAMILY,
        arabic_fallback_font=arabic if arabic is not None else ARABIC_FONT_FAMILY,
        hangul_fallback_font=hangul if hangul is not None else HANGUL_FONT_FAMILY,
        hebrew_fallback_font=hebrew if hebrew is not None else HEBREW_FONT_FAMILY,
    )
