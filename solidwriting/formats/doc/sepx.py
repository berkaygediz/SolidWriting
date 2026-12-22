# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Section geometry (Sepx) extraction for Word 97+ (.doc) documents."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from solidwriting.formats.doc.fib import PAIR_DOP, PAIR_PLCF_SED, Fib

__all__ = [
    "SectionGeometry",
    "read_geometry",
    "read_mirror_margins",
]

#: Section SPRM -> geometry field. Every operand is 2 bytes LE; 0x9023 /
#: 0x9024 (YAS) are signed - Word uses a negative value to mean "fixed
#: margin", so the absolute value is taken at read time.
_SPRMS: dict[int, str] = {
    0xB01F: "page_width_twips",  # sprmSXaPage
    0xB020: "page_height_twips",  # sprmSYaPage
    0xB021: "margin_left_twips",  # sprmSDxaLeft
    0xB022: "margin_right_twips",  # sprmSDxaRight
    0x9023: "margin_top_twips",  # sprmSDyaTop (signed)
    0x9024: "margin_bottom_twips",  # sprmSDyaBottom (signed)
    0xB025: "gutter_twips",  # sprmSDzaGutter
    0xB017: "header_distance_twips",  # sprmSDyaHdrTop
    0xB018: "footer_distance_twips",  # sprmSDyaHdrBottom
}

_SIGNED = frozenset((0x9023, 0x9024))


@dataclass(frozen=True, slots=True)
class SectionGeometry:
    """Section page geometry in twips (1/20 pt); ``None`` = SPRM absent."""

    page_width_twips: int | None = None
    page_height_twips: int | None = None
    margin_top_twips: int | None = None
    margin_right_twips: int | None = None
    margin_bottom_twips: int | None = None
    margin_left_twips: int | None = None
    gutter_twips: int | None = None
    header_distance_twips: int | None = None
    footer_distance_twips: int | None = None


def read_geometry(word_document: bytes, table_stream: bytes, fib: Fib) -> SectionGeometry:
    """Page geometry of the first section's Sepx (corpus is single-section).

    Returns all-``None`` when PlcffSed is absent/malformed or the Sepx
    record runs past the WordDocument stream - callers keep their
    defaults, same as a section without explicit geometry.
    """
    pair = fib.pair(PAIR_PLCF_SED)
    if pair is None:
        return SectionGeometry()
    fc, lcb = pair
    if lcb < 20 or (lcb - 4) % 16 or fc + lcb > len(table_stream):
        return SectionGeometry()
    n = (lcb - 4) // 16
    # Sed: fn(2) | fcSepx(4) - first section only (n == 1 in the corpus).
    sed_off = fc + 4 * (n + 1)
    if sed_off + 6 > len(table_stream):
        return SectionGeometry()
    fc_sepx = struct.unpack_from("<i", table_stream, sed_off + 2)[0]
    if fc_sepx < 0 or fc_sepx + 2 > len(word_document):
        return SectionGeometry()
    cb = struct.unpack_from("<H", word_document, fc_sepx)[0]
    end = fc_sepx + 2 + cb
    if end > len(word_document):
        return SectionGeometry()
    window = word_document[fc_sepx + 2 : end]

    values: dict[str, int] = {}
    for sig, field in _SPRMS.items():
        pos = window.find(struct.pack("<H", sig))
        if 0 <= pos and pos + 4 <= len(window):
            operand = struct.unpack_from("<H", window, pos + 2)[0]
            if sig in _SIGNED:
                operand = abs(struct.unpack_from("<h", window, pos + 2)[0])
            values[field] = operand
    return SectionGeometry(**values)


def read_mirror_margins(table_stream: bytes, fib: Fib) -> bool:
    """DopBase ``fMirrorMargins`` (DOP pair 31, byte 6 bit 5).

    ``False`` when the DOP is absent or shorter than 7 bytes. Layout
    flips left/right margins (and puts the gutter on the outside edge)
    when this is set - parity with the docx settings import.
    """
    pair = fib.pair(PAIR_DOP)
    if pair is None:
        return False
    fc, lcb = pair
    if lcb < 7 or fc + 7 > len(table_stream):
        return False
    return bool(table_stream[fc + 6] & 0x20)
