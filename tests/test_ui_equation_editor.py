# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.equation_editor - the floating equation panel.

- ``EquationEditorOptions`` / ``EquationEditorHandle`` - ``FAMILY`` / ``PREVIEW_SIZE`` /
placeholders / hints - the native palette replaces the old stylesheet (no stylesheet ships) -
``InputMode`` / ``TEMPLATES`` / ``SYMBOLS`` - the scaffold: shell, seed, input-mode radios -
the palette + textarea + ``insert_at_caret`` - the display toggle, hint, preview wrap, body
order - the foot - ``current_equation`` / ``update`` (live preview) - lifecycle:
×/Cancel/Insert-Apply/Escape - ``equation_to_mathml_string`` (real serializer injected)
"""

from __future__ import annotations

import math
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGridLayout, QLabel, QPlainTextEdit, QWidget
from unified_libs.math.layout import empty_box, equation_box
from unified_libs.math.math_ast import MathEquation
from unified_libs.math.mathml.latex import latex_to_math
from unified_libs.math.mathml.parse import parse_mathml
from unified_libs.math.mathml.serialize import serialize_mathml
from unified_libs.math.mathml.to_latex import math_to_latex

from solidwriting.layout.clones import MATH_FONT_FAMILY
from solidwriting.ui import equation_editor
from solidwriting.ui.equation_editor import (
    EquationEditorHandle,
    EquationEditorOptions,
    show_equation_editor,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _preview_size(eq: MathEquation) -> tuple[float, float]:
    """The equation box plus 14 px padding and the 40/36 minimum clamps."""
    box = equation_box(eq, equation_editor.FAMILY, equation_editor.PREVIEW_SIZE)
    return (max(40.0, box.width + 28), max(36.0, box.ascent + box.descent + 28))


def _drain() -> None:
    while has_open_surface():
        close_top_surface()


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


@pytest.fixture(autouse=True)
def _clean_state() -> Iterator[None]:
    _drain()
    yield
    _drain()


def _open(
    *,
    initial_mathml: str | None = None,
    editing: bool = False,
    initial_display: bool = True,
    applied: list[MathEquation] | None = None,
) -> EquationEditorHandle:
    """Open the panel ( ``showEquationEditor({ onApply })``, )."""
    sink = applied if applied is not None else []
    return show_equation_editor(
        EquationEditorOptions(
            on_apply=sink.append,
            initial_mathml=initial_mathml,
            editing=editing,
            initial_display=initial_display,
        )
    )


# --- verbatim literals ---------------------------------------------


def test_the_equation_panel_wears_no_stylesheet_and_paints_from_the_theme_palette() -> None:
    """No stylesheet at all; the inactive sheet's hexes ride palette roles.

    Both themes are probed on the same roles the old sheet spelled out:
    the panel ground, the textarea ground/ink/border, a palette button
    (ground/ink/border), the preview well, the hint and error ink, the foot
    ground and the two foot buttons (regular + primary).

    NATIVE TITLE BAR: the head ground/title ink/close ink of the old sheet
    have no Qt target any more - ``head``/``title_el``/``close_btn`` are None
    and the window name + × live in the OS title bar."""
    for theme, ground in (
        ("light", "#f7f7f5"),
        ("dark", "#1e1f22"),
    ):
        handle = show_equation_editor(
            EquationEditorOptions(on_apply=lambda _e: None), theme=theme
        )
        assert handle.dialog.styleSheet() == "", f"{theme}: panel wears a sheet"
        assert _hex(handle.dialog, QPalette.ColorRole.Window) == ground
        assert handle.shell.head is None, f"{theme}: retired head is back"
        assert handle.shell.title_el is None, f"{theme}: retired title is back"
        assert handle.shell.close_btn is None, f"{theme}: retired × is back"
        assert handle.dialog.windowTitle() == "Insert equation"
        ta_fill, ta_text, ta_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        assert _hex(handle.ta, QPalette.ColorRole.Base) == ta_fill
        assert _hex(handle.ta, QPalette.ColorRole.Text) == ta_text
        assert _hex(handle.ta, QPalette.ColorRole.Light) == ta_border
        btn_fill, btn_text, btn_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#30333b", "#dfe1e5", "#8a93a2")
        )
        btn = handle.template_buttons[0]
        assert _hex(btn, QPalette.ColorRole.Button) == btn_fill
        assert _hex(btn, QPalette.ColorRole.ButtonText) == btn_text
        assert _hex(btn, QPalette.ColorRole.Light) == btn_border
        well = "#f1f1ee" if theme == "light" else "#18191c"
        assert _hex(handle.prev_wrap, QPalette.ColorRole.Window) == well
        hint_ink = "#52525b" if theme == "light" else "#b0b7c3"
        assert _hex(handle.hint, QPalette.ColorRole.WindowText) == hint_ink
        err_ink = "#b23b34" if theme == "light" else "#f29a93"
        assert _hex(handle.err, QPalette.ColorRole.WindowText) == err_ink
        foot_ground = "#ffffff" if theme == "light" else "#25272c"
        assert _hex(handle.shell.foot, QPalette.ColorRole.Window) == foot_ground
        cancel_fill = "#ffffff" if theme == "light" else "#30333b"
        assert _hex(handle.cancel, QPalette.ColorRole.Button) == cancel_fill
        primary_fill = "#1d4ed8" if theme == "light" else "#548af7"
        primary_text = "#ffffff" if theme == "light" else "#0b1220"
        assert _hex(handle.apply, QPalette.ColorRole.Button) == primary_fill
        assert _hex(handle.apply, QPalette.ColorRole.ButtonText) == primary_text
        handle.close()


def test_the_preview_typesets_with_the_pages_font_family_at_26px() -> None:
    """``FAMILY = MATH_FONT_FAMILY``, ``PREVIEW_SIZE = 26``."""
    assert equation_editor.FAMILY is MATH_FONT_FAMILY
    assert equation_editor.PREVIEW_SIZE == 26


def test_the_symbol_list_matches_the_expected_constant() -> None:
    """The symbol palette exposes twenty symbols."""
    assert len(equation_editor.SYMBOLS) == 20


# --- scaffold -------------------------------------------


def test_the_panel_wears_the_native_title_bar_and_no_in_dialog_chrome() -> None:
    """inactive - NATIVE TITLE BAR doctrine.

