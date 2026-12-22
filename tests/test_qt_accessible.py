# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the ``QAccessible`` mirror of the editor canvas.

Covered (the five required checks plus the module's own design claims):
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication, QLabel
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import split_paragraph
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
from solidwriting.ui import qt_accessible as qa
from solidwriting.ui.main_window import ViewOptions, mount_editor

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

#: The astral character this suite is about: one code point, TWO UTF-16 units.
ASTRAL = "\U0001D11E"


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


def three_paragraphs() -> Document:
    return doc_of(
        para("p0", "hello world"),
        para("p1", "second paragraph"),
        para("p2", "third paragraph"),
    )


@pytest.fixture()
def build(qapp: QApplication) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None) or three_paragraphs()
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


# --- helpers -----------------------------------------------------------------


def root_of(editor: Any) -> qa.CanvasDocument:
    """The mirror root Qt handed to this view (a NON-NULL interface, plan )."""
    interface = qa.QAccessible.queryAccessibleInterface(editor.view)
    assert interface is not None, "the opted-in view must answer with an interface"
    assert isinstance(interface, qa.CanvasDocument), "the mirror root, not a default"
    return interface


def caret(editor: Any, block_id: str, offset: int) -> None:
    """Caret."""
    position = DocPosition(block_id=block_id, offset=offset)
    editor.set_selection(DocSelection(anchor=position, focus=position))


def first_block(editor: Any) -> qa.BlockNode:
    page = root_of(editor).child(0)
    assert isinstance(page, qa.PageNode)
    block = page.child(0)
    assert isinstance(block, qa.BlockNode)
    return block


# ---------------------------------------------------------------------------
# 1) the interface query (plan: the canvas has an interface at all)
# ---------------------------------------------------------------------------


def test_interface_query_is_non_null_for_the_opted_in_view(build: Callable[..., Any]) -> None:
    """Plan - ``queryAccessibleInterface(view)`` returns the mirror root."""
    editor = build()
    root = root_of(editor)
    assert root.role() == QAccessible.Role.Document
    assert root.object() is editor.view
    assert root.childCount() == len(editor.tree.pages) >= 1
    assert root.text(QAccessible.Text.Name) == (editor.view.accessibleName() or "Document")


def test_factory_answers_only_for_opted_in_widgets(build: Callable[..., Any]) -> None:
    """The opt-in is real: everything else keeps Qt's own default (module head)."""
    editor = build()
    plain = QLabel("plain, unmarked")
    assert qa._factory("QAccessibleInterface", plain) is None
    assert qa._factory("QAccessibleInterface", editor.view) is not None
    # and a query on an unmarked widget never comes back as OUR document root
    other = qa.QAccessible.queryAccessibleInterface(plain)
    assert not isinstance(other, qa.CanvasDocument)


def test_enable_accessibility_is_idempotent_and_qt_caches_one_interface(
    build: Callable[..., Any],
) -> None:
    """A second opt-in only refreshes the source; Qt keeps ONE interface per view."""
    editor = build()
    first = root_of(editor)
    source = editor.view._accessible_source
    assert isinstance(source, qa.AccessibleDocumentSource)
    qa.enable_accessibility(editor.view, source)  # no exception, no re-install
    second = qa.QAccessible.queryAccessibleInterface(editor.view)
    assert second is first  # Qt's per-QObject cache
    assert isinstance(second, qa.CanvasDocument)


# ---------------------------------------------------------------------------
# 2) focusChild(): state + geometry of the focused text interface
# ---------------------------------------------------------------------------


def test_focus_child_reports_the_caret_paragraph_state_and_geometry(
    build: Callable[..., Any],
) -> None:
    """The caret's paragraph is the focused text interface."""
    editor = build()
    caret(editor, "p0", 5)
    root = root_of(editor)
    child = root.focusChild()
    assert isinstance(child, qa.BlockNode)
    assert child.block_id == "p0"
    assert child.role() == QAccessible.Role.Paragraph

    state = child.state()
    assert state.focusable and state.focused  # document focus lives with the caret
    assert state.selectable and state.selectableText
    assert state.editable and not state.readOnly

    rect = child.rect()
    assert rect.width() > 0 and rect.height() > 0
    # Page origin (scene) + the block's page-local offset, mapped to global
    left, top, _width, _height = editor.view.layer.page_geometry(0)
    block = editor.tree.pages[0].blocks[0]
    viewport = editor.view.viewport()
    point = viewport.mapToGlobal(
        editor.view.mapFromScene(QPointF(left + block.x, top + block.y))
    )
    assert abs(rect.x() - point.x()) <= 1
    assert abs(rect.y() - point.y()) <= 1


