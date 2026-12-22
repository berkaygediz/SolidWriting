# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
Mirrors the importer's ``WarningSink``. One entry per code; repeats bump
``count`` so the UI can show ``image-format-unsupported ×4``. No Qt.
"""

from __future__ import annotations

from solidwriting.formats.export_types import ExportWarning

__all__ = ["WarningSink"]


class WarningSink:

    __slots__ = ("_map",)

    def __init__(self) -> None:
        self._map: dict[str, ExportWarning] = {}

    def warn(self, code: str, detail: str | None = None) -> None:
        existing = self._map.get(code)
        if existing is not None:
            existing.count += 1
            return
        self._map[code] = (
            ExportWarning(code=code) if detail is None else ExportWarning(code=code, detail=detail)
        )

    def list(self) -> tuple[ExportWarning, ...]:
        return tuple(self._map.values())
