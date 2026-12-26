# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""End-to-end ``.doc`` import: bytes ->:class:`~solidwriting.model.document.Document`."""

from __future__ import annotations

import base64
import bisect
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal, cast

from unified_libs.cfb.cfb import CfbFile
from unified_libs.msdoc.comments import (
    comment_bodies,
    dttm_to_iso,
    read_atrd_extra,
    read_author_names,
    read_plcfand_ref,
    read_plcfand_txt,
)
from unified_libs.msdoc.errors import DocError, EncryptedDocError
from unified_libs.msdoc.ffn import read_font_names
from unified_libs.msdoc.fib import (
    PAIR_PLC_SPA_HDR,
    PAIR_PLC_SPA_MOM,
    PAIR_PLCFHDRTXBX_TXT,
    PAIR_PLCFTXBX_TXT,
    Fib,
    parse_fib,
)
from unified_libs.msdoc.fkp import ChpxRun, PapxRun, read_chpx_fkp, read_papx_fkp
from unified_libs.msdoc.footnotes import (
    footnote_bodies,
    read_plcfend_ref,
    read_plcfend_txt,
    read_plcffnd_txt,
)
from unified_libs.msdoc.hdd import BAND_FIELDS, LEAD_MARKERS, read_plcf_hdd, section_bands
from unified_libs.msdoc.lists import read_plf_lfo, read_plf_lst
from unified_libs.msdoc.officeart import (
    OfficeArtInlineShape,
    parse_dgg_picture_map,
    parse_inline_officeart_shape,
)
from unified_libs.msdoc.pic import decode_picture
from unified_libs.msdoc.piece import Piece, extract_range, read_pieces
from unified_libs.msdoc.sepx import read_geometry, read_mirror_margins
from unified_libs.msdoc.sprm import (
    SPRM_CCV,
    SPRM_CFBOLD,
    SPRM_CFCAPS,
    SPRM_CFITALIC,
    SPRM_CFSMALLCAPS,
    SPRM_CFSTRIKE,
    SPRM_CFVANISH,
    SPRM_CHIGHLIGHT,
    SPRM_CHPS,
    SPRM_CICO,
    SPRM_CISS,
    SPRM_CKUL,
    SPRM_CPICLOCATION,
    SPRM_CRGFTC0,
    SPRM_CRGFTC2,
    SPRM_CRGFTC3,
    SPRM_CRGLID0,
    SPRM_CRGLID0_80,
    SPRM_PCHGTABS_PAPX,
    SPRM_PDXALEFT,
    SPRM_PDXALEFT1,
    SPRM_PDXALEFT80,
    SPRM_PDXALEFT180,
    SPRM_PDXARIGHT,
    SPRM_PDXARIGHT80,
    SPRM_PDYAAFTER,
    SPRM_PDYABEFORE,
    SPRM_PDYALINE,
    SPRM_PFINTABLE,
    SPRM_PFKEEP,
    SPRM_PFKEEPFOLLOW,
    SPRM_PFPAGEBREAKBEFORE,
    SPRM_PFTTP,
    SPRM_PFWIDOWCONTROL,
    SPRM_PILFO,
    SPRM_PILVL,
    SPRM_PJC,
    SPRM_PJC80,
    SPRM_TDEFTABLE,
    SPRM_TMERGE,
    SPRM_TSPLIT,
    SPRM_TVERTMERGE,
    Prl,
)
from unified_libs.msdoc.stsh import StdStyle, primary_name, read_stsh, style_id_for
from unified_libs.msdoc.tap import Tap, effective_table_definition
from unified_libs.msdoc.txbx import SpaAnchor, TxbxBox, pair_boxes, read_spa, read_txbx_boxes
from unified_libs.ooxml.units import round2, twips_to_px

from solidwriting.formats.doc._helpers import (
    brc80_to_border,
    build_doc_lists,
    decode_chg_tabs_papx,
    decode_row_props_and_styling,
    lcid_to_bcp47,
    normalize_variable_grid_rows,
)
from solidwriting.formats.doc.field import parse_fields
from solidwriting.formats.metafile_shapes import metafile_to_shape_block
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Block,
    CellBorders,
    CharStyle,
    CommentDef,
    Document,
    FieldDef,
    ImageAnchor,
    ImageBlock,
    NoteBlock,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    RunLang,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
    SymbolGlyph,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.fields import parse_field_instruction
from solidwriting.model.lists import ListDefinition
from solidwriting.model.stylesheet import (
    NamedStyle,
    ResolvedStyle,
    Stylesheet,
    add_default_gallery,
    resolve_style,
)

__all__ = ["load_document"]

#: Media hand-off the pipeline plugs in (``io.docx`` MediaCollector.add).
#: When absent the importer inlines ``data:`` URLs and stays self-contained.
AddMedia = Callable[[bytes, str], str]

# --- geometry -------------------------------------------------------------

_TWIPS_PER_PX = 15.0
_PAGE_WIDTH_PX = 12240.0 / _TWIPS_PER_PX  # 816 (Letter, 8.5in @96dpi)
_PAGE_HEIGHT_PX = 15840.0 / _TWIPS_PER_PX  # 1056 (Letter, 11in)
_MARGIN_PX = 1440.0 / _TWIPS_PER_PX  # 96 (1in default margins)


def _twips(tw: int | None, default: float) -> float:
    """Twips -> rounded px with docx-mapper parity; absent SPRM -> default."""
    return default if tw is None else round2(twips_to_px(tw))

# --- sprm -> value tables -------------------------------------------------

#: OOXML's automatic-colour ico palette (1..16); index 0 = "auto" = inherit.
_ICO_HEX = (
    None,  # 0 auto
    "#000000",  # 1 black
    "#0000FF",  # 2 blue
    "#00FFFF",  # 3 cyan
    "#00FF00",  # 4 green
    "#FF00FF",  # 5 magenta
    "#FF0000",  # 6 red
    "#FFFF00",  # 7 yellow
    "#000080",  # 8 dark blue
    "#008080",  # 9 dark cyan
    "#008000",  # 10 dark green
    "#800080",  # 11 dark magenta
    "#800000",  # 12 dark red
    "#808000",  # 13 dark yellow
    "#808080",  # 14 dark grey
    "#C0C0C0",  # 15 light grey
    "#FFFFFF",  # 16 white
)

#: Highlight palette (1..16); index 0 = no highlight.
_HL_HEX = (
    None,  # 0 none
    "#000000",
    "#0000FF",
    "#00FFFF",
    "#00FF00",
    "#FF00FF",
    "#FF0000",
    "#FFFF00",
    "#FFFFFF",
    "#000080",
    "#008080",
    "#008000",
    "#800080",
    "#800000",
    "#808000",
    "#808080",
    "#C0C0C0",
)

#: Justification (sprmPJc operand) -> ParaStyle.align.
_ALIGN = ("left", "center", "right", "justify")

#: The classic family a F0xx private-use glyph renders in when the run has
#: no ``sprmCRgFtc3`` (ftcSym) slot - the same family knowledge the docx
#: side's ``bullet_glyph`` carries. Anything else in F0xx falls back to
#: ``"Symbol"`` (OOXML's default symbol face).
_PUA_FACE = {
    0xF0B7: "Symbol",
    0xF0A7: "Wingdings",
    0xF06F: "Wingdings",
    0xF0D8: "Wingdings",
    0xF0FC: "Wingdings",
}

# Characters that carry structure or are dropped.
_CH_PARA = "\r"
_CH_CELL = "\x07"
#: Field begin/separator/end, picture/drawn-object marks, footnote refs.
_SPECIAL = frozenset("\x01\x02\x03\x04\x05\x08\x13\x14\x15")
_CH_PIC = "\x01"
_CH_TAB = "\t"
_CH_LINE_BREAK = "\x0b"
_CH_PAGE_BREAK = "\x0c"

#: Autolink: a plain http(s) run in the corpus is a real URL (OOXML
#: writers typed it), so it gets the same CharStyle.link a HYPERLINK field
#: would carry. Trailing sentence punctuation is NOT part of the target.
_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_URL_TRAIL = ".,;:!?)]}>\"'…"


def _toggle(byte: int) -> bool:
    """OOXML toggle operand: 0x00/0x80 = off, 0x01/0x81 = on."""
    return bool(byte & 1)


def _le16(operand: bytes) -> int:
    return struct.unpack_from("<H", operand)[0]


def _le16_signed(operand: bytes) -> int:
    return struct.unpack_from("<h", operand)[0]


# --- style builders -------------------------------------------------------


def _char_changes(prls: tuple[Prl, ...], font_names: tuple[str, ...]) -> dict[str, object]:
    """CharStyle field deltas from one CHPX grpprl.

    Run assembly layers them onto a base style (``_char_style``) and
    ``_build_stylesheet`` stores them verbatim as ``NamedStyle.char`` -
    only what the grpprl actually changes, never baked-in defaults.
    """
    changes: dict[str, object] = {}
    for prl in prls:
        sprm, op = prl.sprm, prl.operand
        if sprm == SPRM_CFBOLD:
            changes["bold"] = _toggle(op[0])
        elif sprm == SPRM_CFITALIC:
            changes["italic"] = _toggle(op[0])
        elif sprm == SPRM_CFSTRIKE:
            changes["strikethrough"] = _toggle(op[0])
        elif sprm == SPRM_CFCAPS:
            changes["caps"] = _toggle(op[0])
        elif sprm == SPRM_CFSMALLCAPS:
            changes["small_caps"] = _toggle(op[0])
        elif sprm == SPRM_CFVANISH:
            changes["hidden"] = _toggle(op[0])
        elif sprm == SPRM_CKUL:
            changes["underline"] = op[0] != 0
        elif sprm == SPRM_CHPS:
            changes["font_size_px"] = _le16(op) * (2.0 / 3.0)  # half-points -> px
        elif sprm == SPRM_CISS:
            iss = op[0]
            changes["vertical_align"] = (
                None if iss == 0 else ("super" if iss == 1 else "sub")
            )
        elif sprm == SPRM_CICO:
            fill = _ICO_HEX[op[0]] if op[0] < len(_ICO_HEX) else None
            if fill is not None:
                changes["color"] = fill
        elif sprm == SPRM_CCV:
            # COLORREF: bytes arrive little-endian as R,G,B,0.
            changes["color"] = f"#{op[0]:02X}{op[1]:02X}{op[2]:02X}"
        elif sprm == SPRM_CHIGHLIGHT:
            fill = _HL_HEX[op[0]] if op[0] < len(_HL_HEX) else None
            if fill is not None:
                changes["highlight_color"] = fill
        elif sprm == SPRM_CRGFTC0:
            idx = _le16(op)
            if idx < len(font_names) and font_names[idx]:
                changes["font_family"] = font_names[idx]
        elif sprm == SPRM_CRGFTC2 and "font_family" not in changes:
            idx = _le16(op)
            if idx < len(font_names) and font_names[idx]:
                changes["font_family"] = font_names[idx]
        elif sprm in (SPRM_CRGLID0, SPRM_CRGLID0_80) and len(op) >= 2:
            bcp = lcid_to_bcp47(_le16(op))
            if bcp is not None:
                changes["lang"] = RunLang(val=bcp)
    return changes


