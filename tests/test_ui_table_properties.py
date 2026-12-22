# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.table_properties - the Borders & Shading modal.

- ``interface TablePropertiesInit`` - ``interface TablePropertiesCallbacks`` (the twelve apply
callbacks) - ``const STYLES`` (re-read at test time; MERGE DECISION 1) - table style colours
(now palette roles, probed per theme) - border style and hex colour helpers - shell options,
badge, × tooltip, the live spec + Done guards Borders: spec row, presets, edges , hint +
captions - Shading: fill swatch, Apply Fill / No Fill Table size: width unit select, alignment
trio Cell: vertical alignment trio, text direction Row: height rule/value, the two flags Table
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QFont, QKeyEvent, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSpacerItem,
    QWidget,
)

from solidwriting.editor.commands import BorderEdgeFlags
from solidwriting.model.document import CellBorder, CellMargin, RowHeight, TablePreferredWidth
from solidwriting.ui import paragraph_dialog, table_properties
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface
from solidwriting.ui.table_properties import (
    ALL_FLAGS,
    INSIDE_FLAGS,
    OUTSIDE_FLAGS,
    STYLES,
    TablePropertiesCallbacks,
    TablePropertiesHandle,
    TablePropertiesInit,
    border_line_style,
    show_table_properties,
    to_hex_color,
)

_SECTION_TITLES = ("Borders", "Shading (fill)", "Table size", "Cell", "Row", "Table defaults")


def _flag_keys(flags: BorderEdgeFlags) -> frozenset[str]:
    """Flag keys."""
    pairs = {
        "top": flags.top,
        "right": flags.right,
        "bottom": flags.bottom,
        "left": flags.left,
        "insideH": flags.inside_h,
        "insideV": flags.inside_v,
    }
    return frozenset(k for k, v in pairs.items() if v)


# --- fixtures ----------------------------------------------------------------


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_surface_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


# --- test scaffolding --------------------------------------------------------


def _init(**over: object) -> TablePropertiesInit:
    """``TablePropertiesInit`` with a plain host's seed values."""
    base: dict[str, object] = {
        "color": "#123456",
        "width_px": 1.5,
        "style": "single",
        "shading": None,
        "range_label": "4 cells",
        "multi_cell": True,
        "table_width": None,
        "table_align": "center",
        "v_align": "top",
        "text_dir": "lrTb",
        "row_height": None,
        "cant_split": False,
        "repeat_header": False,
        "table_indent_px": 7.4,
        "has_table_default_borders": False,
        "table_default_shading": None,
        "table_default_cell_margin": None,
    }
    base.update(over)
    return TablePropertiesInit(**base)  # type: ignore[arg-type]


def _open(
    init: TablePropertiesInit | None = None, *, theme: str = "light"
) -> tuple[TablePropertiesHandle, list[tuple]]:
    """Open the dialog with recorders for all twelve callbacks ."""
    calls: list[tuple] = []
    cb = TablePropertiesCallbacks(
        apply_borders=lambda s, e: calls.append(("borders", s, e)),
        apply_shading=lambda f: calls.append(("shading", f)),
        apply_table_width=lambda w: calls.append(("width", w)),
        apply_table_align=lambda a: calls.append(("align", a)),
        apply_v_align=lambda v: calls.append(("v_align", v)),
        apply_text_dir=lambda d: calls.append(("dir", d)),
        apply_row_height=lambda h: calls.append(("row_height", h)),
        apply_row_flag=lambda f, on: calls.append(("flag", f, on)),
        apply_table_indent=lambda px: calls.append(("indent", px)),
        apply_table_default_borders=lambda s: calls.append(("default_borders", s)),
        apply_table_default_shading=lambda f: calls.append(("default_shading", f)),
        apply_table_default_cell_margin=lambda m: calls.append(("default_margin", m)),
    )
    return show_table_properties(
        init if init is not None else _init(), cb, theme=theme  # type: ignore[arg-type]
    ), calls



def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _parts(lay: QLayout) -> list[tuple[str, QWidget | int]]:
    """A layout's children as ``("widget", w)`` / ``("gap", px)`` in order."""
    out: list[tuple[str, QWidget | int]] = []
    for i in range(lay.count()):
        item = lay.itemAt(i)
        widget = item.widget()
        if widget is None:
            assert isinstance(item, QSpacerItem)  # _flush's addSpacing
            out.append(("gap", item.sizeHint().height()))
        else:
            out.append(("widget", widget))
    return out


# --- constants (,, ) --------------------------------------


def test_the_styles_array_is_the_expected_literal_reused_from_paragraph_dialog() -> None:
    """(MERGE DECISION 1) - one STYLES, shared helpers."""
    assert tuple(STYLES) == ("single", "double", "dashed", "dotted")
    assert table_properties.STYLES is paragraph_dialog.STYLES
    assert table_properties.border_line_style is paragraph_dialog.border_line_style
    assert table_properties.to_hex_color is paragraph_dialog.to_hex_color


