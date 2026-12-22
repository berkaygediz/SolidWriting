# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.style_editor_table - the table-style form.

- the controller and init dataclasses - the part table (nine conditions) and border styles -
the border-style labels, re-read at test time - to_hex (#rrggbb or the fallback - regex only)
- mounting and the deep clone of the style - name (enabled only for a new style) and the part
selector - the part-condition helper - the fill controls - the border row, spec builder, edge
setters and four edge buttons - bold, text colour and Auto - part switches rebuild the form
without firing callbacks - the id slug for a new style - read / on_change / dispose
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from solidwriting.model.document import CellBorder, CellBorders
from solidwriting.model.table_styles import (
    TABLE_COND_LABELS,
    TableCondProps,
    TableStyle,
)
from solidwriting.ui.style_editor_table import (
    BORDER_STYLES,
    EDGE_BUTTONS,
    PARTS,
    TableStyleEditorInit,
    mount_table_style_editor,
    slug_table,
    to_hex,
)


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _style() -> TableStyle:
    """A style with two conditional parts (the ones the form edits)."""
    return TableStyle(
        id="TableStyle3",
        name="Grid",
        conds={
            "wholeTable": TableCondProps(
                shading="#d9e2f3",
                borders=CellBorders(
                    top=CellBorder(color="#000000", width_px=1.0, style="single")
                ),
                char={"bold": True},
            ),
            "firstRow": TableCondProps(
                shading="#123456",
                char={"color": "#ff0000"},
            ),
        },
        based_on=None,
        row_band_size=1,
        col_band_size=None,
    )


def _mount(
    style: TableStyle | None = None, *, is_new: bool = False, theme: str = "light"
) -> tuple[QWidget, Any]:
    host = QWidget()
    ctl = mount_table_style_editor(
        host,
        TableStyleEditorInit(style=style or _style(), is_new=is_new),
        theme=theme,
    )
    return host, ctl


def _labels(host: QWidget) -> list[str]:
    return [lab.text() for lab in host.findChildren(QLabel)]


def test_the_table_style_editor_pane_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """No stylesheet at all; the inactive sheet's hexes ride palette roles.

    Both themes are probed on the same roles the inactive sheet spelled out:
    the host pane, a field label, an input's ground/ink/border, the
    ``Formatting`` heading, a form button (rest + hover ground) and the bold
    checkbox."""
    for theme in ("light", "dark"):
        host, ctl = _mount(theme=theme)
        assert host.styleSheet() == "", f"{theme}: the pane wears a sheet"
        labels = {lab.text(): lab for lab in host.findChildren(QLabel)}
        label_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(labels["Style id"], QPalette.ColorRole.WindowText) == label_ink
        heading_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(labels["Formatting"], QPalette.ColorRole.WindowText) == heading_ink

        field_fill, field_text, field_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        assert _hex(ctl.widgets.name_input, QPalette.ColorRole.Base) == field_fill
        assert _hex(ctl.widgets.name_input, QPalette.ColorRole.Text) == field_text
        assert _hex(ctl.widgets.name_input, QPalette.ColorRole.Light) == field_border

        btn_fill, btn_text, btn_hover = (
            ("#ffffff", "#18181b", "#ecece8")
            if theme == "light"
            else ("#30333b", "#dfe1e5", "#3b3f49")
        )
        form = ctl.form
        assert form is not None
        for btn in (form.apply_fill, form.no_fill, form.auto_btn):
            assert _hex(btn, QPalette.ColorRole.Button) == btn_fill
            assert _hex(btn, QPalette.ColorRole.ButtonText) == btn_text
        probe = form.apply_fill
        QCoreApplication.sendEvent(probe, QEvent(QEvent.Type.Enter))  
        assert _hex(probe, QPalette.ColorRole.Button) == btn_hover
        QCoreApplication.sendEvent(probe, QEvent(QEvent.Type.Leave))
        assert _hex(probe, QPalette.ColorRole.Button) == btn_fill

        check_ink = "#1e3a8a" if theme == "light" else "#a9c7ff"
        assert _hex(form.bold, QPalette.ColorRole.Text) == check_ink
        ctl.dispose()


def test_the_parts_list_matches_the_expected_array_in_order() -> None:
    """The nine exposed conditions, corners omitted."""
    assert PARTS == (
        "wholeTable",
        "firstRow",
        "lastRow",
        "firstCol",
        "lastCol",
        "band1Horz",
        "band2Horz",
        "band1Vert",
        "band2Vert",
    )
    assert "nwCell" not in PARTS  # - corners omitted but round-tripping


def test_the_border_styles_match_the_expected_array() -> None:
    """``BORDER_STYLES`` verbatim."""
    assert BORDER_STYLES == ("single", "double", "dashed", "dotted")


def test_the_edge_button_labels_match_the_expected_click_handlers() -> None:
    """The four buttons and the edges they set."""
    assert EDGE_BUTTONS == (
        ("All edges", ("top", "right", "bottom", "left")),
        ("Bottom", ("bottom",)),
        ("Top", ("top",)),
    )


def test_to_hex_keeps_a_six_digit_hex_and_falls_back_otherwise() -> None:
    """Regex only (no canvas round-trip, unlike of text)."""
    assert to_hex("#AABBCC", "#d9e2f3") == "#AABBCC"  # case preserved
    assert to_hex("#abcdef", "#d9e2f3") == "#abcdef"
    assert to_hex(None, "#d9e2f3") == "#d9e2f3"  # falsy → fallback
    assert to_hex("", "#d9e2f3") == "#d9e2f3"
    assert to_hex("#abcde", "#d9e2f3") == "#d9e2f3"  # five digits
    assert to_hex("#1234567", "#d9e2f3") == "#d9e2f3"  # seven digits
    assert to_hex("red", "#d9e2f3") == "#d9e2f3"  # not a #rrggbb literal


def test_the_table_slug_helper_follows_the_expected_regex_chain() -> None:
    """Trim, drop whitespace and non-word characters, then fall back to "TableStyle"."""
    assert slug_table("My Table Style") == "MyTableStyle"
    assert slug_table("  spaced   out  ") == "spacedout"
    assert slug_table("") == "TableStyle"  # fallback when empty
    assert slug_table("   ") == "TableStyle"
    assert slug_table("!!!") == "TableStyle"
    assert slug_table("Ünicode") == "nicode"  # ``\w`` is ASCII


def test_the_name_field_is_enabled_only_for_a_new_style() -> None:
    """``disabled = !isNew`` and the two labels."""
    host_old, ctl_old = _mount()
    assert ctl_old.widgets.name_input.isEnabled() is False  
    assert ctl_old.widgets.name_input.text() == "Grid"  
    assert "Style id" in _labels(host_old)  
    assert "Style name" not in _labels(host_old)

    host_new, ctl_new = _mount(is_new=True)
    assert ctl_new.widgets.name_input.isEnabled() is True
    assert "Style name" in _labels(host_new)
    ctl_old.dispose()
    ctl_new.dispose()


def test_the_part_selector_uses_the_shared_condition_labels() -> None:
    """``TABLE_COND_LABELS[c]`` for every exposed part."""
    host, ctl = _mount()
    sel = ctl.widgets.part_sel
    assert sel.count() == len(PARTS) == 9
    assert [sel.itemText(i) for i in range(sel.count())] == [
        TABLE_COND_LABELS[c] for c in PARTS
    ]
    assert sel.itemData(0) == "wholeTable"  # default
    assert sel.currentIndex() == 0
    assert "Editing part" in _labels(host)  
    assert "Formatting" in _labels(host)  
    ctl.dispose()


def test_mounting_a_style_read_back_unchanged_is_a_round_trip() -> None:
    """The clone reproduces the style verbatim."""
    style = _style()
    host, ctl = _mount(style)
    assert ctl.read() == style  # nothing edited yet
    ctl.dispose()


def test_the_form_seeds_fill_and_text_from_the_current_part() -> None:
    """``cur`` + the ``to_hex`` seeds."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    assert form.fill.value() == "#d9e2f3"  # - wholeTable shading
    assert form.bold.isChecked() is True  
    assert form.text_color.value() == "#202124"  # - wholeTable has no colour
    assert form.b_color.value() == "#000000"  # - always black at build
    assert form.b_width.text() == "1"  
    assert form.b_style.currentData() == "single"  # default first option
    assert form.no_fill.text() == "No fill"  
    assert form.auto_btn.text() == "Auto"  
    ctl.dispose()


def test_switching_part_rebuilds_the_form_without_firing_on_change() -> None:
    """Set the part and rebuild the form, without firing."""
    host, ctl = _mount()
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))

    ctl.widgets.part_sel.setCurrentIndex(1)  # → firstRow
    assert fired == []  # the part switch itself never notifies
    form = ctl.form
    assert form is not None
    assert form.fill.value() == "#123456"  # firstRow's own shading
    assert form.bold.isChecked() is False  # firstRow defines no bold
    assert form.text_color.value() == "#ff0000"  # - firstRow colour
    # - switching parts CREATES the (empty) condition on the clone
    assert ctl.read().conds["firstRow"] == TableCondProps(
        shading="#123456", char={"color": "#ff0000"}
    )
    ctl.dispose()


def test_fill_controls_write_and_clear_the_shading() -> None:
    """Input, Apply fill, No fill."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))

    form.fill.set_value("#ff0000")  # ``fill`` input - never ColorButton.click
    assert ctl.read().conds["wholeTable"].shading == "#ff0000"
    assert fired == [1]

    form.apply_fill.click()  # - re-reads the swatch
    assert ctl.read().conds["wholeTable"].shading == "#ff0000"
    assert fired == [1, 1]

    form.no_fill.click()  # ``delete props.shading``
    assert ctl.read().conds["wholeTable"].shading is None
    assert fired == [1, 1, 1]
    ctl.dispose()


def test_the_border_buttons_write_the_edges_from_the_lazily_read_spec() -> None:
    """``spec`` is read at click time."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    form.b_width.setText("2.5")  # - no listener of its own
    form.b_style.setCurrentIndex(1)  # "double"
    form.b_color.set_value("#ff0000")

    form.edge_btns[0].click()  # "All edges"
    borders = ctl.read().conds["wholeTable"].borders
    assert borders is not None
    expected = CellBorder(color="#ff0000", width_px=2.5, style="double")
    assert borders == CellBorders(
        top=expected, right=expected, bottom=expected, left=expected
    )

    form.edge_btns[1].click()  # "Bottom"
    borders = ctl.read().conds["wholeTable"].borders
    assert borders == CellBorders(bottom=expected)  # - only the named edges
    ctl.dispose()


def test_the_top_button_and_no_borders_button_follow_the_expected_handlers() -> None:
    """One edge, then ``delete props.borders``."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    form.edge_btns[2].click()  # "Top"
    borders = ctl.read().conds["wholeTable"].borders
    assert borders is not None
    assert borders.top is not None
    assert borders.bottom is None and borders.left is None and borders.right is None

    form.no_borders.click()  
    assert ctl.read().conds["wholeTable"].borders is None
    ctl.dispose()


def test_the_border_fields_never_fire_on_their_own() -> None:
    """No listeners: only setting the edges notifies."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))

    form.b_width.setText("3")  
    form.b_style.setCurrentIndex(2)  
    form.b_color.set_value("#00ff00")  
    assert fired == []

    form.edge_btns[0].click()  # fire inside the edge setter
    assert fired == [1]
    ctl.dispose()


def test_the_width_read_falls_back_to_one_pixel() -> None:
    """A blank width falls back to one pixel."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    form.b_width.setText("")  # empty text falls back to 1
    form.edge_btns[0].click()
    borders = ctl.read().conds["wholeTable"].borders
    assert borders is not None and borders.top is not None
    assert borders.top.width_px == 1.0

    form.b_width.setText("0")  # zero → fallback 1 as well
    form.edge_btns[0].click()
    borders = ctl.read().conds["wholeTable"].borders
    assert borders is not None and borders.top is not None
    assert borders.top.width_px == 1.0
    ctl.dispose()


def test_bold_and_text_colour_edit_the_char_delta() -> None:
    """``props.char = {...props.char, … }``."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    assert ctl.read().conds["wholeTable"].char == {"bold": True}  # seeded

    form.bold.setChecked(False)  
    assert ctl.read().conds["wholeTable"].char == {"bold": False}

    form.text_color.set_value("#00ff00")  # - never ColorButton.click
    assert ctl.read().conds["wholeTable"].char == {"bold": False, "color": "#00ff00"}
    ctl.dispose()


def test_the_auto_button_removes_only_the_colour() -> None:
    """``if (props.char) delete props.char.color``."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    assert ctl.read().conds["wholeTable"].char == {"bold": True}

    form.auto_btn.click()  
    assert ctl.read().conds["wholeTable"].char == {"bold": True}  # colour was absent

    form.text_color.set_value("#00ff00")  # now there is one to delete
    assert ctl.read().conds["wholeTable"].char == {"bold": True, "color": "#00ff00"}
    form.auto_btn.click()
    assert ctl.read().conds["wholeTable"].char == {"bold": True}
    ctl.dispose()


def test_the_auto_button_never_invents_a_char_record() -> None:
    """The ``if (props.char)`` guard keeps ``char`` absent."""
    host, ctl = _mount()
    ctl.widgets.part_sel.setCurrentIndex(3)  # firstCol - no conds entry at all
    form = ctl.form
    assert form is not None
    assert ctl.read().conds["firstCol"].char is None  # created it EMPTY
    form.auto_btn.click()
    assert ctl.read().conds["firstCol"].char is None  # still nothing
    ctl.dispose()


def test_read_keeps_the_id_of_an_existing_style_and_the_optional_fields() -> None:
    """A new style uses the slug; an existing style keeps its id."""
    host, ctl = _mount()
    # disables the field for an existing style, so its text-change listener
    # can never rewrite the style name - only a *new* style renames itself.
    assert ctl.widgets.name_input.isEnabled() is False
    read = ctl.read()
    assert read.id == "TableStyle3"
    assert read.name == "Grid"  # - seeded from the style name
    assert read.row_band_size == 1  # - present only when defined
    assert read.col_band_size is None  
    assert read.based_on is None  
    ctl.dispose()


def test_read_slugs_the_name_for_a_new_style() -> None:
    """The slug of the name field for a new style."""
    host, ctl = _mount(is_new=True)
    assert ctl.read().id == "Grid"  # seeded with the style name, the slug keeps it
    ctl.widgets.name_input.setText("Fancy Table")
    assert ctl.read().id == "FancyTable"
    assert ctl.read().name == "Fancy Table"  # - the name comes from the name field
    ctl.widgets.name_input.setText("   ")
    assert ctl.read().id == "TableStyle"
    ctl.dispose()


def test_editing_never_mutates_the_style_it_was_mounted_from() -> None:
    """The clone is what gets edited."""
    style = _style()
    host, ctl = _mount(style)

    form = ctl.form
    assert form is not None
    form.fill.set_value("#ff0000")
    form.bold.setChecked(False)
    form.edge_btns[0].click()
    ctl.widgets.part_sel.setCurrentIndex(1)
    ctl.form.fill.set_value("#000000")
    ctl.read()

    assert style.conds["wholeTable"].shading == "#d9e2f3"  # untouched
    assert style.conds["wholeTable"].char == {"bold": True}
    assert style.conds["wholeTable"].borders == CellBorders(
        top=CellBorder(color="#000000", width_px=1.0, style="single")
    )
    assert style.conds["firstRow"].shading == "#123456"
    assert style.name == "Grid"
    assert set(style.conds) == {"wholeTable", "firstRow"}  # no new parts leaked
    ctl.dispose()


def test_on_change_fires_for_every_editable_table_control() -> None:
    """On change fires for every editable table control."""
    host, ctl = _mount(is_new=True)  # - the name field fires only when editable
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))
    form = ctl.form
    assert form is not None

    ctl.widgets.name_input.setText("Renamed")  
    form.fill.set_value("#ff0000")  
    form.apply_fill.click()  
    form.no_fill.click()  
    form.edge_btns[0].click()  
    form.no_borders.click()  
    form.bold.setChecked(False)  
    form.text_color.set_value("#00ff00")  
    form.auto_btn.click()  
    assert fired == [1] * 9

    ctl.widgets.part_sel.setCurrentIndex(2)  # - no fire
    assert fired == [1] * 9

    ctl.on_change(lambda: fired.append(2))  # - exactly one live callback
    ctl.widgets.name_input.setText("Again")
    assert fired[-1] == 2
    ctl.dispose()


