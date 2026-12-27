# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pure-Python RTF 1.9.1 table, stylesheet, list, border, and band helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Literal

from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import ListDefinition, ListLevel

__all__ = [
    "CHARSET_CODEPAGE",
    "RtfBorderSpec",
    "RtfCellMeta",
    "RtfStyleDef",
    "apply_rtf_table_merges",
    "border_spec_to_model",
    "extract_group",
    "extract_named_groups",
    "parse_color_table",
    "parse_font_table",
    "parse_list_tables",
    "parse_stylesheet",
    "split_top_level_groups",
]

_MAX_TABLE_GROUP_CHARS = 512 * 1024
_TWIPS_PER_PX = 15.0

#: RTF ``\fcharsetN`` -> Python codec name.
CHARSET_CODEPAGE: dict[int, str] = {
    0: "cp1252",  # ANSI
    1: "cp1252",  # Default
    77: "mac_roman",
    128: "cp932",  # Shift-JIS
    129: "cp949",  # Hangul
    134: "gb18030",  # GB2312
    136: "big5",
    161: "cp1253",  # Greek
    162: "cp1254",  # Turkish
    163: "cp1258",  # Vietnamese
    177: "cp1255",  # Hebrew
    178: "cp1256",  # Arabic
    186: "cp1257",  # Baltic
    204: "cp1251",  # Cyrillic
    222: "cp874",  # Thai
    238: "cp1250",  # Central European
}

_ListFormat = Literal[
    "bullet", "decimal", "lowerLetter", "upperLetter", "lowerRoman", "upperRoman"
]