def test_focus_child_state_marks_a_read_only_shell_read_only(
    build: Callable[..., Any],
) -> None:
    """``editable()``/``readOnly`` mirror the shell's ``readonly`` flag, not a guess."""
    viewer = build(readonly=True)
    caret(viewer, "p0", 5)
    child = root_of(viewer).focusChild()
    assert isinstance(child, qa.BlockNode)
    state = child.state()
    assert state.readOnly
    assert not state.editable


def test_root_state_mirrors_real_qt_focus_and_the_visibility_flag(
    build: Callable[..., Any],
) -> None:
    """Only the ROOT reports real Qt focus; visibility is never faked."""
    editor = build()
    state = root_of(editor).state()
    assert state.focusable
    assert bool(state.focused) == bool(editor.view.hasFocus())
    assert bool(state.invisible) == (not editor.view.isVisible())
    assert bool(state.editable) and not state.readOnly

    viewer = build(readonly=True)
    viewer_state = root_of(viewer).state()
    assert not viewer_state.editable and viewer_state.readOnly


# ---------------------------------------------------------------------------
# 3) paragraph text extraction
# ---------------------------------------------------------------------------


def test_paragraph_text_is_taken_from_the_model(build: Callable[..., Any]) -> None:
    """``text(Name)``/``text(Value)`` and the text interface all read the Document."""
    editor = build()
    root = root_of(editor)
    page = root.child(0)
    assert isinstance(page, qa.PageNode)
    assert page.role() == QAccessible.Role.Pane  # Qt has no Page role
    assert page.text(QAccessible.Text.Name) == "Page 1"

    block = first_block(editor)
    assert block.role() == QAccessible.Role.Paragraph
    assert block.text(QAccessible.Text.Name) == "hello world"
    assert block.text(QAccessible.Text.Value) == "hello world"
    assert block.block_text() == "hello world"

    text_interface = block.textInterface()
    assert text_interface is not None
    assert text_interface.text(0, -1) == "hello world"  # Qt's -1 convention
    assert text_interface.text(2, 5) == "llo"
    assert text_interface.characterCount() == u16_len("hello world") == 11


def test_text_indices_are_utf16_code_units_of_the_model_string(
    build: Callable[..., Any],
) -> None:
    """One astral code point counts as TWO units (no conversion here)."""
    full = f"a{ASTRAL}b"
    assert len(full) == 3 and u16_len(full) == 4  # the difference under test
    editor = build(doc=doc_of(para("p0", full)))
    block = first_block(editor)
    text_interface = block.textInterface()
    assert text_interface is not None
    assert text_interface.characterCount() == u16_len(full) == 4  # NOT python len
    assert text_interface.text(0, -1) == full
    assert text_interface.text(0, 1) == "a"
    assert text_interface.text(1, 3) == ASTRAL  # the pair stays whole
    assert text_interface.text(3, 4) == "b"


# ---------------------------------------------------------------------------
# 4) caret position reporting (cursorPosition / characterRect / set…)
# ---------------------------------------------------------------------------


def test_caret_position_is_reported_and_writable(build: Callable[..., Any]) -> None:
    """The caret round-trips between the mirror and the shell."""
    editor = build()
    block = first_block(editor)
    text_interface = block.textInterface()
    assert text_interface is not None
    assert text_interface.cursorPosition() == 0  # no selection yet

    caret(editor, "p0", 5)
    assert text_interface.cursorPosition() == 5

    bar = text_interface.characterRect(5)
    assert not bar.isEmpty() and bar.width() >= 1 and bar.height() >= 1
    block_rect = block.rect()
    assert block_rect.left() - 1 <= bar.left() <= block_rect.right() + 1
    assert block_rect.top() - 1 <= bar.top() <= block_rect.bottom() + 1
    assert text_interface.characterRect(9999).isEmpty()  # out of range ⇒ empty

    # another block does not claim the caret
    second = root_of(editor).child(0)
    assert isinstance(second, qa.PageNode)
    other = second.child(1)
    assert isinstance(other, qa.BlockNode)
    other_text = other.textInterface()
    assert other_text is not None
    assert other_text.cursorPosition() == 0

    # the write half: setCursorPosition moves the REAL caret (clamped to the block)
    text_interface.setCursorPosition(2)
    assert editor.runtime.selection is not None
    assert editor.runtime.selection.focus == DocPosition(block_id="p0", offset=2)
    assert text_interface.cursorPosition() == 2
    text_interface.setCursorPosition(9999)
    assert editor.runtime.selection is not None
    assert editor.runtime.selection.focus == DocPosition(
        block_id="p0", offset=u16_len("hello world")
    )


