# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from dataclasses import replace

import pytest

from solidwriting.layout.custom_registry import (
    CustomFontDef,
    CustomFontFaces,
    FontsConfig,
    FontSizing,
    active_font_registry,
    create_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.engine import LayoutEngineOptions, create_layout_engine
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import Document, PageMargins, Paragraph, Run, SectionProps

SECTION = SectionProps(
    page_width_px=816, page_height_px=1056, margin_px=PageMargins(96, 96, 96, 96)
)


class MeasureResult:
    def __init__(self, width: float) -> None:
        self.width = width
        self.font_bounding_box_ascent = 12.0
        self.font_bounding_box_descent = 4.0


class MeasureHost:
    def __init__(self, advance: float) -> None:
        self.font = ""
        self.advance = advance

    def measure_text(self, text: str) -> MeasureResult:
        return MeasureResult(len(text) * self.advance)


def document() -> Document:
    para = Paragraph(
        id="p",
        revision=0,
        runs=(
            Run("WiWiWi broad thin letters", replace(DEFAULT_CHAR_STYLE, font_family="SwapFace")),
        ),
        style=DEFAULT_PARA_STYLE,
    )
    return Document(SECTION, (para,))


def test_engine_context_generation_rebuilds() -> None:
    old = swap_measure_context(MeasureHost(5.0))
    try:
        doc = document()
        engine = create_layout_engine()
        before = engine.layout(doc)
        swap_measure_context(MeasureHost(9.0))
        after = engine.layout(doc)
        assert after != before
        assert after == create_layout_engine().layout(doc)
        assert engine.layout(doc) == after
    finally:
        swap_measure_context(old)


def test_engine_registry_state_rebuilds() -> None:
    previous = active_font_registry()
    first = create_font_registry()
    second = create_font_registry()
    second.register(FontsConfig(fonts=(
        CustomFontDef("SwapFace", CustomFontFaces("test.ttf"), FontSizing(1.2, 0.3)),
    )))
    try:
        set_active_font_registry(first)
        doc = document()
        engine = create_layout_engine()
        before = engine.layout(doc)
        set_active_font_registry(second)
        after = engine.layout(doc)
        assert after != before
        assert after == create_layout_engine().layout(doc)
        second.clear()
        after_clear = engine.layout(doc)
        assert after_clear == create_layout_engine().layout(doc)
        assert after_clear != after
    finally:
        set_active_font_registry(previous)


def test_engine_progressive_fallback_interleave() -> None:
    base = document().blocks[0]
    assert isinstance(base, Paragraph)
    blocks = tuple(
        replace(base, id=str(i), runs=(replace(base.runs[0], text=f"שלום {i}"),))
        for i in range(12)
    )
    doc = Document(SECTION, blocks)
    first_opts = LayoutEngineOptions(hebrew_fallback="FamilyA")
    second_opts = LayoutEngineOptions(hebrew_fallback="FamilyB")
    expected = create_layout_engine(opts=first_opts).layout(doc)
    stream = create_layout_engine(opts=first_opts).layout_progressive(doc, slice_s=1e-9)
    actual = None
    for item in stream:
        if item is None:
            create_layout_engine(opts=second_opts).layout(doc)
        else:
            actual = item
    assert actual == expected


def test_engine_progressive_measure_generation_change() -> None:
    old = swap_measure_context(MeasureHost(5.0))
    try:
        engine = create_layout_engine()
        stream = engine.layout_progressive(document(), slice_s=1e-9)
        assert next(stream) is None
        swap_measure_context(MeasureHost(9.0))
        with pytest.raises(RuntimeError, match="measurement inputs changed"):
            next(stream)
        assert engine.layout(document()) == create_layout_engine().layout(document())
    finally:
        swap_measure_context(old)
