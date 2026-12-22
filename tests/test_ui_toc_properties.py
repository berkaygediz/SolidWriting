# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
r"""Tests for solidwriting.ui.toc_properties - the TOC field options modal.

- ``TocPropertiesOptions`` / ``TocPropertiesHandle`` - ``checkbox(label, checked)`` - the four
field blocks (\o range, \u/\h/\z flags, \p separator, the live instruction preview) -
Cancel/Apply foot - ``read`` - 1..9 clamp, ``to >= from``, preserved \t/\n, empty \p -
``refresh`` - dim + disable, the inline instruction builder - Cancel closes, Apply calls
``onApply(read())`` then closes
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QWidget

from solidwriting.model.toc import LevelRange, TocSwitches
from solidwriting.ui.surface_manager import close_top_surface
from solidwriting.ui.toc_properties import (
    TocPropertiesHandle,
    TocPropertiesOptions,
    show_toc_properties,
)


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


def _initial() -> TocSwitches:
    """a fully-populated ``initial`` (every switch the modal shows)."""
    return TocSwitches(
        outline_range=LevelRange(from_=2, to=5),
        use_outline_levels=True,
        custom_styles={"Fancy": 3, "Caption": 4},
        hyperlinks=True,
        hide_page_number_range=LevelRange(from_=1, to=1),
        separator=" · ",
        hide_in_web=True,
    )


def _open(
    initial: TocSwitches | None = None, *, with_apply: bool = True
) -> tuple[TocPropertiesHandle, list[TocSwitches]]:
    applied: list[TocSwitches] = []
    options: dict[str, object] = {
        "initial": initial if initial is not None else _initial(),
    }
    if with_apply:
        options["on_apply"] = applied.append
    handle = show_toc_properties(TocPropertiesOptions(**options))  # type: ignore[arg-type]
    return handle, applied


def _range_widget(handle: TocPropertiesHandle) -> QWidget:
    """Range widget."""
    for w in handle.dialog.findChildren(QWidget):
        if w.objectName() == "sw-toc-range":
            return w
    raise AssertionError("sw-toc-range not built")


def test_the_dialog_wears_no_stylesheet_and_paints_its_colours_from_the_palette() -> None:
    """The dialog wears no stylesheet and paints its colours from the palette."""
    handle, _applied = _open()
    assert handle.dialog.styleSheet() == ""
    labels = [
        lab
        for lab in handle.dialog.findChildren(QLabel)
        if lab.text() in ("Heading levels", "Options")
    ]
    assert labels  # the two uppercase field labels of the inactive `.sw-toc-field>label`
    for lab in labels:
        assert lab.palette().color(QPalette.ColorRole.WindowText).name() == "#5f6670"
        assert lab.styleSheet() == ""
    # `.sw-toc-instr` (inactive): #f6f7f9 fill, #5f6368 text.
    instr_pal = handle.instruction.palette()
    assert instr_pal.color(QPalette.ColorRole.Window).name() == "#f6f7f9"
    assert instr_pal.color(QPalette.ColorRole.WindowText).name() == "#5f6368"
    assert handle.instruction.autoFillBackground() is True
    # `.sw-toc-btn.primary` (inactive): accent fill, #fff text.
    assert handle.apply.palette().color(QPalette.ColorRole.Button).name() == "#1d4ed8"
    assert handle.apply.palette().color(QPalette.ColorRole.ButtonText).name() == "#ffffff"
    # `.sw-toc-range input[type=number]` (inactive): width:64px.
    assert handle.from_spin.width() == 64
    assert handle.to_spin.width() == 64
    handle.close()


def test_the_dark_theme_paints_the_instruction_block_from_the_theme_roles() -> None:
    """The inactive sheet had no dark rule: the block now takes theme roles."""
    handle = show_toc_properties(
        TocPropertiesOptions(initial=TocSwitches(), on_apply=lambda _sw: None),
        theme="dark",
    )
    assert handle.dialog.styleSheet() == ""
    instr_pal = handle.instruction.palette()
    assert instr_pal.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert instr_pal.color(QPalette.ColorRole.WindowText).name() == "#dfe1e5"
    handle.close()


def test_the_initial_switches_fill_every_control() -> None:
    """Toggle/spins/checkboxes/separator from ``initial``."""
    handle, _applied = _open()
    assert handle.outline_toggle.isChecked() is True  # ``!!init.outlineRange``
    assert (handle.from_spin.value(), handle.to_spin.value()) == (2, 5)  
    assert handle.use_outline.isChecked() is True  
    assert handle.hyperlinks.isChecked() is True  
    assert handle.hide_web.isChecked() is True  
    assert handle.separator.text() == " · "  # ``sepIn.value``
    assert handle.separator.placeholderText() == "tab (default)"  
    titles = [lab.text() for lab in handle.dialog.findChildren(QLabel)]
    assert "Heading levels" in titles  
    assert "Options" in titles  
    assert "Label / page-number separator (\\p)" in titles  
    assert "Field instruction" in titles  
    handle.close()


def test_read_reproduces_the_initial_switches_including_the_preserved_ones() -> None:
    """``read`` mirrors ``initial`` ( kept)."""
    handle, _applied = _open()
    assert handle.read() == _initial()
    handle.close()


def test_unchecking_the_outline_toggle_disables_and_dims_the_range_row() -> None:
    """The outline toggle disables and dims the range row."""
    handle, _applied = _open()
    assert _range_widget(handle).property("dimmed") is False  # checked
    assert handle.from_spin.isEnabled() and handle.to_spin.isEnabled()

    handle.outline_toggle.setChecked(False)
    assert _range_widget(handle).property("dimmed") is True
    assert not handle.from_spin.isEnabled() and not handle.to_spin.isEnabled()  
    assert handle.read().outline_range is None  # - no range when off

    handle.outline_toggle.setChecked(True)
    assert _range_widget(handle).property("dimmed") is False
    assert handle.from_spin.isEnabled()
    handle.close()


def test_read_clamps_the_level_range_to_1_to_9_and_to_gte_from() -> None:
    """``max(1, min(9, …))`` and ``max(from, …)``."""
    handle, _applied = _open(TocSwitches())
    assert handle.read().outline_range is None  # toggle off by default
    handle.outline_toggle.setChecked(True)
    assert handle.read().outline_range == LevelRange(from_=1, to=3)  # defaults

    handle.from_spin.setValue(9)  # - ``to`` can't fall below ``from``
    assert handle.read().outline_range == LevelRange(from_=9, to=9)
    handle.to_spin.setValue(4)
    assert handle.read().outline_range == LevelRange(from_=9, to=9)  # ``max(from, …)``
    handle.from_spin.setValue(2)
    assert handle.read().outline_range == LevelRange(from_=2, to=4)
    handle.close()


def test_read_drops_an_empty_separator_but_keeps_the_unchanged_switches() -> None:
    r"""``\t``/``\n`` preserved, empty ``\p`` omitted."""
    handle, _applied = _open()
    handle.separator.clear()  # ``sepIn.value.length > 0``
    sw = handle.read()
    assert sw.separator is None
    assert sw.custom_styles == {"Fancy": 3, "Caption": 4}  
    assert sw.hide_page_number_range == LevelRange(from_=1, to=1)  
    handle.close()


def test_the_instruction_preview_is_built_live_and_padded_like_the_reference() -> None:
    """The inline builder, spaces and all."""
    handle, _applied = _open()
    assert handle.instruction.text() == ' TOC \\o "2-5" \\u \\h \\p " · " \\z '  

    handle.hide_web.setChecked(False)  
    assert handle.instruction.text() == ' TOC \\o "2-5" \\u \\h \\p " · " '
    handle.use_outline.setChecked(False)  
    handle.hyperlinks.setChecked(False)  
    assert handle.instruction.text() == ' TOC \\o "2-5" \\p " · " '
    handle.outline_toggle.setChecked(False)  
    handle.separator.clear()  
    assert handle.instruction.text() == " TOC "  # the instruction is just TOC
    handle.close()


def test_the_preview_never_emits_the_preserved_t_and_n_switches() -> None:
    """The preview never emits the preserved t and n switches."""
    handle, _applied = _open()
    preview = handle.instruction.text()
    assert "\\t " not in preview  # ``custom_styles`` is preserved by read() only
    assert "\\n " not in preview  # ``hide_page_number_range`` likewise
    assert handle.read().custom_styles == {"Fancy": 3, "Caption": 4}
    handle.close()


def test_apply_calls_on_apply_with_the_read_switches_and_closes() -> None:
    """``onApply(read); shell.close;``."""
    handle, applied = _open()
    handle.apply.click()
    assert applied == [_initial()]
    assert not handle.dialog.isVisible()
    handle.close()


def test_cancel_closes_without_applying() -> None:
    """Cancel closes without applying."""
    handle, applied = _open()
    assert handle.cancel.text() == "Cancel"
    assert handle.apply.text() == "Apply"  
    handle.cancel.click()
    assert applied == []
    assert not handle.dialog.isVisible()


def test_the_handle_is_frozen_and_close_is_idempotent() -> None:
    """``interface TocPropertiesHandle`` + ."""
    handle, _applied = _open()
    assert dataclasses.is_dataclass(TocPropertiesHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.cancel = handle.cancel  # type: ignore[misc]
    assert handle.dialog is handle.shell.dialog
    handle.close()
    handle.close()  # idempotent