def test_the_merged_style_helpers_keep_their_reference_behaviour() -> None:
    """``border_line_style`` + ``to_hex_color``."""
    assert border_line_style("double") == "double"
    assert border_line_style("dashed") == "dashed"
    assert border_line_style("dotted") == "dotted"
    assert border_line_style("single") == "solid"  # the default branch
    assert to_hex_color("#AABBCC") == "#aabbcc"  # lower-cased
    assert to_hex_color("#AbC") == "#aabbcc"  # 3-hex expansion
    assert to_hex_color("red") == "#000000"  # the fallback


def test_the_preset_and_edge_flag_sets_are_the_expected_object_literals() -> None:
    """The ``{ …: true }`` literals."""
    assert _flag_keys(ALL_FLAGS) == frozenset(
        ("top", "right", "bottom", "left", "insideH", "insideV")
    )
    assert _flag_keys(OUTSIDE_FLAGS) == {"top", "right", "bottom", "left"}
    assert _flag_keys(INSIDE_FLAGS) == {"insideH", "insideV"}


# --- shell, badge, title ------------------------------------------


def test_the_table_properties_dialog_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """The table properties dialog wears no stylesheet and paints from the palette.

    Both themes are probed on the roles the inactive sheet spelled out: the
    panel ground, the head ground + title ink, the badge pair, a number
    field's ground/ink/border, a regular button, the active toggle twin, the
    primary Done button, the hint ink, the section-title ink and both preview
    frames' border specs.

    The one exemption is the ``ColorButton`` swatch: ``dialog_shell`` (outside
    this dialog) repaints its ground through ``set_value``, so the swatches are
    not part of the no-sheet probe."""
    for theme, ground, head in (
        ("light", "#f7f7f5", "#f1f1ee"),
        ("dark", "#1e1f22", "#18191c"),
    ):
        handle, calls = _open(theme=theme)
        assert handle.dialog.styleSheet() == "", f"{theme}: dialog wears a sheet"
        assert handle.badge.styleSheet() == "", f"{theme}: badge wears a sheet"
        assert handle.preview_box.styleSheet() == "", f"{theme}: preview wears a sheet"
        assert _hex(handle.dialog, QPalette.ColorRole.Window) == ground
        # NATIVE TITLE BAR: the extras head keeps its ground, but the title
        # label + in-dialog × are inactive (frameless-era chrome).
        assert _hex(handle.shell.head, QPalette.ColorRole.Window) == head
        assert handle.shell.title_el is None, f"{theme}: retired title is back"
        assert handle.shell.close_btn is None, f"{theme}: retired in-dialog × is back"
        assert handle.dialog.windowTitle() == "Borders & Shading"
        badge_fill, badge_text = (
            ("#e8f0fe", "#1e3a8a") if theme == "light" else ("#2e436e", "#a9c7ff")
        )
        assert _hex(handle.badge, QPalette.ColorRole.Window) == badge_fill
        assert _hex(handle.badge, QPalette.ColorRole.WindowText) == badge_text
        field_fill, field_text, field_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        for widget in (handle.width_in, handle.style_sel, handle.unit_sel):
            assert _hex(widget, QPalette.ColorRole.Base) == field_fill
            assert _hex(widget, QPalette.ColorRole.Text) == field_text
            assert _hex(widget, QPalette.ColorRole.Light) == field_border
        btn_fill, btn_text, btn_edge = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#30333b", "#dfe1e5", "#8a93a2")
        )
        assert _hex(handle.preset_btns["All"], QPalette.ColorRole.Button) == btn_fill
        assert _hex(handle.preset_btns["All"], QPalette.ColorRole.ButtonText) == btn_text
        assert _hex(handle.preset_btns["All"], QPalette.ColorRole.Light) == btn_edge
        active_fill, active_edge, active_text = (
            ("#1d4ed8", "#1d4ed8", "#ffffff")
            if theme == "light"
            else ("#548af7", "#7cb0ff", "#0b1220")
        )
        center = handle.align_btns["center"]
        assert center.property("active") is True
        assert _hex(center, QPalette.ColorRole.Button) == active_fill
        assert _hex(center, QPalette.ColorRole.Light) == active_edge
        assert _hex(center, QPalette.ColorRole.ButtonText) == active_text
        assert _hex(handle.done, QPalette.ColorRole.Button) == (
            "#1d4ed8" if theme == "light" else "#548af7"
        )
        assert _hex(handle.done, QPalette.ColorRole.ButtonText) == (
            "#ffffff" if theme == "light" else "#0b1220"
        )
        assert _hex(handle.hint, QPalette.ColorRole.WindowText) == (
            "#52525b" if theme == "light" else "#b0b7c3"
        )
        title_lab = handle.sections[0].layout().itemAt(0).widget()
        assert isinstance(title_lab, QLabel)
        assert _hex(title_lab, QPalette.ColorRole.WindowText) == (
            "#52525b" if theme == "light" else "#b0b7c3"
        )
        wrap_edge = "#d4d4d8" if theme == "light" else "#3c4049"
        assert handle.preview_wrap.border_spec == f"1px dashed {wrap_edge}"
        assert handle.preview_box.border_spec == "1.5px solid #123456"
        handle.close()
        assert calls == []


