# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Mixed fonts on tabbed lines use the same vertical metrics as other lines."""

from dataclasses import replace

import pytest
from test_engine import CHAR, PARA, doc_of, must_placed

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Paragraph, Run


@pytest.mark.parametrize("line_rule", [None, "exact", "atLeast"])
def test_tab_mixed_font_combines_vertical_metrics(line_rule: str | None) -> None:
    style = replace(PARA, line_rule=line_rule, line_height_px=20 if line_rule else None)
    sans = replace(CHAR, font_family="Liberation Sans", font_size_px=13.3333)
    mono = replace(CHAR, font_family="Courier New", font_size_px=13.3333)
    tab = Paragraph("tab", 0, (Run("A\t", sans), Run("B", mono)), style)
    plain = replace(tab, id="plain", runs=(Run("A ", sans), Run("B", mono)))
    engine = create_layout_engine()
    doc = doc_of(tab, plain)
    layout = engine.layout(doc)
    tab_line = must_placed(layout, "tab").pb.lines[0]
    plain_line = must_placed(layout, "plain").pb.lines[0]
    assert tab_line.height == pytest.approx(plain_line.height)
    assert tab_line.ascent == pytest.approx(plain_line.ascent)

    changed = replace(tab, revision=1, runs=(Run("A\t", mono), Run("B", sans)))
    changed_doc = replace(doc, blocks=(changed, plain))
    incremental = engine.layout(changed_doc)
    fresh = create_layout_engine().layout(changed_doc)
    assert must_placed(incremental, "tab").pb.lines == must_placed(fresh, "tab").pb.lines
