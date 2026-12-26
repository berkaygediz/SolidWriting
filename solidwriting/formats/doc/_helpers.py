# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Binary ``.doc`` property decoders for LCIDs, tabs, lists, borders, shading, and tables."""

from __future__ import annotations

import struct
from dataclasses import replace
from typing import Literal, cast

from unified_libs.msdoc.lists import DocLfo, DocListDef
from unified_libs.msdoc.sprm import (
    SPRM_TCELLPADDINGDEFAULT,
    SPRM_TDEFTABLESHD,
    SPRM_TDYAROWHEIGHT,
    SPRM_TSHD,
    SPRM_TTABLEBORDERS,
    SPRM_TTABLEBORDERS80,
    Prl,
)
from unified_libs.msdoc.tap import Tap
from unified_libs.ooxml.units import round2, twips_to_px

from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    RowHeight,
    RowProps,
    TableCell,
    TableRow,
    TabStop,
)
from solidwriting.model.lists import ListDefinition, ListLevel

__all__ = [
    "brc80_to_border",
    "build_doc_lists",
    "decode_chg_tabs_papx",
    "decode_row_props_and_styling",
    "lcid_to_bcp47",
    "normalize_variable_grid_rows",
]

_ICO_HEX: tuple[str | None, ...] = (
    None,
    "#000000",
    "#0000ff",
    "#00ffff",
    "#00ff00",
    "#ff00ff",
    "#ff0000",
    "#ffff00",
    "#000080",
    "#008080",
    "#008000",
    "#800080",
    "#800000",
    "#808000",
    "#808080",
    "#c0c0c0",
    "#ffffff",
)

_LCID_MAP: dict[int, str] = {
    0x0409: "en-US",
    0x0809: "en-GB",
    0x0C09: "en-AU",
    0x1009: "en-CA",
    0x1409: "en-NZ",
    0x041F: "tr-TR",
    0x042C: "az-Latn-AZ",
    0x0407: "de-DE",
    0x040C: "fr-FR",
    0x0C0A: "es-ES",
    0x040A: "es-ES",
    0x0410: "it-IT",
    0x0416: "pt-BR",
    0x0816: "pt-PT",
    0x0415: "pl-PL",
    0x0419: "ru-RU",
    0x0413: "nl-NL",
    0x041D: "sv-SE",
    0x0406: "da-DK",
    0x0414: "nb-NO",
    0x040B: "fi-FI",
    0x0405: "cs-CZ",
    0x040E: "hu-HU",
    0x0418: "ro-RO",
    0x0408: "el-GR",
    0x0401: "ar-SA",
    0x040D: "he-IL",
    0x0411: "ja-JP",
    0x0412: "ko-KR",
    0x0804: "zh-CN",
    0x0404: "zh-TW",
}

_TAB_JC: dict[int, Literal["left", "center", "right", "decimal"]] = {
    0: "left",
    1: "center",
    2: "right",
    3: "decimal",
}

_TAB_TLC: dict[int, Literal["none", "dot", "dash", "underscore"]] = {
    0: "none",
    1: "dot",
    2: "dash",
    3: "underscore",
    4: "underscore",
    5: "dot",
}

_LIST_FORMAT_MAP: dict[
    str, Literal["bullet", "decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman"]
] = {
    "bullet": "bullet",
    "decimal": "decimal",
    "lowerLetter": "lowerLetter",
    "upperLetter": "upperLetter",
    "lowerRoman": "lowerRoman",
    "upperRoman": "upperRoman",
}

_PUA_BULLETS: dict[str, str] = {
    "\uf0b7": "\u2022",
    "\uf0a7": "\u25aa",
    "\uf06f": "\u25e6",
    "\uf0d8": "\u25c6",
    "\uf0fc": "\u2713",
    "\uf076": "\u25c6",
    "\uf0a8": "\u25a1",
}


