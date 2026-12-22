# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A failed clipboard write must not delete the selected text."""

from typing import Any

from e2e_helpers import build as build  # noqa: F401
from e2e_helpers import paragraph_texts, press_caret

from solidwriting.model.position import DocPosition, DocSelection


def test_cut_api_preserves_selection_when_clipboard_write_fails(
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
    monkeypatch.setattr(editor, "_write_clipboard", lambda: False)
    assert editor.cut() is False
    assert paragraph_texts(editor) == ["hello world"]
