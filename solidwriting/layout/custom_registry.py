# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Runtime overlay for user-defined font metric clones."""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "CUSTOM_FONT_STYLES",
    "CustomFontDef",
    "CustomFontFaces",
    "CustomFontFaceBytes",
    "CustomFontPayload",
    "CustomFontRegistry",
    "FontSizing",
    "FontStyleName",
    "FontsConfig",
    "ResolvedFontsConfig",
    "__reset_custom_fonts",
    "active_font_registry",
    "all_custom_fonts",
    "create_font_registry",
    "custom_font_file_name",
    "custom_font_for",
    "custom_metrics",
    "default_font_registry",
    "face_url_for_style",
    "is_registrable_font_def",
    "normalize_family",
    "register_custom_fonts",
    "set_active_font_registry",
]

#: The four faces every font is resolved against. A custom font need only
#: supply `Regular`; the others fall back to it (same in editor and export).
FontStyleName = Literal["Regular", "Bold", "Italic", "BoldItalic"]

CUSTOM_FONT_STYLES: tuple[FontStyleName, ...] = ("Regular", "Bold", "Italic", "BoldItalic")


@dataclass(frozen=True, slots=True)
class CustomFontFaces:
    """Per-style face URLs for a custom font.

    ``regular`` is required; a missing bold/italic/boldItalic resolves to
    ``regular`` in both the editor and exporters (deterministic parity over
    faux-synthesis).
    """

    regular: str
    bold: str | None = None
    italic: str | None = None
    bold_italic: str | None = None


@dataclass(frozen=True, slots=True)
class FontSizing:
    """Vertical metrics as fractions of em.

    (inline ``{ ascent, descent }``). REQUIRED so the editor and exporters
    compute identical line heights (and therefore identical pagination).
    """

    ascent: float
    descent: float


@dataclass(frozen=True, slots=True)
class CustomFontDef:
    """One custom font supplied through configuration.

    """

    #: Family name - stored in the model, shown in the toolbar, AND the render
    #: name (a custom font is never substituted to a clone).
    family: str
    #: Per-style face URLs (TTF/OTF; WOFF2 is not supported).
    faces: CustomFontFaces
    sizing: FontSizing
    #: Optional toolbar label (defaults to ``family``).
    label: str | None = None


@dataclass(frozen=True, slots=True)
class FontsConfig:
    """Public `fonts` option shape.

    """

    #: Original family names (e.g. "Calibri") to hide from the toolbar. Hidden
    #: built-ins stay LOADED and RESOLVABLE - this only trims the dropdown.
    disable_builtin: tuple[str, ...] | None = None
    #: Custom fonts to register.
    fonts: tuple[CustomFontDef, ...] | None = None


@dataclass(frozen=True, slots=True)
class ResolvedFontsConfig:
    """Fully-populated `fonts` config (no optional arrays).

    """

    disable_builtin: tuple[str, ...]
    fonts: tuple[CustomFontDef, ...]


@dataclass(frozen=True, slots=True)
class CustomFontFaceBytes:
    """The bytes of one fetched custom face, ready for measuring and embedding."""

    family: str
    style: FontStyleName
    bytes: bytes


@dataclass(frozen=True, slots=True)
class CustomFontPayload:
    """Transport payload carrying custom fonts into the export pipeline.

    The definitions carry family sizing for resolution and metrics; the face
    bytes feed measurement and PDF embedding.
    """

    defs: ResolvedFontsConfig
    faces: tuple[CustomFontFaceBytes, ...]


def normalize_family(family: str) -> str:
    """Normalize a family token (trim, lowercase, strip surrounding quotes)
    so lookups agree across the editor and the exporters.

    """
    return re.sub(r"^['\"]|['\"]$", "", family.strip().lower())


def face_url_for_style(faces: CustomFontFaces, style: FontStyleName) -> str:
    """The face URL for a style, falling back to `regular` when absent.

    """
    if style == "Bold":
        return faces.bold if faces.bold is not None else faces.regular
    if style == "Italic":
        return faces.italic if faces.italic is not None else faces.regular
    if style == "BoldItalic":
        return faces.bold_italic if faces.bold_italic is not None else faces.regular
    return faces.regular


_WOFF_URL_RE = re.compile(r"\.woff2?(\?|#|$)", re.IGNORECASE)


def _is_woff_url(url: str) -> bool:
    return _WOFF_URL_RE.search(url) is not None


