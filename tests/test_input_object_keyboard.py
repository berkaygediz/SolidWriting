# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for object keyboard routing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from solidwriting.input.keymap import KeyEventLike
from solidwriting.input.selection_controller import (
    SelectionControllerDeps,
    ViewportRect,
    create_selection_controller,
)
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import Document, PageMargins, SectionProps

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

EMPTY_TREE = LayoutTree(
    pages=(),
    page_width_px=816,
    page_height_px=1056,
    margin_px=SECTION.margin_px,
)

EMPTY_DOC = Document(section=SECTION, blocks=())


class _Container:
    """Tests for Container."""

    def __init__(self) -> None:
        self.cursor = "text"
        self.title = ""

    def viewport_rect(self) -> ViewportRect:
        return ViewportRect(top=0.0, bottom=400.0)

    def scroll_by(self, dy: float) -> None:
        pass

    def set_cursor(self, cursor: str) -> None:
        self.cursor = cursor

    def get_title(self) -> str:
        return self.title

    def set_title(self, title: str) -> None:
        self.title = title

    def is_painter_armed(self) -> bool:
        return False


class _Spy:

    def __init__(self, result: bool) -> None:
        self.result = result
        self.calls: list[tuple[Any, ...]] = []

    def __call__(self, *args: Any) -> bool:
        self.calls.append(args)
        return self.result


class Kit:
    """
    plus the three object-layer spies."""

    def __init__(self, **over: Callable[..., Any]) -> None:
        self.cycle = _Spy(True)  # a stub returning true
        self.nudge = _Spy(True)  # a stub returning true
        self.tab = _Spy(False)  # a stub returning false
        deps = SelectionControllerDeps(
            container=_Container(),
            get_tree=lambda: EMPTY_TREE,
            get_doc=lambda: EMPTY_DOC,
            get_selection=lambda: None,
            set_selection=lambda sel: None,
            get_cell_selection=lambda: None,
            set_cell_selection=lambda sel: None,
            client_to_page=lambda cx, cy: None,
            get_grid_spacing=lambda: 0.0,
            is_snap_to_grid=lambda: False,
            focus_proxy=lambda: None,
            on_delete_selection=lambda: None,
            get_story=lambda: None,
            set_story=lambda story: None,
            ensure_band=lambda band, page_index: None,
            decoration_at=lambda cx, cy: None,
            on_decoration_click=lambda cx, cy: False,
            select_object=lambda oid: None,
            toggle_object_selection=lambda oid: None,
            has_selected_object=lambda: False,  # default
            cycle_object_focus=self.cycle,
            nudge_selected_object=self.nudge,
            delete_selected_object=lambda: None,
            start_column_drag=lambda hit, ev: None,
            set_column_guide=lambda guide: None,
            start_row_drag=lambda hit, ev: None,
            set_row_guide=lambda guide: None,
            apply_object_move=lambda oid, x, y, transient: None,
            lift_inline_object=lambda oid, x, y: None,
            on_tab=self.tab,
            jump_to_block=lambda target: None,
            on_anchor_jump=lambda target, block_id: None,
            on_sdt_press=lambda p: False,
            get_active_shape_text=lambda: None,
            get_shape_scope=lambda: None,
            get_shape_text_paragraphs=lambda sid: (),
            shape_text_rect=lambda sid: None,
            shape_has_text=lambda sid: False,
            enter_shape_text=lambda sid, p: None,
            exit_shape_text=lambda pop: None,
            enter_selected_shape_text=lambda: False,
            start_shape_text=lambda sid: False,
            open_url=lambda href: None,
            schedule_frame=lambda cb: None,
            cancel_frame=lambda token: None,
        )
        #: ``...over`` spreads last (only two overrides are ever used).
        if over:
            deps = replace(deps, **over)
        self.controller = create_selection_controller(deps)

    def key(self, key: str, **mods: Any) -> KeyEventLike:
        ev = KeyEventLike(key=key, **mods)
        self.controller.on_key_down(ev)
        return ev

    def kev(self, key: str, code: str, **mods: Any) -> KeyEventLike:
        ev = KeyEventLike(key=key, code=code, **mods)
        self.controller.on_key_down(ev)
        return ev




def test_f6_enters_the_object_cycle_forward_shift_f6_backward():
    """
    "F6 enters the object cycle forward; Shift+F6 backward"
    """
    # SIBLING: test_input_selection_controller.py::
    # test_f6_cycles_into_the_object_layer_and_is_consumed - same branch over a

    k = Kit()
    f6 = k.key("F6")
    assert k.cycle.calls == [(False,)]
    assert f6.prevented_default

    sf6 = k.key("F6", shift_key=True)
    assert k.cycle.calls[-1] == (True,)
    assert sf6.prevented_default


