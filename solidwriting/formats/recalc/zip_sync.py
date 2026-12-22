# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Rewrite ZIP members with stable timestamps."""

from __future__ import annotations

import io
import zipfile

__all__ = ["unzip_sync", "zip_sync"]

_ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def unzip_sync(data: bytes) -> dict[str, bytes]:
    parts: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            parts[info.filename] = zf.read(info)
    return parts


def zip_sync(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in parts.items():
            info = zipfile.ZipInfo(filename=name, date_time=_ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            zf.writestr(info, content)
    return buf.getvalue()