def _doc_default_char_style(font_names: tuple[str, ...]) -> CharStyle:
    """MS-DOC default CHP font is ftc=0 (``font_names[0]``, typically Times New Roman)."""
    if font_names and font_names[0]:
        return replace(DEFAULT_CHAR_STYLE, font_family=font_names[0])
    return DEFAULT_CHAR_STYLE


def _char_style(
    prls: tuple[Prl, ...],
    font_names: tuple[str, ...],
    base: CharStyle | None = None,
) -> CharStyle:
    """Apply one CHPX grpprl on top of ``base`` (else the defaults).

    Empty grpprl (or no changes) keeps ``base`` untouched - the style's
    char half fills the run where the file says nothing.
    """
    target = _doc_default_char_style(font_names) if base is None else base
    changes = _char_changes(prls, font_names)
    if not changes:
        return target
    return replace(target, **changes)  # type: ignore[arg-type]


def _symbol_font_name(prls: tuple[Prl, ...], font_names: tuple[str, ...]) -> str | None:
    """The run's ``ftcSym`` font name (``sprmCRgFtc3``), when present.

    OOXML stores an F0xx private-use glyph under the regular font plus an
    ftcSym slot; the slot is absent in this corpus, so the caller falls back
    to :data:`_PUA_FACE`. Same 2-byte-index encoding as ``sprmCRgFtc0``.
    """
    prl = next((p for p in prls if p.sprm == SPRM_CRGFTC3), None)
    if prl is None or len(prl.operand) < 2:
        return None
    idx = _le16(prl.operand)
    if idx < len(font_names) and font_names[idx]:
        return font_names[idx]
    return None


def _first_pua(text: str) -> int | None:
    """First F0xx private-use code point in ``text``, if any (OOXML glyphs)."""
    for ch in text:
        cp = ord(ch)
        if 0xF000 <= cp <= 0xF0FF:
            return cp
    return None


def _para_changes(prls: tuple[Prl, ...]) -> dict[str, object]:
    """ParaStyle field deltas from one PAPX grpprl (see ``_char_changes``)."""
    changes: dict[str, object] = {}
    for prl in prls:
        sprm, op = prl.sprm, prl.operand
        if sprm in (SPRM_PJC, SPRM_PJC80):
            jc = op[0]
            if jc < len(_ALIGN):
                changes["align"] = _ALIGN[jc]
        elif sprm == SPRM_PDYABEFORE:
            changes["space_before_px"] = _le16_signed(op) / _TWIPS_PER_PX
        elif sprm == SPRM_PDYAAFTER:
            changes["space_after_px"] = _le16_signed(op) / _TWIPS_PER_PX
        elif sprm in (SPRM_PDXALEFT, SPRM_PDXALEFT80):
            changes["indent_left_px"] = _le16_signed(op) / _TWIPS_PER_PX
        elif sprm in (SPRM_PDXALEFT1, SPRM_PDXALEFT180):
            changes["indent_first_line_px"] = _le16_signed(op) / _TWIPS_PER_PX
        elif sprm in (SPRM_PDXARIGHT, SPRM_PDXARIGHT80):
            changes["indent_right_px"] = _le16_signed(op) / _TWIPS_PER_PX
        elif sprm == SPRM_PCHGTABS_PAPX:
            stops = decode_chg_tabs_papx(op)
            if stops:
                changes["tab_stops"] = stops
        elif sprm == SPRM_PFKEEP:
            changes["keep_lines_together"] = _toggle(op[0])
        elif sprm == SPRM_PFKEEPFOLLOW:
            changes["keep_with_next"] = _toggle(op[0])
        elif sprm == SPRM_PFPAGEBREAKBEFORE:
            changes["page_break_before"] = _toggle(op[0])
        elif sprm == SPRM_PFWIDOWCONTROL:
            changes["widow_control"] = _toggle(op[0])
        elif sprm == SPRM_PDYALINE:
            if len(op) >= 4:
                value = _le16_signed(op)
                multiple = _le16(op[2:4]) == 1
                if multiple and value:
                    changes["line_height"] = abs(value) / 240.0
                    changes["line_rule"] = None
                    changes["line_height_px"] = None
                elif not multiple and value:
                    changes["line_rule"] = "exact" if value < 0 else "atLeast"
                    changes["line_height_px"] = abs(value) / _TWIPS_PER_PX
    return changes


_DOC_DEFAULT_PARA_STYLE = replace(
    DEFAULT_PARA_STYLE, line_height=1.0, space_before_px=0.0, space_after_px=0.0
)


def _para_style(prls: tuple[Prl, ...], base: ParaStyle | None = None) -> ParaStyle:
    """Apply one PAPX grpprl on top of ``base`` (else the defaults)."""
    target = _DOC_DEFAULT_PARA_STYLE if base is None else base
    changes = _para_changes(prls)
    if not changes:
        return target
    return replace(target, **changes)  # type: ignore[arg-type]


@dataclass(frozen=True)
class _StyleCtx:
    """Per-import STSH lookup: paragraph istd -> id + chain-merged defaults."""

    sheet: Stylesheet
    ids: dict[int, str]  # paragraph istd -> NamedStyle.id
    resolved: dict[int, ResolvedStyle]  # istd -> resolve_style(sheet, id)


def _build_stylesheet(
    stds: tuple[StdStyle, ...], font_names: tuple[str, ...]
) -> tuple[Stylesheet | None, dict[int, str]]:
    """Turn decoded STDs into a docx-parity NamedStyle sheet (STSH -> model).

    Mirrors ``io.docx.map_to_model.build_stylesheet``: paragraph/character
    styles only (table/numbering slots drop), the deltas are exactly the
    grpprl changes the file makes (never baked-in defaults), basedOn
    survives only when the parent is included and of the same kind,
    default style first then casefolding name order, and a file with no
    ``fQFormat`` anywhere gets OOXML's usual gallery appended and the whole
    thing re-sorted. Returns the design and the paragraph istd -> id map
    (run-level character style refs need ``sprmCIstd``, out of scope).
    """
    if not stds:
        return None, {}
    para_ids: dict[int, str] = {}
    all_ids: dict[int, str] = {}
    used: set[str] = set()
    included: list[tuple[StdStyle, str]] = []
    for std in stds:
        if std.stk not in (1, 2):  # docx stylesheet carries para/char only
            continue
        sid0 = style_id_for(std.sti, std.name, std.istd)
        sid = sid0
        n = 1
        while sid in used:
            n += 1
            sid = f"{sid0}_{n}"
        used.add(sid)
        all_ids[std.istd] = sid
        if std.stk == 1:
            para_ids[std.istd] = sid
        included.append((std, sid))
    if not included:
        return None, {}
    by_istd = {std.istd: std for std, _sid in included}
    styles: list[NamedStyle] = []
    for std, sid in included:
        based_on: str | None = None
        if std.istd_base != 0x0FFF and std.istd_base != std.istd:
            parent = by_istd.get(std.istd_base)
            if parent is not None and parent.stk == std.stk:
                based_on = all_ids[std.istd_base]
        styles.append(
            NamedStyle(
                id=sid,
                name=primary_name(std.name) or sid,
                type="character" if std.stk == 2 else "paragraph",
                char=_char_changes(std.char_prls, font_names),
                para={} if std.stk == 2 else _para_changes(std.para_prls),
                based_on=based_on,
                quick=True if std.grfstd & 0x1000 else None,  # GRFSTD fQFormat
            )
        )
    # Default style first - the gallery reads top-to-bottom.
    default_sid = para_ids.get(0, styles[0].id)

    def _key(s: NamedStyle) -> tuple[int, str]:
        return (0 if s.id == default_sid else 1, s.name.casefold())

    styles.sort(key=_key)
    sheet = Stylesheet(styles=tuple(styles), default_style_id=default_sid)
    # No fQFormat anywhere -> OOXML's usual gallery (same rule as the docx
    # importer).
    if not any(s.quick for s in styles):
        sheet = add_default_gallery(sheet)
        sheet = replace(sheet, styles=tuple(sorted(sheet.styles, key=_key)))
    return sheet, para_ids


# --- byte-space lookup ----------------------------------------------------


class _FcLookup:
    """Binary-search a sorted list of FC/byte-range records by start."""

    __slots__ = ("_runs", "_starts")

    def __init__(self, runs: tuple[ChpxRun | PapxRun, ...]) -> None:
        self._runs = runs
        self._starts = [r.fc_start for r in runs]

    def at(self, byte: int) -> ChpxRun | PapxRun | None:
        i = bisect.bisect_right(self._starts, byte) - 1
        if i < 0:
            return None
        run = self._runs[i]
        return run if byte < run.fc_end else None


class _PieceLookup:
    """Binary-search the piece table by CP (replaces the linear scan)."""

    __slots__ = ("_pieces", "_starts")

    def __init__(self, pieces: tuple[Piece, ...]) -> None:
        self._pieces = pieces
        self._starts = [p.cp_start for p in pieces]

    def at(self, cp: int) -> Piece | None:
        i = bisect.bisect_right(self._starts, cp) - 1
        if i < 0:
            return None
        piece = self._pieces[i]
        return piece if cp < piece.cp_end else None


# --- mark walking ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Mark:
    """One structural mark (paragraph or cell) in the main story."""

    cp: int  # CP of the mark character itself
    is_cell: bool  # True = \x07 (cell mark), False = \r (paragraph mark)
    in_table: bool
    is_row_end: bool  # sprmPFTtp set -> this mark ends a table row
    tap: Tap | None  # sprmTDefTable of a row-end mark
    merge_uncertain: bool = False
    merge_reliable: bool = False
    plain_cell_mark: bool = False
    row_prls: tuple[Prl, ...] = ()