_LIST_NFC_MAP: dict[int, _ListFormat] = {
    0: "decimal",
    1: "upperRoman",
    2: "lowerRoman",
    3: "upperLetter",
    4: "lowerLetter",
    23: "bullet",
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


@dataclass(frozen=True, slots=True)
class RtfStyleDef:
    """Resolved style properties from an RTF ``\\stylesheet`` entry."""

    style_id: int
    name: str
    is_char: bool = False
    based_on: int | None = None
    font_name: str | None = None
    font_size_px: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    strike: bool | None = None
    caps: bool | None = None
    small_caps: bool | None = None
    color: str | None = None
    align: Literal["left", "center", "right", "justify"] | None = None
    sb_px: float | None = None
    sa_px: float | None = None
    sl: int | None = None
    slmult: int | None = None
    li_px: float | None = None
    ri_px: float | None = None
    fi_px: float | None = None
    keep_next: bool | None = None
    keep_lines: bool | None = None
    outline_level: int | None = None


@dataclass(slots=True)
class RtfBorderSpec:
    """Mutable border accumulator for one table cell edge (``\\clbrdr*``)."""

    style: Literal["single", "double", "dashed", "dotted"] | None = None
    none: bool = False
    width_twips: int = 10
    color_idx: int | None = None


@dataclass(slots=True)
class RtfCellMeta:
    """Per-cell metadata parsed from a row's ``\\trowd ... \\cellx`` block."""

    shading: str | None = None
    borders: CellBorders | None = None
    v_align: Literal["top", "center", "bottom"] | None = None
    h_merge_first: bool = False
    h_merge_cont: bool = False
    v_merge_first: bool = False
    v_merge_cont: bool = False


def extract_group(text: str, keyword: str, start_from: int = 0) -> str | None:
    """Extract the first brace-balanced ``{\\keyword ...}`` group starting at ``start_from``."""
    patterns = ("{\\" + keyword, "{\\*\\" + keyword)
    start = -1
    for marker in patterns:
        pos = text.find(marker, start_from)
        if pos != -1:
            end_kw = pos + len(marker)
            if end_kw >= len(text) or not text[end_kw].isalpha():
                if start == -1 or pos < start:
                    start = pos
    if start == -1:
        return None
    limit = min(len(text), start + _MAX_TABLE_GROUP_CHARS)
    depth = 0
    index = start
    while index < limit:
        ch = text[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
        index += 1
    return None


def split_top_level_groups(group_text: str) -> list[str]:
    """Return every direct child ``{...}`` subgroup inside an enclosing ``{...}``."""
    out: list[str] = []
    n = len(group_text)
    if n < 2:
        return out
    i = 1
    end = n - 1
    while i < end:
        ch = group_text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            start = i
            depth = 0
            while i < end:
                c = group_text[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        out.append(group_text[start : i + 1])
                        i += 1
                        break
                i += 1
            continue
        i += 1
    return out


def extract_named_groups(text: str, keywords: frozenset[str]) -> dict[str, str]:
    """Scan ``text`` at root depth (depth 1 -> 2) and collect the last body per keyword."""
    found: dict[str, str] = {}
    n = len(text)
    i = 0
    depth = 0
    while i < n:
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
            if depth == 2:
                # Check if this depth-2 group starts with \keyword or \*\keyword
                j = i + 1
                while j < n and text[j] in " \r\n\t":
                    j += 1
                if j + 1 < n and text[j] == "\\":
                    j += 1
                    if j + 1 < n and text[j] == "*" and text[j + 1] == "\\":
                        j += 2
                    k = j
                    while k < n and text[k].isalpha():
                        k += 1
                    kw = text[j:k]
                    if kw in keywords:
                        start = i
                        sub_depth = 0
                        m = i
                        while m < n:
                            c = text[m]
                            if c == "\\":
                                m += 2
                                continue
                            if c == "{":
                                sub_depth += 1
                            elif c == "}":
                                sub_depth -= 1
                                if sub_depth == 0:
                                    found[kw] = text[start : m + 1]
                                    depth -= 1
                                    i = m + 1
                                    break
                            m += 1
                        else:
                            break
                        continue
            i += 1
            continue
        if ch == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                break
        i += 1
    return found


def parse_font_table(text: str) -> tuple[dict[int, str], dict[int, str]]:
    """Parse ``\\fonttbl`` -> ``(font_names, font_codepages)``."""
    group = extract_group(text, "fonttbl")
    if group is None:
        return {}, {}
    cleaned = re.sub(r"\{\\\*[^{}]*\}", "", group)
    fonts: dict[int, str] = {}
    codepages: dict[int, str] = {}
    for match in re.finditer(r"\\f(\d+)([^;{}]*);", cleaned):
        try:
            index = int(match.group(1))
        except ValueError:
            continue
        body = match.group(2)
        cs_m = re.search(r"\\fcharset(\d+)", body)
        if cs_m:
            cs_num = int(cs_m.group(1))
            if cs_num in CHARSET_CODEPAGE:
                codepages[index] = CHARSET_CODEPAGE[cs_num]
        cpg_m = re.search(r"\\cpg(\d+)", body)
        if cpg_m:
            codepages[index] = f"cp{int(cpg_m.group(1))}"
        raw = re.sub(r"\\[a-zA-Z]+-?\d*\s*", "", body)
        name = raw.strip()
        if name:
            fonts[index] = name
    return fonts, codepages


def parse_color_table(text: str) -> dict[int, str]:
    """Parse ``\\colortbl`` -> 1-based ``{index: "#rrggbb"}``."""
    group = extract_group(text, "colortbl")
    if group is None:
        return {}
    body = group[len("{\\colortbl") : -1]
    colors: dict[int, str] = {}
    index = 0
    for entry in body.split(";"):
        red = re.search(r"\\red(-?\d+)", entry)
        green = re.search(r"\\green(-?\d+)", entry)
        blue = re.search(r"\\blue(-?\d+)", entry)
        if red and green and blue:
            try:
                r = max(0, min(255, int(red.group(1))))
                g = max(0, min(255, int(green.group(1))))
                b = max(0, min(255, int(blue.group(1))))
            except ValueError:
                index += 1
                continue
            colors[index] = f"#{r:02x}{g:02x}{b:02x}"
        index += 1
    return colors


def _parse_single_style(
    entry: str, fonts: dict[int, str], colors: dict[int, str]
) -> RtfStyleDef | None:
    inner = entry[1:-1] if entry.startswith("{") and entry.endswith("}") else entry
    # Drop nested * groups like {\*\cs10 ...} metadata noise inside a style entry.
    cleaned = re.sub(r"\{\\\*[^{}]*\}", "", inner)
    cs_m = re.search(r"\\cs(\d+)", cleaned)
    s_m = re.search(r"\\s(\d+)", cleaned)
    is_char = cs_m is not None and s_m is None
    if cs_m is not None and is_char:
        sid = int(cs_m.group(1))
    elif s_m is not None:
        sid = int(s_m.group(1))
    else:
        sid = 0  # RTF allows omitting \s0 on the Normal style entry

    # Style name sits before the trailing semicolon after stripping control words.
    semi = cleaned.rfind(";")
    name_part = cleaned[:semi] if semi != -1 else cleaned
    name = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", name_part).strip()

    def _int_val(kw: str) -> int | None:
        m = re.search(rf"\\{kw}(-?\d+)(?![a-zA-Z])", cleaned)
        return int(m.group(1)) if m else None

    def _flag(kw: str) -> bool | None:
        m = re.search(rf"\\{kw}(0|1)?(?![a-zA-Z0-9])", cleaned)
        if not m:
            return None
        return m.group(1) != "0"

    based_on = _int_val("sbasedon")
    if based_on == 222 or based_on == sid:
        based_on = None
    f_idx = _int_val("f")
    fs_hp = _int_val("fs")
    cf_idx = _int_val("cf")
    sb = _int_val("sb")
    sa = _int_val("sa")
    sl = _int_val("sl")
    slmult = _int_val("slmult")
    li = _int_val("li")
    ri = _int_val("ri")
    fi = _int_val("fi")
    outline = _int_val("outlinelevel")
    if outline is None and name:
        hm = re.match(r"^(?:heading|ba[sş]l[ıi]k)\s*([1-9])$", name.lower())
        if hm:
            outline = int(hm.group(1)) - 1

    align: Literal["left", "center", "right", "justify"] | None = None
    if re.search(r"\\qc(?![a-zA-Z])", cleaned):
        align = "center"
    elif re.search(r"\\qr(?![a-zA-Z])", cleaned):
        align = "right"
    elif re.search(r"\\qj(?![a-zA-Z])", cleaned):
        align = "justify"
    elif re.search(r"\\ql(?![a-zA-Z])", cleaned):
        align = "left"

    return RtfStyleDef(
        style_id=sid,
        name=name,
        is_char=is_char,
        based_on=based_on,
        font_name=fonts.get(f_idx) if f_idx is not None else None,
        font_size_px=(fs_hp / 2.0) * (96.0 / 72.0) if (fs_hp is not None and fs_hp > 0) else None,
        bold=_flag("b"),
        italic=_flag("i"),
        underline=_flag("ul"),
        strike=_flag("strike"),
        caps=_flag("caps"),
        small_caps=_flag("scaps"),
        color=colors.get(cf_idx) if cf_idx is not None else None,
        align=align,
        sb_px=max(0.0, sb / _TWIPS_PER_PX) if sb is not None else None,
        sa_px=max(0.0, sa / _TWIPS_PER_PX) if sa is not None else None,
        sl=sl,
        slmult=slmult,
        li_px=max(0.0, li / _TWIPS_PER_PX) if li is not None else None,
        ri_px=max(0.0, ri / _TWIPS_PER_PX) if (ri is not None and ri > 0) else None,
        fi_px=(fi / _TWIPS_PER_PX) if fi is not None else None,
        keep_next=True if re.search(r"\\keepn(?![a-zA-Z])", cleaned) else None,
        keep_lines=True if re.search(r"\\keep(?![a-zA-Z])", cleaned) else None,
        outline_level=outline if (outline is not None and 0 <= outline <= 8) else None,
    )


def _merge_style(base: RtfStyleDef, child: RtfStyleDef) -> RtfStyleDef:
    return RtfStyleDef(
        style_id=child.style_id,
        name=child.name or base.name,
        is_char=child.is_char,
        based_on=child.based_on,
        font_name=child.font_name if child.font_name is not None else base.font_name,
        font_size_px=child.font_size_px if child.font_size_px is not None else base.font_size_px,
        bold=child.bold if child.bold is not None else base.bold,
        italic=child.italic if child.italic is not None else base.italic,
        underline=child.underline if child.underline is not None else base.underline,
        strike=child.strike if child.strike is not None else base.strike,
        caps=child.caps if child.caps is not None else base.caps,
        small_caps=child.small_caps if child.small_caps is not None else base.small_caps,
        color=child.color if child.color is not None else base.color,
        align=child.align if child.align is not None else base.align,
        sb_px=child.sb_px if child.sb_px is not None else base.sb_px,
        sa_px=child.sa_px if child.sa_px is not None else base.sa_px,
        sl=child.sl if child.sl is not None else base.sl,
        slmult=child.slmult if child.slmult is not None else base.slmult,
        li_px=child.li_px if child.li_px is not None else base.li_px,
        ri_px=child.ri_px if child.ri_px is not None else base.ri_px,
        fi_px=child.fi_px if child.fi_px is not None else base.fi_px,
        keep_next=child.keep_next if child.keep_next is not None else base.keep_next,
        keep_lines=child.keep_lines if child.keep_lines is not None else base.keep_lines,
        outline_level=(
            child.outline_level if child.outline_level is not None else base.outline_level
        ),
    )


def parse_stylesheet(
    text: str, fonts: dict[int, str], colors: dict[int, str]
) -> tuple[dict[int, RtfStyleDef], dict[int, RtfStyleDef]]:
    """Parse ``\\stylesheet`` with ``\\sbasedon`` resolution -> ``(para_styles, char_styles)``."""
    group = extract_group(text, "stylesheet")
    if group is None:
        return {}, {}
    raw_para: dict[int, RtfStyleDef] = {}
    raw_char: dict[int, RtfStyleDef] = {}
    for sub in split_top_level_groups(group):
        st = _parse_single_style(sub, fonts, colors)
        if st is None:
            continue
        if st.is_char:
            raw_char[st.style_id] = st
        else:
            raw_para[st.style_id] = st

    def _resolve_map(raw: dict[int, RtfStyleDef]) -> dict[int, RtfStyleDef]:
        resolved: dict[int, RtfStyleDef] = {}

        def _get(sid: int, seen: set[int]) -> RtfStyleDef | None:
            if sid in resolved:
                return resolved[sid]
            cur = raw.get(sid)
            if cur is None:
                return None
            if cur.based_on is not None and cur.based_on not in seen:
                parent = _get(cur.based_on, seen | {sid})
                if parent is not None:
                    cur = _merge_style(parent, cur)
            resolved[sid] = cur
            return cur

        for sid in raw:
            _get(sid, set())
        return resolved

    return _resolve_map(raw_para), _resolve_map(raw_char)


def _decode_leveltext(lvl_group: str, nfc: int) -> str:
    if nfc == 255:
        return ""
    lt_group = extract_group(lvl_group, "leveltext")
    if lt_group is None:
        return "\u2022" if nfc == 23 else "%1."
    body = lt_group[len("{\\leveltext") : -1]
    semi = body.find(";")
    if semi != -1:
        body = body[:semi]
    body = body.lstrip()
    # Decode \uN and \'xx tokens inside leveltext.
    chars: list[str] = []
    i = 0
    n = len(body)
    first_len_byte = True
    while i < n:
        ch = body[i]
        if ch == "\\":
            if i + 1 < n and body[i + 1] == "'" and i + 3 < n:
                try:
                    val = int(body[i + 2 : i + 4], 16)
                except ValueError:
                    i += 4
                    continue
                if first_len_byte:
                    first_len_byte = False
                    i += 4
                    continue
                if 0 <= val <= 8:
                    chars.append(f"%{val + 1}")
                else:
                    c = bytes([val]).decode("cp1252", errors="replace")
                    chars.append(_PUA_BULLETS.get(c, c))
                i += 4
                continue
            m = re.match(r"\\u(-?\d+)(?:\s?(?:\\'[0-9a-fA-F]{2}|\?))?", body[i:])
            if m:
                code = int(m.group(1))
                if code < 0:
                    code += 65536
                if first_len_byte:
                    first_len_byte = False
                elif 0 <= code <= 0x10FFFF:
                    c = chr(code)
                    chars.append(_PUA_BULLETS.get(c, c))
                i += m.end()
                continue
            m2 = re.match(r"\\[a-zA-Z]+-?\d*\s?", body[i:])
            if m2:
                i += m2.end()
                continue
            i += 2
            continue
        if ch in "\r\n{}":
            i += 1
            continue
        first_len_byte = False
        chars.append(ch)
        i += 1
    out = "".join(chars).strip()
    if nfc == 23:
        return out[:1] if out else "\u2022"
    return out or "%1."


def parse_list_tables(text: str) -> dict[int, ListDefinition]:
    """Parse ``\\listtable`` + ``\\listoverridetable`` -> ``{ls_id: ListDefinition}``."""
    lt = extract_group(text, "listtable")
    lot = extract_group(text, "listoverridetable")
    if lt is None:
        return {}
    by_listid: dict[int, tuple[ListLevel, ...]] = {}
    for list_grp in split_top_level_groups(lt):
        if "\\list" not in list_grp:
            continue
        id_m = re.search(r"\\listid(-?\d+)", list_grp)
        if not id_m:
            continue
        list_id = int(id_m.group(1))
        levels: list[ListLevel] = []
        for sub in split_top_level_groups(list_grp):
            if not sub.startswith("{\\listlevel"):
                continue
            nfc_m = re.search(r"\\levelnfc(\d+)", sub)
            start_m = re.search(r"\\levelstartat(\d+)", sub)
            jc_m = re.search(r"\\leveljc(\d+)", sub)
            fol_m = re.search(r"\\levelfollow(\d+)", sub)
            li_m = re.search(r"\\li(-?\d+)", sub)
            fi_m = re.search(r"\\fi(-?\d+)", sub)
            nfc = int(nfc_m.group(1)) if nfc_m else 0
            start = max(1, int(start_m.group(1))) if start_m else 1
            jc_raw = int(jc_m.group(1)) if jc_m else 0
            fol_raw = int(fol_m.group(1)) if fol_m else 0
            li_px = (
                max(0.0, int(li_m.group(1)) / _TWIPS_PER_PX)
                if li_m
                else 36.0 * (len(levels) + 1)
            )
            fi_px = int(fi_m.group(1)) / _TWIPS_PER_PX if fi_m else -18.0
            hanging_px = max(0.0, -fi_px)
            jc: Literal["left", "center", "right"] = (
                "center" if jc_raw == 1 else ("right" if jc_raw == 2 else "left")
            )
            suffix: Literal["tab", "space", "nothing"] = (
                "space" if fol_raw == 1 else ("nothing" if fol_raw == 2 else "tab")
            )
            fmt = _LIST_NFC_MAP.get(nfc, "decimal")
            txt = _decode_leveltext(sub, nfc)
            if nfc == 255:
                levels.append(
                    ListLevel(
                        format="decimal",
                        text="",
                        indent_left_px=0.0,
                        hanging_px=0.0,
                        start=start,
                        jc=jc,
                        suffix="nothing",
                    )
                )
            elif fmt == "bullet":
                levels.append(
                    ListLevel(
                        format="bullet",
                        text="",
                        indent_left_px=round(li_px, 2),
                        hanging_px=round(hanging_px, 2),
                        start=start,
                        bullet_char=txt or "\u2022",
                        jc=jc,
                        suffix=suffix,
                    )
                )
            else:
                levels.append(
                    ListLevel(
                        format=fmt,
                        text=txt,
                        indent_left_px=round(li_px, 2),
                        hanging_px=round(hanging_px, 2),
                        start=start,
                        jc=jc,
                        suffix=suffix,
                    )
                )
        if levels:
            by_listid[list_id] = tuple(levels)

    out: dict[int, ListDefinition] = {}
    if lot is not None:
        for ov in split_top_level_groups(lot):
            id_m = re.search(r"\\listid(-?\d+)", ov)
            ls_m = re.search(r"\\ls(\d+)", ov)
            if not id_m or not ls_m:
                continue
            lid = int(id_m.group(1))
            ls = int(ls_m.group(1))
            lvls = by_listid.get(lid)
            if lvls:
                out[ls] = ListDefinition(
                    id=f"rtf-list-{ls}",
                    levels=lvls,
                    counter_group=str(lid),
                )
    return out


def border_spec_to_model(spec: RtfBorderSpec | None, colors: dict[int, str]) -> CellBorder | None:
    """Convert an accumulated RTF ``RtfBorderSpec`` into a model ``CellBorder``."""
    if spec is None or spec.none or spec.style is None:
        return None
    color = colors.get(spec.color_idx, "#000000") if spec.color_idx is not None else "#000000"
    width_px = max(0.5, round(spec.width_twips / _TWIPS_PER_PX, 2))
    return CellBorder(color=color, width_px=width_px, style=spec.style)


def apply_rtf_table_merges(
    rows: list[TableRow],
    metas: list[list[RtfCellMeta]],
) -> tuple[TableRow, ...]:
    """Fold ``\\clmgf``/``\\clmrg`` and ``\\clvmgf``/``\\clvmrg`` into cell spans."""
    if not rows or len(rows) != len(metas):
        return tuple(rows)
    has_any = any(
        m.h_merge_first or m.h_merge_cont or m.v_merge_first or m.v_merge_cont
        for row_m in metas
        for m in row_m
    )
    if not has_any:
        return tuple(rows)

    n_rows = len(rows)
    # Step 1: compute vertical row_span counts on grid coordinates (before dropping h-merged cells).
    v_spans: dict[tuple[int, int], int] = {}
    v_skip: set[tuple[int, int]] = set()
    for r in range(n_rows):
        for c in range(len(rows[r].cells)):
            if c >= len(metas[r]):
                continue
            if metas[r][c].v_merge_first:
                span = 1
                rr = r + 1
                while rr < n_rows and c < len(metas[rr]) and metas[rr][c].v_merge_cont:
                    v_skip.add((rr, c))
                    span += 1
                    rr += 1
                if span > 1:
                    v_spans[(r, c)] = span

    out_rows: list[TableRow] = []
    for r in range(n_rows):
        cells = rows[r].cells
        row_m = metas[r]
        new_cells: list[TableCell] = []
        c = 0
        while c < len(cells):
            if (r, c) in v_skip:
                c += 1
                continue
            cell = cells[c]
            col_span = 1
            if c < len(row_m) and row_m[c].h_merge_first:
                cc = c + 1
                while cc < len(cells) and cc < len(row_m) and row_m[cc].h_merge_cont:
                    col_span += 1
                    cc += 1
            row_span = v_spans.get((r, c), 1)
            if col_span > 1 or row_span > 1:
                cell = replace(
                    cell,
                    col_span=col_span if col_span > 1 else None,
                    row_span=row_span if row_span > 1 else None,
                )
            new_cells.append(cell)
            c += col_span
        if new_cells:
            out_rows.append(replace(rows[r], cells=tuple(new_cells)))
    return tuple(out_rows)
