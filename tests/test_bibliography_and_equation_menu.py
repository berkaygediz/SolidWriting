# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for bibliography punctuation and display equation menu."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.editor.commands import insert_equation
from solidwriting.editor.paragraph_tools import CitationSource, format_bibliography_entry
from solidwriting.input import PagePoint
from solidwriting.layout.geometry import object_rect
from solidwriting.model.ops import locate_equation
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.format_context_menu import equation_context_entries


def test_bib_mla_no_double_period() -> None:
    source = CitationSource(
        tag="smith",
        author="Smith, J.",
        title="A Book",
        year="2020",
        publisher="Press.",
    )
    mla = format_bibliography_entry(source, "MLA")
    chicago = format_bibliography_entry(source, "Chicago")
    assert mla == "Smith, J. A Book. Press. 2020."
    assert chicago == "Smith, J. 2020. A Book. Press."
    assert ".." not in mla
    assert ".." not in chicago
    plain = CitationSource(tag="plain", author="Smith", title="Book", year="2020")
    assert format_bibliography_entry(plain, "MLA") == "Smith. Book. 2020."


def test_ui_display_equation_context_has_remove_action(build: Any) -> None:
    editor = build()
    editor.set_selection(
        DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 0))
    )
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="y"),)), display=True
    )
    editor.runtime.dispatch(insert_equation(equation))
    equation_id = next(
        block.id for block in editor.runtime.doc.blocks if block.kind == "equation"
    )
    rect = object_rect(editor.tree, equation_id)
    assert rect is not None
    point = PagePoint(
        page_index=rect.page_index,
        x=rect.x + rect.width / 2,
        y=rect.y + rect.height / 2,
        inside=True,
    )
    entries = equation_context_entries(editor, point)
    labels = [getattr(entry, "label", "") for entry in entries]
    assert "Equation Alignment" in labels
    assert "Remove Equation" in labels
    remove = next(entry for entry in entries if getattr(entry, "label", "") == "Remove Equation")
    remove.on_click()
    assert locate_equation(editor.runtime.doc, equation_id) is None
