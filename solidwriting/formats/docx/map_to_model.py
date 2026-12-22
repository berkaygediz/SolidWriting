# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map the DOCX intermediate records onto the document model."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, fields, replace
from functools import cmp_to_key
from typing import Any, Final, Literal, cast

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.math_ast import MathEquation
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.formats.docx.borders import (
    BorderSources,
    CellPosition,
    cell_borders_from_ir,
    merge_borders,
    para_borders_from_ir,
    resolve_cell_borders,
    run_border_from_ir,
    table_borders_from_ir,
)
from solidwriting.formats.docx.media import MediaStore
from solidwriting.formats.docx.numbering import EMPTY_NUMBERING, NumberingData
from solidwriting.formats.docx.styles import (
    ResolvedTableStyle,
    StyleResolver,
    StylesData,
    TblCondDef,
)
from solidwriting.formats.docx.types import (
    IRBlock,
    IRBorders,
    IRColumns,
    IRDocGrid,
    IRInlineBreak,
    IRInlineImage,
    IRInlineShape,
    IRLineNumbering,
    IRListDefinition,
    IRListLevel,
    IRPageBorders,
    IRParagraph,
    IRParaListRef,
    IRParaProps,
    IRPreferredWidthAbs,
    IRPreferredWidthPct,
    IRRunProps,
    IRSdtProps,
    IRSection,
    IRShapeChild,
    IRShapeFillNone,
    IRShapeFillSolid,
    IRShapeStrokeNone,
    IRTable,
    IRTableCell,
    RevisionMarker,
    WarningSink,
)
from solidwriting.formats.docx.units import (
    TwipsBox,
    emu_to_px,
    half_points_to_px,
    margin_twips_to_px,
    round2,
    round4,
    twips_to_px,
)
from solidwriting.model.document import (
    AUTO_PARA_SPACING_PX,
    SOFT_LINE_BREAK,
    Block,
    BookmarkRange,
    CellMargin,
    CellPreferredWidth,
    CharStyle,
    ColumnEntry,
    ColumnsSpec,
    CombineBrackets,
    DocGrid,
    DrawingId,
    EastAsianLayout,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    InlineImage,
    LineNumbering,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    RevisionDef,
    RowHeight,
    RowProps,
    Run,
    RunLang,
    SectionBreak,
    SectionBreakType,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeFill,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePreset,
    ShapeStroke,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
    SymbolGlyph,
    TableBlock,
    TableBorders,
    TableCell,
    TableCondOverrides,
    TableFloat,
    TablePreferredWidth,
    TableRow,
    TabStop,
    UnderlineStyle,
)
from solidwriting.model.highlight import HIGHLIGHT_HEX
from solidwriting.model.lists import ListDefinition, ListLevel, ListNumberFormat
from solidwriting.model.missing import MISSING, MissingType
from solidwriting.model.note_numbering import (
    KNOWN_NUM_FORMATS,
    NoteNumberFormat,
    absolute_note_number,
    format_note_number,
)
from solidwriting.model.ops import normalize_runs
from solidwriting.model.ordered_mapping import ordered_keys
from solidwriting.model.position import DocPosition
from solidwriting.model.sdt import SdtListItem, SdtProps, SdtSymbol
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, add_default_gallery
from solidwriting.model.table_styles import (
    TableCond,
    TableCondProps,
    TableStyle,
    active_cond_types,
    cell_cond_flags,
    effective_cell_props,
    resolve_table_style,
)

__all__ = [
    "LinkResolver",
    "Mapper",
    "NoteRef",
    "RefPgSize",
    "RefSectionOwn",
    "TocFieldRef",
    "build_list_definition",
    "build_stylesheet",
    "build_table_styles",
    "create_mapper",
    "map_sdts",
]

PAGE_BORDER_STYLES: Final[frozenset[str]] = frozenset(
    {"single", "double", "dashed", "dotted", "thick", "none"}
)

def _preferred_width(
    w: IRPreferredWidthAbs | IRPreferredWidthPct | None,
) -> TablePreferredWidth | None:
    if w is None:
        return None
    if isinstance(w, IRPreferredWidthAbs):
        return TablePreferredWidth(type="px", value=round2(twips_to_px(w.twips)))
    # 0..1 fraction in IR (w:w is fiftieths of a percent on the source);
    # TablePreferredWidth wants 0..100 percent.
    return TablePreferredWidth(type="pct", value=round2(w.frac * 100))


# Fallbacks for properties NOTHING specifies (no docDefaults, no style, no
# direct formatting). These mirror what Word itself renders for a bare
# document - single line spacing, no space after, Times New Roman 12pt -
# NOT the editor's native defaults: an imported page must look like it did
# in Word, even where the file is silent.
DEFAULT_CHAR: Final[CharStyle] = CharStyle(
    font_family="Times New Roman, serif",
    font_size_px=16.0,  # 12pt
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)

# Size used when a document DOES carry style definitions but no w:sz
# resolves anywhere in the cascade (docDefaults -> basedOn chain ->
# character style -> direct run props): Word renders 10pt there, not the
# 12pt above. w:szCs does not apply to Latin runs. Measured via Word COM on
# the corpus files whose styles carry only w:szCs or nothing at all (cs02,
# os, schema sample), every body run reports Font.Size 10 while our import fell
# through to 12pt and laid out 20% too much text per page. 13.33 is
# round2(half_points_to_px(20)), so it lands exactly where an explicit
# w:sz="20" would. A document with no style definitions at all keeps
# DEFAULT_CHAR: measured the same way on a stripped styles.xml, Word falls
# back to its own template default (Aptos 12pt) there, not to 10pt.
WORD_UNSPECIFIED_SIZE_PX: Final[float] = 13.33  # 10pt
DEFAULT_PARA: Final[ParaStyle] = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

_DEFAULT_CHAR_FIELDS: Final[dict[str, Any]] = {
    f.name: getattr(DEFAULT_CHAR, f.name) for f in fields(DEFAULT_CHAR)
}
_DEFAULT_PARA_FIELDS: Final[dict[str, Any]] = {
    f.name: getattr(DEFAULT_PARA, f.name) for f in fields(DEFAULT_PARA)
}

# Word's default cell margins (TableNormal): 0 top/bottom, 108 twips (~7.2px)
# left/right. The base each table's w:tblCellMar and each cell's w:tcMar
# override per side. Vertical is intentionally 0 - a single-line row is only as
# tall as its line, which is why a symmetric pad makes Word tables too tall.
WORD_CELL_MARGIN_TWIPS: Final[dict[str, float]] = {
    "top": 0.0,
    "right": 108.0,
    "bottom": 0.0,
    "left": 108.0,
}

# US Letter at 96dpi, 1in margins - matches sampleDoc.
DEFAULT_SECTION: Final[SectionProps] = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def _page_margins(margin_twips: TwipsBox) -> PageMargins:
    """``CellMargin`` fields; Python is nominal, so the declared model type is built
    here instead of leaking the IR ``TwipsBox`` into the model."""
    m = margin_twips_to_px(margin_twips)
    return PageMargins(top=m.top, right=m.right, bottom=m.bottom, left=m.left)

KNOWN_PRESETS: Final[frozenset[str]] = frozenset(
    {
        "rect",
        "roundRect",
        "ellipse",
        "triangle",
        "diamond",
        "rightArrow",
        "leftArrow",
        "line",
        "pentagon",
        "hexagon",
        "star5",
        "parallelogram",
        "trapezoid",
        "upArrow",
        "downArrow",
    }
)
KNOWN_DASHES: Final[frozenset[str]] = frozenset({"solid", "dash", "dot", "dashDot", "lgDash"})

CHECKBOX_CHECKED_GLYPH: Final[str] = "\u2612"  # ☒
CHECKBOX_UNCHECKED_GLYPH: Final[str] = "\u2610"  # ☐
MATH_INLINE_GLYPH: Final[str] = "\uFFFC"  # �

LinkResolver = Callable[[str], str | None]


def _no_links(_rel_id: str) -> str | None:
    return None


NO_LINKS: Final[LinkResolver] = _no_links


# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RefPgSize:

    w: float
    h: float


@dataclass(frozen=True, slots=True)
class RefSectionOwn:

    line_numbering: IRLineNumbering | None = None
    page_number_start: int | None = None
    header_dist_twips: float | None = None
    footer_dist_twips: float | None = None


@dataclass(frozen=True, slots=True)
class NoteRef:

    docx_id: str
    note_id: str


@dataclass(frozen=True, slots=True)
class TocFieldRef:

    block_id: str
    instruction: str


@dataclass(frozen=True, slots=True)
class _BookmarkStart:

    name: str
    pos: DocPosition


@dataclass(frozen=True, slots=True)
class PlacedCell:
    """A model cell with its source IR (None for padding) and grid position -
    the border/shading pass needs the position; row spans make it non-trivial."""

    cell: TableCell
    ir: IRTableCell | None
    start_row: int
    start_col: int
    col_span: int


# ---------------------------------------------------------------------------
# Section geometry helpers (pure)


def ir_columns_to_model(c: IRColumns) -> ColumnsSpec:
    # OOXML default column gap is 720 twips (0.5") when w:space is absent.
    gap = 720.0 if c.space_twips is None else c.space_twips
    kw: dict[str, Any] = {"count": c.count, "gap_px": round2(twips_to_px(gap))}
    if c.sep:
        kw["sep"] = True
    if c.cols is not None and len(c.cols) == c.count:
        kw["cols"] = tuple(
            ColumnEntry(
                width_px=round2(twips_to_px(col.w_twips)),
                space_after_px=round2(twips_to_px(col.space_twips)),
            )
            for col in c.cols
        )
    return ColumnsSpec(**kw)


def ir_page_borders_to_model(b: IRPageBorders) -> PageBorders:

    def edge(e: Any) -> PageBorderEdge | None:
        if e is None:
            return None
        style = e.style if e.style in PAGE_BORDER_STYLES else "single"
        # ST_Border's w:sz range is 2..96 eighth-points (0.25..12pt).
        size_eighth_points = (
            min(96.0, max(2.0, e.sz)) if e.sz is not None else None
        )
        kw: dict[str, Any] = {
            "style": cast(Literal[
                "single", "double", "dashed", "dotted", "thick", "none"
            ], style),
            # w:sz is eighth-points
            "width_px": size_eighth_points / 6 if size_eighth_points is not None else 1.0,
            "color": "#000000" if (not e.color or e.color == "auto") else f"#{e.color}",
        }
        if e.space is not None:
            kw["space_px"] = round2((e.space * 96) / 72)  # w:space is points
        return PageBorderEdge(**kw)

    kw: dict[str, Any] = {
        "offset_from": cast(Literal["page", "text"], b.offset_from)
        if b.offset_from is not None
        else cast(Literal["page", "text"], "page"),
    }
    top = edge(b.top)
    if top:
        kw["top"] = top
    right = edge(b.right)
    if right:
        kw["right"] = right
    bottom = edge(b.bottom)
    if bottom:
        kw["bottom"] = bottom
    left = edge(b.left)
    if left:
        kw["left"] = left
    return PageBorders(**kw)


def ir_line_numbering_to_model(ln: IRLineNumbering) -> LineNumbering:
    kw: dict[str, Any] = {}
    if ln.count_by is not None:
        kw["count_by"] = ln.count_by
    if ln.start is not None:
        kw["start"] = ln.start
    if ln.restart is not None:
        kw["restart"] = ln.restart
    if ln.distance_twips is not None:
        kw["distance_px"] = round2(twips_to_px(ln.distance_twips))
    return LineNumbering(**kw)


def ir_doc_grid_to_model(g: IRDocGrid) -> DocGrid:
    """
    Pass-through: the IR and the model both keep twips (no unit conversion),
    so the values a file states round-trip exactly.
    """
    return DocGrid(
        type=g.type,
        line_pitch_twips=g.line_pitch_twips,
        char_space_twips=g.char_space_twips,
        present=g.present,
    )


def first_defined_shd(
    *layers: str | None | MissingType,
) -> str | None | MissingType:
    """
    Cell/table/table-style shading cascade pick: return the first
    layer that DEFINES shading - a fill string OR an explicit clear (``None``) -
    so a clear at a more-specific layer suppresses a fill inherited from a less
    specific one. ``MISSING`` means "this layer didn't touch shading" and is
    skipped.
    """
    for layer in layers:
        if layer is not MISSING:
            return layer
    return MISSING


# ---------------------------------------------------------------------------
# Lists (numbering.xml IR → model ListDefinition)


NUM_FORMAT_MAP: Final[dict[str, ListNumberFormat]] = {
    "decimal": "decimal",
    "decimalZero": "decimal",
    "lowerLetter": "lowerLetter",
    "upperLetter": "upperLetter",
    "lowerRoman": "lowerRoman",
    "upperRoman": "upperRoman",
    "bullet": "bullet",
}


def bullet_glyph(glyph: str) -> str:
    if len(glyph) != 1:
        return glyph  # already a real char, or multi-char marker
    code = ord(glyph)
    if code == 0xF0B7:  # Symbol (filled round bullet)
        return "\u2022"  # •
    if code == 0x00B7:  # middle dot
        return "\u2022"
    if code == 0xF0A7:  # Wingdings (filled square)
        return "\u25AA"  # ▪
    if code == 0x00A7:
        return "\u25AA"
    if code == 0xF06F:  # Wingdings (open square)
        return "\u25AB"  # ▫
    if code == 0xF0D8:  # Wingdings (arrowhead)
        return "\u2023"  # ‣
    if code == 0xF0FC:  # Wingdings (check)
        return "\u2714"  # ✔
    return glyph


def build_list_definition(ir: IRListDefinition) -> ListDefinition:
    levels = tuple(
        build_list_level(ir.levels[i] if i < len(ir.levels) else None, i) for i in range(9)
    )
    return ListDefinition(
        id=ir.id,
        levels=levels,
        style_link=ir.style_link,
        num_style_link=ir.num_style_link,
        counter_group=ir.counter_group,
        base_levels=(
            tuple(build_list_level(ir.base_levels[i] if i < len(ir.base_levels) else None, i)
                  for i in range(9))
            if ir.base_levels is not None else None
        ),
        start_overrides=ir.start_overrides,
    )


def build_list_level(ir: IRListLevel | None, i: int) -> ListLevel:
    if ir is None:
        # Hole in the definition - synthesize a sane decimal level so the engine's
        # levels[level] lookup always finds an entry.
        return ListLevel(
            format="decimal",
            text=f"%{i + 1}.",
            indent_left_px=24 + i * 24,
            hanging_px=18,
            start=1,
        )
    mapped = NUM_FORMAT_MAP.get(ir.format)
    format_: ListNumberFormat = (
        mapped if mapped is not None else ("bullet" if ir.format == "none" else "decimal")
    )
    # A level that carries no w:ind contributes no indent of its own: Word falls
    # back to the paragraph's own indent and to nothing else, so inventing a
    # per-level step here pushed every heading 24-96px deeper than Word draws it.
    # With both of these at zero the number simply occupies the text area and
    # the engine's marker-overhang rule pushes the first line clear of it.
    indent_left = (
        round2(twips_to_px(ir.indent_left_twips))
        if ir.indent_left_twips is not None
        else 0.0
    )
    hanging = round2(twips_to_px(ir.hanging_twips)) if ir.hanging_twips is not None else 0.0
    kw: dict[str, Any] = {
        "format": format_,
        "text": "" if format_ == "bullet" else ir.lvl_text,
        "indent_left_px": indent_left,
        "hanging_px": hanging,
        "start": ir.start,
    }
    if ir.suffix in ("tab", "space", "nothing"):
        kw["suffix"] = ir.suffix
    if ir.restart is not None:
        kw["restart_after_level"] = ir.restart
    if ir.is_legal:
        kw["legal_view"] = True
    if ir.jc is not None:
        kw["jc"] = ir.jc
    if format_ == "bullet":
        kw["bullet_char"] = "" if ir.format == "none" else bullet_glyph(ir.lvl_text)
    if ir.marker_run_props:
        marker = map_char_patch(ir.marker_run_props)
        if marker:
            kw["marker_style"] = marker
    return ListLevel(**kw)