def test_the_badge_rides_alone_in_the_extras_head() -> None:
    """The badge rides alone in the extras head.

NATIVE TITLE BAR: the head holds only the badge content row now - the
    title label (flex:1) and the close button with its ``Close (Esc)`` tooltip
    are inactive frameless-era chrome; the window name rides ``windowTitle``."""
    h, calls = _open(_init(range_label="12 cells"))
    assert h.badge.text() == "12 cells"
    assert h.badge.objectName() == "sw-tbl-badge"  
    head = h.shell.head_layout
    assert head is not None
    assert head.count() == 1  # no title, no × - badge only
    assert head.itemAt(0).widget() is h.badge  # ``headExtras: [badge]``
    assert h.shell.title_el is None
    assert h.shell.close_btn is None
    assert h.dialog.windowTitle() == "Borders & Shading"  
    assert head.spacing() == 10  # reference ``gap:10px``
    head_m = head.contentsMargins()
    assert (head_m.left(), head_m.top(), head_m.right(), head_m.bottom()) == (14, 11, 14, 11)
    body_m = h.shell.body_layout.contentsMargins()
    assert (body_m.left(), body_m.top(), body_m.right(), body_m.bottom()) == (16, 14, 16, 14)
    assert h.dialog.minimumWidth() == h.dialog.maximumWidth() == 420  # styling
    assert calls == []
    h.close()


def test_the_body_holds_the_six_reference_sections_in_order() -> None:
    """The body holds the six sections in order."""
    h, _ = _open()
    body = h.shell.body_layout
    assert body.count() == 6
    assert body.spacing() == 16  # reference ``gap:16px``
    titles: list[str] = []
    caps = QFont.Capitalization.AllUppercase  # Capitalization
    for i, section in enumerate(h.sections):
        assert body.itemAt(i).widget() is section
        lay = section.layout()
        assert lay is not None
        first = lay.itemAt(0).widget()
        assert isinstance(first, QLabel)
        assert first.objectName() == "sw-tbl-section-title"
        assert first.font().capitalization() == caps  
        titles.append(first.text())
    assert tuple(titles) == _SECTION_TITLES  
    h.close()


def test_the_borders_section_children_use_the_expected_margin_cascade() -> None:
    """The borders section children use the expected margin cascade."""
    h, _ = _open()
    parts = _parts(h.sections[0].layout())
    kinds = [kind for kind, _ in parts]
    assert kinds == [
        "widget", "gap", "widget", "gap", "widget", "gap", "widget",
        "gap", "widget", "widget", "gap", "widget",
    ]
    gaps = [value for kind, value in parts if kind == "gap"]
    assert gaps == [8, 6, 2, 4, 4]  # title 8, spec 10-4, hint 2, caption 4, …
    widgets = [value for kind, value in parts if kind == "widget"]
    assert isinstance(widgets[0], QLabel) and widgets[0].text() == "Borders"
    assert widgets[1] is h.width_in.parentWidget().parentWidget()  # specRow
    assert widgets[2] is h.hint  
    assert isinstance(widgets[3], QLabel) and widgets[3].text() == "Apply borders to"
    assert widgets[4] is h.preset_btns["All"].parentWidget()  # presetRow
    assert isinstance(widgets[5], QLabel) and widgets[5].text() == "Individual edges"
    assert widgets[6] is h.edge_btns["Top"].parentWidget()  # edgeRow
    h.close()


def test_the_dialog_wears_no_stylesheet_at_all() -> None:
    """No stylesheet option is handed to the shell and none is applied.
    The inactive sheet's selectors are all palette-painted now, so nothing reaches the dialog
    sheet - the modal ground comes from the theme instead."""
    h, _ = _open()
    assert h.dialog.styleSheet() == ""
    assert h.shell.head.styleSheet() == ""
    assert h.preview_wrap.styleSheet() == ""
    assert h.preview_box.styleSheet() == ""
    assert _hex(h.dialog, QPalette.ColorRole.Window) == "#f7f7f5"
    h.close()

    dark, _ = _open(theme="dark")
    assert dark.dialog.styleSheet() == ""
    assert _hex(dark.dialog, QPalette.ColorRole.Window) == "#1e1f22"
    dark.close()


# --- Borders -------------------------------------------------------