@dataclass(frozen=True, slots=True)
class _Picture:
    """One decoded picture or inline OfficeArt shape mark."""

    cp: int
    payload: bytes
    mime: str
    width: float
    height: float
    shape: OfficeArtInlineShape | None = None


class _Mint:
    """``i{n}`` id allocator (import-distinct prefix, see map_to_model)."""

    __slots__ = ("_n",)

    def __init__(self) -> None:
        self._n = 0

    def next(self) -> str:
        value = f"i{self._n}"
        self._n += 1
        return value


def _walk_marks(
    text: str,
    piece_lookup: _PieceLookup,
    papx_lookup: _FcLookup,
    fib: Fib,
    hidden: bytearray,
    start: int = 0,
    limit: int | None = None,
) -> list[_Mark]:
    """Collect every structural mark with its paragraph properties.

    Marks inside a hidden field instruction never split anything - the
    instruction text is dropped wholesale by the emitter. ``[start, limit)``
    narrows the scan to one story (default: the main story's CP range);
    header/footer stories pass their absolute band range instead.
    """
    if limit is None:
        limit = fib.ccp_text
    limit = min(limit, len(text))
    marks: list[_Mark] = []
    for cp in range(start, limit):
        ch = text[cp]
        if hidden[cp]:
            continue
        if ch not in (_CH_PARA, _CH_CELL):
            continue
        piece = piece_lookup.at(cp)
        if piece is None:
            continue
        run = papx_lookup.at(piece.byte_of(cp))
        prls: tuple[Prl, ...] = run.prls if run is not None else ()
        in_table = any(p.sprm == SPRM_PFINTABLE for p in prls)
        is_row_end = any(p.sprm == SPRM_PFTTP and _toggle(p.operand[0]) for p in prls)
        tap: Tap | None = None
        merge_uncertain = False
        if is_row_end:
            tap, merge_uncertain = effective_table_definition(prls)
        marks.append(
            _Mark(
                cp=cp,
                is_cell=ch == _CH_CELL,
                in_table=in_table,
                is_row_end=is_row_end,
                tap=tap,
                merge_uncertain=merge_uncertain,
                merge_reliable=(
                    is_row_end
                    and ch == _CH_CELL
                    and isinstance(run, PapxRun)
                    and run.istd == 0
                    and all(
                        p.sprm in (
                            SPRM_PFTTP, SPRM_PFINTABLE, SPRM_TDEFTABLE,
                            SPRM_TMERGE, SPRM_TSPLIT, SPRM_TVERTMERGE,
                        )
                        for p in prls
                    )
                ),
                plain_cell_mark=(
                    (run is None or (isinstance(run, PapxRun) and run.istd == 0))
                    and all(p.sprm == SPRM_PFINTABLE for p in prls)
                ),
                row_prls=prls if is_row_end else (),
            )
        )
    return marks


# --- paragraph assembly ---------------------------------------------------


def _sanitize(text: str) -> str:
    """Replace control characters the editor cannot paint with a space.

    ``\\t`` (tab) and the soft/page breaks survive as themselves - the
    renderer already lays them out; picture/field marks do not, so they
    become a single space to keep word boundaries intact. Field-instruction
    characters never reach here (parse_fields hides them first); strays do.
    """
    if not any(ch in _SPECIAL for ch in text):
        return text
    out: list[str] = []
    for ch in text:
        out.append(" " if ch in _SPECIAL else ch)
    return "".join(out)


def _autolink_runs(runs: tuple[Run, ...]) -> tuple[Run, ...]:
    """Stamp plain-text http(s) targets with ``CharStyle.link``.

    A bare URL in the story is a real link even without a
    HYPERLINK field. The pass works at the PARAGRAPH level because a .doc
    CHPX bin table can hand out one run per character (the corpus does),
    so a URL never sits inside a single run. Matches that touch a
    field-provided link are skipped (field links win); the trailing
    sentence punctuation stays OUT of the target.
    """
    if all(r.style.link is not None for r in runs):
        return runs
    text = "".join(r.text for r in runs)
    bounds: list[tuple[int, int, Run]] = []
    pos = 0
    for run in runs:
        bounds.append((pos, pos + len(run.text), run))
        pos += len(run.text)
    kept: list[tuple[int, int, str]] = []
    for match in _URL.finditer(text):
        url = match.group(0).rstrip(_URL_TRAIL)
        if not url:
            continue
        start, end = match.start(), match.start() + len(url)
        if any(
            b_start < end and b_end > start and run.style.link is not None
            for b_start, b_end, run in bounds
        ):
            continue  # inside a HYPERLINK field result - keep the field target
        kept.append((start, end, url))
    if not kept:
        return runs
    out: list[Run] = []
    pos = 0
    for run in runs:
        r_start, r_end = pos, pos + len(run.text)
        pos = r_end
        cuts = sorted(
            (max(s, r_start), min(e, r_end), url) for s, e, url in kept if s < r_end and e > r_start
        )
        cursor = r_start
        for c_start, c_end, url in cuts:
            if c_start > cursor:
                out.append(
                    Run(text=run.text[cursor - r_start : c_start - r_start], style=run.style)
                )
            link_style = replace(run.style, link=url)
            out.append(Run(text=run.text[c_start - r_start : c_end - r_start], style=link_style))
            cursor = c_end
        if cursor < r_end:
            out.append(Run(text=run.text[cursor - r_start :], style=run.style))
    return tuple(out)


def _runs_for_segment(
    text: str,
    cp_start: int,
    cp_end: int,
    piece_lookup: _PieceLookup,
    chpx_lookup: _FcLookup,
    font_names: tuple[str, ...],
    hidden: bytearray,
    links: tuple[tuple[int, int, str], ...],
    notes: dict[int, str] | None = None,
    end_notes: dict[int, str] | None = None,
    char_base: CharStyle | None = None,
    tokens: tuple[tuple[int, int, str], ...] = (),
) -> tuple[Run, ...]:
    """Split ``text[cp_start:cp_end]`` into runs sharing one CHPX record.

    Hidden cps are skipped outright (field instructions never render) and a
    HYPERLINK result zone stamps ``CharStyle.link`` onto the runs it covers.
    Runs WITHOUT a field link get plain-text http(s) targets stamped the
    same way (autolink) - see :func:`_autolink_pieces`. A ``\\\\x02``
    footnote reference in ``notes`` becomes a marker run carrying the note
    id and a superscript style (docx ``w:footnoteReference`` parity); the
    same mark in ``end_notes`` stamps ``endnote_ref`` instead (the two
    kinds are partitioned by PlcfendRef before this walk); any
    other ``\\\\x02`` falls through to ``_sanitize`` (-> space).
    """
    runs: list[Run] = []
    buf: list[str] = []
    cur_key: object = None
    cur_style: CharStyle | None = None
    cur_sym_font: str | None = None  # ftcSym slot of the current CHPX record
    link_idx = 0  # links are sorted by start; result zones are disjoint
    tok_idx = 0
    tok_emitted: set[int] = set()

    def flush() -> None:
        if buf and cur_style is not None:
            raw_text = _sanitize("".join(buf))
            style = cur_style
            pua = _first_pua(raw_text)
            if pua is not None:
                # OOXML keeps the F0xx glyph and renders it in a symbol face;
                # stamp the same text+font_family+SymbolGlyph contract the
                # symbol command and the docx mapper use (paint + w:sym).
                face = cur_sym_font or _PUA_FACE.get(pua, "Symbol")
                style = replace(
                    style,
                    font_family=f"{face}, sans-serif",
                    symbol=SymbolGlyph(font=face, char=f"{pua:04X}"),
                )
            runs.append(Run(text=raw_text, style=style))
        buf.clear()
    for cp in range(cp_start, cp_end):
        while tok_idx < len(tokens) and cp >= tokens[tok_idx][1]:
            tok_idx += 1
        if tok_idx < len(tokens) and tokens[tok_idx][0] <= cp < tokens[tok_idx][1]:
            if tok_idx not in tok_emitted:
                tok_emitted.add(tok_idx)
                piece = piece_lookup.at(cp)
                run_t: ChpxRun | None = (
                    chpx_lookup.at(piece.byte_of(cp))  # type: ignore[assignment]
                    if piece is not None
                    else None
                )
                tok_style = _char_style(
                    run_t.prls if run_t is not None else (), font_names, char_base
                )
                flush()
                runs.append(Run(text=tokens[tok_idx][2], style=tok_style))
            continue
        if hidden[cp]:
            continue
        while link_idx < len(links) and cp >= links[link_idx][1]:
            link_idx += 1
        url: str | None = None
        if link_idx < len(links):
            start, end, candidate = links[link_idx]
            if start <= cp < end:
                url = candidate
        piece = piece_lookup.at(cp)
        run: ChpxRun | None = None
        if piece is not None:
            run = chpx_lookup.at(piece.byte_of(cp))  # type: ignore[assignment]
        key: object = (id(run) if run is not None else 0, url)
        if key != cur_key:
            flush()
            cur_key = key
            prls: tuple[Prl, ...] = run.prls if run is not None else ()
            style = _char_style(prls, font_names, char_base)
            cur_style = replace(style, link=url) if url is not None else style
            cur_sym_font = _symbol_font_name(prls, font_names)
        note_id = notes.get(cp) if notes is not None else None
        end_id = end_notes.get(cp) if end_notes is not None else None
        marker = end_id if end_id is not None else note_id
        if text[cp] == "\x02" and marker is not None and cur_style is not None:
            flush()
            runs.append(
                Run(
                    text=marker[2:],  # "fn12"/"en3" -> the painted number
                    style=replace(
                        cur_style,
                        footnote_ref=None if end_id is not None else marker,
                        endnote_ref=end_id,
                        vertical_align="super",
                    ),
                )
            )
            continue
        buf.append(text[cp])
    flush()
    # Coalesce adjacent runs with identical plain CharStyle so words stay intact
    # across CHPX rsid/proof boundaries (preserving kerning and word wrapping).
    merged: list[Run] = []
    for r in runs:
        if not r.text:
            continue
        if (
            merged
            and merged[-1].style == r.style
            and r.style.symbol is None
            and r.style.footnote_ref is None
            and r.style.endnote_ref is None
            and not r.text.startswith("{")
            and not merged[-1].text.startswith("{")
        ):
            merged[-1] = Run(text=merged[-1].text + r.text, style=merged[-1].style)
        else:
            merged.append(r)
    return tuple(merged)


