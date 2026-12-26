# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Layout helpers for OOXML ruby (interlinear) annotations.

The import path keeps the annotation subtree on the model run verbatim
(``CharStyle.ruby_xml``). This module parses that subtree so the layout
engine and the painter can honour the annotation visually.

No Qt, no IO, no docx imports - pure model-side Python.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

#: Valid w:rubyAlign tokens (ST_RubyAlign). Unknown values fall back to center.
RUBY_ALIGN_VALUES = ("center", "distribution", "spread", "left", "right")

#: upem for the annotation metrics is approximated as 0.8em of the base font;
#: OOXML scales rt by ``STRIKEOUT_SIZE`` - an annotation pitch of the stated
#: size covers the annotation glyph body.
ANNOTATION_ASCENT_RATIO = 0.8


@dataclass(frozen=True, slots=True)
class RubyInfo:
    """Parsed pieces of a w:ruby island.

    ``base_text`` is the annotated base text, ``rt_text`` the annotation text.
    Annotation size is in PIXELS at the island's declared half-point size
    (0.6667 px per half point at the default 96 dpi) or half the base font
    when w:hps is absent.
    """

    base_text: str
    rt_text: str
    align: str
    annotation_size_px: float
    annotation_ascent_px: float


_CACHE_MAX = 256
_cache: dict[str, RubyInfo | None] = {}


def _text_of_subtree(node: ET.Element | None) -> str:
    if node is None:
        return ""
    parts: list[str] = []
    for t in node.iter(f"{_W_NS}t"):
        if t.text:
            parts.append(t.text)
    return "".join(parts)


def parse_ruby_xml(xml: str, base_font_size_px: float) -> RubyInfo | None:
    """Parse a w:ruby subtree into the pieces the layout uses.

    Returns ``None`` when the subtree is malformed or empty - the caller keeps
    the verbatim island (round-trip fidelity) and simply pays no visual gap.
    """
    if not xml:
        return None
    cached = _cache.get(xml)
    if cached is not None:
        return cached
    try:
        # The island was captured with the source document's prefix bindings; the
        # captured subtree itself does not declare them. Wrap it so the parser
        # resolves the ``w:`` prefix (a parse of the bare island fails with an
        # unbound-prefix error).
        root = ET.fromstring(f'<root xmlns:w="{_W_NS[1:-1]}">{xml}</root>')[0]
    except ET.ParseError:
        _remember(xml, None)
        return None
    if root.tag != f"{_W_NS}ruby":
        _remember(xml, None)
        return None
    ruby_pr = root.find(f"{_W_NS}rubyPr")
    align = "center"
    annotation_size_px = base_font_size_px * 0.5
    if ruby_pr is not None:
        align_el = ruby_pr.find(f"{_W_NS}rubyAlign")
        if align_el is not None:
            val = align_el.get(f"{_W_NS}val")
            if val is not None and val in RUBY_ALIGN_VALUES:
                align = val
        hps_el = ruby_pr.find(f"{_W_NS}hps")
        if hps_el is not None:
            raw = hps_el.get(f"{_W_NS}val")
            if raw is not None:
                try:
                    half_points = float(raw)
                except ValueError:
                    half_points = 0.0
                if half_points > 0:
                    annotation_size_px = half_points * (96.0 / 72.0) / 2.0
    base_text = _text_of_subtree(root.find(f"{_W_NS}rubyBase"))
    rt_text = _text_of_subtree(root.find(f"{_W_NS}rt"))
    if not base_text and not rt_text:
        _remember(xml, None)
        return None
    info = RubyInfo(
        base_text=base_text,
        rt_text=rt_text,
        align=align,
        annotation_size_px=annotation_size_px,
        annotation_ascent_px=annotation_size_px * ANNOTATION_ASCENT_RATIO,
    )
    _remember(xml, info)
    return info


def _remember(xml: str, info: RubyInfo | None) -> None:
    if len(_cache) >= _CACHE_MAX:
        _cache.clear()
    _cache[xml] = info
