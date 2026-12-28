# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Design tab's document-wide controls (ribbon_tab_design.py project extension)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest

from solidwriting.editor.commands import (
    apply_page_setup,
    default_style_paragraphs,
    page_setup_at,
)
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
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
#: The app's DEFAULT body spacing (``model/defaults.py``): 0 before / 12 after.
_PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=12,
    indent_first_line_px=0,
    indent_left_px=0,
)

COLOUR_GROUP = "design.page-background"
FORMATTING_GROUP = "design.document-formatting"
COLOUR_ITEM = f"{COLOUR_GROUP}.page-colour"
BORDERS_ITEM = f"{COLOUR_GROUP}.page-borders"
SPACING_ITEM = f"{FORMATTING_GROUP}.paragraph-spacing"

GROUPS = (COLOUR_GROUP, FORMATTING_GROUP)
ITEMS = (COLOUR_ITEM, BORDERS_ITEM, SPACING_ITEM)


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


def doc_with_a_heading() -> Document:
    """One body paragraph and one styled paragraph the gallery must not touch."""
    heading = replace(_PARA, named_style="Heading1", space_after_px=24)
    return Document(
        section=_SECTION,
        blocks=(
            Paragraph(id="p0", revision=0, runs=(Run(text="body", style=_CHAR),), style=_PARA),
            Paragraph(id="p1", revision=0, runs=(Run(text="head", style=_CHAR),), style=heading),
        ),
    )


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


def node(editor: Any, item_id: str) -> Any:
    found = editor._ribbon_ctl.items_by_id.get(item_id)
    assert found is not None, item_id
    return found


def control(editor: Any, item_id: str) -> Any:
    """The registered widget - a QComboBox for all three controls."""
    return node(editor, item_id).widget


def choose(editor: Any, item_id: str, data: Any) -> None:
    """Pick an entry the way a user does, so the change handler runs."""
    box = control(editor, item_id)
    index = box.findData(data)
    assert index >= 0, f"{item_id!r} has no entry for {data!r}"
    box.setCurrentIndex(index)


# --- structure ---------------------------------------------------------------


def test_the_design_tab_registers_watermark_and_selects(build: Any) -> None:
    editor = build()
    controller = editor._ribbon_ctl

    # the References tab lands between
    # Layout and Review (OOXML's position).
    assert tuple(controller.tabs()) == (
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
    )
    assert tuple(controller.groups("design")) == GROUPS
    assert tuple(controller.items(COLOUR_GROUP)) == (
        f"{COLOUR_GROUP}.watermark", COLOUR_ITEM, BORDERS_ITEM,
    )
    assert tuple(controller.items(FORMATTING_GROUP)) == (
        f"{FORMATTING_GROUP}.preset-none",
        f"{FORMATTING_GROUP}.preset-compact",
        f"{FORMATTING_GROUP}.preset-default",
        f"{FORMATTING_GROUP}.preset-open",
        SPACING_ITEM,
        f"{FORMATTING_GROUP}.apply-a-document-font-theme-to-selected-",
    )

    # All three are selects: registered so the sweep sees their ids, but never
    # as clickable commands (they are ``is_button=False``).
    for item_id in ITEMS:
        assert not node(editor, item_id).is_button, item_id
        assert node(editor, item_id).widget.isEnabled(), item_id


def test_the_three_controls_carry_the_titles_a_user_reads(build: Any) -> None:
    editor = build()
    assert node(editor, COLOUR_ITEM).title == "Page Colour"
    assert node(editor, BORDERS_ITEM).title == "Page Borders"
    assert node(editor, SPACING_ITEM).title == "Paragraph Spacing"


# --- page background ---------------------------------------------------------


