# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Multi-orientation 9-profile responsive layout sizing and touch ergonomics.

Viewport dimensions/orientation choose the layout profile (columns, ruler
density, compact ribbon and pane placement).  Platform identity, primary input
and touch behaviour come from an explicit :class:`~solidwriting.ui.platform_profile.PlatformProfile`
so shrinking a desktop window never turns it into a mobile shell, while a wide
Android tablet or landscape phone stays mobile/touch.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final, Literal

from solidwriting.ui.platform_profile import (
    DESKTOP_PROFILE,
    InputMode,
    PlatformProfile,
    PointerKind,
    detect_platform_profile,
    resolve_platform_profile,
)

__all__ = [
    "CANONICAL_9_PROFILES",
    "MOBILE_DENSITY_KEY",
    "InputMode",
    "MobileDensity",
    "Orientation",
    "ResponsiveProfile9",
    "ResponsiveState",
    "RibbonMode",
    "SidePaneMode",
    "ViewportClass",
    "clamp_dialog_size",
    "classify_viewport",
    "normalize_mobile_density",
]

MobileDensity = Literal["auto", "compact", "normal"]
MOBILE_DENSITY_KEY: Final[str] = "sw-mobile-density"


def normalize_mobile_density(raw: str | None) -> MobileDensity:
    """Resolve a mobile density preference to ``auto``, ``compact``, or ``normal``."""
    val = (raw or "").strip().lower()
    if val == "compact":
        return "compact"
    if val == "normal":
        return "normal"
    return "auto"

ViewportClass = Literal[
    "phone_portrait_narrow",
    "phone_portrait_wide",
    "phone_landscape",
    "tablet_portrait",
    "tablet_landscape",
    "desktop_narrow",
    "desktop_standard",
    "desktop_ultrawide",
]

ResponsiveProfile9 = Literal[
    "phone_portrait_narrow",
    "phone_portrait_wide",
    "phone_landscape_narrow",
    "phone_landscape_wide",
    "tablet_portrait",
    "tablet_landscape",
    "desktop_narrow",
    "desktop_standard",
    "desktop_ultrawide",
]

Orientation = Literal["portrait", "landscape"]
RibbonMode = Literal["full", "compact", "bottom_sheet", "ultra_slim"]
SidePaneMode = Literal["docked", "drawer", "bottom_sheet"]

CANONICAL_9_PROFILES: Final[tuple[tuple[ResponsiveProfile9, int, int], ...]] = (
    ("phone_portrait_narrow", 360, 740),
    ("phone_portrait_wide", 480, 854),
    ("phone_landscape_narrow", 640, 360),
    ("phone_landscape_wide", 844, 390),
    ("tablet_portrait", 768, 1024),
    ("tablet_landscape", 1024, 768),
    ("desktop_narrow", 1120, 720),
    ("desktop_standard", 1440, 900),
    ("desktop_ultrawide", 2560, 1080),
)


@dataclass(frozen=True, slots=True)
class ResponsiveState:
    """Computed layout profile plus platform/touch environment for the shell."""

    viewport_class: ViewportClass
    width: int
    height: int
    orientation: Orientation
    touch_mode: bool
    min_hit_px: int
    overlay_panes: bool
    compact_ribbon: bool
    header_height_px: int
    max_open_side_panes: int
    profile_9: ResponsiveProfile9 = "desktop_standard"
    input_mode: InputMode = "mouse"
    ribbon_mode: RibbonMode = "full"
    side_pane_mode: SidePaneMode = "docked"
    show_hruler: bool = True
    show_vruler: bool = True
    backstage_columns: int = 3
    status_bar_compact: bool = False
    platform_profile: PlatformProfile = DESKTOP_PROFILE
    mobile_density: MobileDensity = "auto"
    effective_mobile_density: Literal["compact", "normal"] = "normal"

    @property
    def is_phone(self) -> bool:
        return self.platform_profile.is_mobile and self.viewport_class.startswith("phone_")

    @property
    def is_tablet(self) -> bool:
        return self.platform_profile.is_mobile and self.viewport_class.startswith("tablet_")

    @property
    def is_desktop(self) -> bool:
        return self.platform_profile.is_desktop

    @property
    def is_mobile(self) -> bool:
        return self.platform_profile.is_mobile

    @property
    def is_mobile_platform(self) -> bool:
        return self.platform_profile.is_mobile

    @property
    def is_mobile_shell(self) -> bool:
        return self.platform_profile.is_mobile

    @property
    def is_desktop_platform(self) -> bool:
        return self.platform_profile.is_desktop

    @property
    def is_desktop_shell(self) -> bool:
        return self.platform_profile.is_desktop

    @property
    def is_touch_environment(self) -> bool:
        return self.touch_mode

    @property
    def platform(self) -> str:
        return self.platform_profile.platform

    @property
    def shell(self) -> str:
        return self.platform_profile.shell