The ``.sw-eqe-head``/``.t``/``×``/``title="Close"`` row was a
    frameless-era artifact duplicating the OS title bar, so the panel carries
    no head, no title label and no × button; the window name comes through
    ``windowTitle`` (the OS title bar shows it and owns the close control)."""
    handle = _open()
    assert handle.shell.head is None
    assert handle.shell.title_el is None
    assert handle.shell.close_btn is None
    assert handle.shell.head_layout is None
    assert handle.dialog.windowTitle() == "Insert equation"
    handle.close()


def test_the_title_and_apply_label_switch_with_the_editing_flag() -> None:
    """``Edit equation``/``Apply`` when editing.

's title text moved to the native title bar (``windowTitle``) with the
    inactive in-dialog title label."""
    fresh = _open()
    assert fresh.dialog.windowTitle() == "Insert equation"  # false arm
    assert fresh.apply.text() == "Insert"  # false arm
    fresh.close()
    editing = _open(editing=True)
    assert editing.dialog.windowTitle() == "Edit equation"  
    assert editing.apply.text() == "Apply"  
    editing.close()


def test_the_equation_body_children_are_in_the_expected_append_order() -> None:
    """The body appends the input row, palette, mode row, and the rest."""
    handle = _open()
    layout = handle.shell.body_layout
    widgets = [layout.itemAt(i).widget() for i in range(layout.count())]
    assert len(widgets) == 7
    assert widgets[0].objectName() == "sw-eqe-hint"  # inputRow
    assert widgets[1] is handle.palette
    assert widgets[2] is handle.mode_row
    assert widgets[3] is handle.ta
    assert widgets[4] is handle.hint
    assert widgets[5] is handle.prev_wrap
    assert widgets[6] is handle.err
    # the per-widget classes (/////)
    assert handle.palette.objectName() == "sw-eqe-palette"
    assert handle.ta.objectName() == "sw-eqe-ta"
    assert handle.mode_row.objectName() == "sw-eqe-hint"
    assert handle.hint.objectName() == "sw-eqe-hint"
    assert handle.prev_wrap.objectName() == "sw-eqe-prevwrap"
    assert handle.err.objectName() == "sw-eqe-err"
    handle.close()


def test_the_foot_carries_cancel_then_the_primary_button() -> None:
    """Cancel/Insert after the justify-end stretch."""
    handle = _open()
    assert handle.shell.foot.objectName() == "sw-eqe-foot"  
    layout = handle.shell.foot_layout
    assert layout.itemAt(0).widget() is None  # the shell's justify-content twin
    assert layout.itemAt(1).widget() is handle.cancel
    assert layout.itemAt(2).widget() is handle.apply
    assert handle.cancel.text() == "Cancel"  
    assert handle.apply.text() == "Insert"  
    assert handle.apply.property("primary") is True  
    handle.close()


def test_the_dialog_width_and_shell_metrics_match_the_design() -> None:
    """The dialog width and shell metrics match the style.

