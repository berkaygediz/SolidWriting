# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Clx / piece-table text retrieval for Word 97+ (MS-DOC) documents."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import PAIR_CLX, Fib

__all__ = [
    "FComplexUnsupported",
    "Piece",
    "cp_for_byte",
    "extract_range",
    "extract_text",
    "piece_for_cp",
    "read_pieces",
]

#: ``FcCompressed.fCompressed`` (MS-DOC): piece bytes are ANSI, not UTF-16.
_COMPRESSED_BIT = 0x40000000
#: Mask leaving the raw 30-bit file offset.
_FC_MASK = 0x3FFFFFFF
#: Clx record markers (MS-DOC 2.4.1.1): 0x01 = Prc, 0x02 = Pcdt.
_CLX_PRC = 0x01
_CLX_PCDT = 0x02
#: FcCompressed exceptions to the direct 8-bit Unicode mapping (MS-DOC).
_COMPRESSED_CHARS = str.maketrans({
    0x82: "\u201a", 0x83: "\u0192", 0x84: "\u201e", 0x85: "\u2026",
    0x86: "\u2020", 0x87: "\u2021", 0x88: "\u02c6", 0x89: "\u2030",
    0x8a: "\u0160", 0x8b: "\u2039", 0x8c: "\u0152",
    0x91: "\u2018", 0x92: "\u2019", 0x93: "\u201c", 0x94: "\u201d",
    0x95: "\u2022", 0x96: "\u2013", 0x97: "\u2014", 0x98: "\u02dc",
    0x99: "\u2122", 0x9a: "\u0161", 0x9b: "\u203a", 0x9c: "\u0153",
    0x9f: "\u0178",
})


class FComplexUnsupported(DocError):
    """``fComplex`` documents use the Word 6/95 piece layout (``Plcfpcd``
    + ``fcMin``) which v1 deliberately does not parse."""


@dataclass(frozen=True, slots=True)
class Piece:
    """One Pcd from the piece table: where a CP range's bytes live.

    ``fc_base`` is the *masked* FcCompressed (bit 30 stripped) - the raw
    file offset for UTF-16 pieces, ``byte_offset * 2`` for compressed
    ones. Every piece therefore advances **2 fc per character**:
    ``fc_of(cp) = fc_base + 2 * (cp - cp_start)``.
    """

    cp_start: int
    cp_end: int
    fc_base: int
    compressed: bool
    prm: int = 0  # Pcd property modifier, retained for conservative callers

    def fc_of(self, cp: int) -> int:
        """The fc of ``cp`` within this piece (uniform +2 per CP)."""
        return self.fc_base + 2 * (cp - self.cp_start)

    def byte_of(self, cp: int) -> int:
        """The WordDocument byte offset of ``cp`` - the FKP ``rgfc`` space.

        Probe-verified: FKP ``rgfc`` boundaries equal these byte offsets
        (compressed pieces: ``fc_of(cp) // 2``, Unicode: ``fc_of(cp)``);
        the byte image of the whole story is contiguous even where raw fc
        jumps at a compressed/Unicode piece boundary.
        """
        if self.compressed:
            return self.fc_base // 2 + (cp - self.cp_start)
        return self.fc_base + 2 * (cp - self.cp_start)


def _decode_compressed(raw: bytes) -> str:
    """Decode FcCompressed bytes independently of the installation language."""
    return raw.decode("latin-1").translate(_COMPRESSED_CHARS)


def _find_pcdt(clx: bytes) -> bytes:
    """Return the PlcPcd payload of the Clx (skipping any Prc records)."""
    pos = 0
    while pos < len(clx):
        kind = clx[pos]
        if kind == _CLX_PCDT:
            if pos + 5 > len(clx):
                raise DocError("Truncated Pcdt header in the Clx.")
            (lcb,) = struct.unpack_from("<I", clx, pos + 1)
            payload = clx[pos + 5 : pos + 5 + lcb]
            if len(payload) != lcb:
                raise DocError("Clx Pcdt payload is truncated.")
            return payload
        if kind == _CLX_PRC:
            if pos + 5 > len(clx):
                raise DocError("Truncated Prc header in the Clx.")
            # MS-DOC: the Prc header carries a *signed* cbGrpprl.
            (cb,) = struct.unpack_from("<i", clx, pos + 1)
            if cb < 0 or pos + 5 + cb > len(clx):
                raise DocError("Clx Prc record runs past the Clx.")
            pos += 5 + cb
            continue
        raise DocError(f"Unexpected Clx record type 0x{kind:02X}.")
    raise DocError("Clx contains no piece table (Pcdt).")


