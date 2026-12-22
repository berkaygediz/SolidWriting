# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""STSH (style sheet) extraction for Word 97+ (.doc) documents."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import PAIR_STSHF, Fib
from solidwriting.formats.doc.sprm import Prl, parse_grpprl

__all__ = ["StdStyle", "primary_name", "read_stsh", "style_id_for"]


@dataclass(frozen=True)
class StdStyle:
    """One decoded STD slot (the raw material for a NamedStyle)."""

    istd: int
    sti: int
    stk: int
    istd_base: int  # 0x0FFF == no base
    istd_next: int
    grfstd: int  # bit12 fQFormat -> NamedStyle.quick
    name: str  # Xstz, full string (primary,aliases)
    para_prls: tuple[Prl, ...]  # UpxPapx grpprl (stk 1/3/4)
    char_prls: tuple[Prl, ...]  # UpxChpx grpprl (stk 1/2/3)


#: Canonical English ids for built-in sti values (MS-DOC 2.13 sti enum,
#: localized names in the file are the ``w:name`` side of docx parity).
_STI_IDS: dict[int, str] = {
    0: "Normal",
    1: "Heading1",
    2: "Heading2",
    3: "Heading3",
    4: "Heading4",
    5: "Heading5",
    6: "Heading6",
    7: "Heading7",
    8: "Heading8",
    9: "Heading9",
    10: "Index1",
    11: "Index2",
    12: "Index3",
    13: "Index4",
    14: "Index5",
    15: "Index6",
    16: "Index7",
    17: "Index8",
    18: "Index9",
    19: "TOC1",
    20: "TOC2",
    21: "TOC3",
    22: "TOC4",
    23: "TOC5",
    24: "TOC6",
    25: "TOC7",
    26: "TOC8",
    27: "TOC9",
    28: "NormalIndent",
    29: "FootnoteText",
    30: "AnnotationText",
    31: "Header",
    32: "Footer",
    33: "IndexHeading",
    34: "Caption",
    35: "TableofFigures",
    36: "EnvelopeAddress",
    37: "EnvelopeReturn",
    38: "FootnoteReference",
    39: "AnnotationReference",
    40: "LineNumber",
    41: "PageNumber",
    42: "EndnoteReference",
    43: "EndnoteText",
    44: "TableofAuthorities",
    45: "MacroText",
    46: "TOAHeading",
    47: "List",
    48: "ListBullet",
    49: "ListNumber",
    50: "List2",
    51: "List3",
    52: "List4",
    53: "List5",
    54: "ListBullet2",
    55: "ListBullet3",
    56: "ListBullet4",
    57: "ListBullet5",
    58: "ListNumber2",
    59: "ListNumber3",
    60: "ListNumber4",
    61: "ListNumber5",
    62: "Title",
    63: "Closing",
    64: "Signature",
    65: "DefaultParagraphFont",
    66: "BodyText",
    67: "BodyTextIndent",
    68: "ListContinue",
    69: "ListContinue2",
    70: "ListContinue3",
    71: "ListContinue4",
    72: "ListContinue5",
    73: "MessageHeader",
    74: "Subtitle",
    75: "Salutation",
    76: "Date",
    77: "BodyTextFirstIndent",
    78: "BodyTextFirstIndent2",
    79: "NoteHeading",
    80: "BodyText2",
    81: "BodyText3",
    82: "BodyTextIndent2",
    83: "BodyTextIndent3",
    84: "BlockText",
    85: "Hyperlink",
    86: "FollowedHyperlink",
    87: "Strong",
    88: "Emphasis",
    89: "DocumentMap",
    90: "PlainText",
    105: "NormalTable",
    107: "NoList",
}


def primary_name(raw: str) -> str:
    """Xstz primary name: the part before the first comma (aliases drop)."""
    return raw.split(",", 1)[0].strip()


def style_id_for(sti: int, name: str, istd: int) -> str:
    """Canonical style id: English name for built-ins, file name otherwise.

    ``id`` is language-independent like docx ``w:styleId`` (``NamedStyle.name``
    keeps the localized ``w:name``); user styles (stiUser and anything off
    the table) fall back to their file name with spaces stripped, then to
    ``Style{istd}`` when even that is empty.
    """
    sid = _STI_IDS.get(sti)
    if sid is not None:
        return sid
    return primary_name(name).replace(" ", "") or f"Style{istd}"


