# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write paragraph, character, table and numbering styles."""

from __future__ import annotations

import re
from dataclasses import dataclass, fields, replace
from typing import Any, Protocol

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx.borders import decode_borders, decode_shd_fill, merge_borders
from solidwriting.formats.docx.props import decode_para_props, decode_run_props
from solidwriting.formats.docx.theme import Theme, apply_tint_shade, theme_color, theme_font
from solidwriting.formats.docx.types import (
    IRBorders,
    IRParaListRef,
    IRParaProps,
    IRRunProps,
    WarningSink,
)
from solidwriting.formats.docx.xml import _parse_number, attr, el, els, parse_xml, root_el, val
from solidwriting.model.missing import MISSING

__all__ = [
    "EMPTY_STYLES",
    "ResolvedTableStyle",
    "StyleDef",
    "StyleResolver",
    "StylesData",
    "TblCondDef",
    "create_style_resolver",
    "merge_props",
    "merge_run",
    "parse_styles_xml",
    "resolve_table_style",
]


@dataclass(frozen=True, slots=True)
class StyleDef:

    id: str
    # "paragraph" | "character" | "table" | "numbering"
    type: str
    r_pr: IRRunProps
    p_pr: IRParaProps
    # w:name - the human-readable name ("Heading 2"); generated documents use
    # opaque numeric styleIds, so the NAME is what the style gallery shows.
    name: str | None = None
    based_on_id: str | None = None
    # w:next - the style a new paragraph takes after this one (e.g. "Heading 1"
    # is followed by "Normal").
    next_style: str | None = None
    # w:link - linked twin styleId for the paragraph/character pair view.
    linked_style: str | None = None
    # w:qFormat - the style belongs in Word's Quick Styles gallery. Present
    # (True) only when the file writes the marker; absent otherwise.
    quick: bool | None = None
    # Table styles only: w:tblPr/w:tblBorders.
    tbl_borders: IRBorders | None = None
    tbl_shd: str | None = None
    # Table styles only: each w:tblStylePr conditional band, keyed by its w:type
    # (firstRow, band1Horz, …) - these map 1:1 to the model's TableCond.
    tbl_style_pr: dict[str, TblCondDef] | None = None
    # Table styles only: w:tblStyleRowBandSize / w:tblStyleColBandSize.
    row_band_size: int | None = None
    col_band_size: int | None = None


@dataclass(frozen=True, slots=True)
class TblCondDef:

    r_pr: IRRunProps
    p_pr: IRParaProps
    borders: IRBorders | None = None
    shd: str | None = None


@dataclass(frozen=True, slots=True)
class ResolvedTableStyle:
    """
    A table style's borders/shd, with its basedOn chain already collapsed.
    """

    borders: IRBorders | None = None
    shd: str | None = None


@dataclass(frozen=True, slots=True)
class StylesData:

    doc_defaults_run: IRRunProps
    doc_defaults_para: IRParaProps
    styles: dict[str, StyleDef]
    # The w:default="1" paragraph style (usually "Normal") - applies to
    # paragraphs that carry no w:pStyle at all.
    default_para_style_id: str | None = None
    # Verbatim serialized <w:docDefaults> element from the source document;
    # re-emitted byte-for-byte by the writer. None for producers without it.
    doc_defaults_xml: str | None = None
    # Verbatim serialized <w:latentStyles> element from the source document;
    # Word fills it on every load/save, and it is never interpreted - so it is
    # kept as bytes, not as data. None for producers without it.
    latent_styles_xml: str | None = None


EMPTY_STYLES = StylesData(
    doc_defaults_run=IRRunProps(), doc_defaults_para=IRParaProps(), styles={}
)


