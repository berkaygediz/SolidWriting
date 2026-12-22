# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""FKP (512-byte format page) readers: CHPX and PAPX properties."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import PAIR_PLCF_BTE_CHPX, PAIR_PLCF_BTE_PAPX, Fib
from solidwriting.formats.doc.sprm import Prl, parse_grpprl

__all__ = [
    "ChpxRun",
    "PapxRun",
    "read_chpx_fkp",
    "read_papx_fkp",
]

#: Size of one format page (MS-DOC: every FKP is 512 bytes).
_FKP_SIZE = 512
#: ``PnBte``: only the low 22 bits carry the page number.
_PN_MASK = 0x3FFFFF
#: Spec bounds for the run/paragraph counts (``crun`` <= 0x65, ``cpara`` <= 0x1D).
_MAX_CRUN = 0x65
_MAX_CPARA = 0x1D
#: BxPap record: 1-byte bOffset + 12 reserved bytes.
_BXPAP_SIZE = 13


@dataclass(frozen=True, slots=True)
class ChpxRun:
    """One CHPX run: FC range in WordDocument-fc space + its direct props."""

    fc_start: int
    fc_end: int
    prls: tuple[Prl, ...]


@dataclass(frozen=True, slots=True)
class PapxRun:
    """One PAPX entry: paragraph (or table-row) FC range + style id + props.

    ``fc_start``/``fc_end`` delimit the paragraph in fc space; table-row
    end marks use the same record (the row's PAPX carries
    ``sprmTDefTable``).
    """

    fc_start: int
    fc_end: int
    istd: int
    prls: tuple[Prl, ...]


def _plc_bte(
    table_stream: bytes, pair: tuple[int, int], label: str
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Parse a PlcBte: (aFc boundaries, aPn page numbers)."""
    fc, lcb = pair
    if fc + lcb > len(table_stream):
        raise DocError(f"The {label} index runs past the end of the Table stream.")
    if lcb < 4 or (lcb - 4) % 8 != 0:
        raise DocError(f"The {label} index has an invalid length.")
    blob = table_stream[fc : fc + lcb]
    n = (lcb - 4) // 8
    a_fc = struct.unpack_from(f"<{n + 1}I", blob, 0)
    a_pn_raw = struct.unpack_from(f"<{n}I", blob, (n + 1) * 4)
    a_pn = tuple(pn & _PN_MASK for pn in a_pn_raw)
    return a_fc, a_pn


def _fkp_page(word_document: bytes, pn: int, label: str) -> bytes:
    """The 512-byte format page at WordDocument offset ``pn * 512``."""
    off = pn * _FKP_SIZE
    page = word_document[off : off + _FKP_SIZE]
    if len(page) != _FKP_SIZE:
        raise DocError(f"The {label} page at pn={pn} runs past the WordDocument stream.")
    return page


def read_chpx_fkp(word_document: bytes, table_stream: bytes, fib: Fib) -> tuple[ChpxRun, ...]:
    """Every CHPX run of the document, ordered by FC.

    Empty ``prls`` mean "no direct character formatting for this run"
    (rgb entry 0 or a Chpx with ``cb`` 0).
    """
    pair = fib.pair(PAIR_PLCF_BTE_CHPX)
    if pair is None:
        raise DocError("The CHPX FKP index is missing from the Table stream.")
    a_fc, a_pn = _plc_bte(table_stream, pair, "CHPX")
    runs: list[ChpxRun] = []
    for pn in a_pn:
        page = _fkp_page(word_document, pn, "ChpxFkp")
        crun = page[_FKP_SIZE - 1]
        if crun == 0:
            continue
        if crun > _MAX_CRUN:
            raise DocError(f"ChpxFkp crun={crun} exceeds the spec bound 0x{_MAX_CRUN:02X}.")
        rgfc = struct.unpack_from(f"<{crun + 1}I", page, 0)
        rgb_off = (crun + 1) * 4
        for i in range(crun):
            entry = page[rgb_off + i]
            prls: tuple[Prl, ...] = ()
            if entry != 0:
                chpx_off = entry * 2
                cb = page[chpx_off]
                grpprl = page[chpx_off + 1 : chpx_off + 1 + cb]
                if len(grpprl) != cb:
                    raise DocError("Chpx grpprl runs past the ChpxFkp page.")
                prls = parse_grpprl(grpprl)
            runs.append(ChpxRun(fc_start=rgfc[i], fc_end=rgfc[i + 1], prls=prls))
    return tuple(runs)


def _papx_in_fkp(page: bytes, b_offset: int) -> tuple[int, tuple[Prl, ...]]:
    """Decode the PapxInFkp at ``b_offset * 2`` -> (istd, grpprl prls)."""
    off = b_offset * 2
    if off >= _FKP_SIZE - 1:
        raise DocError("PapxInFkp bOffset points past the PapxFkp page.")
    cb = page[off]
    if cb != 0:
        grp_off = off + 1
        grp_len = 2 * cb - 1
    else:
        if off + 1 >= _FKP_SIZE - 1:
            raise DocError("PapxInFkp cb' byte is missing.")
        cb_prime = page[off + 1]
        if cb_prime < 1:
            raise DocError("PapxInFkp cb' must be at least 1.")
        grp_off = off + 2
        grp_len = 2 * cb_prime
    # The structure must end before the trailing cpara byte (offset 511).
    if grp_off + grp_len > _FKP_SIZE - 1:
        raise DocError("GrpPrlAndIstd runs past the PapxFkp page.")
    grp = page[grp_off : grp_off + grp_len]
    if grp_len < 2:
        raise DocError("GrpPrlAndIstd is too short to hold an istd.")
    (istd,) = struct.unpack_from("<H", grp, 0)
    return istd, parse_grpprl(grp, 2, len(grp) - 2)


def read_papx_fkp(word_document: bytes, table_stream: bytes, fib: Fib) -> tuple[PapxRun, ...]:
    """Every PAPX entry (paragraph / table-row) of the document, ordered by FC."""
    pair = fib.pair(PAIR_PLCF_BTE_PAPX)
    if pair is None:
        raise DocError("The PAPX FKP index is missing from the Table stream.")
    a_fc, a_pn = _plc_bte(table_stream, pair, "PAPX")
    runs: list[PapxRun] = []
    for pn in a_pn:
        page = _fkp_page(word_document, pn, "PapxFkp")
        cpara = page[_FKP_SIZE - 1]
        if cpara == 0:
            continue
        if cpara > _MAX_CPARA:
            raise DocError(f"PapxFkp cpara={cpara} exceeds the spec bound 0x{_MAX_CPARA:02X}.")
        rgfc = struct.unpack_from(f"<{cpara + 1}I", page, 0)
        bx_off = (cpara + 1) * 4
        for i in range(cpara):
            b_offset = page[bx_off + i * _BXPAP_SIZE]
            if b_offset == 0:
                # No PapxInFkp: every property takes its default (Normal).
                runs.append(PapxRun(fc_start=rgfc[i], fc_end=rgfc[i + 1], istd=0, prls=()))
                continue
            istd, prls = _papx_in_fkp(page, b_offset)
            runs.append(PapxRun(fc_start=rgfc[i], fc_end=rgfc[i + 1], istd=istd, prls=prls))
    return tuple(runs)