def test_the_page_colour_select_writes_and_clears_the_section_fill(
    build: Any,
) -> None:
    editor = build()
    assert editor.runtime.doc.section.page_color_hex is None

    choose(editor, COLOUR_ITEM, "#deeaf6")
    assert editor.runtime.doc.section.page_color_hex == "#deeaf6"
    # ``apply`` re-syncs, so the control reports what it just wrote.
    assert control(editor, COLOUR_ITEM).currentData() == "#deeaf6"

    choose(editor, COLOUR_ITEM, "none")
    assert editor.runtime.doc.section.page_color_hex is None
    assert control(editor, COLOUR_ITEM).currentData() == "none"


def test_the_page_border_select_builds_a_uniform_four_edge_box(build: Any) -> None:
    editor = build()
    assert editor.runtime.doc.section.page_borders is None

    choose(editor, BORDERS_ITEM, "double")

    borders = editor.runtime.doc.section.page_borders
    assert borders is not None
    assert borders.offset_from == "page"
    for edge in (borders.top, borders.right, borders.bottom, borders.left):
        assert edge is not None
        assert edge.style == "double"
        assert edge.width_px == 1.5
        assert edge.color == "#000000"
    assert control(editor, BORDERS_ITEM).currentData() == "double"

    choose(editor, BORDERS_ITEM, "none")
    assert editor.runtime.doc.section.page_borders is None
    assert control(editor, BORDERS_ITEM).currentData() == "none"


# --- document formatting -----------------------------------------------------


def test_the_paragraph_spacing_gallery_rewrites_only_the_body(build: Any) -> None:
    editor = build(doc=doc_with_a_heading())
    body_before = default_style_paragraphs(editor.runtime.doc)
    assert len(body_before) == 1, "only the unstyled paragraph is body text"
    assert body_before[0].style.space_after_px == 12

    choose(editor, SPACING_ITEM, "compact")

    doc = editor.runtime.doc
    body = default_style_paragraphs(doc)
    assert [p.id for p in body] == ["p0"]
    assert body[0].style.space_before_px == 0
    assert body[0].style.space_after_px == 6
    assert control(editor, SPACING_ITEM).currentData() == "compact"

    heading = next(b for b in doc.blocks if b.id == "p1")
    assert heading.style.named_style == "Heading1"
    assert heading.style.space_after_px == 24, "styled paragraphs keep their spacing"


def test_the_gallery_applies_one_preset_to_every_body_paragraph(build: Any) -> None:
    editor = build(doc=doc_of("one", "two", "three"))

    choose(editor, SPACING_ITEM, "double")

    for block in default_style_paragraphs(editor.runtime.doc):
        assert block.style.space_before_px == 24
        assert block.style.space_after_px == 24
    assert control(editor, SPACING_ITEM).currentData() == "double"


# --- inert entries and read-back ---------------------------------------------


def test_the_custom_entries_are_inert(build: Any) -> None:
    editor = build()

    choose(editor, COLOUR_ITEM, "#e2efda")
    choose(editor, BORDERS_ITEM, "thick")
    section_before = editor.runtime.doc.section
    spacing_before = [p.style for p in default_style_paragraphs(editor.runtime.doc)]

    for item_id in (COLOUR_ITEM, BORDERS_ITEM, SPACING_ITEM):
        choose(editor, item_id, "custom")
        assert control(editor, item_id).currentData() == "custom", item_id

    assert editor.runtime.doc.section == section_before
    assert [p.style for p in default_style_paragraphs(editor.runtime.doc)] == spacing_before


def test_sync_reads_back_a_change_made_outside_the_ribbon(build: Any) -> None:
    """The dialog can re-theme the section; ``sync_design_controls`` catches up."""
    editor = build()
    choose(editor, COLOUR_ITEM, "#ffffff")
    assert control(editor, COLOUR_ITEM).currentData() == "#ffffff"

    geometry = replace(page_setup_at(editor.runtime.state()), page_color_hex="#fff2cc")
    editor.runtime.dispatch(apply_page_setup(geometry))
    editor._ribbon_ctl.sync_design_controls()

    assert editor.runtime.doc.section.page_color_hex == "#fff2cc"
    assert control(editor, COLOUR_ITEM).currentData() == "#fff2cc"
