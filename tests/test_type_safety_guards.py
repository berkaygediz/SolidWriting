# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Safe fallbacks for missing diagnostic and cached-section state."""

from types import SimpleNamespace

from test_editor_section_cache import _cached, _doc, _para

from solidwriting.diagnostics import Diagnostics
from solidwriting.ui.main_window import EditorApp


def test_main_stack_without_ident() -> None:
    diagnostics = Diagnostics(enabled=False)
    diagnostics._main_ident = None
    assert diagnostics._main_stack() == ""


def test_shifted_sections_rejects_invalid_cached_break() -> None:
    doc = _doc(_para("first", "nextPage"), _para("second"))
    _, _, sections = _cached(doc)
    holder = SimpleNamespace(
        _SECTION_HINT_TAIL_MAX=EditorApp._SECTION_HINT_TAIL_MAX,
        _identity_prefix=EditorApp._identity_prefix,
    )
    assert EditorApp._shifted_sections(holder, (), doc.blocks, sections) is None
