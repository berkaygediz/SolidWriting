# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""An inline image not blocks the copy: the block payload carries it.

HTML has no representation for a run-level image, so ``fragment_to_html`` still
refuses one. Refusing the whole copy because of that was too strong: a Select-All
on any document holding a pasted picture failed outright. The copy now keeps the
image in the in-process block payload and drops only the external HTML flavor,
which is what these tests pin.
"""

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build  # noqa: F401
from e2e_helpers import clipboard_guard, doc_of, seed_clipboard_payload

from solidwriting.model.document import InlineImage, Run
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui import main_window
from solidwriting.ui.clipboard_adapter import read_clipboard_content


def test_async_copy_keeps_an_inline_image_in_the_block_payload(
    build: Any, monkeypatch: Any
) -> None:
    doc = doc_of("before")
    paragraph = doc.blocks[0]
    assert hasattr(paragraph, "runs")
    style = paragraph.runs[0].style
    image = InlineImage(src="image", width_px=12, height_px=8)
    picture = replace(style, inline_image=image)
    paragraph = replace(paragraph, runs=(Run("before", style), Run("\ufffc", picture)))
    with clipboard_guard() as clipboard:
        seed_clipboard_payload(clipboard, "unchanged")
        editor = build(doc=replace(doc, blocks=(paragraph,)))
        editor.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=paragraph.id, offset=0),
                focus=DocPosition(block_id=paragraph.id, offset=7),
            )
        )
        statuses: list[str] = []
        monkeypatch.setattr(main_window, "COPY_ASYNC_MIN_BLOCKS", 1)
        monkeypatch.setattr(editor, "flash_status", lambda text, **kwargs: statuses.append(text))
        assert editor.copy()
        editor._finish_async_copy(wait=True)
        assert statuses[-1] == "Copied"
        # The external flavors cannot express the image; the block payload can.
        assert clipboard.mimeData().html() == ""
        content = read_clipboard_content(clipboard)
        assert content is not None and content.blocks is not None
        copied = content.blocks.blocks[0]
        assert hasattr(copied, "runs")
        assert [run.style.inline_image for run in copied.runs] == [None, image]
        # Copying never mutates the document.
        assert editor.runtime.doc.blocks[0] == paragraph
