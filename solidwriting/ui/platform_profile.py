# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Platform, shell and primary-input environment detection for the UI.

This module determines the device/shell profile independently from responsive
layout sizing. Responsive layout consumes a PlatformProfile for platform
identity, touch ergonomics and mobile-native chrome. Window width/height and
orientation never decide platform identity or touch: a narrow desktop window
stays desktop, while a wide Android tablet or landscape phone stays mobile.

All runtime inputs can be injected for deterministic tests through
detect_platform_profile (environment mapping, sys.platform, OS name, Qt
platform name, User-Agent, pointer kind and hover capability).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Final, Literal

__all__ = [
    "ANDROID_PROFILE",
    "DESKTOP_PROFILE",
    "HYBRID_LAPTOP_PROFILE",
    "IOS_PROFILE",
    "MOBILE_WEB_PROFILE",
    "TOUCH_TABLET_PROFILE",
    "InputMode",
    "PlatformFamily",
    "PlatformProfile",
    "PointerKind",
    "ShellKind",
    "detect_platform_profile",
    "platform_profile_for",
    "resolve_platform_profile",
]

PlatformFamily = Literal["desktop", "android", "ios", "web", "mobile_web"]
ShellKind = Literal["desktop", "web", "android", "ios", "mobile_web", "touch_tablet"]
PointerKind = Literal["fine", "coarse", "unknown"]
InputMode = Literal["mouse", "touch", "hybrid"]

PLATFORM_PROFILE_ENV: Final = "SOLIDWRITING_PLATFORM_PROFILE"
USER_AGENT_ENV: Final = "SOLIDWRITING_USER_AGENT"

_NATIVE_MOBILE_PLATFORMS: Final[frozenset[str]] = frozenset(
    {"android", "ios", "mobile_web"}
)
_MOBILE_UA_TOKENS: Final[tuple[str, ...]] = (
    "android",
    "iphone",
    "ipad",
    "ipod",
    "mobile",
    "tablet",
    "windows phone",
    "iemobile",
    "silk/",
)


@dataclass(frozen=True, slots=True)
class PlatformProfile:
    """Detected platform shell and primary input capabilities.

    ``platform`` records the platform/runtime family.  ``is_mobile`` is the
    effective shell identity: native mobile runtimes, mobile web User-Agents
    and touch-first tablets (coarse pointer / no hover) all select the mobile
    touch shell.  A hybrid touchscreen laptop with a fine primary pointer and
    hover stays desktop primary.
    """

    platform: PlatformFamily = "desktop"
    pointer: PointerKind = "fine"
    has_hover: bool = True
    touch_primary: bool = False
    input_mode: InputMode = "mouse"
    source: str = "default"
    touch_available: bool = False

    def __post_init__(self) -> None:
        native_mobile = self.platform in _NATIVE_MOBILE_PLATFORMS
        touch_first = (
            native_mobile
            or self.touch_primary
            or self.pointer == "coarse"
            or not self.has_hover
            or self.input_mode == "touch"
        )
        if touch_first:
            if not self.touch_primary:
                object.__setattr__(self, "touch_primary", True)
            if self.input_mode == "mouse":
                object.__setattr__(self, "input_mode", "touch")
            if self.pointer == "unknown":
                object.__setattr__(self, "pointer", "coarse")

    @property
    def is_mobile(self) -> bool:
        """Whether this environment uses the mobile/touch shell."""
        return bool(
            self.platform in _NATIVE_MOBILE_PLATFORMS
            or self.touch_primary
            or self.pointer == "coarse"
            or not self.has_hover
            or self.input_mode == "touch"
        )

    @property
    def is_desktop(self) -> bool:
        """Whether this environment uses the desktop primary shell."""
        return not self.is_mobile

    @property
    def is_mobile_platform(self) -> bool:
        """Alias used by UI code when selecting mobile-native chrome."""
        return self.is_mobile

    @property
    def is_mobile_shell(self) -> bool:
        return self.is_mobile

    @property
    def is_desktop_shell(self) -> bool:
        return self.is_desktop

    @property
    def is_native_mobile(self) -> bool:
        return self.platform in ("android", "ios")

    @property
    def is_android(self) -> bool:
        return self.platform == "android"

    @property
    def is_ios(self) -> bool:
        return self.platform == "ios"

    @property
    def is_web(self) -> bool:
        return self.platform in ("web", "mobile_web")

    @property
    def is_touch(self) -> bool:
        return bool(
            self.touch_primary
            or self.pointer == "coarse"
            or not self.has_hover
            or self.platform in _NATIVE_MOBILE_PLATFORMS
        )

    @property
    def supports_hover(self) -> bool:
        return self.has_hover

    @property
    def shell(self) -> ShellKind:
        if self.platform in ("android", "ios", "mobile_web"):
            return self.platform
        if self.platform == "web":
            return "mobile_web" if self.is_mobile else "web"
        if self.is_mobile:
            return "touch_tablet"
        return "desktop"

    @property
    def is_desktop_primary(self) -> bool:
        """True for desktop-primary environments (including hybrid laptops)."""
        return (
            self.is_desktop
            and self.pointer != "coarse"
            and self.has_hover
            and self.input_mode != "touch"
        )

    @property
    def detection_source(self) -> str:
        return self.source

    @property
    def primary_input(self) -> InputMode:
        return self.input_mode


