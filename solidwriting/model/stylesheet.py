# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The editor model keeps runs CONCRETE - styles here are templates + references not a live
cascade at render time."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal

from solidwriting.model.defaults import EditorTypography
from solidwriting.model.versioned_dict import VersionedDict

__all__ = [
    "NamedStyleType",
    "NamedStyle",
    "Stylesheet",
    "ResolvedStyle",
    "StyleMergeResult",
    "style_type",
    "style_by_id",
    "resolve_style",
    "resolve_char_style",
    "descendants_of",
    "would_cycle",
    "merge_duplicate_named_styles",
    "make_default_stylesheet",
    "default_stylesheet",
    "add_default_gallery",
]

NamedStyleType = Literal["paragraph", "character"]


@dataclass(frozen=True, slots=True)
class NamedStyle:

    # Shares the docx styleId space ("Normal", "Heading1", ...).
    id: str
    # Display name.
    name: str
    # Partial<CharStyle> delta - copy-on-construct; treat as immutable.
    char: dict[str, Any]
    # Partial<ParaStyle> delta - copy-on-construct; treat as immutable.
    para: dict[str, Any]
    # Paragraph vs character style. None for back-compat: legacy stylesheets omit
    # it and read as "paragraph" via style_type() (character styles store only
    # `char` and apply to runs, not paragraphs).
    type: NamedStyleType | None = None
    based_on: str | None = None
    # w:next - the style a new paragraph takes after this one
    # ("Heading 1" -> "Normal").
    next_style: str | None = None
    # w:link - linked twin styleId for the paragraph/character pair.
    linked_style: str | None = None
    # Word's ``w:qFormat`` - the style belongs in the Quick Styles gallery.
    # None for a producer that never writes it (LibreOffice); see
    # ``add_default_gallery``.
    quick: bool | None = None

    def __post_init__(self) -> None:
        # Keep mapping behavior while invalidating document fingerprints on edits.
        object.__setattr__(self, "char", VersionedDict(self.char))
        object.__setattr__(self, "para", VersionedDict(self.para))


@dataclass(frozen=True, slots=True)
class Stylesheet:

    styles: tuple[NamedStyle, ...]
    default_style_id: str
    # Verbatim serialized ``<w:docDefaults>`` element from the source document,
    # when one was present. Re-emitted byte-for-byte before the named styles;
    # None for products/importers that never emit it.
    doc_defaults_xml: str | None = None
    # Verbatim serialized ``<w:latentStyles>`` element from the source document,
    # when one was present. Re-emitted byte-for-byte between docDefaults and the
    # named styles; None for products/importers that never emit it.
    latent_styles_xml: str | None = None


@dataclass(frozen=True, slots=True)
class ResolvedStyle:

    char: dict[str, Any]
    para: dict[str, Any]


@dataclass(frozen=True, slots=True)
class StyleMergeResult:

    sheet: Stylesheet
    # mergedId → survivingId for every style collapsed away; empty when no dups.
    remap: dict[str, str]


def style_type(s: NamedStyle) -> NamedStyleType:
    return s.type if s.type is not None else "paragraph"


_SHEET_CACHE_MAX = 32
_SHEET_CACHE: dict[
    int,
    tuple[
        Stylesheet,
        tuple[NamedStyle, ...],
        dict[str, NamedStyle],
        dict[str, tuple[dict[str, Any], dict[str, Any]]],
        dict[str, dict[str, Any]],
    ],
] = {}


def _sheet_caches(
    sheet: Stylesheet,
) -> tuple[
    dict[str, NamedStyle],
    dict[str, tuple[dict[str, Any], dict[str, Any]]],
    dict[str, dict[str, Any]],
]:
    styles = sheet.styles
    if not isinstance(styles, tuple):
        return ({s.id: s for s in styles}, {}, {})
    key = id(sheet)
    hit = _SHEET_CACHE.get(key)
    if hit is not None and hit[0] is sheet and hit[1] is styles:
        return hit[2], hit[3], hit[4]
    by_id = {s.id: s for s in styles}
    resolved_styles: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    resolved_chars: dict[str, dict[str, Any]] = {}
    if len(_SHEET_CACHE) >= _SHEET_CACHE_MAX:
        _SHEET_CACHE.clear()
    _SHEET_CACHE[key] = (sheet, styles, by_id, resolved_styles, resolved_chars)
    return by_id, resolved_styles, resolved_chars