def test_the_spec_row_seeds_color_width_style_and_live_preview() -> None:
    """Spec controls, seeding, ``refreshPreview``."""
    h, calls = _open(_init(color="#123456", width_px=0.5, style="dashed"))
    assert h.color_btn.value() == "#123456"  # ``to_hex_color(color)``
    assert h.color_btn.toolTip() == "Line color"  
    assert h.width_in.text() == "0.5"  # inches, no trailing zeros
    assert [h.style_sel.itemData(i) for i in range(h.style_sel.count())] == list(STYLES)
    assert [h.style_sel.itemText(i) for i in range(h.style_sel.count())] == [
        "Single", "Double", "Dashed", "Dotted",
    ]  # title-cased style names
    assert h.style_sel.currentData() == "dashed"
    # - the border width is max(1, widthPx) px, then style and colour
    assert h.preview_box.border_spec == "1px dashed #123456"
    # - Color, Width (px), Style, preview
    spec_row = h.width_in.parentWidget().parentWidget()
    labels = []
    for i in range(3):
        piece = spec_row.layout().itemAt(i).widget()
        assert piece is not None
        lab = piece.layout().itemAt(0).widget()  # type: ignore[union-attr]
        assert isinstance(lab, QLabel)
        labels.append(lab.text())
    assert labels == ["Color", "Width (px)", "Style"]
    assert spec_row.layout().itemAt(3).widget() is h.preview_wrap
    assert calls == []
    h.close()


def test_the_border_width_field_rejects_bad_entries_and_keeps_the_last_valid_value() -> None:
    """A finite positive value then re-seeds."""
    h, calls = _open(_init(width_px=1.5))
    for bad in ("0", "-2", "abc", "0x10", "1_0", ""):
        h.width_in.setText(bad)
        h.width_in.editingFinished.emit()
        assert h.width_in.text() == "1.5"  # inches, no trailing zeros
        assert h.preview_box.border_spec == "1.5px solid #123456"
    assert calls == []  # a spec tweak alone never calls back
    h.width_in.setText("3.25")
    h.width_in.editingFinished.emit()
    assert h.width_in.text() == "3.25"
    assert h.preview_box.border_spec == "3.25px solid #123456"
    h.close()
    assert calls == []  # closing with × discards the tweak (only Done commits)


def test_the_style_select_drives_the_live_spec_and_preview() -> None:
    """The change handler refreshes the preview."""
    h, calls = _open(_init(style="single"))
    h.style_sel.setCurrentIndex(h.style_sel.findData("dotted"))
    assert h.preview_box.border_spec == "1.5px dotted #123456"
    assert calls == []  # still just a touched spec, not an apply
    h.done.click()
    assert calls == [
        ("borders", CellBorder(color="#123456", width_px=1.5, style="dotted"), ALL_FLAGS),
    ]
    assert h.dialog.isVisible() is False


def test_the_four_preset_buttons_apply_the_expected_flag_sets() -> None:
    """All / Outside / (Inside) / None."""
    h, calls = _open(_init(width_px=1.5, style="double"))
    spec = CellBorder(color="#123456", width_px=1.5, style="double")
    h.preset_btns["All"].click()
    h.preset_btns["Outside"].click()
    h.preset_btns["None"].click()
    assert calls == [
        ("borders", spec, ALL_FLAGS),  
        ("borders", spec, OUTSIDE_FLAGS),  
        ("borders", None, ALL_FLAGS),  
    ]
    assert h.preset_btns["All"].text() == "All"  # labels
    assert h.preset_btns["Outside"].text() == "Outside"
    assert h.preset_btns["Inside"].text() == "Inside"
    assert h.preset_btns["None"].text() == "None"
    h.close()


def test_the_inside_preset_and_interior_edges_need_a_multi_cell_range() -> None:
    """``init.multiCell`` gates interior work."""
    single, _ = _open(_init(multi_cell=False))
    assert not single.preset_btns["Inside"].isEnabled()
    assert not single.edge_btns["Inside H"].isEnabled()
    assert not single.edge_btns["Inside V"].isEnabled()
    for label in ("All", "Outside", "None"):
        assert single.preset_btns[label].isEnabled()
    for label in ("Top", "Bottom", "Left", "Right"):
        assert single.edge_btns[label].isEnabled()
    single.close()

    multi, calls = _open(_init(multi_cell=True, style="single"))
    assert multi.preset_btns["Inside"].isEnabled()
    assert multi.edge_btns["Inside H"].isEnabled()
    assert multi.edge_btns["Inside V"].isEnabled()
    multi.preset_btns["Inside"].click()
    assert calls == [
        ("borders", CellBorder(color="#123456", width_px=1.5, style=None), INSIDE_FLAGS),
    ]
    multi.close()


def test_the_six_edge_buttons_apply_exactly_one_flag_each() -> None:
    """One ``edgeBtn`` per cell-rectangle role."""
    h, calls = _open()
    spec = CellBorder(color="#123456", width_px=1.5, style=None)
    labels = ("Top", "Bottom", "Left", "Right", "Inside H", "Inside V")
    expected = {
        "Top": BorderEdgeFlags(top=True),
        "Bottom": BorderEdgeFlags(bottom=True),
        "Left": BorderEdgeFlags(left=True),
        "Right": BorderEdgeFlags(right=True),
        "Inside H": BorderEdgeFlags(inside_h=True),
        "Inside V": BorderEdgeFlags(inside_v=True),
    }
    for label in labels:
        before = len(calls)
        assert h.edge_btns[label].text() == label  # labels
        h.edge_btns[label].click()
        assert calls[before:] == [("borders", spec, expected[label])]
        assert _flag_keys(expected[label]) == frozenset(
            {"top"} if label == "Top"
            else {"bottom"} if label == "Bottom"
            else {"left"} if label == "Left"
            else {"right"} if label == "Right"
            else {"insideH"} if label == "Inside H"
            else {"insideV"}
        )
    h.close()


