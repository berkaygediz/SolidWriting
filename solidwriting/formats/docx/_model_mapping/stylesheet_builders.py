# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build model stylesheets, table styles, and content control records from IR data."""

from __future__ import annotations

from dataclasses import replace
from functools import cmp_to_key
from typing import Any, Final, cast

from solidwriting.formats.docx._model_mapping.style_mapping import map_char_patch, map_para_patch
from solidwriting.formats.docx.borders import cell_borders_from_ir
from solidwriting.formats.docx.styles import StylesData
from solidwriting.formats.docx.theme import (
    Theme,
    apply_tint_shade,
    theme_color,
    theme_font,
)
from solidwriting.formats.docx.types import IRBorders, IRParaProps, IRRunProps, IRSdtProps
from solidwriting.model.sdt import SdtListItem, SdtProps, SdtSymbol
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, add_default_gallery
from solidwriting.model.table_styles import TableCond, TableCondProps, TableStyle

# ---------------------------------------------------------------------------
# Content controls + styles.xml → model


def map_sdts(ir: dict[str, IRSdtProps]) -> dict[str, SdtProps]:
    out: dict[str, SdtProps] = {}
    for key, p in ir.items():
        kw: dict[str, Any] = {"type": p.type}
        if p.alias is not None:
            kw["alias"] = p.alias
        if p.tag is not None:
            kw["tag"] = p.tag
        if p.placeholder:
            kw["placeholder"] = True
        if p.list_items is not None:
            kw["list_items"] = tuple(
                SdtListItem(display=item.display, value=item.value) for item in p.list_items
            )
        if p.date_format is not None:
            kw["date_format"] = p.date_format
        if p.checked is not None:
            kw["checked"] = p.checked
        if p.checked_symbol is not None:
            kw["checked_symbol"] = SdtSymbol(
                font=p.checked_symbol.font, val=p.checked_symbol.val
            )
        if p.unchecked_symbol is not None:
            kw["unchecked_symbol"] = SdtSymbol(
                font=p.unchecked_symbol.font, val=p.unchecked_symbol.val
            )
        if p.lock_content:
            kw["lock_content"] = True
        if p.lock_control:
            kw["lock_control"] = True
        out[key] = SdtProps(**kw)
    return out


def build_stylesheet(data: StylesData) -> Stylesheet | None:
    """
    ALL defined paragraph and character styles are carried over (not just the
    ones in use) so a style authored in the editor survives a save→reopen even
    before it's applied to any content - matching OOXML, which keeps style
    definitions regardless of use. Display names come from ``w:name``.

    A file that marks no style ``w:qFormat`` (ODF) also gets the usual
    Quick Styles gallery appended.
    """
    include: dict[str, None] = {}
    for defn in data.styles.values():
        if defn.type == "paragraph" or defn.type == "character":
            include[defn.id] = None
    if not include:
        # A document with no paragraph/character styles may still carry raw
        # w:docDefaults / w:latentStyles - keep them on a minimal sheet so the
        # writer can re-emit them verbatim. The gallery is NOT added: a
        # zero-named-style sheet means no gallery.
        if data.doc_defaults_xml or data.latent_styles_xml:
            return Stylesheet(
                styles=(),
                default_style_id="Normal",
                doc_defaults_xml=data.doc_defaults_xml,
                latent_styles_xml=data.latent_styles_xml,
            )
        return None

    styles: list[NamedStyle] = []
    for sid in include:
        defn = data.styles[sid]
        is_char = defn.type == "character"
        kw: dict[str, Any] = {
            "id": sid,
            "name": defn.name if defn.name is not None else sid,
            "type": "character" if is_char else "paragraph",
            "char": map_char_patch(defn.r_pr),
            "para": {} if is_char else map_para_patch(defn.p_pr),
        }
        if defn.quick:
            kw["quick"] = True
        # basedOn is kept only when it resolves to an included style of the same kind.
        parent = data.styles.get(defn.based_on_id) if defn.based_on_id else None
        if (
            defn.based_on_id
            and defn.based_on_id in include
            and parent is not None
            and parent.type == defn.type
        ):
            kw["based_on"] = defn.based_on_id
        if defn.next_style:
            kw["next_style"] = defn.next_style
        if defn.linked_style:
            kw["linked_style"] = defn.linked_style
        styles.append(NamedStyle(**kw))
    # Default style first - the gallery reads top-to-bottom.
    default_id = data.default_para_style_id

    def _cmp(a: NamedStyle, b: NamedStyle) -> int:
        if a.id == default_id:
            return -1
        if b.id == default_id:
            return 1
        left = a.name.casefold()
        right = b.name.casefold()
        if left < right:
            return -1
        if left > right:
            return 1
        return 0

    styles.sort(key=cmp_to_key(_cmp))
    sheet = Stylesheet(
        styles=tuple(styles),
        default_style_id=(
            default_id if default_id is not None else styles[0].id
        ),
        doc_defaults_xml=data.doc_defaults_xml,
        latent_styles_xml=data.latent_styles_xml,
    )
    # A producer that never writes w:qFormat (ODF) still gets OOXML's
    # usual gallery. A file that marks even one
    # gallery style knows what its gallery is, so it is left alone.
    if not any(s.quick for s in styles):
        sheet = add_default_gallery(sheet)
        # Re-sort so the first import lands in the same order a re-import
        # produces - the appended gallery would otherwise sit after the file's
        # own styles only on the way in.
        sheet = replace(sheet, styles=tuple(sorted(sheet.styles, key=cmp_to_key(_cmp))))
    return sheet


