# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The image/shape wrap and layer rows in the right-click menu.

The anchoring commands (``set_image_layer`` / ``bring_image_to_front`` /
``send_image_to_back`` and the shape trio) existed in ``solidwriting.editor.commands`` with no
UI caller, so an in-flow image could not be lifted onto a layer and a floating one could not
be pushed behind the text. ``object_context_entries`` is that caller; this file pins its rows,
its dispatch effect on the live document, and that a plain text right-click is unchanged.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
)
from solidwriting.model.ops import locate_image, locate_shape
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.config import EditorConfigInput, resolve_config
from solidwriting.ui.context_menu import MenuEntry, MenuItem, MenuSubmenu
from solidwriting.ui.format_context_menu import (
    context_menu_entries,
    object_context_entries,
)
from solidwriting.ui.main_window import ViewOptions, mount_editor

# --- suite-standard fixture (816x1056 page) ----------------------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
_CHAR = CharStyle(
    font_family="Georgia, serif",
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
_ANCHOR = ImageAnchor(
    behind=False,
    offset_x_px=0.0,
    offset_y_px=0.0,
    rel_from_h="margin",
    rel_from_v="paragraph",
)


def para(block_id: str, text: str) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def img(
    block_id: str,
    *,
    anchor: ImageAnchor | None = None,
    crop: ImageCrop | None = None,
) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:x",
        width_px=120,
        height_px=80,
        align="left",
        anchor=anchor,
        crop=crop,
    )


def shape(block_id: str, *, anchor: ImageAnchor | None = None) -> ShapeBlock:
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=100,
        height_px=60,
        align="left",
        anchor=anchor,
    )


def doc_with(*objects: ImageBlock | ShapeBlock) -> Document:
    return Document(section=_SECTION, blocks=(para("p0", "hello world"), *objects))


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        kwargs.setdefault("config", resolve_config(EditorConfigInput()))
        document = kwargs.pop("doc", None) or doc_with(img("im0"))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def put_caret(editor: Any, offset: int = 0, end: int | None = None) -> None:
    anchor = DocPosition(block_id="p0", offset=offset)
    focus = DocPosition(block_id="p0", offset=offset if end is None else end)
    editor.set_selection(DocSelection(anchor=anchor, focus=focus))


def submenu(entries: list[MenuEntry] | tuple[MenuEntry, ...], label: str) -> MenuSubmenu:
    found = [e for e in entries if isinstance(e, MenuSubmenu) and e.label == label]
    assert len(found) == 1, f"no unique submenu {label!r}"
    return found[0]


def item(entries: list[MenuEntry] | tuple[MenuEntry, ...], label: str) -> MenuItem:
    found = [e for e in entries if isinstance(e, MenuItem) and e.label == label]
    assert len(found) == 1, f"no unique item {label!r}"
    return found[0]


def labels(entries: list[MenuEntry]) -> list[str]:
    return [e.label for e in entries if isinstance(e, (MenuItem, MenuSubmenu))]


# --- rows exist --------------------------------------------------------------


def test_the_object_rows_are_absent_without_a_selection(build: Callable[..., Any]) -> None:
    editor = build()
    put_caret(editor)
    assert object_context_entries(editor) == []
    assert "Wrap Text" not in labels(context_menu_entries(editor))


def test_the_wrap_and_layer_rows_appear_for_a_selected_image(build: Callable[..., Any]) -> None:
    editor = build(doc=doc_with(img("im0")))
    editor.select_object("im0")
    entries = object_context_entries(editor)

    wrap = submenu(entries, "Wrap Text")
    assert [e.label for e in wrap.items if isinstance(e, MenuItem)] == [
        "In Line with Text",
        "Square",
        "In Front of Text",
        "Behind Text",
    ]
    assert [e.label for e in entries if isinstance(e, MenuItem)] == [
        "Crop",
        "Bring to Front",
        "Send to Back",
        "Format Picture\u2026",
    ]

    # The wiring: the full right-click menu leads with the clipboard rows, then
    # the object rows (Path B parity, pushes Cut/Copy/Paste first).
    put_caret(editor)
    full = context_menu_entries(editor)
    assert labels(full)[:3] == ["Cut", "Copy", "Paste"]
    assert labels(full)[3:8] == [
        "Wrap Text",
        "Crop",
        "Bring to Front",
        "Send to Back",
        "Format Picture\u2026",
    ]


