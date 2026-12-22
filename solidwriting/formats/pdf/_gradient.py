# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Gradient specification painted by the ReportLab PDF backend."""

from __future__ import annotations

from typing import Literal


class PdfGradient:
    """A linear or radial gradient recorded for paint time."""

    __slots__ = ("coords", "kind", "stops")

    def __init__(self, kind: Literal["linear", "radial"], coords: tuple[float, ...]) -> None:
        self.kind = kind
        self.coords = coords
        self.stops: list[tuple[float, str]] = []

    def stop(self, offset: float, color: str) -> PdfGradient:
        self.stops.append((offset, color))
        return self