def _same_def(a: CustomFontDef, b: CustomFontDef) -> bool:
    return (
        a.faces.regular == b.faces.regular
        and a.faces.bold == b.faces.bold
        and a.faces.italic == b.faces.italic
        and a.faces.bold_italic == b.faces.bold_italic
        and a.sizing.ascent == b.sizing.ascent
        and a.sizing.descent == b.sizing.descent
    )


def is_registrable_font_def(defn: CustomFontDef, warn: bool = False) -> bool:
    """True if a def is registrable: valid sizing, a regular face, no WOFF2.

    reason (once per call) when it isn't, so the toolbar and registry agree on
    which custom families actually resolve.
    """
    if not normalize_family(defn.family):
        return False
    # The sizing object is required: ascent and descent must both be numbers,
    # with ascent > 0 and descent >= 0 (NaN fails the comparisons).
    sizing = defn.sizing
    ascent = getattr(sizing, "ascent", None)
    descent = getattr(sizing, "descent", None)
    if not (
        isinstance(ascent, (int, float))
        and not isinstance(ascent, bool)
        and ascent > 0
        and isinstance(descent, (int, float))
        and not isinstance(descent, bool)
        and descent >= 0
    ):
        if warn:
            warnings.warn(
                f'[solidwriting] custom font "{defn.family}" has invalid sizing '
                "(need ascent > 0, descent >= 0); skipped",
                stacklevel=2,
            )
        return False
    if not defn.faces.regular:
        if warn:
            warnings.warn(
                f'[solidwriting] custom font "{defn.family}" is missing the required '
                "regular face; skipped",
                stacklevel=2,
            )
        return False
    if any(
        url and _is_woff_url(url)
        for url in (
            defn.faces.regular,
            defn.faces.bold,
            defn.faces.italic,
            defn.faces.bold_italic,
        )
    ):
        if warn:
            warnings.warn(
                f'[solidwriting] custom font "{defn.family}": WOFF/WOFF2 is not supported'
                " - use TTF/OTF; skipped",
                stacklevel=2,
            )
        return False
    return True


class CustomFontRegistry:
    """An instance-scoped overlay of custom families.

    editor mount and each export job own one; resolution reads the currently-
    active instance (see active_font_registry below).
    """

    __slots__ = (
        "_fonts",
        "char_font_cache",
        "char_font_value_cache",
        "face_key_prefix",
        "font_state",
        "metrics_cache",
    )

    def __init__(self, face_key_prefix: str = "") -> None:
        #: Disambiguates this instance's synthetic face keys in the export
        #: font registry. Empty for the default registry so its keys match.
        self.face_key_prefix = face_key_prefix
        #: Generation counter of the fonts/metrics state - bumped whenever a
        #: mutation can change derived outputs (redefined def, new family,
        #: clear). Consumers caching data derived from this registry (e.g. the
        #: prepare-segment memo) include it in their keys so same-instance
        #: mutations can't serve stale entries.
        self.font_state = 0
        # key = normalized family.
        self._fonts: dict[str, CustomFontDef] = {}
        #: Computed font metrics are memoized here - per registry,
        #: so two instances with the same family string but different sizing
        #: never share a cache entry. Values are (ascent, descent, gap) in px.
        self.metrics_cache: dict[str, tuple[float, float, float]] = {}
        #: Memo of the canvas font string per CharStyle object identity -
        #: replaced wholesale whenever the family set changes (a new family can
        #: re-route tokens that earlier fell back to a clone). Values hold a
        #: strong ref on the style - ((style, font)) keeps id() keys unique and
        self.char_font_cache: dict[int, tuple[object, str]] = {}
        self.char_font_value_cache: dict[tuple[str, float, bool, bool, str | None], str] = {}

    def register(self, cfg: FontsConfig | None = None) -> None:
        """Merge defs into this registry (idempotent).

        Invalid defs are skipped (see is_registrable_font_def); a family
        redefined with different faces/sizing warns and the latest wins. Clears
        the metrics cache when a def actually changes so stale line heights
        can't survive a re-register.
        """
        if cfg is None or cfg.fonts is None:
            return
        old_state = self.font_state
        families_changed = False
        for defn in cfg.fonts:
            if not is_registrable_font_def(defn, True):
                continue
            key = normalize_family(defn.family)
            existing = self._fonts.get(key)
            if existing is not None and not _same_def(existing, defn):
                warnings.warn(
                    f'[solidwriting] custom font "{defn.family}" redefined with different '
                    "faces/sizing; using the latest",
                    stacklevel=2,
                )
                self.metrics_cache.clear()
                self.font_state += 1
            if existing is None:
                families_changed = True
            self._fonts[key] = defn
        # A new family can shadow a clone that cached font strings already
        # resolved to - drop the memo so affected styles re-resolve.
        if families_changed:
            self.char_font_cache = {}
            self.char_font_value_cache.clear()
            self.font_state += 1
        if self.font_state != old_state and self is _ACTIVE:
            from solidwriting.layout.metrics import clear_font_dependent_caches

            clear_font_dependent_caches()

    def font_for(self, family: str) -> CustomFontDef | None:
        return self._fonts.get(normalize_family(family))

    def metrics_for(self, family: str) -> tuple[float, float] | None:
        """Caller-supplied vertical metrics for a custom family.

        """
        defn = self._fonts.get(normalize_family(family))
        if defn is None:
            return None
        return (defn.sizing.ascent, defn.sizing.descent)

    def all(self) -> tuple[CustomFontDef, ...]:
        return tuple(self._fonts.values())

    def face_key(self, family: str, style: FontStyleName) -> str:
        """Registration key for a custom face.

        The synthetic name plays the same role the bundled filename plays for
        built-in faces.
        """
        return f"__custom__{self.face_key_prefix}{normalize_family(family)}-{style}.ttf"

    def clear(self) -> None:
        self._fonts.clear()
        self.metrics_cache.clear()
        self.char_font_cache = {}
        self.char_font_value_cache.clear()
        self.font_state += 1
        if self is _ACTIVE:
            from solidwriting.layout.metrics import clear_font_dependent_caches

            clear_font_dependent_caches()


