# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Small pure helpers shared by the DOCX model mapper mixins."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from solidwriting.formats.docx.types import (
    IRShapeFillNone,
    IRShapeFillSolid,
)
from solidwriting.model.document import (
    Block,
    Paragraph,
    ShapeFill,
    ShapeFillNone,
    ShapeFillSolid,
)


def _last_paragraph_of(mapped: Sequence[Block]) -> Paragraph | None:
    for b in reversed(mapped):
        if isinstance(b, Paragraph):
            return b
    return None


def _map_shape_fill(fill: Any) -> ShapeFill:
    if isinstance(fill, IRShapeFillNone):
        return ShapeFillNone()
    if isinstance(fill, IRShapeFillSolid):
        return ShapeFillSolid(color=fill.color)
    return ShapeFillSolid(color=fill.color)