NATIVE TITLE BAR: the head row (and with it the header padding/gap)
    is inactive - the panel has no ``head_extras``, hence no ``head_layout``;
    the body/foot metrics of the old sheet still ride their layouts."""
    handle = _open()
    assert handle.dialog.width() == 520  # reference ``width:520px``
    assert handle.shell.head_layout is None
    body = handle.shell.body_layout.contentsMargins()
    foot = handle.shell.foot_layout.contentsMargins()
    assert (body.left(), body.top(), body.right(), body.bottom()) == (12, 12, 12, 12)
    assert (foot.left(), foot.top(), foot.right(), foot.bottom()) == (12, 10, 12, 10)
    assert handle.shell.body_layout.spacing() == 10  # reference ``gap:10px``
    assert handle.shell.foot_layout.spacing() == 8  # reference ``gap:8px``
    handle.close()


def test_the_input_mode_row_starts_on_latex() -> None:
    """LaTeX is the default, labels + weights."""
    handle = _open()
    latex_radio, mml_radio = handle.input_radios
    assert (latex_radio.text(), mml_radio.text()) == ("LaTeX", "MathML")  
    assert latex_radio.isChecked() is True
    assert mml_radio.isChecked() is False
    # ``font-weight:600`` → DemiBold; 11 px via the ``sw-eqe-hint`` row.
    assert latex_radio.font().weight() == latex_radio.font().Weight.DemiBold
    assert latex_radio.font().pixelSize() == 11
    assert latex_radio.parentWidget().objectName() == "sw-eqe-hint"
    handle.close()


def test_the_mode_row_is_empty_when_editing() -> None:
    """The toggle row only exists when NOT editing."""
    editing = _open(editing=True)
    assert editing.mode_radios == ()
    assert editing.mode_row.layout().count() == 0
    editing.close()
    fresh = _open()
    assert len(fresh.mode_radios) == 2
    display_radio, inline_radio = fresh.mode_radios
    assert display_radio.text() == "Display (own line)"  
    assert inline_radio.text() == "Inline (in text)"  
    # carries no font-weight - these labels stay normal weight.
    assert display_radio.font().weight() == display_radio.font().Weight.Normal
    fresh.close()


def test_the_display_toggle_starts_inline_when_initial_display_is_false() -> None:
    """``initial_display`` defaults to true and seeds both radios."""
    handle = _open(initial_display=False)
    display_radio, inline_radio = handle.mode_radios
    assert display_radio.isChecked() is False
    assert inline_radio.isChecked() is True  # the display mode equals val
    assert handle.display_mode() is False
    handle.close()
    fresh = _open()
    assert fresh.display_mode() is True  # default
    assert fresh.mode_radios[0].isChecked() is True
    fresh.close()


def test_editing_seeds_latex_from_the_initial_mathml() -> None:
    """``mathToLatex(parseMathml(initialMathml).root)``."""
    handle = _open(initial_mathml="<math><mi>x</mi></math>")
    assert handle.ta.toPlainText() == "x"  # math_to_latex of a single variable
    assert handle.input_mode() == "latex"  # stays the default
    handle.close()


def test_an_unconvertible_seed_falls_back_to_the_raw_mathml_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fallback keeps the raw MathML, mode → mathml.

Both parsers are tolerant (``unified_libs.math.mathml`` contains no ``raise``), so
    the fallback is forced here the way the render-error test forces
    ``equation_box``."""
    raw = "<math><mi>x</mi></math>"

    def _boom(_xml: str) -> MathEquation:
        raise ValueError("boom")

    monkeypatch.setattr(equation_editor, "parse_mathml", _boom)
    handle = _open(initial_mathml=raw)
    assert handle.ta.toPlainText() == raw  # - nothing is lost
    assert handle.input_mode() == "mathml"  
    assert handle.ta.placeholderText() == equation_editor.MML_PLACEHOLDER  
    handle.close()