# The default (process-global) registry backs the legacy free-function API; its
# empty prefix keeps face keys byte-identical to the old `__custom__…` names.
_DEFAULT_REGISTRY = CustomFontRegistry("")
_ACTIVE: CustomFontRegistry = _DEFAULT_REGISTRY
_REGISTRY_SEQ = 0


def create_font_registry() -> CustomFontRegistry:
    """A fresh instance-scoped registry with a unique face-key prefix (editor
    mount / export job).

    """
    global _REGISTRY_SEQ
    _REGISTRY_SEQ += 1
    return CustomFontRegistry(f"r{_REGISTRY_SEQ}__")


def active_font_registry() -> CustomFontRegistry:
    """The registry resolvers consult right now. Set at the top of each
    synchronous layout/paint span by the engine, paint layer, and export pipeline.

    """
    return _ACTIVE


def set_active_font_registry(reg: CustomFontRegistry) -> None:
    """Make ``reg`` the active registry for subsequent resolution.

    followed by the font-resolving work with no intervening yield, so the
    engine re-asserts it on every synchronous layout pass.
    """
    global _ACTIVE
    if _ACTIVE is reg:
        return
    _ACTIVE = reg
    from solidwriting.layout.metrics import clear_font_dependent_caches

    clear_font_dependent_caches()


def default_font_registry() -> CustomFontRegistry:
    """The process-wide default registry (export pipeline restores it after a job).

    """
    return _DEFAULT_REGISTRY


def custom_font_file_name(family: str, style: FontStyleName) -> str:
    """Legacy synthetic face key on the DEFAULT registry (kept for back-compat).

    """
    return _DEFAULT_REGISTRY.face_key(family, style)


def register_custom_fonts(cfg: FontsConfig | None = None) -> None:
    """Register custom fonts into the DEFAULT registry (legacy global API). The
    editor and export job paths use their own CustomFontRegistry instance instead.

    """
    _DEFAULT_REGISTRY.register(cfg)


def custom_font_for(family: str) -> CustomFontDef | None:
    """The custom font registered for a family token in the ACTIVE registry.

    """
    return _ACTIVE.font_for(family)


def custom_metrics(family: str) -> tuple[float, float] | None:
    """Caller-supplied vertical metrics for a custom family in the ACTIVE registry.

    """
    return _ACTIVE.metrics_for(family)


def all_custom_fonts() -> tuple[CustomFontDef, ...]:
    """All custom fonts in the DEFAULT registry (testing / diagnostics).

    """
    return _DEFAULT_REGISTRY.all()


def __reset_custom_fonts() -> None:
    """Clear the DEFAULT registry - TEST ONLY.

    """
    _DEFAULT_REGISTRY.clear()