@dataclass(frozen=True, slots=True)
class _LayoutSpec:
    viewport_class: ViewportClass
    profile_9: ResponsiveProfile9
    mobile_hit_px: int
    overlay_panes: bool
    compact_ribbon: bool
    header_height_px: int
    max_open_side_panes: int
    ribbon_mode: RibbonMode
    side_pane_mode: SidePaneMode
    show_hruler: bool
    show_vruler: bool
    backstage_columns: int
    status_bar_compact: bool


_PHONE_PORTRAIT_NARROW = _LayoutSpec(
    viewport_class="phone_portrait_narrow",
    profile_9="phone_portrait_narrow",
    mobile_hit_px=48,
    overlay_panes=True,
    compact_ribbon=True,
    header_height_px=40,
    max_open_side_panes=1,
    ribbon_mode="bottom_sheet",
    side_pane_mode="bottom_sheet",
    show_hruler=False,
    show_vruler=False,
    backstage_columns=1,
    status_bar_compact=True,
)
_PHONE_PORTRAIT_WIDE = replace(
    _PHONE_PORTRAIT_NARROW,
    viewport_class="phone_portrait_wide",
    profile_9="phone_portrait_wide",
    mobile_hit_px=46,
)
_PHONE_LANDSCAPE_NARROW = _LayoutSpec(
    viewport_class="phone_landscape",
    profile_9="phone_landscape_narrow",
    mobile_hit_px=44,
    overlay_panes=True,
    compact_ribbon=True,
    header_height_px=34,
    max_open_side_panes=1,
    ribbon_mode="ultra_slim",
    side_pane_mode="drawer",
    show_hruler=False,
    show_vruler=False,
    backstage_columns=2,
    status_bar_compact=True,
)
_PHONE_LANDSCAPE_WIDE = replace(
    _PHONE_LANDSCAPE_NARROW,
    profile_9="phone_landscape_wide",
)
_TABLET_PORTRAIT = _LayoutSpec(
    viewport_class="tablet_portrait",
    profile_9="tablet_portrait",
    mobile_hit_px=44,
    overlay_panes=True,
    compact_ribbon=True,
    header_height_px=38,
    max_open_side_panes=1,
    ribbon_mode="compact",
    side_pane_mode="drawer",
    show_hruler=True,
    show_vruler=False,
    backstage_columns=2,
    status_bar_compact=False,
)
_TABLET_LANDSCAPE = _LayoutSpec(
    viewport_class="tablet_landscape",
    profile_9="tablet_landscape",
    mobile_hit_px=44,
    overlay_panes=True,
    compact_ribbon=False,
    header_height_px=36,
    max_open_side_panes=1,
    ribbon_mode="compact",
    side_pane_mode="drawer",
    show_hruler=True,
    show_vruler=True,
    backstage_columns=3,
    status_bar_compact=False,
)
_DESKTOP_NARROW = _LayoutSpec(
    viewport_class="desktop_narrow",
    profile_9="desktop_narrow",
    mobile_hit_px=44,
    overlay_panes=False,
    compact_ribbon=False,
    header_height_px=34,
    max_open_side_panes=1,
    ribbon_mode="compact",
    side_pane_mode="docked",
    show_hruler=True,
    show_vruler=True,
    backstage_columns=3,
    status_bar_compact=False,
)
_DESKTOP_ULTRAWIDE = _LayoutSpec(
    viewport_class="desktop_ultrawide",
    profile_9="desktop_ultrawide",
    mobile_hit_px=44,
    overlay_panes=False,
    compact_ribbon=False,
    header_height_px=32,
    max_open_side_panes=2,
    ribbon_mode="full",
    side_pane_mode="docked",
    show_hruler=True,
    show_vruler=True,
    backstage_columns=3,
    status_bar_compact=False,
)
_DESKTOP_STANDARD = replace(
    _DESKTOP_ULTRAWIDE,
    viewport_class="desktop_standard",
    profile_9="desktop_standard",
)


def _dimension_layout(w: int, h: int, orientation: Orientation) -> _LayoutSpec:
    """Choose the viewport-sized layout bucket without deciding platform identity."""
    if orientation == "landscape" and h <= 500 and w < 960:
        return _PHONE_LANDSCAPE_NARROW if w < 760 else _PHONE_LANDSCAPE_WIDE
    if w < 420 and orientation == "portrait":
        return _PHONE_PORTRAIT_NARROW
    if w < 600:
        return _PHONE_PORTRAIT_WIDE
    if w < 900 and orientation == "portrait":
        return _TABLET_PORTRAIT
    if w <= 1024 and orientation == "landscape":
        return _TABLET_LANDSCAPE
    if w < 1280:
        return _DESKTOP_NARROW
    if w >= 1680:
        return _DESKTOP_ULTRAWIDE
    return _DESKTOP_STANDARD