def test_dispose_detaches_the_table_pane_from_the_host() -> None:
    """``dispose`` removes the root."""
    host, ctl = _mount()
    lay = host.layout()
    assert lay is not None and lay.count() == 1  
    ctl.dispose()
    assert lay.count() == 0
    ctl.dispose()  # idempotent
    assert lay.count() == 0


def test_the_table_field_labels_match_the_expected_text() -> None:
    """The table field labels match the expected text."""
    host, ctl = _mount()
    labels = _labels(host)
    for expected in (
        "Style id",  # (existing style)
        "Editing part",  
        "Formatting",  
        "Fill",  
        "Border color",  
        "Width (px)",  
        "Line",  
        "Borders",  
        "Text",  
        "Text color",  
    ):
        assert expected in labels, expected
    buttons = {b.text() for b in host.findChildren(QPushButton)}
    assert {"Apply fill", "No fill", "All edges", "Bottom", "Top", "No borders", "Auto"} <= buttons
    ctl.dispose()


def test_the_mount_builds_exactly_one_root_with_the_expected_class_names() -> None:
    """Root + inner ``sw-te`` + the wrappers."""
    host, ctl = _mount()
    lay = host.layout()
    assert lay is not None and lay.count() == 1  # the host appends the root
    classes = {str(w.objectName() or "") for w in host.findChildren(QWidget)}
    assert "sw-te" in classes  # +
    assert "sw-te-field" in classes  
    assert "sw-te-row" in classes  
    assert "sw-te-btns" in classes  
    assert "sw-te-btn" in classes  
    assert "sw-te-color" in classes  # /
    assert "sw-te-chk" in classes  
    assert "sw-te-h3" in classes  
    ctl.dispose()