# --- palette + insert_at_caret -----------------------------------


def test_the_palette_grid_is_a_nine_column_wrap_layout() -> None:
    """``flex-wrap:wrap`` → 9-column grid."""
    handle = _open()
    grid = handle.palette.layout()
    assert isinstance(grid, QGridLayout)
    assert grid.columnCount() == 9
    assert grid.rowCount() == 4  # template row + ⌈20/9⌉ symbol rows
    for i, button in enumerate(handle.template_buttons):
        assert grid.itemAtPosition(0, i).widget() is button
    for j, button in enumerate(handle.symbol_buttons):
        assert grid.itemAtPosition(1 + j // 9, j % 9).widget() is button
    assert grid.spacing() == 4  # reference ``gap:4px``
    handle.close()


def test_the_palette_buttons_carry_the_expected_labels_and_titles() -> None:
    """The label and tooltip per button."""
    handle = _open()
    assert [b.text() for b in handle.template_buttons] == [
        t.label for t in equation_editor.TEMPLATES
    ]
    assert [b.toolTip() for b in handle.template_buttons] == [
        t.title for t in equation_editor.TEMPLATES
    ]  
    assert [b.text() for b in handle.symbol_buttons] == list(equation_editor.SYMBOLS)
    assert [b.toolTip() for b in handle.symbol_buttons] == [
        f"Insert {s}" for s in equation_editor.SYMBOLS
    ]  
    first = handle.template_buttons[0]
    assert first.minimumWidth() >= 30  # reference ``min-width:30px``
    assert first.font().pixelSize() == 14  # reference ``font-size:14px``
    handle.close()


def test_clicking_a_template_inserts_the_latex_snippet_at_the_caret() -> None:
    """Clicking a template inserts the latex snippet at the caret."""
    handle = _open()
    handle.template_buttons[1].click()  # Superscript → ``^{}``
    assert handle.ta.toPlainText() == "^{}"
    handle.close()


def test_clicking_a_template_inserts_the_mml_snippet_in_mathml_mode() -> None:
    """The MathML arm once the mode switched ."""
    handle = _open()
    handle.input_radios[1].setChecked(True)  # empty text → no conversion
    handle.template_buttons[0].click()  # Fraction
    assert handle.ta.toPlainText() == "<mfrac><mrow></mrow><mrow></mrow></mfrac>"
    handle.close()


def test_a_symbol_inserts_raw_in_latex_and_wrapped_in_mo_in_mathml() -> None:
    """``<mo>${sym}</mo>`` only in MathML mode.
 is closed, so the mode switch between the two clicks now
RUNS (the serializer is real) instead of hitting the old
    deferral and leaving the raw text behind - the second insert therefore
    lands in the converted document, at the caret ``setPlainText`` reset."""
    handle = _open()
    handle.symbol_buttons[0].click()  # π
    assert handle.ta.toPlainText() == "π"
    handle.input_radios[1].setChecked(True)
    #: the LaTeX-mode text is converted (π parses as an operator).
    converted = (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mo>π</mo></math>"
    )
    assert handle.ta.toPlainText() == converted
    handle.symbol_buttons[1].click()  # ∞ - wraps it, MathML mode
    assert handle.ta.toPlainText() == "<mo>∞</mo>" + converted
    handle.close()


def test_the_inserted_caret_lands_inside_the_first_empty_hole() -> None:
    """The caret lands inside the first empty ``{}`` or ``<mrow>``."""
    latex = _open()
    latex.template_buttons[0].click()  # ``\frac{}{}``
    assert latex.ta.toPlainText() == r"\frac{}{}"
    assert latex.ta.textCursor().position() == 6  # - between ``{`` and ``}``
    latex.close()
    mathml = _open()
    mathml.input_radios[1].setChecked(True)  # switch while empty
    mathml.template_buttons[3].click()  # ``<msqrt><mrow></mrow></msqrt>``
    assert mathml.ta.toPlainText() == "<msqrt><mrow></mrow></msqrt>"
    assert mathml.ta.textCursor().position() == 13  # inside the first ``<mrow>``
    mathml.close()


def test_insert_replaces_the_current_selection() -> None:
    """The inserted text replaces the current selection."""
    handle = _open()
    handle.ta.setPlainText("abcde")
    cursor = handle.ta.textCursor()
    cursor.setPosition(1, QTextCursor.MoveMode.MoveAnchor)
    cursor.setPosition(4, QTextCursor.MoveMode.KeepAnchor)
    handle.ta.setTextCursor(cursor)
    handle.symbol_buttons[0].click()  # π replaces "bcd"
    assert handle.ta.toPlainText() == "aπe"
    handle.close()


def test_the_insert_caret_counts_utf16_units_like_the_expected_slice() -> None:
    """UTF-16 string offsets are UTF-16 (``# UTF-16``)."""
    handle = _open()
    handle.ta.setPlainText("\U0001f600x")  # 😀 counts 2 units in UTF-16 and Qt
    cursor = handle.ta.textCursor()
    cursor.setPosition(2)  # UTF-16 offset after 😀 = Python index 1
    handle.ta.setTextCursor(cursor)
    handle.symbol_buttons[0].click()
    # The insert must land BEFORE "x" (Python-index arithmetic would miss it).
    assert handle.ta.toPlainText() == "\U0001f600πx"
    assert handle.ta.textCursor().position() == 3  # 😀(2) + π(1)
    handle.close()


# --- mode switch + hint/placeholder --------------------


def test_the_hint_tracks_the_input_mode() -> None:
    """``update_hint`` per ``input_mode``."""
    handle = _open()
    assert handle.hint.text() == equation_editor.LATEX_HINT  
    handle.input_radios[1].setChecked(True)
    assert handle.hint.text() == equation_editor.MML_HINT  
    handle.input_radios[0].setChecked(True)
    assert handle.hint.text() == equation_editor.LATEX_HINT
    handle.close()


def test_the_placeholder_tracks_the_input_mode() -> None:
    """Placeholder flips with ``input_mode``."""
    handle = _open()
    assert handle.ta.placeholderText() == equation_editor.LATEX_PLACEHOLDER
    handle.input_radios[1].setChecked(True)
    assert handle.ta.placeholderText() == equation_editor.MML_PLACEHOLDER  
    handle.close()


def test_switching_the_input_mode_from_mathml_to_latex_converts_the_text() -> None:
    """Parse with the OLD mode, write with the NEW."""
    src = "<mfrac><mrow><mi>a</mi></mrow><mrow><mi>b</mi></mrow></mfrac>"
    handle = _open()
    handle.input_radios[1].setChecked(True)  # → mathml
    handle.ta.setPlainText(src)
    handle.input_radios[0].setChecked(True)  # → latex: ``mathToLatex(root)``
    assert handle.ta.toPlainText() == math_to_latex(parse_mathml(src).root)  
    assert handle.input_mode() == "latex"  
    assert handle.ta.placeholderText() == equation_editor.LATEX_PLACEHOLDER  
    assert handle.hint.text() == equation_editor.LATEX_HINT  
    assert handle.err.text() == ""  # - the converted text renders
    handle.close()


def test_switching_the_input_mode_from_latex_to_mathml_converts_the_text() -> None:
    """The MathML arm runs the real serializer."""
    handle = _open()
    handle.ta.setPlainText(r"\frac{1}{2}")
    handle.input_radios[1].setChecked(True)
    converted = (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mfrac><mn>1</mn><mn>2</mn></mfrac></math>"
    )
    assert handle.ta.toPlainText() == converted  # - converted, not left
    assert handle.input_mode() == "mathml"  
    assert handle.hint.text() == equation_editor.MML_HINT  
    assert handle.ta.placeholderText() == equation_editor.MML_PLACEHOLDER  
    #: input_mode is "mathml" now, so the preview parses the NEW text.
    expected = MathEquation(root=parse_mathml(converted).root, display=True)
    assert handle.preview.surface_size == _preview_size(expected)
    handle.close()


def test_switching_the_display_toggle_rebuilds_the_equation() -> None:
    """The toggle drives ``update`` and the payload."""
    applied: list[MathEquation] = []
    handle = _open(applied=applied)
    handle.ta.setPlainText(r"\frac{a}{b}")
    handle.mode_radios[1].setChecked(True)  # Inline (in text) -
    assert handle.display_mode() is False
    assert handle.err.text() == ""  # calls update
    handle.mode_radios[0].setChecked(True)  # Display (own line)
    assert handle.display_mode() is True
    handle.mode_radios[1].setChecked(True)  # apply as Inline
    handle.apply.click()
    assert len(applied) == 1
    assert applied[0].display is False  # ``display: displayMode``
    assert not handle.dialog.isVisible()  
    handle.close()


# --- live preview ------------------------------------------------


def test_the_live_preview_renders_a_valid_latex_equation() -> None:
    """Err cleared, sized, painted with the typesetter."""
    handle = _open()
    handle.ta.setPlainText(r"\frac{a}{b}")  # listener → update
    assert handle.err.text() == ""  
    equation = MathEquation(root=latex_to_math(r"\frac{a}{b}"), display=True)
    assert handle.preview.surface_size == _preview_size(equation)  
    image = handle.preview.image
    assert image is not None
    dpr = handle.preview.device_pixel_ratio  
    surface_w, surface_h = handle.preview.surface_size
    assert image.width() == math.ceil(surface_w * dpr)  
    assert image.height() == math.ceil(surface_h * dpr)  
    assert any(  # paintMathBoxCanvas actually inked the bitmap
        image.pixelColor(x, y).alpha() > 0
        for x in range(image.width())
        for y in range(image.height())
    )
    handle.close()


def test_the_preview_clamps_to_the_minimum_surface_size() -> None:
    """``max(40, …)`` / ``max(36, …)`` on a zero box."""
    handle = _open()
    handle.preview.render_box(empty_box())  # no glyphs, no rules
    assert handle.preview.surface_size == (40.0, 36.0)
    image = handle.preview.image
    assert image is not None
    dpr = handle.preview.device_pixel_ratio
    assert image.width() == math.ceil(40.0 * dpr)
    assert image.height() == math.ceil(36.0 * dpr)
    handle.close()


def test_the_preview_keeps_the_canvas_default_size_until_the_first_render() -> None:
    """The fresh ``<canvas>`` is 300×150 and blank."""
    handle = _open()  # update on empty text → the branch only
    assert handle.preview.surface_size == (300.0, 150.0)
    assert handle.preview.image is None  # never painted
    assert (handle.preview.width(), handle.preview.height()) == (300, 150)
    handle.close()


def test_an_empty_editor_reports_the_parse_error_exactly_like_reference_open() -> None:
    """The empty editor SHOWS the parse error.
``current_equation`` returns None for empty text, so the
    open-time ``update()`` writes the error line exactly as before."""
    handle = _open()
    assert handle.ta.toPlainText() == ""
    assert handle.err.text() == "Could not parse: check the syntax."  
    handle.ta.setPlainText(r"1+1")  # any text parses (tolerant) → clears
    assert handle.err.text() == ""
    handle.ta.setPlainText("")
    assert handle.err.text() == "Could not parse: check the syntax."  # again
    handle.close()


def test_clearing_the_text_clears_the_stale_render() -> None:
    """``clear_rect`` blanks the render, keeps the size."""
    handle = _open()
    handle.ta.setPlainText(r"1+1")
    assert handle.preview.image is not None
    size = handle.preview.surface_size
    handle.ta.setPlainText("")
    assert handle.preview.image is None  # - no stale render survives
    assert handle.preview.surface_size == size  # the element keeps its size
    handle.close()


def test_garbage_mathml_degrades_without_a_parse_error_like_the_expected_catch() -> None:
    """The tolerant parsers never throw.

``unified_libs.math.mathml`` contains no ``raise``: ``parse_mathml`` recovers, the
    ``current_equation`` fallback stays defensive, and the preview typesets the
recovered equation instead of showing a parse error."""
    handle = _open()
    handle.input_radios[1].setChecked(True)
    handle.ta.setPlainText("<math><mfrac>")  # unclosed element
    assert handle.err.text() == ""  # path, not
    assert handle.preview.image is not None
    expected = MathEquation(root=parse_mathml("<math><mfrac>").root, display=True)
    assert handle.preview.surface_size == _preview_size(expected)
    handle.close()


def test_a_render_failure_surfaces_the_render_error_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``Render error: ${e.message}``."""

    def _boom(_eq: MathEquation, _family: str, _size: float) -> object:
        raise RuntimeError("layout exploded")

    monkeypatch.setattr(equation_editor, "equation_box", _boom)
    handle = _open()
    handle.ta.setPlainText(r"1+1")
    assert handle.err.text() == "Render error: layout exploded"  
    handle.close()


def test_the_text_change_listener_drives_the_live_refresh() -> None:
    """Typing triggers the live refresh through the text-change listener.
``QTest.keyClick`` delivers the key synchronously (the command palette
    precedent) - a stand-in for typing, which is what the text-change
    listener sees."""
    handle = _open()
    assert handle.err.text() == equation_editor.PARSE_ERROR  # +
    QTest.keyClick(handle.ta, Qt.Key.Key_1)
    assert handle.ta.toPlainText() == "1"
    assert handle.err.text() == ""  # update ran via the listener
    handle.update()  # the seam stays reachable and idempotent
    assert handle.err.text() == ""
    handle.close()


def test_the_text_area_is_the_dialog_focus_widget() -> None:
    """``ta.focus`` after the panel opens."""
    handle = _open()
    # Offscreen, ``hasFocus()`` needs an active window; the dialog's focus
    # widget records where the focus landed.
    assert handle.dialog.focusWidget() is handle.ta
    handle.close()


# --- lifecycle ---------------------------------------------------


def test_apply_with_a_valid_equation_calls_on_apply_and_closes() -> None:
    """``onApply(eq)`` then close."""
    applied: list[MathEquation] = []
    handle = _open(applied=applied)
    handle.ta.setPlainText(r"1+1")
    handle.apply.click()
    assert len(applied) == 1  
    assert applied[0].display is True  # - the default Display toggle
    assert applied[0].root == latex_to_math("1+1")  
    assert not handle.dialog.isVisible()  
    handle.close()


def test_apply_with_an_empty_editor_reports_the_fix_message_and_stays_open() -> None:
    """A null equation shows the fix line and does not close."""
    applied: list[MathEquation] = []
    handle = _open(applied=applied, editing=True)
    handle.apply.click()
    assert handle.err.text() == "Fix the MathML before inserting."  
    assert applied == []  # returns before onApply
    assert handle.dialog.isVisible()  # no close() on this path
    handle.close()


def test_cancel_closes_and_close_is_idempotent() -> None:
    """Cancel runs close; close repeats safely."""
    handle = _open()
    assert handle.dialog.isVisible()
    handle.cancel.click()  
    assert not handle.dialog.isVisible()
    handle.close()  # - idempotent
    handle.close()
    assert not handle.dialog.isVisible()
    assert not has_open_surface()


def test_escape_closes_the_equation_editor() -> None:
    """The document Escape handler → close."""
    handle = _open()
    assert has_open_surface()
    handle.dialog.keyPressEvent(
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Escape,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert not handle.dialog.isVisible()
    assert not has_open_surface()


def test_the_os_window_close_closes_the_equation_editor() -> None:
    """Native close path - OS title-bar × → ``closeEvent`` → ``on_window_close``."""
    handle = _open()
    handle.dialog.close()
    assert not handle.dialog.isVisible()
    assert not has_open_surface()


def test_the_editor_is_an_overlay_surface_that_does_not_evict() -> None:
    """The editor is an overlay surface that does not evict."""
    first = _open()
    second = _open()
    assert first.dialog.isVisible()
    assert second.dialog.isVisible()
    assert has_open_surface()
    second.close()
    assert first.dialog.isVisible()
    first.close()
    assert not has_open_surface()


def test_the_widget_seams_expose_the_equation_editor_state() -> None:
    handle = _open()
    assert handle.dialog is handle.shell.dialog
    assert isinstance(handle.ta, QPlainTextEdit)
    assert isinstance(handle.hint, QLabel)
    assert handle.input_mode() == "latex"
    assert handle.display_mode() is True
    handle.update()  # the ``update`` closure stays reachable
    handle.close()
    assert not handle.dialog.isVisible()


# equation_to_mathml_string


def test_equation_to_mathml_string_is_wired_to_the_real_serializer() -> None:
    """``return serializeMathml(eq)``, no guard."""
    assert equation_editor.serialize_mathml is serialize_mathml
    equation = MathEquation(root=latex_to_math(r"\frac{1}{2}"), display=True)
    assert equation_editor.equation_to_mathml_string(equation) == (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mfrac><mn>1</mn><mn>2</mn></mfrac></math>"
    )


def test_equation_to_mathml_string_returns_the_injected_seam_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``return serializeMathml(eq)`` once injected."""
    seen: list[MathEquation] = []

    def _fake(eq: MathEquation) -> str:
        seen.append(eq)
        return "<math/>"

    monkeypatch.setattr(equation_editor, "serialize_mathml", _fake)
    equation = MathEquation(root=latex_to_math("x"), display=False)
    assert equation_editor.equation_to_mathml_string(equation) == "<math/>"
    assert seen == [equation]


def test_switching_latex_to_mathml_uses_the_injected_serialize_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The MathML arm of the conversion, seam-wired."""
    seen: list[MathEquation] = []

    def _fake(eq: MathEquation) -> str:
        seen.append(eq)
        return "<math><mi>z</mi></math>"

    monkeypatch.setattr(equation_editor, "serialize_mathml", _fake)
    handle = _open()
    handle.ta.setPlainText("z")
    handle.input_radios[1].setChecked(True)
    assert handle.ta.toPlainText() == "<math><mi>z</mi></math>"
    assert len(seen) == 1
    assert seen[0].display is True  # ``display: displayMode``
    handle.close()


def test_switching_latex_to_mathml_with_the_real_serializer_matches_the_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The conversion against the REAL serializer."""
    monkeypatch.setattr(equation_editor, "serialize_mathml", serialize_mathml)
    handle = _open()
    handle.ta.setPlainText(r"\frac{1}{2}")
    handle.input_radios[1].setChecked(True)
    assert handle.ta.toPlainText() == (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mfrac><mn>1</mn><mn>2</mn></mfrac></math>"
    )
    handle.close()


def test_equation_to_mathml_string_with_the_real_serializer_matches_the_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Equation to mathml string with the real serializer matches the expected output."""
    monkeypatch.setattr(equation_editor, "serialize_mathml", serialize_mathml)
    equation = MathEquation(root=latex_to_math(r"\frac{1}{2}"), display=False)
    assert equation_editor.equation_to_mathml_string(equation) == (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="inline">'
        "<mfrac><mn>1</mn><mn>2</mn></mfrac></math>"
    )