def _para_list_spec(prls: tuple[Prl, ...]) -> tuple[int | None, int]:
    """Extract ``(ilfo, ilvl)`` from a paragraph's PAPX PRLs."""
    ilfo: int | None = None
    ilvl = 0
    for prl in prls:
        if prl.sprm == SPRM_PILFO and len(prl.operand) >= 2:
            ilfo = _le16(prl.operand)
        elif prl.sprm == SPRM_PILVL and len(prl.operand) >= 1:
            ilvl = min(8, prl.operand[0])
    return ilfo, ilvl


def _paragraph(
    mint: _Mint,
    text: str,
    cp_start: int,
    cp_end: int,
    piece_lookup: _PieceLookup,
    chpx_lookup: _FcLookup,
    papx_lookup: _FcLookup,
    font_names: tuple[str, ...],
    hidden: bytearray,
    links: tuple[tuple[int, int, str], ...],
    field_id: str | None,
    notes: dict[int, str] | None = None,
    end_notes: dict[int, str] | None = None,
    styles: _StyleCtx | None = None,
    doc_lists: dict[str, ListDefinition] | None = None,
    tokens: tuple[tuple[int, int, str], ...] = (),
) -> Paragraph:
    """Build one ``Paragraph`` for the segment ``text[cp_start:cp_end]``."""
    # The paragraph's properties live on the mark's PAPX record.
    mark_byte: int | None = None
    if cp_end < len(text):
        piece = piece_lookup.at(cp_end)
        if piece is not None:
            mark_byte = piece.byte_of(cp_end)
    mark_run = papx_lookup.at(mark_byte) if mark_byte is not None else None
    mark_prls = mark_run.prls if mark_run is not None else ()
    # STSH layering: the style's resolved chain sits UNDER the file's own
    # prls (direct always wins - docx resolver.para/run parity), and the
    # paragraph carries its named_style ref whenever the PAPX names one.
    style_id: str | None = None
    res: ResolvedStyle | None = None
    if styles is not None and isinstance(mark_run, PapxRun):
        style_id = styles.ids.get(mark_run.istd)
        if style_id is not None:
            res = styles.resolved.get(mark_run.istd)
    para_style = _para_style(
        mark_prls,
        base=(
            replace(_DOC_DEFAULT_PARA_STYLE, **res.para)  # type: ignore[arg-type]
            if res is not None and res.para
            else None
        ),
    )
    if style_id is not None:
        para_style = replace(para_style, named_style=style_id)
    if doc_lists:
        ilfo, ilvl = _para_list_spec(mark_prls)
        if ilfo is not None and ilfo > 0:
            lid = str(ilfo)
            defn = doc_lists.get(lid)
            if defn is not None:
                lvl = defn.levels[min(ilvl, len(defn.levels) - 1)]
                has_explicit_left = any(
                    p.sprm in (SPRM_PDXALEFT, SPRM_PDXALEFT80) for p in mark_prls
                )
                delta = round2(para_style.indent_left_px - lvl.indent_left_px)
                para_style = replace(
                    para_style,
                    list=ParaListRef(list_id=lid, level=ilvl),
                    indent_left_px=delta if has_explicit_left else max(0.0, delta),
                    indent_first_line_px=0.0,
                )
    doc_default_char = _doc_default_char_style(font_names)
    char_base: CharStyle | None = None
    if res is not None and res.char:
        char_base = replace(doc_default_char, **res.char)  # type: ignore[arg-type]
    runs = _runs_for_segment(
        text,
        cp_start,
        cp_end,
        piece_lookup,
        chpx_lookup,
        font_names,
        hidden,
        links,
        notes,
        end_notes,
        char_base,
        tokens=tokens,
    )
    runs = _autolink_runs(runs)  # plain-text URLs, paragraph level
    if not runs:
        runs = (Run(text="", style=doc_default_char),)
    return Paragraph(
        id=mint.next(),
        revision=0,
        runs=runs,
        style=para_style,
        field_id=field_id,
    )


# --- pictures -------------------------------------------------------------


def _collect_pictures(
    text: str,
    hidden: bytearray,
    chpx_lookup: _FcLookup,
    piece_lookup: _PieceLookup,
    data_stream: bytes | None,
    warn: Callable[[str, str], None] | None = None,
) -> dict[int, _Picture]:
    """Decode every VISIBLE ``U+0001`` mark that carries a raster record.

    Marks inside field instructions are ignored (they hide with the
    instruction); marks without ``sprmCPicLocation``, pointing outside the
    Data stream or decoding to no known raster (vector drawings) are
    skipped - ``_sanitize`` keeps them as a space, like v1.
    """
    pics: dict[int, _Picture] = {}
    for cp, ch in enumerate(text):
        if ch != _CH_PIC or hidden[cp]:
            continue
        piece = piece_lookup.at(cp)
        if piece is None:
            continue
        run = chpx_lookup.at(piece.byte_of(cp))
        if run is None:
            continue
        loc_prl = next((p for p in run.prls if p.sprm == SPRM_CPICLOCATION), None)
        if loc_prl is None:
            continue
        if len(loc_prl.operand) < 4:
            if warn is not None:
                warn("doc-inline-object-skipped", "An inline object has a truncated data location.")
            continue
        if not data_stream:
            if warn is not None:
                warn("doc-inline-object-skipped", "An inline object's Data stream is missing.")
            continue
        (loc,) = struct.unpack_from("<i", loc_prl.operand)
        if loc < 0 or loc + 4 > len(data_stream):
            if warn is not None:
                warn("doc-inline-object-skipped", "An inline object has an invalid data location.")
            continue
        (total,) = struct.unpack_from("<I", data_stream, loc)
        if total < 8 or total > len(data_stream) - loc:
            if warn is not None:
                warn(
                    "doc-inline-object-skipped",
                    "An inline object has an invalid record length and was omitted.",
                )
            continue
        end = loc + total
        record = data_stream[loc:end]
        # PICF scaled display dimensions: dxaGoal/dyaGoal (twips) * mx/my / 1000.
        pic_w_px: float | None = None
        pic_h_px: float | None = None
        if len(record) >= 36:
            dxa_goal, dya_goal, mx, my = struct.unpack_from("<HHHH", record, 28)
            if dxa_goal > 0 and dya_goal > 0 and mx > 0 and my > 0:
                pic_w_px = round2(twips_to_px(dxa_goal * mx / 1000.0))
                pic_h_px = round2(twips_to_px(dya_goal * my / 1000.0))
        decoded = decode_picture(record)
        if decoded is not None:
            payload, mime, width, height = decoded
            pics[cp] = _Picture(
                cp=cp,
                payload=payload,
                mime=mime,
                width=pic_w_px if (pic_w_px and pic_w_px > 0) else float(width),
                height=pic_h_px if (pic_h_px and pic_h_px > 0) else float(height),
            )
            continue
        oa_shape = parse_inline_officeart_shape(record)
        if oa_shape is not None and pic_w_px and pic_h_px:
            pics[cp] = _Picture(
                cp=cp,
                payload=b"",
                mime="application/x-officeart-shape",
                width=max(pic_w_px, 1.0),
                height=max(pic_h_px, 1.0),
                shape=oa_shape,
            )
            continue
        if warn is not None:
            warn(
                "doc-inline-object-skipped",
                "An inline object could not be decoded and was omitted.",
            )
    return pics


def _image_block(mint: _Mint, pic: _Picture, add_media: AddMedia | None) -> Block:
    """One ``ImageBlock`` or vector ``ShapeBlock`` from a decoded picture mark."""
    if pic.shape is not None:
        oa = pic.shape
        return ShapeBlock(
            id=mint.next(),
            revision=0,
            geometry=ShapeGeometry(preset=cast(Any, oa.preset)),
            width_px=float(pic.width),
            height_px=float(pic.height),
            align="left",
            fill=ShapeFillSolid(color=oa.fill_color) if oa.fill_color else ShapeFillNone(),
            stroke=(
                ShapeStrokeSolid(color=oa.stroke_color, width_pt=oa.stroke_width_pt)
                if oa.stroke_color
                else ShapeStrokeNone()
            ),
        )
    if pic.mime in ("image/x-wmf", "image/x-emf"):
        vec = metafile_to_shape_block(
            mint.next(),
            pic.payload,
            float(pic.width),
            float(pic.height),
            add_media=add_media,
        )
        if vec is not None:
            return vec
    if add_media is not None:
        src = add_media(pic.payload, pic.mime)
    else:
        encoded = base64.b64encode(pic.payload).decode("ascii")
        src = f"data:{pic.mime};base64,{encoded}"
    return ImageBlock(
        id=mint.next(),
        revision=0,
        src=src,
        width_px=float(pic.width),
        height_px=float(pic.height),
        align="left",
    )


# --- table assembly -------------------------------------------------------


def _cell(
    mint: _Mint,
    blocks: tuple[Block, ...],
) -> TableCell:
    """One cell: its blocks (paragraphs, possibly a picture)."""
    return TableCell(id=mint.next(), blocks=blocks)


def _row(
    mint: _Mint,
    cells: tuple[TableCell, ...],
    tap: Tap | None,
) -> TableRow:
    """One row; the TAPX widths become ``TablePreferredWidth`` via col_fractions."""
    return TableRow(cells=cells, props=None)


