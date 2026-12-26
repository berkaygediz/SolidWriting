# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Home tab's Line and Page Breaks row - ``Home | Paragraph``.

The four paragraph switches (``para.keep_with_next``,
``para.keep_lines_together``, ``para.page_break_before``, ``para.widow_control``)
form a param schema with the group ``Home › Paragraph › Line and Page Breaks``.
solidwriting's model, DOCX reader and DOCX writer already carried all four;
the Home tab row is the front door.

Harness: session ``qapp`` (tests/conftest.py), offscreen, no event loop."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - the fixture (re-exported)
from e2e_helpers import place_caret
from PySide6.QtWidgets import QApplication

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

#: The four buttons, in the order the row registers them.
ROW: tuple[tuple[str, str, str], ...] = (
    ("home.paragraph.keep-with-next-paragraph", "Keep with next paragraph", "keep_with_next"),
    ("home.paragraph.keep-lines-together", "Keep lines together", "keep_lines_together"),
    ("home.paragraph.page-break-before", "Page break before", "page_break_before"),
    ("home.paragraph.widow-orphan-control", "Widow/orphan control", "widow_control"),
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def p(text: str, block_id: str = "p0") -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def doc_of(*texts: str) -> Document:
    return Document(
        section=SECTION,
        blocks=tuple(p(t, f"p{i}") for i, t in enumerate(texts)),
    )


def classes(node: Any) -> set[str]:
    return {"active"} if node.widget.property("active") is True else set()


def test_the_row_is_registered_with_all_four_buttons_in_the_expected_order(
    build: Any,
) -> None:
    """The ids, titles and order the app registers on the Home tab."""
    editor = build(doc=doc_of("hello"))
    try:
        items = list(editor._ribbon_ctl.items("home.paragraph"))
        assert set(i for i, _, _ in ROW) <= set(items), items
        for item_id, title, _flag in ROW:
            node = editor._ribbon_ctl.items_by_id[item_id]
            assert node.title == title, (item_id, node.title)
        # the four follow the pre-existing paragraph controls in registration order
        positions = [items.index(item_id) for item_id, _, _ in ROW]
        assert positions == sorted(positions), items
    finally:
        editor.destroy()
        editor.window.hide()


def test_clicking_a_toggle_marks_the_paragraph_and_lights_the_button(
    build: Any,
) -> None:
    """One click writes the property and the pressed state follows it."""
    editor = build(doc=doc_of("hello world"))
    try:
        node = editor._ribbon_ctl.items_by_id["home.paragraph.keep-with-next-paragraph"]
        assert editor.runtime.doc.blocks[0].style.keep_with_next is None
        assert "active" not in classes(node), "the button starts pressed on an unset flag"

        place_caret(editor, "p0", 0)
        QApplication.processEvents()
        node.run()
        QApplication.processEvents()

        block = editor.runtime.doc.blocks[0]
        assert block.style.keep_with_next is True, block.style
        assert editor.current_format().keep_with_next is True
        assert "active" in classes(node), classes(node)
    finally:
        editor.destroy()
        editor.window.hide()


def test_a_second_click_takes_the_flag_off_again(build: Any) -> None:
    """The toggle reads its own last value - on becomes off, and the light goes."""
    editor = build(doc=doc_of("hello world"))
    try:
        node = editor._ribbon_ctl.items_by_id["home.paragraph.page-break-before"]
        place_caret(editor, "p0", 0)
        QApplication.processEvents()

        node.run()
        QApplication.processEvents()
        assert editor.runtime.doc.blocks[0].style.page_break_before is True
        assert "active" in classes(node), classes(node)

        node.run()
        QApplication.processEvents()
        assert editor.runtime.doc.blocks[0].style.page_break_before is False
        assert "active" not in classes(node), classes(node)
    finally:
        editor.destroy()
        editor.window.hide()


def test_widow_control_starts_lit_because_the_absent_flag_is_word_s_on(
    build: Any,
) -> None:
    """``w:widowControl`` absent means ON in OOXML, so the button starts pressed."""
    editor = build(doc=doc_of("hello world"))
    try:
        node = editor._ribbon_ctl.items_by_id["home.paragraph.widow-orphan-control"]
        place_caret(editor, "p0", 0)
        QApplication.processEvents()

        assert editor.current_format().widow_control is True
        assert "active" in classes(node), classes(node)

        node.run()
        QApplication.processEvents()
        assert editor.runtime.doc.blocks[0].style.widow_control is False
        assert editor.current_format().widow_control is False
        assert "active" not in classes(node), classes(node)
    finally:
        editor.destroy()
        editor.window.hide()


def test_a_selection_spans_both_covered_paragraphs_in_one_click(build: Any) -> None:
    """The toggle is not per-caret: a range marks every paragraph in it."""
    editor = build(doc=doc_of("first", "second"))
    try:
        node = editor._ribbon_ctl.items_by_id["home.paragraph.keep-lines-together"]
        editor.set_selection(
            DocSelection(
                anchor=DocPosition(block_id="p0", offset=0),
                focus=DocPosition(block_id="p1", offset=1),
            )
        )
        QApplication.processEvents()
        node.run()
        QApplication.processEvents()

        blocks = editor.runtime.doc.blocks
        assert blocks[0].style.keep_lines_together is True, blocks[0].style
        assert blocks[1].style.keep_lines_together is True, blocks[1].style

        editor.runtime.undo()
        QApplication.processEvents()
        assert editor.runtime.doc.blocks[0].style.keep_lines_together is None
        assert editor.runtime.doc.blocks[1].style.keep_lines_together is None
    finally:
        editor.destroy()
        editor.window.hide()
