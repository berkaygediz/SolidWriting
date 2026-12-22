# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Review decorations must carry Qt-paintable colours."""
from __future__ import annotations

from typing import Any

from e2e_helpers import CHAR, doc_of  # noqa: F401 - fixture re-export
from e2e_helpers import build as build

from solidwriting.model.document import Run
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.qt_canvas import qcolor


def test_a_comment_decoration_carries_a_qt_paintable_color(build: Any) -> None:
    editor = build(doc=doc_of("hello world"))
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    thread_id = editor.runtime.add_comment((Run(text="note", style=CHAR),))
    assert thread_id is not None
    decos = editor.review_decorations
    assert len(decos.comments) == 1, "the anchored range is highlighted"
    assert len(decos.pins) == 1, "the thread gets a margin pin"
    for deco in (*decos.comments, *decos.pins):
        color = qcolor(deco.color)
        assert color.isValid(), f"not paintable: {deco.color!r}"