def parse_styles_xml(xml_text: str, warnings: WarningSink) -> StylesData:
    data = StylesData(
        doc_defaults_run=IRRunProps(), doc_defaults_para=IRParaProps(), styles={}
    )
    root = root_el(parse_xml(xml_text, "styles.xml"), "w:styles")
    if root is None:
        return data

    doc_defaults = el(root, "w:docDefaults")
    if doc_defaults is not None:
        try:
            data = replace(data, doc_defaults_xml=stringify_verbatim(doc_defaults))
        except Exception:  # docDefaults capture is cosmetic; never block import over it
            data = replace(data, doc_defaults_xml=None)
        r_pr_default = el(doc_defaults, "w:rPrDefault")
        r_pr = el(r_pr_default, "w:rPr") if r_pr_default is not None else None
        if r_pr is not None:
            data = replace(data, doc_defaults_run=decode_run_props(r_pr))
        p_pr_default = el(doc_defaults, "w:pPrDefault")
        p_pr = el(p_pr_default, "w:pPr") if p_pr_default is not None else None
        if p_pr is not None:
            data = replace(data, doc_defaults_para=decode_para_props(p_pr, warnings))

    latent = el(root, "w:latentStyles")
    if latent is not None:
        try:
            data = replace(data, latent_styles_xml=stringify_verbatim(latent))
        except Exception:  # latentStyles capture is cosmetic; never block import over it
            data = replace(data, latent_styles_xml=None)

    styles: dict[str, StyleDef] = {}
    default_para_style_id: str | None = None
    for style in els(root, "w:style"):
        style_id = attr(style, "w:styleId")
        style_type = attr(style, "w:type")
        if not style_id or not style_type:
            continue
        r_pr_el = el(style, "w:rPr")
        p_pr_el = el(style, "w:pPr")
        kwargs: dict[str, Any] = {
            "id": style_id,
            "type": style_type,
            "r_pr": decode_run_props(r_pr_el) if r_pr_el is not None else IRRunProps(),
            "p_pr": (
                decode_para_props(p_pr_el, warnings) if p_pr_el is not None else IRParaProps()
            ),
        }
        name = val(style, "w:name")
        if name:
            kwargs["name"] = name
        based_on_id = val(style, "w:basedOn")
        if based_on_id:
            kwargs["based_on_id"] = based_on_id
        next_id = val(style, "w:next")
        if next_id:
            kwargs["next_style"] = next_id
        link_id = val(style, "w:link")
        if link_id:
            kwargs["linked_style"] = link_id
        if el(style, "w:qFormat") is not None:
            kwargs["quick"] = True
        if style_type == "table":
            tbl_pr = el(style, "w:tblPr")
            if tbl_pr is not None:
                borders = decode_borders(el(tbl_pr, "w:tblBorders"))
                if borders:
                    kwargs["tbl_borders"] = borders
                shd = decode_shd_fill(el(tbl_pr, "w:shd"))
                if shd:
                    kwargs["tbl_shd"] = shd
                row_band = val(tbl_pr, "w:tblStyleRowBandSize")
                row_n = None if row_band is None else _parse_number(row_band)
                if row_band and row_n is not None:
                    kwargs["row_band_size"] = int(row_n)
                col_band = val(tbl_pr, "w:tblStyleColBandSize")
                col_n = None if col_band is None else _parse_number(col_band)
                if col_band and col_n is not None:
                    kwargs["col_band_size"] = int(col_n)
            conds: dict[str, TblCondDef] = {}
            for sp in els(style, "w:tblStylePr"):
                cond_type = attr(sp, "w:type")
                if not cond_type:
                    continue
                r_pr_el = el(sp, "w:rPr")
                p_pr_el = el(sp, "w:pPr")
                tc_pr = el(sp, "w:tcPr")
                cond_kwargs: dict[str, Any] = {
                    "r_pr": (
                        decode_run_props(r_pr_el) if r_pr_el is not None else IRRunProps()
                    ),
                    "p_pr": (
                        decode_para_props(p_pr_el, warnings)
                        if p_pr_el is not None
                        else IRParaProps()
                    ),
                }
                if tc_pr is not None:
                    cb = decode_borders(el(tc_pr, "w:tcBorders"))
                    if cb:
                        cond_kwargs["borders"] = cb
                    cs = decode_shd_fill(el(tc_pr, "w:shd"))
                    if cs:
                        cond_kwargs["shd"] = cs
                conds[cond_type] = TblCondDef(**cond_kwargs)
            if conds:
                kwargs["tbl_style_pr"] = conds
        styles[style_id] = StyleDef(**kwargs)
        is_default = attr(style, "w:default")
        if style_type == "paragraph" and is_default in ("1", "true"):
            default_para_style_id = style_id

    data = replace(
        data, styles=styles, default_para_style_id=default_para_style_id
    )
    return data


def _chain_of(data: StylesData, style_id: str) -> list[StyleDef]:
    """
    Cycle-guarded (corrupt files exist): a style already seen stops the walk.
    """
    chain: list[StyleDef] = []
    seen: set[str] = set()
    cur = data.styles.get(style_id)
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        chain.insert(0, cur)  # root first
        cur = data.styles.get(cur.based_on_id) if cur.based_on_id else None
    return chain


