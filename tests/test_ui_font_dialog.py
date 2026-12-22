# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Font dialog and the patch it builds.

Covered: - the initial-state contract and the underline/emphasis option tables - the checkbox
and number-input helpers - the number helper - blank/non-numeric/out-of-range answers ``None``
- the underline section (style select, colour swatch, Automatic) - ``refresh`` - dim the
colour row and disable its controls - ``read()`` patch assembly plus Apply (``onApply`` then
close)
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QCheckBox, QLabel, QWidget

from solidwriting.ui.font_dialog import (
    EMPHASIS_MARKS,
    UNDERLINE_STYLES,
    FontDialogHandle,
    FontDialogInitial,
    FontDialogOptions,
    _num_or_undef,
    show_font_dialog,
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


def _initial(**overrides: object) -> FontDialogInitial:
    values: dict[str, object] = {
        "underline": False,
        "underline_style": None,
        "underline_color": None,
        "caps": False,
        "small_caps": False,
        "double_strikethrough": False,
        "position_px": None,
        "width_scale_pct": None,
        "letter_spacing_px": None,
        "kerning_min_px": None,
        "emphasis_mark": None,
        "outline": False,
        "shadow": False,
        "emboss": False,
        "imprint": False,
        "fit_text_px": None,
    }
    values.update(overrides)
    return FontDialogInitial(**values)  # type: ignore[arg-type]


def _open(
    initial: FontDialogInitial | None = None, **overrides: object
) -> tuple[FontDialogHandle, list[dict[str, object]]]:
    """Show the Font dialog and capture the ``on_apply`` patch."""
    patches: list[dict[str, object]] = []
    options: dict[str, object] = {
        "initial": initial or _initial(),
        "on_apply": patches.append,
    }
    options.update(overrides)
    handle = show_font_dialog(FontDialogOptions(**options))  # type: ignore[arg-type]
    return handle, patches


def test_the_font_dialog_wears_no_stylesheet_and_paints_from_the_theme_palette() -> None:
    """No stylesheet at all; the inactive sheet's hexes ride palette roles.

    Both themes are probed on the same roles the old sheet spelled out:
    the modal ground, the section-head ink, the field ground/ink/border and
    the two foot buttons (regular + primary). NATIVE TITLE BAR: the title ink
    probe is inactive with the in-dialog title label."""
    for theme, ground, section_ink in (
        ("light", "#f7f7f5", "#52525b"),
        ("dark", "#1e1f22", "#b0b7c3"),
    ):
        handle, _patches = _open(theme=theme)
        assert handle.dialog.styleSheet() == "", f"{theme}: dialog wears a sheet"
        assert _hex(handle.dialog, QPalette.ColorRole.Window) == ground
        assert handle.shell.title_el is None, f"{theme}: retired title is back"
        assert handle.shell.close_btn is None, f"{theme}: retired in-dialog × is back"
        assert handle.dialog.windowTitle() == "Font"
        heads = [
            lab
            for lab in handle.dialog.findChildren(QLabel)
            if lab.objectName() == "head"
        ]
        assert heads, "no section-head labels found"
        for lab in heads:
            assert _hex(lab, QPalette.ColorRole.WindowText) == section_ink
        field_fill, field_text, field_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        for widget in (handle.u_style, handle.pos_in):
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
        assert _hex(handle.apply, QPalette.ColorRole.Button) == primary_fill
        assert _hex(handle.apply, QPalette.ColorRole.ButtonText) == primary_text
        handle.close()


def test_the_underline_and_emphasis_tables_are_verbatim() -> None:
    """The underline and emphasis tables are verbatim."""
    assert [value for value, _ in UNDERLINE_STYLES] == [
        "none",
        "single",
        "double",
        "thick",
        "dotted",
        "dash",
        "dotDash",
        "dotDotDash",
        "wave",
    ]
    assert len(EMPHASIS_MARKS) == 5


def test_the_dialog_seeds_every_control_from_the_initial_state() -> None:
    """Seeds read straight from ``initial``."""
    initial = _initial(
        underline=True,
        underline_style="dotted",
        underline_color="#ff0000",
        caps=True,
        double_strikethrough=True,
        position_px=150.0,
        width_scale_pct=120.5,
        letter_spacing_px=2.5,
        emphasis_mark="underDot",
        fit_text_px=200.0,
    )
    handle, _patches = _open(initial)
    assert handle.u_style.currentData() == "dotted"  
    assert handle.u_color.value() == "#ff0000"  
    assert handle.u_auto.isChecked() is False  # colour given ⇒ not "Automatic"
    # Integral floats print without the ``.0``; fractional values keep
    # their digits.
    assert handle.pos_in.text() == "150"
    assert handle.scale_in.text() == "120.5"
    assert handle.spacing_in.text() == "2.5"
    assert handle.fit_in.text() == "200"
    assert handle.em_sel.currentData() == "underDot"  
    # - the seven effect checkboxes, seeded from ``initial``.
    labels = _checkbox_labels(handle)
    assert labels == [
        "All caps",
        "Small caps",
        "Double strikethrough",
        "Outline",
        "Shadow",
        "Emboss",
        "Engrave (imprint)",
        "Automatic",
    ]
    assert _checkbox_by_label(handle, "All caps").isChecked() is True
    assert _checkbox_by_label(handle, "Double strikethrough").isChecked() is True
    assert _checkbox_by_label(handle, "Small caps").isChecked() is False
    handle.close()


def test_no_colour_seeds_the_automatic_checkbox() -> None:
    """A none colour seeds the automatic checkbox."""
    handle, _patches = _open(_initial(underline=True, underline_style="single"))
    assert handle.u_auto.isChecked() is True
    assert handle.u_color.value() == "#000000"  # default black
    handle.close()


def test_refresh_dims_and_disables_the_colour_row_when_underline_is_off() -> None:
    """``refresh`` toggles ``dim`` + the two ``disabled`` flags."""
    handle, _patches = _open(
        _initial(underline=True, underline_style="single", underline_color="#123456")
    )
    assert handle.u_color_row.property("dim") is not True
    assert handle.u_color.isEnabled() is True  # colour given, Automatic off
    assert handle.u_auto.isEnabled() is True

    handle.u_style.setCurrentIndex(handle.u_style.findData("none"))  
    assert handle.u_color_row.property("dim") is True  
    assert handle.u_color.isEnabled() is False  
    assert handle.u_auto.isEnabled() is False  

    handle.u_style.setCurrentIndex(handle.u_style.findData("double"))
    assert handle.u_color_row.property("dim") is not True
    assert handle.u_color.isEnabled() is True

    handle.u_auto.setChecked(True)  # / - Automatic disables the swatch
    assert handle.u_color.isEnabled() is False
    handle.u_auto.setChecked(False)
    assert handle.u_color.isEnabled() is True
    handle.close()


def test_apply_emits_the_full_effect_state_then_closes() -> None:
    """Every effect asserted, Apply → close."""
    initial = _initial(caps=True, outline=True, emphasis_mark="dot")
    handle, patches = _open(initial)
    handle.apply.click()
    assert len(patches) == 1
    patch = patches[0]
    # - explicit False for unchecked effects (never ``None``).
    assert patch["caps"] is True
    assert patch["outline"] is True
    assert patch["small_caps"] is False
    assert patch["double_strikethrough"] is False
    assert patch["shadow"] is False
    assert patch["emboss"] is False
    assert patch["imprint"] is False
    assert patch["emphasis_mark"] == "dot"  
    # - underline off ⇒ the three underline keys are cleared.
    assert patch["underline"] is False
    assert patch["underline_style"] is None
    assert patch["underline_color"] is None
    # - blank number fields.
    assert patch["position_px"] is None
    assert patch["width_scale_pct"] is None
    assert patch["letter_spacing_px"] == 0  # blanks clear to 0
    assert patch["kerning_min_px"] is None
    assert patch["fit_text_px"] is None
    assert not has_open_surface()  # - ``onApply(read); shell.close``


def test_apply_with_underline_on_emits_the_style_and_colour() -> None:
    """``underlineStyle`` from the select, colour from the swatch."""
    handle, patches = _open(
        _initial(underline=True, underline_style="wave", underline_color="#00ff00")
    )
    handle.u_style.setCurrentIndex(handle.u_style.findData("double"))
    handle.apply.click()
    patch = patches[0]
    assert patch["underline"] is True
    assert patch["underline_style"] == "double"
    assert patch["underline_color"] == "#00ff00"

    # Automatic ⇒ colour cleared to ``None``.
    handle2, patches2 = _open(_initial(underline=True, underline_style="single"))
    handle2.u_auto.setChecked(True)
    handle2.apply.click()
    assert patches2[0]["underline_color"] is None


def test_width_scale_is_revalidated_against_the_expected_bounds() -> None:
    """``numOrUndef(value, 1, 600)`` in the patch."""
    handle, patches = _open(_initial(width_scale_pct=120.0))
    handle.scale_in.setText("0")  # below ``min="1"`` ⇒ None
    handle.apply.click()
    assert patches[0]["width_scale_pct"] is None

    handle2, patches2 = _open(_initial(width_scale_pct=120.0))
    handle2.scale_in.setText("601")  # above ``max="600"`` ⇒ None
    handle2.apply.click()
    assert patches2[0]["width_scale_pct"] is None


def test_cancel_closes_without_applying() -> None:
    """Cancel closes without applying."""
    handle, patches = _open()
    handle.cancel.click()
    assert patches == []
    assert not has_open_surface()


def test_num_or_undef_matches_numorundef() -> None:
    """Num or undef matches numorundef."""
    assert _num_or_undef("") is None  
    assert _num_or_undef("   ") is None  # ``raw.trim()``
    assert _num_or_undef("abc") is None  # non-numeric text is not a number
    assert _num_or_undef("nan") is None  # non-finite input is rejected
    assert _num_or_undef("inf") is None
    assert _num_or_undef("12") == 12
    assert _num_or_undef(" 12.5 ") == 12.5
    assert _num_or_undef("-3", 0) is None  # ``n < min``
    assert _num_or_undef("601", 1, 600) is None  # ``n > max``
    assert _num_or_undef("600", 1, 600) == 600
    # Hexadecimal text such as 0x10 is not accepted here and is cleared.
    assert _num_or_undef("0x10") is None


def test_the_handle_is_frozen_and_exposes_the_shell() -> None:
    """``{close}`` plus the live widgets."""
    handle, _patches = _open()
    assert dataclasses.is_dataclass(FontDialogHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.u_style = handle.u_style  # type: ignore[misc]
    assert handle.dialog is handle.shell.dialog
    handle.close()


def _checkbox_labels(handle: FontDialogHandle) -> list[str]:
    """The ``sw-font-check`` rows in build order (each row holds one ``QLabel``)."""
    boxes = handle.dialog.findChildren(QCheckBox)
    labels: list[str] = []
    for box in boxes:
        parent = box.parentWidget()
        texts = [lab.text() for lab in parent.findChildren(QLabel)] if parent else []
        assert len(texts) == 1, texts
        labels.append(texts[0])
    return labels


def _checkbox_by_label(handle: FontDialogHandle, label: str) -> QCheckBox:
    """Find the effect checkbox whose row carries ``label``."""
    for box in handle.dialog.findChildren(QCheckBox):
        parent = box.parentWidget()
        if parent and [lab.text() for lab in parent.findChildren(QLabel)] == [label]:
            return box
    raise AssertionError(f"no checkbox labelled {label!r}")