def test_the_hint_and_the_two_borders_captions() -> None:
    """The hint and both ``sw-tbl-caption`` labels."""
    h, _ = _open()
    assert h.hint.text() == (
        "Pick a target to apply now, or set the options above and click Done."
    )  
    assert h.hint.objectName() == "sw-tbl-hint"  
    captions = [
        w.text()
        for i in range(h.sections[0].layout().count())
        if isinstance(w := h.sections[0].layout().itemAt(i).widget(), QLabel)
        and w.objectName() == "sw-tbl-caption"
    ]
    assert captions == ["Apply borders to", "Individual edges"]  
    h.close()


# --- Shading -------------------------------------------------------


def test_the_shading_row_offers_apply_fill_and_no_fill() -> None:
    """Swatch seeding, Apply Fill, No Fill."""
    h, calls = _open(_init(shading="#AABBCC"))
    assert h.fill_btn.value() == "#aabbcc"  # the hex colour from the model
    assert h.apply_fill.text() == "Apply Fill"  
    assert h.no_fill.text() == "No Fill"  
    h.apply_fill.click()
    h.no_fill.click()
    assert calls == [("shading", "#aabbcc"), ("shading", None)]
    h.close()

    none, _ = _open(_init(shading=None))
    assert none.fill_btn.value() == "#ffffff"  # default white
    none.close()


# --- Table size ----------------------------------------------------


def test_the_width_unit_select_starts_at_full_and_disables_the_value_field() -> None:
    """``full`` seeds empty and locks the field."""
    h, calls = _open(_init(table_width=None))
    assert [h.unit_sel.itemData(i) for i in range(h.unit_sel.count())] == ["full", "pct", "in"]
    assert [h.unit_sel.itemText(i) for i in range(h.unit_sel.count())] == [
        "Full width", "% of page", "Inches",
    ]  
    assert h.unit_sel.currentData() == "full"  
    assert h.width_val_in.text() == ""  
    assert not h.width_val_in.isEnabled()  # disabled until the unit allows a value
    h.unit_sel.setCurrentIndex(h.unit_sel.findData("in"))  # applies live
    assert h.width_val_in.isEnabled()  # sync runs before applyWidth
    assert calls == []  # empty text is 0, so the > 0 guard returns early
    h.width_val_in.setText("2")
    h.width_val_in.editingFinished.emit()
    assert calls == [("width", TablePreferredWidth(type="px", value=192.0))]  # ×96
    h.close()


def test_the_width_seeds_from_the_preferred_width_with_number_formatting() -> None:
    """The width seeds from the preferred width with number formatting."""
    pct, _ = _open(_init(table_width=TablePreferredWidth(type="pct", value=42.6)))
    assert pct.unit_sel.currentData() == "pct"  
    assert pct.width_val_in.text() == "43"  # half-up rounding of 42.6
    pct.close()

    half, _ = _open(_init(table_width=TablePreferredWidth(type="px", value=12.0)))
    assert half.unit_sel.currentData() == "in"  
    # 12 / 96 formatted to two decimals is "0.13": the exact half rounds UP, which
    # plain ``f"{v:.2f}"`` would render as ``"0.12"`` (banker's rounding).
    assert half.width_val_in.text() == "0.13"
    half.close()

    integral, _ = _open(_init(table_width=TablePreferredWidth(type="pct", value=50.0)))
    assert integral.width_val_in.text() == "50"  # whole number, no trailing .0
    integral.close()


def test_the_width_value_applies_live_with_pct_clamp_and_inch_conversion() -> None:
    """``applyWidth`` + the unit-change handler."""
    h, calls = _open(_init(table_width=TablePreferredWidth(type="pct", value=50.0)))
    h.width_val_in.setText("150")
    h.width_val_in.editingFinished.emit()
    assert calls[-1] == ("width", TablePreferredWidth(type="pct", value=100.0))  # clamp
    h.width_val_in.setText("42.6")
    h.width_val_in.editingFinished.emit()
    assert calls[-1] == ("width", TablePreferredWidth(type="pct", value=42.6))  # no rounding
    before = len(calls)
    for bad in ("0", "-1", "abc"):
        h.width_val_in.setText(bad)
        h.width_val_in.editingFinished.emit()
    assert len(calls) == before  # guard
    h.unit_sel.setCurrentIndex(h.unit_sel.findData("in"))  # live apply
    assert len(calls) == before  # ``"abc"`` still in the field → guard holds
    h.width_val_in.setText("2")
    h.width_val_in.editingFinished.emit()
    assert calls[-1] == ("width", TablePreferredWidth(type="px", value=192.0))
    h.unit_sel.setCurrentIndex(h.unit_sel.findData("full"))
    assert calls[-1] == ("width", None)  # ``full`` → None
    h.close()


