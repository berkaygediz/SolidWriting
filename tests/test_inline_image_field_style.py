# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline picture payloads are content, not inherited field formatting."""

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build  # noqa: F401
from e2e_helpers import doc_of, place_caret
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.editor.commands import field_base_style, insert_inline_equation
from solidwriting.model.document import InlineImage, Paragraph, Run


def test_inline_image_field_base_style_does_not_copy_payload() -> None:
    doc = doc_of("x")
    paragraph = doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    image = InlineImage(src="image", width_px=12, height_px=8)
    style = replace(paragraph.runs[0].style, inline_image=image, bold=True)
    paragraph = replace(paragraph, runs=(Run("\ufffc", style),))
    doc = replace(doc, blocks=(paragraph,))
    result = field_base_style(doc, paragraph.id, 0)
    assert result is not None and result.inline_image is None and result.bold


def test_inline_image_equation_insert_does_not_duplicate_payload(build: Any) -> None:
    doc = doc_of("x")
    paragraph = doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    image = InlineImage(src="image", width_px=12, height_px=8)
    style = replace(paragraph.runs[0].style, inline_image=image)
    paragraph = replace(paragraph, runs=(Run("\ufffc", style),))
    editor = build(doc=replace(doc, blocks=(paragraph,)))
    place_caret(editor, paragraph.id, 0)
    equation = MathEquation(root=MathRow(children=(MathIdent(text="x"),)), display=False)
    editor.runtime.dispatch(insert_inline_equation(equation))
    result = editor.runtime.doc.blocks[0]
    assert isinstance(result, Paragraph)
    assert sum(r.style.inline_image is not None for r in result.runs) == 1
    equation_run = next(r for r in result.runs if r.style.equation is not None)
    assert equation_run.style.inline_image is None