def read_pieces(table_stream: bytes, fib: Fib) -> tuple[Piece, ...]:
    """Parse the Clx piece table into :class:`Piece` records (all stories).

    ``table_stream`` is the 0Table/1Table bytes named by
    ``fib.table_stream``. CP ranges may extend past ``ccp_text`` (footnote/
    header stories follow the main one) - the caller filters.
    """
    if fib.f_complex:
        raise FComplexUnsupported("fComplex documents are not supported.")
    pair = fib.pair(PAIR_CLX)
    if pair is None:
        raise DocError("The Clx (piece table) is missing from the Table stream.")
    fc_clx, lcb_clx = pair
    if fc_clx + lcb_clx > len(table_stream):
        raise DocError("The Clx runs past the end of the Table stream.")
    plcp = _find_pcdt(table_stream[fc_clx : fc_clx + lcb_clx])

    # PlcPcd: (n + 1) CPs x u32, then n Pcds x 8 bytes.
    if len(plcp) < 4 or (len(plcp) - 4) % 12 != 0:
        raise DocError("PlcPcd has an invalid length.")
    n_pieces = (len(plcp) - 4) // 12
    cps = struct.unpack_from(f"<{n_pieces + 1}I", plcp, 0)
    pcds_off = (n_pieces + 1) * 4

    pieces: list[Piece] = []
    for i in range(n_pieces):
        pcd = plcp[pcds_off + i * 8 : pcds_off + i * 8 + 8]
        if len(pcd) != 8:
            raise DocError("PlcPcd Pcd slot is truncated.")
        (fc_raw,) = struct.unpack_from("<I", pcd, 2)
        pieces.append(
            Piece(
                cp_start=cps[i],
                cp_end=cps[i + 1],
                fc_base=fc_raw & _FC_MASK,
                compressed=bool(fc_raw & _COMPRESSED_BIT),
                prm=struct.unpack_from("<H", pcd, 6)[0],
            )
        )
    return tuple(pieces)


def piece_for_cp(pieces: tuple[Piece, ...], cp: int) -> Piece | None:
    """The piece containing ``cp``, or None when no piece covers it."""
    for piece in pieces:
        if piece.cp_start <= cp < piece.cp_end:
            return piece
    return None


def cp_for_byte(pieces: tuple[Piece, ...], byte: int) -> int | None:
    """The main-story CP whose WordDocument byte offset is ``byte``.

    Inverse of :meth:`Piece.byte_of`; the story's byte image is contiguous
    (probe-verified), so exactly one piece can own ``byte``.
    """
    for piece in pieces:
        if not piece.compressed:
            # Unicode piece: bytes span 2 per CP from fc_base.
            if piece.fc_base <= byte < piece.fc_base + 2 * (piece.cp_end - piece.cp_start):
                return piece.cp_start + (byte - piece.fc_base) // 2
        else:
            base = piece.fc_base // 2
            if base <= byte < base + (piece.cp_end - piece.cp_start):
                return piece.cp_start + (byte - base)
    return None


def extract_text(word_document: bytes, table_stream: bytes, fib: Fib) -> str:
    """Decode the main story (first ``fib.ccp_text`` CPs) of the document.

    ``word_document`` is the WordDocument stream bytes, ``table_stream``
    the 0Table/1Table bytes named by ``fib.table_stream``.
    """
    if fib.f_complex:
        raise FComplexUnsupported("fComplex documents are not supported.")
    if fib.ccp_text <= 0:
        return ""
    pieces = read_pieces(table_stream, fib)

    out: list[str] = []
    remaining = fib.ccp_text
    for piece in pieces:
        if remaining <= 0:
            break
        ncp = min(piece.cp_end, piece.cp_start + remaining) - piece.cp_start
        if ncp <= 0:
            continue
        if piece.compressed:
            offset = piece.fc_base // 2
            raw = word_document[offset : offset + ncp]
            if len(raw) < ncp:
                raise DocError("Compressed piece runs past the WordDocument stream.")
            out.append(_decode_compressed(raw))
        else:
            offset = piece.fc_base
            raw = word_document[offset : offset + ncp * 2]
            if len(raw) < ncp * 2:
                raise DocError("Unicode piece runs past the WordDocument stream.")
            out.append(raw.decode("utf-16-le", errors="replace"))
        remaining -= ncp
    return "".join(out)


def extract_range(word_document: bytes, table_stream: bytes, fib: Fib, cp_a: int, cp_b: int) -> str:
    """Decode the story CP range ``[cp_a, cp_b)`` (any story, not just main).

    The piece table indexes every story in one continuous CP space (main,
    footnotes, header/footer, ...), so a caller that knows an absolute CP
    range - e.g. one PlcffHdd interval shifted by ``ccp_text + ccp_ftn`` -
    can decode it here. Same guards and codecs as :func:`extract_text`;
    an empty range decodes to ``""``.
    """
    if fib.f_complex:
        raise FComplexUnsupported("fComplex documents are not supported.")
    if cp_b <= cp_a:
        return ""
    pieces = read_pieces(table_stream, fib)

    out: list[str] = []
    for piece in pieces:
        # Overlap of [piece.cp_start, piece.cp_end) with [cp_a, cp_b).
        lo = max(piece.cp_start, cp_a)
        hi = min(piece.cp_end, cp_b)
        ncp = hi - lo
        if ncp <= 0:
            continue
        if piece.compressed:
            offset = piece.fc_base // 2 + (lo - piece.cp_start)
            raw = word_document[offset : offset + ncp]
            if len(raw) < ncp:
                raise DocError("Compressed piece runs past the WordDocument stream.")
            out.append(_decode_compressed(raw))
        else:
            offset = piece.fc_base + 2 * (lo - piece.cp_start)
            raw = word_document[offset : offset + ncp * 2]
            if len(raw) < ncp * 2:
                raise DocError("Unicode piece runs past the WordDocument stream.")
            out.append(raw.decode("utf-16-le", errors="replace"))
    return "".join(out)
