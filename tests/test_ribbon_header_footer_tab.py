# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Insert ▸ Header & Footer group (ribbon_tab_header_footer.py).

This file pins the front door: the three buttons, the Close gate, and the two
app methods that make story mode actually work (seed -> caret -> typing -> exit)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest

from solidwriting.editor.commands import (
    ensure_band_paragraph_cmd,
    insert_text,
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
from solidwriting.model.position import DocPosition, DocSelection  # noqa: F401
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
    line_height=1.5,
    space_before_px=0,
    space_after_px=12,
    indent_first_line_px=0,
    indent_left_px=0,
)

GROUP = "insert.header-footer"
HEADER_ITEM = f"{GROUP}.edit-the-header"
FOOTER_ITEM = f"{GROUP}.edit-the-footer"
CLOSE_ITEM = f"{GROUP}.close-header-footer-and-return-to-the-bo"

ORDER = (HEADER_ITEM, FOOTER_ITEM, CLOSE_ITEM)

#: The registered titles - byte-identical to what ``rib_slug`` derives the ids
#: from, so a retyped tooltip would break the id before it broke the test.
TITLES = {
    HEADER_ITEM: "Edit the header (creates an empty one first)",
    FOOTER_ITEM: "Edit the footer (creates an empty one first)",
    CLOSE_ITEM: "Close Header & Footer and return to the body",
}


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


def band_text(blocks: Any) -> list[str]:
    return ["".join(r.text for r in b.runs) for b in (blocks or ())]


# --- structure ---------------------------------------------------------------


def test_the_group_sits_on_the_insert_tab_with_its_three_buttons(
    build: Any,
) -> None:
    editor = build()
    controller = editor._ribbon_ctl

    assert GROUP in controller.groups("insert")
    assert tuple(controller.items(GROUP)) == ORDER

    # A GROUP, not a tab: the tab list is unchanged by this extension.
    assert tuple(controller.tabs()) == (
        "file",
        "home",
        "insert",
        "picture",
        "shape",
        "draw",
        "design",
        "layout",
        "references",
        "review",
        "table-design",
        "table",
        "equation",
        "chart-design",
        "diagram-design",
        "view",
        "help",
    )

    for item_id in ORDER:
        assert node(editor, item_id).is_button, item_id


def test_the_titles_that_name_the_ids_are_byte_identical(build: Any) -> None:
    editor = build()
    for item_id, title in TITLES.items():
        assert node(editor, item_id).title == title, item_id


# --- gating ------------------------------------------------------------------


def test_close_stays_greyed_out_until_a_band_is_open(build: Any) -> None:
    editor = build()

    assert node(editor, HEADER_ITEM).widget.isEnabled()
    assert node(editor, FOOTER_ITEM).widget.isEnabled()
    assert not node(editor, CLOSE_ITEM).widget.isEnabled()

    # Entering story mode lights Close WITHOUT an explicit sync - the setter
    # does it, which is exactly why the sweep counts Close as enabled.
    editor.enter_band_story("header")
    assert node(editor, CLOSE_ITEM).widget.isEnabled()

    editor.exit_band_story()
    assert not node(editor, CLOSE_ITEM).widget.isEnabled()


# --- behaviour ---------------------------------------------------------------


def test_edit_the_header_seeds_a_band_and_lands_the_caret_in_it(build: Any) -> None:
    editor = build()
    assert editor.runtime.doc.section.header is None

    node(editor, HEADER_ITEM).run()

    story = editor.band_story()
    assert story is not None
    assert story.band == "header"
    assert story.page_index == 0

    header = editor.runtime.doc.section.header
    assert header is not None and len(header) == 1, "the band was never seeded"

    selection = editor.runtime.selection
    assert selection is not None
    assert selection.focus.block_id == header[0].id, "the caret missed the band"

    # The proof that story mode is real: text goes to the band, not the body.
    editor.runtime.dispatch(insert_text("XY"))
    assert band_text(editor.runtime.doc.section.header) == ["XY"]
    assert band_text(editor.runtime.doc.blocks) == ["hello world"]


