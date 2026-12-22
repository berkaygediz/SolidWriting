# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Header/footer band hover affordance (host wiring).

Pins, in order:
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtWidgets import QLabel, QPushButton

from solidwriting.input import PagePoint
from solidwriting.layout.geometry import BandScope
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

# --- suite-standard fixtures (816x1056 page, Georgia 16px) -------------------

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=paragraphs)


@pytest.fixture()
def shell(qapp: Any) -> Iterator[Any]:
    """One mounted shell (the band hover view is created by ``__init__``)."""
    editor = mount_editor(doc_of(para("p0", "hello world")), view=ViewOptions(zoom=1.0))
    yield editor
    editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def _aim(editor: Any, x: float, y: float, *, inside: bool = True) -> None:
    """Stub the hit-test: point the hover at page-local doc coords."""
    editor._client_to_page = (
        lambda _x, _y: PagePoint(page_index=0, x=x, y=y, inside=inside)
    )


def _texts(view: Any) -> list[str]:
    return [w.text() for w in view.findChildren(QLabel) if w.text()]


def test_header_and_footer_regions_show_full_width_line_without_text_labels(shell: Any) -> None:
    """Both margin bands arm the full-width hover highlight without Header/Footer text labels."""
    editor = shell
    view = editor._band_hover_view
    page = editor.tree.pages[0]
    assert view.isHidden(), "affordance must start parked"

    _aim(editor, 10.0, 1.0)  # left margin edge counts too (full paper width)
    editor._update_band_hover(0.0, 0.0)
    assert not view.isHidden()
    assert _texts(view) == []
    assert editor.view.layer._hovered_band == ("header", 0)

    _aim(editor, page.width_px - 10.0, page.height_px - 1.0)  # footer band right edge
    editor._update_band_hover(0.0, 0.0)
    assert not view.isHidden()
    assert _texts(view) == []
    assert editor.view.layer._hovered_band == ("footer", 0)


def test_body_and_off_page_hovers_park_the_affordance(shell: Any) -> None:
    """A body point (no band) and an off-page point both hide the overlay."""
    editor = shell
    view = editor._band_hover_view
    page = editor.tree.pages[0]

    _aim(editor, page.margin_px.left + 1, 1.0)  # arm first
    editor._update_band_hover(0.0, 0.0)
    assert not view.isHidden()

    _aim(editor, page.width_px / 2, page.height_px / 2)  # body center
    editor._update_band_hover(0.0, 0.0)
    assert view.isHidden()

    _aim(editor, page.margin_px.left + 1, 1.0)  # re-arm
    editor._update_band_hover(0.0, 0.0)
    assert not view.isHidden()

    _aim(editor, page.margin_px.left + 1, 1.0, inside=False)  # off the page
    editor._update_band_hover(0.0, 0.0)
    assert view.isHidden()


def test_story_mode_owns_the_boundary_and_button_is_simplified(shell: Any) -> None:
    """Story mode yields no hover overlay; the Edit button reads "Edit" cleanly."""
    editor = shell
    view = editor._band_hover_view
    page = editor.tree.pages[0]
    _aim(editor, page.margin_px.left + 1, 1.0)
    editor._update_band_hover(0.0, 0.0)
    assert not view.isHidden()
    buttons = [b.text() for b in view.findChildren(QPushButton)]
    assert "Edit" in buttons, buttons

    editor.set_band_story(BandScope(band="header", page_index=0))
    assert view.isHidden(), "entering story mode must park the affordance"
    assert editor.view.layer._hovered_band is None
    editor._update_band_hover(0.0, 0.0)
    assert view.isHidden(), "hover must stay off while story mode is active"

    editor.set_band_story(None)
    editor._update_band_hover(0.0, 0.0)
    assert not view.isHidden(), "affordance re-arms after leaving story mode"
