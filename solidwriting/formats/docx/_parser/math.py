# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Bookmark naming and OMML display-equation sizing helpers for the DOCX parser."""

from __future__ import annotations

import math

from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX

from solidwriting.formats.docx.units import half_points_to_px
from solidwriting.formats.docx.xml import XmlNode, _parse_number, attr, children, el

# OOXML keeps its own scratch bookmarks in the file (`_GoBack`,
# `_Toc_Placeholder`) and hides them behind the Bookmark dialog's "Hidden
# bookmarks" box; keeps them in the model too and filters at display.
# Visible names are the ones that are not hidden and do not start with '_'.
# Dropping them here would lose them on every OOXML round trip, so they are
# imported and filtered by the Marks list instead.


def bookmark_name(node: XmlNode) -> str | None:
    name = attr(node, "w:name")
    return name if name else None


def math_para_jc(node: XmlNode) -> str | None:
    """
    Alignment of a display equation from ``m:oMathPara/m:oMathParaPr/m:jc``.
    Returns ``"left"``/``"center"``/``"right"``, or ``None`` for anything else.
    """
    pr = el(node, "m:oMathParaPr")
    jc = el(pr, "m:jc") if pr is not None else None
    v = attr(jc, "m:val") if jc is not None else None
    if v in ("left", "right"):
        return v
    if v in ("center", "centerGroup"):
        return "center"
    return None


def math_para_scale(p_node: XmlNode) -> float | None:
    """
    Uniform scale of a display equation from its paragraph's run font size
    (``w:p/w:pPr/w:rPr/w:sz``, half-points) relative to the base display size.
    Returns ``None`` when absent or ≈1 (the default size).
    """
    p_pr = el(p_node, "w:pPr")
    r_pr = el(p_pr, "w:rPr") if p_pr is not None else None
    sz = el(r_pr, "w:sz") if r_pr is not None else None
    hp = float("nan")
    if sz is not None:
        raw = attr(sz, "w:val")
        n = None if raw is None else _parse_number(raw)
        hp = float("nan") if n is None else n
    if not math.isfinite(hp) or hp <= 0:
        return None
    scale = half_points_to_px(hp) / EQUATION_DISPLAY_PX
    return None if abs(scale - 1) < 0.02 else scale


def math_uniform_run_size(math_para: XmlNode) -> float | None:
    """Return the explicit half-point size when every math run has the same size."""
    stack = [math_para]
    sizes: list[float] = []
    while stack:
        node = stack.pop()
        if node.tagName == "m:r":
            r_pr = el(node, "w:rPr")
            size_node = el(r_pr, "w:sz") if r_pr is not None else None
            raw = attr(size_node, "w:val") if size_node is not None else None
            size = _parse_number(raw) if raw is not None else None
            if size is None or not math.isfinite(size) or size <= 0:
                return None
            sizes.append(size)
        else:
            stack.extend(children(node))
    if not sizes or any(size != sizes[0] for size in sizes[1:]):
        return None
    return sizes[0]
