# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the decoration click dispatch + the invalidate seam.

Coordinates: a decoration resolves to the SAME rect ``solidwriting.layout.geometry.
selection_rects`` returns (``solidwriting.ui.decorations.resolve_decorations`` copies it
through), so the client point is computed by inverting
``PaintLayer.client_to_page`` for that rect - and every test SANE-CHECKS
``layer.decoration_at(cx, cy)`` before dispatching, so a coordinate mistake
fails loudly at the sanity line instead of silently passing.

Harness: session ``qapp`` (conftest.py, ``QT_QPA_PLATFORM=offscreen``), no
event loop, no ``show()``."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from solidwriting.layout.geometry import Rect
from solidwriting.layout.geometry import selection_rects as geometry_selection_rects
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
from solidwriting.ui.decorations import EMPTY_DECORATIONS, DecorationClick, RangeDecoration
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


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


def two_paragraphs() -> Document:
    return doc_of(para("p0", "hello world"), para("p1", "second paragraph"))


@pytest.fixture()
def build(qapp: QApplication) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None) or two_paragraphs()
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


# --- helpers -----------------------------------------------------------------


def selection_of(start_block: str, start: int, end_block: str | None = None, end: int = 0):
    """A (usually collapsed) selection: ``selection_of("p0", 2)`` is a caret."""
    anchor = DocPosition(block_id=start_block, offset=start)
    focus = DocPosition(block_id=end_block, offset=end) if end_block else anchor
    return DocSelection(anchor=anchor, focus=focus)


def hello_range() -> DocSelection:
    """The range of ``"hello world"`` - one short rect, easy to hit."""
    return selection_of("p0", 0, "p0", 11)


def interactive_spec(hits: list[DecorationClick]) -> RangeDecoration:
    """Interactive spec."""
    return RangeDecoration(
        type="highlight",
        range=hello_range(),
        color="#ffd54f",
        on_click=hits.append,
    )


def client_point(editor: Any, range_: DocSelection) -> tuple[float, float]:
    """Client px at the middle of ``range_``'s first resolved rect.

    The mirror image of ``PaintLayer.client_to_page``: the page box starts at
    ``-scroll_x`` when zoomed wider than the viewport (the layer anchors the
    page at scene x=0), otherwise at ``-scroll_x + (container_w - page_w*zoom)/2``
    horizontally and at the accumulated ``height_px*zoom + gap`` tops
    vertically, and page-local px are scaled by ``zoom``.
    """
    rects: list[Rect] = list(geometry_selection_rects(editor.tree, range_, None))
    assert rects, "the decoration's range must resolve to at least one rect"
    rect = rects[0]
    layer = editor.view.layer
    zoom = layer.get_zoom()
    gap = layer.gap * zoom  # the wrap gap is document px ⇒ display px = gap·zoom
    scroll_x, scroll_y = editor.view.scroll_offset()
    container_w, _ = editor.view.container_client_size()
    top = 0.0
    for page in editor.tree.pages[: rect.page_index]:
        top += page.height_px * zoom + gap
    page = editor.tree.pages[rect.page_index]
    page_display_w = page.width_px * zoom
    centered_left = (
        0.0 if page_display_w > container_w else (container_w - page_display_w) / 2
    )
    left = centered_left - scroll_x
    return (
        left + (rect.x + rect.width / 2) * zoom,
        top + (rect.y + rect.height / 2) * zoom + gap - scroll_y,
    )


# ---------------------------------------------------------------------------
# G1 -: dispatchDecorationClick
# ---------------------------------------------------------------------------


def test_a_click_on_an_interactive_decoration_fires_on_click_and_skips_the_caret(
    build: Callable[..., Any],
) -> None:
    editor = build()
    hits: list[DecorationClick] = []
    editor.set_decoration_specs([interactive_spec(hits)])

    cx, cy = client_point(editor, hello_range())
    assert editor.view.layer.decoration_at(cx, cy) == 0  # sanity: the spec IS here

    editor.set_selection(selection_of("p0", 0))
    event = editor.mouse_event("down", cx, cy, now_ms=1_000)

    assert hits == [DecorationClick(client_x=cx, client_y=cy)]
    # ``true`` from dispatchDecorationClick ⇒ the controller returned early, so
    # the caret stayed put (the same point WITHOUT a spec moves it - see the
    # fall-through test below; that path is the discriminator, not the flag).
    assert event.prevented_default
    assert editor.runtime.selection == selection_of("p0", 0)  # unchanged


