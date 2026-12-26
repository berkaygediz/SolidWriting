# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Layout tab's geometry controls (ribbon_tab_misc.py project extension)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from solidwriting.editor.commands import apply_page_setup, page_setup_at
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

GROUP = "layout.page-setup"
DIALOG_ITEM = f"{GROUP}.page-layout"
MARGINS_ITEM = f"{GROUP}.margins"
ORIENTATION_ITEM = f"{GROUP}.orientation"
SIZE_ITEM = f"{GROUP}.size"
COLUMNS_ITEM = f"{GROUP}.columns"
LINE_ITEM = f"{GROUP}.line-numbers"
BREAK_ITEM = f"{GROUP}.column-break"

COLUMNS_DIALOG_ITEM = f"{GROUP}.configure-multi-column-section-layout-an"
HYPHENATION_DIALOG_ITEM = f"{GROUP}.configure-automatic-hyphenation-zone-upp"

#: The group's build order - also what ``PORT_GROUP_ITEMS`` has to spell out.
ORDER = (
    DIALOG_ITEM,
    COLUMNS_DIALOG_ITEM,
    HYPHENATION_DIALOG_ITEM,
    MARGINS_ITEM,
    ORIENTATION_ITEM,
    SIZE_ITEM,
    COLUMNS_ITEM,
    LINE_ITEM,
    BREAK_ITEM,
)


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
    """The registered widget - a QComboBox for the five geometry selects."""
    return node(editor, item_id).widget


def choose(editor: Any, item_id: str, data: Any) -> None:
    """Pick an entry the way a user does, so the change handler runs."""
    box = control(editor, item_id)
    index = box.findData(data)
    assert index >= 0, f"{item_id!r} has no entry for {data!r}"
    box.setCurrentIndex(index)


# --- structure ---------------------------------------------------------------


def test_the_layout_group_registers_the_dialog_beside_five_selects(build: Any) -> None:
    editor = build()
    controller = editor._ribbon_ctl

    assert tuple(controller.items(GROUP)) == ORDER

    # The two command buttons the sweep can see.
    assert node(editor, DIALOG_ITEM).is_button
    assert node(editor, BREAK_ITEM).is_button
    assert node(editor, BREAK_ITEM).widget.isEnabled()

    # The selects are registered ``is_button=False``: they reach the sweep as
    # ids but never as clickable commands.
    for item_id in (
        MARGINS_ITEM,
        ORIENTATION_ITEM,
        SIZE_ITEM,
        COLUMNS_ITEM,
        LINE_ITEM,
    ):
        assert not node(editor, item_id).is_button, item_id
        assert node(editor, item_id).widget.isEnabled(), item_id


def test_the_page_dialog_button_is_still_first_in_the_group(build: Any) -> None:
    """The page dialog button is still first in the group."""
    editor = build()
    assert tuple(editor._ribbon_ctl.items(GROUP))[:1] == (DIALOG_ITEM,)


# --- behaviour ---------------------------------------------------------------


def test_the_margins_select_applies_a_uniform_preset(build: Any) -> None:
    editor = build()
    assert editor.runtime.doc.section.margin_px == PageMargins(
        top=96, right=96, bottom=96, left=96
    )

    # The gallery now carries six named presets (project extension),
    # so the option data is the preset NAME rather than a bare pixel value.
    choose(editor, MARGINS_ITEM, "Narrow")

    assert editor.runtime.doc.section.margin_px == PageMargins(
        top=48, right=48, bottom=48, left=48
    )
    assert editor.runtime.doc.mirror_margins is False


def test_the_orientation_select_swaps_the_page(build: Any) -> None:
    editor = build()
    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (816, 1056)

    choose(editor, ORIENTATION_ITEM, "landscape")

    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (1056, 816)

    choose(editor, ORIENTATION_ITEM, "portrait")

    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (816, 1056)


def test_the_size_select_applies_a_paper_size_and_keeps_the_orientation(
    build: Any,
) -> None:
    editor = build()

    choose(editor, SIZE_ITEM, "A4")

    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (794, 1123)

    choose(editor, ORIENTATION_ITEM, "landscape")
    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (1123, 794)

    # Picking the same size again must not undo the rotation.
    choose(editor, SIZE_ITEM, "A4")
    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (1123, 794)


def test_the_columns_select_divides_the_text_area(build: Any) -> None:
    editor = build()
    assert editor.runtime.doc.section.columns is None

    choose(editor, COLUMNS_ITEM, "2")

    columns = editor.runtime.doc.section.columns
    assert columns is not None
    assert (columns.count, columns.gap_px) == (2, 36.0)

    choose(editor, COLUMNS_ITEM, "1")
    assert editor.runtime.doc.section.columns is None