def test_the_wrap_and_layer_rows_appear_for_a_selected_shape(build: Callable[..., Any]) -> None:
    editor = build(doc=doc_with(shape("sh0")))
    editor.select_object("sh0")
    entries = object_context_entries(editor)

    wrap = submenu(entries, "Wrap Text")
    assert [e.label for e in wrap.items if isinstance(e, MenuItem)] == [
        "In Line with Text",
        "Square",
        "In Front of Text",
        "Behind Text",
    ]
    assert item(entries, "Bring to Front").kind == "item"
    assert item(entries, "Send to Back").kind == "item"
    assert "Crop" not in labels(entries), "a shape has no crop field"
    assert "Reset Crop" not in labels(entries)


# --- crop mode gets its front door -------------------------------------------


def test_crop_opens_the_crop_session_for_the_selected_image(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=doc_with(img("im0")))
    editor.select_object("im0")
    entries = object_context_entries(editor)

    item(entries, "Crop").on_click()
    assert editor.object_frame.is_cropping()


def test_the_reset_crop_row_only_appears_once_a_crop_is_committed(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=doc_with(img("im0")))
    editor.select_object("im0")
    assert "Reset Crop" not in labels(object_context_entries(editor))

    crop = ImageCrop(left=0.1, top=0.0, right=0.2, bottom=0.0)
    cropped = build(doc=doc_with(img("im1", crop=crop)))
    cropped.select_object("im1")
    assert "Reset Crop" in labels(object_context_entries(cropped))


def test_reset_crop_clears_the_crop_field(build: Callable[..., Any]) -> None:
    crop = ImageCrop(left=0.1, top=0.0, right=0.2, bottom=0.0)
    editor = build(doc=doc_with(img("im0", crop=crop)))
    editor.select_object("im0")
    entries = object_context_entries(editor)

    item(entries, "Reset Crop").on_click()
    located = locate_image(editor.runtime.doc, "im0")
    assert located is not None
    assert located.image.crop is None


# --- rows dispatch onto the live document ------------------------------------


def test_behind_text_lifts_an_in_flow_image_onto_the_behind_layer(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=doc_with(img("im0")))
    editor.select_object("im0")
    entries = object_context_entries(editor)
    item(list(submenu(entries, "Wrap Text").items), "Behind Text").on_click()

    located = locate_image(editor.runtime.doc, "im0")
    assert located is not None
    anchor = located.image.anchor
    assert anchor is not None, "Behind Text must anchor the image"
    assert anchor.behind is True
    assert located.image.wrap is None, "an anchored image carries no wrap"


def test_in_line_with_text_takes_the_image_out_of_the_float_layers(
    build: Callable[..., Any],
) -> None:
    editor = build(doc=doc_with(img("im0", anchor=_ANCHOR)))
    editor.select_object("im0")
    entries = object_context_entries(editor)
    item(list(submenu(entries, "Wrap Text").items), "In Line with Text").on_click()

    located = locate_image(editor.runtime.doc, "im0")
    assert located is not None
    assert located.image.anchor is None, "In Line with Text must drop the anchor"
    assert located.image.wrap == "block"


def test_bring_to_front_stacks_the_image_above_the_rest(build: Callable[..., Any]) -> None:
    top = ImageAnchor(
        behind=False,
        offset_x_px=0.0,
        offset_y_px=0.0,
        rel_from_h="margin",
        rel_from_v="paragraph",
        z=5,
    )
    editor = build(doc=doc_with(img("im0", anchor=_ANCHOR), img("im1", anchor=top)))
    editor.select_object("im0")
    entries = object_context_entries(editor)
    item(entries, "Bring to Front").on_click()

    located = locate_image(editor.runtime.doc, "im0")
    assert located is not None
    anchor = located.image.anchor
    assert anchor is not None
    assert anchor.behind is False
    assert anchor.z == 6, "bring to front must clear the previous top z"


def test_the_layer_rows_also_dispatch_for_a_shape(build: Callable[..., Any]) -> None:
    editor = build(doc=doc_with(shape("sh0")))
    editor.select_object("sh0")
    entries = object_context_entries(editor)
    item(list(submenu(entries, "Wrap Text").items), "Behind Text").on_click()

    located = locate_shape(editor.runtime.doc, "sh0")
    assert located is not None
    anchor = located.block.anchor
    assert anchor is not None, "Behind Text must anchor the shape"
    assert anchor.behind is True