def style_by_id(sheet: Stylesheet, id: str) -> NamedStyle | None:
    return _sheet_caches(sheet)[0].get(id)


def _defined_only(delta: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in delta.items() if v is not None}


def _style_chain(sheet: Stylesheet, id: str) -> list[NamedStyle]:
    by_id = _sheet_caches(sheet)[0]
    chain: list[NamedStyle] = []
    seen: set[str] = set()
    current = by_id.get(id)
    while current is not None and current.id not in seen:
        seen.add(current.id)
        chain.insert(0, current)
        current = by_id.get(current.based_on) if current.based_on else None
    return chain


def resolve_style(sheet: Stylesheet, id: str) -> ResolvedStyle:
    _by_id, resolved_styles, _resolved_chars = _sheet_caches(sheet)
    cached = resolved_styles.get(id)
    if cached is not None:
        return ResolvedStyle(char=dict(cached[0]), para=dict(cached[1]))
    char: dict[str, Any] = {}
    para: dict[str, Any] = {}
    for s in _style_chain(sheet, id):
        char.update(_defined_only(s.char))
        para.update(_defined_only(s.para))
    resolved_styles[id] = (char, para)
    return ResolvedStyle(char=dict(char), para=dict(para))


def resolve_char_style(sheet: Stylesheet, id: str) -> dict[str, Any]:
    _by_id, _resolved_styles, resolved_chars = _sheet_caches(sheet)
    cached = resolved_chars.get(id)
    if cached is not None:
        return dict(cached)
    char: dict[str, Any] = {}
    for s in _style_chain(sheet, id):
        char.update(_defined_only(s.char))
    resolved_chars[id] = char
    return dict(char)


def descendants_of(sheet: Stylesheet, id: str) -> set[str]:
    out: set[str] = set()
    grew = True
    while grew:
        grew = False
        for s in sheet.styles:
            if s.id in out:
                continue
            if s.based_on is not None and (s.based_on == id or s.based_on in out):
                out.add(s.id)
                grew = True
    return out


def would_cycle(sheet: Stylesheet, style_id: str, new_based_on: str | None) -> bool:
    if not new_based_on:
        return False
    if new_based_on == style_id:
        return True
    return new_based_on in descendants_of(sheet, style_id)


