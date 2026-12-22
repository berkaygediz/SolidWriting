# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Navigator style counts agree with the selection command."""

from dataclasses import replace

from e2e_helpers import doc_of

from solidwriting.editor.commands import style_instance_ranges
from solidwriting.model.stylesheet import NamedStyle, Stylesheet
from solidwriting.ui.editor_panes import _style_instance_counts


def test_style_counts_match_instance_ranges_in_one_scan() -> None:
    doc = doc_of("first", "second")
    first, second = doc.blocks
    base = first.runs[0]
    char = replace(base.style, char_style_id="Strong")
    first = replace(
        first,
        style=replace(first.style, named_style="Body"),
        runs=(replace(base, text="a", style=char), replace(base, text="", style=char),
              replace(base, text="b"), replace(base, text="c", style=char)),
    )
    second = replace(second, style=replace(second.style, named_style="Body"))
    sheet = Stylesheet(styles=(
        NamedStyle(id="Body", name="Body", char={}, para={}),
        NamedStyle(id="Strong", name="Strong", char={}, para={}, type="character"),
        NamedStyle(id="Unused", name="Unused", char={}, para={}),
    ), default_style_id="Body")
    doc = replace(doc, blocks=(first, second), stylesheet=sheet)
    counts = _style_instance_counts(doc, sheet)
    assert counts == {style.id: len(style_instance_ranges(doc, style.id)) for style in sheet.styles}
    assert counts == {"Body": 2, "Strong": 2, "Unused": 0}