DESKTOP_PROFILE: Final = PlatformProfile(
    platform="desktop",
    pointer="fine",
    has_hover=True,
    touch_primary=False,
    input_mode="mouse",
    source="desktop",
)
HYBRID_LAPTOP_PROFILE: Final = PlatformProfile(
    platform="desktop",
    pointer="fine",
    has_hover=True,
    touch_primary=False,
    input_mode="mouse",
    source="hybrid_laptop",
    touch_available=True,
)
ANDROID_PROFILE: Final = PlatformProfile(
    platform="android",
    pointer="coarse",
    has_hover=False,
    touch_primary=True,
    input_mode="touch",
    source="android",
    touch_available=True,
)
IOS_PROFILE: Final = PlatformProfile(
    platform="ios",
    pointer="coarse",
    has_hover=False,
    touch_primary=True,
    input_mode="touch",
    source="ios",
    touch_available=True,
)
MOBILE_WEB_PROFILE: Final = PlatformProfile(
    platform="mobile_web",
    pointer="coarse",
    has_hover=False,
    touch_primary=True,
    input_mode="touch",
    source="mobile_web",
    touch_available=True,
)
TOUCH_TABLET_PROFILE: Final = PlatformProfile(
    platform="desktop",
    pointer="coarse",
    has_hover=False,
    touch_primary=True,
    input_mode="touch",
    source="touch_tablet",
    touch_available=True,
)

_PROFILES_BY_NAME: Final[dict[str, PlatformProfile]] = {
    "desktop": DESKTOP_PROFILE,
    "hybrid": HYBRID_LAPTOP_PROFILE,
    "hybrid_laptop": HYBRID_LAPTOP_PROFILE,
    "laptop": HYBRID_LAPTOP_PROFILE,
    "android": ANDROID_PROFILE,
    "phone": ANDROID_PROFILE,
    "ios": IOS_PROFILE,
    "mobile": ANDROID_PROFILE,
    "mobile_web": MOBILE_WEB_PROFILE,
    "web_mobile": MOBILE_WEB_PROFILE,
    "tablet": TOUCH_TABLET_PROFILE,
    "touch_tablet": TOUCH_TABLET_PROFILE,
    "touch": TOUCH_TABLET_PROFILE,
    "web": PlatformProfile(platform="web", source="web"),
}


def platform_profile_for(name: str) -> PlatformProfile:
    """Return a named profile for explicit configuration and tests."""
    key = str(name or "").strip().lower()
    profile = _PROFILES_BY_NAME.get(key)
    if profile is None:
        raise ValueError(f"Unknown platform profile: {name!r}")
    return profile


