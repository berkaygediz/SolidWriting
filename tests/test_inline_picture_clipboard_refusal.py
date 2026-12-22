# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cutting an inline image keeps it recoverable instead of refusing outright.

An inline image has no HTML representation, so the external flavors lose it.
The in-process block payload does not: cutting a picture and pasting it back in
the same window restores the exact run. Cut therefore proceeds, and it still
refuses when the payload itself cannot be built - the property that matters is
that a failed write never deletes anything.
"""

from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401
from e2e_helpers import (
    clipboard_guard,
    doc_of,
    paragraph_texts,
    press_caret,
    seed_clipboard_payload,
)

from solidwriting.input.clipboard import (
    DocFragment,
    FragmentBlock,
    UnsupportedClipboardContent,
    fragment_to_html,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import InlineImage, Run
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.clipboard_adapter import read_clipboard_content


def test_inline_picture_clipboard_refuses_lossy_html() -> None:
    image = InlineImage(src="image", width_px=12, height_px=8)
    run = Run("\ufffc", replace(DEFAULT_CHAR_STYLE, inline_image=image))
    fragment = DocFragment((FragmentBlock((run,), DEFAULT_PARA_STYLE),), inline=True)
    with pytest.raises(UnsupportedClipboardContent):
        fragment_to_html(fragment)


def test_inline_picture_cut_refuses_when_the_payload_cannot_be_built(
    build: Any, monkeypatch: Any
) -> None:
    editor = build()
    press_caret(editor)
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )

    def unsupported() -> None:
        raise UnsupportedClipboardContent("inline image")

    monkeypatch.setattr(editor, "clipboard_payload", unsupported)
    assert editor.cut() is False
    assert paragraph_texts(editor) == ["hello world"]


def test_cutting_an_inline_image_restores_it_on_paste(build: Any) -> None:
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
        press_caret(editor)
        editor.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p0", offset=0),
                focus=DocPosition(block_id="p0", offset=7),
            )
        )
        assert editor.cut() is True
        # The write succeeded, so the cut deleted the selection.
        assert paragraph_texts(editor) == [""]
        content = read_clipboard_content(clipboard)
        assert content is not None and content.blocks is not None
        assert editor.paste() is True
        assert editor.runtime.doc.blocks[0] == paragraph