def read_stsh(table_stream: bytes, fib: Fib) -> tuple[StdStyle, ...]:
    """Decode the STSH behind ``fcStshf`` (pair 1) into STD records.

    Empty slots drop, unknown-stk styles drop (bytes were consumed
    either way) and any structural violation raises ``DocError`` - the
    importer degrades to "no stylesheet" instead of importing garbage.
    """
    pair = fib.pair(PAIR_STSHF)
    if pair is None:
        return ()
    fc, lcb = pair
    if lcb == 0:
        return ()
    if fc + lcb > len(table_stream):
        raise DocError("STSH runs past the table stream.")
    end = fc + lcb
    if fc + 2 > end:
        raise DocError("STSH is shorter than its cbStshi word.")
    cb_stshi = struct.unpack_from("<H", table_stream, fc)[0]
    stshi = fc + 2
    if cb_stshi < 18 or stshi + 18 > end:
        raise DocError("Stshif header is truncated.")
    (
        cstd,
        cb_dbif,
        _flags,
        _sti_max_when_saved,
        istd_max_fixed_when_saved,
        _nver_built_in,
        _ftc_ascii,
        _ftc_fe,
        _ftc_other,
    ) = struct.unpack_from("<9H", table_stream, stshi)
    if cstd < 0x000F or cstd >= 0x0FFE:
        raise DocError("Stshif cstd is out of range.")
    if cb_dbif not in (0x0A, 0x12):
        raise DocError("cbSTDBaseInFile is neither 10 nor 18.")
    if istd_max_fixed_when_saved != 0x000F:
        raise DocError("istdMaxFixedWhenSaved MUST be 0x000F.")
    pos = stshi + cb_stshi  # skip the ftcBi/StshiLsd/StshiB tail
    if pos > end:
        raise DocError("cbStshi runs past lcbStshf.")
    styles: list[StdStyle] = []
    for istd in range(cstd):
        if pos + 2 > end:
            raise DocError("Truncated LPStd cbStd.")
        cb_std = struct.unpack_from("<H", table_stream, pos)[0]
        pos += 2
        if cb_std == 0:
            continue  # legal empty slot (13/14 are always empty)
        if pos + cb_std > end:
            raise DocError("LPStd STD runs past lcbStshf.")
        std = table_stream[pos : pos + cb_std]
        pos += cb_std
        if cb_std < 10:
            raise DocError("STD is shorter than StdfBase.")
        w0, w1, w2, bch_upe, grfstd = struct.unpack_from("<5H", std, 0)
        sti = w0 & 0x0FFF
        stk = w1 & 0xF
        istd_base = (w1 >> 4) & 0xFFF
        cupx = w2 & 0xF
        istd_next = (w2 >> 4) & 0xFFF
        if bch_upe != cb_std:
            raise DocError("bchUpe does not equal cbStd.")
        if cb_dbif == 0x12 and cb_std < 18:
            raise DocError("StdfPost2000 runs past cbStd.")
        o = cb_dbif  # Xstz sits right after StdfBase(+StdfPost2000)
        if o + 2 > cb_std:
            raise DocError("Xstz header runs past cbStd.")
        cch = struct.unpack_from("<H", std, o)[0]
        o += 2
        if o + 2 * cch + 2 > cb_std:
            raise DocError("Xstz name runs past cbStd.")
        name = std[o : o + 2 * cch].decode("utf-16-le", errors="replace")
        o += 2 * cch
        if struct.unpack_from("<H", std, o)[0] != 0:
            raise DocError("Xstz name is not 0-terminated.")
        o += 2
        upx: list[bytes] = []
        for _ in range(cupx):
            if o + 2 > cb_std:
                raise DocError("Truncated Upx cbUpx.")
            cb_upx = struct.unpack_from("<H", std, o)[0]
            o += 2
            if o + cb_upx > cb_std:
                raise DocError("Upx body runs past cbStd.")
            upx.append(std[o : o + cb_upx])
            o += cb_upx
            if o % 2:  # STD-internal pad: in cbStd, not in cbUpx
                if o >= cb_std or std[o] != 0:
                    raise DocError("Missing pad byte inside STD.")
                o += 1
        if o != cb_std:
            raise DocError("STD was not consumed exactly.")
        if pos % 2 and pos < end:  # LPStd-to-LPStd pad: outside cbStd
            if table_stream[pos] != 0:
                raise DocError("Missing pad byte between LPStd records.")
            pos += 1
        papx_body: bytes | None
        chpx_body: bytes | None
        if stk == 1:  # paragraph: [papx, chpx(, rm)]
            papx_body = upx[0] if len(upx) > 0 else None
            chpx_body = upx[1] if len(upx) > 1 else None
        elif stk == 2:  # character: [chpx(, rm)]
            papx_body = None
            chpx_body = upx[0] if len(upx) > 0 else None
        elif stk == 3:  # table: [tapx, papx, chpx]
            papx_body = upx[1] if len(upx) > 1 else None
            chpx_body = upx[2] if len(upx) > 2 else None
        elif stk == 4:  # numbering: [papx]
            papx_body = upx[0] if len(upx) > 0 else None
            chpx_body = None
        else:
            continue  # unknown stk: bytes consumed, style skipped
        para_prls: tuple[Prl, ...] = ()
        char_prls: tuple[Prl, ...] = ()
        if papx_body is not None:
            if len(papx_body) < 2:
                raise DocError("UpxPapx is shorter than its istd word.")
            # Word writes istd=0 into the NUMBERING style's UpxPapx
            # (sti107 NoList) instead of the slot's istd - the corpus
            # proves it in every stk4 file, while stk 1/3 hold the spec
            # rule in all 19 files seen. Only chk the reliable ones.
            if stk != 4 and struct.unpack_from("<H", papx_body, 0)[0] != istd:
                raise DocError("UpxPapx istd does not match its slot.")
            para_prls = parse_grpprl(papx_body, 2, len(papx_body) - 2)
        if chpx_body is not None:
            char_prls = parse_grpprl(chpx_body)
        styles.append(
            StdStyle(
                istd=istd,
                sti=sti,
                stk=stk,
                istd_base=istd_base,
                istd_next=istd_next,
                grfstd=grfstd,
                name=name,
                para_prls=para_prls,
                char_prls=char_prls,
            )
        )
    if pos != end:
        raise DocError("STSH was not consumed exactly (lcbStshf mismatch).")
    return tuple(styles)