# Intentionally NOT the inverse of the exporter's TAB_VAL/TAB_LEADER - do not merge.
TAB_ALIGN: Final[dict[str, str]] = {
    "left": "left",
    "start": "left",
    "num": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "decimal": "decimal",
}
TAB_LEADER: Final[dict[str, str]] = {
    "dot": "dot",
    "middleDot": "dot",
    "hyphen": "dash",
    "underscore": "underscore",
}


def map_tab_stops(raw: Sequence[Any]) -> tuple[TabStop, ...]:
    stops: list[TabStop] = []
    for t in raw:
        # An explicit clear is a position-only "remove" marker.
        if t.val == "clear":
            stops.append(TabStop(pos_px=round2(twips_to_px(t.pos_twips)), cleared=True))
            continue
        kw: dict[str, Any] = {"pos_px": round2(twips_to_px(t.pos_twips))}
        align = TAB_ALIGN.get(t.val) if t.val else None
        if align and align != "left":
            kw["align"] = cast(Literal["left", "center", "right", "decimal"], align)
        leader = TAB_LEADER.get(t.leader) if t.leader else None
        if leader:
            kw["leader"] = cast(Literal["none", "dot", "dash", "underscore"], leader)
        stops.append(TabStop(**kw))
    stops.sort(key=lambda s: s.pos_px)
    return tuple(stops)


def column_fractions(widths_twips: Sequence[float] | None, width: int) -> tuple[float, ...]:
    if (
        widths_twips is not None
        and len(widths_twips) == width
        and sum(widths_twips) > 0
    ):
        total = sum(widths_twips)
        fractions = [round4(w / total) for w in widths_twips]
    else:
        fractions = [round4(1 / width) for _ in range(width)]
    fractions[-1] = round4(1 - sum(fractions[:-1]))
    return tuple(fractions)


# ---------------------------------------------------------------------------
# Style mapping (pure)


def apply_run_props(style: dict[str, Any], props: IRRunProps) -> None:
    """
    Writes the CONCRETE model fields of a partial ``CharStyle`` dict; the full
    mapper layers it on top of :data:`_DEFAULT_CHAR_FIELDS`, the patch mapper
    starts from ``{}``.
    """
    # The format revision is already a serialized subtree - no conversion.
    if props.run_change_xml is not None:
        style["run_change_xml"] = props.run_change_xml
    # ascii is the Latin slot the model lays out; hAnsi is its high-ANSI twin (used
    # when ascii is absent). cs/eastAsia are preserved for round-trip only, and only
    # when they name a DISTINCT face: Word writes w:cs (and often w:eastAsia) equal to
    # w:ascii for plain Latin runs, which carries no extra information.
    latin_font = props.font_ascii if props.font_ascii is not None else props.font_h_ansi
    if props.font_ascii:
        style["font_family"] = f"{props.font_ascii}, serif"
    elif props.font_h_ansi:
        style["font_family"] = f"{props.font_h_ansi}, serif"
    if props.font_cs and props.font_cs != latin_font:
        style["font_family_complex_script"] = f"{props.font_cs}, serif"
    if props.font_east_asia and props.font_east_asia != latin_font:
        style["font_family_east_asia"] = f"{props.font_east_asia}, serif"
    if props.letter_spacing_twips is not None:
        style["letter_spacing_px"] = round2(twips_to_px(props.letter_spacing_twips))
    if props.size_half_points is not None:
        style["font_size_px"] = round2(half_points_to_px(props.size_half_points))
    if props.sz_cs_half_points is not None and (
        props.size_half_points is None
        or props.sz_cs_half_points != props.size_half_points
    ):
        # Keep only a DISTINCT complex-script size; equal-to-Latin is noise.
        style["font_size_cs_px"] = round2(half_points_to_px(props.sz_cs_half_points))
    if props.b_cs is not None:
        style["bold_cs"] = props.b_cs
    if props.i_cs is not None:
        style["italic_cs"] = props.i_cs
    if props.bold is not None:
        style["bold"] = props.bold
    if props.italic is not None:
        style["italic"] = props.italic
    if props.underline is not None:
        style["underline"] = props.underline
    if props.underline:
        us = map_underline_style(props.underline_style) if props.underline_style else None
        if us:
            style["underline_style"] = us
        if props.underline_color and props.underline_color != "auto":
            style["underline_color"] = f"#{props.underline_color.lower()}"
    if props.strikethrough is not None:
        style["strikethrough"] = props.strikethrough
    if props.color and props.color != "auto":
        style["color"] = f"#{props.color.lower()}"
    # Tri-state: None = explicit "No Color" clear of an inherited
    # char-style highlight → marker (omitting highlightColor); name → resolved hex.
    if props.highlight is None:
        style["highlight_cleared"] = True
    elif isinstance(props.highlight, str) and props.highlight:
        hex_value = HIGHLIGHT_HEX.get(props.highlight)
        if hex_value:
            style["highlight_color"] = hex_value
    if props.vert_align == "superscript":
        style["vertical_align"] = "super"
    elif props.vert_align == "subscript":
        style["vertical_align"] = "sub"
    if props.vanish:
        style["hidden"] = True  # preserved, never displayed (see CharStyle.hidden)
    if props.no_proof is not None:
        style["no_proof"] = props.no_proof
    if props.web_hidden is not None:
        style["web_hidden"] = props.web_hidden
    if props.caps is not None:
        style["caps"] = props.caps  # w:caps - all-caps display
    if props.small_caps is not None:
        style["small_caps"] = props.small_caps
    if props.rtl is not None:
        style["rtl"] = props.rtl  # explicit w:rtl="0" clears inherited RTL
    if props.double_strikethrough is not None:
        style["double_strikethrough"] = props.double_strikethrough
    if props.position_half_points is not None:
        style["position_px"] = round2(half_points_to_px(props.position_half_points))
    if props.kerning_half_points is not None:
        style["kerning_min_px"] = round2(half_points_to_px(props.kerning_half_points))
    if props.width_scale_pct is not None:
        style["width_scale_pct"] = props.width_scale_pct
    if props.emphasis_mark:
        em = map_emphasis_mark(props.emphasis_mark)
        if em:
            style["emphasis_mark"] = em
    if props.outline is not None:
        style["outline"] = props.outline
    if props.shadow is not None:
        style["shadow"] = props.shadow
    if props.emboss is not None:
        style["emboss"] = props.emboss
    if props.imprint is not None:
        style["imprint"] = props.imprint
    if props.snap_to_grid is not None:
        style["snap_to_grid"] = props.snap_to_grid
    if props.lang:
        style["lang"] = RunLang(
            val=props.lang.val, east_asia=props.lang.east_asia, bidi=props.lang.bidi
        )
    if props.east_asian_layout is not None:
        # combine_brackets is already validated against the ST enum at decode time.
        style["east_asian_layout"] = EastAsianLayout(
            id=props.east_asian_layout.id,
            combine=props.east_asian_layout.combine,
            combine_brackets=cast(CombineBrackets | None, props.east_asian_layout.combine_brackets),
            vert=props.east_asian_layout.vert,
            vert_compress=props.east_asian_layout.vert_compress,
        )
    if props.run_border:
        border = run_border_from_ir(props.run_border)
        if border:
            style["run_border"] = border
    if props.fit_text_twips is not None and props.fit_text_twips > 0:
        style["fit_text_px"] = round2(twips_to_px(props.fit_text_twips))
    if props.symbol:
        # Symbol glyph (w:sym): keep the marker for round-trip AND set the font so the
        # decoded code point paints in the symbol face (e.g. Wingdings), not body text.
        style["symbol"] = SymbolGlyph(font=props.symbol.font, char=props.symbol.char)
        style["font_family"] = f"{props.symbol.font}, sans-serif"


UNDERLINE_STYLE_MAP: Final[dict[str, UnderlineStyle]] = {
    "double": "double",
    "thick": "thick",
    "dotted": "dotted",
    "dottedHeavy": "dotted",
    "dash": "dash",
    "dashedHeavy": "dash",
    "dashLong": "dash",
    "dashLongHeavy": "dash",
    "dotDash": "dotDash",
    "dashDotHeavy": "dotDash",
    "dotDotDash": "dotDotDash",
    "dashDotDotHeavy": "dotDotDash",
    "wave": "wave",
    "wavyHeavy": "wave",
    "wavyDouble": "wave",
}


def map_underline_style(raw: str) -> UnderlineStyle | None:
    return UNDERLINE_STYLE_MAP.get(raw)


EMPHASIS_MARK_MAP: Final[dict[str, str]] = {
    "dot": "dot",
    "comma": "comma",
    "circle": "circle",
    "underDot": "underDot",
}


def map_emphasis_mark(raw: str) -> str | None:
    return EMPHASIS_MARK_MAP.get(raw)


def apply_para_props(out: dict[str, Any], props: IRParaProps) -> None:
    """
    The full mapper layers defaults + its three extra fields
    (pageBreakBefore/outlineLevel/namedStyle) on top.
    """
    if props.align:
        out["align"] = props.align
    if props.direction:
        out["direction"] = props.direction
    if props.line_height is not None:
        out["line_height"] = round2(props.line_height)
    # "auto" carries a multiplier and clears any fixed rule; exact/atLeast set one.
    if props.line_rule == "exact" or props.line_rule == "atLeast":
        out["line_rule"] = props.line_rule
        if props.line_exact_twips is not None:
            out["line_height_px"] = round2(twips_to_px(props.line_exact_twips))
    if props.space_before_twips is not None:
        out["space_before_px"] = round2(twips_to_px(props.space_before_twips))
    if props.space_after_twips is not None:
        out["space_after_px"] = round2(twips_to_px(props.space_after_twips))
    # Auto-spacing: bake a concrete approximation into the px field
    # (Word ignores the explicit value when autospacing is on) and keep the flag
    # for export. A per-context auto value and automatic margin collapsing are not
    # reproduced.
    if props.space_before_auto is not None:
        out["space_before_auto"] = props.space_before_auto
        if props.space_before_auto:
            out["space_before_px"] = AUTO_PARA_SPACING_PX
    if props.space_after_auto is not None:
        out["space_after_auto"] = props.space_after_auto
        if props.space_after_auto:
            out["space_after_px"] = AUTO_PARA_SPACING_PX
    if props.indent_left_twips is not None:
        out["indent_left_px"] = round2(twips_to_px(props.indent_left_twips))
    if props.indent_right_twips is not None:
        out["indent_right_px"] = round2(twips_to_px(props.indent_right_twips))
    if props.indent_first_line_twips is not None:
        out["indent_first_line_px"] = round2(twips_to_px(props.indent_first_line_twips))
    if props.keep_with_next:
        out["keep_with_next"] = True
    if props.keep_lines_together:
        out["keep_lines_together"] = True
    # Keep explicit false (w:contextualSpacing w:val="0") so a paragraph/style can
    # clear an inherited `true` through the cascade.
    if props.contextual_spacing is not None:
        out["contextual_spacing"] = props.contextual_spacing
    if props.tab_stops:
        out["tab_stops"] = map_tab_stops(props.tab_stops)
    pb = para_borders_from_ir(props.borders)
    # Tri-state: real edges → borders; a w:pBdr present with no drawable
    # edge (empty / all-nil) → an explicit clear marker so export re-emits the empty
    # w:pBdr against a bordered named style instead of the style's box returning.
    if pb:
        out["borders"] = pb
    elif props.borders_specified:
        out["borders_cleared"] = True
    # w:shd tri-state: a ``None`` resolved fill is an explicit clear -
    # record the marker and omit `shading` so the export can re-emit
    # ``<w:shd w:val="clear" w:fill="auto"/>`` against a named style that carries a
    # fill. A concrete fill maps to `shading` as before.
    if props.shd is None:
        out["shading_cleared"] = True
    elif props.shd is not MISSING:
        out["shading"] = props.shd
    map_minor_para_props(props, out)


def map_minor_para_props(props: IRParaProps, out: dict[str, Any]) -> None:
    """
    Each is a direct passthrough (no unit conversion).
    """
    # The format revision is already a serialized subtree - no conversion.
    if props.para_change_xml is not None:
        out["para_change_xml"] = props.para_change_xml
    if props.widow_control is not None:
        out["widow_control"] = props.widow_control
    if props.suppress_line_numbers is not None:
        out["suppress_line_numbers"] = props.suppress_line_numbers
    if props.text_alignment is not None:
        out["text_alignment"] = props.text_alignment
    if props.mirror_indents is not None:
        out["mirror_indents"] = props.mirror_indents
    if props.adjust_right_ind is not None:
        out["adjust_right_ind"] = props.adjust_right_ind
    # Unmodeled CJK / hyphenation toggles - round-trip-only, no layout effect.
    if props.snap_to_grid is not None:
        out["snap_to_grid"] = props.snap_to_grid
    if props.suppress_auto_hyphens is not None:
        out["suppress_auto_hyphens"] = props.suppress_auto_hyphens
    if props.kinsoku is not None:
        out["kinsoku"] = props.kinsoku
    if props.overflow_punct is not None:
        out["overflow_punct"] = props.overflow_punct
    if props.word_wrap is not None:
        out["word_wrap"] = props.word_wrap
    if props.top_line_punct is not None:
        out["top_line_punct"] = props.top_line_punct
    if props.auto_space_de is not None:
        out["auto_space_de"] = props.auto_space_de
    if props.auto_space_dn is not None:
        out["auto_space_dn"] = props.auto_space_dn


def map_char_style(
    props: IRRunProps, *, unsized_size_px: float | None = None
) -> CharStyle:
    style = dict(_DEFAULT_CHAR_FIELDS)
    apply_run_props(style, props)
    if unsized_size_px is not None and props.size_half_points is None:
        style["font_size_px"] = unsized_size_px
    return CharStyle(**style)


def _clone_para_style(style: ParaStyle) -> ParaStyle:
    """Fast field-wise copy of a ParaStyle (skips ``__init__`` re-validation).

    ``dataclasses.replace()`` re-runs the generated ``__init__`` with ~40 kwargs
    per call (~26us measured on schema sample); ParaStyle is frozen+slots with NO
    ``__post_init__``, so a slot walk yields an identical instance for a
    fraction of the cost.
    """
    out = object.__new__(ParaStyle)
    set_ = object.__setattr__
    get_ = getattr
    for name in ParaStyle.__slots__:
        set_(out, name, get_(style, name))
    return out


def map_para_style(props: IRParaProps) -> ParaStyle:
    style = dict(_DEFAULT_PARA_FIELDS)
    apply_para_props(style, props)
    if props.page_break_before:
        style["page_break_before"] = True
    if props.outline_level is not None:
        style["outline_level"] = props.outline_level
    if props.style_id:
        style["named_style"] = props.style_id
    return ParaStyle(**style)


def map_char_patch(props: IRRunProps) -> dict[str, Any]:
    out: dict[str, Any] = {}
    apply_run_props(out, props)
    return out


