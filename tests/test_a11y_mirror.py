# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the a11y mirror half of the ``QAccessible`` mirror.

Harness: session ``qapp`` (conftest.py, ``QT_QPA_PLATFORM=offscreen``), no event
loop, no ``show()``."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, default_stylesheet
from solidwriting.model.text import paragraphs_of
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


def para(block_id: str, text: str, named_style: str | None = None) -> Paragraph:
    """A single-run paragraph, optionally carrying a named style."""
    style = (
        _PARA
        if named_style is None
        else ParaStyle(
            align=_PARA.align,
            line_height=_PARA.line_height,
            space_before_px=_PARA.space_before_px,
            space_after_px=_PARA.space_after_px,
            indent_first_line_px=_PARA.indent_first_line_px,
            indent_left_px=_PARA.indent_left_px,
            named_style=named_style,
        )
    )
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=style)


def doc_of(*paragraphs: Paragraph, stylesheet: Stylesheet | None = None) -> Document:
    return Document(section=_SECTION, blocks=paragraphs, stylesheet=stylesheet)


@pytest.fixture()
def build(qapp: QApplication) -> Iterator[Callable[..., Any]]:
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


# --- helpers -----------------------------------------------------------------


def style(style_id: str, name: str | None = None, based_on: str | None = None) -> NamedStyle:
    return NamedStyle(
        id=style_id,
        name=name or "",
        char={},
        para={},
        based_on=based_on,
    )


def doc_with(styles: tuple[NamedStyle, ...]) -> Document:
    sheet = Stylesheet(
        styles=styles,
        default_style_id=styles[0].id if styles else "Normal",
    )
    return Document(section=_SECTION, blocks=(), stylesheet=sheet)


def root_of(editor: Any) -> qa.CanvasDocument:
    """The mirror root Qt handed to this view."""
    interface = qa.QAccessible.queryAccessibleInterface(editor.view)
    assert isinstance(interface, qa.CanvasDocument)
    return interface


def blocks_of(editor: Any) -> tuple[qa.BlockNode, ...]:
    """Every first-page block node, in document order."""
    page = root_of(editor).child(0)
    assert isinstance(page, qa.PageNode)
    found: list[qa.BlockNode] = []
    for index in range(page.childCount()):
        node = page.child(index)
        assert isinstance(node, qa.BlockNode)
        found.append(node)
    return tuple(found)


# ---------------------------------------------------------------------------
# headingLevelOf
# ---------------------------------------------------------------------------


def test_reads_the_level_straight_off_a_built_in_heading_id() -> None:
    """
    "reads the level straight off a built-in Heading id"
    """
    assert qa.heading_level_of(doc_with((style("Heading2", "Heading 2"),)), "Heading2") == 2


def test_treats_title_as_level_0() -> None:
    """
    "treats Title as level 0"
    """
    assert qa.heading_level_of(doc_with((style("Title", "Title"),)), "Title") == 0


def test_inherits_the_level_through_the_basedon_chain() -> None:
    """
    "inherits the level through the basedOn chain"
    """
    # A custom style whose own id/name says nothing about headings still has to
    # read as level 2 because it is based on Heading 2.
    doc = doc_with(
        (
            style("SectionTitle", "Section title", "Heading2"),
            style("Heading2", "Heading 2"),
        )
    )
    assert qa.heading_level_of(doc, "SectionTitle") == 2


def test_follows_a_multi_step_chain_to_the_heading_at_its_root() -> None:
    """
    "follows a multi-step chain to the heading at its root"
    """
    doc = doc_with(
        (
            style("Sub", "Sub", "SectionTitle"),
            style("SectionTitle", "Section title", "Heading3"),
            style("Heading3", "Heading 3"),
        )
    )
    assert qa.heading_level_of(doc, "Sub") == 3


def test_terminates_on_a_basedon_cycle_instead_of_hanging() -> None:
    """
    "terminates on a basedOn cycle instead of hanging"
    """
    doc = doc_with((style("A", "A", "B"), style("B", "B", "A")))
    assert qa.heading_level_of(doc, "A") is None


def test_is_none_for_a_body_style_an_unknown_id_and_no_style_at_all() -> None:
    """
    Is None for a body style, an unknown id, and no style at all.
    """
    doc = doc_with((style("Normal", "Normal"),))
    assert qa.heading_level_of(doc, "Normal") is None
    assert qa.heading_level_of(doc, "NoSuchStyle") is None
    assert qa.heading_level_of(doc, None) is None


def test_does_not_mistake_a_style_merely_containing_heading_for_a_heading() -> None:
    """
    "does not mistake a style merely containing 'heading' for a heading"
    """
    # Every rule anchors "heading" to a word boundary, so "Subheading" is a body
    # style - it must not be announced as a heading just for containing the word.
    assert qa.heading_level_of(doc_with((style("Subheading", "Subheading"),)), "Subheading") is None