def lcid_to_bcp47(lcid: int) -> str | None:
    """Map an MS-LCID 16-bit code to a BCP-47 language tag when recognized."""
    if lcid in _LCID_MAP:
        return _LCID_MAP[lcid]
    # Primary language fallback (low 10 bits).
    primary = lcid & 0x03FF
    if primary == 0x1F:
        return "tr-TR"
    if primary == 0x2C:
        return "az-Latn-AZ"
    if primary == 0x09:
        return "en-US"
    if primary == 0x07:
        return "de-DE"
    if primary == 0x0C:
        return "fr-FR"
    if primary == 0x0A:
        return "es-ES"
    if primary == 0x01:
        return "ar-SA"
    return None


def decode_chg_tabs_papx(operand: bytes) -> tuple[TabStop, ...]:
    """Decode ``sprmPChgTabsPapx`` (0xC60D) operand into model ``TabStop`` entries."""
    # Operand starts with 1-byte cb (already peeled or included depending on parse_grpprl):
    # parse_grpprl keeps the 1-byte cb prefix in operand[0] for spra=6!
    if len(operand) < 3:
        return ()
    pos = 1
    itbd_del = operand[pos]
    pos += 1
    pos += itbd_del * 2  # skip deleted tab positions (dxa)
    if pos >= len(operand):
        return ()
    itbd_add = operand[pos]
    pos += 1
    if pos + itbd_add * 3 > len(operand):
        return ()
    positions = struct.unpack_from(f"<{itbd_add}h", operand, pos)
    pos += itbd_add * 2
    tbd_bytes = operand[pos : pos + itbd_add]
    stops: list[TabStop] = []
    for dxa, tbd in zip(positions, tbd_bytes, strict=True):
        if dxa < 0:
            continue
        jc = tbd & 0x07
        tlc = (tbd >> 3) & 0x07
        if jc == 4:  # bar tab
            continue
        stops.append(
            TabStop(
                pos_px=round2(twips_to_px(dxa)),
                align=_TAB_JC.get(jc, "left"),
                leader=_TAB_TLC.get(tlc, "none"),
            )
        )
    stops.sort(key=lambda s: s.pos_px)
    return tuple(stops)


def build_doc_lists(
    lsts: dict[int, DocListDef],
    lfos: tuple[DocLfo, ...],
) -> dict[str, ListDefinition]:
    """Convert ``PlfLst`` + ``PlfLfo`` tables into 1-based ``Document.lists``."""
    out: dict[str, ListDefinition] = {}
    for idx, lfo in enumerate(lfos, start=1):
        ldef = lsts.get(lfo.lsid)
        if ldef is None:
            continue
        override_starts = dict(lfo.start_overrides)
        levels: list[ListLevel] = []
        for lvl_i, dl in enumerate(ldef.levels):
            start = override_starts.get(lvl_i, dl.start)
            indent_px = round2(twips_to_px(dl.indent_left_twips))
            hanging_px = round2(twips_to_px(dl.hanging_twips))
            jc_val = dl.jc if dl.jc in ("left", "center", "right") else "left"
            jc = cast(Literal["left", "center", "right"], jc_val)
            suf_val = dl.suffix if dl.suffix in ("tab", "space", "nothing") else "tab"
            suffix = cast(Literal["tab", "space", "nothing"], suf_val)
            if dl.format == "none":
                levels.append(
                    ListLevel(
                        format="bullet",
                        text="",
                        indent_left_px=indent_px,
                        hanging_px=hanging_px,
                        start=max(1, start),
                        bullet_char="",
                        jc=jc,
                        suffix="nothing",
                    )
                )
            elif dl.format == "bullet":
                raw_b = dl.text[:1] if dl.text else "\u2022"
                bullet = _PUA_BULLETS.get(raw_b, raw_b)
                levels.append(
                    ListLevel(
                        format="bullet",
                        text="",
                        indent_left_px=indent_px,
                        hanging_px=hanging_px,
                        start=max(1, start),
                        bullet_char=bullet,
                        jc=jc,
                        suffix=suffix,
                    )
                )
            else:
                fmt = _LIST_FORMAT_MAP.get(dl.format, "decimal")
                levels.append(
                    ListLevel(
                        format=fmt,
                        text=dl.text or f"%{lvl_i + 1}.",
                        indent_left_px=indent_px,
                        hanging_px=hanging_px,
                        start=max(1, start),
                        jc=jc,
                        suffix=suffix,
                    )
                )
        if levels:
            lid = str(idx)
            out[lid] = ListDefinition(
                id=lid,
                levels=tuple(levels),
                counter_group=str(lfo.lsid),
            )
    return out