# OOXML's conditional-border priority, HIGH -> LOW. First definition wins, so
# the caller merges in this order with the accumulated record as `over` (see
# the merge in _map_table). The charter's Medium List 2 proves firstRow beats
# firstCol: its header keeps firstRow's bottom single (firstCol nils it) and
# firstRow's right nil (firstCol would draw the inside column rule).
_COND_BORDER_PRIORITY: Final[tuple[TableCond, ...]] = (
    "firstRow",
    "lastRow",
    "firstCol",
    "lastCol",
    "nwCell",
    "neCell",
    "swCell",
    "seCell",
    "band2Vert",
    "band1Vert",
    "band2Horz",
    "band1Horz",
    "wholeTable",
)


def _resolve_theme_run_props(r_pr: IRRunProps, theme: Theme | None) -> IRRunProps:
    """Fill concrete font/color slots on a conditional ``IRRunProps`` from ``theme``."""
    if theme is None:
        return r_pr
    updates: dict[str, Any] = {}
    if r_pr.font_ascii is None and r_pr.font_theme_ascii:
        resolved = theme_font(theme, r_pr.font_theme_ascii)
        if resolved:
            updates["font_ascii"] = resolved
    if r_pr.font_h_ansi is None and r_pr.font_theme_h_ansi:
        resolved = theme_font(theme, r_pr.font_theme_h_ansi)
        if resolved:
            updates["font_h_ansi"] = resolved
    if r_pr.font_cs is None and r_pr.font_theme_cs:
        resolved = theme_font(theme, r_pr.font_theme_cs)
        if resolved:
            updates["font_cs"] = resolved
    if r_pr.font_east_asia is None and r_pr.font_theme_east_asia:
        resolved = theme_font(theme, r_pr.font_theme_east_asia)
        if resolved:
            updates["font_east_asia"] = resolved
    if r_pr.color is None and r_pr.color_theme:
        base = theme_color(theme, r_pr.color_theme)
        if base:
            updates["color"] = apply_tint_shade(base, r_pr.color_theme_tint, r_pr.color_theme_shade)
    return replace(r_pr, **updates) if updates else r_pr


def build_table_styles(
    data: StylesData, theme: Theme | None = None
) -> dict[str, TableStyle] | None:
    """
    ALL defined table styles are carried over (not just used ones). Each
    ``w:tblStylePr`` conditional band maps to a TableCond; the whole-table base
    comes from the style's own rPr/pPr/tblBorders/tblShd.
    """
    include: dict[str, None] = {}
    for defn in data.styles.values():
        if defn.type == "table":
            include[defn.id] = None
    if not include:
        return None

    def cond_props(
        r_pr: IRRunProps,
        p_pr: IRParaProps,
        borders: IRBorders | None,
        shd: str | None,
    ) -> TableCondProps:
        cp: dict[str, Any] = {}
        char = map_char_patch(_resolve_theme_run_props(r_pr, theme))
        if char:
            cp["char"] = char
        para = map_para_patch(p_pr)
        if para:
            cp["para"] = para
        cb = cell_borders_from_ir(borders)
        if cb:
            cp["borders"] = cb
        if shd is not None:
            cp["shading"] = shd
        return TableCondProps(**cp)

    out: dict[str, TableStyle] = {}
    for sid in include:
        defn = data.styles[sid]
        conds: dict[TableCond, TableCondProps] = {
            "wholeTable": cond_props(defn.r_pr, defn.p_pr, defn.tbl_borders, defn.tbl_shd)
        }
        for cond, c in (defn.tbl_style_pr or {}).items():
            conds[cast(TableCond, cond)] = cond_props(c.r_pr, c.p_pr, c.borders, c.shd)
        kw: dict[str, Any] = {
            "id": sid,
            "name": defn.name if defn.name is not None else sid,
            "conds": conds,
        }
        if defn.based_on_id and defn.based_on_id in include:
            kw["based_on"] = defn.based_on_id
        if defn.row_band_size is not None:
            kw["row_band_size"] = defn.row_band_size
        if defn.col_band_size is not None:
            kw["col_band_size"] = defn.col_band_size
        out[sid] = TableStyle(**kw)
    return out