def _rectangular_table_merges(
    rows: list[TableRow],
    details: list[tuple[Tap | None, bool, bool, tuple[bool, ...]]],
) -> tuple[TableRow, ...] | None:
    """Convert only complete, lossless rectangular merges on one shared grid."""
    if not rows or len(rows) != len(details):
        return None
    first_tap = details[0][0]
    if first_tap is None:
        return None
    edges = first_tap.rgdxa_center
    if any(right <= left for left, right in zip(edges, edges[1:], strict=False)):
        return None
    output: list[list[TableCell]] = []
    active: dict[tuple[int, int], tuple[int, int]] = {}
    restarts: set[tuple[int, int]] = set()
    continued: set[tuple[int, int]] = set()
    changed = False
    for ri, (row, detail) in enumerate(zip(rows, details, strict=True)):
        tap, uncertain, reliable, empty_cells = detail
        if (
            tap is None
            or uncertain
            or not reliable
            or tap.rgdxa_center != edges
            or len(row.cells) != tap.itc_mac
            or len(empty_cells) != tap.itc_mac
            or any(cell.other_flags or any(cell.borders) for cell in tap.tc80s)
        ):
            return None
        cells: list[TableCell] = []
        output.append(cells)
        next_active: dict[tuple[int, int], tuple[int, int]] = {}
        i = 0
        while i < len(row.cells):
            tc = tap.tc80s[i]
            horizontal = int(tc.f_first_merged) + 2 * int(tc.f_merged)
            if horizontal == 1:
                return None
            end = i + 1
            if horizontal >= 2:
                while end < len(row.cells):
                    following = tap.tc80s[end]
                    if not following.f_first_merged or following.f_merged:
                        break
                    if not empty_cells[end]:
                        return None
                    end += 1
                if end == i + 1:
                    return None
                changed = True
            vertical = int(tc.f_vert_merge) + 2 * int(tc.f_vert_restart)
            if vertical not in (0, 1, 3) or any(
                int(item.f_vert_merge) + 2 * int(item.f_vert_restart) != vertical
                for item in tap.tc80s[i:end]
            ):
                return None
            key = (i, end - i)
            if vertical == 1:
                anchor = active.get(key)
                if anchor is None or not all(empty_cells[i:end]):
                    return None
                origin_row, origin_index = anchor
                original = output[origin_row][origin_index]
                output[origin_row][origin_index] = replace(original, row_span=ri - origin_row + 1)
                next_active[key] = anchor
                continued.add(anchor)
                changed = True
            else:
                cell = row.cells[i]
                if end - i > 1:
                    cell = replace(cell, col_span=end - i)
                cells.append(cell)
                if vertical == 3:
                    anchor = (ri, len(cells) - 1)
                    next_active[key] = anchor
                    restarts.add(anchor)
            i = end
        active = next_active
    if not changed or restarts != continued:
        return None
    return tuple(replace(row, cells=tuple(cells)) for row, cells in zip(rows, output, strict=True))


def _table(
    mint: _Mint,
    rows: tuple[TableRow, ...],
    widths: tuple[int, ...] | None,
) -> TableBlock:
    """One table block. Column widths (twips) become ``col_fractions``."""
    fractions: tuple[float, ...] | None = None
    if widths and len(widths) > 1:
        total = float(sum(widths))
        if total > 0:
            fractions = tuple(max(w, 0) / total for w in widths)
    return TableBlock(
        id=mint.next(),
        revision=0,
        rows=rows,
        col_fractions=fractions,
        width_mode="fixed",
    )


# --- top-level ------------------------------------------------------------


def _tap_widths(tap: Tap) -> tuple[int, ...] | None:
    """Convert ``rgdxaCenter`` (absolute X positions) to per-column widths."""
    if len(tap.rgdxa_center) < 2:
        return None
    return tuple(
        tap.rgdxa_center[i + 1] - tap.rgdxa_center[i]
        for i in range(len(tap.rgdxa_center) - 1)
    )