def resolve_table_style(data: StylesData, style_id: str) -> ResolvedTableStyle:
    """
    Collapse a table style's basedOn chain into one borders/shd spec
    (root → leaf, child overriding per edge). Cycle-guarded.
    """
    borders: IRBorders | None = None
    shd: str | None = None
    for d in _chain_of(data, style_id):
        borders = merge_borders(borders, d.tbl_borders)
        if d.tbl_shd is not None:
            shd = d.tbl_shd
    return ResolvedTableStyle(borders=borders, shd=shd)


# ---------------------------------------------------------------------------
# Resolver


class StyleResolver(Protocol):

    def run(self, p_style_id: str | None, direct: IRRunProps) -> IRRunProps:
        """Effective run props: cascade + direct formatting, theme refs translated."""
        ...

    def para(self, direct: IRParaProps) -> IRParaProps:
        """Effective paragraph props: cascade + direct formatting."""
        ...

    def para_in_cell(
        self, direct: IRParaProps, table_style_id: str | None = None
    ) -> IRParaProps:
        """Effective paragraph props for text inside a table cell."""
        ...

    def is_heading(self, p_style_id: str | None) -> bool:
        """True when this style (or a basedOn ancestor) is a built-in heading - its
        w:name is "Heading 1".."Heading 9". Would decide whether a section break
        starts a real new (heading-led) section, which page-breaks, vs flows."""
        ...


RUN_TOGGLES: tuple[str, ...] = (
    "bold",
    "italic",
    "strikethrough",
    "vanish",
    "caps",
    "small_caps",
)



def _defined(value: Any, f: Any) -> bool:
    if f.default is MISSING:
        return value is not MISSING
    return value is not None


#: ``dataclasses.fields`` rebuilds its tuple on every call. ``_overrides`` runs
#: ~140k times per document import, so hoist the per-class tuples once.
_FIELD_CACHE: dict[type, tuple[Any, ...]] = {}


def _fields_of(cls: type) -> tuple[Any, ...]:
    got = _FIELD_CACHE.get(cls)
    if got is None:
        got = fields(cls)
        _FIELD_CACHE[cls] = got
    return got


def _overrides(add: IRRunProps | IRParaProps) -> dict[str, Any]:
    # One getattr per field (the comprehension below read the same attribute
    # twice: once for the guard, once for the value).
    out: dict[str, Any] = {}
    for f in _fields_of(type(add)):
        value = getattr(add, f.name)
        if _defined(value, f):
            out[f.name] = value
    return out


def merge_props(base: IRParaProps, add: IRParaProps) -> IRParaProps:
    overrides = _overrides(add)
    if not overrides:
        return base
    # w:numPr is the one field that merges PARTIALLY down a basedOn chain: Word's
    # heading styles name the number series once on the top style and the level on
    # every derived one. A child that carries only w:ilvl keeps the inherited
    # numId and overrides just the level; a child that names its own numId
    # replaces the whole list (and numId 0 still clears it).
    add_list = add.list
    if (
        "list" in overrides
        and isinstance(add_list, IRParaListRef)
        and not add_list.num_id
        and isinstance(base.list, IRParaListRef)
        and base.list.num_id
    ):
        overrides["list"] = replace(add_list, num_id=base.list.num_id)
    return replace(base, **overrides)


def merge_run(base: IRRunProps, add: IRRunProps) -> IRRunProps:
    """
    Font and color each span two linked fields (concrete + theme ref). A layer
    that specifies either form of the slot replaces the whole slot - otherwise a
    child's concrete font would lose to a grandparent's lingering theme ref.
    """
    overrides = _overrides(add)
    cleared: dict[str, Any] = {}

    def clear_slot(*names: str) -> None:
        for name in names:
            cleared[name] = None

    # Each w:rFonts slot (ascii / hAnsi / cs / eastAsia) cascades independently; a
    # layer that respecifies a slot (concrete or theme ref) replaces just that slot.
    if add.font_ascii is not None or add.font_theme_ascii is not None:
        clear_slot("font_ascii", "font_theme_ascii")
    if add.font_h_ansi is not None or add.font_theme_h_ansi is not None:
        clear_slot("font_h_ansi", "font_theme_h_ansi")
    if add.font_cs is not None or add.font_theme_cs is not None:
        clear_slot("font_cs", "font_theme_cs")
    if add.font_east_asia is not None or add.font_theme_east_asia is not None:
        clear_slot("font_east_asia", "font_theme_east_asia")
    if add.color is not None or add.color_theme is not None:
        # tint/shade belong to the color slot - drop with it
        clear_slot("color", "color_theme", "color_theme_tint", "color_theme_shade")
    # A w:u in `add` re-declares the WHOLE underline (style + color), so a child's
    # bare underline mustn't inherit a grandparent's lingering underline color.
    if (
        add.underline is not None
        or add.underline_style is not None
        or add.underline_color is not None
        or add.underline_color_theme is not None
    ):
        clear_slot("underline_style", "underline_color", "underline_color_theme")
    cleared.update(overrides)
    if not cleared:
        return base
    return replace(base, **cleared)