def test_the_line_numbers_select_sets_the_restart_policy(build: Any) -> None:
    editor = build()
    assert editor.runtime.doc.section.line_numbering is None

    choose(editor, LINE_ITEM, "newPage")

    numbering = editor.runtime.doc.section.line_numbering
    assert numbering is not None
    assert numbering.restart == "newPage"

    choose(editor, LINE_ITEM, "off")
    assert editor.runtime.doc.section.line_numbering is None


def test_the_column_break_button_splits_the_paragraph(build: Any) -> None:
    editor = build()
    assert len(editor.runtime.doc.blocks) == 1
    # The command works on the caret, and a freshly mounted shell has none.
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=5),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )

    node(editor, BREAK_ITEM).run()

    blocks = editor.runtime.doc.blocks
    assert len(blocks) == 2
    assert blocks[0].style.column_break_before is None
    assert blocks[1].style.column_break_before is True


def test_the_custom_entries_are_inert(build: Any) -> None:
    """``Custom`` labels exist for the presets the document does not match;
    choosing one must leave the geometry exactly as it was."""
    editor = build()
    before = editor.runtime.doc.section

    for item_id in (MARGINS_ITEM, SIZE_ITEM, COLUMNS_ITEM):
        box = control(editor, item_id)
        index = box.findData("custom")
        assert index >= 0, item_id
        box.setCurrentIndex(index)

    after = editor.runtime.doc.section
    assert (after.page_width_px, after.page_height_px) == (
        before.page_width_px,
        before.page_height_px,
    )
    assert after.margin_px == before.margin_px
    assert after.columns == before.columns


def test_the_controls_read_back_a_geometry_change_made_in_the_dialog(
    build: Any,
) -> None:
    """The selects are a view of the caret's section, not a local cache."""
    editor = build()
    choose(editor, SIZE_ITEM, "Legal")
    section = editor.runtime.doc.section
    assert (section.page_width_px, section.page_height_px) == (816, 1344)

    # ``sync_layout_controls`` ran inside the handler, so every sibling control
    # already points at the new geometry.
    assert control(editor, SIZE_ITEM).currentData() == "Legal"
    assert control(editor, ORIENTATION_ITEM).currentData() == "portrait"
    assert control(editor, MARGINS_ITEM).currentData() == "Normal"
    assert control(editor, COLUMNS_ITEM).currentData() == "1"
    assert control(editor, LINE_ITEM).currentData() == "off"

# --- the Mirrored preset ---------

def test_the_gallery_offers_the_six_margin_presets(build: Any) -> None:
    """The two programs' galleries carry the same six entries plus Custom."""
    editor = build()
    box = control(editor, MARGINS_ITEM)
    offered = [box.itemText(i) for i in range(box.count())]
    assert offered == [
        "Normal",
        "Narrow",
        "Moderate",
        "Wide",
        "Mirrored",
        "Office 2003 Default",
        "Custom",
    ]


def test_the_mirrored_preset_flips_the_flag_with_the_margins_in_one_step(
    build: Any,
) -> None:
    """Mirrored changes geometry AND w:mirrorMargins as a single undo step."""
    editor = build()
    assert editor.runtime.doc.mirror_margins is False

    choose(editor, MARGINS_ITEM, "Mirrored")

    doc = editor.runtime.doc
    assert doc.mirror_margins is True
    assert doc.section.margin_px == PageMargins(
        top=96, right=96, bottom=96, left=120
    )
    assert control(editor, MARGINS_ITEM).currentData() == "Mirrored"

    editor.runtime.undo()
    doc = editor.runtime.doc
    assert doc.mirror_margins is False
    assert doc.section.margin_px == PageMargins(
        top=96, right=96, bottom=96, left=96
    )


def test_picking_another_preset_switches_the_mirror_flag_off(build: Any) -> None:
    """Every preset but Mirrored turns mirror margins off."""
    editor = build()
    choose(editor, MARGINS_ITEM, "Mirrored")
    assert editor.runtime.doc.mirror_margins is True

    choose(editor, MARGINS_ITEM, "Narrow")
    assert editor.runtime.doc.mirror_margins is False
    assert editor.runtime.doc.section.margin_px == PageMargins(
        top=48, right=48, bottom=48, left=48
    )
    assert control(editor, MARGINS_ITEM).currentData() == "Narrow"


def test_the_gallery_calls_the_preset_custom_once_the_mirror_flag_disagrees(
    build: Any,
) -> None:
    """A preset only matches when its mirror polarity matches too."""
    editor = build()
    choose(editor, MARGINS_ITEM, "Mirrored")
    assert control(editor, MARGINS_ITEM).currentData() == "Mirrored"

    # Same margin numbers, but mirror margins now off -> no preset matches.
    editor.runtime.dispatch(
        apply_page_setup(
            page_setup_at(editor.runtime.state()), mirror_margins=False
        )
    )
    editor._ribbon_ctl.sync_layout_controls()
    assert control(editor, MARGINS_ITEM).currentData() == "custom"