def load_document(
    data: bytes,
    add_media: AddMedia | None = None,
    warn: Callable[[str, str], None] | None = None,
) -> Document:
    """Parse a legacy ``.doc`` buffer into an editor ``Document``.

    Raises :class:`~unified_libs.msdoc.errors.EncryptedDocError` when the FIB says the
    file is password-protected, and :class:`~unified_libs.msdoc.errors.DocError` (or
    :class:`~unified_libs.cfb.cfb.CfbError`) for anything else that is not a OOXML 97+
    binary document.
    """
    cfb = CfbFile(data)
    word_document = cfb.read("WordDocument")
    if word_document is None:
        raise DocError("The WordDocument stream is missing.")
    fib = parse_fib(word_document)
    if fib.f_encrypted:
        raise EncryptedDocError("The document is password-protected.")
    table_stream = cfb.read(fib.table_stream)
    if table_stream is None:
        raise DocError(f"The {fib.table_stream} stream is missing.")

    # One CP-indexed buffer for every story (bands, footnotes, text boxes):
    # text boxes): the piece table indexes main, ftn, hdd, mcr, atn, edn,
    # txbx and hdrTxbx in one continuous CP space (MS-DOC story order), so
    # everything below slices absolute ranges out of it. The main prefix is
    # byte-identical to extract_text; ccp_text <= 0 keeps its "" edge.
    story_end = (
        fib.ccp_text
        + fib.ccp_ftn
        + fib.ccp_hdd
        + fib.reserved3
        + fib.ccp_atn
        + fib.ccp_edn
        + fib.ccp_txbx
        + fib.ccp_hdr_txbx
    )
    text = _sanitize_full(
        extract_range(word_document, table_stream, fib, 0, story_end)
        if fib.ccp_text > 0
        else ""
    )
    pieces = read_pieces(table_stream, fib)
    chpx_runs = read_chpx_fkp(word_document, table_stream, fib)
    papx_runs = read_papx_fkp(word_document, table_stream, fib)
    font_names = read_font_names(table_stream, fib)
    doc_lists = build_doc_lists(
        read_plf_lst(table_stream, fib), read_plf_lfo(table_stream, fib)
    )

    # STSH named styles (STSH): decode guarded - a corrupt stylesheet
    # degrades to "no stylesheet" instead of killing the document.
    try:
        std_styles = read_stsh(table_stream, fib)
    except DocError:
        std_styles = ()
    sheet, style_ids = (
        _build_stylesheet(std_styles, font_names) if std_styles else (None, {})
    )
    style_ctx = (
        _StyleCtx(
            sheet=sheet,
            ids=style_ids,
            resolved={
                istd: resolve_style(sheet, sid) for istd, sid in style_ids.items()
            },
        )
        if sheet is not None
        else None
    )

    chpx_lookup = _FcLookup(chpx_runs)
    papx_lookup = _FcLookup(papx_runs)
    piece_lookup = _PieceLookup(pieces)
    mint = _Mint()

    # Field structure: instruction zones hide, HYPERLINK results link.
    spans = parse_fields(text, fib.ccp_text)
    hidden = bytearray(len(text))
    for start, end in spans.hidden:
        start = max(start, 0)
        end = min(end, len(text))
        if start < end:
            hidden[start:end] = b"\x01" * (end - start)

    # Custom field definitions (docx decide_custom_field parity): top-level
    # non-built-in fields register in Document.fields and the paragraph that
    # contains the field carries the id (block-level membership, docx
    # markBlock parity - a hidden instruction never splits a paragraph, so
    # every field lives entirely inside exactly one).
    field_defs: dict[str, FieldDef] = {}
    field_marks: list[tuple[int, str]] = []
    for n, (begin, instruction) in enumerate(spans.custom):
        fid = f"field{n}"
        field_defs[fid] = FieldDef(
            kind="custom",
            id=fid,
            instruction=instruction,
            name=parse_field_instruction(instruction).name,
        )
        field_marks.append((begin, fid))

    # Header/footer stories: hide each band's lead story markers and
    # field instructions before pictures/marks are collected, and remember
    # the absolute ranges + hyperlink results for assembly below. Band
    # custom fields are NOT registered in Document.fields (main-body
    # registry parity only) - a deliberate simplification. Slot order and
    # group selection: hdd.py (ODF 6/6 ground truth).
    band_ranges: list[
        tuple[str, int, int, tuple[tuple[int, int, str], ...], tuple[tuple[int, int, str], ...]]
    ] = []
    if len(text) == story_end:  # sanitisation kept CP alignment (no stray NULs)
        group = section_bands(read_plcf_hdd(table_stream, fib))
        story_base = fib.ccp_text + fib.ccp_ftn
        for field, (a, b) in zip(BAND_FIELDS, group, strict=False):
            abs_a = story_base + a
            abs_b = story_base + b
            if abs_b <= abs_a:
                continue
            band_text = text[abs_a:abs_b]
            lead = 0
            while lead < len(band_text) and band_text[lead] in LEAD_MARKERS:
                lead += 1
            if lead:
                hidden[abs_a : abs_a + lead] = b"\x01" * lead
            band_spans = parse_fields(band_text, len(band_text), field_tokens=True)
            for s, e in band_spans.hidden:
                s = max(s, 0)
                e = min(e, len(band_text))
                if s < e:
                    hidden[abs_a + s : abs_a + e] = b"\x01" * (e - s)
            band_links = tuple(
                (abs_a + s, abs_a + e, url) for s, e, url in band_spans.links
            )
            band_tokens = tuple(
                (abs_a + s, abs_a + e, tok) for s, e, tok in band_spans.tokens
            )
            band_ranges.append((field, abs_a, abs_b, band_links, band_tokens))

    # Footnote stories: a "\x02" reference in the main story links to its body interval in the
    # footnote story. The i-th visible reference pairs with the i-th PlcffndTxt body (docx
    # sequential-id parity -> "fn1", "fn2", ...). Hiding happens here, before pictures/marks:
    # each body's OWN leading "\x02" is its number placeholder (w:footnoteRef parity -
    # dropped, the renderer paints the number) and any field instruction inside a body hides
    # like a main-story one. Orphan bodies (no matching reference, e.g. one private sample)
    # stay unregistered, matching docx which only surfaces referenced notes. Body assembly is
    # deferred until after pictures are collected (below). Endnote references share the "\x02"
    end_ref_cps = (
        tuple(
            cp
            for cp in read_plcfend_ref(table_stream, fib)
            if not hidden[cp]
        )
        if len(text) == story_end
        else ()
    )
    note_marks: dict[int, str] = {}
    body_ranges: list[tuple[str, int, int, tuple[tuple[int, int, str], ...]]] = []
    if len(text) == story_end and fib.ccp_ftn > 0:
        end_ref_set = frozenset(end_ref_cps)
        ref_cps = [
            cp
            for cp in range(fib.ccp_text)
            if text[cp] == "\x02" and not hidden[cp] and cp not in end_ref_set
        ]
        bodies = footnote_bodies(read_plcffnd_txt(table_stream, fib))
        for i, (body_a, body_b) in enumerate(bodies):
            if i >= len(ref_cps):
                break  # no reference left - the body is an orphan, drop it
            abs_a = fib.ccp_text + body_a
            abs_b = fib.ccp_text + body_b
            if abs_b <= abs_a:
                continue
            note_id = f"fn{i + 1}"
            note_marks[ref_cps[i]] = note_id
            if text[abs_a] == "\x02":
                hidden[abs_a] = 1  # the body's own number placeholder
            body_text = text[abs_a:abs_b]
            body_spans = parse_fields(body_text, len(body_text))
            for s, e in body_spans.hidden:
                s = max(s, 0)
                e = min(e, len(body_text))
                if s < e:
                    hidden[abs_a + s : abs_a + e] = b"\x01" * (e - s)
            body_links = tuple(
                (abs_a + s, abs_a + e, url) for s, e, url in body_spans.links
            )
            body_ranges.append((note_id, abs_a, abs_b, body_links))

    # Endnote stories: the i-th visible PlcfendRef mark pairs with
    # the i-th PlcfendTxt body ("en1", "en2", ... docx sequential-id
    # parity). The story sits between the annotation and textbox stories;
    # bodies hide and assemble exactly like footnote bodies (below).
    end_marks: dict[int, str] = {}
    end_body_ranges: list[
        tuple[str, int, int, tuple[tuple[int, int, str], ...]]
    ] = []
    if len(text) == story_end and fib.ccp_edn > 0:
        edn_base = (
            fib.ccp_text + fib.ccp_ftn + fib.ccp_hdd + fib.reserved3 + fib.ccp_atn
        )
        end_bodies = footnote_bodies(read_plcfend_txt(table_stream, fib))
        for i, (body_a, body_b) in enumerate(end_bodies):
            if i >= len(end_ref_cps):
                break  # no reference left - the body is an orphan, drop it
            abs_a = edn_base + body_a
            abs_b = edn_base + body_b
            if abs_b <= abs_a:
                continue
            note_id = f"en{i + 1}"
            end_marks[end_ref_cps[i]] = note_id
            if text[abs_a] == "\x02":
                hidden[abs_a] = 1  # the body's own number placeholder
            body_text = text[abs_a:abs_b]
            body_spans = parse_fields(body_text, len(body_text))
            for s, e in body_spans.hidden:
                s = max(s, 0)
                e = min(e, len(body_text))
                if s < e:
                    hidden[abs_a + s : abs_a + e] = b"\x01" * (e - s)
            end_body_links = tuple(
                (abs_a + s, abs_a + e, url) for s, e, url in body_spans.links
            )
            end_body_ranges.append((note_id, abs_a, abs_b, end_body_links))

    # Annotation stories: the i-th visible 0x0005 reference in the main
    # story pairs with the i-th PlcfandTxt body. Ref markers hide (the docx
    # parser never emits a commentReference run, so there is no visible
    # marker text either); bodies hide and assemble like footnote bodies,
    # but flatten to a "\n"-joined string (CommentDef.body parity). Author/
    # initials come from ATRDPre10 + GrpXstAtnOwners, the date from the
    # AtrdExtra DTTM stamp; range anchors are NOT reconstructed
    # (start=end=None - the same degradation the docx pipeline accepts).
    # Orphan bodies stay unregistered, matching docx registry parity.
    comment_metas: dict[str, tuple[str, str | None, str | None]] = {}
    comment_body_ranges: list[
        tuple[str, int, int, tuple[tuple[int, int, str], ...]]
    ] = []
    if len(text) == story_end and fib.ccp_atn > 0:
        atn_base = fib.ccp_text + fib.ccp_ftn + fib.ccp_hdd + fib.reserved3
        and_refs = read_plcfand_ref(table_stream, fib)
        and_names = read_author_names(table_stream, fib)
        and_stamps = read_atrd_extra(table_stream, fib)
        c_bodies = comment_bodies(read_plcfand_txt(table_stream, fib))
        for ref in and_refs:
            if 0 <= ref.cp < len(text) and text[ref.cp] == "\x05":
                hidden[ref.cp] = 1  # anchor char: no visible marker run
        for i, (body_a, body_b) in enumerate(c_bodies):
            if i >= len(and_refs):
                break  # no reference left - the body is an orphan, drop it
            abs_a = atn_base + body_a
            abs_b = atn_base + body_b
            if abs_b <= abs_a:
                continue
            cid = str(i + 1)
            ref = and_refs[i]
            author = and_names[ref.ibst] if ref.ibst < len(and_names) else ""
            date = (
                dttm_to_iso(and_stamps[i]) if i < len(and_stamps) else None
            )
            comment_metas[cid] = (author, ref.initials, date)
            if text[abs_a] == "\x05":
                hidden[abs_a] = 1  # the body's own marker (w:commentRef parity)
            body_text = text[abs_a:abs_b]
            body_spans = parse_fields(body_text, len(body_text))
            for s, e in body_spans.hidden:
                s = max(s, 0)
                e = min(e, len(body_text))
                if s < e:
                    hidden[abs_a + s : abs_a + e] = b"\x01" * (e - s)
            body_links = tuple(
                (abs_a + s, abs_a + e, url) for s, e, url in body_spans.links
            )
            comment_body_ranges.append((cid, abs_a, abs_b, body_links))

    # Text box stories: every box's content lives in the txbx/hdrTxbx
    # story and hangs off a "\x08" anchor in the main/header story (PlcfSpa).
    # Anchors hide here (invisible, docx wp:anchor parity), box<->anchor
    # binding is lid-first (fallbacks in txbx.py), and each box's own field
    # instruction zones (SEQ Figure ...) hide like a band's. DggInfo/MS-ODRAW
    # group parsing stays out of scope - member boxes reuse the container
    # anchor instead. Shape assembly is deferred until pictures are in.
    hdd_base = fib.ccp_text + fib.ccp_ftn
    txbx_base = hdd_base + fib.ccp_hdd + fib.reserved3 + fib.ccp_atn + fib.ccp_edn
    box_jobs: list[tuple[int, TxbxBox, SpaAnchor, tuple[tuple[int, int, str], ...]]] = []
    main_spas: tuple[SpaAnchor, ...] = ()
    hdr_spas: tuple[SpaAnchor, ...] = ()
    paired_lids: set[int] = set()
    if len(text) == story_end:
        main_spas = read_spa(table_stream, fib, PAIR_PLC_SPA_MOM)
        hdr_spas = read_spa(table_stream, fib, PAIR_PLC_SPA_HDR)
        anchor_cps = [s.cp for s in main_spas]
        anchor_cps += [hdd_base + s.cp for s in hdr_spas]
        for cp in anchor_cps:
            if 0 <= cp < len(text) and text[cp] == "\x08":
                hidden[cp] = 1
        main_pairs = pair_boxes(
            read_txbx_boxes(table_stream, fib, PAIR_PLCFTXBX_TXT, txbx_base),
            main_spas,
        )
        hdr_pairs = pair_boxes(
            read_txbx_boxes(
                table_stream, fib, PAIR_PLCFHDRTXBX_TXT, txbx_base + fib.ccp_txbx
            ),
            hdr_spas,
        )
        paired_lids = {spa.lid for _box, spa in main_pairs} | {spa.lid for _box, spa in hdr_pairs}
        jobs: list[tuple[int, TxbxBox, SpaAnchor]] = [
            (spa.cp, box, spa) for box, spa in main_pairs
        ]
        jobs += [(hdd_base + spa.cp, box, spa) for box, spa in hdr_pairs]
        for anchor_cp, box, spa in jobs:
            if not (0 <= box.cp_a < box.cp_b <= len(text)):
                continue
            box_text = text[box.cp_a : box.cp_b]
            box_spans = parse_fields(box_text, len(box_text))
            for s, e in box_spans.hidden:
                s = max(s, 0)
                e = min(e, len(box_text))
                if s < e:
                    hidden[box.cp_a + s : box.cp_a + e] = b"\x01" * (e - s)
            box_links = tuple(
                (box.cp_a + s, box.cp_a + e, url) for s, e, url in box_spans.links
            )
            box_jobs.append((anchor_cp, box, spa, box_links))

    pics = _collect_pictures(text, hidden, chpx_lookup, piece_lookup, cfb.read("Data"), warn)
    dgg_pics = parse_dgg_picture_map(word_document, table_stream, fib)

    # Each paired box becomes one ShapeBlock sized from its anchor's rect
    # (twips -> px), assembled from its own story slice - docx
    # mapper parity: a standalone block carrying a ShapeTextBody of the
    # box paragraphs. Floating OfficeArt picture shapes from DggInfo ride
    # the same anchor channels.
    shapes_main: list[tuple[int, Block]] = []
    shapes_hdr: list[tuple[int, Block]] = []
    if dgg_pics:
        for is_hdr, spa_list in ((False, main_spas), (True, hdr_spas)):
            for spa in spa_list:
                if spa.lid in paired_lids:
                    continue
                blip = dgg_pics.get(spa.lid)
                if blip is None or not blip.payload:
                    continue
                w_px = max(round2(twips_to_px(max(spa.right - spa.left, 0))), 1.0)
                h_px = max(round2(twips_to_px(max(spa.bottom - spa.top, 0))), 1.0)
                anchor_obj = ImageAnchor(
                    behind=spa.below_text,
                    offset_x_px=round2(twips_to_px(spa.left)),
                    offset_y_px=round2(twips_to_px(spa.top)),
                    rel_from_h=spa.rel_from_h,  # type: ignore[arg-type]
                    rel_from_v=spa.rel_from_v,  # type: ignore[arg-type]
                )
                wrap_kind: Literal["square", "block"] = (
                    "square" if spa.wrap_square else "block"
                )
                block: Block | None = None
                if blip.mime in ("image/x-wmf", "image/x-emf"):
                    block = metafile_to_shape_block(
                        mint.next(),
                        blip.payload,
                        w_px,
                        h_px,
                        add_media=add_media,
                        wrap=wrap_kind,
                        anchor=anchor_obj,
                    )
                if block is None and blip.mime not in ("image/x-wmf", "image/x-emf"):
                    if add_media is not None:
                        src = add_media(blip.payload, blip.mime)
                    else:
                        b64 = base64.b64encode(blip.payload).decode("ascii")
                        src = f"data:{blip.mime};base64,{b64}"
                    block = ImageBlock(
                        id=mint.next(),
                        revision=0,
                        src=src,
                        width_px=w_px,
                        height_px=h_px,
                        align="left",
                        wrap=wrap_kind,
                        anchor=anchor_obj,
                    )
                if block is not None:
                    if is_hdr:
                        shapes_hdr.append((hdd_base + spa.cp, block))
                    else:
                        shapes_main.append((spa.cp, block))
    for anchor_cp, box, spa, box_links in box_jobs:
        box_marks = _walk_marks(
            text,
            piece_lookup,
            papx_lookup,
            fib,
            hidden,
            start=box.cp_a,
            limit=box.cp_b,
        )
        box_blocks = _assemble(
            text,
            piece_lookup,
            box_marks,
            chpx_lookup,
            papx_lookup,
            font_names,
            mint,
            hidden,
            pics,
            box_links,
            (),
            add_media,
            start=box.cp_a,
            end=box.cp_b,
            styles=style_ctx,
            warn=warn,
        )
        paras = tuple(b for b in box_blocks if isinstance(b, Paragraph))
        shape = ShapeBlock(
            id=mint.next(),
            revision=0,
            geometry=ShapeGeometry(preset="rect"),
            width_px=round2(twips_to_px(max(spa.right - spa.left, 0))),
            height_px=round2(twips_to_px(max(spa.bottom - spa.top, 0))),
            align="left",
            text=ShapeTextBody(blocks=paras) if paras else None,
            wrap="square" if spa.wrap_square else "block",
            anchor=(
                ImageAnchor(
                    behind=spa.below_text,
                    offset_x_px=round2(twips_to_px(spa.left)),
                    offset_y_px=round2(twips_to_px(spa.top)),
                    rel_from_h=spa.rel_from_h,  # type: ignore[arg-type]
                    rel_from_v=spa.rel_from_v,  # type: ignore[arg-type]
                )
                if anchor_cp < hdd_base
                else None
            ),
        )
        bucket = shapes_main if anchor_cp < hdd_base else shapes_hdr
        bucket.append((anchor_cp, shape))

    marks = _walk_marks(text, piece_lookup, papx_lookup, fib, hidden)
    blocks = _assemble(
        text,
        piece_lookup,
        marks,
        chpx_lookup,
        papx_lookup,
        font_names,
        mint,
        hidden,
        pics,
        spans.links,
        tuple(field_marks),
        add_media,
        notes=note_marks,
        end_notes=end_marks,
        shapes=tuple(shapes_main),
        styles=style_ctx,
        warn=warn,
        doc_lists=doc_lists,
    )

    # Assemble each band story into SectionProps. Whitespace-only
    # paragraphs (stub leftovers like a lone "\r\r") drop out; a band with
    # nothing visible becomes None, like an absent docx header part.
    # Header-story shapes ride along: each lands in the band whose range
    # holds its anchor (nearest band when the anchor sits in a stub gap).
    shapes_by_band: dict[str, list[tuple[int, Block]]] = {
        field: [] for field, _a, _b, _links, _toks in band_ranges
    }
    for anchor_cp, hdr_item in shapes_hdr:
        host = next(
            (f for f, a, b, _links, _toks in band_ranges if a <= anchor_cp < b),
            None,
        )
        if host is None and band_ranges:
            host = min(
                band_ranges,
                key=lambda t: min(abs(t[1] - anchor_cp), abs(t[2] - anchor_cp)),
            )[0]
        if host is not None:
            shapes_by_band[host].append((anchor_cp, hdr_item))

    band_blocks: dict[str, tuple[Block, ...] | None] = {}
    for field, abs_a, abs_b, band_links, band_tokens in band_ranges:
        band_marks = _walk_marks(
            text, piece_lookup, papx_lookup, fib, hidden, start=abs_a, limit=abs_b
        )
        assembled = _assemble(
            text,
            piece_lookup,
            band_marks,
            chpx_lookup,
            papx_lookup,
            font_names,
            mint,
            hidden,
            pics,
            band_links,
            (),
            add_media,
            start=abs_a,
            end=abs_b,
            shapes=tuple(shapes_by_band.get(field, ())),
            styles=style_ctx,
            warn=warn,
            doc_lists=doc_lists,
            tokens=band_tokens,
        )
        kept = tuple(
            block
            for block in assembled
            if not (
                isinstance(block, Paragraph)
                and not any(r.text.strip() for r in block.runs)
            )
        )
        band_blocks[field] = kept or None

    # Assemble each footnote body into Document.footnotes. Only paragraphs
    # survive (tables in footnotes drop, docx pipeline parity); a body that
    # renders to nothing stays unregistered.
    footnote_blocks: dict[str, tuple[NoteBlock, ...]] = {}
    for note_id, abs_a, abs_b, body_links in body_ranges:
        body_marks = _walk_marks(
            text, piece_lookup, papx_lookup, fib, hidden, start=abs_a, limit=abs_b
        )
        assembled = _assemble(
            text,
            piece_lookup,
            body_marks,
            chpx_lookup,
            papx_lookup,
            font_names,
            mint,
            hidden,
            pics,
            body_links,
            (),
            add_media,
            start=abs_a,
            end=abs_b,
            styles=style_ctx,
            warn=warn,
        )
        paras = tuple(b for b in assembled if isinstance(b, Paragraph))
        if paras:
            footnote_blocks[note_id] = paras

    # Assemble each endnote body into Document.endnotes (docx parity: the
    # paragraph-only rule of footnote bodies applies).
    endnote_blocks: dict[str, tuple[NoteBlock, ...]] = {}
    for note_id, abs_a, abs_b, body_links in end_body_ranges:
        body_marks = _walk_marks(
            text, piece_lookup, papx_lookup, fib, hidden, start=abs_a, limit=abs_b
        )
        assembled = _assemble(
            text,
            piece_lookup,
            body_marks,
            chpx_lookup,
            papx_lookup,
            font_names,
            mint,
            hidden,
            pics,
            body_links,
            (),
            add_media,
            start=abs_a,
            end=abs_b,
            styles=style_ctx,
            warn=warn,
        )
        paras = tuple(b for b in assembled if isinstance(b, Paragraph))
        if paras:
            endnote_blocks[note_id] = paras

    # Assemble each comment body into a flat CommentDef.body string (docx
    # parse_comments parity: paragraph texts joined with "\n"). Bodies
    # with no paragraphs still register, with an empty body.
    comment_defs: dict[str, CommentDef] = {}
    for cid, abs_a, abs_b, body_links in comment_body_ranges:
        c_marks = _walk_marks(
            text, piece_lookup, papx_lookup, fib, hidden, start=abs_a, limit=abs_b
        )
        c_blocks = _assemble(
            text,
            piece_lookup,
            c_marks,
            chpx_lookup,
            papx_lookup,
            font_names,
            mint,
            hidden,
            pics,
            body_links,
            (),
            add_media,
            start=abs_a,
            end=abs_b,
            styles=style_ctx,
            warn=warn,
        )
        c_paras = [b for b in c_blocks if isinstance(b, Paragraph)]
        author, initials, date = comment_metas[cid]
        comment_defs[cid] = CommentDef(
            author=author,
            initials=initials,
            date=date,
            body="\n".join("".join(r.text for r in p.runs) for p in c_paras),
        )

    # Page geometry from the first section's Sepx: the real page
    # size, margins and header/footer distances replace the Letter/1in
    # placeholders. An absent SPRM keeps the old default (header/footer
    # distance falls back to None = center the band in the margin, like
    # a docx part without the pgMar attribute); mirror margins come from
    # the DopBase flag (False across the whole corpus).
    geom = read_geometry(word_document, table_stream, fib)
    hw = geom.header_distance_twips
    fw = geom.footer_distance_twips
    return Document(
        section=SectionProps(
            page_width_px=_twips(geom.page_width_twips, _PAGE_WIDTH_PX),
            page_height_px=_twips(geom.page_height_twips, _PAGE_HEIGHT_PX),
            margin_px=PageMargins(
                top=_twips(geom.margin_top_twips, _MARGIN_PX),
                right=_twips(geom.margin_right_twips, _MARGIN_PX),
                bottom=_twips(geom.margin_bottom_twips, _MARGIN_PX),
                left=_twips(geom.margin_left_twips, _MARGIN_PX),
            ),
            gutter_px=_twips(geom.gutter_twips, 0.0),
            header_distance_px=round2(twips_to_px(hw)) if hw is not None else None,
            footer_distance_px=round2(twips_to_px(fw)) if fw is not None else None,
            title_pg=True if geom.title_pg else None,
            page_number_start=geom.page_number_start,
            header=band_blocks.get("header"),
            header_even=band_blocks.get("header_even"),
            header_first=band_blocks.get("header_first"),
            footer=band_blocks.get("footer"),
            footer_even=band_blocks.get("footer_even"),
            footer_first=band_blocks.get("footer_first"),
        ),
        blocks=tuple(blocks),
        lists=doc_lists or None,
        fields=field_defs or None,
        footnotes=footnote_blocks or None,
        endnotes=endnote_blocks or None,
        comments=comment_defs or None,
        stylesheet=sheet,
        mirror_margins=read_mirror_margins(table_stream, fib),
    )