def test_f6_does_not_fire_while_editing_a_shape_s_text_box():
    # SIBLING: test_input_selection_controller.py::
    # test_f6_is_ignored_while_a_shape_text_box_is_active.
    k = Kit(get_active_shape_text=lambda: "shp1")
    f6 = k.key("F6")
    assert k.cycle.calls == []
    assert not f6.prevented_default


def test_tab_shift_tab_cycle_objects_when_one_is_selected_not_cell_nav():
    """
    "Tab / Shift+Tab cycle objects when one is selected (not cell nav)"
    """
    # SIBLING: test_input_selection_controller.py::
    # test_tab_walks_the_objects_before_the_cell_navigation_fallback.
    k = Kit(has_selected_object=lambda: True)
    tab = k.key("Tab")
    assert k.cycle.calls == [(False,)]
    assert k.tab.calls == []
    assert tab.prevented_default

    k.key("Tab", shift_key=True)
    assert k.cycle.calls[-1] == (True,)


def test_tab_falls_through_to_cell_navigation_when_no_object_is_selected():
    """
    "Tab falls through to cell navigation when no object is selected"
    """
    # SIBLING: the ``cells`` half of
    # test_tab_walks_the_objects_before_the_cell_navigation_fallback.
    k = Kit(has_selected_object=lambda: False)
    k.key("Tab")
    assert k.cycle.calls == []
    assert k.tab.calls == [(False,)]


def test_arrows_nudge_a_selected_object_by_1px_10px_with_shift():
    """
    "arrows nudge a selected object by 1px, 10px with Shift"
    """
    # SIBLING: test_input_selection_controller.py::
    # test_arrow_nudge_runs_before_the_text_navigation_guard (Shift+ArrowDown).
    k = Kit(has_selected_object=lambda: True)
    k.key("ArrowRight")
    assert k.nudge.calls[-1] == (1, 0)
    k.key("ArrowLeft")
    assert k.nudge.calls[-1] == (-1, 0)
    k.key("ArrowUp", shift_key=True)
    assert k.nudge.calls[-1] == (0, -10)
    k.key("ArrowDown", shift_key=True)
    assert k.nudge.calls[-1] == (0, 10)


def test_arrows_do_not_nudge_when_no_object_is_selected():
    k = Kit(has_selected_object=lambda: False)
    k.key("ArrowRight")
    assert k.nudge.calls == []


def test_ctrl_arrow_does_not_nudge_an_object_leaves_word_navigation_alone():
    """
    "Ctrl+Arrow does not nudge an object (leaves word navigation alone)"
    """
    k = Kit(has_selected_object=lambda: True)
    k.key("ArrowRight", ctrl_key=True)
    assert k.nudge.calls == []




def test_enters_the_select_all_branch_when_the_physical_a_emits_cyrillic_ef():
    """
    "enters the select-all branch when the physical A emits 'ф' (Cyrillic)"
    """
    # SIBLING (reported): test_commands_chords.py::
    # test_matches_ctrl_a_when_the_physical_a_emits (the matcher alone) and
    # test_input_selection_controller.py::test_ctrl_a_selects_the_whole_document
    # (the branch over a real tree, where set_selection does fire).
    k = Kit()
    e = k.kev("ф", "KeyA", ctrl_key=True)
    assert e.prevented_default


def test_still_works_for_a_plain_latin_ctrl_a():
    # SIBLING: test_input_selection_controller.py::
    # test_ctrl_a_selects_the_whole_document.
    k = Kit()
    e = k.kev("a", "KeyA", ctrl_key=True)
    assert e.prevented_default


def test_ignores_a_cyrillic_ctrl_chord_on_a_different_physical_key():
    """
    "ignores a Cyrillic Ctrl-chord on a different physical key"
    """
    # SIBLING (reported): test_commands_chords.py::
    # test_does_not_match_when_the_physical_key_is_wrong_on_a_non_latin_layout.
    k = Kit()
    e = k.kev("ф", "KeyS", ctrl_key=True)  # not the physical A position
    assert not e.prevented_default


def test_leaves_altgr_a_alone_so_polish_a_can_be_typed():
    # SIBLING (reported): test_input_selection_controller.py::
    # test_altgr_ctrl_alt_a_is_not_select_all (same guard, real tree) and
    # test_input_keymap.py's two AltGr its (the keymap path).
    # Windows reports AltGr as Ctrl+Alt, so without an altKey guard the physical-code
    # match above would read AltGr+A ('ą' on a Polish layout) as select-all and eat
    # the character.
    k = Kit()
    e = k.kev("ą", "KeyA", ctrl_key=True, alt_key=True)
    assert not e.prevented_default