def test_offset_at_point_maps_a_global_point_back_to_an_offset(
    build: Callable[..., Any],
) -> None:
    """``offsetAtPoint`` speaks GLOBAL px (the inverse of ``characterRect``)."""
    editor = build()
    block = first_block(editor)
    text_interface = block.textInterface()
    assert text_interface is not None
    caret(editor, "p0", 4)
    bar = text_interface.characterRect(4)
    assert not bar.isEmpty()
    inside = QPoint(bar.x(), bar.y() + max(1, bar.height() // 2))
    offset = text_interface.offsetAtPoint(inside)
    assert 0 <= offset <= u16_len("hello world")
    # a point far off the page is not this block's text
    outside = QPoint(bar.x() + 100_000, bar.y() + 100_000)
    assert text_interface.offsetAtPoint(outside) == -1


# ---------------------------------------------------------------------------
# 5) a tree change must not crash the mirror (set_tree + lazy rebuild)
# ---------------------------------------------------------------------------


def test_tree_swap_keeps_the_mirror_usable_and_rebuilds_lazily(
    build: Callable[..., Any],
) -> None:
    """The real relayout path: Enter → new block → ``layer.set_tree`` → rebuild."""
    editor = build(doc=doc_of(para("p0", "alpha"), para("p1", "beta")))
    root = root_of(editor)
    old_page = root.child(0)
    assert isinstance(old_page, qa.PageNode)
    old_count = old_page.childCount()
    assert old_count == 2

    previous_tree = editor.tree
    caret(editor, "p1", u16_len("beta"))
    editor.runtime.dispatch(split_paragraph())  # after_mutation → seams.relayout
    assert editor.tree is not previous_tree

    # re-setting the SAME tree is a no-op the mirror must survive as well
    editor.view.layer.set_tree(editor.tree)
    assert root.childCount() >= 1

    page = root.child(0)
    assert isinstance(page, qa.PageNode)
    assert page is not old_page  # id(tree) changed ⇒ every node rebuilt
    assert page.childCount() == old_count + 1  # the split's new paragraph
    # the stale node keeps answering (nobody tears it down)
    assert old_page.childCount() == old_count
    stale_first = old_page.child(0)
    assert isinstance(stale_first, qa.BlockNode)
    assert stale_first.text(QAccessible.Text.Name) == "alpha"


def test_page_nodes_are_cached_until_the_tree_changes(
    build: Callable[..., Any],
) -> None:
    """Page nodes follow the CURRENT tree and are reused while it stands still."""
    editor = build()
    root = root_of(editor)
    first = root.child(0)
    assert isinstance(first, qa.PageNode)
    assert first.text(QAccessible.Text.Name) == "Page 1"
    # repeated queries on an unchanged tree reuse the same node objects
    assert root.child(0) is first
    assert root.child(1) is None or isinstance(root.child(1), qa.PageNode)


# ---------------------------------------------------------------------------
# 6) geometry: scene-to-global round trip and one QObject
# ---------------------------------------------------------------------------


def test_geometry_round_trips_between_scene_and_global_coordinates(
    build: Callable[..., Any],
) -> None:
    """``rect()`` global ⇄ scene inverts through the viewport, to the pixel."""
    editor = build()
    root = root_of(editor)
    viewport = editor.view.viewport()

    page = root.child(0)
    assert isinstance(page, qa.PageNode)
    rect = page.rect()
    left, top, width, height = editor.view.layer.page_geometry(0)
    back = editor.view.mapToScene(viewport.mapFromGlobal(QPoint(rect.x(), rect.y())))
    assert abs(back.x() - left) <= 1.5
    assert abs(back.y() - top) <= 1.5
    assert abs(rect.width() - width) <= 1
    assert abs(rect.height() - height) <= 1

    # the document root is the viewport's own global box
    document_rect = root.rect()
    assert document_rect.topLeft() == viewport.mapToGlobal(QPoint(0, 0))
    assert document_rect.size() == viewport.size()


def test_parent_chain_of_a_text_node_walks_to_the_opted_in_view(
    build: Callable[..., Any],
) -> None:
    """Every node reports the VIEW as its backing QObject; no cycles."""
    editor = build()
    caret(editor, "p0", 1)
    node: Any = root_of(editor).focusChild()
    seen: list[Any] = []
    while isinstance(node, qa.MirrorNode):
        assert node not in seen, "the parent chain looped"
        seen.append(node)
        assert node.object() is editor.view
        node = node.parent()
    assert len(seen) == 3  # block → page → document
    assert isinstance(seen[-1], qa.CanvasDocument)