def map_para_patch(props: IRParaProps) -> dict[str, Any]:
    out: dict[str, Any] = {}
    apply_para_props(out, props)
    return out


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
    before it's applied to any content - matching Word, which keeps style
    definitions regardless of use. Display names come from ``w:name``.

    A file that marks no style ``w:qFormat`` (LibreOffice) also gets the usual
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
    # A producer that never writes w:qFormat (LibreOffice) still gets Word's
    # usual gallery. A file that marks even one
    # gallery style knows what its gallery is, so it is left alone.
    if not any(s.quick for s in styles):
        sheet = add_default_gallery(sheet)
        # Re-sort so the first import lands in the same order a re-import
        # produces - the appended gallery would otherwise sit after the file's
        # own styles only on the way in.
        sheet = replace(sheet, styles=tuple(sorted(sheet.styles, key=cmp_to_key(_cmp))))
    return sheet


# Word's conditional-border priority, HIGH -> LOW. First definition wins, so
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


def build_table_styles(data: StylesData) -> dict[str, TableStyle] | None:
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
        char = map_char_patch(r_pr)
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


# ---------------------------------------------------------------------------
# The mapper


class Mapper:
    """
    One mapper walks every story of one document (body, header/footer bands,
    footnote/endnote bodies, shape text boxes) so ids, list definitions,
    bookmark ranges and note numbering stay consistent across them.
    """

    __slots__ = (
        "_base_char_cache",
        "_bookmark_ends",
        "_bookmark_starts",
        "_comment_ends",
        "_comment_starts",
        "_document_char",
        "_document_para",
        "_endnote_num",
        "_endnote_numbering",
        "_endnote_order",
        "_effective_cache",
        "_extra_char_cache",
        "_footnote_num",
        "_footnote_numbering",
        "_footnote_order",
        "_mid_section_bands",
        "_heading_cache",
        "_mark_char_cache",
        "_model_table_styles",
        "_next_n",
        "_numbering",
        "_para_style_cache",
        "_ref_pg_size",
        "_ref_section_own",
        "_revision_ends",
        "_revision_meta",
        "_revision_starts",
        "_resolver",
        "_sdts",
        "_style_data",
        "_table_style",
        "_toc_anchor",
        "_unsized_size_px",
        "_used_lists",
        "_warnings",
    )

    def __init__(
        self,
        warnings: WarningSink,
        resolver: StyleResolver,
        sdts: dict[str, IRSdtProps],
        numbering: NumberingData,
        table_style: Callable[[str], ResolvedTableStyle],
        ref_pg_size: RefPgSize | None,
        ref_section_own: RefSectionOwn | None,
        has_style_definitions: bool = False,
        table_styles: dict[str, TableStyle] | None = None,
        style_data: StylesData | None = None,
        note_numbering: tuple[NoteNumberFormat, NoteNumberFormat] | None = None,
    ) -> None:
        self._warnings = warnings
        # Document-global note numbering (footnotes, endnotes): the first
        # declaring section wins. The raw token of an unknown numFmt is kept
        # so the import can warn once; the marker glyph falls back to decimal.
        self._footnote_numbering, self._endnote_numbering = (
            note_numbering
            if note_numbering is not None
            else (NoteNumberFormat(), NoteNumberFormat())
        )
        for _kind, _cfg in (
            ("footnote", self._footnote_numbering),
            ("endnote", self._endnote_numbering),
        ):
            _raw = _cfg.num_fmt
            if _raw is not None and _raw not in KNOWN_NUM_FORMATS:
                self._warnings.add(
                    "notes-numfmt-unknown",
                    f'The imported {_kind} number format "{_raw}" is not one'
                    f" solidwriting models; the {_kind}s use decimal numbering.",
                )
        self._resolver = resolver
        self._sdts = sdts
        self._numbering = numbering
        self._table_style = table_style
        # Model table styles (Document.table_styles) - table cells borrow
        # conditional shading (firstRow / band cells) from their style while
        # mapping; None for callers that map without a stylesheet.
        self._model_table_styles = table_styles
        # The raw stylesheet (w:tblStylePr borders keep an explicit
        # w:val="nil" cancel, which the model CellBorders view drops) - the
        # conditional border cascade merges from these IR defs.
        self._style_data = style_data
        self._ref_pg_size = ref_pg_size
        self._ref_section_own = ref_section_own
        # Size a run with no resolvable w:sz takes, when the document carries
        # style definitions at all (Word: 10pt). None keeps DEFAULT_CHAR's
        # 12pt, which is what Word renders when the file defines no styles.
        self._unsized_size_px: float | None = (
            WORD_UNSPECIFIED_SIZE_PX if has_style_definitions else None
        )
        # Memo for the common run style: resolved props -> concrete CharStyle.
        # resolver.run returns the SAME object for identical inputs (96.9% hit),
        # so keying on object identity (id + strong ref held by the tuple) is
        # safe from id-reuse and costs a dict lookup instead of dict-copy +
        # ~30 conditional writes + CharStyle(**kwargs) per run.
        self._base_char_cache: dict[int, tuple[IRRunProps, CharStyle]] = {}
        # Memo for the paragraph's mapped ParaStyle + list level indent, keyed
        # on (in_cell, id(raw IRParaProps)) so a hit skips the resolver call
        # entirely - its deep value hash measured own 3.8µs/call (own 0.073s
        # on schema sample) - as well as the dict-copy + apply_para_props +
        # ParaStyle(**kwargs) build. schema sample repeats just 881 distinct input
        # objects across 19,330 paragraphs (95.4% id-repeat). Tuple = (input
        # strong ref keeping the id unique, style, indent); the shared
        # instances are cloned at every cross-paragraph mutation site.
        self._para_style_cache: dict[
            tuple[bool, str | None, int], tuple[IRParaProps, ParaStyle, float]
        ] = {}
        # Memo for the paragraph-mark CharStyle, keyed exactly like the
        # resolver's own cache ((style_id, direct) BY VALUE): schema sample repeats the
        # same paragraph-mark formatting for almost every paragraph (only 42
        # distinct resolved props across 19,330 calls), so the hit path skips
        # the IRRunProps() default construction, the resolver round-trip and a
        # full map_char_style CharStyle build. Keys hold the strong refs; the
        # CharStyle is frozen, so the shared instance is read-only.
        self._mark_char_cache: dict[
            tuple[str | None, IRRunProps | None], CharStyle
        ] = {}
        # Memo for resolver.run: skip the resolver's deep value-hash + dict
        # probe entirely. The decode memos (props.py) hand out SHARED
        # IRRunProps instances, so schema sample's 81,853 calls hit only 6,079
        # distinct (style_id, id(direct)) pairs (92.6% id-repeat). The tuple
        # holds the strong ref on `direct` (keeps its id unique); the hit
        # path re-checks identity; values are (direct, effective).
        self._effective_cache: dict[
            tuple[str | None, int], tuple[IRRunProps, IRRunProps]
        ] = {}
        # Memo for the slow half of _map_run (runs carrying per-run extras:
        # links, footnotes, sdt, fields, rStyle). Part3 repeats the same
        # extras over ~36k slow calls, so a hit skips dict-copy + ~30
        # conditional writes + CharStyle(**kwargs). Key carries id(eff) (the
        # tuple holds the strong ref) plus every extra that shapes the style;
        # values are (eff, style) so the hit path re-checks identity.
        self._extra_char_cache: dict[
            tuple[int, tuple[str, ...] | None, str | None, str | None, bool],
            tuple[IRRunProps, CharStyle],
        ] = {}
        # Memo for the heading-label check: schema sample calls resolver.is_heading
        # 18,540 times with only 34 distinct style ids (99.8% repeat), and each
        # call walks the style chain + runs regex label checks (measured ~50ms
        # real on schema sample) - one dict lookup skips it. Stylesheet state is static
        # after load, so the bool is a pure function of the id (bounded by the
        # styledesign's style count - no cap needed).
        self._heading_cache: dict[str | None, bool] = {}
        # Import-distinct id prefix: commands mint `n…`, sample documents `b…`.
        self._next_n = 0
        # Bookmark markers resolved to model positions, keyed by w:id; paired into
        # ranges in bookmarks(). Start carries the name; end may live in a later block.
        self._bookmark_starts: dict[str, _BookmarkStart] = {}
        self._bookmark_ends: dict[str, DocPosition] = {}
        # Comment range markers resolved the very same way, keyed by the OOXML
        # w:id; paired in comment_ranges(). An end may live in a later block.
        self._comment_starts: dict[str, DocPosition] = {}
        self._comment_ends: dict[str, DocPosition] = {}
        # Tracked changes: the start (or the single point marker a deletion
        # produces) carries author/date/text, paired into RevisionDef records
        # in revisions(). An end may live in a later block.
        self._revision_meta: dict[str, RevisionMarker] = {}
        self._revision_starts: dict[str, DocPosition] = {}
        self._revision_ends: dict[str, DocPosition] = {}
        # Footnote/endnote markers numbered sequentially in document order
        # (docx id → marker text), matching the editor's renumber convention;
        # the glyph comes from the document's effective w:footnotePr/w:endnotePr.
        self._footnote_num: dict[str, str] = {}
        self._footnote_order: list[str] = []
        self._mid_section_bands: list[tuple[SectionPatch, Any, Any, bool]] = []
        self._endnote_num: dict[str, str] = {}
        self._endnote_order: list[str] = []
        # Model list definitions, built lazily as numIds are referenced during the
        # body walk; lists() then realizes any remaining DEFINED-but-unused ones so
        # authored list styles survive a round-trip before being applied.
        self._used_lists: dict[str, ListDefinition] = {}
        # The first TOC field's anchor (block id + instruction), captured as blocks
        # are mapped (a paragraph may split into several blocks).
        self._toc_anchor: TocFieldRef | None = None
        # What a run with no formatting at all resolves to in THIS document
        # (docDefaults + default paragraph style) - empty paragraphs and padded
        # table cells must carry the document's defaults, not the editor's.
        # Their font height still occupies a line box, so the size matters.
        self._document_char = map_char_style(
            resolver.run(None, IRRunProps()), unsized_size_px=self._unsized_size_px
        )
        self._document_para = map_para_style(resolver.para(IRParaProps()))

    # --- id / numbering bookkeeping -----------------------------------------

    def _id(self) -> str:
        value = f"i{self._next_n}"
        self._next_n += 1
        return value

    def _footnote_number(self, docx_id: str) -> str:
        num = self._footnote_num.get(docx_id)
        if num is None:
            num = format_note_number(
                absolute_note_number(len(self._footnote_num) + 1, self._footnote_numbering),
                self._footnote_numbering.num_fmt,
            )
            self._footnote_num[docx_id] = num
            self._footnote_order.append(docx_id)
        return num

    def _endnote_number(self, docx_id: str) -> str:
        num = self._endnote_num.get(docx_id)
        if num is None:
            num = format_note_number(
                absolute_note_number(len(self._endnote_num) + 1, self._endnote_numbering),
                self._endnote_numbering.num_fmt,
            )
            self._endnote_num[docx_id] = num
            self._endnote_order.append(docx_id)
        return num

    def _list_def_for(self, num_id: str) -> ListDefinition | None:
        cached = self._used_lists.get(num_id)
        if cached is not None:
            return cached
        ir = self._numbering.get(num_id)
        if ir is None:
            return None
        defn = build_list_definition(ir)
        self._used_lists[num_id] = defn
        return defn

    def empty_paragraph(self) -> Paragraph:
        return Paragraph(
            id=self._id(),
            revision=0,
            runs=(Run(text="", style=replace(self._document_char)),),
            style=replace(self._document_para),
        )

    def _apply_list_membership(
        self, style: ParaStyle, ref: IRParaListRef | None | MissingType
    ) -> float:
        """The engine ADDS the list level's indent to the paragraph's own, so subtract the level
        indent here to avoid
        double-counting; the marker hang is handled by the level's hangingPx, so
        zero the paragraph's first-line indent. Returns the level indent (px) so
        soft-break continuation lines - which drop list membership - can restore
        it and stay aligned under the item."""
        # Tri-state: None = explicit numId=0 removal (opt out of an
        # inherited style list) - record the marker so export re-emits it; MISSING =
        # simply not in a list (inherit).
        if ref is None:
            object.__setattr__(style, "list_cleared", True)
            return 0.0
        if not isinstance(ref, IRParaListRef):
            # MISSING: simply not in a list (inherit).
            return 0.0
        if not ref.num_id:
            # A level with no series named anywhere up the chain: Word lets the
            # basedOn ancestors supply the numId, so an empty id that survives
            # to here means no numId was ever declared. Not a broken reference,
            # so no "list-missing" warning - just no list.
            return 0.0
        defn = self._list_def_for(ref.num_id)
        if defn is None:
            self._warnings.add(
                "list-missing",
                "A list reference had no matching definition — markers were dropped.",
            )
            return 0.0
        object.__setattr__(
            style,
            "list",
            ParaListRef(
                list_id=ref.num_id,
                level=ref.level,
                numbering_change_xml=ref.numbering_change_xml,
            ),
        )
        lvl = (
            defn.levels[min(ref.level, len(defn.levels) - 1)] if defn.levels else None
        )
        level_indent_px = lvl.indent_left_px if lvl is not None else 0.0
        object.__setattr__(
            style,
            "indent_left_px",
            max(0.0, round2(style.indent_left_px - level_indent_px)),
        )
        object.__setattr__(style, "indent_first_line_px", 0.0)
        return level_indent_px

    def _para_style_for(
        self, ir_props: IRParaProps, in_cell: bool, table_style_id: str | None = None
    ) -> tuple[ParaStyle, float]:
        """Paragraph props -> its mapped ParaStyle + list level indent.

        The resolver call, the style mapping and the list-membership pass all
        depend only on ``ir_props`` (plus mapper state fixed before mapping
        starts), so one id-keyed dict lookup skips the resolver's deep value
        hash and the whole style build: schema sample repeats 881 distinct inputs
        across 19,330 paragraphs (95.4%). The tuple holds the strong ref that
        keeps the id unique; the hit path re-checks identity. The shared
        instances are cloned at every cross-paragraph mutation site, exactly
        as they already did for within-paragraph sharing.
        """
        key = (in_cell, table_style_id, id(ir_props))
        hit = self._para_style_cache.get(key)
        if hit is not None and hit[0] is ir_props:
            # hit[0] is the strong ref on `ir_props` that keeps its id unique.
            return hit[1], hit[2]
        eff = (
            self._resolver.para_in_cell(ir_props, table_style_id)
            if in_cell
            else self._resolver.para(ir_props)
        )
        style = map_para_style(eff)
        level_indent_px = self._apply_list_membership(style, eff.list)
        self._para_style_cache[key] = (ir_props, style, level_indent_px)
        return style, level_indent_px

    def _run_effective_for(
        self, p_style_id: str | None, direct: IRRunProps
    ) -> IRRunProps:
        """Direct run props -> resolver-effective run props, memoized by id.

        ``StyleResolver.run`` dedupes ``(p_style_id, direct)`` by VALUE, but
        still pays the deep 29-field hash + dict probe on every call (measured
        own 0.195s = 2.4µs/call over schema sample's 81,853 calls). The decode memos
        hand out SHARED ``IRRunProps`` instances, so the same work repeats for
        just 6,079 distinct (style_id, id(direct)) pairs (92.6% id-repeat) and
        one dict lookup skips it. The tuple holds the strong ref on ``direct``
        (keeps its id unique); the hit path re-checks identity; the frozen
        effective result is shared read-only, as the resolver's own cache
        already shares it by value.
        """
        key = (p_style_id, id(direct))
        hit = self._effective_cache.get(key)
        if hit is not None and hit[0] is direct:
            # hit[0] is the strong ref on `direct` that keeps its id unique.
            return hit[1]
        effective = self._resolver.run(p_style_id, direct)
        self._effective_cache[key] = (direct, effective)
        return effective

    def _mark_char_for(
        self, style_id: str | None, mark_props: IRRunProps | None
    ) -> CharStyle:
        """Paragraph-mark CharStyle, memoized on the resolver's value key.

        ``StyleResolver.run`` dedupes ``(p_style_id, direct)`` by VALUE (its
        measured 96.9% hit rate) and the paragraph MARK's formatting repeats
        for almost every paragraph, so one tuple-keyed dict lookup skips the
        ``IRRunProps()`` default construction, the resolver round-trip and a
        whole ``map_char_style`` build. Keys hold the strong refs (as for
        ``_base_char_cache``); the CharStyle itself is frozen, so sharing the
        instance across paragraphs is read-only.
        """
        key = (style_id, mark_props)
        hit = self._mark_char_cache.get(key)
        if hit is not None:
            return hit
        out = map_char_style(
            self._resolver.run(
                style_id,
                mark_props if mark_props is not None else IRRunProps(),
            ),
            unsized_size_px=self._unsized_size_px,
        )
        if len(self._mark_char_cache) >= 16384:
            self._mark_char_cache.clear()
        self._mark_char_cache[key] = out
        return out

    def _is_heading(self, p_style_id: str | None) -> bool:
        """Heading check on the resolver, memoized by named-style id.

        ``StyleResolver.is_heading`` walks the style chain and runs regex
        label checks per call (measured 18,540 calls / 34 distinct ids on
        schema sample, ~50ms real). The stylesheet is static after load, so the
        result is a pure function of ``p_style_id``; one dict lookup is
        enough.
        """
        hit = self._heading_cache.get(p_style_id)
        if hit is not None:
            return hit
        out = self._resolver.is_heading(p_style_id)
        self._heading_cache[p_style_id] = out
        return out

    # --- blocks ---------------------------------------------------------------

    def map_blocks(
        self,
        blocks: Sequence[IRBlock],
        media: MediaStore,
        resolve_link: LinkResolver | None = None,
        *,
        inline_textbox_images: bool = False,
        body_story: bool = False,
    ) -> list[Block]:
        """
        ``resolve_link`` resolves that part's hyperlink rels (body and bands
        have separate rels).
        """
        link: LinkResolver = NO_LINKS if resolve_link is None else resolve_link
        out: list[Block] = []
        # A paragraph carrying w:sectPr ends a section (OOXML: its props describe the
        # section ending there). A *distinct* section becomes a real
        # ParaStyle.section_break on that paragraph; same-geometry breaks FLOW -
        # unless the next section opens with a heading (a real chapter boundary),
        # which page-breaks. "continuous" never breaks.
        pending = False
        # The first page-type section break ends the title/cover page, which always
        # stands alone - force it even though its new section opens with an address
        # rather than a heading. Gated on the cover actually holding content.
        pending_force = False
        seen_page_section = False
        cover_has_content = False
        # Track where the current section began and its first visible line so, when
        # the section closes as page-type, the backward-attributed title break lands
        # on that title directly.
        section_start_bi = 0
        section_first_visible: Paragraph | None = None

        def has_real_content(bs: Sequence[Block]) -> bool:
            return any(
                not isinstance(b, Paragraph)
                or any(r.text.strip() != "" and not r.style.hidden for r in b.runs)
                for b in bs
            )

        def first_visible_para(bs: Sequence[Block]) -> Paragraph | None:
            for b in bs:
                if isinstance(b, Paragraph) and any(
                    r.text.strip() != "" and not r.style.hidden for r in b.runs
                ):
                    return b
            return None

        def next_section_own(after_index: int) -> RefSectionOwn:
            # The non-inheriting OWN properties (line numbering, page-number restart)
            # of the section that FOLLOWS the break ending at `after_index`. Only
            # PAGE-type breaks are materialized, so only a page break's OWN property
            # can bleed backward - hence the ``section_break == "page"`` gate.
            for i in range(after_index + 1, len(blocks)):
                b = blocks[i]
                if b.kind == "paragraph" and b.props.section_break == "page":
                    return RefSectionOwn(
                        line_numbering=b.props.section_line_numbering,
                        page_number_start=b.props.section_page_number_start,
                        header_dist_twips=b.props.section_header_dist_twips,
                        footer_dist_twips=b.props.section_footer_dist_twips,
                    )
            own = self._ref_section_own
            return RefSectionOwn(
                line_numbering=own.line_numbering if own is not None else None,
                page_number_start=own.page_number_start if own is not None else None,
                header_dist_twips=(
                    own.header_dist_twips if own is not None else None
                ),
                footer_dist_twips=(
                    own.footer_dist_twips if own is not None else None
                ),
            )

        def section_own_bleeds(props: IRParaProps, bi: int) -> bool:
            # Compare serialized line numbering and a nullable page-number
            # start. IRLineNumbering is a frozen dataclass with structural
            # equality, so ``!=`` compares the same values (both absent means
            # None == None).
            nxt = next_section_own(bi)
            return (
                props.section_line_numbering != nxt.line_numbering
                or props.section_page_number_start != nxt.page_number_start
                or props.section_header_dist_twips != nxt.header_dist_twips
                or props.section_footer_dist_twips != nxt.footer_dist_twips
            )

        def section_changes_geometry(props: IRParaProps) -> bool:
            sz = props.section_pg_size
            ref = self._ref_pg_size
            return (
                sz is not None
                and ref is not None
                and (sz.w != ref.w or sz.h != ref.h)
            )

        def section_is_distinct(props: IRParaProps) -> bool:
            ref_section = self._ref_section_own
            return (
                section_changes_geometry(props)
                or props.section_columns is not None
                or props.section_page_number_start is not None
                or props.section_pg_borders is not None
                or props.section_header_dist_twips
                != (
                    ref_section.header_dist_twips
                    if ref_section is not None
                    else None
                )
                or props.section_footer_dist_twips
                != (
                    ref_section.footer_dist_twips
                    if ref_section is not None
                    else None
                )
                or props.section_doc_grid is not None
                # An even/odd page-parity break or line numbering is a real,
                # page-breaking section even when the geometry is identical.
                or props.section_break_type == "evenPage"
                or props.section_break_type == "oddPage"
                or props.section_line_numbering is not None
                # A non-zero binding gutter changes where the text block starts.
                or props.section_gutter_twips is not None
                # A continuous break is a real section even on identical
                # geometry (columns, bands or numbering differ visually).
                # A nextColumn break stays real for the same reason: the
                # file asked for a column-advance boundary.
                or props.section_break_type == "continuous"
                or props.section_break_type == "nextColumn"
                or props.section_header_refs is not None
                or props.section_footer_refs is not None
            )

        def build_section_patch(props: IRParaProps) -> SectionPatch:
            kw: dict[str, Any] = {}
            if props.section_pg_size is not None:
                kw["page_width_px"] = round2(twips_to_px(props.section_pg_size.w))
                kw["page_height_px"] = round2(twips_to_px(props.section_pg_size.h))
            if props.section_margin_twips is not None:
                kw["margin_px"] = _page_margins(props.section_margin_twips)
            if props.section_columns is not None:
                kw["columns"] = ir_columns_to_model(props.section_columns)
            if props.section_page_number_start is not None:
                kw["page_number_start"] = props.section_page_number_start
            if props.section_page_number_format is not None:
                kw["page_number_format"] = props.section_page_number_format
            if props.section_page_number_set:
                kw["page_number_set"] = True
            if props.section_header_dist_twips is not None:
                kw["header_distance_px"] = round2(twips_to_px(props.section_header_dist_twips))
            if props.section_footer_dist_twips is not None:
                kw["footer_distance_px"] = round2(twips_to_px(props.section_footer_dist_twips))
            if props.section_gutter_twips is not None:
                kw["gutter_px"] = round2(twips_to_px(props.section_gutter_twips))
            if props.section_form_prot is not None:
                kw["form_prot"] = props.section_form_prot
            if props.section_text_direction is not None:
                kw["text_direction"] = props.section_text_direction
            if props.section_valign is not None:
                kw["valign"] = props.section_valign
            if props.section_footnote_pr_xml is not None:
                kw["footnote_pr_xml"] = props.section_footnote_pr_xml
            if props.section_endnote_pr_xml is not None:
                kw["endnote_pr_xml"] = props.section_endnote_pr_xml
            if props.section_doc_grid is not None:
                kw["doc_grid"] = ir_doc_grid_to_model(props.section_doc_grid)
            if getattr(props, "section_extra_xml", None):
                kw["extra_children"] = props.section_extra_xml
            if props.section_pg_borders is not None:
                kw["page_borders"] = ir_page_borders_to_model(props.section_pg_borders)
            if props.section_line_numbering is not None:
                kw["line_numbering"] = ir_line_numbering_to_model(props.section_line_numbering)
            if props.section_title_pg is not None:
                kw["title_pg"] = props.section_title_pg
            patch_obj = SectionPatch(**kw)
            if props.section_header_refs is not None or props.section_footer_refs is not None:
                self._mid_section_bands.append(
                    (
                        patch_obj,
                        props.section_header_refs,
                        props.section_footer_refs,
                        bool(props.section_title_pg),
                    )
                )
            return patch_obj

        def is_heading_led_section(after_index: int) -> bool:
            # Looking PAST blank/hidden lead-in paragraphs, does the section
            # beginning after `afterIndex` open with a real section title? Word always
            # bookmarks a section title for its TOC (_Toc<n> targets, or the TOC's own
            # _Part_TOC anchor). Hidden-anchor paragraphs are skipped via the IR's
            # vanish flag.
            for i in range(after_index + 1, len(blocks)):
                b = blocks[i]
                if b.kind != "paragraph":
                    return False  # opens with a table/image, not a title
                visible = any(
                    inl.kind == "run" and inl.text.strip() != "" and not inl.props.vanish
                    for inl in b.inlines
                )
                if not visible:
                    continue  # blank line or hidden anchor - keep looking
                if self._is_heading(b.props.style_id):
                    return True
                return any(re.search("toc", name, re.I) for name in (b.bookmarks or ()))
            return False

        # Story-level bridge for a page/column break that a break-ONLY paragraph
        # (no text/image) didn't consume: it rides into the NEXT paragraph.
        carry: dict[str, bool] = {"page": False, "column": False}

        for bi, ir_block in enumerate(blocks):
            if ir_block.kind == "paragraph":
                mapped: list[Block] = self._map_paragraph(
                    ir_block, media, link, carry=carry,
                    inline_textbox_images=inline_textbox_images,
                    body_story=body_story,
                    defer_trailing_break=(
                        bi + 1 < len(blocks) and blocks[bi + 1].kind == "paragraph"
                    ),
                )
            elif ir_block.kind == "math":
                mapped = [self._equation_block(ir_block)]
            else:
                mapped = [self._map_table(ir_block, media, link)]

            # An inline page/column break carried out of a break-only paragraph
            # rides the NEXT paragraph (page_break_before set inside
            # _map_paragraph). A non-paragraph block (table/equation) can't carry
            # it, so give it a carrier filler - the same shape a section break
            # uses - rather than letting the break slip PAST it. After a
            # paragraph call, `carry` survives untouched to the next iteration.
            if ir_block.kind != "paragraph" and (carry["page"] or carry["column"]):
                filler_style = replace(self._document_para)
                if carry["page"]:
                    object.__setattr__(filler_style, "page_break_before", True)
                if carry["column"]:
                    object.__setattr__(filler_style, "column_break_before", True)
                mapped.insert(0, replace(self.empty_paragraph(), style=filler_style))
                carry["page"] = False
                carry["column"] = False

            # Custom-field membership: an IR block in a field's result region stamps
            # its field_id onto every model block it produced (a paragraph may split).
            if ir_block.field_id:
                for b in mapped:
                    object.__setattr__(b, "field_id", ir_block.field_id)

            # Block-level content-control ancestry: stamp every produced model block.
            if ir_block.sdt_path:
                for b in mapped:
                    object.__setattr__(b, "sdt_path", ir_block.sdt_path)

            # TOC field anchor: record the real model block (first one this paragraph
            # produced) so a headless render places the built TOC exactly here.
            if (
                ir_block.kind == "paragraph"
                and ir_block.toc_field is not None
                and self._toc_anchor is None
            ):
                para = next((b for b in mapped if isinstance(b, Paragraph)), None)
                p = para if para is not None else (mapped[0] if mapped else None)
                if p is not None:
                    self._toc_anchor = TocFieldRef(
                        block_id=p.id, instruction=ir_block.toc_field
                    )

            # Resolve a pending (same-geometry) section break against this block.
            # Blank/hidden lead-in paragraphs are skipped so the break lands on the
            # section's first VISIBLE line (the title), not an empty anchor above it.
            if (
                ir_block.kind == "paragraph"
                and ir_block.props.section_break in ("page", "continuous")
                and ir_block.props.section_has_bands
                and ir_block.props.section_header_refs is None
                and ir_block.props.section_footer_refs is None
            ):
                self._warnings.add(
                    "section-bands-flattened",
                    "Per-section headers/footers on section breaks were not"
                    " applied (the document section's are used).",
                )
            if pending and mapped:
                first = mapped[0]
                # Hidden runs count as blank - a w:vanish anchor paragraph is invisible.
                empty = isinstance(first, Paragraph) and all(
                    len(r.text) == 0 or bool(r.style.hidden) for r in first.runs
                )
                if not empty:
                    heading = (
                        ir_block.kind == "paragraph"
                        and self._is_heading(ir_block.props.style_id)
                    )
                    if heading or pending_force:
                        if isinstance(first, Paragraph):
                            # Style instances are shared across paragraphs
                            # (_para_style_cache) - clone before mutating.
                            object.__setattr__(
                                first, "style", _clone_para_style(first.style)
                            )
                            object.__setattr__(first.style, "page_break_before", True)
                        else:
                            filler = replace(
                                self.empty_paragraph(),
                                style=replace(self._document_para, page_break_before=True),
                            )
                            mapped.insert(0, filler)
                        pending = False
                        pending_force = False
                    # empty paragraph: keep pending and look past it for the start

            elif ir_block.kind == "paragraph" and ir_block.props.section_break == "continuous":
                # A continuous/nextColumn section boundary never starts a
                # page: the engine keeps flowing, but a distinct section is
                # materialized so the following columns/bands/numbering
                # apply. Same-geometry bare continuous breaks are kept
                # deliberately - the file asked for a section, dropping it
                # is data loss, and the carrier re-emits the break on export.
                props = ir_block.props
                carrier = _last_paragraph_of(mapped)
                if carrier is None:
                    carrier = self.empty_paragraph()
                    mapped.append(carrier)
                carrier_type: SectionBreakType = (
                    props.section_break_type
                    if props.section_break_type is not None
                    else "continuous"
                )
                object.__setattr__(
                    carrier, "style", _clone_para_style(carrier.style)
                )
                object.__setattr__(
                    carrier.style,
                    "section_break",
                    SectionBreak(
                        type=carrier_type,
                        props=build_section_patch(props),
                    ),
                )
            # Does THIS paragraph end a (page-type) section?
            if ir_block.kind == "paragraph" and ir_block.props.section_break == "page":
                props = ir_block.props
                # Break THIS closing section's own title when it's titled - covers the
                # heading-led page section the forward `pending` misses behind a
                # preceding "continuous" break. Never the document's first section.
                if (
                    section_start_bi > 0
                    and section_first_visible is not None
                    and is_heading_led_section(section_start_bi - 1)
                ):
                    # Shared style instance - clone first (see above).
                    object.__setattr__(
                        section_first_visible,
                        "style",
                        _clone_para_style(section_first_visible.style),
                    )
                    object.__setattr__(
                        section_first_visible.style, "page_break_before", True
                    )
                if section_is_distinct(props) or section_own_bleeds(props, bi):
                    # Apply the section's geometry: section_break sits on the paragraph
                    # that ENDS the section (engine pages at the next block).
                    carrier = _last_paragraph_of(mapped)
                    if carrier is None:
                        carrier = self.empty_paragraph()
                        mapped.append(carrier)
                    break_type: SectionBreakType = (
                        props.section_break_type
                        if props.section_break_type is not None
                        else "nextPage"
                    )
                    # Shared style instance - clone first (see above).
                    object.__setattr__(
                        carrier, "style", _clone_para_style(carrier.style)
                    )
                    object.__setattr__(
                        carrier.style,
                        "section_break",
                        SectionBreak(type=break_type, props=build_section_patch(props)),
                    )
                    pending = False
                else:
                    pending = True
                    # Break out of the section when it's the cover→body boundary OR the
                    # new section opens with a real title - Word's Next Page behavior.
                    pending_force = (
                        (not seen_page_section and cover_has_content)
                        or is_heading_led_section(bi)
                    )
                seen_page_section = True
            # Section boundary (page OR continuous): the next block opens a new
            # section, so reset the title tracker; otherwise remember this section's
            # first visible line.
            if ir_block.kind == "paragraph" and ir_block.props.section_break is not None:
                section_start_bi = bi + 1
                section_first_visible = None
            elif section_first_visible is None:
                section_first_visible = first_visible_para(mapped)
            out.extend(mapped)
            if not seen_page_section:
                cover_has_content = cover_has_content or has_real_content(mapped)
        self._keep_heading_with_following_figure(out)
        return out

    def _keep_heading_with_following_figure(self, blocks: list[Block]) -> None:
        """
        Don't strand a section heading above its figure: when a heading is
        followed - through only blank lines and a short caption - by an image or
        table, mark the heading (and that caption) "keep with next" so the
        engine's keep-chain rides them to the figure's page. Bounded to a tight
        group so a heading above real body text (with a figure further down) is
        NOT pulled.
        """

        def is_figure(b: Block) -> bool:
            return isinstance(b, (ImageBlock, TableBlock))

        def is_blank(b: Block) -> bool:
            return isinstance(b, Paragraph) and all(
                r.text.strip() == "" or bool(r.style.hidden) for r in b.runs
            )

        def text_len(b: Block) -> int:
            if isinstance(b, Paragraph):
                return sum(u16_len(r.text) for r in b.runs)
            return 0

        i = 0
        while i < len(blocks):
            h = blocks[i]
            if (
                not isinstance(h, Paragraph)
                or not h.style.named_style
                or not self._is_heading(h.style.named_style)
            ):
                i += 1
                continue
            between: list[Paragraph] = []
            captions = 0
            figure_at = -1
            j = i + 1
            while j < len(blocks) and j <= i + 6:
                b = blocks[j]
                if is_figure(b):
                    figure_at = j
                    break
                if not isinstance(b, Paragraph):
                    break  # anything else ends the tight group
                if is_blank(b):
                    j += 1
                    continue  # blank spacer - the engine bridges it
                if captions >= 2 or text_len(b) > 300:
                    break  # real body content, not a caption
                captions += 1
                between.append(b)
                j += 1
            if figure_at >= 0:
                # Shared style instance - clone first (see above).
                object.__setattr__(h, "style", _clone_para_style(h.style))
                object.__setattr__(h.style, "keep_with_next", True)
                for cap in between:
                    object.__setattr__(cap, "style", _clone_para_style(cap.style))
                    object.__setattr__(cap.style, "keep_with_next", True)
            i += 1

    # --- paragraphs -------------------------------------------------------------

    def _map_paragraph(
        self,
        ir: IRParagraph,
        media: MediaStore,
        resolve_link: LinkResolver,
        *,
        in_cell: bool = False,
        table_style_id: str | None = None,
        carry: dict[str, bool] | None = None,
        inline_textbox_images: bool = False,
        body_story: bool = False,
        defer_trailing_break: bool = False,
    ) -> list[Block]:
        """One IR paragraph maps to 1..N model blocks. Soft breaks split it; mixed body DrawingML
        pictures and text-box pictures can remain inline, while other images surface as
        ImageBlocks between text fragments.

        ``in_cell`` opts into the table-style paragraph spacing cascade.
        """
        style, list_level_indent_px = self._para_style_for(ir.props, in_cell, table_style_id)
        # Empty paragraphs take the paragraph MARK's formatting (w:pPr/w:rPr over
        # the style cascade) - that's what sizes the empty line in Word.
        mark_char = self._mark_char_for(ir.props.style_id, ir.props.mark_run_props)
        blocks: list[Block] = []
        runs: list[Run] = []
        inline_image_indices: set[int] = set()
        # Restrict conversion to uncomplicated mixed DrawingML paragraphs.
        # Other stories, breaks, anchored objects and VML retain their existing
        # block mapping.
        mixed_inline_images = (
            (body_story or in_cell)
            and any(inline.kind == "run" and inline.text.strip() for inline in ir.inlines)
            and any(inline.kind == "image" for inline in ir.inlines)
            and all(
                inline.kind == "run"
                or (inline.kind == "image" and inline.drawing_inline and not inline.anchored)
                for inline in ir.inlines
            )
        )
        trailing_break = False
        # Set by a page/column break; consumed by the NEXT emitted paragraph.
        # A break seeded here arrived from the PREVIOUS paragraph's unconsumed
        # break (story-level `carry`) - it rides this paragraph's first piece.
        pending_page_break = bool(carry and carry.get("page"))
        pending_column_break = bool(carry and carry.get("column"))
        paragraph_pieces = 0
        if carry is not None:
            carry["page"] = False
            carry["column"] = False

        def para_of(para_runs: Sequence[Run]) -> Paragraph:
            nonlocal pending_page_break, pending_column_break, paragraph_pieces
            # The style is per-IR-paragraph; pieces SHARE the instance in the
            # common path (the seam fixups below clone before mutating). Only
            # the rare break/mark-hidden paths need their own mutated copy up
            # front - mutating the shared instance would poison later pieces.
            continuation_break = paragraph_pieces > 0 and style.page_break_before is True
            if pending_page_break or pending_column_break or ir.mark_hidden or continuation_break:
                para_style = replace(style)
                if continuation_break:
                    object.__setattr__(para_style, "page_break_before", None)
                if pending_page_break:
                    object.__setattr__(para_style, "page_break_before", True)
                    pending_page_break = False
                if pending_column_break:
                    object.__setattr__(para_style, "column_break_before", True)
                    pending_column_break = False
                if ir.mark_hidden:
                    object.__setattr__(para_style, "mark_hidden", True)
            else:
                para_style = style
            paragraph_pieces += 1
            return Paragraph(
                id=self._id(),
                revision=0,
                runs=normalize_runs(tuple(para_runs), mark_char),
                style=para_style,
            )

        def flush_para() -> None:
            nonlocal runs
            if not runs:
                return
            blocks.append(para_of(runs))
            runs = []

        for inline_index, inline in enumerate(ir.inlines):
            if inline.kind == "break":
                if not inline.page and not inline.column:
                    break_props = (
                        inline.props if isinstance(inline, IRInlineBreak) else None
                    )
                    effective_break_props = self._run_effective_for(
                        ir.props.style_id,
                        break_props if break_props is not None else IRRunProps(),
                    )
                    runs.append(
                        self._map_run(
                            SOFT_LINE_BREAK,
                            effective_break_props,
                            resolve_link,
                            inline.sdt_path if isinstance(inline, IRInlineBreak) else None,
                            inline.field_id if isinstance(inline, IRInlineBreak) else None,
                        )
                    )
                    trailing_break = False
                else:
                    # A page/column break flushes any preceding text but emits NO empty
                    # line of its own - the pending break rides the NEXT emitted
                    # paragraph (pushing a blank "before" line strands an empty
                    # paragraph that becomes an entire blank page).
                    if runs:
                        flush_para()
                    if inline.page:
                        pending_page_break = True
                    if inline.column:
                        pending_column_break = True
                    trailing_break = True
            elif inline.kind == "image":
                image = self._map_image(inline, media, style.align)
                if image is not None:
                    if (inline_textbox_images or mixed_inline_images) and not inline.anchored:
                        props = inline.props if inline.props is not None else IRRunProps()
                        run = self._map_run(
                            "\ufffc", self._run_effective_for(ir.props.style_id, props),
                            resolve_link, inline.sdt_path, inline.field_id,
                        )
                        picture = InlineImage(
                            src=image.src, width_px=image.width_px, height_px=image.height_px,
                            media_id=image.media_id, external_src=image.external_src,
                            svg_src=image.svg_src, svg_media_id=image.svg_media_id,
                            crop=image.crop, rotation=image.rotation, drawing_id=image.drawing_id,
                        )
                        runs.append(replace(run, style=replace(run.style, inline_image=picture)))
                        inline_image_indices.add(inline_index)
                        trailing_break = False
                        continue
                    flush_para()
                    # An image can't carry a page/column break - give it a carrier.
                    if pending_page_break or pending_column_break:
                        blocks.append(para_of([]))
                    blocks.append(image)
                    trailing_break = False
            elif inline.kind == "shape":
                shape = self._map_shape(inline, style.align, media, resolve_link)
                if shape is not None:
                    flush_para()
                    # A shape can't carry a page/column break - give it a carrier.
                    if pending_page_break or pending_column_break:
                        blocks.append(para_of([]))
                    blocks.append(shape)
                    trailing_break = False
            elif inline.kind == "run":
                effective = self._run_effective_for(ir.props.style_id, inline.props)
                # Hidden text (w:vanish) is PRESERVED with style.hidden (set via
                # applyRunProps) - never displayed, never caret-reachable, protected
                # from deletion - so a round-trip re-emits it instead of losing it.
                runs.append(
                    self._map_run(
                        inline.text,
                        effective,
                        resolve_link,
                        inline.sdt_path,
                        inline.field_id,
                    )
                )
                trailing_break = False
            elif inline.kind == "ruby":
                # Ruby (w:ruby) has no layout inline; the annotation round-trips
                # VERBATIM in a zero-width Run carrying the serialized subtree on
                # CharStyle.ruby_xml, which the writer re-emits unchanged.
                effective = self._run_effective_for(ir.props.style_id, IRRunProps())
                ruby_run = self._map_run("", effective, resolve_link)
                ruby_run = replace(
                    ruby_run,
                    style=replace(ruby_run.style, ruby_xml=inline.xml),
                )
                runs.append(ruby_run)
                trailing_break = False
            elif inline.kind == "pict":
                # A VML horizontal rule has no layout inline we can model; the
                # subtree round-trips VERBATIM in a zero-width Run carrying the
                # serialized <w:pict> on CharStyle.pict_xml, which the writer
                # re-emits unchanged.
                effective = self._run_effective_for(ir.props.style_id, IRRunProps())
                pic_run = self._map_run("", effective, resolve_link)
                pic_run = replace(
                    pic_run,
                    style=replace(pic_run.style, pict_xml=inline.xml),
                )
                runs.append(pic_run)
                trailing_break = False
            else:  # mathInline
                # Inline equation → a single-U+FFFC run with CharStyle.equation. Pass
                # the inline props (e.g. linkRelId/linkAnchor from a w:hyperlink) so a
                # hyperlinked equation keeps its link via _map_run's resolve_link.
                inline_props = inline.props if inline.props is not None else IRRunProps()
                eq_run = self._map_run(
                    MATH_INLINE_GLYPH,
                    self._run_effective_for(ir.props.style_id, inline_props),
                    resolve_link,
                )
                eq_run = replace(
                    eq_run,
                    style=replace(
                        eq_run.style,
                        equation=MathEquation(root=inline.root, display=False),
                    ),
                )
                runs.append(eq_run)
                trailing_break = False

        flush_para()

        # Trailing soft break = an empty line after it. A paragraph with no
        # surviving content still occupies vertical space - but an image-only
        # paragraph shouldn't add a stray empty line.
        if not blocks and (pending_page_break or pending_column_break):
            # A break-ONLY paragraph (no text/image of its own). Word leaves this
            # empty paragraph WHERE it is and rides the break onto the NEXT
            # paragraph - consuming the break here would strand the blank line on
            # the new page ahead of the real content (an extra ~20px the next
            # paragraph then inherits). Emit the empty line WITHOUT consuming the
            # break, then carry it out to the story loop.
            keep_page, keep_column = pending_page_break, pending_column_break
            pending_page_break = False
            pending_column_break = False
            blocks.append(para_of([]))
            pending_page_break = keep_page
            pending_column_break = keep_column
        elif trailing_break and blocks and defer_trailing_break:
            # A trailing break after visible content is carried by the next real
            # paragraph when one exists. Do not synthesize an empty follower at
            # the top of the next page; that paragraph is not present in OOXML.
            pass
        elif trailing_break or not blocks:
            blocks.append(para_of([]))

        # Spacing belongs to the ORIGINAL paragraph: first split keeps the space
        # before, last keeps the space after, seams between splits hug.
        paragraphs = [b for b in blocks if isinstance(b, Paragraph)]
        if len(paragraphs) > 1:
            # Soft-break splits shared one style instance in para_of; give each
            # piece its own copy before the seam fixups mutate it.
            for p in paragraphs:
                object.__setattr__(p, "style", _clone_para_style(p.style))
        for i, p in enumerate(paragraphs):
            if i > 0:
                object.__setattr__(p.style, "space_before_px", 0)
            if i < len(paragraphs) - 1:
                object.__setattr__(p.style, "space_after_px", 0)
            # A soft break inside a list item is the SAME item: only the first split
            # is numbered. Continuation lines drop list membership and restore the
            # level indent so they align under the text.
            if i > 0 and p.style.list is not None:
                object.__setattr__(p.style, "list", None)
                object.__setattr__(
                    p.style,
                    "indent_left_px",
                    round2(p.style.indent_left_px + list_level_indent_px),
                )
        # w14:paraId/textId belong to the source <w:p> - give them to its FIRST model
        # paragraph; a soft-break split leaves continuation pieces without an id.
        if paragraphs:
            if ir.para_id:
                object.__setattr__(paragraphs[0], "para_id", ir.para_id)
            if ir.text_id:
                object.__setattr__(paragraphs[0], "text_id", ir.text_id)
        # Resolve this paragraph's bookmark markers to model positions. The home is
        # the first emitted block; offsets clamp to its text (exact for the common
        # single-block paragraph; a soft-break split anchors into the first block).
        if ir.bookmark_markers and len(ir.bookmark_markers) > 0 and blocks:
            home = blocks[0]
            home_len = (
                sum(u16_len(r.text) for r in home.runs) if isinstance(home, Paragraph) else 0
            )
            # Marker offsets were recorded in IR-inline coordinates; a footnote/endnote
            # reference is a 0-width IR run but paints its number in the model, and an
            # inline equation is 0-width in the IR but a single object char. Build the
            # cumulative IR→model width shift indexed BY INLINE POSITION.
            # shift_by_index[k] is the total expansion among the first k inlines.
            shift_by_index = [0]
            for inline_index, inline in enumerate(ir.inlines):
                delta = 0
                if inline.kind == "run":
                    if inline.props.footnote_id is not None:
                        delta = u16_len(self._footnote_number(inline.props.footnote_id))
                    elif inline.props.endnote_id is not None:
                        delta = u16_len(self._endnote_number(inline.props.endnote_id))
                elif inline.kind == "mathInline":
                    delta = 1  # U+FFFC object-replacement char
                elif inline_index in inline_image_indices:
                    delta = 1
                shift_by_index.append(shift_by_index[-1] + delta)

            def shift_for(idx: int | None) -> int:
                return shift_by_index[min(0 if idx is None else idx, len(ir.inlines))]

            for m in ir.bookmark_markers:
                pos = DocPosition(
                    block_id=home.id,
                    offset=min(m.offset + shift_for(m.inline_index), home_len),
                )
                if m.kind == "start" and m.name:
                    self._bookmark_starts[m.id] = _BookmarkStart(name=m.name, pos=pos)
                elif m.kind == "end":
                    self._bookmark_ends[m.id] = pos
        # Comment range markers ride the identical home/shift/clamp machinery -
        # they differ only in having no name to key on.
        if ir.comment_markers and len(ir.comment_markers) > 0 and blocks:
            home = blocks[0]
            home_len = (
                sum(u16_len(r.text) for r in home.runs) if isinstance(home, Paragraph) else 0
            )
            shift_by_index_c = [0]
            for inline_index, inline in enumerate(ir.inlines):
                delta_c = 0
                if inline.kind == "run":
                    if inline.props.footnote_id is not None:
                        delta_c = u16_len(self._footnote_number(inline.props.footnote_id))
                    elif inline.props.endnote_id is not None:
                        delta_c = u16_len(self._endnote_number(inline.props.endnote_id))
                elif inline.kind == "mathInline":
                    delta_c = 1  # U+FFFC object-replacement char
                elif inline_index in inline_image_indices:
                    delta_c = 1
                shift_by_index_c.append(shift_by_index_c[-1] + delta_c)

            def shift_for_c(idx: int | None) -> int:
                return shift_by_index_c[min(0 if idx is None else idx, len(ir.inlines))]

            for cm in ir.comment_markers:
                pos = DocPosition(
                    block_id=home.id,
                    offset=min(cm.offset + shift_for_c(cm.inline_index), home_len),
                )
                if cm.kind == "start":
                    self._comment_starts[cm.id] = pos
                else:
                    self._comment_ends[cm.id] = pos
        # Tracked changes ride the same machinery a third time - a point marker
        # (a deletion) resolves straight to its position and keeps its payload.
        if ir.revision_markers and len(ir.revision_markers) > 0 and blocks:
            home = blocks[0]
            home_len = (
                sum(u16_len(r.text) for r in home.runs) if isinstance(home, Paragraph) else 0
            )
            shift_by_index_r = [0]
            for inline_index, inline in enumerate(ir.inlines):
                delta_r = 0
                if inline.kind == "run":
                    if inline.props.footnote_id is not None:
                        delta_r = u16_len(self._footnote_number(inline.props.footnote_id))
                    elif inline.props.endnote_id is not None:
                        delta_r = u16_len(self._endnote_number(inline.props.endnote_id))
                elif inline.kind == "mathInline":
                    delta_r = 1  # U+FFFC object-replacement char
                elif inline_index in inline_image_indices:
                    delta_r = 1
                shift_by_index_r.append(shift_by_index_r[-1] + delta_r)

            def shift_for_r(idx: int | None) -> int:
                return shift_by_index_r[min(0 if idx is None else idx, len(ir.inlines))]

            for rev in ir.revision_markers:
                pos = DocPosition(
                    block_id=home.id,
                    offset=min(rev.offset + shift_for_r(rev.inline_index), home_len),
                )
                if rev.kind == "point":
                    self._revision_meta[rev.id] = rev
                    self._revision_starts[rev.id] = pos
                    self._revision_ends[rev.id] = pos
                elif rev.kind == "start":
                    self._revision_meta[rev.id] = rev
                    self._revision_starts[rev.id] = pos
                else:
                    self._revision_ends[rev.id] = pos
        if carry is not None:
            carry["page"] = pending_page_break
            carry["column"] = pending_column_break
        return blocks

    def _map_image(
        self, inline: IRInlineImage, media: MediaStore, para_align: str
    ) -> ImageBlock | None:
        src = media.resolve(inline.rel_id)
        if not src:
            return None  # media store already warned
        if inline.width_emu is None or inline.height_emu is None:
            self._warnings.add(
                "images-unsized", "An image without explicit dimensions was skipped."
            )
            return None
        align = (
            inline.anchor_align
            if inline.anchor_align is not None
            else ("left" if para_align == "justify" else para_align)
        )
        kw: dict[str, Any] = {
            "id": self._id(),
            "revision": 0,
            "src": src,
            "width_px": round2(emu_to_px(inline.width_emu)),
            "height_px": round2(emu_to_px(inline.height_emu)),
            "align": cast(Literal["left", "center", "right"], align),
        }
        # Linked ("Link to File") image: keep the external URL as the portable handle
        # (src is a live-but-non-portable copy of it). Export re-emits r:link.
        external_url = media.external_url(inline.rel_id)
        if external_url:
            kw["external_src"] = external_url
        content_id = media.content_id(inline.rel_id)
        if content_id:
            kw["media_id"] = content_id
        if inline.svg_rel_id:
            svg = media.svg_companion(inline.svg_rel_id)
            if svg is not None:
                kw["svg_src"], kw["svg_media_id"] = svg
        # Preserve the source's 1/100000 crop precision and its visible window.
        if inline.crop is not None:
            kw["crop"] = ImageCrop(
                left=inline.crop.left,
                top=inline.crop.top,
                right=inline.crop.right,
                bottom=inline.crop.bottom,
            )
        # a:xfrm@rot rotation (degrees), rounded like the shape rotation.
        if inline.rotation_deg is not None:
            kw["rotation"] = round2(inline.rotation_deg)
        # wp:inline is the content of its own block-flow paragraph. Preserve
        # that distinction from legacy snapshots with unspecified wrap so
        # layout does not invent generic atomic gaps around the image.
        if not inline.anchored:
            kw["wrap"] = "block"
        # Anchored with square/tight wrap → an honest float; the model flows
        # following text around it.
        elif inline.anchor_wrap == "square":
            kw["wrap"] = "square"
        # A wrapNone anchor → absolutely-positioned behind/in-front image. An
        # anchored square keeps BOTH: the position reference and the text flow.
        if inline.anchor_float is not None:
            a = inline.anchor_float
            kw["anchor"] = ImageAnchor(
                behind=a.behind,
                offset_x_px=round2(emu_to_px(a.offset_x_emu)),
                offset_y_px=round2(emu_to_px(a.offset_y_emu)),
                rel_from_h=a.rel_from_h,
                rel_from_v=a.rel_from_v,
                decorative=True if a.decorative else None,
                z=a.z,
                align=inline.anchor_align,
                valign=inline.anchor_valign,
            )
        # wp14:anchorId/editId - persistent drawing identity, preserved verbatim.
        if inline.anchor_id or inline.edit_id:
            kw["drawing_id"] = DrawingId(anchor_id=inline.anchor_id, edit_id=inline.edit_id)
        if inline.wrap_xml:
            kw["wrap_xml"] = inline.wrap_xml
        if inline.alt_text:
            kw["alt_text"] = inline.alt_text
        return ImageBlock(**kw)

    def _map_shape(
        self,
        inline: IRInlineShape,
        para_align: str,
        media: MediaStore,
        resolve_link: LinkResolver,
    ):
        if inline.width_emu is None or inline.height_emu is None:
            self._warnings.add(
                "shapes-unsized", "A drawing shape without explicit dimensions was skipped."
            )
            return None
        align = (
            inline.anchor_align
            if inline.anchor_align is not None
            else ("left" if para_align == "justify" else para_align)
        )
        shape = self._build_shape_core(inline, align, media, resolve_link)
        # Anchored square/tight wrap → an honest float (text flows beside it).
        if inline.anchored and inline.anchor_wrap == "square":
            object.__setattr__(shape, "wrap", "square")
        # A wrapNone anchor → absolutely-positioned behind/in-front shape. An
        # anchored square keeps BOTH: the position reference and the text flow.
        if inline.anchor_float is not None:
            a = inline.anchor_float
            object.__setattr__(
                shape,
                "anchor",
                ImageAnchor(
                    behind=a.behind,
                    offset_x_px=round2(emu_to_px(a.offset_x_emu)),
                    offset_y_px=round2(emu_to_px(a.offset_y_emu)),
                    rel_from_h=a.rel_from_h,
                    rel_from_v=a.rel_from_v,
                    decorative=True if a.decorative else None,
                    z=a.z,
                    align=inline.anchor_align,
                    valign=inline.anchor_valign,
                ),
            )
        # wp14:anchorId/editId - persistent drawing identity, preserved verbatim.
        if inline.anchor_id or inline.edit_id:
            object.__setattr__(
                shape,
                "drawing_id",
                DrawingId(anchor_id=inline.anchor_id, edit_id=inline.edit_id),
            )
        if inline.wrap_xml:
            object.__setattr__(shape, "wrap_xml", inline.wrap_xml)
        if inline.alt_text:
            object.__setattr__(shape, "alt_text", inline.alt_text)
        return shape

    def _build_shape_core(
        self,
        parts: IRInlineShape | IRShapeChild,
        align: str,
        media: MediaStore,
        resolve_link: LinkResolver,
    ):
        """
        The geometry/style fields shared by a leaf shape and a group member -
        enough to build a ShapeBlock. Size/anchor/wrap/drawing_id that only a
        top-level shape carries are added by the shape mapper.
        """
        # Recognized presets map through; any other maps to rect (a box) so the
        # shape still round-trips its size/fill/stroke. A group container uses a
        # placeholder rect (never painted) - don't warn about it.
        preset: str = "rect"
        if parts.preset in KNOWN_PRESETS:
            preset = parts.preset
        elif not parts.group:
            self._warnings.add(
                "shape-preset-unsupported",
                f'An unsupported shape preset "{parts.preset}" was imported as a rectangle.',
            )
        geometry_kw: dict[str, Any] = {"preset": cast(ShapePreset, preset)}
        # Adjust handles are only meaningful for the geometry that owns them, so keep
        # them only when the preset mapped through (a rect fallback has none).
        if parts.adjust is not None and preset == parts.preset:
            geometry_kw["adjust"] = parts.adjust
        # Freeform custom geometry (a:custGeom) - the escape hatch; the preset stays
        # as a schema fallback but the painters/export use this path.
        if parts.custom is not None:
            geometry_kw["custom"] = parts.custom
        kw: dict[str, Any] = {
            "id": self._id(),
            "revision": 0,
            "geometry": ShapeGeometry(**geometry_kw),
            "width_px": round2(emu_to_px(0 if parts.width_emu is None else parts.width_emu)),
            "height_px": round2(emu_to_px(0 if parts.height_emu is None else parts.height_emu)),
            "align": cast(Literal["left", "center", "right"], align),
        }
        if parts.rotation_deg is not None:
            kw["rotation"] = round2(parts.rotation_deg)
        if parts.fill is not None:
            kw["fill"] = _map_shape_fill(parts.fill)
        if parts.stroke is not None:
            if isinstance(parts.stroke, IRShapeStrokeNone):
                stroke: ShapeStroke = ShapeStrokeNone()
            else:
                dash = None
                if (
                    parts.stroke.dash
                    and parts.stroke.dash in KNOWN_DASHES
                    and parts.stroke.dash != "solid"
                ):
                    dash = cast(Any, parts.stroke.dash)
                stroke = ShapeStrokeSolid(
                    color=parts.stroke.color,
                    width_pt=round2(parts.stroke.width_pt),
                    dash=dash,
                )
            kw["stroke"] = stroke
        # Capture-only fill/effect extras: verbatim XML, copied 1:1.
        if parts.fill_extra_xml is not None:
            kw["fill_extra_xml"] = parts.fill_extra_xml
        if parts.effect_extra_xml is not None:
            kw["effect_extra_xml"] = parts.effect_extra_xml
        # Picture fill (a:blipFill): the bytes ride the same media store as
        # ordinary images, so they survive the collector path when they
        # resolve. Only when no modeled fill and no verbatim fill subtree was
        # captured - the model carries exactly one fill. When the relationship
        # cannot be resolved (or another captured fill took the slot), the
        # fill is dropped with a warning, as it was before capture-only
        # round trips existed for it.
        if parts.fill_image_rel_id is not None:
            if kw.get("fill") is not None:
                pass  # a modeled solid/none fill wins, like gradFill
            elif "fill_extra_xml" in kw:
                self._warnings.add(
                    "shape-fill-picture-dropped",
                    "A shape picture fill was dropped in favor of another captured fill.",
                )
            else:
                src = media.resolve(parts.fill_image_rel_id)
                if src:
                    kw["fill_image_src"] = src
                    media_id = media.content_id(parts.fill_image_rel_id)
                    if media_id:
                        kw["fill_image_media_id"] = media_id
                    kw["fill_image_stretch"] = parts.fill_image_stretch
                    self._warnings.add(
                        "shape-fill-picture-captured",
                        "A shape picture fill was captured; only plain stretch fills"
                        " are rendered.",
                    )
                else:
                    self._warnings.add(
                        "shape-fill-picture-dropped",
                        "A shape picture fill was dropped — the shape imported"
                        " without its fill.",
                    )
        # Text box body (wps:txbx → w:txbxContent). The model text body is a
        # paragraph flow; map the nested blocks and keep the paragraphs. A nested
        # table inside a text box is out of scope - drop it with a warning rather
        # than silently, so the loss is visible.
        if parts.text:
            mapped = self.map_blocks(parts.text, media, resolve_link, inline_textbox_images=True)
            paras = [b for b in mapped if isinstance(b, Paragraph)]
            if len(paras) < len(mapped):
                if any(isinstance(b, ImageBlock) for b in mapped):
                    self._warnings.add(
                        "shape-text-image-dropped",
                        "An image in a text box was dropped; it is not rendered or"
                        " retained in the exported document.",
                    )
                self._warnings.add(
                    "shape-text-nonpara-dropped",
                    "A text box contained non-paragraph content (e.g. a nested table)"
                    " that was dropped — only paragraphs are supported.",
                )
            if paras:
                insets = parts.text_insets_emu
                kw["text"] = ShapeTextBody(
                    blocks=tuple(paras),
                    vertical_anchor=parts.text_vertical_anchor or "ctr",
                    auto_fit=bool(parts.text_auto_fit),
                    wrap_none=bool(parts.text_wrap_none),
                    insets_px=(
                        (
                            None if insets[0] is None else emu_to_px(insets[0]),
                            None if insets[1] is None else emu_to_px(insets[1]),
                            None if insets[2] is None else emu_to_px(insets[2]),
                            None if insets[3] is None else emu_to_px(insets[3]),
                        )
                        if insets is not None else None
                    ),
                )
        # Group container (wpg:wgp): map the child coordinate space + members
        # recursively. A line can have one explicit zero extent, unlike a box.
        if parts.group is not None:
            g = parts.group
            children: list[ShapeGroupChild] = []
            for c in g.children:
                w, h = c.width_emu, c.height_emu
                if (
                    w is None or h is None or not (w >= 0 and h >= 0)
                    or ((w == 0 or h == 0) and (c.preset != "line" or w == h))
                ):
                    self._warnings.add(
                        "shape-group-child-unsized",
                        "A grouped shape member with missing or invalid dimensions was skipped.",
                    )
                    continue
                children.append(
                    ShapeGroupChild(
                        x_px=round2(emu_to_px(c.x_emu)),
                        y_px=round2(emu_to_px(c.y_emu)),
                        shape=self._build_shape_core(c, "left", media, resolve_link),
                    )
                )
            kw["group"] = ShapeGroup(
                children=tuple(children),
                child_offset_x_px=round2(emu_to_px(g.child_off_x_emu)),
                child_offset_y_px=round2(emu_to_px(g.child_off_y_emu)),
                child_extent_x_px=round2(emu_to_px(g.child_ext_x_emu)),
                child_extent_y_px=round2(emu_to_px(g.child_ext_y_emu)),
            )
        return ShapeBlock(**kw)

    def _base_char_style(self, effective: IRRunProps) -> CharStyle:
        """Concrete CharStyle for the run-props layer alone (no per-run extras).

        Identity-memoized: identical resolved props always come back as the
        same object from the style resolver, so a `dict[int, ...]` keyed on
        ``id(effective)`` (holding a strong ref in the value tuple) hits for
        the majority of runs and skips the ~11us dict-build + apply + kwarg
        construction entirely.
        """
        cache = self._base_char_cache
        key = id(effective)
        hit = cache.get(key)
        if hit is not None and hit[0] is effective:
            return hit[1]
        style = dict(_DEFAULT_CHAR_FIELDS)
        apply_run_props(style, effective)
        if effective.size_half_points is None and self._unsized_size_px is not None:
            style["font_size_px"] = self._unsized_size_px
        out = CharStyle(**style)
        if len(cache) >= 16384:
            cache.clear()
        cache[key] = (effective, out)
        return out

    def _extra_char_style_for(
        self,
        effective: IRRunProps,
        sdt_path: tuple[str, ...] | None,
        field_id: str | None,
        url: str | None,
        text_nonempty: bool,
    ) -> CharStyle:
        """Concrete CharStyle for a run carrying per-run extras (memoized).

        The slow half of :meth:`_map_run` rebuilds the same style whenever resolved props
        repeat (schema sample: ~36k slow calls over a few hundred distinct extras), so key on
        ``id(effective)`` - the value tuple holds the strong ref and the hit path re-checks
        identity, as in ``_base_char_cache`` - plus every extra that shapes the output: the
        sdt path, the inline field id, the resolved link URL (body and bands parts resolve
        against different rels), and whether the text was non-empty at the checkbox branch (it
        """
        key = (id(effective), sdt_path, field_id, url, text_nonempty)
        hit = self._extra_char_cache.get(key)
        if hit is not None and hit[0] is effective:
            return hit[1]
        style = dict(_DEFAULT_CHAR_FIELDS)
        apply_run_props(style, effective)
        if effective.size_half_points is None and self._unsized_size_px is not None:
            style["font_size_px"] = self._unsized_size_px
        if effective.link_rel_id:
            if url:
                style["link"] = url
        elif effective.link_anchor:
            style["link"] = f"#{effective.link_anchor}"  # in-document bookmark
        if effective.footnote_id is not None:
            style["footnote_ref"] = f"fn{effective.footnote_id}"
            style["vertical_align"] = "super"
        if effective.endnote_id is not None:
            style["endnote_ref"] = f"en{effective.endnote_id}"
            style["vertical_align"] = "super"
        if sdt_path and len(sdt_path) > 0:
            style["sdt_path"] = tuple(sdt_path)
            sdt = self._sdts.get(sdt_path[-1])
            if sdt is not None and sdt.type == "checkbox" and text_nonempty:
                style["font_family"] = DEFAULT_CHAR.font_family
        if field_id:
            style["field_id"] = field_id  # inline built-in field result run
        if effective.style_id:
            # Character-style reference (w:rStyle) - kept for round-trip +
            # "what style?" UI; the concrete formatting is already baked above.
            style["char_style_id"] = effective.style_id
        out = CharStyle(**style)
        if len(self._extra_char_cache) >= 16384:
            self._extra_char_cache.clear()
        self._extra_char_cache[key] = (effective, out)
        return out

    def _map_run(
        self,
        raw_text: str,
        effective: IRRunProps,
        resolve_link: LinkResolver,
        sdt_path: tuple[str, ...] | None = None,
        field_id: str | None = None,
    ) -> Run:
        # "\t" is preserved - the layout engine positions it at the paragraph's tab
        # stops (or the default interval); no flattening to spaces.
        text = raw_text
        if (
            effective.link_rel_id is None
            and effective.link_anchor is None
            and effective.footnote_id is None
            and effective.endnote_id is None
            and not sdt_path
            and not field_id
            and not effective.style_id
        ):
            # No per-run extras: the concrete style is the memoized props layer.
            return Run(text=text, style=self._base_char_style(effective))
        # Externals first: text mutations run in HEAD's order and stay outside
        # the memo; the style build below is a pure function of its arguments.
        url = None
        if effective.link_rel_id:
            url = resolve_link(effective.link_rel_id)
            if not url:
                # Emitted at HEAD's position (before the text rewrites); the sink
                # dedupes by code, so every replay below is unobservable.
                self._warnings.add(
                    "links-unresolved",
                    "A hyperlink target could not be resolved and was dropped.",
                )
        if effective.footnote_id is not None:
            # The ref run's TEXT is its number (the engine paints it at page bottom);
            # numbers are sequential in document order, matching the editor's convention.
            text = self._footnote_number(effective.footnote_id)
        if effective.endnote_id is not None:
            # Same as footnotes, but the engine paints these at the document end.
            text = self._endnote_number(effective.endnote_id)
        # Captured before the glyph rewrite: the style's forced font family keys
        # on the pre-glyph text length, exactly as HEAD's branch order did.
        text_nonempty = len(text) > 0
        if sdt_path and len(sdt_path) > 0:
            # Checkbox glyphs arrive in symbol fonts (MS Gothic / Wingdings private
            # chars) - normalize to the Unicode glyphs the editor toggles between. A
            # checkbox is always a leaf control, so key on the innermost id.
            sdt = self._sdts.get(sdt_path[-1])
            if sdt is not None and sdt.type == "checkbox" and text_nonempty:
                text = CHECKBOX_CHECKED_GLYPH if sdt.checked else CHECKBOX_UNCHECKED_GLYPH
        style = self._extra_char_style_for(
            effective, sdt_path, field_id, url, text_nonempty
        )
        return Run(text=text, style=style)

    # --- tables ----------------------------------------------------------------

    def _style_cell(
        self,
        p: PlacedCell,
        ir: IRTable,
        styled: ResolvedTableStyle,
        has_border_info: bool,
        width: int,
        row_count: int,
        cond_shd: MissingType | str | None = MISSING,
        cond_borders: IRBorders | None = None,
    ) -> None:
        """
        Collapse the OOXML border/shading cascade onto one placed cell. Borders
        are set only when the table carries border info at SOME layer (style,
        table, or any cell) - otherwise left absent so the renderer draws its
        default grid. `cond_borders` is this cell's raw w:tblStylePr band
        (firstRow/...); Word resolves it above the table's own borders, and
        only the IR layer keeps an explicit w:val="nil" cancel.
        """
        row_span = p.cell.row_span if p.cell.row_span is not None else 1
        pos = CellPosition(
            top=p.start_row == 0,
            bottom=p.start_row + row_span - 1 == row_count - 1,
            left=p.start_col == 0,
            right=p.start_col + p.col_span - 1 == width - 1,
        )
        # Cell over table over style-COND over style base - but tri-state:
        # the most specific layer that DEFINES shading wins, and an
        # explicit clear (None) at that layer suppresses the inherited fill
        # instead of falling through. `cond_shd` is the style's conditional
        # firstRow/band fill for THIS cell (Word: conditional beats the style's
        # whole-table fill; direct cell/table still beat both). `styled.shd` is
        # None when the style declares no fill.
        cell_shd = p.ir.shd if p.ir is not None else MISSING
        table_shd = ir.shd
        style_shd = MISSING if styled.shd is None else styled.shd
        shd = first_defined_shd(cell_shd, table_shd, cond_shd, style_shd)
        if shd is None:
            object.__setattr__(p.cell, "shading_cleared", True)
        elif shd:
            object.__setattr__(p.cell, "shading", shd)
        if has_border_info:
            # Cell over row over table over table-style: the row's w:tblPrEx
            # exceptions beat the table's own
            # borders for every cell of that row.
            r_props = ir.rows[p.start_row].props if p.start_row < len(ir.rows) else None
            src = BorderSources(
                cell=p.ir.borders if p.ir is not None else None,
                row=r_props.row_borders if r_props is not None else None,
                cond=cond_borders,
                table=ir.borders,
                style=styled.borders,
            )
            object.__setattr__(p.cell, "borders", resolve_cell_borders(src, pos))

    def _map_table(self, ir: IRTable, media: MediaStore, resolve_link: LinkResolver):

        def build_cell(ir_cell: IRTableCell) -> TableCell:
            blocks: list[Block] = []
            for b in ir_cell.blocks:
                if b.kind == "paragraph":
                    mapped: list[Block] = self._map_paragraph(
                        b, media, resolve_link, in_cell=True, table_style_id=ir.style_id
                    )
                elif b.kind == "math":
                    mapped = [self._equation_block(b)]
                else:
                    # nested table - model renders one level
                    mapped = [self._map_table(b, media, resolve_link)]
                # Block-level control inside a cell: stamp every produced model block.
                if b.sdt_path:
                    for mb in mapped:
                        object.__setattr__(mb, "sdt_path", b.sdt_path)
                blocks.extend(mapped)
            cell_kw: dict[str, Any] = {
                "id": self._id(),
                "blocks": tuple(blocks) if blocks else (self.empty_paragraph(),),
            }
            if ir_cell.grid_span > 1:
                cell_kw["col_span"] = ir_cell.grid_span
            # Cell-margin cascade: this cell's w:tcMar over the table's w:tblCellMar
            # over Word's defaults, resolved per side (a cell may set only top/bottom).

            def side(s: str) -> float:
                value = getattr(ir_cell.margin_twips, s) if ir_cell.margin_twips else None
                if value is None and ir.cell_margin_twips is not None:
                    value = getattr(ir.cell_margin_twips, s)
                if value is None:
                    value = WORD_CELL_MARGIN_TWIPS[s]
                return value

            _margin = margin_twips_to_px(
                TwipsBox(
                    top=side("top"),
                    right=side("right"),
                    bottom=side("bottom"),
                    left=side("left"),
                )
            )
            # Build the declared ``TableCell.margin`` type.
            cell_kw["margin"] = CellMargin(
                top=_margin.top,
                right=_margin.right,
                bottom=_margin.bottom,
                left=_margin.left,
            )
            if ir_cell.preferred_width is not None:
                pref = ir_cell.preferred_width
                if isinstance(pref, IRPreferredWidthPct):
                    cell_kw["preferred_width"] = CellPreferredWidth(px=pref.frac, type="pct")
                else:
                    cell_kw["preferred_width"] = CellPreferredWidth(
                        px=round2(twips_to_px(pref.twips)), type="abs"
                    )
            if ir_cell.v_align:
                cell_kw["v_align"] = ir_cell.v_align
            if ir_cell.text_direction:
                cell_kw["text_direction"] = ir_cell.text_direction
            if ir_cell.no_wrap:
                cell_kw["no_wrap"] = True
            if ir_cell.fit_text:
                cell_kw["fit_text"] = True
            if ir_cell.hide_mark:
                cell_kw["hide_mark"] = True
            if ir_cell.cell_change_xml:
                cell_kw["cell_change_xml"] = ir_cell.cell_change_xml
            if ir_cell.cell_mark_xml:
                cell_kw["cell_mark_xml"] = ir_cell.cell_mark_xml
            if ir_cell.cnf_style:
                cell_kw["cnf_style"] = ir_cell.cnf_style
            return TableCell(**cell_kw)

        # Column count: the widest row by grid columns. Merge-continuation cells are
        # still present in their rows, so every row sums to the full width.
        # gridBefore/gridAfter are column gaps - they reserve grid columns but
        # carry no cells - so the grid width budget counts them alongside the
        # cells, and each row's cells are placed starting after its gap.
        width = max(
            [1, *(
                (r.grid_before or 0)
                + sum(max(1, c.grid_span) for c in r.cells)
                + (r.grid_after or 0)
                for r in ir.rows
            )]
        )

        # owner[col] = the cell currently spanning down into column `col` (HTML
        # rowspan). A w:vMerge="continue" cell is dropped and bumps its owner's
        # rowSpan; the row simply omits a cell for those columns.
        owner: list[TableCell | None] = [None] * width
        placed_rows: list[list[PlacedCell]] = []
        for ri, ir_row in enumerate(ir.rows):
            placed: list[PlacedCell] = []
            col = ir_row.grid_before or 0
            trailing_gap = ir_row.grid_after or 0
            for ir_cell in ir_row.cells:
                if col >= width:
                    break  # overflow beyond the declared grid - drop
                span = max(1, min(ir_cell.grid_span, width - col))
                if ir_cell.v_merge_continue:
                    o = owner[col]
                    if o is not None:
                        object.__setattr__(o, "row_span", (o.row_span or 1) + 1)
                    else:
                        self._warnings.add(
                            "cell-vmerge-orphan",
                            "A merged-cell continuation had no cell above to extend.",
                        )
                    # owner[col..] persists so deeper continuations find it
                    col += span
                    continue
                cell = build_cell(ir_cell)
                placed.append(
                    PlacedCell(
                        cell=cell, ir=ir_cell, start_row=ri, start_col=col, col_span=span
                    )
                )
                for k in range(span):
                    if col + k < width:
                        owner[col + k] = cell
                col += span
            # Genuinely short row (not rowspan holes): pad the trailing columns,
            # leaving the row's reserved gridAfter gap empty.
            pad_end = width - trailing_gap
            while col < pad_end:
                cell = TableCell(id=self._id(), blocks=(self.empty_paragraph(),))
                placed.append(
                    PlacedCell(cell=cell, ir=None, start_row=ri, start_col=col, col_span=1)
                )
                owner[col] = cell
                col += 1
            placed_rows.append(placed)

        # Borders/shading after all rows so each owner's rowSpan is final.
        styled = self._table_style(ir.style_id) if ir.style_id else ResolvedTableStyle()
        # Style-conditional shading (firstRow / band cells) as its own cascade
        # layer: direct cell > direct table > style-COND > style base (Word).
        # The style's conds come from the model table styles the pipeline built
        # from w:tblStylePr; a missing tblLook means Word's defaults
        # (firstRow + row banding on, per DEFAULT_TBL_LOOK).
        cond_map: dict[TableCond, TableCondProps] | None = None
        # Raw IR conds: the model CellBorders view drops an explicit
        # w:val="nil" cancel, so the border cascade also merges the raw
        # w:tblStylePr defs (in COND_ORDER) for each cell below.
        ir_conds: dict[str, TblCondDef] = {}
        band_sizes = (1, 1)
        look_flags: tuple[bool, bool, bool, bool, bool, bool] | None = None
        if ir.style_id and self._model_table_styles:
            style_def = self._model_table_styles.get(ir.style_id)
            if style_def is not None:
                cond_map = resolve_table_style(self._model_table_styles, ir.style_id)
                # Raw IR conds from the leaf style itself (nil cancels intact).
                # Conditional formatting rarely travels the basedOn chain, and
                # the merge order would need per-edge resolution there too.
                style_def_ir = (
                    self._style_data.styles.get(ir.style_id)
                    if self._style_data is not None
                    else None
                )
                if style_def_ir is not None:
                    ir_conds = style_def_ir.tbl_style_pr or {}
                band_sizes = (style_def.row_band_size or 1, style_def.col_band_size or 1)
                if ir.look is None:
                    look_flags = (True, False, False, False, True, False)
                else:
                    look_flags = (
                        bool(ir.look.first_row),
                        bool(ir.look.last_row),
                        bool(ir.look.first_col),
                        bool(ir.look.last_col),
                        bool(ir.look.band_rows),
                        bool(ir.look.band_cols),
                    )
        # An explicitly-declared (even empty) w:tblBorders/w:tcBorders counts as
        # border info: the author chose "no borders", which must override the
        # renderer's default grid rather than fall through to it.
        has_border_info = (
            bool(styled.borders)
            or bool(ir.borders)
            or bool(ir.borders_specified)
            or any(
                c.borders or c.borders_specified
                for r in ir.rows
                for c in r.cells
            )
            or any(
                r.props is not None and r.props.row_borders is not None
                for r in ir.rows
            )
            or any(cd.borders is not None for cd in ir_conds.values())
        )
        row_count = len(ir.rows)
        for row in placed_rows:
            for p in row:
                cond_shd: MissingType | str | None = MISSING
                cond_borders_ir: IRBorders | None = None
                if cond_map is not None and look_flags is not None:
                    flags = cell_cond_flags(
                        p.start_row,
                        p.start_col,
                        row_count,
                        width,
                        first_row=look_flags[0],
                        last_row=look_flags[1],
                        first_col=look_flags[2],
                        last_col=look_flags[3],
                        band_rows=look_flags[4],
                        band_cols=look_flags[5],
                        row_band_size=band_sizes[0],
                        col_band_size=band_sizes[1],
                    )
                    shade = effective_cell_props(cond_map, flags).shading
                    if shade is not None:
                        cond_shd = shade
                    # Word's conditional-border priority is FIRST definition
                    # wins (the charter's Medium List 2 proves firstRow beats
                    # firstCol: the header keeps firstRow's bottom single while
                    # firstCol would nil it, and firstRow's right nil beats
                    # firstCol's inside column rule). Walk priority HIGH -> LOW
                    # with the accumulated record as `over`, so the first def
                    # keeps every edge it defines.
                    active = set(active_cond_types(flags))
                    for cond in _COND_BORDER_PRIORITY:
                        if cond not in active:
                            continue
                        cond_def = ir_conds.get(cond)
                        if cond_def is not None and cond_def.borders is not None:
                            cond_borders_ir = merge_borders(
                                cond_def.borders, cond_borders_ir
                            )
                self._style_cell(
                    p, ir, styled, has_border_info, width, row_count, cond_shd,
                    cond_borders_ir,
                )

        rows: list[TableRow] = []
        for ri, row in enumerate(placed_rows):
            row_gap_kw: dict[str, Any] = {}
            ir_gap_row = ir.rows[ri]
            if ir_gap_row.grid_before is not None:
                row_gap_kw["grid_before"] = ir_gap_row.grid_before
            if ir_gap_row.grid_after is not None:
                row_gap_kw["grid_after"] = ir_gap_row.grid_after
            if ir_gap_row.grid_before_width is not None:
                row_gap_kw["grid_before_width"] = _preferred_width(
                    ir_gap_row.grid_before_width
                )
            if ir_gap_row.grid_after_width is not None:
                row_gap_kw["grid_after_width"] = _preferred_width(ir_gap_row.grid_after_width)
            out = TableRow(cells=tuple(p.cell for p in row), **row_gap_kw)
            ir_props = ir.rows[ri].props if ri < len(ir.rows) else None
            if ir_props is not None:
                row_kw: dict[str, Any] = {}
                if ir_props.height_twips is not None and ir_props.height_rule:
                    row_kw["height"] = RowHeight(
                        value=round2(twips_to_px(ir_props.height_twips)),
                        rule=ir_props.height_rule,
                    )
                if ir_props.cant_split:
                    row_kw["cant_split"] = True
                if ir_props.tbl_header:
                    row_kw["repeat_header"] = True
                if ir_props.row_change_xml:
                    row_kw["row_change_xml"] = ir_props.row_change_xml
                if ir_props.tbl_prex_xml:
                    row_kw["tbl_prex_xml"] = ir_props.tbl_prex_xml
                if row_kw:
                    out = replace(out, props=RowProps(**row_kw))
            rows.append(out)

        table_kw: dict[str, Any] = {"id": self._id(), "revision": 0, "rows": tuple(rows)}
        # Table-style reference + active bands (the style itself goes to
        # Document.table_styles via build_table_styles; cells are baked above).
        if ir.style_id:
            table_kw["style_id"] = ir.style_id
        if ir.look is not None:
            table_kw["cond_overrides"] = TableCondOverrides(
                first_row=ir.look.first_row,
                last_row=ir.look.last_row,
                first_col=ir.look.first_col,
                last_col=ir.look.last_col,
                band_rows=ir.look.band_rows,
                band_cols=ir.look.band_cols,
            )
        # Always emit colFractions of the true width: dropped continuation cells mean
        # a row's cell count not equals the column count.
        table_kw["col_fractions"] = column_fractions(ir.col_widths_twips, width)
        if ir.width_mode and ir.width_mode != "fixed":
            table_kw["width_mode"] = ir.width_mode
        if ir.preferred_width_twips:
            table_kw["preferred_width"] = TablePreferredWidth(
                type="px", value=round2(twips_to_px(ir.preferred_width_twips))
            )
        elif ir.preferred_width_pct:
            table_kw["preferred_width"] = TablePreferredWidth(
                type="pct", value=ir.preferred_width_pct
            )
        if ir.align and ir.align != "left":
            table_kw["align"] = ir.align
        # Minor & advanced table props: indent + RTL column order drive
        # layout; overlap/caption/description round-trip as metadata.
        if ir.indent_twips:
            table_kw["indent_px"] = round2(twips_to_px(ir.indent_twips))
        if ir.bidi_visual:
            table_kw["bidi_visual"] = True
        if ir.overlap:
            table_kw["overlap"] = ir.overlap
        if ir.float_props is not None:
            f = ir.float_props
            _px = lambda v: round2(twips_to_px(v)) if v is not None else None  # noqa: E731
            table_kw["float_props"] = TableFloat(
                horz_anchor=f.horz_anchor,
                vert_anchor=f.vert_anchor,
                left_offset_px=_px(f.left_offset_twips),
                top_offset_px=_px(f.top_offset_twips),
                left_align=f.left_align,
                top_align=f.top_align,
                left_from_text_px=_px(f.left_from_text_twips),
                right_from_text_px=_px(f.right_from_text_twips),
                top_from_text_px=_px(f.top_from_text_twips),
                bottom_from_text_px=_px(f.bottom_from_text_twips),
            )
        if ir.caption:
            table_kw["caption"] = ir.caption
        if ir.description:
            table_kw["description"] = ir.description
        # Table-level defaults (w:tblBorders/w:shd/w:tblCellMar). Cascaded onto the
        # cells above for layout/paint; retained here so export re-emits them at
        # tblPr level rather than only as the baked per-cell copies.
        def_borders = table_borders_from_ir(ir.borders)
        if def_borders:
            table_kw["default_borders"] = def_borders
        # An explicitly-declared but empty/all-none w:tblBorders ("no borders") still
        # round-trips its container: keep an empty CellBorders so export re-emits the
        # <w:tblBorders/> intent.
        elif ir.borders_specified:
            table_kw["default_borders"] = TableBorders()
        if ir.shd:
            table_kw["default_shading"] = ir.shd
        if ir.cell_margin_twips is not None:
            m = ir.cell_margin_twips
            _def_mar = margin_twips_to_px(
                TwipsBox(
                    top=WORD_CELL_MARGIN_TWIPS["top"] if m.top is None else m.top,
                    right=WORD_CELL_MARGIN_TWIPS["right"] if m.right is None else m.right,
                    bottom=WORD_CELL_MARGIN_TWIPS["bottom"] if m.bottom is None else m.bottom,
                    left=WORD_CELL_MARGIN_TWIPS["left"] if m.left is None else m.left,
                )
            )
            table_kw["default_cell_margin"] = CellMargin(
                top=_def_mar.top,
                right=_def_mar.right,
                bottom=_def_mar.bottom,
                left=_def_mar.left,
            )
        if ir.tbl_change_xml:
            table_kw["tbl_change_xml"] = ir.tbl_change_xml

        return TableBlock(**table_kw)

    def _equation_block(self, b: Any) -> EquationBlock:
        scale = b.scale
        if b.paragraph_style_id is not None and scale is None:
            effective = self._resolver.run(b.paragraph_style_id, IRRunProps())
            size = (
                half_points_to_px(effective.size_half_points)
                if effective.size_half_points is not None
                else self._unsized_size_px or DEFAULT_CHAR.font_size_px
            )
            scale = size / EQUATION_DISPLAY_PX
        elif b.inherit_default_size and scale is None:
            effective = self._resolver.run(None, IRRunProps())
            if effective.size_half_points is not None:
                scale = half_points_to_px(effective.size_half_points) / EQUATION_DISPLAY_PX
        return EquationBlock(
            id=self._id(),
            revision=0,
            equation=MathEquation(root=b.root, display=b.display),
            align=b.align if b.align is not None else "center",
            scale=scale,
        )

    # --- section ----------------------------------------------------------------

    def map_section(self, ir: IRSection | None) -> SectionProps:
        kw: dict[str, Any]
        if ir is None:
            kw = {
                "page_width_px": DEFAULT_SECTION.page_width_px,
                "page_height_px": DEFAULT_SECTION.page_height_px,
                "margin_px": replace(DEFAULT_SECTION.margin_px),
            }
        else:
            kw = {
                "page_width_px": (
                    round2(twips_to_px(ir.page_width_twips))
                    if ir.page_width_twips is not None
                    else DEFAULT_SECTION.page_width_px
                ),
                "page_height_px": (
                    round2(twips_to_px(ir.page_height_twips))
                    if ir.page_height_twips is not None
                    else DEFAULT_SECTION.page_height_px
                ),
                "margin_px": (
                    _page_margins(ir.margin_twips)
                    if ir.margin_twips is not None
                    else replace(DEFAULT_SECTION.margin_px)
                ),
            }
            if ir.columns is not None:
                kw["columns"] = ir_columns_to_model(ir.columns)
            if ir.page_number_start is not None:
                kw["page_number_start"] = ir.page_number_start
            if ir.page_number_format is not None:
                kw["page_number_format"] = ir.page_number_format
            if ir.page_number_set:
                kw["page_number_set"] = True
            if ir.header_dist_twips is not None:
                kw["header_distance_px"] = round2(twips_to_px(ir.header_dist_twips))
            if ir.footer_dist_twips is not None:
                kw["footer_distance_px"] = round2(twips_to_px(ir.footer_dist_twips))
            if ir.gutter_twips is not None:
                kw["gutter_px"] = round2(twips_to_px(ir.gutter_twips))
            if ir.page_borders is not None:
                kw["page_borders"] = ir_page_borders_to_model(ir.page_borders)
            if ir.line_numbering is not None:
                kw["line_numbering"] = ir_line_numbering_to_model(ir.line_numbering)
            if ir.break_type is not None:
                kw["break_type"] = ir.break_type
            if ir.sect_change_xml is not None:
                kw["sect_change_xml"] = ir.sect_change_xml
            if ir.footnote_pr_xml is not None:
                kw["footnote_pr_xml"] = ir.footnote_pr_xml
            if ir.endnote_pr_xml is not None:
                kw["endnote_pr_xml"] = ir.endnote_pr_xml
            if ir.doc_grid is not None:
                kw["doc_grid"] = ir_doc_grid_to_model(ir.doc_grid)
            if getattr(ir, "extra_xml", None):
                kw["extra_children"] = ir.extra_xml
            if ir.form_prot is not None:
                kw["form_prot"] = ir.form_prot
            if ir.text_direction is not None:
                kw["text_direction"] = ir.text_direction
            if ir.valign is not None:
                kw["valign"] = ir.valign
            if ir.title_pg:
                kw["title_pg"] = True
        return SectionProps(**kw)

    # --- cross-story collectors -------------------------------------------------

    def lists(self) -> dict[str, ListDefinition]:
        for num_id in self._numbering:
            self._list_def_for(num_id)
        return {k: self._used_lists[k] for k in ordered_keys(self._used_lists)}

    def bookmarks(self) -> dict[str, BookmarkRange]:
        out: dict[str, BookmarkRange] = {}
        for key, start in self._bookmark_starts.items():
            end = self._bookmark_ends.get(key)
            out[start.name] = BookmarkRange(
                start=start.pos, end=start.pos if end is None else end
            )
        return out

    def comment_ranges(self) -> dict[str, tuple[DocPosition, DocPosition]]:
        """
        Comment id → its anchor range. A comment whose end never appeared (a
        malformed package, or a range still open at end of story) degrades to a
        zero-width range at its start so the package comment survives; a comment
        with no start at all has no anchor and is dropped from this record - the
        pipeline keeps its text anyway.
        """
        out: dict[str, tuple[DocPosition, DocPosition]] = {}
        for key, start in self._comment_starts.items():
            end = self._comment_ends.get(key)
            out[key] = (start, start if end is None else end)
        return out

    def revisions(self) -> dict[str, RevisionDef]:
        """
        Tracked change id → its record. An insertion whose end never appeared
        degrades to a point at its start (the text is already in the document,
        so the range is best-effort); a change with no start at all has no
        anchor and is dropped from this record.
        """
        out: dict[str, RevisionDef] = {}
        for key, start in self._revision_starts.items():
            meta = self._revision_meta.get(key)
            if meta is None:
                continue
            end = self._revision_ends.get(key)
            out[key] = RevisionDef(
                kind=meta.tag,
                author=meta.author,
                date=meta.date,
                text=meta.text,
                start=start,
                end=start if end is None else end,
                range_id=meta.range_id,
            )
        return out

    def footnote_refs(self) -> tuple[NoteRef, ...]:
        return tuple(
            NoteRef(docx_id=docx_id, note_id=f"fn{docx_id}")
            for docx_id in self._footnote_order
        )

    def endnote_refs(self) -> tuple[NoteRef, ...]:
        return tuple(
            NoteRef(docx_id=docx_id, note_id=f"en{docx_id}")
            for docx_id in self._endnote_order
        )

    def mid_section_bands(self) -> tuple[tuple[SectionPatch, Any, Any, bool], ...]:
        return tuple(self._mid_section_bands)

    def toc_field(self) -> TocFieldRef | None:
        return self._toc_anchor