def classify_viewport(
    width: float,
    height: float,
    *,
    touch_sim: bool = False,
    platform_profile: PlatformProfile | str | None = None,
    environment: PlatformProfile | str | None = None,
    platform: PlatformProfile | str | None = None,
    pointer: PointerKind | None = None,
    has_hover: bool | None = None,
    mobile_density: str | None = None,
) -> ResponsiveState:
    """Classify a viewport into a 9-profile layout plus platform/touch environment.

    Layout sizing uses ``width``/``height``/orientation.  Platform identity and
    touch ergonomics come from ``platform_profile``/``environment`` (or
    :func:`detect_platform_profile` when omitted).  ``touch_sim`` only adds
    touch-sized ergonomics/hybrid input on desktop; it never selects mobile
    platform identity or mobile ribbon/window chrome.
    """
    w = max(1, round(width))
    h = max(1, round(height))
    orientation: Orientation = "portrait" if h >= w else "landscape"

    raw_profile = (
        platform_profile
        if platform_profile is not None
        else (platform if platform is not None else environment)
    )
    if raw_profile is not None:
        profile = resolve_platform_profile(raw_profile)
        if pointer is not None or has_hover is not None:
            profile = replace(
                profile,
                pointer=pointer if pointer is not None else profile.pointer,
                has_hover=profile.has_hover if has_hover is None else bool(has_hover),
            )
    else:
        profile = detect_platform_profile(pointer=pointer, has_hover=has_hover)

    mobile = profile.is_mobile
    spec = _dimension_layout(w, h, orientation)
    if mobile and spec.viewport_class.startswith("desktop_"):
        # Wide tablets and landscape/desktop-sized mobile windows stay mobile
        # tablets; width/orientation must not promote them to desktop identity.
        spec = _TABLET_PORTRAIT if orientation == "portrait" else _TABLET_LANDSCAPE

    ribbon_mode: RibbonMode = spec.ribbon_mode
    side_pane_mode: SidePaneMode = spec.side_pane_mode
    overlay_panes = spec.overlay_panes
    max_open_side_panes = spec.max_open_side_panes
    status_bar_compact = spec.status_bar_compact if mobile else False
    compact_ribbon = spec.compact_ribbon

    if mobile:
        overlay_panes = True
        max_open_side_panes = 1
        if spec.viewport_class.startswith("desktop_"):
            ribbon_mode = "compact"
            side_pane_mode = "drawer"
    else:
        # Desktop keeps desktop ribbon chrome at every size: responsive sizing
        # may compact/collapse it, but never swaps in mobile bottom-sheet or
        # ultra-slim ribbon modes.
        if ribbon_mode in ("bottom_sheet", "ultra_slim"):
            ribbon_mode = "compact"
        status_bar_compact = False

    touch = bool(mobile or touch_sim)
    if mobile:
        input_mode: InputMode = "touch"
    elif touch_sim:
        input_mode = "hybrid"
    elif profile.input_mode == "hybrid":
        input_mode = "hybrid"
        touch = True
    else:
        input_mode = "mouse"

    if mobile:
        min_hit_px = max(spec.mobile_hit_px, 44)
    elif touch:
        min_hit_px = 44
    else:
        min_hit_px = 34 if w < 900 else (30 if w < 1280 else 28)

    density = normalize_mobile_density(mobile_density)
    effective_density: Literal["compact", "normal"] = (
        "compact"
        if (
            mobile
            and (
                density == "compact"
                or (density == "auto" and spec.viewport_class.startswith("phone_"))
            )
        )
        else "normal"
    )
    header_height_px = (
        max(36, spec.header_height_px - 6)
        if mobile and effective_density == "compact"
        else spec.header_height_px
    )

    return ResponsiveState(
        viewport_class=spec.viewport_class,
        width=w,
        height=h,
        orientation=orientation,
        touch_mode=touch,
        min_hit_px=min_hit_px,
        overlay_panes=overlay_panes,
        compact_ribbon=compact_ribbon,
        header_height_px=header_height_px,
        max_open_side_panes=max_open_side_panes,
        profile_9=spec.profile_9,
        input_mode=input_mode,
        ribbon_mode=ribbon_mode,
        side_pane_mode=side_pane_mode,
        show_hruler=spec.show_hruler,
        show_vruler=spec.show_vruler,
        backstage_columns=spec.backstage_columns,
        status_bar_compact=status_bar_compact,
        platform_profile=profile,
        mobile_density=density,
        effective_mobile_density=effective_density,
    )


def clamp_dialog_size(
    ideal_w: int,
    ideal_h: int,
    viewport_w: int,
    viewport_h: int,
    *,
    margin: int = 16,
) -> tuple[int, int]:
    """Clamp a dialog's size cleanly inside any phone/tablet/desktop viewport."""
    max_w = max(240, viewport_w - margin)
    max_h = max(200, viewport_h - margin)
    return (min(ideal_w, max_w), min(ideal_h, max_h))