def _qt_platform_name() -> str:
    """Best-effort Qt platform plugin name without requiring a running app."""
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is not None:
            name = str(QGuiApplication.platformName() or "").strip()
            if name:
                return name
    except Exception:  # noqa: BLE001 - Qt is optional for pure-Python callers
        pass
    return os.environ.get("QT_QPA_PLATFORM", "").strip()


def _has_capability(device: object, capability_name: str) -> bool:
    try:
        from PySide6.QtGui import QInputDevice

        capability = getattr(QInputDevice.Capability, capability_name)
        checker = getattr(device, "hasCapability", None)
        if callable(checker):
            return bool(checker(capability))
    except Exception:  # noqa: BLE001
        pass
    return False


def _classify_pointing_device(
    primary_type: object,
    primary_pointer: object,
    *,
    hover_capable: bool,
    touch_available: bool,
    device_type: object,
    pointer_type: object,
) -> tuple[PointerKind, bool, bool]:
    """Classify one primary pointing device without relying on Qt instance types.

    Indirect pointers (touchpads) often report ``PointerType.Finger`` while
    still being fine hover pointers, so device type must win over pointer type.
    """
    if primary_type == device_type.TouchScreen:  # type: ignore[attr-defined]
        return ("coarse", False, True)
    if primary_type in (
        device_type.Mouse,  # type: ignore[attr-defined]
        device_type.TouchPad,  # type: ignore[attr-defined]
    ):
        return ("fine", True, touch_available)
    if primary_pointer in (
        pointer_type.Generic,  # type: ignore[attr-defined]
        pointer_type.Cursor,  # type: ignore[attr-defined]
    ):
        return ("fine", True, touch_available)
    if primary_pointer in (
        pointer_type.Finger,  # type: ignore[attr-defined]
        pointer_type.Palm,  # type: ignore[attr-defined]
    ):
        return ("coarse", False, True)
    if primary_pointer in (
        pointer_type.Pen,  # type: ignore[attr-defined]
        pointer_type.Eraser,  # type: ignore[attr-defined]
    ):
        return ("fine", bool(hover_capable), touch_available)
    return ("unknown", True, touch_available)


def _is_touch_screen_device(
    device: object,
    device_type: object,
    pointer_type: object,
) -> bool:
    """Return True when ``device`` represents a direct touch surface."""
    dev_type = getattr(device, "type", lambda: None)()
    if dev_type == device_type.TouchScreen:  # type: ignore[attr-defined]
        return True
    if dev_type in (
        device_type.Mouse,  # type: ignore[attr-defined]
        device_type.TouchPad,  # type: ignore[attr-defined]
    ):
        return False
    ptr_type = getattr(device, "pointerType", lambda: None)()
    return ptr_type in (
        pointer_type.Finger,  # type: ignore[attr-defined]
        pointer_type.Palm,  # type: ignore[attr-defined]
    )


