# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Raster picture payloads from the Data stream (v2)."""

from __future__ import annotations

import struct

__all__ = ["decode_picture"]

#: Sanity bounds for decoded pixel dimensions (guards mis-tagged data).
_MAX_DIM = 20_000


def _dims_ok(width: int, height: int) -> bool:
    return 0 < width <= _MAX_DIM and 0 < height <= _MAX_DIM


def _png(record: bytes) -> tuple[bytes, str, int, int] | None:
    magic = record.find(b"\x89PNG\r\n\x1a\n")
    if magic < 0 or magic + 24 > len(record):
        return None
    width, height = struct.unpack_from(">II", record, magic + 16)
    if not _dims_ok(width, height):
        return None
    # Cut at the IEND chunk: [len 4][IEND 4][crc 4].
    end = record.find(b"IEND", magic + 8)
    if end < 0 or end + 8 > len(record):
        end = len(record)
    else:
        end += 8
    return record[magic:end], "image/png", width, height


def _jpeg(record: bytes) -> tuple[bytes, str, int, int] | None:
    magic = record.find(b"\xff\xd8\xff")
    if magic < 0:
        return None
    # Walk segments to a SOFn frame header (height/width live there).
    pos = magic + 2
    width = height = 0
    while pos + 9 < len(record):
        if record[pos] != 0xFF:
            pos += 1
            continue
        marker = record[pos + 1]
        if marker == 0xFF:  # fill byte
            pos += 1
            continue
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            pos += 2  # standalone marker, no length
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack_from(">HH", record, pos + 5)
            break
        (seg_len,) = struct.unpack_from(">H", record, pos + 2)
        if seg_len < 2:
            break
        pos += 2 + seg_len
    if not _dims_ok(width, height):
        return None
    tail = record.find(b"\xff\xd9", magic + 2)
    end = len(record) if tail < 0 else tail + 2
    return record[magic:end], "image/jpeg", width, height


def _gif(record: bytes) -> tuple[bytes, str, int, int] | None:
    magic = record.find(b"GIF8")
    if magic < 0 or magic + 10 > len(record):
        return None
    width, height = struct.unpack_from("<HH", record, magic + 6)
    if not _dims_ok(width, height):
        return None
    return record[magic:], "image/gif", width, height


def _bmp(record: bytes) -> tuple[bytes, str, int, int] | None:
    magic = record.find(b"BM")
    if magic < 0 or magic + 26 > len(record):
        return None
    width, raw_height = struct.unpack_from("<ii", record, magic + 18)
    height = abs(raw_height)
    if not _dims_ok(width, height):
        return None
    (bf_size,) = struct.unpack_from("<I", record, magic + 2)
    end = len(record)
    if magic + bf_size <= len(record) and bf_size >= 26:
        end = magic + bf_size
    return record[magic:end], "image/bmp", width, height


def _wmf_placeable(record: bytes) -> tuple[bytes, str, int, int] | None:
    # 0x9AC6CD D7 placeable header: bounds at +6 (left/top/right/bottom).
    magic = record.find(b"\xd7\xcd\xc6\x9a")
    if magic < 0 or magic + 14 > len(record):
        return None
    left, top, right, bottom = struct.unpack_from("<hhhh", record, magic + 6)
    width, height = right - left, bottom - top
    if not _dims_ok(width, height):
        return None
    return record[magic:], "image/x-wmf", width, height


#: Signature decoders, tried in order (cheap find first / most specific first).
_DECODERS = (_png, _jpeg, _gif, _bmp, _wmf_placeable)


def decode_picture(record: bytes) -> tuple[bytes, str, int, int] | None:
    """Decode one Data-stream record -> ``(payload, mime, width, height)``.

    ``record`` should be the bounded record slice (``Data[loc : loc + total]``).
    Returns ``None`` when no known raster signature (with sane dimensions)
    is found - vector drawings and stale records stay dropped.
    """
    if len(record) < 8:
        return None
    for decode in _DECODERS:
        decoded = decode(record)
        if decoded is not None:
            return decoded
    return None