def test_the_alignment_trio_toggles_the_active_class_and_applies() -> None:
    """The alignment trio toggles the active class and applies."""
    h, calls = _open(_init(table_align="center"))
    assert set(h.align_btns) == {"left", "center", "right"}
    assert [h.align_btns[k].text() for k in ("left", "center", "right")] == [
        "Left", "Center", "Right",
    ]  
    assert h.align_btns["center"].property("active") is True
    assert h.align_btns["left"].property("active") is not True
    assert h.align_btns["right"].property("active") is not True
    h.align_btns["right"].click()
    assert calls == [("align", "right")]  
    assert h.align_btns["right"].property("active") is True
    assert h.align_btns["center"].property("active") is not True
    h.close()


# --- Cell ----------------------------------------------------------


def test_the_vertical_alignment_trio_toggles_the_active_class_and_applies() -> None:
    """The vAlign trio mirrors the align trio."""
    h, calls = _open(_init(v_align="bottom"))
    assert set(h.v_align_btns) == {"top", "center", "bottom"}
    assert [h.v_align_btns[k].text() for k in ("top", "center", "bottom")] == [
        "Top", "Center", "Bottom",
    ]  
    assert h.v_align_btns["bottom"].property("active") is True
    h.v_align_btns["top"].click()
    assert calls == [("v_align", "top")]  
    assert h.v_align_btns["top"].property("active") is True
    assert h.v_align_btns["bottom"].property("active") is not True
    h.close()


def test_the_direction_select_offers_the_three_reference_values_and_applies() -> None:
    """The ``dirSelect`` options and change handler."""
    h, calls = _open(_init(text_dir="tbRl"))
    assert [h.dir_sel.itemData(i) for i in range(h.dir_sel.count())] == ["lrTb", "tbRl", "btLr"]
    assert [h.dir_sel.itemText(i) for i in range(h.dir_sel.count())] == [
        "Horizontal", "Rotate 90°", "Rotate 270°",
    ]  
    assert h.dir_sel.currentData() == "tbRl"  
    h.dir_sel.setCurrentIndex(h.dir_sel.findData("btLr"))
    assert calls == [("dir", "btLr")]  
    h.close()


# --- Row -----------------------------------------------------------


def test_the_row_height_rule_syncs_the_value_field_and_applies() -> None:
    """The ``disabled`` sync + live apply."""
    h, calls = _open(_init(row_height=None))
    assert h.height_rule.currentData() == "none"  
    assert h.height_val.text() == ""  
    assert not h.height_val.isEnabled()  # ``syncHeightDisabled``
    h.height_rule.setCurrentIndex(h.height_rule.findData("atLeast"))  
    assert h.height_val.isEnabled()
    assert calls == []  # empty field → ``isFinite(0)`` fails the ``> 0`` guard
    h.height_val.setText("20")
    h.height_val.editingFinished.emit()
    assert calls == [("row_height", RowHeight(value=20.0, rule="atLeast"))]  
    h.height_rule.setCurrentIndex(h.height_rule.findData("none"))
    assert calls[-1] == ("row_height", None)  
    assert not h.height_val.isEnabled()
    h.height_rule.setCurrentIndex(h.height_rule.findData("exact"))
    before = len(calls)
    h.height_val.setText("0")
    h.height_val.editingFinished.emit()
    assert len(calls) == before  # guard
    h.height_val.setText("12.5")
    h.height_val.editingFinished.emit()
    assert calls[-1] == ("row_height", RowHeight(value=12.5, rule="exact"))
    h.close()


def test_the_row_seeds_the_rounded_height_and_the_rule() -> None:
    """The row seeds the rounded height and the rule."""
    h, _ = _open(_init(row_height=RowHeight(value=20.6, rule="exact")))
    assert h.height_rule.currentData() == "exact"
    assert h.height_val.text() == "21"  # ``rounded integer text for 20.6``
    assert [h.height_rule.itemText(i) for i in range(h.height_rule.count())] == [
        "Auto", "At least", "Exactly",
    ]  
    h.close()


def test_the_two_row_flags_apply_their_reference_names() -> None:
    """The checkbox pair and its flag keys."""
    h, calls = _open(_init(cant_split=True, repeat_header=False))
    keep = h.row_flags["cantSplit"]
    repeat = h.row_flags["repeatHeader"]
    assert keep.text() == "Keep row together"  
    assert repeat.text() == "Repeat as header row"  
    assert keep.isChecked() is True
    assert repeat.isChecked() is False
    assert calls == []  # seeding does not fire ``change`` ( is post-seed)
    keep.setChecked(False)
    repeat.setChecked(True)
    assert calls == [("flag", "cantSplit", False), ("flag", "repeatHeader", True)]
    h.close()


# --- Table defaults ------------------------------------------------


def test_the_indent_field_seeds_rounded_and_guards_non_positive_to_zero() -> None:
    """The indent field seeds rounded and guards non positive to zero."""
    h, calls = _open(_init(table_indent_px=7.4))
    assert h.indent_in.text() == "7"  # ``rounded integer text``
    h.indent_in.setText("3.5")
    h.indent_in.editingFinished.emit()
    assert calls[-1] == ("indent", 3.5)
    for bad in ("0", "-4", "abc", ""):
        h.indent_in.setText(bad)
        h.indent_in.editingFinished.emit()
        assert calls[-1] == ("indent", 0.0)  # ternary's else branch
    h.close()


