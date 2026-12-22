# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table (TAPX) decoding: ``sprmTDefTable`` row structure.doc tables."""

from __future__ import annotations

import struct
from dataclasses import dataclass, replace

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.sprm import (
    SPRM_TDEFTABLE,
    SPRM_TMERGE,
    SPRM_TSPLIT,
    SPRM_TVERTMERGE,
    Prl,
)

__all__ = ["Tap", "Tc80", "effective_table_definition", "parse_tdef_table"]

#: One column's preferred width in twips; merge flags describe this cell.
_TC80_SIZE = 20
#: TC80.tcgrf flag masks (MS-DOC 2.6.40).
_TCGRF_HORZ_MERGE_BIT0 = 0x0001
_TCGRF_HORZ_MERGE_BIT1 = 0x0002
_TCGRF_F_VERTICAL = 0x0004
_TCGRF_F_VERT_MERGE = 0x0020
_TCGRF_F_VERT_RESTART = 0x0040
_TCGRF_VERT_ALIGN = 0x0180
#: ``itcMac`` is a 1-byte count; MS-DOC caps it at 63.
_MAX_ITC = 63


@dataclass(frozen=True, slots=True)
class Tc80:
    """One TC80 cell descriptor (MS-DOC 2.6.40)."""

    # Historical field names; these are the low and high bits of horzMerge,
    # not independent flags. 1 means continuation; 2 or 3 means first cell.
    f_first_merged: bool
    f_merged: bool
    f_vertical: bool  # text runs vertically in this cell
    f_vert_merge: bool  # low bit of the vertical merge value
    f_vert_restart: bool  # high bit of the vertical merge value
    vert_align: int  # 0 top, 1 center, 2 bottom (tcgrf bits 7-8)
    w_width: int  # preferred cell width, twips
    # Raw 4x Brc80 border descriptors (16 bytes); not decoded in v1.
    borders: bytes
    other_flags: int = 0  # TCGRF bits outside horizontal and vertical merge values


@dataclass(frozen=True, slots=True)
class Tap:
    """One row's table structure decoded from ``sprmTDefTable``."""

    itc_mac: int  # number of columns (0..63)
    rgdxa_center: tuple[int, ...]  # (itc_mac+1) column edges, twips
    tc80s: tuple[Tc80, ...]  # itc_mac cell descriptors


def parse_tdef_table(operand: bytes) -> Tap:
    """Decode a ``sprmTDefTable`` operand into :class:`Tap`.

    ``operand`` is ``Prl.operand`` for sprm ``0xD608`` - it begins with the
    2-byte ``cb`` size prefix (kept by the grpprl walker), then the body.
    Raises :class:`DocError` when the body is too short for ``itcMac``.
    """
    if len(operand) < 3:
        raise DocError("sprmTDefTable operand shorter than size prefix + itcMac.")
    # operand[0:2] = the cb size field (already applied by parse_grpprl).
    itc_mac = operand[2]
    if itc_mac > _MAX_ITC:
        raise DocError(f"sprmTDefTable itcMac={itc_mac} exceeds the cap {_MAX_ITC}.")
    # Body (after the 2-byte prefix): itcMac(1) + rgdxa((n+1)*2) + rgTc80(n*20).
    body = operand[2:]
    need = 1 + (itc_mac + 1) * 2 + itc_mac * _TC80_SIZE
    if len(body) < need:
        raise DocError(
            f"sprmTDefTable body too short for itcMac={itc_mac}: "
            f"{len(body)} < {need} bytes."
        )
    rgdxa = struct.unpack_from(f"<{itc_mac + 1}h", body, 1)
    tc80_off = 1 + (itc_mac + 1) * 2
    tc80s: list[Tc80] = []
    for i in range(itc_mac):
        base = tc80_off + i * _TC80_SIZE
        tcgrf, w_width = struct.unpack_from("<HH", body, base)
        borders = body[base + 4 : base + _TC80_SIZE]
        tc80s.append(
            Tc80(
                f_first_merged=bool(tcgrf & _TCGRF_HORZ_MERGE_BIT0),
                f_merged=bool(tcgrf & _TCGRF_HORZ_MERGE_BIT1),
                f_vertical=bool(tcgrf & _TCGRF_F_VERTICAL),
                f_vert_merge=bool(tcgrf & _TCGRF_F_VERT_MERGE),
                f_vert_restart=bool(tcgrf & _TCGRF_F_VERT_RESTART),
                vert_align=(tcgrf & _TCGRF_VERT_ALIGN) >> 7,
                w_width=w_width,
                borders=borders,
                other_flags=tcgrf & ~0x0063,
            )
        )
    return Tap(itc_mac=itc_mac, rgdxa_center=rgdxa, tc80s=tuple(tc80s))


def effective_table_definition(prls: tuple[Prl, ...]) -> tuple[Tap | None, bool]:
    """Apply supported row definition and merge modifiers in their given order.

    The second result indicates that a merge-related state could not be
    determined reliably. Other table properties and property sources are not
    evaluated here.
    """
    tap: Tap | None = None
    uncertain = False
    structural_change = False
    saw_merge_property = False
    saw_merge_flags = False
    for prl in prls:
        if prl.sprm == SPRM_TDEFTABLE:
            try:
                tap = parse_tdef_table(prl.operand)
            except DocError:
                if saw_merge_flags or saw_merge_property:
                    uncertain = True
                tap = None
            if tap is not None:
                saw_merge_flags |= any(
                    c.f_first_merged or c.f_merged or c.f_vert_merge or c.f_vert_restart
                    for c in tap.tc80s
                )
        elif prl.sprm in (0x7621, 0x5622):
            # Insert/delete change cell indices and are not applied here.
            structural_change = True
        elif prl.sprm in (SPRM_TMERGE, SPRM_TSPLIT, SPRM_TVERTMERGE):
            saw_merge_property = True
            if tap is None or structural_change:
                uncertain = True
                continue
            cells = list(tap.tc80s)
            if prl.sprm in (SPRM_TMERGE, SPRM_TSPLIT):
                if len(prl.operand) != 2:
                    uncertain = True
                    continue
                first, limit = prl.operand
                if first >= len(cells) or limit < first or limit > len(cells):
                    uncertain = True
                    continue
                for i in range(first, limit):
                    value = 0 if prl.sprm == SPRM_TSPLIT else (2 if i == first else 1)
                    cells[i] = replace(
                        cells[i], f_first_merged=bool(value & 1), f_merged=bool(value & 2)
                    )
                # A partial edit can leave a continuation without an anchor.
                # Its rendering cannot be inferred safely from this row alone.
                active = False
                for cell in cells:
                    value = int(cell.f_first_merged) + 2 * int(cell.f_merged)
                    if value >= 2:
                        active = True
                    elif value == 0:
                        active = False
                    elif not active:
                        uncertain = True
            else:
                if (
                    len(prl.operand) != 3
                    or prl.operand[0] != 2
                    or prl.operand[1] >= len(cells)
                    or prl.operand[2] not in (0, 1, 3)
                ):
                    uncertain = True
                    continue
                _, index, value = prl.operand
                cells[index] = replace(
                    cells[index], f_vert_merge=bool(value & 1), f_vert_restart=bool(value & 2)
                )
            tap = replace(tap, tc80s=tuple(cells))
    if structural_change and (
        saw_merge_property
        or (tap is not None and any(
            c.f_first_merged or c.f_merged or c.f_vert_merge or c.f_vert_restart
            for c in tap.tc80s
        ))
    ):
        uncertain = True
    return tap, uncertain
