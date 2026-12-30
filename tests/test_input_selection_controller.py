# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the input selection controller."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest

from solidwriting.editor.state import CellCoord, CellSelection
from solidwriting.input.keymap import KeyEventLike
from solidwriting.input.selection_controller import (
    ClipboardEventLike,
    MouseEventLike,
    PagePoint,
    PointerEventLike,
    SelectionControllerDeps,
    ViewportRect,
    _BoundaryDrag,
    create_selection_controller,
)
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import (
    BandScope,
    ColumnBoundaryHit,
    Rect,
    RowBoundaryHit,
    ShapeScope,
    hit_test,
    hit_test_column_boundary,
    hit_test_row_boundary,
    hit_test_selectable_object,
    hit_test_table_move_handle,
    object_rect,
    shape_text_at,
)
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageAnchor,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import container_blocks
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import BandName

# --- deterministic layout constants (measured, see module docstring) ---------

LEFT = 96.0  # content box left edge (= content top)
UNIT = 8.0  # px per UTF-16 code unit at font_size_px=16
LINE = 20.0  # laid-out line height
BODY_Y = LEFT + 4.0  # first body line of the default fixture (96..116)

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def x_at(offset: int) -> float:
    """The page x whose NEAREST caret boundary is UTF-16 ``offset`` (D: 8px/unit)."""
    return LEFT + UNIT * offset


def para(block_id: str, text: str, style: ParaStyle = PARA) -> Paragraph:
    """Para."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=style)


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def image(block_id: str = "img1") -> ImageBlock:
    """An anchored (draggable) image: 120x80 centred, anchor offsets (40, 40).

    Measured placement: rect x=136, y=156 → origin (96, 116) = placed − anchor."""
    return ImageBlock(
        id=block_id,
        revision=0,
        src="sw-image:test",
        width_px=120,
        height_px=80,
        align="center",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=40.0,
            offset_y_px=40.0,
            rel_from_h="margin",
            rel_from_v="paragraph",
        ),
    )


def image_rect(h: Harness) -> Rect:
    """The laid-out rect of the harness's anchored image."""
    rect = object_rect(h.tree, "img1")
    assert rect is not None
    return rect