def test_the_default_border_caption_variants_come_from_the_expected_source() -> None:
    """The two default border caption strings."""
    without = "Default borders: all edges, from the Borders spec above"
    with_set = without + " (currently set)"
    on, _ = _open(_init(has_table_default_borders=True))
    assert on.default_border_cap.text() == with_set
    on.close()
    off, _ = _open(_init(has_table_default_borders=False))
    assert off.default_border_cap.text() == without
    off.close()


def test_the_default_border_and_shading_buttons_apply_or_clear() -> None:
    """Apply (spec) / Clear (None) pairs."""
    h, calls = _open(_init(style="dashed", table_default_shading="#AABBCC"))
    assert set(h.default_border_btns) == {"Apply", "Clear"}
    assert set(h.default_shading_btns) == {"Apply", "Clear"}
    assert h.default_shading_fill.value() == "#aabbcc"  
    spec = CellBorder(color="#123456", width_px=1.5, style="dashed")
    h.default_border_btns["Apply"].click()
    h.default_border_btns["Clear"].click()
    h.default_shading_btns["Apply"].click()
    h.default_shading_btns["Clear"].click()
    assert calls == [
        ("default_borders", spec),  
        ("default_borders", None),  
        ("default_shading", "#aabbcc"),  
        ("default_shading", None),  
    ]
    h.close()


def test_the_default_margin_fields_seed_rounded_and_apply_together() -> None:
    """``mkMargin`` seeding + the shared guard."""
    h, calls = _open(
        _init(table_default_cell_margin=CellMargin(top=4.6, right=0.0, bottom=2.0, left=9.4))
    )
    assert {k: v.text() for k, v in h.margin_inputs.items()} == {
        "T": "5", "R": "0", "B": "2", "L": "9",
    }  # ``rounded integer text`` per field
    h.margin_inputs["T"].setText("7")
    h.margin_inputs["T"].editingFinished.emit()
    assert calls[-1] == (
        "default_margin",
        CellMargin(top=7.0, right=0.0, bottom=2.0, left=9.0),
    )  # - one payload, all four fields
    for bad, expected in (("-3", 0.0), ("", 0.0), ("junk", 0.0), ("2.5", 2.5)):
        h.margin_inputs["L"].setText(bad)
        h.margin_inputs["L"].editingFinished.emit()
        got = calls[-1][1]
        assert isinstance(got, CellMargin)
        assert (got.top, got.right, got.bottom, got.left) == (7.0, 0.0, 2.0, expected)
    h.close()


def test_the_clear_margins_button_passes_none() -> None:
    """The clear margins button passes None."""
    h, calls = _open(_init(table_default_cell_margin=CellMargin(top=1.0, right=1.0,
                                                               bottom=1.0, left=1.0)))
    assert h.clear_margins.text() == "Clear margins"
    h.clear_margins.click()
    assert calls == [("default_margin", None)]
    h.close()


# --- Footer + Done -------------------------------------------------


def test_the_footer_is_a_stretch_followed_by_the_primary_done_button() -> None:
    """The footer is a stretch followed by the primary done button."""
    h, _ = _open()
    foot = h.shell.foot_layout
    assert foot.count() == 2
    assert foot.itemAt(0).widget() is None  
    assert foot.itemAt(1).widget() is h.done
    assert h.done.text() == "Done"  
    assert h.done.objectName() == "sw-tbl-btn" and h.done.property("primary") is True  
    assert h.done.height() == 30  # styling
    assert foot.spacing() == 8  # reference ``gap:8px``
    m = foot.contentsMargins()
    assert (m.left(), m.top(), m.right(), m.bottom()) == (16, 11, 16, 11)  # reference padding
    h.close()


def test_done_commits_a_tweaked_spec_and_fill_then_closes() -> None:
    """Both touched-and-not-applied guards fire."""
    h, calls = _open()
    h.width_in.setText("5")
    h.width_in.editingFinished.emit()  # tweaked, no preset clicked
    h.fill_btn.set_value("#ff00ff")  # never the modal picker
    assert calls == []
    h.done.click()
    assert calls == [
        ("borders", CellBorder(color="#123456", width_px=5.0, style=None), ALL_FLAGS),
        ("shading", "#ff00ff"),
    ]
    assert h.dialog.isVisible() is False
    assert not has_open_surface()


def test_done_stays_silent_once_a_preset_or_fill_button_already_applied() -> None:
    """``!bordersApplied`` / ``!shadingApplied``."""
    h, calls = _open()
    h.preset_btns["All"].click()
    h.width_in.setText("5")
    h.width_in.editingFinished.emit()  # touched, but a preset already applied
    h.no_fill.click()
    h.fill_btn.set_value("#ff00ff")  # touched, but Apply/No Fill already applied
    assert len(calls) == 2
    h.done.click()
    assert len(calls) == 2  # no double-apply
    assert h.dialog.isVisible() is False
    assert not has_open_surface()


