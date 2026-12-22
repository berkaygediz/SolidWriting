# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Header/footer story (HDD) extraction for Word 97+ (.doc) documents."""

from __future__ import annotations

import struct

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import PAIR_PLCF_HDD, Fib
from solidwriting.formats.doc.piece import FComplexUnsupported, extract_range

__all__ = [
    "BAND_FIELDS",
    "LEAD_MARKERS",
    "extract_story",
    "read_plcf_hdd",
    "section_bands",
]

#: SectionProps attribute names for one section's 6 HDD slots, in PlcffHdd
#: interval order. Ground truth: LibreOffice conversion of sample_ec3748279b0f maps
#: header/footerReference even/default/first onto slots 0..5 exactly.
BAND_FIELDS: tuple[str, ...] = (
    "header_even",
    "header",
    "footer_even",
    "footer",
    "header_first",
    "footer_first",
)

#: Story-type lead markers (MS-DOC 2.2.2): header, footer, and the
#: first-page variant seen on real content. Hidden, never stripped.
LEAD_MARKERS = frozenset("\x03\x04\x08")

#: Slots per section group (MS-DOC 2.4.6: even/odd/first x header/footer).
_SLOTS = len(BAND_FIELDS)


def read_plcf_hdd(table_stream: bytes, fib: Fib) -> tuple[tuple[int, int], ...]:
    """The PlcffHdd CP intervals (hdd-story-local CPs), in file order.

    Empty intervals (``a == b``) are kept - they carry the slot positions
    the group layout depends on. Returns ``()`` when the pair is absent
    or the document has no header/footer story.
    """
    pair = fib.pair(PAIR_PLCF_HDD)
    if pair is None or fib.ccp_hdd <= 0:
        return ()
    fc, lcb = pair
    if lcb < 8 or lcb % 4:
        raise DocError("PlcffHdd length is not a CP array.")
    count = lcb // 4
    if fc + lcb > len(table_stream):
        raise DocError("PlcffHdd runs past the table stream.")
    cps = struct.unpack_from(f"<{count}I", table_stream, fc)
    return tuple((cps[i], cps[i + 1]) for i in range(count - 1))


def section_bands(intervals: tuple[tuple[int, int], ...]) -> tuple[tuple[int, int], ...]:
    """Pick the section group whose 6 slots should populate SectionProps.

    Layout is ``(nSections + 1)`` groups of :data:`BAND_FIELDS` slots plus
    a tail interval (MS-DOC 2.4.6; corpus: 13 intervals = 6 + 6 + 1).
    Groups are walked newest-first - the LAST group holds the real bands
    in this corpus, earlier groups are marker-only stubs - and the first
    group with any non-empty slot wins. With no content anywhere the last
    group is returned so callers decode it to all-``None`` bands.
    """
    n = len(intervals)
    if n < _SLOTS:
        return ()
    groups = (n - 1) // _SLOTS if (n - 1) % _SLOTS == 0 else n // _SLOTS
    if groups <= 0:
        return ()
    for g in range(groups - 1, -1, -1):
        group = intervals[g * _SLOTS : (g + 1) * _SLOTS]
        if any(b > a for a, b in group):
            return group
    return intervals[(groups - 1) * _SLOTS : groups * _SLOTS]


def extract_story(
    word_document: bytes,
    table_stream: bytes,
    fib: Fib,
    cp_a: int,
    cp_b: int,
) -> str:
    """Decode ``[cp_a, cp_b)`` of the shared CP space (any story).

    Thin wrapper over :func:`solidwriting.formats.doc.piece.extract_range` with
    the guards a story caller needs: complex piece tables are unsupported
    and a range outside the decoded pieces is an error, not a silent "".
    """
    if fib.f_complex:
        raise FComplexUnsupported("fComplex documents are not supported.")
    if cp_b <= cp_a:
        return ""
    text = extract_range(word_document, table_stream, fib, cp_a, cp_b)
    if len(text) != cp_b - cp_a:
        raise DocError("Header/footer story range runs past the piece table.")
    return text