def _is_heading_label(s: str | None) -> bool:
    """
    "heading" as a whole word, or immediately before a level digit - matches
    "Heading 1" / "Heading1" (name or styleId) and named variants like "TOC
    Heading Custom" (the TOC's own title style), but NOT "toc 1" (the entry
    style) or "Subheading". Word's built-in headings use either name or id;
    generated docs keep the human name on an opaque numeric id.
    """
    if s is None:
        return False
    return re.search(r"(^|\s)heading(\s|\d|\Z)", s, re.I) is not None


# Caps for the _StyleResolver.run()/para() result memos - bounded so a
# pathological document cannot grow the resolver without limit. Measured
# distinct-pair counts on a 19k-paragraph corpus are 3,165 / 841, so both
# stay well under these caps and never clear in practice.
_RUN_RESULT_CACHE_MAX = 8192
_PARA_RESULT_CACHE_MAX = 4096


class _StyleResolver:

    def __init__(self, data: StylesData, theme: Theme) -> None:
        self._data = data
        self._theme = theme
        # basedOn chains resolved root→leaf with override semantics, memoized per style.
        self._chain_run_cache: dict[str, IRRunProps] = {}
        self._chain_para_cache: dict[str, IRParaProps] = {}
        # Style-layer run props (no direct formatting) memoized by (pStyle, rStyle) -
        # a 70-page document reuses a handful of combinations thousands of times.
        self._layer_cache: dict[str, IRRunProps] = {}
        # run()/para() are pure functions of their arguments against the fixed
        # docDefaults + theme, and the corpus repeats those argument pairs ~30x
        # (measured on schema sample: 101,140 run() calls collapse to 3,165 distinct
        # (styleId, props) pairs, 19,330 para() calls to 841 distinct props).
        # IRRunProps/IRParaProps are frozen+slots, so they are safe keys.
        self._run_result_cache: dict[tuple[str | None, IRRunProps], IRRunProps] = {}
        self._para_result_cache: dict[IRParaProps, IRParaProps] = {}

    # --- memoized chain merges ------------------------------------------------

    def _chain_run(self, style_id: str) -> IRRunProps:
        out = self._chain_run_cache.get(style_id)
        if out is None:
            out = IRRunProps()
            for d in _chain_of(self._data, style_id):
                out = merge_run(out, d.r_pr)
            self._chain_run_cache[style_id] = out
        return out

    def _chain_para(self, style_id: str) -> IRParaProps:
        out = self._chain_para_cache.get(style_id)
        if out is None:
            out = IRParaProps()
            for d in _chain_of(self._data, style_id):
                out = merge_props(out, d.p_pr)
            self._chain_para_cache[style_id] = out
        return out

    def _style_layer_run(
        self, p_style_id: str | None, r_style_id: str | None
    ) -> IRRunProps:
        p_key = "" if p_style_id is None else p_style_id
        r_key = "" if r_style_id is None else r_style_id
        key = f"{p_key}|{r_key}"
        cached = self._layer_cache.get(key)
        if cached is not None:
            return cached

        data = self._data
        p = self._chain_run(p_style_id) if p_style_id else IRRunProps()
        r = self._chain_run(r_style_id) if r_style_id else IRRunProps()
        out = merge_run(merge_run(data.doc_defaults_run, p), r)

        # Toggles: XOR across levels, overriding what the plain merge produced.
        updates: dict[str, Any] = {}
        for t in RUN_TOGGLES:
            d_v = getattr(data.doc_defaults_run, t)
            p_v = getattr(p, t)
            r_v = getattr(r, t)
            if d_v is None and p_v is None and r_v is None:
                continue
            base = False if d_v is None else d_v
            updates[t] = (base != (p_v is True)) != (r_v is True)
        # mutates the merged literal here (
        # ``out[t] = …``); collect-then-freeze with dataclasses.replace instead.
        if updates:
            out = replace(out, **updates)
        self._layer_cache[key] = out
        return out

    # --- StyleResolver --------------------------------------------------------

    def run(self, p_style_id: str | None, direct: IRRunProps) -> IRRunProps:
        cache = self._run_result_cache
        key = (p_style_id, direct)
        try:
            return cache[key]  # 96.9% hit rate measured - keep this path cheapest
        except KeyError:
            pass
        effective_pid = (
            p_style_id if p_style_id is not None else self._data.default_para_style_id
        )
        layer = self._style_layer_run(effective_pid, direct.style_id)
        # Direct formatting is absolute - toggles included (§17.7.3 exempts it from XOR).
        out = _translate_theme(merge_run(layer, direct), self._theme)
        if len(cache) >= _RUN_RESULT_CACHE_MAX:
            cache.clear()
        cache[key] = out
        return out

    def para(self, direct: IRParaProps) -> IRParaProps:
        cache = self._para_result_cache
        try:
            return cache[direct]  # 95.6% hit rate measured
        except KeyError:
            pass
        data = self._data
        pid = (
            direct.style_id
            if direct.style_id is not None
            else data.default_para_style_id
        )
        chain = self._chain_para(pid) if pid else IRParaProps()
        eff = merge_props(merge_props(data.doc_defaults_para, chain), direct)
        # named_style in the model should reflect the document's own reference.
        out = replace(eff, style_id=direct.style_id if direct.style_id else None)
        if len(cache) >= _PARA_RESULT_CACHE_MAX:
            cache.clear()
        cache[direct] = out
        return out

    def para_in_cell(
        self, direct: IRParaProps, table_style_id: str | None = None
    ) -> IRParaProps:
        """Resolve cell paragraphs with the table style's cell-specific defaults."""
        eff = self.para(direct)
        data = self._data
        table = IRParaProps()
        whole_table = IRParaProps()
        if table_style_id:
            for definition in _chain_of(data, table_style_id):
                if definition.type == "table":
                    table = merge_props(table, definition.p_pr)
                    conditional = (definition.tbl_style_pr or {}).get("wholeTable")
                    if conditional is not None:
                        whole_table = merge_props(whole_table, conditional.p_pr)
        pid = (
            direct.style_id
            if direct.style_id is not None
            else data.default_para_style_id
        )
        chain = self._chain_para(pid) if pid else IRParaProps()
        resolved = merge_props(
            merge_props(data.doc_defaults_para, table),
            chain,
        )
        # Word's wholeTable paragraph indent/alignment replaces the Normal
        # paragraph defaults in cells. Keep the established line-spacing
        # precedence (paragraph style over table style), then let direct pPr
        # override both layers.
        table_overrides: dict[str, Any] = {}
        if whole_table.align is not None:
            table_overrides["align"] = whole_table.align
        if whole_table.indent_first_line_twips is not None:
            table_overrides["indent_first_line_twips"] = (
                whole_table.indent_first_line_twips
            )
        if table_overrides:
            resolved = replace(resolved, **table_overrides)
        resolved = merge_props(resolved, direct)
        return replace(resolved, style_id=eff.style_id)

    def is_heading(self, p_style_id: str | None) -> bool:
        if not p_style_id:
            return False
        return any(
            _is_heading_label(d.name) or _is_heading_label(d.id)
            for d in _chain_of(self._data, p_style_id)
        )


