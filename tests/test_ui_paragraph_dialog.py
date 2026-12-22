# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.paragraph_dialog - the Paragraph dialog.

- ``EDGES`` / ``EDGE_LABEL`` / ``STYLES`` (verbatim tables) - the native palette replaces the
old stylesheet (no stylesheet ships) - ``border_line_style`` (double / dashed / dotted /
fall-through solid) - ``to_hex_color`` (``#rrggbb`` / ``#rgb`` else ``#000000``) - border-spec
seeding from the first edge present - width field guard + live preview refresh - the five
per-edge toggles - Fill toggle + the ORIGINAL shading string kept until edited - line-spacing
rule with one field reinterpreted per rule - the five paragraph flags - OK builds ONE
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QGroupBox, QWidget

from solidwriting.model.document import CellBorder, ParaBorders
from solidwriting.ui.paragraph_dialog import (
    EDGE_LABEL,
    EDGES,
    STYLES,
    ParagraphDialogCallbacks,
    ParagraphDialogHandle,
    ParagraphDialogInit,
    border_line_style,
    show_paragraph_dialog,
    to_hex_color,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


def _init(**overrides: object) -> ParagraphDialogInit:
    values: dict[str, object] = {
        "borders": None,
        "shading": None,
        "contextual_spacing": False,
        "line_rule": "auto",
        "line_height": 1.15,
        "line_height_px": 16.0,
        "widow_control": True,
        "text_alignment": "baseline",
        "mirror_indents": False,
        "suppress_line_numbers": False,
        "adjust_right_ind": False,
    }
    values.update(overrides)
    return ParagraphDialogInit(**values)  # type: ignore[arg-type]


def _open(
    init: ParagraphDialogInit | None = None,
) -> tuple[ParagraphDialogHandle, list[dict[str, Any]]]:
    """Show the dialog and capture the single ``cb.apply`` patch."""
    patches: list[dict[str, Any]] = []
    handle = show_paragraph_dialog(
        init or _init(), ParagraphDialogCallbacks(apply=patches.append)
    )
    return handle, patches


def test_the_paragraph_dialog_wears_no_stylesheet_and_paints_from_the_theme_palette() -> None:
    """No stylesheet at all; the inactive sheet's hexes ride palette roles.

    Both themes are probed on the same roles the old sheet spelled out:
    the modal ground, the section-frame chrome, the field ground/ink/border,
    the two foot buttons (regular + primary) and the live border preview's
    spec. NATIVE TITLE BAR: the head ground + title ink probes are inactive
    with the head row (``head``/``title_el``/``close_btn`` are None).
    """
    for theme, ground in (
        ("light", "#f7f7f5"),
        ("dark", "#1e1f22"),
    ):
        handle = show_paragraph_dialog(
            _init(), ParagraphDialogCallbacks(apply=lambda _p: None), theme=theme
        )
        assert handle.dialog.styleSheet() == "", f"{theme}: dialog wears a sheet"
        assert _hex(handle.dialog, QPalette.ColorRole.Window) == ground
        assert handle.shell.head is None, f"{theme}: retired head is back"
        assert handle.shell.title_el is None, f"{theme}: retired title is back"
        assert handle.shell.close_btn is None, f"{theme}: retired in-dialog × is back"
        assert handle.dialog.windowTitle() == "Paragraph"
        section_text, section_border = (
            ("#52525b", "#d4d4d8") if theme == "light" else ("#b0b7c3", "#3c4049")
        )
        groups = handle.dialog.findChildren(QGroupBox)
        assert groups, "no section frames found"
        for group in groups:
            assert group.styleSheet() == "", f"{theme}: a section wears a sheet"
            assert _hex(group, QPalette.ColorRole.WindowText) == section_text
            assert _hex(group, QPalette.ColorRole.Light) == section_border
            assert _hex(group, QPalette.ColorRole.Dark) == section_border
        field_fill, field_text, field_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        for widget in (handle.width_in, handle.mult_in, handle.px_in):
            assert _hex(widget, QPalette.ColorRole.Base) == field_fill
            assert _hex(widget, QPalette.ColorRole.Text) == field_text
            assert _hex(widget, QPalette.ColorRole.Light) == field_border
        btn_fill, btn_text = (
            ("#ffffff", "#18181b") if theme == "light" else ("#30333b", "#dfe1e5")
        )
        assert _hex(handle.cancel, QPalette.ColorRole.Button) == btn_fill
        assert _hex(handle.cancel, QPalette.ColorRole.ButtonText) == btn_text
        primary_fill = "#1d4ed8" if theme == "light" else "#548af7"
        primary_text = "#ffffff" if theme == "light" else "#0b1220"
        assert _hex(handle.ok, QPalette.ColorRole.Button) == primary_fill
        assert _hex(handle.ok, QPalette.ColorRole.ButtonText) == primary_text
        assert handle.preview_box.border_spec == "1px solid #000000"
        handle.close()


def test_paragraph_dialog_keeps_authored_border_clearance() -> None:
    handle, patches = _open(
        _init(
            borders=ParaBorders(
                top=CellBorder("#000000", 1.0, space_px=0.0),
                bottom=CellBorder("#000000", 1.0, space_px=8.0),
            )
        )
    )
    handle.ok.click()
    borders = patches[0]["borders"]
    assert borders.top.space_px == 0.0
    assert borders.bottom.space_px == 8.0


def test_paragraph_dialog_new_border_keeps_editor_clearance() -> None:
    handle, patches = _open()
    handle.edge_boxes["top"].setChecked(True)
    handle.ok.click()
    assert patches[0]["borders"].top.space_px == 4.0


def test_edges_edge_label_and_styles_are_verbatim() -> None:
    """Tables copied verbatim, order included."""
    assert list(EDGES) == [
        "top",
        "right",
        "bottom",
        "left",
        "between",
    ]
    assert EDGE_LABEL["between"] == "Between"
    assert list(STYLES) == ["single", "double", "dashed", "dotted"]


def test_to_hex_color_matches_the_expected_regexes_including_untrimmed_input() -> None:
    """``^#…$`` matched UNTRIMMED, else ``#000000``."""
    assert to_hex_color("#AABBCC") == "#aabbcc"  # lowercases
    assert to_hex_color("#abcdef") == "#abcdef"
    assert to_hex_color("#abc") == "#aabbcc"  # expands + lowercases
    assert to_hex_color("#ABC") == "#aabbcc"

    assert to_hex_color(" #abc ") == "#000000"
    assert to_hex_color(" #abcdef") == "#000000"
    assert to_hex_color("#12345") == "#000000"  # wrong digit count
    assert to_hex_color("red") == "#000000"  # named colour the picker can't hold
    assert to_hex_color("rgb(1,2,3)") == "#000000"


def test_border_line_style_matches_the_style_branches() -> None:
    """The four branches, ``single`` falls to ``solid``."""
    assert border_line_style("double") == "double"
    assert border_line_style("dashed") == "dashed"
    assert border_line_style("dotted") == "dotted"
    assert border_line_style("single") == "solid"


def test_the_border_spec_seeds_from_the_first_edge_present() -> None:
    """Seed from the first edge present: top, right, bottom, left, then between."""
    handle, _patches = _open(
        _init(
            borders=ParaBorders(
                right=CellBorder(color="#FF00AA", width_px=2.5, style="dashed"),
            )
        )
    )
    assert handle.color_btn.value() == "#ff00aa"  # seeded through to_hex_color
    assert handle.width_in.text() == "2.5"  # inches, no trailing zeros
    assert handle.style_sel.currentData() == "dashed"  
    assert {e: box.isChecked() for e, box in handle.edge_boxes.items()} == {
        "top": False,
        "right": True,  # border flag
        "bottom": False,
        "left": False,
        "between": False,
    }
    handle.close()

    # "between" is the last candidate in the fallback chain.
    between_only, _ = _open(_init(borders=ParaBorders(between=CellBorder("#00ff00", 3.0))))
    assert between_only.color_btn.value() == "#00ff00"
    assert between_only.width_in.text() == "3"  # whole number, no trailing .0
    assert between_only.style_sel.currentData() == "single"  # default style is single
    between_only.close()

    # …and no borders at all is the documented 1px black single line.
    bare, _ = _open()
    assert bare.color_btn.value() == "#000000"
    assert bare.width_in.text() == "1"
    assert bare.style_sel.currentData() == "single"
    assert all(not box.isChecked() for box in bare.edge_boxes.values())
    bare.close()


def test_every_flag_seeds_from_the_init_state_and_the_structure_matches_the_reference() -> None:
    """Sections + seeded flags."""
    handle, _patches = _open(
        _init(
            contextual_spacing=True,
            widow_control=False,
            mirror_indents=True,
            suppress_line_numbers=True,
            adjust_right_ind=False,
            text_alignment="center",
            line_rule="atLeast",
            line_height=1.5,
            line_height_px=20.4,
        )
    )
    assert {k: box.isChecked() for k, box in handle.flags.items()} == {
        "contextual_spacing": True,
        "widow_control": False,  
        "mirror_indents": True,
        "suppress_line_numbers": True,
        "adjust_right_ind": False,
    }
    assert handle.va_sel.currentData() == "center"  
    assert handle.rule_sel.currentData() == "atLeast"  
    assert handle.mult_in.text() == "1.5"  # line height, defaulted to 1
    assert handle.px_in.text() == "20"  # half-up rounding of 20.4 (half away from −inf)
    # / / - three sections in the body; - two buttons.
    assert handle.shell.body_layout.count() == 3
    assert handle.shell.foot_layout.count() == 3  # spacer + Cancel + OK
    assert handle.cancel.text() == "Cancel"
    assert handle.ok.text() == "OK"
    handle.close()


def test_the_line_spacing_rule_swaps_the_two_numeric_fields() -> None:
    """``syncRuleInputs``."""
    handle, _patches = _open(_init(line_rule="auto"))
    assert handle.mult_lab.isVisible() is True
    assert handle.px_lab.isVisible() is False

    handle.rule_sel.setCurrentIndex(handle.rule_sel.findData("exact"))
    assert handle.mult_lab.isVisible() is False
    assert handle.px_lab.isVisible() is True

    handle.rule_sel.setCurrentIndex(handle.rule_sel.findData("atLeast"))
    assert handle.mult_lab.isVisible() is False
    assert handle.px_lab.isVisible() is True

    handle.rule_sel.setCurrentIndex(handle.rule_sel.findData("auto"))
    assert handle.mult_lab.isVisible() is True
    assert handle.px_lab.isVisible() is False
    handle.close()


def test_ok_builds_one_patch_with_the_full_paragraph_state() -> None:
    """Every key of ``Partial<ParaStyle>`` is written."""
    handle, patches = _open(
        _init(
            borders=ParaBorders(right=CellBorder(color="#FF00AA", width_px=2.5, style="dashed")),
            shading="rgb(1,2,3)",
            contextual_spacing=True,
            line_rule="exact",
            line_height_px=20.4,
            widow_control=False,
            text_alignment="center",
            mirror_indents=True,
            suppress_line_numbers=True,
            adjust_right_ind=True,
        )
    )
    handle.edge_boxes["top"].setChecked(True)  # - top joins right
    handle.color_btn.set_value("#123456")  # - the swatch edits the live spec
    handle.fill_toggle.setChecked(True)  
    handle.ok.click()

    assert len(patches) == 1
    patch = patches[0]
    border = CellBorder(color="#123456", width_px=2.5, style="dashed")
    borders = patch["borders"]
    assert isinstance(borders, ParaBorders)
    assert borders.top == border  # the shared spec, style kept (≠ "single")
    assert borders.right == border
    assert borders.bottom is None  # unchecked edges are simply absent from the object
    assert borders.left is None
    assert borders.between is None
    # - the ORIGINAL ``rgb(...)`` shading survives an untouched swatch.
    assert patch["shading"] == "rgb(1,2,3)"
    assert patch["contextual_spacing"] is True  
    assert patch["widow_control"] is False  
    assert patch["mirror_indents"] is True  
    assert patch["suppress_line_numbers"] is True  
    assert patch["adjust_right_ind"] is True  
    assert patch["text_alignment"] == "center"  
    # - a fixed rule writes line_rule + line_height_px only.
    assert patch["line_rule"] == "exact"
    assert patch["line_height_px"] == 20.0
    assert "line_height" not in patch  # the auto branch is the only writer
    assert not has_open_surface()  # - ``cb.apply`` then ``handle.close``
    _drain()


def test_ok_clears_the_fixed_line_rule_when_the_rule_is_auto() -> None:
    """Ok clears the fixed line rule when the rule is auto."""
    handle, patches = _open(_init(line_rule="auto", line_height=1.15, line_height_px=16.0))
    handle.ok.click()
    patch = patches[0]
    assert patch["line_height"] == 1.15  # - the multiplier is finite and > 0
    assert patch["line_rule"] is None  # explicit-None clears the field
    assert patch["line_height_px"] is None
    assert patch["borders"] is None  # no edge ticked ⇒ clears
    assert patch["shading"] is None  # Fill unticked ⇒ clears
    assert not has_open_surface()
    _drain()

    # A blank multiplier skips the key.
    blank, blank_patches = _open(_init(line_rule="auto"))
    blank.mult_in.setText("")
    blank.ok.click()
    assert "line_height" not in blank_patches[0]
    assert blank_patches[0]["line_rule"] is None
    _drain()


def test_the_width_field_rejects_non_positive_entries_and_renormalizes() -> None:
    """Accept finite ``> 0``, then rewrite the field."""
    handle, _patches = _open()
    assert handle.preview_box.border_spec == "1px solid #000000"  

    handle.width_in.setText("0")  # ``v > 0`` fails ⇒ state untouched
    assert handle.width_in.text() == "0"  # the field still shows the raw entry
    assert handle.preview_box.border_spec == "1px solid #000000"
    handle.width_in.editingFinished.emit()  # - normalize back
    assert handle.width_in.text() == "1"

    handle.width_in.setText("3.5")
    assert handle.preview_box.border_spec == "3.5px solid #000000"

    handle.width_in.setText("abc")  # non-numeric text is not a number
    handle.width_in.editingFinished.emit()
    assert handle.width_in.text() == "3.5"
    handle.close()


def test_fill_checked_without_shading_falls_back_to_the_swatch_hex() -> None:
    """The fill swatch falls back to the shading colour when none is set."""
    handle, patches = _open()
    assert handle.fill_toggle.isChecked() is False  # the initial shading is not None
    assert handle.fill_btn.value() == "#ffff00"  # the initial shading, then yellow

    handle.fill_toggle.setChecked(True)
    handle.ok.click()
    assert patches[0]["shading"] == "#ffff00"  # the untouched swatch supplies the fill
    _drain()

    edited, edited_patches = _open()
    edited.fill_toggle.setChecked(True)
    edited.fill_btn.set_value("#123456")  # - editing the swatch overwrites the state
    edited.ok.click()
    assert edited_patches[0]["shading"] == "#123456"
    _drain()

    off, off_patches = _open(_init(shading="#ff0000"))
    assert off.fill_toggle.isChecked() is True
    off.fill_toggle.setChecked(False)
    off.ok.click()
    assert off_patches[0]["shading"] is None  # - unticked ⇒ clear
    _drain()


def test_cancel_closes_without_applying() -> None:
    """Cancel closes without applying."""
    handle, patches = _open()
    handle.cancel.click()
    assert patches == []
    assert not has_open_surface()


def test_the_handle_is_frozen_and_exposes_the_shell() -> None:
    """``{close}`` plus the live widgets."""
    handle, _patches = _open()
    assert dataclasses.is_dataclass(ParagraphDialogHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.ok = handle.ok  # type: ignore[misc]
    assert handle.dialog is handle.shell.dialog
    handle.close()