def test_escape_and_the_native_close_release_the_surface() -> None:
    """DialogShell - Escape / OS × close; close is idempotent.

Close paths: the in-dialog × is inactive, so the second leg drives the
    native title-bar × (``closeEvent`` → ``on_window_close``)."""
    h, _ = _open()
    assert has_open_surface()
    h.dialog.keyPressEvent(
        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert h.dialog.isVisible() is False
    assert not has_open_surface()

    h2, _ = _open()
    h2.dialog.close()
    assert h2.dialog.isVisible() is False
    assert not has_open_surface()

    h3, _ = _open()
    h3.close()
    h3.close()  # idempotent
    assert not has_open_surface()


# --- Handle surface -----------------------------------------------------------


def test_the_handle_exposes_every_built_widget() -> None:
    h, _ = _open()
    assert isinstance(h, TablePropertiesHandle)
    assert h.dialog is h.shell.dialog
    assert len(h.sections) == 6
    assert isinstance(h.badge, QLabel)
    assert isinstance(h.hint, QLabel)
    assert isinstance(h.width_in, QLineEdit)
    assert isinstance(h.width_val_in, QLineEdit)
    assert isinstance(h.style_sel, QComboBox)
    assert isinstance(h.unit_sel, QComboBox)
    assert isinstance(h.done, QPushButton)
    assert set(h.preset_btns) == {"All", "Outside", "Inside", "None"}
    assert set(h.edge_btns) == {"Top", "Bottom", "Left", "Right", "Inside H", "Inside V"}
    assert set(h.align_btns) == {"left", "center", "right"}
    assert set(h.v_align_btns) == {"top", "center", "bottom"}
    assert set(h.row_flags) == {"cantSplit", "repeatHeader"}
    assert set(h.margin_inputs) == {"T", "R", "B", "L"}
    assert set(h.default_border_btns) == {"Apply", "Clear"}
    assert set(h.default_shading_btns) == {"Apply", "Clear"}
    assert h.default_border_cap is not None and h.default_shading_cap is not None
    assert h.default_margin_cap is not None and h.clear_margins is not None
    h.close()


def test_no_apply_callback_fires_when_the_dialog_opens() -> None:
    """Construction only wires listeners."""
    _, calls = _open()
    assert calls == []


def test_the_fixed_layout_sizes_are_set_programmatically() -> None:
    """The fixed style sizes are set programmatically."""
    h, _ = _open()
    assert h.width_in.size() == QSize(56, 28)  # 56×28 px
    assert h.width_val_in.size() == QSize(56, 28)
    assert h.style_sel.height() == 28  # 28 px tall
    assert h.unit_sel.height() == 28
    assert h.height_rule.height() == 28
    assert h.color_btn.size() == QSize(28, 28)  # 28×28 px swatch
    assert h.fill_btn.size() == QSize(28, 28)
    assert h.preview_wrap.size() == QSize(108, 72)  # styling
    assert h.preview_box.size() == QSize(64, 40)  # styling
    assert all(b.height() == 30 for b in h.preset_btns.values())  # styling
    assert all(b.height() == 30 for b in h.edge_btns.values())
    assert h.done.height() == 30
    h.close()


def test_the_label_row_gaps_are_six_for_rows_and_zero_for_spec_labels() -> None:
    """The label row gaps are six for rows and zero for spec labels."""
    h, _ = _open()

    for field in (h.width_in, h.height_val, h.indent_in, h.margin_inputs["T"]):
        lay = field.parentWidget().layout()
        assert lay is not None and lay.spacing() == 0
    # ``.sw-tbl-row label{gap:6px}`` (styling) - the Fill piece of the shading row.
    fill_lay = h.default_shading_fill.parentWidget().layout()
    assert fill_lay is not None and fill_lay.spacing() == 6
    # Container gaps: ``.sw-tbl-row`` 10px (styling), ``.sw-tbl-spec`` 14px.
    spec_row = h.width_in.parentWidget().parentWidget()
    assert spec_row.layout() is not None and spec_row.layout().spacing() == 14
    row = h.default_shading_fill.parentWidget().parentWidget()
    assert row.layout() is not None and row.layout().spacing() == 10
    h.close()


def test_the_number_fields_follow_the_html_valid_number_grammar() -> None:
    """``_NUMBER_RE`` rejects what a ``type=number`` field can't hold."""
    h, calls = _open(_init(table_indent_px=7))
    for bad in ("0x10", "1_0", "Infinity", "1e400", " "):
        h.indent_in.setText(bad)
        h.indent_in.editingFinished.emit()
        assert calls[-1] == ("indent", 0.0)
    for good, expected in (("+2.5", 2.5), ("1e1", 10.0), (".5", 0.5)):
        h.indent_in.setText(good)
        h.indent_in.editingFinished.emit()
        assert calls[-1] == ("indent", expected)
    h.close()