def _sanitize_full(text: str) -> str:
    """Normalise the decoded story: keep marks, drop stray NULs."""
    return text.replace("\x00", "")


def extract_main_story(word_document: bytes, table_stream: bytes, fib: Fib) -> str:
    """Decode the main story via the piece table (thin wrapper)."""
    from unified_libs.msdoc.piece import extract_text

    return extract_text(word_document, table_stream, fib)


def _assemble(
    text: str,
    piece_lookup: _PieceLookup,
    marks: list[_Mark],
    chpx_lookup: _FcLookup,
    papx_lookup: _FcLookup,
    font_names: tuple[str, ...],
    mint: _Mint,
    hidden: bytearray,
    pics: dict[int, _Picture],
    links: tuple[tuple[int, int, str], ...],
    field_marks: tuple[tuple[int, str], ...],
    add_media: AddMedia | None,
    start: int = 0,
    end: int | None = None,
    notes: dict[int, str] | None = None,
    end_notes: dict[int, str] | None = None,
    shapes: tuple[tuple[int, Block], ...] = (),
    styles: _StyleCtx | None = None,
    warn: Callable[[str, str], None] | None = None,
    doc_lists: dict[str, ListDefinition] | None = None,
    tokens: tuple[tuple[int, int, str], ...] = (),
) -> list[Block]:
    r"""Walk the marks and emit Paragraph / ImageBlock / TableBlock blocks.

    ``[start, end)`` narrows assembly to one story (default: whole text); a header/footer band
    passes its absolute range so segments outside it are never emitted. A trailing ``end``
    segment (text after the last mark) is flushed before table leftovers. ``notes`` maps
    footnote reference cps (``\\x02``) to their note id for marker runs. ``end_notes`` maps
    endnote reference cps to their note id the same way (PlcfendRef partitions the two kinds
    before assembly). ``shapes`` are (anchor cp, block) pairs: each drops in right after the
    """
    blocks: list[Block] = []
    seg_start = start
    pic_cps = tuple(sorted(pics))
    pending_shapes = sorted(shapes, key=lambda item: item[0])
    shape_at = 0

    # Table accumulation state.
    in_table = False
    row_cells: list[TableCell] = []
    cell_paras: list[Block] = []
    table_rows: list[TableRow] = []
    row_details: list[tuple[Tap | None, bool, bool, tuple[bool, ...]]] = []
    row_prls_list: list[tuple[Prl, ...]] = []
    row_empty_cells: list[bool] = []
    table_widths: tuple[int, ...] | None = None

    field_starts = tuple(begin for begin, _fid in field_marks)
    simple_pieces = all(piece.prm == 0 for piece in piece_lookup._pieces)

    def make_para(cp_start: int, cp_end: int) -> Paragraph:
        # First custom field starting inside this paragraph tags it.
        i = bisect.bisect_left(field_starts, cp_start)
        fid: str | None = None
        if i < len(field_marks) and field_marks[i][0] < cp_end:
            fid = field_marks[i][1]
        return _paragraph(
            mint,
            text,
            cp_start,
            cp_end,
            piece_lookup,
            chpx_lookup,
            papx_lookup,
            font_names,
            hidden,
            links,
            fid,
            notes,
            end_notes,
            styles,
            doc_lists,
            tokens,
        )

    def emit_segment(a: int, b: int) -> list[Block]:
        """Blocks for ``text[a:b]``, split around visible pictures and page breaks.

        A picture flushes the text before it only when that text has any
        visible character; MS-DOC hard page breaks (``\\x0c``) split into a
        following paragraph carrying ``page_break_before=True``; the trailing
        sub-segment always becomes a paragraph (v1 parity: every mark yields
        at least one paragraph).
        """
        out: list[Block] = []
        pending_page_break = False

        def emit_para_range(start: int, end: int, *, force_empty: bool) -> None:
            nonlocal pending_page_break
            pos = start
            while pos < end:
                pb = text.find("\x0c", pos, end)
                if pb == -1:
                    break
                if hidden[pb]:
                    pos = pb + 1
                    continue
                if pos < pb and not all(hidden[pos:pb]):
                    para = make_para(pos, pb)
                    if pending_page_break:
                        para = replace(
                            para,
                            style=replace(para.style, page_break_before=True),
                        )
                        pending_page_break = False
                    out.append(para)
                pending_page_break = True
                pos = pb + 1
            if force_empty or (pos < end and not all(hidden[pos:end])):
                para = make_para(pos, end)
                if pending_page_break:
                    para = replace(
                        para,
                        style=replace(para.style, page_break_before=True),
                    )
                    pending_page_break = False
                out.append(para)

        cur = a
        for pc in pic_cps:
            if pc < cur:
                continue
            if pc >= b:
                break
            emit_para_range(cur, pc, force_empty=False)
            out.append(_image_block(mint, pics[pc], add_media))
            cur = pc + 1
        if cur <= b:
            emit_para_range(cur, b, force_empty=True)
        return out

    def flush_shapes(hi: int) -> None:
        """Top-level: drop in every shape anchored at or before ``hi``."""
        nonlocal shape_at
        while shape_at < len(pending_shapes) and pending_shapes[shape_at][0] <= hi:
            blocks.append(pending_shapes[shape_at][1])
            shape_at += 1

    def flush_cell(empty: bool = False) -> None:
        nonlocal cell_paras
        if cell_paras:
            row_cells.append(_cell(mint, tuple(cell_paras)))
            row_empty_cells.append(empty)
            cell_paras = []

    def flush_row(
        tap: Tap | None,
        merge_uncertain: bool = False,
        merge_reliable: bool = False,
        row_prls: tuple[Prl, ...] = (),
    ) -> None:
        nonlocal table_rows, table_widths
        flush_cell()
        if row_cells:
            table_rows.append(_row(mint, tuple(row_cells), tap))
            row_details.append((tap, merge_uncertain, merge_reliable, tuple(row_empty_cells)))
            row_prls_list.append(row_prls)
            row_cells.clear()
            row_empty_cells.clear()
        if tap is not None and table_widths is None:
            table_widths = _tap_widths(tap)

    def flush_table() -> None:
        nonlocal in_table, table_rows, table_widths
        if table_rows:
            updated = _rectangular_table_merges(table_rows, row_details)
            merged = updated is not None
            if updated is not None:
                table_rows = list(updated)
            else:
                norm_rows, norm_widths = normalize_variable_grid_rows(
                    table_rows, [d[0] for d in row_details]
                )
                if norm_widths is not None:
                    table_rows = norm_rows
                    table_widths = norm_widths
            # Apply row heights, cell borders, vertical alignment, and cell shading.
            styled_rows: list[TableRow] = []
            for ri, row in enumerate(table_rows):
                r_prls = row_prls_list[ri] if ri < len(row_prls_list) else ()
                tap = row_details[ri][0] if ri < len(row_details) else None
                r_props, tbl_bdr, shadings = decode_row_props_and_styling(r_prls, tap)
                new_cells: list[TableCell] = []
                cells_changed = False
                for ci, cell in enumerate(row.cells):
                    c_kw: dict[str, object] = {}
                    if ci < len(shadings) and shadings[ci]:
                        c_kw["shading"] = shadings[ci]
                    if tap is not None and ci < len(tap.tc80s):
                        tc = tap.tc80s[ci]
                        if tc.vert_align == 1:
                            c_kw["v_align"] = "center"
                        elif tc.vert_align == 2:
                            c_kw["v_align"] = "bottom"
                        if any(tc.borders):
                            cb = CellBorders(
                                top=brc80_to_border(tc.borders[0:4]),
                                left=brc80_to_border(tc.borders[4:8]),
                                bottom=brc80_to_border(tc.borders[8:12]),
                                right=brc80_to_border(tc.borders[12:16]),
                            )
                            if any((cb.top, cb.right, cb.bottom, cb.left)):
                                c_kw["borders"] = cb
                    if "borders" not in c_kw and tbl_bdr is not None:
                        if any((tbl_bdr.top, tbl_bdr.right, tbl_bdr.bottom, tbl_bdr.left)):
                            c_kw["borders"] = tbl_bdr
                    if c_kw:
                        new_cells.append(replace(cell, **c_kw))  # type: ignore[arg-type]
                        cells_changed = True
                    else:
                        new_cells.append(cell)
                if r_props is not None or cells_changed:
                    styled_rows.append(
                        replace(
                            row,
                            cells=tuple(new_cells) if cells_changed else row.cells,
                            props=r_props if r_props is not None else row.props,
                        )
                    )
                else:
                    styled_rows.append(row)
            table_rows = styled_rows
            if warn is not None and not merged:
                for tap, uncertain, _reliable, _empty in row_details:
                    if uncertain:
                        warn(
                            "doc-table-merge-uncertain",
                            "Some .doc table merge properties could not be interpreted; "
                            "table formatting may be lost.",
                        )
                    elif tap is not None and any(
                        tc.f_first_merged or tc.f_merged or tc.f_vert_merge or tc.f_vert_restart
                        for tc in tap.tc80s
                    ):
                        warn(
                            "doc-table-merge-unsupported",
                            "Table merge flags in this .doc are not preserved; "
                            "merged cells may appear as separate cells.",
                        )
            blocks.append(_table(mint, tuple(table_rows), table_widths))
            table_rows = []
            row_details.clear()
            row_prls_list.clear()
        table_widths = None
        in_table = False

    for mark in marks:
        seg_end = mark.cp
        if seg_end < seg_start:
            seg_start = seg_end  # defensive: never go backwards
        # The row terminator follows the last cell mark. It is not itself an
        # empty cell; keep unexpected preceding text rather than dropping it.
        segment = (
            []
            if mark.is_row_end and seg_start == seg_end
            else emit_segment(seg_start, seg_end)
        )

        if mark.is_cell:
            # A cell mark ends the current cell (and the paragraph inside it).
            mark_piece = piece_lookup.at(seg_end)
            mark_chpx = chpx_lookup.at(mark_piece.byte_of(seg_end)) if mark_piece else None
            empty_cell = (
                not mark.is_row_end
                and seg_start == seg_end
                and not cell_paras
                and mark.plain_cell_mark
                and (mark_chpx is None or not mark_chpx.prls)
                and styles is None
                and simple_pieces
                and seg_end not in field_starts
            )
            cell_paras.extend(segment)
            in_table = True
            if mark.is_row_end:
                flush_row(mark.tap, mark.merge_uncertain, mark.merge_reliable, mark.row_prls)
            else:
                flush_cell(empty_cell)
        else:  # paragraph mark
            if mark.is_row_end:
                # Preserve text before an alternate paragraph row terminator.
                cell_paras.extend(segment)
                flush_row(mark.tap, mark.merge_uncertain, mark.merge_reliable, mark.row_prls)
                flush_table()
            elif mark.in_table:
                cell_paras.extend(segment)
                in_table = True
            else:
                if in_table:
                    flush_table()
                blocks.extend(segment)
                flush_shapes(seg_end)
        seg_start = mark.cp + 1

    # Trailing segment (text after the last mark) - a band may not end in \r.
    if end is not None and seg_start < end:
        if in_table:
            cell_paras.extend(emit_segment(seg_start, end))
        else:
            blocks.extend(emit_segment(seg_start, end))
            flush_shapes(end)
    # Leftovers (a table or cell not closed by a mark).
    if in_table:
        flush_table()
    # Shapes whose anchor never met a top-level flush trail the document.
    while shape_at < len(pending_shapes):
        blocks.append(pending_shapes[shape_at][1])
        shape_at += 1
    return blocks