def brc80_to_border(raw4: bytes) -> CellBorder | None:
    """Decode one 4-byte ``Brc80`` border descriptor (MS-DOC 2.9.18)."""
    if len(raw4) < 4:
        return None
    dpt_line_width = raw4[0]
    brc_type = raw4[1]
    ico = raw4[2]
    if brc_type in (0, 255) or dpt_line_width in (0, 255):
        return None
    ico_val = _ICO_HEX[ico] if ico < len(_ICO_HEX) else None
    color = ico_val if ico_val is not None else "#000000"
    width_px = max(0.5, round2(dpt_line_width / 8.0 * (4.0 / 3.0)))
    style: Literal["single", "double", "dashed", "dotted"] | None = None
    if brc_type == 3:
        style = "double"
    elif brc_type == 6:
        style = "dotted"
    elif brc_type in (7, 8, 9, 22, 23):
        style = "dashed"
    return CellBorder(color=color, width_px=width_px, style=style)


def _decode_shd80(word: int) -> str | None:
    ico_back = (word >> 5) & 0x1F
    if 0 < ico_back < len(_ICO_HEX):
        return _ICO_HEX[ico_back]
    return None


def _decode_shd_cv(raw10: bytes) -> str | None:
    if len(raw10) < 10:
        return None
    ipat = struct.unpack_from("<H", raw10, 8)[0]
    if ipat == 0xFFFF:
        return None
    if ipat == 1:
        fr, fg, fb, fflag = raw10[0], raw10[1], raw10[2], raw10[3]
        if fflag != 0xFF:
            return f"#{fr:02x}{fg:02x}{fb:02x}"
    r, g, b, flag = raw10[4], raw10[5], raw10[6], raw10[7]
    if flag == 0xFF:
        return None
    return f"#{r:02x}{g:02x}{b:02x}"


def brc_to_border(raw8: bytes) -> CellBorder | None:
    """Decode one 8-byte modern ``Brc`` border descriptor (MS-DOC 2.9.17)."""
    if len(raw8) < 8:
        return None
    dpt_line_width = raw8[4]
    brc_type = raw8[5]
    if brc_type in (0, 255) or dpt_line_width in (0, 255):
        return None
    r, g, b, flag = raw8[0], raw8[1], raw8[2], raw8[3]
    color = "#000000" if flag == 0xFF else f"#{r:02x}{g:02x}{b:02x}"
    width_px = max(0.5, round2(dpt_line_width / 8.0 * (4.0 / 3.0)))
    style: Literal["single", "double", "dashed", "dotted"] | None = None
    if brc_type == 3:
        style = "double"
    elif brc_type == 6:
        style = "dotted"
    elif brc_type in (7, 8, 9, 22, 23):
        style = "dashed"
    return CellBorder(color=color, width_px=width_px, style=style)


