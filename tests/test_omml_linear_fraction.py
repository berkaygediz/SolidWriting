# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preserve the distinct OMML fraction forms."""

import pytest
from unified_libs.math.layout.layout_math import MathLayoutCtx, MathStyle, layout_math_row
from unified_libs.math.layout.math_font import (
    GlyphMetrics,
    MathConstants,
    default_math_constants,
)
from unified_libs.math.math_ast import MathEquation
from unified_libs.math.mathml import (
    mathml_to_omml,
    omml_to_mathml,
    parse_mathml,
    serialize_mathml,
)
from unified_libs.xml.model import is_element_node
from unified_libs.xml.reader import parse_strict

_SIZE = 20.0


class _StubFont:
    family = "stub"

    def measure(self, text: str, size_px: float, italic: bool, bold: bool) -> GlyphMetrics:
        return GlyphMetrics(
            width=len(text) * size_px * 0.5,
            ascent=size_px * 0.7,
            descent=size_px * 0.2,
            italic_correction=0.0,
        )

    def constants(self, size_px: float) -> MathConstants:
        return default_math_constants(size_px)


_CTX = MathLayoutCtx(font=_StubFont(), style=MathStyle(size_px=_SIZE, cramped=False))


@pytest.mark.parametrize("kind", ["lin", "noBar", "skw"])
def test_omml_fraction_linear_kind_roundtrip(kind: str) -> None:
    xml = (
        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        f'<m:f><m:fPr><m:type m:val="{kind}"/></m:fPr>'
        "<m:num><m:r><m:t>123</m:t></m:r></m:num>"
        "<m:den><m:r><m:t>456</m:t></m:r></m:den></m:f></m:oMath>"
    )
    root = next(node for node in parse_strict(xml) if is_element_node(node))
    equation = MathEquation(root=omml_to_mathml(root), display=False)
    restored = parse_mathml(serialize_mathml(equation))
    assert f'm:val="{kind}"' in mathml_to_omml(restored)


def test_linear_fraction_geometry_and_mathml() -> None:
    linear = parse_mathml(
        '<math><mfrac data-unified-fraction="linear">'
        "<mn>123</mn><mn>456</mn></mfrac></math>"
    )
    box = layout_math_row(linear.root.children, _CTX)
    one = next(g for g in box.glyphs if g.text == "123")
    two = next(g for g in box.glyphs if g.text == "456")
    slash = next(g for g in box.glyphs if g.text == "⁄")
    assert one.y == two.y == slash.y
    assert one.x < slash.x < two.x
    assert not box.rules