def test_a_click_with_no_decoration_there_falls_through_to_caret_placement(
    build: Callable[..., Any],
) -> None:
    editor = build()
    cx, cy = client_point(editor, hello_range())
    assert editor.view.layer.decoration_at(cx, cy) is None  # no specs at all

    editor.set_selection(selection_of("p1", 0))
    editor.mouse_event("down", cx, cy, now_ms=1_000)

    # The click was not intercepted: caret placement ran and moved the caret.
    # The plain mouse-down path also claims the event, so caret placement is
    # the observable difference from the dispatched case above.
    selection = editor.runtime.selection
    assert selection is not None
    assert selection.focus.block_id == "p0"
    assert selection.focus.offset > 0  # inside the clicked text, not where it was


def test_a_purely_visual_decoration_never_intercepts_the_click(
    build: Callable[..., Any],
) -> None:
    """``decorationAt`` counts INTERACTIVE specs only - ``on_click: None`` passes through."""
    editor = build()
    visual = RangeDecoration(type="highlight", range=hello_range(), color="#cfcfcf")
    editor.set_decoration_specs([visual])

    cx, cy = client_point(editor, hello_range())
    assert editor.view.layer.decoration_at(cx, cy) is None  # not interactive

    editor.set_selection(selection_of("p1", 0))
    editor.mouse_event("down", cx, cy, now_ms=1_000)
    selection = editor.runtime.selection
    assert selection is not None  # the caret went where the click was
    assert selection.focus.block_id == "p0"


def test_a_throwing_on_click_is_logged_and_still_consumes_the_click(
    build: Callable[..., Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    editor = build()

    def boom(_event: DecorationClick) -> None:
        raise RuntimeError("embedder callback exploded")

    editor.set_decoration_specs(
        [RangeDecoration(type="highlight", range=hello_range(), color="#ffd54f", on_click=boom)]
    )
    cx, cy = client_point(editor, hello_range())
    assert editor.view.layer.decoration_at(cx, cy) == 0
    editor.set_selection(selection_of("p0", 0))

    with caplog.at_level(logging.ERROR, logger="solidwriting.ui.main_window"):
        event = editor.mouse_event("down", cx, cy, now_ms=1_000)

    messages = [record.getMessage() for record in caplog.records]
    assert "[solidwriting] decoration on_click threw" in messages
    thrown = next(r for r in caplog.records if "on_click threw" in r.getMessage())
    assert thrown.exc_info is not None and isinstance(thrown.exc_info[1], RuntimeError)

    assert event.prevented_default
    assert editor.runtime.selection == selection_of("p0", 0)


# ---------------------------------------------------------------------------
# G2 -: invalidateDecorations
# ---------------------------------------------------------------------------


def test_invalidate_decorations_re_resolves_the_current_specs_untouched(
    build: Callable[..., Any],
) -> None:
    editor = build()
    spec = interactive_spec([])
    editor.set_decoration_specs([spec])
    cx, cy = client_point(editor, hello_range())
    assert editor.view.layer.decoration_at(cx, cy) == 0
    specs_before = editor.decoration_specs

    # Wipe the RESOLVED half (what an in-place spec mutation would leave stale).
    editor.view.layer.set_decorations(EMPTY_DECORATIONS)
    assert editor.view.layer.decoration_at(cx, cy) is None

    editor.seam_log.clear()
    editor.invalidate_decorations()

    assert "refresh_decorations" in editor.seam_log
    assert editor.decoration_specs == specs_before == (spec,)  # never re-set
    assert editor.view.layer.decoration_at(cx, cy) == 0  # resolved again
