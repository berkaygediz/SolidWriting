# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the find bar's accessible names and its polite live region.

The bar gives the search and replace fields accessible names, labels the
match counter "Match count", and announces counter changes through
:func:`solidwriting.ui.main_window.announce_politely`. The ``Aa``/``W``
toggles expose their labels and checked state, and every icon button carries
its tooltip as the accessible name.

Harness: session ``qapp`` (conftest.py), no event loop.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QToolButton

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.main_window import ViewOptions, announce_politely, mount_editor

# --- suite-standard fixture (816x1056 page, Georgia 16px) --------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None) or doc_of(para("p0", "hello world"))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


# ---------------------------------------------------------------------------
# the field names ( / )
# ---------------------------------------------------------------------------


def test_find_and_replace_inputs_carry_the_expected_accessible_names(build: Any) -> None:
    editor = build()
    bar = editor.find_bar
    assert bar.find_input.accessibleName() == "Find"
    assert bar.replace_input is not None  # editable mount,
    assert bar.replace_input.accessibleName() == "Replace"  # mkInput("Replace", 120),


def test_a_viewer_keeps_the_find_name_and_has_no_replace_field(build: Any) -> None:
    editor = build(readonly=True)
    bar = editor.find_bar
    assert bar.find_input.accessibleName() == "Find"
    assert bar.replace_input is None
    assert {b.accessibleName() for b in bar.findChildren(QToolButton)} >= {
        "Previous (Shift+Enter)",
        "Next (Enter)",
        "Close (Esc)",
    }


def test_the_match_counter_is_named_match_count(build: Any) -> None:
    editor = build()
    assert editor.find_bar.counter.accessibleName() == "Match count"


def test_find_bar_buttons_keep_their_reference_titles_as_accessible_names(build: Any) -> None:
    editor = build()
    names = {b.accessibleName() for b in editor.find_bar.findChildren(QToolButton)}
    assert names >= {
        "Match case",
        "Match whole word only",
        "Previous (Shift+Enter)",
        "Next (Enter)",
        "Replace current",
        "Replace all",
        "Close (Esc)",
    }


def test_the_match_toggles_expose_their_pressed_state(build: Any) -> None:
    editor = build()
    toggle = editor.find_bar.match_case_btn
    assert toggle.isCheckable()  # Qt maps checkable/checked → the a11y state
    assert toggle.accessibleName() == "Match case"
    assert toggle.isChecked() is False and editor.find_bar.match_case is False
    toggle.click()
    assert toggle.isChecked() is True and editor.find_bar.match_case is True


# ---------------------------------------------------------------------------
# the live region
# ---------------------------------------------------------------------------


def test_counter_changes_are_announced_as_a_polite_live_region(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A live region speaks CHANGES: the same text set twice is silent, a new
    text is announced once, and an emptied counter announces nothing.
    """
    from solidwriting.ui import main_window

    editor = build()
    announced: list[str] = []
    monkeypatch.setattr(
        main_window, "announce_politely", lambda _obj, msg: announced.append(msg)
    )

    editor.open_find()  # counter stays "" (empty query) ⇒ nothing to say
    assert announced == []
    editor.find_bar.find_input.setText("hello")  # 1 match in "hello world"
    assert announced == ["1/1"]
    editor.find_bar.re_search()  # identical text ⇒ a live region stays quiet
    assert announced == ["1/1"]
    editor.find_bar.find_input.setText("zzz")  # no hits
    assert announced == ["1/1", "No matches"]


def test_announce_politely_drops_an_empty_message(qapp: Any) -> None:
    """The polite half of: an empty live region says nothing."""
    from PySide6.QtWidgets import QLabel

    label = QLabel("")
    assert announce_politely(label, "") is None

    event = announce_politely(label, "1/2")
    assert event is not None
    assert event.message() == "1/2"
    assert event.politeness() == QAccessible.AnnouncementPoliteness.Polite