def test_edit_the_footer_seeds_and_edits_the_footer_band(build: Any) -> None:
    editor = build()

    node(editor, FOOTER_ITEM).run()

    story = editor.band_story()
    assert story is not None and story.band == "footer"
    footer = editor.runtime.doc.section.footer
    assert footer is not None and len(footer) == 1

    editor.runtime.dispatch(insert_text("p.1"))
    assert band_text(editor.runtime.doc.section.footer) == ["p.1"]
    assert band_text(editor.runtime.doc.blocks) == ["hello world"]


def test_close_hands_the_caret_back_to_the_body(build: Any) -> None:
    editor = build()

    node(editor, HEADER_ITEM).run()
    assert editor.band_story() is not None

    node(editor, CLOSE_ITEM).run()

    assert editor.band_story() is None
    selection = editor.runtime.selection
    assert selection is not None
    assert selection.focus.block_id == "p0"
    assert not node(editor, CLOSE_ITEM).widget.isEnabled()


def test_a_seeded_band_survives_entering_the_other_one(build: Any) -> None:
    """Entering the footer must not blank the header just seeded."""
    editor = build()

    node(editor, HEADER_ITEM).run()
    editor.runtime.dispatch(insert_text("HDR"))
    node(editor, FOOTER_ITEM).run()

    assert band_text(editor.runtime.doc.section.header) == ["HDR"]
    story = editor.band_story()
    assert story is not None and story.band == "footer"


# --- the margin double-click --------------------------------
# The SAME funnel the ribbon drives, reached from the canvas instead: a double
# click in a margin where the section has no band yet creates one, and a Close
# that ends a creation-only visit takes that band away again (as OOXML does).
# ``input/selection_controller.py`` owns the gesture; these tests hold the app
# half of it - the real ``ensure_band_paragraph_cmd`` and the real removal.


def _band_client_point(
    editor: Any, page_y: float, page_x: float = 150.0
) -> tuple[float, float]:
    """Client coords that map into page 0 at ``page_y``.

    ``PaintLayer.client_to_page`` only answers one way, so this inverts it: the
    page box is centred in the container at ``zoom``, ``gap`` sits above its
    first page, and nothing is scrolled yet.
    """
    layer = editor.view.layer
    zoom = layer.get_zoom()
    scroll_x, scroll_y = editor.view.scroll_offset()
    container_w, _ = editor.view.container_client_size()
    page_left = -scroll_x + (container_w - editor.tree.pages[0].width_px * zoom) / 2
    client = (page_x * zoom + page_left, page_y * zoom - scroll_y + layer.gap * zoom)
    hit = layer.client_to_page(*client)
    assert hit is not None and hit.page_index == 0, hit
    assert abs(hit.y - page_y) < 0.5, (hit, page_y)  # the inverse actually landed
    return client


def _double_click(editor: Any, x: float, y: float) -> None:
    """Two presses inside the 500 ms click window at the same point -
    the pacing ``ClickCounter`` needs before ``detail`` reaches 2."""
    editor.mouse_event("down", x, y, now_ms=1_000)
    editor.mouse_event("up", x, y, now_ms=1_010)
    editor.mouse_event("down", x, y, now_ms=1_300)
    editor.mouse_event("up", x, y, now_ms=1_310)


def test_a_double_click_in_an_empty_margin_creates_the_band(build: Any) -> None:
    editor = build()
    assert editor.runtime.doc.section.header is None  # SECTION carries no bands

    _double_click(editor, *_band_client_point(editor, 48.0))  # y < content_top_px

    header = editor.runtime.doc.section.header
    assert header is not None and len(header) == 1, "the margin click created nothing"
    assert band_text(header) == [""]

    story = editor.band_story()
    assert story is not None and story.band == "header"
    assert node(editor, CLOSE_ITEM).widget.isEnabled()