def _style_signature(s: NamedStyle) -> str:

    def norm(delta: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
        return tuple(sorted(_defined_only(delta).items(), key=lambda item: item[0]))

    # The JSON encoding needs a hashable key, so use repr for the survivor map.
    return repr((style_type(s), s.based_on or "", norm(s.char), norm(s.para)))


def merge_duplicate_named_styles(sheet: Stylesheet) -> StyleMergeResult:
    remap: dict[str, str] = {}
    survivor_by_sig: dict[str, str] = {}
    for s in sheet.styles:
        sig = _style_signature(s)
        survivor = survivor_by_sig.get(sig)
        if survivor is None:
            survivor_by_sig[sig] = s.id
        elif s.id == sheet.default_style_id:
            # The default style must survive - promote it and fold the prior survivor.
            survivor_by_sig[sig] = s.id
            remap[survivor] = s.id
            for k, v in list(remap.items()):
                if v == survivor:
                    remap[k] = s.id
        else:
            remap[s.id] = survivor
    if not remap:
        return StyleMergeResult(sheet=sheet, remap={})

    def resolve_id(id: str) -> str:
        mapped = remap.get(id)
        return mapped if mapped is not None else id

    styles: list[NamedStyle] = []
    for s in sheet.styles:
        if s.id in remap:
            continue  # collapsed away
        next_style = s
        if next_style.based_on is not None:
            rebased = resolve_id(next_style.based_on)
            # Drop a self-reference created by the merge.
            next_style = replace(next_style, based_on=None if rebased == next_style.id else rebased)
        styles.append(next_style)
    return StyleMergeResult(
        sheet=Stylesheet(
            styles=tuple(styles),
            default_style_id=resolve_id(sheet.default_style_id),
            doc_defaults_xml=sheet.doc_defaults_xml,
            latent_styles_xml=sheet.latent_styles_xml,
        ),
        remap=remap,
    )


def make_default_stylesheet(t: EditorTypography | None = None) -> Stylesheet:
    typography = t if t is not None else EditorTypography()
    font_family = (
        "Georgia, serif" if typography.font_family is None else typography.font_family
    )
    font_size_px = 16.0 if typography.font_size_px is None else typography.font_size_px
    color = "#202124" if typography.color is None else typography.color
    heading_font = (
        "Arial, sans-serif"
        if typography.heading_font_family is None
        else typography.heading_font_family
    )
    line_height = 1.5 if typography.line_height is None else typography.line_height
    base: dict[str, Any] = {
        "line_height": line_height,
        "space_before_px": 0.0,
        "space_after_px": 12.0,
    }
    return Stylesheet(
        default_style_id="Normal",
        styles=(
            NamedStyle(
                id="Normal",
                name="Normal",
                char={
                    "font_family": font_family,
                    "font_size_px": font_size_px,
                    "bold": False,
                    "italic": False,
                    "color": color,
                },
                para={**base, "align": "left", "indent_first_line_px": 0.0},
            ),
            NamedStyle(
                id="Title",
                name="Title",
                based_on="Normal",
                char={
                    "font_family": heading_font,
                    "font_size_px": 32.0,
                    "bold": True,
                    "color": "#1a1a2e",
                },
                para={"align": "center", "space_after_px": 4.0},
            ),
            NamedStyle(
                id="Subtitle",
                name="Subtitle",
                based_on="Normal",
                char={"italic": True, "color": "#5f6368"},
                para={"align": "center", "space_after_px": 28.0},
            ),
            NamedStyle(
                id="Heading1",
                name="Heading 1",
                based_on="Normal",
                char={
                    "font_family": heading_font,
                    "font_size_px": 24.0,
                    "bold": True,
                    "color": "#1a1a2e",
                },
                para={"space_before_px": 18.0, "space_after_px": 8.0, "keep_with_next": True},
            ),
            NamedStyle(
                id="Heading2",
                name="Heading 2",
                based_on="Heading1",
                char={"font_size_px": 19.0},
                para={"space_before_px": 14.0, "space_after_px": 6.0},
            ),
            NamedStyle(
                id="Quote",
                name="Quote",
                based_on="Normal",
                char={"italic": True, "color": "#5f6368"},
                para={"indent_left_px": 36.0, "space_before_px": 8.0, "space_after_px": 8.0},
            ),
            NamedStyle(
                id="Code",
                name="Code",
                based_on="Normal",
                char={
                    "font_family": "Consolas, monospace",
                    "font_size_px": 14.0,
                    "color": "#0b57d0",
                },
                para={"line_height": 1.35},
            ),
        ),
    )


def default_stylesheet() -> Stylesheet:
    return make_default_stylesheet()


def add_default_gallery(sheet: Stylesheet) -> Stylesheet:
    """Populate a stylesheet with the default Quick Styles gallery.

    Styles defined by ``sheet`` keep their order, ids, names and formatting.
    A style whose id or case-insensitive name matches a built-in catalog entry
    is marked quick when it is not already. Built-in entries absent from the
    file are appended in catalog order and marked quick; existing ids and names
    are never replaced or duplicated.
    """
    catalog = make_default_stylesheet()
    current = list(sheet.styles)
    occupied_ids = {style.id for style in current}
    occupied_names = {style.name.casefold() for style in current}
    catalog_ids = {style.id for style in catalog.styles}
    catalog_names = {style.name.casefold() for style in catalog.styles}

    combined: list[NamedStyle] = []
    for style in current:
        if style.quick:
            combined.append(style)
            continue
        fold_name = style.name.casefold()
        in_catalog = style.id in catalog_ids or fold_name in catalog_names
        combined.append(replace(style, quick=True) if in_catalog else style)

    for builtin in catalog.styles:
        folded = builtin.name.casefold()
        if builtin.id in occupied_ids or folded in occupied_names:
            continue
        combined.append(replace(builtin, quick=True))
        occupied_ids.add(builtin.id)
        occupied_names.add(folded)

    return replace(sheet, styles=tuple(combined))
