# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Picture Tools | Crop - the ribbon front door into the canvas crop session.

Harness: the shared ``build`` (ribbon on by default), session ``qapp``, no
event loop - the button runs through ``items_by_id[id].run()`` and the grey
state reads ``widget``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export

from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import locate_image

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

CROP_ID = "picture.size.crop"


def img(block_id: str) -> ImageBlock:
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:x",
        width_px=120,
        height_px=80,
        align="left",
    )


def doc_with(*objects: ImageBlock) -> Document:
    para = Paragraph(
        id="p0", revision=0, runs=(Run(text="hello world", style=_CHAR),), style=_PARA
    )
    return Document(section=_SECTION, blocks=(para, *objects))


# --- the button ---------------------------------------------------------------


def test_the_crop_button_is_registered_after_the_two_wrap_buttons(
    build: Callable[..., Any],
) -> None:
    """``rib_slug`` of the tooltip "Crop" - and it is a plain button."""
    editor = build(doc=doc_with(img("im0")))
    node = editor._ribbon_ctl.items_by_id[CROP_ID]
    assert node.title == "Crop"
    assert node.is_button and callable(node.run) and node.widget is not None
    assert CROP_ID in list(editor._ribbon_ctl.items("picture.size"))
    assert "picture.arrange.wrap-text-around-image" in list(
        editor._ribbon_ctl.items("picture.arrange")
    )
    assert "picture.arrange.image-in-line-with-text" in list(
        editor._ribbon_ctl.items("picture.arrange")
    )


def test_the_crop_button_is_greyed_until_an_image_is_selected(
    build: Callable[..., Any],
) -> None:
    """The same ``imageSelected`` predicate as the two wrap buttons."""
    editor = build(doc=doc_with(img("im0")))
    node = editor._ribbon_ctl.items_by_id[CROP_ID]
    assert node.widget.isEnabled() is False

    editor.select_object("im0")
    assert node.widget.isEnabled() is True


def test_the_crop_button_enters_the_session_and_the_second_click_keeps_it(
    build: Callable[..., Any],
) -> None:
    """Crop enters; Crop again is the toggle that keeps the crop
    (Esc, Enter, a click outside or Crop again keep the crop active).
    Nothing previewed, so keeping it leaves the document untouched."""
    editor = build(doc=doc_with(img("im0")))
    editor.select_object("im0")
    node = editor._ribbon_ctl.items_by_id[CROP_ID]

    node.run()
    assert editor.object_frame.is_cropping()

    node.run()
    assert not editor.object_frame.is_cropping()
    located = locate_image(editor.runtime.doc, "im0")
    assert located is not None
    assert located.image.crop is None, "an empty session must not write a crop"