#: The default three-block fixture. Measured line boxes (page 0):
#: ``p0`` "hello world"        y 96..116, offsets 0..11
#: ``p1`` "second paragraph…"   y 116..136, offsets 0..22
#: ``p2`` 200 x "x"            y 136..156 / 156..176 / 176..196,
#:                             offsets 0..78 / 78..156 / 156..200
def fixture_blocks() -> tuple[Paragraph, ...]:
    """The shared body document (three paragraphs, ``p2`` wraps to 3 lines)."""
    return (para("p0", "hello world"), para("p1", "second paragraph here"), para("p2", "x" * 200))


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """metrics context per test and restore the process-wide one after."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------



class FakeContainer:
    """the six behaviours the controller touches."""

    def __init__(self) -> None:
        self.cursors: list[str] = []
        self.titles: list[str] = []
        self.scrolls: list[float] = []
        self.title = ""
        self.cursor = "text"
        self.armed = False
        self.viewport = ViewportRect(top=0.0, bottom=400.0)

    def viewport_rect(self) -> ViewportRect:
        return self.viewport

    def scroll_by(self, dy: float) -> None:
        self.scrolls.append(dy)

    def set_cursor(self, cursor: str) -> None:
        self.cursor = cursor
        self.cursors.append(cursor)

    def get_title(self) -> str:
        return self.title

    def set_title(self, title: str) -> None:
        self.title = title
        self.titles.append(title)

    def is_painter_armed(self) -> bool:
        return self.armed


class Harness:
    """A controller wired to recording dep stubs + a real layout tree.

    State the wiring would own in production (selection, story, object
    selection, frames) lives here so tests can both preset and observe it."""

    def __init__(
        self,
        blocks: tuple[Any, ...] | None = None,
        *,
        section: SectionProps = SECTION,
        grid: float = 0.0,
        snap: bool = False,
        client_map: Callable[[float, float], PagePoint | None] | None = None,
    ) -> None:
        self.doc = Document(section=section, blocks=tuple(blocks or fixture_blocks()))
        self.tree = create_layout_engine().layout(self.doc)
        self.calls: list[tuple[Any, ...]] = []
        self.selection: DocSelection | None = None
        self.cell_selection: CellSelection | None = None
        self.story: BandScope | None = None
        self.selected_object: str | None = None
        self.active_shape_text: str | None = None
        self.shape_scope: Any = None
        self.grid = grid
        self.snap = snap

        self.cycle_result = False
        self.nudge_result = False
        self.tab_result = False
        self.enter_selected_result = False
        self.start_shape_result = False
        # ``deps.enter_shape_text``'s ``bool | None`` answer: None (the
        # production default of the recording stub) or True/False a test flips.
        self.enter_shape_result: bool | None = None
        self.sdt_result = False
        self.decoration_index: int | None = None
        self.client_map = client_map
        self.container = FakeContainer()
        self.frames: dict[object, Callable[[], None]] = {}
        self._frame_seq = 0
        self.controller = create_selection_controller(self._deps())
        # arms the initial I-beam cursor at construction; tests assert
        # only what happens AFTER wiring, so drop that one history entry.
        self.container.cursors.clear()
        self.container.titles.clear()

    # --- recording helpers --------------------------------------------------

    def rec(self, name: str, *args: Any) -> None:
        self.calls.append((name, *args))

    def called(self, name: str) -> list[tuple[Any, ...]]:
        """Every recorded call of ``name``, in order."""
        return [c for c in self.calls if c[0] == name]

    def _frame(self, cb: Callable[[], None]) -> object:
        self._frame_seq += 1
        self.frames[self._frame_seq] = cb
        return self._frame_seq

    def run_frames(self) -> None:
        """Run the currently pending frame callbacks once (one frame turn)."""
        pending = list(self.frames.values())
        self.frames.clear()
        for cb in pending:
            cb()

    # --- dep stubs ----------------------------------------------------------

    def _client_to_page(self, cx: float, cy: float) -> PagePoint | None:
        if self.client_map is not None:
            return self.client_map(cx, cy)
        return PagePoint(page_index=0, x=cx, y=cy, inside=True)

    def _set_selection(self, next_sel: DocSelection | None) -> None:
        self.selection = next_sel
        self.rec("set_selection", next_sel)

    def _set_cell_selection(self, next_sel: CellSelection | None) -> None:
        self.cell_selection = next_sel
        self.rec("set_cell_selection", next_sel)

    def _select_object(self, object_id: str | None) -> None:
        self.selected_object = object_id
        self.rec("select_object", object_id)

    def _set_story(self, story: BandScope | None) -> None:
        self.story = story
        self.rec("set_story", story)

    def _ensure_band(self, band: BandName, page_index: int) -> None:
        """Stand in for ``main_window.ensure_band_for_input``: seed the band the
        section is missing, then re-lay out so the caret the controller scopes
        on the very next line has a block to land in. Recording the call is
        half the point - the dep is what makes a double-click in an EMPTY
        margin productive at all."""
        self.rec("ensure_band", band, page_index)
        if container_blocks(self.doc, band):
            return
        seeded = para(f"{band}-seed", "")
        if band == "header":
            self.doc = replace(self.doc, section=replace(self.doc.section, header=(seeded,)))
        else:
            self.doc = replace(self.doc, section=replace(self.doc.section, footer=(seeded,)))
        self.tree = create_layout_engine().layout(self.doc)

    def _decoration_at(self, cx: float, cy: float) -> int | None:
        self.rec("decoration_at", cx, cy)
        return self.decoration_index

    def _cancel_frame(self, token: object) -> None:
        self.rec("cancel_frame", token)
        self.frames.pop(token, None)

    def _deps(self) -> SelectionControllerDeps:
        return SelectionControllerDeps(
            container=self.container,
            get_tree=lambda: self.tree,
            get_doc=lambda: self.doc,
            get_selection=lambda: self.selection,
            set_selection=self._set_selection,
            get_cell_selection=lambda: self.cell_selection,
            set_cell_selection=self._set_cell_selection,
            client_to_page=self._client_to_page,
            get_grid_spacing=lambda: self.grid,
            is_snap_to_grid=lambda: self.snap,
            focus_proxy=lambda: self.rec("focus_proxy"),
            on_delete_selection=lambda: self.rec("on_delete_selection"),
            get_story=lambda: self.story,
            set_story=self._set_story,
            ensure_band=self._ensure_band,
            decoration_at=self._decoration_at,
            on_decoration_click=lambda cx, cy: (
                self.rec("on_decoration_click", cx, cy) or False
            ),
            select_object=self._select_object,
            toggle_object_selection=lambda oid: self.rec("toggle_object_selection", oid),
            has_selected_object=lambda: self.selected_object is not None,
            cycle_object_focus=lambda back: (
                self.rec("cycle_object_focus", back) or self.cycle_result
            ),
            nudge_selected_object=lambda ux, uy: (
                self.rec("nudge_selected_object", ux, uy) or self.nudge_result
            ),
            delete_selected_object=lambda: self.rec("delete_selected_object"),
            start_column_drag=lambda hit, ev: self.rec("start_column_drag", hit),
            set_column_guide=lambda guide: self.rec("set_column_guide", guide),
            start_row_drag=lambda hit, ev: self.rec("start_row_drag", hit),
            set_row_guide=lambda guide: self.rec("set_row_guide", guide),
            end_column_drag=lambda hit, x: self.rec(
                "end_column_drag", hit.table_id, round(x, 3)
            ),
            end_row_drag=lambda hit, y: self.rec(
                "end_row_drag", hit.table_id, round(y, 3)
            ),
            # Table move handle: the live icon and the release seam.
            set_table_move_handle=lambda handle: self.rec("set_table_move_handle", handle),
            end_table_move=lambda tid, page, y: self.rec(
                "end_table_move", tid, page, round(y, 3)
            ),
            # Bottom corner resize: the live ghost and the release seam.
            end_table_corner=lambda hit, sx, sy, x, y: self.rec(
                "end_table_corner",
                hit.table_id,
                hit.corner,
                round(sx, 3),
                round(sy, 3),
                round(x, 3),
                round(y, 3),
            ),
            apply_object_move=lambda oid, x, y, transient: self.rec(
                "apply_object_move", oid, x, y, transient
            ),
            lift_inline_object=lambda oid, x, y: self.rec(
                "lift_inline_object", oid, x, y
            ),
            begin_object_move_preview=lambda oid: self.rec(
                "begin_object_move_preview", oid
            ),
            preview_object_move=lambda oid, x, y: self.rec(
                "preview_object_move", oid, x, y
            ),
            end_object_move_preview=lambda: self.rec("end_object_move_preview"),
            on_tab=lambda shift: (self.rec("on_tab", shift) or self.tab_result),
            jump_to_block=lambda target: self.rec("jump_to_block", target),
            on_anchor_jump=lambda target, block_id: self.rec(
                "on_anchor_jump", target, block_id
            ),
            on_sdt_press=lambda p: (self.rec("on_sdt_press", p) or self.sdt_result),
            get_active_shape_text=lambda: self.active_shape_text,
            get_shape_scope=lambda: self.shape_scope,
            get_shape_text_paragraphs=lambda sid: (
                self.rec("get_shape_text_paragraphs", sid) or ()
            ),
            shape_text_rect=lambda sid: (self.rec("shape_text_rect", sid) or None),
            shape_has_text=lambda sid: (self.rec("shape_has_text", sid) or False),
            enter_shape_text=lambda sid, p: (
                self.rec("enter_shape_text", sid, p) or self.enter_shape_result
            ),
            exit_shape_text=lambda pop: self.rec("exit_shape_text", pop),
            enter_selected_shape_text=lambda: (
                self.rec("enter_selected_shape_text") or self.enter_selected_result
            ),
            start_shape_text=lambda sid: (
                self.rec("start_shape_text", sid) or self.start_shape_result
            ),
            open_url=lambda href: self.rec("open_url", href),
            schedule_frame=self._frame,
            cancel_frame=self._cancel_frame,
        )

    # --- event helpers ------------------------------------------------------

    def mouse(self, x: float, y: float, **kw: Any) -> MouseEventLike:
        return MouseEventLike(client_x=float(x), client_y=float(y), **kw)

    def press(self, x: float, y: float, **kw: Any) -> MouseEventLike:
        ev = self.mouse(x, y, **kw)
        self.controller.on_mouse_down(ev)
        return ev

    def move(self, x: float, y: float, **kw: Any) -> MouseEventLike:
        ev = self.mouse(x, y, **kw)
        self.controller.on_mouse_move(ev)
        return ev

    def hover(self, x: float, y: float, **kw: Any) -> MouseEventLike:
        ev = self.mouse(x, y, **kw)
        self.controller.on_hover_move(ev)
        return ev

    def key(self, key: str, **kw: Any) -> KeyEventLike:
        ev = KeyEventLike(key=key, **kw)
        self.controller.on_key_down(ev)
        return ev

    def copy_event(self, with_data: bool = True) -> ClipboardEventLike:
        return ClipboardEventLike(clipboard_data={} if with_data else None)

    def set_sel(
        self,
        block_id: str,
        start: int,
        end: int | None = None,
        goal_x: float | None = None,
    ) -> None:
        """Preset the text selection (the wiring's job, not the controller's)."""
        self.selection = DocSelection(
            anchor=pos(block_id, start),
            focus=pos(block_id, end if end is not None else start),
            goal_x=goal_x,
        )


# ---------------------------------------------------------------------------


def test_single_click_places_a_collapsed_caret_and_focuses_the_proxy():
    h = Harness()
    ev = h.press(x_at(3), BODY_Y)
    # UTF-16: offset 3 - the caret lands exactly where the press hit.
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 3))
    assert h.called("focus_proxy") == [("focus_proxy",)]  # precedes everything
    assert ev.prevented_default  
    # A fresh press drops any prior cell selection and any object selection.
    assert h.called("set_cell_selection") == [("set_cell_selection", None)]
    assert h.called("select_object") == [("select_object", None)]


def test_a_non_left_mouse_button_press_is_ignored_before_focusing():
    h = Harness()
    h.press(x_at(3), BODY_Y, button=2)
    assert h.called("focus_proxy") == []  # focus is AFTER the button guard
    assert h.selection is None


def test_a_resize_handle_press_is_suppressed_but_still_focuses():
    h = Harness()
    h.press(x_at(3), BODY_Y, target_classes=("sw-obj-handle",))
    assert h.called("focus_proxy") == [("focus_proxy",)]  # ran first
    assert h.selection is None  # no caret placement
    assert h.called("set_cell_selection") == []  # never reached


def test_ctrl_click_on_a_hyperlink_opens_it_and_selects_nothing():
    link = Run(
        text="click here",
        style=replace(CHAR, link="https://example.com"),
    )
    doc_para = Paragraph(id="p0", revision=0, runs=(link,), style=PARA)
    h = Harness((doc_para,))
    ev = h.press(120.0, BODY_Y, ctrl_key=True)
    assert h.called("open_url") == [("open_url", "https://example.com")]
    assert ev.prevented_default
    assert h.selection is None  # an opening click places no caret


def test_ctrl_click_on_an_in_document_anchor_jumps_instead_of_opening_a_tab():
    link = Run(text="see below", style=replace(CHAR, link="#target"))
    h = Harness((Paragraph(id="p0", revision=0, runs=(link,), style=PARA),))
    h.press(120.0, BODY_Y, ctrl_key=True)
    assert h.called("on_anchor_jump") == [("on_anchor_jump", "target", "p0")]
    assert h.called("open_url") == []  # the anchor branch never opens a URL


def test_double_click_selects_the_word_in_utf16_units():
    h = Harness((para("q0", "\U0001F600word next"),))  # UTF-16: 😀 = 2 units
    h.press(x_at(4), BODY_Y, detail=2)  # UTF-16: inside "word" (units 2..6)
    # UTF-16: anchor 2, focus 6 - the emoji is NOT part of the word segment.
    assert h.selection == DocSelection(anchor=pos("q0", 2), focus=pos("q0", 6))


def test_a_double_click_on_a_segment_boundary_prefers_the_following_segment():
    h = Harness((para("q0", "alpha beta"),))
    h.press(x_at(5), BODY_Y, detail=2)  # UTF-16: 5 = end of "alpha" / start of " "
    # UTF-16: the SPACE segment (5..6), i.e. the following segment, not "alpha".
    assert h.selection == DocSelection(anchor=pos("q0", 5), focus=pos("q0", 6))


def test_triple_click_selects_the_whole_paragraph_counting_utf16_units():
    h = Harness((para("q0", "\U0001F600ab"),))
    h.press(x_at(1), BODY_Y, detail=3)  # UTF-16: 😀 = 2 units → length 4
    # UTF-16: focus is the run-text length = 4, not Python's len() = 3.
    assert h.selection == DocSelection(anchor=pos("q0", 0), focus=pos("q0", 4))


def test_a_drag_pins_the_anchor_and_never_re_selects_a_word():
    """The anchor is captured by the press and never rebuilt, so reversing
    the drag keeps the ORIGINAL anchor - there is no word-swap on reversal."""
    h = Harness()
    h.press(x_at(3), BODY_Y)  # anchor + focus at UTF-16 offset 3
    h.move(x_at(9), BODY_Y)
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 9))
    h.move(x_at(1), BODY_Y)
    # UTF-16: still anchored at 3 (not snapped to 0/6 by any word logic).
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 1))


def test_a_shift_press_extends_from_the_existing_anchor():
    h = Harness()
    h.press(x_at(3), BODY_Y)
    h.press(x_at(9), BODY_Y, shift_key=True)
    # UTF-16: anchor held at 3, focus moved to 9.
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 9))


def test_a_shift_press_with_no_prior_selection_collapses_on_the_target():
    """With no selection to extend, ``sel`` is None → the target anchors."""
    h = Harness()
    h.press(x_at(9), BODY_Y, shift_key=True)
    # UTF-16: anchor == focus == 9 (a collapsed "extension" of nothing).
    assert h.selection == DocSelection(anchor=pos("p0", 9), focus=pos("p0", 9))


def test_a_fresh_press_clears_a_preset_cell_selection():
    h = Harness()
    h.cell_selection = CellSelection(
        table_id="t", anchor=CellCoord(row=0, col=0), focus=CellCoord(row=1, col=1)
    )
    h.press(x_at(3), BODY_Y)
    assert h.cell_selection is None
    assert h.called("set_cell_selection") == [("set_cell_selection", None)]


def test_a_single_click_in_a_margin_band_does_nothing():
    section = replace(SECTION, header=(para("h1", "header text"),))
    h = Harness(section=section)
    ev = h.press(x_at(3), 60.0)  # y < content_top_px → the header band
    assert h.called("set_story") == []  # no story mode on a single click
    assert h.selection is None
    assert not ev.prevented_default  # it returns before the event is claimed


def test_a_double_click_in_a_margin_band_enters_story_mode_and_selects():
    section = replace(SECTION, header=(para("h1", "header text"),))
    h = Harness(section=section)
    h.press(x_at(3), 60.0, detail=2)
    assert h.called("set_story") == [("set_story", BandScope(band="header", page_index=0))]
    # Entering header/footer by double-clicking places a collapsed typing caret
    # without selecting a word (subsequent double-clicks inside the band select words).
    assert h.selection == DocSelection(anchor=pos("h1", 3), focus=pos("h1", 3))


def test_a_double_click_in_an_empty_margin_seeds_the_band_then_enters_it():
    """The zone answers even when the section has none, so the
    press can create the band instead of falling through to the body."""
    h = Harness()  # SECTION carries no header/footer at all
    h.press(x_at(3), 60.0, detail=2)

    # Seeding comes FIRST - without it the caret the next line scopes has no
    # block to land in, which is the silent no-op this dep exists to prevent.
    assert h.called("ensure_band") == [("ensure_band", "header", 0)]
    assert h.called("set_story") == [("set_story", BandScope(band="header", page_index=0))]
    assert h.selection is not None
    assert h.selection.focus.block_id == "header-seed", "the caret never reached the new band"


def test_a_double_click_in_an_empty_footer_margin_seeds_the_footer():
    h = Harness()
    h.press(x_at(3), 1000.0, detail=2)  # y > content_bottom_px → the footer band

    assert h.called("ensure_band") == [("ensure_band", "footer", 0)]
    assert h.called("set_story") == [("set_story", BandScope(band="footer", page_index=0))]
    assert h.selection is not None
    assert h.selection.focus.block_id == "footer-seed"


def test_a_single_click_in_an_empty_margin_still_edits_the_body():
    """An empty margin is still BODY for one click. Swallowing it (as a band
    with a story in it does) put a caret in a band that could never be typed
    into - and, because most of a page sits under its content box, made every
    click below the first line a no-op."""
    h = Harness()
    h.press(x_at(3), 60.0)

    assert h.called("ensure_band") == []  # nothing is created by one click
    assert h.called("set_story") == []  # and story mode never opens
    assert h.selection is not None
    assert h.selection.focus.block_id == "p0", "the caret never reached the body"


def test_a_shift_click_on_an_object_toggles_the_multi_select():
    """a modified press toggles instead of replacing, and returns early - so no
    ``selectObject`` and no caret placement run behind it."""
    h = Harness((para("p0", "hello world"), image()))
    rect = image_rect(h)
    h.press(rect.x + 10, rect.y + 10, shift_key=True)
    assert h.called("toggle_object_selection") == [("toggle_object_selection", "img1")]
    assert h.called("select_object") == []  # the early return skipped /


def test_a_content_control_press_is_consumed_by_the_sdt_layer():
    """True means the control handled the press, so no caret lands."""
    h = Harness()
    h.sdt_result = True
    ev = h.press(x_at(3), BODY_Y)
    assert h.called("on_sdt_press") == [("on_sdt_press", pos("p0", 3))]
    assert ev.prevented_default
    assert h.selection is None  # the controller placed nothing


# ---------------------------------------------------------------------------
# Shape text press - a click on a box line enters the session instead of
# letting the behind cover image (or a plain body caret) take the press.


def cover_image() -> ImageBlock:
    """The full-page behind-text cover sheet: 816x1056 anchored at the page
    origin, so EVERY page point falls inside its rect - only text in front of it
    can keep a click away from it."""
    return ImageBlock(
        id="cover",
        revision=0,
        src="sw-image:cover",
        width_px=816,
        height_px=1056,
        align="center",
        anchor=ImageAnchor(
            behind=True, offset_x_px=0, offset_y_px=0, rel_from_h="page", rel_from_v="page"
        ),
    )


def cover_title_shape() -> ShapeBlock:
    """A BEHIND-text shape carrying the cover title's text box - the body the
    press has to reach instead of the image underneath it."""
    return ShapeBlock(
        id="shp",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=200,
        height_px=80,
        align="left",
        text=ShapeTextBody(blocks=(para("boxp", "in shape"),)),
        anchor=ImageAnchor(
            behind=True, offset_x_px=200, offset_y_px=300, rel_from_h="page", rel_from_v="page"
        ),
    )


def cover_doc() -> tuple[Any, ...]:
    """Body paragraph + cover image + titled shape (the shape fixture)."""
    return (para("p0", "hello world"), cover_image(), cover_title_shape())


def shape_text_point(h: Harness) -> tuple[float, float]:
    """A page point ON the laid-out box's first text line - read off the REAL
    engine tree (never hard-coded), so the press provably runs
    ``hit_test_selectable_object`` / ``shape_text_at`` over engine geometry
    rather than over a stubbed fixture."""
    for page in h.tree.pages:
        for b in page.blocks:
            if b.shape is not None and b.shape.text is not None:
                t = b.shape.text
                inner = t.blocks[0]
                line = inner.lines[0]
                frag = line.fragments[0]
                return (
                    b.x + t.offset_x + inner.x + frag.x + 4.0,
                    b.y + t.offset_y + inner.y + line.y + 4.0,
                )
    raise AssertionError("the harness tree has no shape text box")


def test_a_press_on_a_shape_text_line_enters_the_box_not_the_cover_image():
    """Object hit is None, so the press probes ``shape_text_at`` and - when
    the point IS box text - enters the session at the exact paragraph (the same
    contract a double-click on the shape uses) instead of dropping an object
    selection or letting the behind cover image claim the click. The default dep
    answer is ``None``, so this also pins that the ``bool | None`` return is NOT
    consulted: the press is consumed either way."""
    h = Harness(cover_doc())
    x, y = shape_text_point(h)
    # The REAL geometry runs in the press path (the harness tree is engine-laid):
    # the point is shape text, so the object layer yields NOTHING - that is the
    # guard keeping the full-page cover image from stealing the click.
    assert shape_text_at(h.tree, 0, x, y) == "shp"
    assert hit_test_selectable_object(h.tree, 0, x, y) is None
    h.set_sel("p0", 3)
    ev = h.press(x, y)
    inside = hit_test(h.tree, 0, x, y, ShapeScope(shape="shp", page_index=0))
    assert inside is not None and inside.block_id == "boxp"
    assert h.called("enter_shape_text") == [("enter_shape_text", "shp", inside)]
    assert h.called("select_object") == []  # no object selection was dropped
    # ...and no body caret fell through behind the early return.
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 3))
    assert ev.prevented_default


def test_a_press_on_body_text_keeps_the_old_select_object_none_behavior():
    """The shape press moved nothing else: a click on body text still clears the object
    selection and falls through to the caret - body text already wins over the
    cover image there, and no shape text sits at the point."""
    h = Harness(cover_doc())
    assert shape_text_at(h.tree, 0, x_at(3), BODY_Y) is None
    assert hit_test_selectable_object(h.tree, 0, x_at(3), BODY_Y) is None
    ev = h.press(x_at(3), BODY_Y)
    assert h.called("enter_shape_text") == []
    assert h.called("select_object") == [("select_object", None)]
    # UTF-16: offset 3 - the caret lands where the press hit.
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 3))
    assert ev.prevented_default


def test_a_press_on_the_cover_image_still_selects_the_image():
    """The image layer keeps every point of the cover that is NOT box text: the
    same press, one gap away from the title line, selects ``cover`` as before."""
    h = Harness(cover_doc())
    assert shape_text_at(h.tree, 0, 700.0, 800.0) is None
    assert hit_test_selectable_object(h.tree, 0, 700.0, 800.0).block_id == "cover"
    h.press(700.0, 800.0)
    assert h.called("enter_shape_text") == []
    assert h.called("select_object") == [("select_object", "cover")]


def test_a_false_return_from_enter_shape_text_still_consumes_the_press():
    """A false return from enter shape text still consumes the press."""
    h = Harness(cover_doc())
    h.enter_shape_result = False
    x, y = shape_text_point(h)
    h.set_sel("p0", 3)
    inside = hit_test(h.tree, 0, x, y, ShapeScope(shape="shp", page_index=0))
    assert inside is not None
    ev = h.press(x, y)
    assert h.called("enter_shape_text") == [("enter_shape_text", "shp", inside)]
    assert h.called("select_object") == []
    assert h.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 3))
    assert ev.prevented_default


# ---------------------------------------------------------------------------


def test_a_drag_near_the_viewport_top_scrolls_up_six_pixels_per_frame():
    """The scroll step is ``-ceil((top + 28 - y) / 3)``: top=0, y=10 gives -6."""
    h = Harness()
    h.press(x_at(3), BODY_Y)  # arms the drag session
    h.move(x_at(3), 10.0)  # 10 < viewport top (0) + margin (28)
    # The first tick runs SYNCHRONOUSLY, the rest ride the frames.
    assert h.container.scrolls == [-6.0]
    assert len(h.frames) == 1
    h.run_frames()  # one frame turn → one more scroll step
    assert h.container.scrolls == [-6.0, -6.0]


def test_mouse_up_stops_the_auto_scroll_and_cancels_the_pending_frame():
    h = Harness()
    h.press(x_at(3), BODY_Y)
    h.move(x_at(3), 10.0)
    assert h.container.scrolls == [-6.0]
    h.controller.on_mouse_up()
    assert h.called("cancel_frame")  # autoScrollRaf released
    h.run_frames()
    assert h.container.scrolls == [-6.0]  # no further steps


def test_an_anchored_object_drag_never_moves_inside_a_three_pixel_dead_zone():
    h = Harness((para("p0", "hello world"), image()))
    rect = image_rect(h)
    h.press(rect.x + 10, rect.y + 10)
    assert h.called("select_object")[-1] == ("select_object", "img1")
    h.move(rect.x + 11, rect.y + 10)  # 1px - under the threshold
    assert h.called("apply_object_move") == []  # a plain click stays a select
    h.controller.on_mouse_up()
    assert h.called("apply_object_move") == []  # nothing to commit


def test_an_anchored_object_drag_previews_then_commits_as_one_op():
    h = Harness((para("p0", "hello world"), image()))
    rect = image_rect(h)
    h.press(rect.x + 10, rect.y + 10)
    h.move(rect.x + 20, rect.y + 10)  # dx=10 → base (40, 40) + (10, 0)
    # Mid-move: NO model mutation - the ghost is armed once, then previewed.
    assert h.called("apply_object_move") == []
    assert h.called("begin_object_move_preview") == [
        ("begin_object_move_preview", "img1")
    ]
    assert h.called("preview_object_move") == [
        ("preview_object_move", "img1", 50.0, 40.0)
    ]
    # Further moves re-preview but never re-arm (begin fires exactly once).
    h.move(rect.x + 30, rect.y + 10)
    h.move(rect.x + 40, rect.y + 10)
    assert len(h.called("begin_object_move_preview")) == 1
    assert len(h.called("preview_object_move")) == 3
    h.controller.on_mouse_up()
    # The ghost retires and the whole drag commits as ONE non-transient op.
    assert h.called("apply_object_move") == [
        ("apply_object_move", "img1", 70.0, 40.0, False)
    ]
    assert h.called("end_object_move_preview") == [("end_object_move_preview",)]


def test_grid_snap_rounds_the_absolute_position_half_up():
    """Both components land on exact .5 ties: 148/8 = 18.5 and
    156/8 = 19.5. Both round up (Python's ``round`` would round them to
    even)."""
    h = Harness((para("p0", "hello world"), image()), grid=8.0, snap=True)
    rect = image_rect(h)
    h.press(rect.x + 10, rect.y + 10)
    h.move(rect.x + 22, rect.y + 10)  # base (40, 40) + (12, 0) → 148/8, 156/8
    assert h.called("preview_object_move") == [
        ("preview_object_move", "img1", 56.0, 44.0)
    ]


# ---------------------------------------------------------------------------


def test_a_clean_single_finger_tap_focuses_the_proxy_on_pointer_up():
    h = Harness()
    h.controller.on_pointer_down(PointerEventLike(pointer_type="touch", client_x=100, client_y=100))
    h.controller.on_pointer_up(PointerEventLike(pointer_type="touch", client_x=104, client_y=103))
    assert h.called("focus_proxy") == [("focus_proxy",)]  # within the 10px slop


def test_a_pinch_or_a_drag_never_focuses_the_proxy():
    pinch = Harness()
    down = PointerEventLike(pointer_type="touch", client_x=100, client_y=100)
    pinch.controller.on_pointer_down(down)
    pinch.controller.on_pointer_down(
        PointerEventLike(pointer_type="touch", client_x=140, client_y=100)
    )
    pinch.controller.on_pointer_up(down)
    pinch.controller.on_pointer_up(
        PointerEventLike(pointer_type="touch", client_x=140, client_y=100)
    )
    assert pinch.called("focus_proxy") == []

    drag = Harness()
    drag.controller.on_pointer_down(down)
    drag.controller.on_pointer_up(
        PointerEventLike(pointer_type="touch", client_x=200, client_y=100)
    )
    assert drag.called("focus_proxy") == []  # a finger drag is a scroll


def test_mouse_pointers_are_ignored_by_the_touch_path():
    h = Harness()
    h.controller.on_pointer_down(
        PointerEventLike(pointer_type="mouse", client_x=100, client_y=100)
    )
    h.controller.on_pointer_up(PointerEventLike(pointer_type="mouse", client_x=100, client_y=100))
    assert h.called("focus_proxy") == []  # the mouse path never counts as a tap


def test_a_pointer_cancel_drops_the_tap_without_focusing():
    """still decrements, and the pending tap is discarded only once it hits 0."""
    h = Harness()
    down = PointerEventLike(pointer_type="touch", client_x=100, client_y=100)
    h.controller.on_pointer_down(down)
    h.controller.on_pointer_cancel(down)
    h.controller.on_pointer_up(down)  # the tap state was already cleared
    assert h.called("focus_proxy") == []


# ---------------------------------------------------------------------------


def test_hover_moves_are_coalesced_to_one_probe_pass_per_frame():
    h = Harness()
    h.hover(x_at(3), BODY_Y)
    h.hover(x_at(4), BODY_Y)  # a second move within the same frame
    assert len(h.frames) == 1  # still ONE scheduled probe pass
    h.run_frames()
    assert h.container.cursors == ["text"]  # exactly one processed pass
    assert h.container.cursors[-1] == "text"  # ...on the LATEST event


def test_hover_over_a_link_sets_the_pointer_cursor_and_the_tooltip_once():
    link = Run(text="click here", style=replace(CHAR, link="https://example.com"))
    h = Harness((Paragraph(id="p0", revision=0, runs=(link,), style=PARA),))
    h.hover(120.0, BODY_Y)
    h.run_frames()
    assert h.container.cursor == "pointer"
    assert h.container.titles == ["https://example.com"]
    h.hover(120.0, BODY_Y)  # same target next frame → the title is value-deduped
    h.run_frames()
    assert h.container.cursors[-1] == "pointer"
    assert h.container.titles == ["https://example.com"]  # no redundant write


def test_hover_leave_clears_the_guides_unless_a_drag_is_active():
    h = Harness()
    h.controller.on_hover_leave()
    assert h.called("set_column_guide") == [("set_column_guide", None)]
    assert h.called("set_row_guide") == [("set_row_guide", None)]

    dragging = Harness()
    dragging.press(x_at(3), BODY_Y)  # arms ``drag``
    dragging.controller.on_hover_leave()
    assert dragging.called("set_column_guide") == []  # guides survive a drag


def test_a_hover_while_dragging_is_a_no_op():
    h = Harness()
    h.press(x_at(3), BODY_Y)
    h.hover(x_at(3), BODY_Y)
    h.run_frames()
    assert h.container.cursors == []  # no cursor churn mid-drag


def test_hover_over_an_interactive_decoration_points_and_clears_the_guides():
    h = Harness()
    h.decoration_index = 4
    h.hover(120.0, BODY_Y)
    h.run_frames()
    assert h.container.cursor == "pointer"
    assert h.called("set_column_guide") == [("set_column_guide", None)]
    assert h.called("set_row_guide") == [("set_row_guide", None)]


def test_an_armed_format_painter_copies_over_everything_else():
    h = Harness()
    h.container.armed = True
    h.hover(120.0, BODY_Y)
    h.run_frames()
    assert h.container.cursor == "copy"
    assert h.called("decoration_at") == []  # it returns before any probe


def test_destroy_cancels_the_scheduled_hover_frame():
    h = Harness()
    h.hover(x_at(3), BODY_Y)
    assert len(h.frames) == 1
    h.controller.destroy()
    assert h.called("cancel_frame")
    h.run_frames()
    assert h.container.cursors == []  # the queued pass never ran


# ---------------------------------------------------------------------------


def test_arrow_right_steps_one_utf16_offset_and_clears_nothing():
    h = Harness()
    h.set_sel("p0", 5)  # UTF-16: collapsed caret at offset 5
    h.key("ArrowRight")
    # UTF-16: 5 → 6, anchor follows the focus (no extend).
    assert h.selection == DocSelection(anchor=pos("p0", 6), focus=pos("p0", 6))
    assert h.selection.goal_x is None  # goal_x only survives vertical moves


def test_arrow_right_off_the_block_end_crosses_into_the_next_paragraph():
    h = Harness()
    h.set_sel("p0", 11)  # UTF-16: end of "hello world"
    h.key("ArrowRight")
    assert h.selection.focus == pos("p1", 0)


def test_arrow_left_at_a_paragraph_start_crosses_to_the_previous_paragraph_end():
    h = Harness()
    h.set_sel("p1", 0)
    h.key("ArrowLeft")
    # UTF-16: previous run-text length = 11 ("hello world").
    assert h.selection.focus == pos("p0", 11)


def test_body_arrow_siblings_do_not_scan_the_navigation_tuple(monkeypatch):
    h = Harness()
    controller = h.controller

    def explode():
        raise AssertionError("body arrow movement scanned the 904k navigation tuple")

    monkeypatch.setattr(controller, "_paragraphs", explode)
    assert controller._move_horizontal(pos("p0", 11), 1, False) == pos("p1", 0)
    assert controller._move_horizontal(pos("p1", 0), -1, False) == pos("p0", 11)


def test_ctrl_arrow_steps_whole_words():
    """A Ctrl step is byWord, so ``advanceVisibleStop`` lands on a word.
    boundary rather than one offset over."""
    h = Harness()
    h.set_sel("p0", 0)  # UTF-16: caret before "hello"
    h.key("ArrowRight", ctrl_key=True)
    # UTF-16: 0 → 5 (end of "hello").
    assert h.selection.focus == pos("p0", 5)

    h2 = Harness()
    h2.set_sel("p0", 6)  # UTF-16: caret after "hello "
    h2.key("ArrowLeft", ctrl_key=True)
    # UTF-16: 6 → 0 (start of "world").
    assert h2.selection.focus == pos("p0", 0)


def test_a_plain_arrow_on_a_range_collapses_to_its_edge_without_moving():
    """LTR: the left edge is logical "min", so ArrowLeft → min, ArrowRight → the
    OPPOSITE edge (max)."""
    h = Harness()
    h.set_sel("p0", 3, 9)  # UTF-16: a range 3..9
    h.key("ArrowRight")
    # UTF-16: collapsed onto the RIGHT edge (9), not the left one.
    assert h.selection == DocSelection(anchor=pos("p0", 9), focus=pos("p0", 9))

    h2 = Harness()
    h2.set_sel("p0", 3, 9)
    h2.key("ArrowLeft")
    # UTF-16: collapsed onto the LEFT edge (3).
    assert h2.selection == DocSelection(anchor=pos("p0", 3), focus=pos("p0", 3))


def test_in_an_rtl_paragraph_the_visual_left_edge_is_the_logical_max():
    rtl = replace(PARA, direction="rtl")
    h = Harness((para("r0", "שלום עולם", style=rtl),))
    h.set_sel("r0", 1, 8)  # UTF-16: a range in the RTL paragraph
    h.key("ArrowRight")
    # The visual left edge is "max", so ArrowRight collapses to "min".
    assert h.selection == DocSelection(anchor=pos("r0", 1), focus=pos("r0", 1))


def test_arrow_down_captures_the_goal_x_once_and_reuses_it():
    """The goal column falls back to the caret x, then to 0, and is captured on
    the first press; ``apply_move(..., goal_x)`` writes it back so the next press
    reuses it."""
    h = Harness()
    h.press(x_at(10), 140.0)  # UTF-16: p2 line 0, offset 10 → caret x = 176
    assert h.selection.goal_x is None  # a press never captures a goal column
    h.key("ArrowDown")
    # UTF-16: line 1 starts at offset 78; goal 176 → offset 88.
    assert h.selection.focus == pos("p2", 88)
    first_goal = h.selection.goal_x
    assert first_goal == 176.0  # captured from the focus caret rect
    h.key("ArrowDown")
    # UTF-16: line 2 starts at 156; the REUSED goal → offset 166.
    assert h.selection.focus == pos("p2", 166)
    assert h.selection.goal_x == first_goal


def test_any_horizontal_move_after_a_vertical_move_drops_the_goal_x():
    """Any horizontal move after a vertical move drops the goal x."""
    h = Harness()
    h.press(x_at(10), 140.0)
    h.key("ArrowDown")
    assert h.selection.goal_x == 176.0
    h.key("ArrowRight")  # horizontal step carries no goalX
    # UTF-16: 88 → 89.
    assert h.selection.focus == pos("p2", 89)
    assert h.selection.goal_x is None


def test_home_and_end_snap_to_the_line_edges():
    h = Harness()
    h.set_sel("p2", 88)  # UTF-16: line 1 = offsets 78..156
    h.key("Home")
    assert h.selection.focus == pos("p2", 78)
    h.key("End")
    assert h.selection.focus == pos("p2", 156)


def test_ctrl_home_and_ctrl_end_span_the_whole_document():
    h = Harness()
    h.set_sel("p2", 88)
    h.key("Home", ctrl_key=True)
    assert h.selection.focus == pos("p0", 0)  # UTF-16: document start
    h.key("End", ctrl_key=True)
    assert h.selection.focus == pos("p2", 200)  # UTF-16: document end


def test_ctrl_a_selects_the_whole_document():
    h = Harness()
    ev = h.key("a", ctrl_key=True)
    # UTF-16: p0/0 .. p2/200.
    assert h.selection == DocSelection(anchor=pos("p0", 0), focus=pos("p2", 200))
    assert ev.prevented_default


def test_altgr_ctrl_alt_a_is_not_select_all():
    """Ctrl+Alt, so AltGr+A must type its character instead of selecting."""
    h = Harness()
    ev = h.key("a", ctrl_key=True, alt_key=True)
    assert h.called("set_selection") == []
    assert not ev.prevented_default


def test_escape_clears_the_shape_session_first_then_the_object_then_the_story():
    shape = Harness()
    shape.active_shape_text = "shp1"
    shape.selected_object = "img1"
    ev = shape.key("Escape")
    assert shape.called("exit_shape_text") == [("exit_shape_text", True)]
    assert shape.called("select_object") == []
    assert ev.prevented_default

    obj = Harness()
    obj.selected_object = "img1"
    ev = obj.key("Escape")
    assert obj.called("select_object") == [("select_object", None)]
    assert ev.prevented_default

    story = Harness()
    story.story = BandScope(band="header", page_index=0)
    ev = story.key("Escape")
    assert story.called("set_story") == [("set_story", None)]
    assert ev.prevented_default


def test_delete_and_backspace_with_a_selected_object_delete_it():
    for key_name in ("Delete", "Backspace"):
        h = Harness()
        h.selected_object = "img1"
        ev = h.key(key_name)
        assert h.called("delete_selected_object") == [("delete_selected_object",)]
        assert ev.prevented_default


def test_f6_cycles_into_the_object_layer_and_is_consumed():
    h = Harness()
    h.cycle_result = True
    ev = h.key("F6", shift_key=True)
    assert h.called("cycle_object_focus") == [("cycle_object_focus", True)]
    assert ev.prevented_default


def test_f6_is_ignored_while_a_shape_text_box_is_active():
    h = Harness()
    h.active_shape_text = "shp1"
    h.cycle_result = True
    ev = h.key("F6")
    assert h.called("cycle_object_focus") == []
    assert not ev.prevented_default


def test_enter_enters_the_selected_shapes_text_box():
    h = Harness()
    h.selected_object = "shp1"
    h.enter_selected_result = True
    ev = h.key("Enter")
    assert h.called("enter_selected_shape_text") == [("enter_selected_shape_text",)]
    assert ev.prevented_default


def test_tab_walks_the_objects_before_the_cell_navigation_fallback():
    walking = Harness()
    walking.selected_object = "img1"
    walking.cycle_result = True
    ev = walking.key("Tab")
    assert walking.called("cycle_object_focus") == [("cycle_object_focus", False)]
    assert walking.called("on_tab") == []  # the object walk wins
    assert ev.prevented_default

    cells = Harness()
    cells.tab_result = True
    ev = cells.key("Tab", shift_key=True)
    assert cells.called("on_tab") == [("on_tab", True)]
    assert ev.prevented_default


def test_arrow_nudge_runs_before_the_text_navigation_guard():
    """``if (!sel) return`` because a selected object clears the text selection."""
    h = Harness()
    h.selected_object = "img1"  # selection is None here (the wiring cleared it)
    h.nudge_result = True
    ev = h.key("ArrowDown", shift_key=True)
    assert h.called("nudge_selected_object") == [("nudge_selected_object", 0, 10)]
    assert ev.prevented_default
    assert h.selection is None  # the text selection never moved


def test_a_stale_block_id_reproduces_the_dense_array_index():
    """A block id no paragraph reports makes the dense-array index land on the
    first block; the code range-guards explicitly instead of letting Python
    raise ``IndexError`` or wrap a negative index."""
    h = Harness()
    h.set_sel("zzz", 0)  # a block id that is not in paragraphs()
    h.key("ArrowRight")
    assert h.selection.focus == pos("p0", 0)  # the quirk, preserved


# ---------------------------------------------------------------------------


def test_copy_writes_both_the_html_and_the_plain_text_flavor():
    h = Harness()
    h.set_sel("p0", 3, 9)  # UTF-16: 3..9 of "hello world"
    ev = h.copy_event()
    h.controller.on_copy(ev)
    assert ev.clipboard_data is not None
    assert ev.clipboard_data["text/plain"] == "lo wor"
    assert "<span" in ev.clipboard_data["text/html"]
    assert ev.prevented_default
    assert h.called("on_delete_selection") == []  # copy never deletes


def test_cut_copies_first_and_then_deletes_the_selection():
    h = Harness()
    h.set_sel("p0", 3, 9)  # UTF-16: 3..9
    ev = h.copy_event()
    h.controller.on_cut(ev)
    assert ev.clipboard_data is not None
    assert ev.clipboard_data["text/plain"] == "lo wor"
    assert h.called("on_delete_selection") == [("on_delete_selection",)]


def test_copying_a_collapsed_selection_writes_nothing():
    h = Harness()
    h.set_sel("p0", 3)  # collapsed
    ev = h.copy_event()
    h.controller.on_copy(ev)
    assert ev.clipboard_data == {}
    assert not ev.prevented_default


def test_a_rectangular_cell_selection_serializes_the_grid_ahead_of_the_text():
    table = TableBlock(
        id="t",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="r0c0", blocks=(para("c0", "alpha"),)),
                    TableCell(id="r0c1", blocks=(para("c1", "beta"),)),
                )
            ),
            TableRow(
                cells=(
                    TableCell(id="r1c0", blocks=(para("c2", "gamma"),)),
                    TableCell(id="r1c1", blocks=(para("c3", "delta"),)),
                )
            ),
        ),
    )
    h = Harness((para("p0", "hello world"), table))
    h.cell_selection = CellSelection(
        table_id="t", anchor=CellCoord(row=0, col=0), focus=CellCoord(row=0, col=1)
    )
    h.set_sel("p0", 3, 9)  # a STALE text selection that must lose
    ev = h.copy_event()
    h.controller.on_copy(ev)
    assert ev.clipboard_data is not None
    plain = ev.clipboard_data["text/plain"]
    assert "alpha" in plain and "beta" in plain and "\t" in plain
    assert "lo wor" not in plain
    assert "<table" in ev.clipboard_data["text/html"]
    assert ev.prevented_default


# ---- table grip resize (column/row boundary drag) --------------------------


def _col_hit(**over: object) -> ColumnBoundaryHit:
    base: dict[str, object] = dict(
        table_id="t1",
        boundary_index=0,
        x=200.0,
        table_x=100.0,
        table_width=300.0,
        page_index=0,
        table_y=50.0,
        table_height=60.0,
        col_widths=(150.0, 150.0),
        bidi_visual=False,
    )
    base.update(over)
    return ColumnBoundaryHit(**base)  # type: ignore[arg-type]


def _arm_column(h: Harness, **over: object) -> None:
    hit = _col_hit(**over)
    h.controller._col_drag = _BoundaryDrag(
        hit=hit, start_x=hit.x, start_y=100.0, page_index=0, last_x=hit.x, last_y=100.0
    )


def test_a_column_grip_drag_follows_the_pointer_and_commits_on_release() -> None:
    h = Harness()
    _arm_column(h)
    h.controller.on_mouse_move(h.move(230.0, 100.0))  # +30px right
    guides = h.called("set_column_guide")
    assert guides, "the live guide must preview the drop position"
    preview = guides[-1][1]
    assert preview is not None and preview.x == 230.0
    h.controller.on_mouse_up()
    assert h.called("end_column_drag") == [("end_column_drag", "t1", 230.0)]
    assert h.called("set_column_guide")[-1] == ("set_column_guide", None)


def test_a_column_grip_drag_clamps_both_columns_to_a_minimum() -> None:
    h = Harness()
    _arm_column(h)
    h.controller.on_mouse_move(h.move(600.0, 100.0))  # far past the table edge
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None
    assert preview.x == 400.0 - 12.0  # table_x + grid - _RESIZE_MIN_PX
    h.controller.on_mouse_move(h.move(-500.0, 100.0))  # way past the left edge
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None and preview.x == 100.0 + 12.0  # table_x + min


def test_the_preview_stops_at_the_content_floor_like_the_commit() -> None:
    """The guide may not promise a width the drop would cut back: preview and
    commit run the SAME ``table_col_mins`` floors (longest word + padding)."""
    h = Harness()
    h.controller._deps = replace(
        h.controller._deps, table_col_mins=lambda _tid: (200.0, 50.0)
    )
    _arm_column(h)
    h.controller.on_mouse_move(h.move(-500.0, 100.0))  # far past the left edge
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None and preview.x == 100.0 + 200.0  # floors[0]
    h.controller.on_mouse_move(h.move(600.0, 100.0))  # far past the right edge
    preview = h.called("set_column_guide")[-1][1]
    # grid - max(slack, floors[1]) = 300 - 50
    assert preview is not None and preview.x == 100.0 + 300.0 - 50.0


def test_content_floors_that_already_fill_the_grid_pin_the_preview() -> None:
    """When the two floors exceed the grid the boundary cannot move at all -
    the guide stays on the authored edge instead of squeezing below a floor."""
    h = Harness()
    h.controller._deps = replace(
        h.controller._deps, table_col_mins=lambda _tid: (200.0, 120.0)
    )
    _arm_column(h)
    h.controller.on_mouse_move(h.move(-500.0, 100.0))
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None and preview.x == 200.0  # pinned at hit.x
    h.controller.on_mouse_move(h.move(600.0, 100.0))
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None and preview.x == 200.0  # pinned both ways


def test_a_click_on_a_column_grip_without_a_drag_commits_nothing() -> None:
    h = Harness()
    _arm_column(h)
    h.controller.on_mouse_up()  # release with no move
    assert h.called("end_column_drag") == []
    assert h.called("set_column_guide")[-1] == ("set_column_guide", None)


def test_a_row_grip_drag_follows_the_pointer_and_commits_on_release() -> None:
    h = Harness()
    hit = RowBoundaryHit(
        table_id="t1",
        row_index=1,
        y=180.0,
        row_top=140.0,
        page_index=0,
        table_x=100.0,
        table_width=300.0,
    )
    h.controller._row_drag = _BoundaryDrag(
        hit=hit, start_x=150.0, start_y=hit.y, page_index=0, last_x=150.0, last_y=hit.y
    )
    h.controller.on_mouse_move(h.move(150.0, 205.0))  # +25px down
    guides = h.called("set_row_guide")
    assert guides
    preview = guides[-1][1]
    assert preview is not None and preview.y == 205.0
    h.controller.on_mouse_up()
    assert h.called("end_row_drag") == [("end_row_drag", "t1", 205.0)]


def test_a_grip_drag_arms_only_through_the_press_hit_not_hover() -> None:
    # Hover on a plain paragraph must not arm a resize session.
    h = Harness()
    h.hover(120.0, BODY_Y)
    h.run_frames()
    assert h.controller._col_drag is None and h.controller._row_drag is None


def test_pressing_a_tables_right_border_arms_the_outer_grip() -> None:
    # The table's own RIGHT border is a grip too, and it reports as
    # outer="end" with the sentinel boundary_index=-1 (the interior loop finds
    # no column pair there, so only the outer branch can take the press).
    h = Harness(
        (
            para("p0", "hello world"),
            TableBlock(
                id="tgrip",
                revision=0,
                rows=(
                    TableRow(
                        cells=(TableCell(id="r0c0", blocks=(para("g0", "alpha"),)),)
                    ),
                ),
            ),
        )
    )
    placed = next(b.table for b in h.tree.pages[0].blocks if b.table is not None)
    edge = placed.x + sum(placed.col_widths)
    ev = h.press(edge, placed.y + 5.0)
    assert ev.prevented_default
    armed = h.called("start_column_drag")
    assert armed, "the table's own right border must arm a resize"
    hit = armed[0][1]
    assert hit.outer == "end"
    assert hit.boundary_index == -1
    assert hit.x == edge
    h.controller.on_mouse_move(h.move(edge + 40.0, placed.y + 5.0))
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None and preview.x == edge + 40.0


def test_an_outer_edge_grip_drag_grows_the_grid_and_commits_on_release() -> None:
    h = Harness()
    _arm_column(h, outer="end", boundary_index=-1, x=400.0)  # the table's right edge
    h.controller.on_mouse_move(h.move(460.0, 100.0))  # +60px right
    preview = h.called("set_column_guide")[-1][1]
    assert preview is not None and preview.x == 460.0  # follows the pointer
    h.controller.on_mouse_up()
    assert h.called("end_column_drag") == [("end_column_drag", "t1", 460.0)]
    assert h.called("set_column_guide")[-1] == ("set_column_guide", None)


def test_an_outer_edge_grip_drag_clamps_to_the_page_and_to_the_minimum() -> None:
    h = Harness()
    _arm_column(h, outer="end", boundary_index=-1, x=400.0)
    h.controller.on_mouse_move(h.move(5000.0, 100.0))  # far past the paper edge
    preview = h.called("set_column_guide")[-1][1]
    # page_limit = 816 (SECTION) - 100 (table_x) → the border stops at 816.
    assert preview is not None and preview.x == 816.0
    h.controller.on_mouse_move(h.move(200.0, 100.0))  # drag inward, past the floor
    preview = h.called("set_column_guide")[-1][1]
    # floor = table_x + (300 + 12 - 150) = 262: the column touching the border
    # keeps its grip-sized 12px minimum.
    assert preview is not None and preview.x == 262.0


# ---- table move handle (OOXML's top-left corner icon) -------------------


def _move_doc() -> tuple[Paragraph, TableBlock, Paragraph]:
    """``[intro, table, outro]`` - the block sandwich a handle drag reorders."""
    table = TableBlock(
        id="tmove",
        revision=0,
        rows=(
            TableRow(cells=(TableCell(id="mv0", blocks=(para("m0", "alpha"),)),)),
        ),
    )
    return (para("intro", "hello world"), table, para("outro", "trailing paragraph"))


def _placed(h: Harness) -> Any:
    """The laid-out table of the fixture (one per fixture document)."""
    return next(b.table for b in h.tree.pages[0].blocks if b.table is not None)


def _corner(h: Harness) -> tuple[float, float]:
    """The handle's own pixel: the placed table's top-left corner."""
    placed = _placed(h)
    return (placed.x, placed.y)


def test_pressing_a_tables_corner_handle_arms_a_move_and_places_no_caret() -> None:
    h = Harness(_move_doc())
    x, y = _corner(h)
    ev = h.press(x, y)
    assert ev.prevented_default
    armed = h.controller._table_move
    assert armed is not None and armed.hit.table_id == "tmove"
    assert h.selection is None  # a grab on the handle is never a caret click
    shown = h.called("set_table_move_handle")
    assert shown and shown[-1][1] is not None  # the icon stays parked on the corner
    assert h.called("start_column_drag") == [] and h.called("start_row_drag") == []


def test_a_table_move_drag_rides_the_pointer_and_commits_on_release() -> None:
    h = Harness(_move_doc())
    x, y = _corner(h)
    h.press(x, y)
    h.move(x + 40.0, y + 260.0)
    preview = h.called("set_table_move_handle")[-1][1]
    assert preview is not None
    # the icon follows the pointer, so the preview is where the drop resolves.
    assert (preview.page_index, preview.x, preview.y) == (0, x + 40.0, y + 260.0)
    h.controller.on_mouse_up()
    assert h.called("end_table_move") == [("end_table_move", "tmove", 0, y + 260.0)]
    assert h.called("set_table_move_handle")[-1] == ("set_table_move_handle", None)
    assert h.controller._table_move is None  # the session is gone with it


def test_a_click_on_the_table_move_handle_commits_nothing() -> None:
    h = Harness(_move_doc())
    x, y = _corner(h)
    h.press(x, y)
    h.controller.on_mouse_up()  # release without a single move
    assert h.called("end_table_move") == []
    assert h.called("set_table_move_handle")[-1] == ("set_table_move_handle", None)
    assert h.controller._table_move is None


def test_hovering_a_tables_corner_wears_the_move_cursor_and_leaving_clears_it() -> None:
    h = Harness(_move_doc())
    x, y = _corner(h)
    h.hover(x, y)
    h.run_frames()
    handle = h.called("set_table_move_handle")[-1][1]
    assert handle is not None
    assert (handle.page_index, handle.x, handle.y) == (0, x, y)
    assert h.container.cursor == "move"
    # Off the corner the icon is gone and the pointer falls back to the I-beam.
    h.hover(x + 400.0, y + 400.0)
    h.run_frames()
    assert h.called("set_table_move_handle")[-1] == ("set_table_move_handle", None)
    assert h.container.cursor == "text"


def test_the_corner_handle_survives_a_press_that_never_crosses_a_grip() -> None:
    # ``hit_test_table_move_handle`` reads the corner the grips leave alone:
    # the left border has no column grip and a row grip only reaches bottom
    # edges, so probing the grips first (press order) can never steal it.
    h = Harness(_move_doc())
    x, y = _corner(h)
    assert hit_test_table_move_handle(h.tree, 0, x, y) is not None
    assert hit_test_column_boundary(h.tree, 0, x, y) is None
    assert hit_test_row_boundary(h.tree, 0, x, y) is None
    # A hover in the MIDDLE of the table still parks the icon on the corner:
    # the affordance is the WHOLE table (OOXML keeps the handle findable), not
    # just the one pixel the press grabs - so a user sees the thing to grab.
    placed = _placed(h)
    h.hover(placed.x + placed.width / 2, placed.y + placed.height / 2)
    h.run_frames()
    handle = h.called("set_table_move_handle")[-1][1]
    assert handle is not None
    assert (handle.page_index, handle.x, handle.y) == (0, x, y)
    # ...and it never steals a caret: the PRESS stays corner-quad-only, so a
    # click there still places one (the drag session never armed).
    h.press(placed.x + placed.width / 2, placed.y + placed.height / 2)
    assert h.controller._table_move is None
    assert h.selection is not None


# ---- bottom corner resize (the diagonal drag) ------------------------------


def _corner_doc() -> tuple[Paragraph, TableBlock, Paragraph]:
    """``[intro, table, outro]`` with a 2x3 grid - a corner drag scales BOTH
    axes and previews the interior lines, so this fixture is tall enough that
    the bottom corners sit clear of the top-left move quad."""
    cells = [
        TableCell(id=f"cc{r}{c}", blocks=(para(f"cc{r}{c}", "alpha"),))
        for r in range(3)
        for c in range(2)
    ]
    table = TableBlock(
        id="tcorner",
        revision=0,
        rows=tuple(
            TableRow(cells=(cells[r * 2], cells[r * 2 + 1])) for r in range(3)
        ),
    )
    return (para("intro", "hello world"), table, para("outro", "trailing paragraph"))


def _corner_point(h: Harness, corner: str) -> tuple[float, float]:
    """A point INSIDE the corner square but clear of the 6px grip bands.

    The very corner pixel belongs to the row/column grips (press order keeps
    their pixels), so a corner grab lands 8px in - which is exactly the square
    of territory the corner owns."""
    placed = _placed(h)
    x = placed.x + placed.width - 8.0 if corner == "end" else placed.x + 8.0
    return (x, placed.y + placed.height - 8.0)


def _press_corner(h: Harness, corner: str) -> tuple[float, float]:
    x, y = _corner_point(h, corner)
    h.press(x, y)
    assert h.controller._table_corner is not None
    return (x, y)


def test_pressing_a_tables_bottom_corner_arms_a_resize_and_places_no_caret() -> None:
    h = Harness(_corner_doc())
    x, y = _press_corner(h, "end")
    assert h.selection is None  # a grab on the corner is never a caret click
    assert h.called("start_column_drag") == [] and h.called("start_row_drag") == []
    # The icon parks on the corner with its diagonal cursor, no hover needed.
    placed = _placed(h)
    handle = h.called("set_table_move_handle")[-1][1]
    assert handle is not None
    assert (handle.x, handle.y) == (placed.x + placed.width, placed.y + placed.height)
    assert handle.cursor == "nwse-resize"
    assert handle.ghost is not None  # the table itself is previewed at rest


def test_a_bottom_corner_drag_previews_the_resized_ghost_and_commits_on_release() -> None:
    h = Harness(_corner_doc())
    x, y = _press_corner(h, "end")
    placed = _placed(h)
    h.move(x + 60.0, y + 30.0)  # +60px wider, +30px taller
    preview = h.called("set_table_move_handle")[-1][1]
    assert preview is not None and preview.cursor == "nwse-resize"
    ghost = preview.ghost
    assert ghost is not None
    # The ghost is the TABLE at its new size, still anchored at its top-left.
    assert (ghost.x, ghost.y) == (placed.x, placed.y)
    assert ghost.width == placed.width + 60.0
    assert ghost.height == placed.height + 30.0
    # The grid scales WITH the box: the one interior column line lands at the
    # same FRACTION of the new width, every row bottom at its scaled height.
    assert ghost.col_lines == pytest.approx(
        (placed.x + (placed.width + 60.0) / 2.0,)
    )
    step = (placed.height + 30.0) / 3.0
    assert ghost.row_lines == pytest.approx(
        tuple(placed.y + step * (i + 1) for i in range(3))
    )
    # The icon stays parked on the corner being dragged (not riding the
    # pointer - the ghost shows where the table goes instead).
    assert (preview.x, preview.y) == (placed.x + placed.width, placed.y + placed.height)
    h.controller.on_mouse_up()
    assert h.called("end_table_corner") == [
        (
            "end_table_corner",
            "tcorner",
            "end",
            round(x, 3),
            round(y, 3),
            round(x + 60.0, 3),
            round(y + 30.0, 3),
        )
    ]
    assert h.called("set_table_move_handle")[-1] == ("set_table_move_handle", None)
    assert h.controller._table_corner is None


def test_the_start_corner_previews_height_only() -> None:
    # The bottom-LEFT corner resizes HEIGHT only: the grid is anchored at the
    # table's left edge, so widening from there would move the left edge.
    h = Harness(_corner_doc())
    x, y = _press_corner(h, "start")
    placed = _placed(h)
    handle = h.called("set_table_move_handle")[-1][1]
    assert handle is not None and handle.cursor == "nesw-resize"
    h.move(x + 60.0, y + 30.0)
    ghost = h.called("set_table_move_handle")[-1][1].ghost
    assert ghost is not None
    assert ghost.width == placed.width  # the box never grows sideways
    assert ghost.height == placed.height + 30.0


def test_a_click_on_a_bottom_corner_commits_nothing() -> None:
    h = Harness(_corner_doc())
    _press_corner(h, "end")
    h.controller.on_mouse_up()  # release without a single move
    assert h.called("end_table_corner") == []
    assert h.called("set_table_move_handle")[-1] == ("set_table_move_handle", None)
    assert h.controller._table_corner is None


def test_the_corner_drag_stops_at_the_page_bottom_and_never_below_the_minimum() -> None:
    h = Harness(_corner_doc())
    _press_corner(h, "end")
    placed = _placed(h)
    h.move(0.0, 100000.0)  # far past the paper edge
    ghost = h.called("set_table_move_handle")[-1][1].ghost
    assert ghost is not None
    # page_height 1056 (SECTION) - the table's top: the box fills the paper.
    assert ghost.height == 1056.0 - placed.y
    h.move(0.0, -100000.0)  # dragged far above the corner
    ghost = h.called("set_table_move_handle")[-1][1].ghost
    assert ghost is not None
    assert ghost.height == 12.0  # the grip minimum, never a collapsed table


def test_the_corner_drag_grid_stops_at_the_page_edge() -> None:
    h = Harness(_corner_doc())
    x, y = _press_corner(h, "end")
    placed = _placed(h)
    h.move(100000.0, y)  # far past the right paper edge
    ghost = h.called("set_table_move_handle")[-1][1].ghost
    assert ghost is not None
    # page_width 816 (SECTION) - the table's left: the border stops at paper.
    assert ghost.width == 816.0 - placed.x


def test_a_hover_on_a_bottom_corner_wears_the_diagonal_cursor_and_clears() -> None:
    h = Harness(_corner_doc())
    placed = _placed(h)
    corner = (placed.x + placed.width, placed.y + placed.height)
    x, y = _corner_point(h, "end")
    h.hover(x, y)
    h.run_frames()
    handle = h.called("set_table_move_handle")[-1][1]
    assert handle is not None and handle.cursor == "nwse-resize"
    # The icon parks on the CORNER POINT (not the pointer), like the move one.
    assert (handle.x, handle.y) == corner
    assert h.container.cursor == "nwse-resize"
    # Off the corner and off the table the icon is gone and the I-beam backs.
    h.hover(x + 900.0, y + 900.0)
    h.run_frames()
    assert h.called("set_table_move_handle")[-1] == ("set_table_move_handle", None)
    assert h.container.cursor == "text"


def test_the_start_corner_hover_wears_the_other_diagonal() -> None:
    h = Harness(_corner_doc())
    x, y = _corner_point(h, "start")
    h.hover(x, y)
    h.run_frames()
    assert h.container.cursor == "nesw-resize"


def test_a_hover_over_cell_text_keeps_the_ibeam_despite_the_visible_handle() -> None:
    # The affordance parks the icon anywhere over the table, but the move
    # CURSOR is the corner quad alone: cell text keeps its I-beam even though
    # the handle is visible there (the press stays quad-only too).
    h = Harness(_corner_doc())
    placed = _placed(h)
    # Middle of the first CELL, clear of the interior column line (which is
    # the column-resize grip band, not cell text).
    cx, cy = placed.x + placed.width / 4, placed.y + placed.height / 2
    h.hover(cx, cy)
    h.run_frames()
    handle = h.called("set_table_move_handle")[-1][1]
    assert handle is not None  # visible...
    assert handle.cursor == "move"  # ...and the quad's own cursor name
    # ...but the controller hands the POINTER the I-beam: only the corner
    # quad wears "move", so a cell stays text-editable under the icon.
    assert h.container.cursor == "text"


def test_the_corner_grips_first_press_order_keeps_the_border_grips_their_pixels() -> None:
    # Press order is column -> row -> move handle -> corner: a grip band and
    # the corner square overlap near the very corner, and the grips - which
    # the user has been able to grab all along - keep the pixels they owned.
    h = Harness(_corner_doc())
    placed = _placed(h)
    # A point inside the last row's bottom grip band (6px below the edge):
    # the ROW grip takes it, never the corner below it.
    on_band = (placed.x + placed.width - 8.0, placed.y + placed.height + 3.0)
    h.press(*on_band)
    assert h.controller._row_drag is not None
    assert h.controller._table_corner is None
    # A point 8px INSIDE the corner (clear of the 6px border band): the corner.
    inside = (placed.x + placed.width - 8.0, placed.y + placed.height - 8.0)
    h2 = Harness(_corner_doc())
    h2.press(*inside)
    assert h2.controller._table_corner is not None
    assert h2.controller._col_drag is None and h2.controller._row_drag is None