def test_closing_a_band_the_margin_created_takes_it_away_again(build: Any) -> None:
    """``insert.closeHeader`` -> ``new_empty_headers`` ->
    ``strip_headers``: a band left as it was found goes away."""
    editor = build()
    _double_click(editor, *_band_client_point(editor, 1000.0))  # > content_bottom_px
    assert editor.runtime.doc.section.footer is not None

    node(editor, CLOSE_ITEM).run()
    assert editor.runtime.doc.section.footer is None


def test_closing_a_band_the_margin_created_leaves_text_it_does_not_own(
    build: Any,
) -> None:
    editor = build()
    _double_click(editor, *_band_client_point(editor, 48.0))
    editor.runtime.dispatch(insert_text("HDR"))

    node(editor, CLOSE_ITEM).run()
    assert band_text(editor.runtime.doc.section.header) == ["HDR"]


def test_closing_a_band_the_document_arrived_with_leaves_it_alone(build: Any) -> None:
    """The removal only ever reaches what THIS session created - a header that
    was already in the file survives an empty visit."""
    document = Document(
        section=replace(
            _SECTION,
            header=(
                Paragraph(
                    id="h0", revision=0, runs=(Run(text="Kept", style=_CHAR),), style=_PARA
                ),
            ),
        ),
        blocks=(
            Paragraph(
                id="p0", revision=0, runs=(Run(text="hello world", style=_CHAR),), style=_PARA
            ),
        ),
    )
    editor = build(doc=document)

    _double_click(editor, *_band_client_point(editor, 48.0))
    assert editor.band_story() is not None  # it opened, empty or not

    node(editor, CLOSE_ITEM).run()
    assert band_text(editor.runtime.doc.section.header) == ["Kept"]


# --- the seeding command (the app calls it; the ribbon never does) -----------
# Kept here rather than in test_editor_commands because the behaviour this
# file is really guarding - "a second click must not stack paragraphs" - only
# shows up through the story-mode flow.


def test_ensure_band_paragraph_cmd_seeds_once_then_is_a_no_op(build: Any) -> None:
    editor = build()
    state = editor.runtime.state()

    # Empty band -> a real transaction is on offer (dispatch returns None, so
    # the command itself is what has to be asserted, not dispatch()).
    assert ensure_band_paragraph_cmd("header")(state) is not None

    editor.runtime.dispatch(ensure_band_paragraph_cmd("header"))
    seeded = editor.runtime.doc.section.header
    assert seeded is not None and len(seeded) == 1

    # Band now has content -> the command refuses: no stacked paragraphs.
    assert ensure_band_paragraph_cmd("header")(editor.runtime.state()) is None
    editor.runtime.dispatch(ensure_band_paragraph_cmd("header"))
    assert editor.runtime.doc.section.header == seeded


# --- the caret and the selection SURFACE inside a band story ----------------
# The seam feeding the paint layer hard-coded the body scope (None); a band
# story must pin it or the geometry lookup is ambiguous - block ids repeat on
# every page - and both the caret and the range rects came back empty.


def test_the_caret_surfaces_inside_the_band_story(build: Any) -> None:
    editor = build()
    node(editor, HEADER_ITEM).run()
    assert editor.view.layer._caret is not None, "no caret rect surfaced in the band"

    editor.runtime.dispatch(insert_text("XY"))
    assert (
        editor.view.layer._caret is not None
        or (not editor._caret_glide.isHidden() and editor._caret_glide.tracker.active)
    ), "the caret vanished while typing"


def test_a_range_selection_inside_the_band_paints_rects(build: Any) -> None:
    editor = build()
    node(editor, HEADER_ITEM).run()
    editor.runtime.dispatch(insert_text("HDR"))
    blocks = editor.runtime.doc.section.header
    assert blocks is not None
    at = DocPosition(block_id=blocks[0].id, offset=0)
    end = DocPosition(block_id=blocks[0].id, offset=3)
    editor.set_selection(DocSelection(anchor=at, focus=end))
    assert editor.view.layer._selection_rects, "no selection rects in the band"
    assert editor.view.layer._caret is None  # OOXML hides the caret for a range
