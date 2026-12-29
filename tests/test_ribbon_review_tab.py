# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Review tab - the project extension's regression net."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.surface_manager import has_open_surface

# --- suite-standard fixtures (816x1056 page, Georgia 16px) ------------------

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

EDIT_ITEM = "review.tracking.editing-mode-switch-how-the-document-is-"
SUGGEST_ITEM = "review.tracking.suggesting-mode-switch-how-the-document-"
VIEW_ITEM = "review.tracking.viewing-mode-switch-how-the-document-is-"
NEW_COMMENT_ITEM = "review.comments.new-comment-start-a-discussion-on-the-se"
PANE_ITEM = "review.comments.comments-and-suggestions-show-or-hide-th"
ACCEPT_ITEM = "review.changes.accept-all-accept-every-tracked-change-i"
REJECT_ITEM = "review.changes.reject-all-reject-every-tracked-change-i"


def doc_of(*texts: str) -> Document:
    return Document(
        section=_SECTION,
        blocks=tuple(
            Paragraph(
                id=f"p{i}",
                revision=0,
                runs=(Run(text=text, style=_CHAR),),
                style=_PARA,
            )
            for i, text in enumerate(texts)
        ),
    )


def is_active(widget: Any) -> bool:
    """The ``active`` boolean data property of a review control."""
    return widget.property("active") is True


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount a real shell, build the ribbon, and tear everything down."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None)
        if document is None:
            document = doc_of("hello world")
        editor = mount_editor(document, **kwargs)
        editor.build_ribbon()
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def _node(editor: Any, item_id: str) -> Any:
    node = editor._ribbon_ctl.items_by_id.get(item_id)
    assert node is not None, item_id
    return node


# ---------------------------------------------------------------------------
# structure
# ---------------------------------------------------------------------------


def test_the_review_tab_registers_eight_live_controls(build: Any) -> None:
    """Every registered Review control is enabled and callable."""
    editor = build()
    controller = editor._ribbon_ctl

    # the Design tab (ribbon_tab_design.py)
    # is built after the contextual picture/shape tabs, so it lands here, and
    # the References tab (ribbon_tab_references.py) sits between Layout and
    # Review, as in OOXML.
    assert list(controller.tabs()) == [
        "file",
        "home",
        "insert",
        "draw",
        "design",
        "layout",
        "references",
        "review",
        "view",
        "help",
        "table-design",
        "table",
        "equation",
        "picture",
        "shape",
        "chart-design",
        "diagram-design",
    ]
    assert list(controller.groups("review")) == [
        "review.tracking",
        "review.comments",
        "review.changes",
        "review.proofing",
        "review.compare",
    ]
    items = [i for g in controller.groups("review") for i in controller.items(g)]
    assert len(items) == 12
    for item_id in items:
        node = controller.items_by_id[item_id]
        assert callable(node.run), item_id
        assert node.widget is not None and node.widget.isEnabled(), item_id
        assert node.title, item_id


# ---------------------------------------------------------------------------
# Tracking - the mode buttons and the header combo stay in step
# ---------------------------------------------------------------------------


def test_the_tracking_buttons_switch_the_mode_through_the_header_combo(
    build: Any,
) -> None:
    """Clicking a mode button moves the header combo, which is what actually
    applies the mode (``EditorApp._on_mode_selected``)."""
    editor = build()

    _node(editor, SUGGEST_ITEM).run()
    assert editor.runtime.mode == "suggest"
    assert editor.mode_select.currentData() == "suggest"

    _node(editor, VIEW_ITEM).run()
    assert editor.runtime.mode == "view"
    assert editor.mode_select.currentData() == "view"

    _node(editor, EDIT_ITEM).run()
    assert editor.runtime.mode == "edit"
    assert editor.mode_select.currentData() == "edit"


def test_the_tracking_buttons_follow_a_mode_change_made_in_the_header(
    build: Any,
) -> None:
    """``EditorApp.sync_mode`` re-syncs the buttons, so a switch made outside
    the ribbon still lights the right one."""
    editor = build()
    edit_btn = _node(editor, EDIT_ITEM).widget
    suggest_btn = _node(editor, SUGGEST_ITEM).widget

    assert edit_btn is not None and suggest_btn is not None
    assert is_active(edit_btn)
    assert not is_active(suggest_btn)

    editor.mode_select.setCurrentIndex(editor.mode_select.findData("suggest"))
    assert is_active(suggest_btn)
    assert not is_active(edit_btn)


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


def test_new_comment_anchors_a_thread_and_opens_the_review_pane(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command the Review pane's empty state told the user to look for."""
    editor = build()
    captured: dict[str, Any] = {}

    def capture(options: Any) -> None:
        captured["options"] = options
        return None

    monkeypatch.setattr(
        "solidwriting.ui.ribbon_commands.show_input_dialog", capture
    )
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )

    _node(editor, NEW_COMMENT_ITEM).run()
    options = captured["options"]
    assert options.title == "New Comment"
    assert options.validate is not None
    assert options.validate("   ") is not None  # an empty body is refused

    options.on_submit("   a note   ")

    threads = editor.runtime.review.threads
    values = list(threads.values()) if isinstance(threads, dict) else list(threads)
    assert len(values) == 1
    comment = values[0].comments[0]
    assert "".join(run.text for run in comment.body) == "a note"
    assert not editor.review.isHidden()


def test_the_review_pane_button_flips_the_pane(build: Any) -> None:
    editor = build()
    assert editor.review.isHidden()

    _node(editor, PANE_ITEM).run()
    assert not editor.review.isHidden()

    _node(editor, PANE_ITEM).run()
    assert editor.review.isHidden()


# ---------------------------------------------------------------------------
# Changes
# ---------------------------------------------------------------------------


def test_accept_all_applies_every_tracked_change(build: Any) -> None:
    """A suggestion recorded in Suggesting mode is applied by Accept All."""
    editor = build()
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=11),
            focus=DocPosition(block_id="p0", offset=11),
        )
    )
    editor.runtime.set_mode("suggest")

    from solidwriting.editor.commands import insert_text

    editor.runtime.dispatch(insert_text("Z"))
    suggestions = editor.runtime.review.suggestions
    assert list(suggestions), "the edit was not recorded as a suggestion"

    _node(editor, ACCEPT_ITEM).run()

    assert not list(editor.runtime.review.suggestions)
    assert editor.runtime.mode == "suggest"  # Accept All does not change mode
    text = "".join(
        run.text
        for block in editor.runtime.doc.blocks
        for run in getattr(block, "runs", ())
    )
    assert "Z" in text


def test_reject_all_drops_every_tracked_change(build: Any) -> None:
    """The mirror image: Reject All leaves the text exactly as it was."""
    editor = build()
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=11),
            focus=DocPosition(block_id="p0", offset=11),
        )
    )
    editor.runtime.set_mode("suggest")

    from solidwriting.editor.commands import insert_text

    editor.runtime.dispatch(insert_text("Z"))
    assert list(editor.runtime.review.suggestions)

    _node(editor, REJECT_ITEM).run()

    assert not list(editor.runtime.review.suggestions)
    text = "".join(
        run.text
        for block in editor.runtime.doc.blocks
        for run in getattr(block, "runs", ())
    )
    assert "Z" not in text