def create_style_resolver(data: StylesData, theme: Theme) -> StyleResolver:
    return _StyleResolver(data, theme)


def _translate_theme(props: IRRunProps, theme: Theme) -> IRRunProps:
    updates: dict[str, Any] = {}
    if not props.font_ascii and props.font_theme_ascii:
        font = theme_font(theme, props.font_theme_ascii)
        if font:
            updates["font_ascii"] = font
    if not props.font_h_ansi and props.font_theme_h_ansi:
        font = theme_font(theme, props.font_theme_h_ansi)
        if font:
            updates["font_h_ansi"] = font
    if not props.font_cs and props.font_theme_cs:
        font = theme_font(theme, props.font_theme_cs)
        if font:
            updates["font_cs"] = font
    if not props.font_east_asia and props.font_theme_east_asia:
        font = theme_font(theme, props.font_theme_east_asia)
        if font:
            updates["font_east_asia"] = font
    if (props.color is None or props.color == "auto") and props.color_theme:
        base = theme_color(theme, props.color_theme)
        # Apply w:themeTint / w:themeShade so a tinted/shaded theme color resolves to
        # its actual shade, not the flat base hex.
        if base:
            updates["color"] = apply_tint_shade(
                base, props.color_theme_tint, props.color_theme_shade
            )
    if (
        props.underline_color is None or props.underline_color == "auto"
    ) and props.underline_color_theme:
        color = theme_color(theme, props.underline_color_theme)
        if color:
            updates["underline_color"] = color
    if not updates:
        return props
    return replace(props, **updates)