def decode_row_props_and_styling(
    prls: tuple[Prl, ...], tap: Tap | None
) -> tuple[RowProps | None, CellBorders | None, tuple[str | None, ...]]:
    """Extract row height, table borders, and per-cell shading from row PRLs."""
    row_height: RowHeight | None = None
    tbl_borders: CellBorders | None = None
    cell_shadings: list[str | None] = []
    for prl in prls:
        sprm, op = prl.sprm, prl.operand
        if sprm == SPRM_TDYAROWHEIGHT and len(op) >= 2:
            raw_h = struct.unpack_from("<h", op, 0)[0]
            if raw_h != 0:
                rule: Literal["atLeast", "exact"] = "exact" if raw_h < 0 else "atLeast"
                row_height = RowHeight(value=round2(twips_to_px(abs(raw_h))), rule=rule)
        elif sprm == SPRM_TTABLEBORDERS80 and len(op) >= 25:
            # 1-byte cb + 6 x 4-byte Brc80 (top, left, bottom, right, insideH, insideV)
            b = op[1:]
            tbl_borders = CellBorders(
                top=brc80_to_border(b[0:4]),
                left=brc80_to_border(b[4:8]),
                bottom=brc80_to_border(b[8:12]),
                right=brc80_to_border(b[12:16]),
            )
        elif sprm == SPRM_TTABLEBORDERS and len(op) >= 49:
            # 1-byte cb + 6 x 8-byte modern Brc (top, left, bottom, right, insideH, insideV)
            b = op[1:]
            tbl_borders = CellBorders(
                top=brc_to_border(b[0:8]),
                left=brc_to_border(b[8:16]),
                bottom=brc_to_border(b[16:24]),
                right=brc_to_border(b[24:32]),
            )
        elif sprm == SPRM_TSHD and len(op) >= 3:
            body = op[1:]
            n = len(body) // 2
            cell_shadings = [
                _decode_shd80(struct.unpack_from("<H", body, i * 2)[0]) for i in range(n)
            ]
        elif sprm == SPRM_TDEFTABLESHD and len(op) >= 11:
            body = op[1:]
            n = len(body) // 10
            cell_shadings = [_decode_shd_cv(body[i * 10 : (i + 1) * 10]) for i in range(n)]
        elif sprm == SPRM_TCELLPADDINGDEFAULT:
            pass
    row_props = RowProps(height=row_height) if row_height is not None else None
    return row_props, tbl_borders, tuple(cell_shadings)


def normalize_variable_grid_rows(
    rows: list[TableRow],
    taps: list[Tap | None],
) -> tuple[list[TableRow], tuple[int, ...] | None]:
    """Align rows with differing ``rgdxa_center`` edges onto one unified column grid.

    Only activates when every row has a valid ``Tap`` without explicit merge
    flags AND rows disagree on column count or edge positions.
    """
    if len(rows) < 2 or any(t is None for t in taps):
        return rows, None
    valid_taps = [t for t in taps if t is not None]
    if any(
        tc.f_first_merged or tc.f_merged or tc.f_vert_merge or tc.f_vert_restart
        for t in valid_taps
        for tc in t.tc80s
    ):
        return rows, None
    first_edges = valid_taps[0].rgdxa_center
    if all(t.rgdxa_center == first_edges for t in valid_taps):
        return rows, None

    # Snap edges within 20 twips (1pt) into one sorted unified grid.
    raw_edges = sorted({e for t in valid_taps for e in t.rgdxa_center})
    grid: list[int] = []
    for e in raw_edges:
        if not grid or e - grid[-1] > 20:
            grid.append(e)
    if len(grid) < 2:
        return rows, None

    def snap_idx(val: int) -> int:
        best_i = 0
        best_d = abs(grid[0] - val)
        for i, g in enumerate(grid):
            d = abs(g - val)
            if d < best_d:
                best_d = d
                best_i = i
        return best_i

    out_rows: list[TableRow] = []
    for row, tap in zip(rows, valid_taps, strict=True):
        if len(row.cells) != tap.itc_mac:
            return rows, None
        new_cells: list[TableCell] = []
        for ci, cell in enumerate(row.cells):
            i0 = snap_idx(tap.rgdxa_center[ci])
            i1 = snap_idx(tap.rgdxa_center[ci + 1])
            span = max(1, i1 - i0)
            new_cells.append(replace(cell, col_span=span) if span > 1 else cell)
        out_rows.append(replace(row, cells=tuple(new_cells)))

    widths = tuple(grid[i + 1] - grid[i] for i in range(len(grid) - 1))
    return out_rows, widths