# ---------------------------------------------------------------------------
# role + aria-level through Qt (
# ---------------------------------------------------------------------------


def test_a_heading_paragraph_speaks_role_heading_with_its_level(
    build: Callable[..., Any],
) -> None:
    doc = doc_of(
        para("p0", "chapter two", "Heading2"),
        para("p1", "body text"),
        stylesheet=default_stylesheet(),
    )
    editor = build(doc=doc)
    heading, body = blocks_of(editor)

    # the level itself …
    assert heading.heading_level == 2
    assert heading.role() == QAccessible.Role.Heading
    # … rides Qt's attributes interface (PySide6 binds no ``level()``) …
    attributes = heading.attributesInterface()
    assert attributes is not None
    assert attributes.attributeKeys() == [QAccessible.Attribute.Level]
    assert attributes.attributeValue(QAccessible.Attribute.Level) == 2
    # … while the BASE kind stays a paragraph (text/state/selection unchanged).
    assert heading.role_value == QAccessible.Role.Paragraph
    assert heading.textInterface() is not None
    assert heading.text(QAccessible.Text.Name) == "chapter two"

    # a body paragraph: no level, no attributes interface, plain paragraph role
    assert body.heading_level is None
    assert body.role() == QAccessible.Role.Paragraph
    assert body.attributesInterface() is None


def test_title_reads_as_level_one_on_the_attributes_interface(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=doc_of(para("p0", "the title", "Title"), stylesheet=default_stylesheet()))
    title = blocks_of(editor)[0]
    assert title.heading_level == 0  # the resolver keeps the 0
    assert title.role() == QAccessible.Role.Heading
    attributes = title.attributesInterface()
    assert attributes is not None
    # the enum AND its raw int value answer - PySide6 enums never == their int
    assert attributes.attributeValue(QAccessible.Attribute.Level) == 1
    assert attributes.attributeValue(QAccessible.Attribute.Level.value) == 1


# ---------------------------------------------------------------------------
# aria-selected → state.selected (
# ---------------------------------------------------------------------------


def test_state_selected_mirrors_aria_selected_on_the_covered_nodes(
    build: Callable[..., Any],
) -> None:
    editor = build(
        doc=doc_of(
            para("p0", "one"),
            para("p1", "two"),
            para("p2", "three"),
            para("p3", "four"),
        )
    )
    root = root_of(editor)
    assert root.ordered_ids() == ("p0", "p1", "p2", "p3")

    def flags() -> list[bool]:
        return [bool(block.state().selected) for block in blocks_of(editor)]

    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p1", offset=0),
            focus=DocPosition(block_id="p3", offset=1),
        )
    )
    assert flags() == [False, True, True, True]

    # …the same range walked BACKWARD reads the same (lo/hi are order-free)
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p3", offset=0),
            focus=DocPosition(block_id="p1", offset=1),
        )
    )
    assert flags() == [False, True, True, True]

    # a collapsed selection covers nothing
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p2", offset=2),
            focus=DocPosition(block_id="p2", offset=2),
        )
    )
    assert flags() == [False, False, False, False]


def test_ordered_ids_follow_the_document_and_recurse_into_table_cells(
    build: Callable[..., Any],
) -> None:
    table = TableBlock(
        id="t0",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="t0-r0c0", blocks=(para("t0-a", "cell a"),)),
                    TableCell(id="t0-r0c1", blocks=(para("t0-b", "cell b"),)),
                )
            ),
        ),
    )
    editor = build(doc=doc_of(para("p0", "before"), table, para("p1", "after")))
    assert root_of(editor).ordered_ids() == ("p0", "t0-a", "t0-b", "p1")


def test_the_named_style_map_reads_raw_named_styles_for_the_resolver(
    build: Callable[..., Any],
) -> None:
    """``named_style_of`` keeps ``None`` (no style) apart from ``""`` (empty)."""
    editor = build(
        doc=doc_of(
            para("p0", "head", "Heading2"),
            para("p1", "body"),
            stylesheet=default_stylesheet(),
        )
    )
    root = root_of(editor)
    assert root.named_style_of("p0") == "Heading2"
    assert root.named_style_of("p1") is None
    assert root.named_style_of("nope") is None

    assert set(root.named_style_of(p.id) for p in paragraphs_of(editor.runtime.doc)) >= {
        "Heading2",
        None,
    }


# ---------------------------------------------------------------------------
# The proxy's accessible name and its mirror
# ---------------------------------------------------------------------------


def test_the_document_editor_label_reaches_the_mirror_root_name(
    build: Callable[..., Any],
) -> None:
    editor = build()
    assert editor.view.accessibleName() == "Document editor"
    assert root_of(editor).text(QAccessible.Text.Name) == "Document editor"