def _detect_input_environment() -> tuple[PointerKind, bool, bool]:
    """Detect the primary pointer/hover environment from Qt input devices.

    A mouse/touchpad is a fine hover pointer even on platforms where Qt omits
    the Hover capability flag; a touchscreen/finger primary pointer is coarse
    with no hover.  When a mouse or touchpad is present alongside a
    touchscreen (hybrid laptop), the environment stays desktop primary with
    ``touch_available=True``.  Without a running Qt application the result
    stays neutral so desktop callers remain desktop.
    """
    try:
        from PySide6.QtGui import QGuiApplication, QPointingDevice

        if QGuiApplication.instance() is None:
            return ("unknown", True, False)
        devices = list(QPointingDevice.devices())
        primary = QPointingDevice.primaryPointingDevice()
    except Exception:  # noqa: BLE001 - PySide6 missing or no GUI app
        return ("unknown", True, False)

    try:
        primary_type = primary.type()
        primary_pointer = primary.pointerType()
        device_type = QPointingDevice.DeviceType
        pointer_type = QPointingDevice.PointerType
        touch_available = any(
            _is_touch_screen_device(device, device_type, pointer_type)
            for device in devices
        )
        has_desktop_pointer = any(
            getattr(device, "type", lambda: None)()
            in (device_type.Mouse, device_type.TouchPad)
            for device in devices
        )
        pointer_kind, has_hover, detected_touch = _classify_pointing_device(
            primary_type,
            primary_pointer,
            hover_capable=_has_capability(primary, "Hover"),
            touch_available=touch_available,
            device_type=device_type,
            pointer_type=pointer_type,
        )
        if pointer_kind == "coarse" and has_desktop_pointer:
            return ("fine", True, True)
        return (pointer_kind, has_hover, detected_touch)
    except Exception:  # noqa: BLE001
        return ("unknown", True, False)


def _looks_mobile_user_agent(user_agent: str) -> bool:
    lower = user_agent.lower()
    if any(token in lower for token in _MOBILE_UA_TOKENS):
        return True
    # iPadOS desktop-class UA: Macintosh + Mobile token or explicit iPad.
    return "macintosh" in lower and "mobile" in lower


