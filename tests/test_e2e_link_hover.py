# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Link hover card replaces the Title/tooltip mashup.

Pins, in order:
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtWidgets import QLabel

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.link_hover_card import LinkHoverCard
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

HREF = "https://example.com/path"


def para(block_id: str, text: str) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=paragraphs)


@pytest.fixture()
def shell(qapp: Any) -> Iterator[tuple[Any, LinkHoverCard]]:
    """One mounted shell with a synchronous (delay_ms=0) link card."""
    editor = mount_editor(doc_of(para("p0", "hello world")), view=ViewOptions(zoom=1.0))
    card = LinkHoverCard(editor.view.viewport(), delay_ms=0)
    editor._link_card = card
    yield editor, card
    editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def _labels(card: LinkHoverCard) -> list[str]:
    return [w.text() for w in card.findChildren(QLabel) if w.text()]


def test_hover_href_keeps_the_window_title_and_no_native_tooltip(shell: Any) -> None:
    """The href rides the container seam only - windowTitle + Title stay clean."""
    editor, _card = shell
    before = editor.window.windowTitle()
    editor._container.set_title(HREF)
    assert editor._container.get_title() == HREF
    assert editor.window.windowTitle() == before, "href leaked into windowTitle"
    assert editor.view.viewport().toolTip() == "", "native Title tooltip still set"
    editor._container.clear_hover()


def test_hover_shows_the_card_and_clearing_hides_it(shell: Any) -> None:
    """set_title paints the card; set_title('') / clear_hover() park it."""
    editor, card = shell
    editor._container.set_title(HREF)
    assert not card.isHidden()
    texts = _labels(card)
    assert f"Link: {HREF}" in texts, texts
    assert "CTRL+Click" in texts, texts

    # Leave: the controller's empty href must hide + reset the seam so a
    # re-hover over the same link re-arms (dedup state must not stick).
    editor._container.set_title("")
    assert card.isHidden()
    assert editor._container.get_title() == ""

    editor._container.set_title(HREF)
    assert not card.isHidden()
    editor._container.clear_hover()
    assert card.isHidden()
    assert editor._container.get_title() == ""


def test_doc_title_seam_is_independent_of_the_hover_href(shell: Any) -> None:
    """set_doc_title still drives windowTitle + doc_base_name (file-tab pins)."""
    editor, card = shell
    editor._container.set_title(HREF)  # hover first
    editor.set_doc_title("Report.docx")
    assert editor.window.windowTitle() == "Report - SolidWriting"
    assert editor.doc_base_name() == "Report"
    assert editor._container.get_doc_title() == "Report"
    # and the hover seam is untouched by the doc title write
    assert editor._container.get_title() == HREF
    assert not card.isHidden()