def _last_paragraph_of(mapped: Sequence[Block]) -> Paragraph | None:
    for b in reversed(mapped):
        if isinstance(b, Paragraph):
            return b
    return None


def _map_shape_fill(fill: Any) -> ShapeFill:
    if isinstance(fill, IRShapeFillNone):
        return ShapeFillNone()
    if isinstance(fill, IRShapeFillSolid):
        return ShapeFillSolid(color=fill.color)
    return ShapeFillSolid(color=fill.color)


def create_mapper(
    warnings: WarningSink,
    resolver: StyleResolver,
    sdts: dict[str, IRSdtProps] | None = None,
    numbering: NumberingData | None = None,
    table_style: Callable[[str], ResolvedTableStyle] | None = None,
    ref_pg_size: RefPgSize | None = None,
    ref_section_own: RefSectionOwn | None = None,
    has_style_definitions: bool = False,
    table_styles: dict[str, TableStyle] | None = None,
    style_data: StylesData | None = None,
    note_numbering: tuple[NoteNumberFormat, NoteNumberFormat] | None = None,
) -> Mapper:
    """``ref_pg_size`` is the document (body) section's page size in twips - section breaks that
    match it are geometry-preserving and flow rather than forcing a page. ``ref_section_own``
    is the body section's non-inheriting OWN properties (line numbering, page-number restart);
    the body sectPr describes the LAST section, so it's the "following section" for the final
    in-paragraph break - would stop those properties bleeding backward across a dropped break.
    ``has_style_definitions`` reports whether the document actually defines any styles; it
    selects Word's 10pt size for runs that resolve no w:sz (documented on
    ``WORD_UNSPECIFIED_SIZE_PX``) over the bare-document 12pt. ``table_styles`` is the
    """
    return Mapper(
        warnings=warnings,
        resolver=resolver,
        sdts={} if sdts is None else sdts,
        numbering=EMPTY_NUMBERING if numbering is None else numbering,
        table_style=(lambda _sid: ResolvedTableStyle()) if table_style is None else table_style,
        ref_pg_size=ref_pg_size,
        ref_section_own=ref_section_own,
        has_style_definitions=has_style_definitions,
        table_styles=table_styles,
        style_data=style_data,
        note_numbering=note_numbering,
    )
