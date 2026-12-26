# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Single source for the model → WordprocessingML value mappings shared across the
document and style emitters and the headless TOC generator. Keeping these in one
place prevents the maps from drifting apart (they already had)."""

from __future__ import annotations

import re
from typing import Literal, Protocol

from unified_libs.xml.write import el

from solidwriting.formats.export_units import px_to_eighth_points
from solidwriting.model.highlight import HIGHLIGHT_NAME

__all__ = [
    "BorderEdgeSpec",
    "HIGHLIGHT_NAME",
    "JC",
    "TAB_LEADER",
    "TAB_VAL",
    "border_edge_xml",
    "hex_color",
]


JC: dict[Literal["left", "center", "right", "justify"], str] = {
    "left": "left",
    "center": "center",
    "right": "right",
    "justify": "both",
}

TAB_VAL: dict[str, str] = {
    "left": "left",
    "center": "center",
    "right": "right",
    "decimal": "decimal",
}

TAB_LEADER: dict[str, str] = {"dot": "dot", "dash": "hyphen", "underscore": "underscore"}

_BORDER_VAL: dict[str, str] = {"double": "double", "dashed": "dashed", "dotted": "dotted"}


def hex_color(c: str) -> str:
    """
    Normalize a model color to an OOXML color value: 6 lowercase hex digits (or
    the literal ``"auto"``). Strips a leading ``#`` and - crucially - expands
    3-digit hex shorthand (``#fff`` → ``ffffff``), which OOXML's schema rejects
    as a color value. Every color attribute in the exporter (run ``w:color``,
    ``w:shd w:fill``, border ``w:color``, page color) routes through here, so
    all of them stay schema-valid.
    """
    if c == "auto":
        return "auto"
    h = re.sub(r"^#", "", c).lower()
    if re.fullmatch(r"[0-9a-f]{3}", h):
        return re.sub(r"(.)", r"\1\1", h)  # #abc → aabbcc
    return h


class BorderEdgeSpec(Protocol):
    """A border edge in model terms - shared by cell, table, paragraph, and run
    borders (``CellBorder`` and friends are all structurally this).
    ``typing.Protocol`` rather than a frozen dataclass -
    ``solidwriting.model.document.CellBorder`` (``color``/``width_px``/``style``)"""

    @property
    def color(self) -> str: ...

    @property
    def width_px(self) -> float: ...

    @property
    def style(self) -> str | None: ...


def border_edge_xml(
    name: str, spec: BorderEdgeSpec | None, *, space_pt: int | None = 0
) -> str:
    """
    One border edge element (``w:top``, ``w:bottom``, ``w:bdr``, …): the ONE
    encoding of a model border edge as WordprocessingML, used by every border
    emitter in ``document_xml`` and ``style_props``. This exact mapping was earlier
    copy-pasted five times and is precisely the kind of duplication this module
    exists to prevent.
    """
    if spec is None:
        return ""
    val = _BORDER_VAL.get(spec.style or "", "single")
    attrs: dict[str, str | int] = {"w:val": val, "w:sz": px_to_eighth_points(spec.width_px)}
    if space_pt is not None:
        attrs["w:space"] = space_pt
    attrs["w:color"] = hex_color(spec.color)
    return el("w:" + name, attrs)