def detect_platform_profile(
    *,
    env: Mapping[str, str] | None = None,
    sys_platform: str | None = None,
    platform: str | None = None,
    os_name: str | None = None,
    qt_platform_name: str | None = None,
    user_agent: str | None = None,
    pointer: PointerKind | None = None,
    has_hover: bool | None = None,
    touch_available: bool | None = None,
) -> PlatformProfile:
    """Detect platform shell and primary input environment.

    Every signal is injectable so tests never depend on the host machine:
    ``env`` (Android runtime markers, Qt platform and platform override),
    ``sys_platform``/``platform``, ``os_name``, ``qt_platform_name``,
    ``user_agent``, ``pointer``/``has_hover`` and ``touch_available``.
    """
    mapping = os.environ if env is None else env
    if sys_platform is None:
        plat = sys.platform if platform is None else str(platform)
    else:
        plat = str(sys_platform)
    plat_l = plat.lower()
    qpa = qt_platform_name
    if qpa is None:
        qpa = _qt_platform_name()
    qpa_l = str(qpa or "").strip().lower()

    if pointer is None or has_hover is None or touch_available is None:
        detected_pointer, detected_hover, detected_touch = _detect_input_environment()
    else:
        detected_pointer, detected_hover, detected_touch = "unknown", True, False
    pointer_value: PointerKind = detected_pointer if pointer is None else pointer
    hover_value = detected_hover if has_hover is None else bool(has_hover)
    touch_value = detected_touch if touch_available is None else bool(touch_available)

    override = str(mapping.get(PLATFORM_PROFILE_ENV, "")).strip()
    if override:
        base_override = platform_profile_for(override)
        return replace(
            base_override,
            pointer=pointer_value if pointer is not None else base_override.pointer,
            has_hover=hover_value if has_hover is not None else base_override.has_hover,
            source="env",
        )

    source = "default"
    platform_family: PlatformFamily = "desktop"

    if (
        plat_l == "android"
        or bool(mapping.get("ANDROID_ARGUMENT"))
        or bool(mapping.get("ANDROID_ROOT"))
        or qpa_l.startswith("android")
    ):
        platform_family = "android"
        source = "android_runtime"
        touch_value = True
        if pointer is None:
            pointer_value = "coarse"
        if has_hover is None:
            hover_value = False
    elif (
        plat_l in ("ios", "iphoneos", "ipados")
        or qpa_l.startswith("ios")
    ):
        platform_family = "ios"
        source = "ios_runtime"
        touch_value = True
        if pointer is None:
            pointer_value = "coarse"
        if has_hover is None:
            hover_value = False
    elif (
        plat_l in ("emscripten", "wasi")
        or any(token in qpa_l for token in ("wasm", "emscripten", "webgl", "web"))
    ):
        platform_family = "web"
        source = "web_runtime"
    elif plat_l == "darwin":
        platform_family = "desktop"
        source = "macos"
    elif plat_l.startswith("win"):
        platform_family = "desktop"
        source = "windows"
    elif plat_l.startswith("linux") or plat_l in ("freebsd", "openbsd", "netbsd"):
        platform_family = "desktop"
        source = "linux"
    else:
        lower_plat = plat_l
        if "android" in lower_plat:
            platform_family = "android"
            source = "sys_platform"
            touch_value = True
            if pointer is None:
                pointer_value = "coarse"
            if has_hover is None:
                hover_value = False
        elif "ios" in lower_plat or "iphone" in lower_plat or "ipad" in lower_plat:
            platform_family = "ios"
            source = "sys_platform"
            touch_value = True
            if pointer is None:
                pointer_value = "coarse"
            if has_hover is None:
                hover_value = False

    os_label = os_name
    if os_label is None:
        try:
            import platform as _platform

            os_label = _platform.system()
        except Exception:  # noqa: BLE001
            os_label = ""
    os_l = str(os_label or "").strip().lower()
    if platform_family == "desktop":
        if "android" in os_l:
            platform_family = "android"
            source = "os_name"
            touch_value = True
            if pointer is None:
                pointer_value = "coarse"
            if has_hover is None:
                hover_value = False
        elif any(token in os_l for token in ("ios", "iphone", "ipad")):
            platform_family = "ios"
            source = "os_name"
            touch_value = True
            if pointer is None:
                pointer_value = "coarse"
            if has_hover is None:
                hover_value = False

    ua = user_agent
    if ua is None:
        ua = str(mapping.get(USER_AGENT_ENV, ""))
    if ua and platform_family not in ("android", "ios"):
        ua_l = ua.lower()
        if _looks_mobile_user_agent(ua):
            platform_family = "mobile_web"
            source = "user_agent"
            if pointer is None and "android" in ua_l:
                pointer_value = "coarse"
            if has_hover is None:
                hover_value = False
            touch_value = True
        elif platform_family == "web":
            source = "user_agent"

    if (
        platform_family == "desktop"
        and source == "linux"
        and pointer is None
        and has_hover is None
        and qpa_l in ("", "xcb", "wayland", "wayland-egl", "offscreen", "minimal")
    ):
        # Linux desktop sessions (X11/Wayland/WSL) must stay in the desktop
        # shell even when libinput/Qt reports a laptop touchscreen first or
        # omits the Hover flag on a virtual pointer.
        pointer_value = "fine"
        hover_value = True

    tier_touch = (
        pointer_value == "coarse"
        or not hover_value
        or platform_family in _NATIVE_MOBILE_PLATFORMS
    )
    if platform_family == "web" and tier_touch:
        platform_family = "mobile_web"
        source = "pointer" if source == "web_runtime" else source
    elif (
        platform_family == "desktop"
        and tier_touch
        and source in ("default", "windows", "linux", "macos")
    ):
        # A touch-first tablet shell (coarse pointer/no hover) selects mobile
        # touch chrome even when the underlying OS is a desktop kernel.
        source = "pointer"

    return PlatformProfile(
        platform=platform_family,
        pointer=pointer_value,
        has_hover=hover_value,
        touch_primary=tier_touch,
        input_mode="touch" if tier_touch else "mouse",
        source=source,
        touch_available=(
            touch_value or tier_touch or platform_family in _NATIVE_MOBILE_PLATFORMS
        ),
    )


def resolve_platform_profile(
    value: PlatformProfile | str | None,
) -> PlatformProfile:
    """Normalize an explicit profile/name or detect the current environment."""
    if value is None:
        return detect_platform_profile()
    if isinstance(value, PlatformProfile):
        return value
    return platform_profile_for(value)
