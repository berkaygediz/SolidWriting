# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Style Manager text form.

- the controller and init dataclasses - the native palette and the field/option helpers -
px_to_pt (round half up) and pt_to_px - to_hex (#rrggbb preserved, else the palette
round-trip, else #000000) - mounting: the paragraph flag, own partials, character/paragraph
merges, and the defined character/paragraph sets - Identity: name and Based on - Font group:
family, size (pt), bold/italic/underline/strike, colour, highlight, position - Paragraph group
(paragraph styles only) - number_px and checkbox helpers - read: the defined-vs-inherited
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QCheckBox, QLabel, QToolButton, QWidget

from solidwriting.editor.commands import NamedStyleSpec
from solidwriting.model.stylesheet import (
    NamedStyle,
    ResolvedStyle,
    default_stylesheet,
    resolve_style,
    style_by_id,
    style_type,
)
from solidwriting.ui.style_editor_text import (
    BasedOnOption,
    TextStyleEditorInit,
    mount_text_style_editor,
    pt_to_px,
    px_to_pt,
    to_hex,
)

#: The built-in gallery the seeding tests read from.
SHEET = default_stylesheet()


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _spec(style: NamedStyle) -> NamedStyleSpec:
    return NamedStyleSpec(
        name=style.name,
        type=style_type(style),
        id=style.id,
        based_on=style.based_on,
        char=style.char,
        para=style.para,
    )


def _init(
    spec: NamedStyleSpec,
    resolved: ResolvedStyle,
    *,
    based_on: tuple[BasedOnOption, ...] = (),
    is_new: bool = False,
) -> TextStyleEditorInit:
    return TextStyleEditorInit(
        spec=spec,
        resolved_char=resolved.char,
        resolved_para=resolved.para,
        based_on_options=based_on,
        is_new=is_new,
    )


def _mount_paragraph(style_id: str = "Heading1", *, theme: str = "light") -> tuple[QWidget, Any]:
    """Mount the gallery paragraph style with its cascade-resolved seed values."""
    style = style_by_id(SHEET, style_id)
    assert style is not None, style_id
    host = QWidget()
    ctl = mount_text_style_editor(
        host, _init(_spec(style), resolve_style(SHEET, style_id)), theme=theme
    )
    return host, ctl


def _labels(host: QWidget) -> list[str]:
    return [lab.text() for lab in host.findChildren(QLabel)]


def _char(spec: NamedStyleSpec) -> dict[str, Any]:
    """``read`` always builds a dict ( ``const char = {}``); unwrap for mypy."""
    assert spec.char is not None
    return dict(spec.char)


def _para(spec: NamedStyleSpec) -> dict[str, Any]:
    """The paragraph half of ``read`` ( ``const para = {}``)."""
    assert spec.para is not None
    return dict(spec.para)


def test_the_text_style_editor_pane_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """No stylesheet at all; the inactive sheet's hexes ride palette roles.

    Both themes are probed on the same roles the inactive sheet spelled out:
    the host pane, a field label, a group heading, an input's ground/ink/
    border, a toggle at rest and one at ``active``, the clear button and a
    paragraph checkbox."""
    for theme in ("light", "dark"):
        host, ctl = _mount_paragraph("Heading1", theme=theme)
        assert host.styleSheet() == "", f"{theme}: the pane wears a sheet"
        labels = {lab.text(): lab for lab in host.findChildren(QLabel)}
        label_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(labels["Name"], QPalette.ColorRole.WindowText) == label_ink
        heading_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(labels["Font"], QPalette.ColorRole.WindowText) == heading_ink

        w = ctl.widgets
        field_fill, field_text, field_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        for widget in (w.name_input, w.size_input):
            assert _hex(widget, QPalette.ColorRole.Base) == field_fill
            assert _hex(widget, QPalette.ColorRole.Text) == field_text
            assert _hex(widget, QPalette.ColorRole.Light) == field_border

        rest_fill, rest_text = (
            ("#f1f1ee", "#18181b") if theme == "light" else ("#18191c", "#dfe1e5")
        )
        active_fill = "#1d4ed8" if theme == "light" else "#548af7"
        assert _hex(w.toggles["bold"], QPalette.ColorRole.Button) == active_fill  # checked
        assert _hex(w.toggles["italic"], QPalette.ColorRole.Button) == rest_fill
        assert _hex(w.toggles["italic"], QPalette.ColorRole.ButtonText) == rest_text
        assert _hex(w.hl_none, QPalette.ColorRole.Button) == (
            "#ffffff" if theme == "light" else "#30333b"
        )
        assert _hex(w.hl_none, QPalette.ColorRole.ButtonText) == rest_text

        check_ink = "#1e3a8a" if theme == "light" else "#a9c7ff"
        assert w.kwn is not None
        assert _hex(w.kwn, QPalette.ColorRole.Text) == check_ink
        ctl.dispose()


def test_px_to_pt_rounds_half_up() -> None:
    """Px to pt rounds half up."""
    assert px_to_pt(96) == 72.0
    assert px_to_pt(16) == 12.0
    assert px_to_pt(24) == 18.0
    # 5/3 * 1.5 == 2.5; half-up rounding of 2.5 is 3 (→ 1.5), Python's round() gives 2.
    assert px_to_pt(5 / 3) == 1.5


def test_pt_to_px_scales_by_four_thirds() -> None:
    """``(pt * 4) / 3``."""
    assert pt_to_px(12) == 16.0
    assert pt_to_px(18) == 24.0
    assert pt_to_px(0) == 0.0


def test_to_hex_keeps_the_case_of_a_six_digit_hex_and_falls_back_to_black() -> None:
    """Regex hit keeps case, else canvas, else black."""
    assert to_hex("#AABBCC") == "#AABBCC"  # - the regex is case-INSENSITIVE
    assert to_hex("#abcdef") == "#abcdef"
    assert to_hex(None) == "#000000"  # ``!c``
    assert to_hex("") == "#000000"
    # Canvas round-trip: Qt's serializer is the same #rrggbb form.
    assert to_hex("#abc") == "#aabbcc"  # both normalize the short form
    assert to_hex("red") == "#ff0000"  # both resolve the SVG colour name
    # Qt cannot parse functional notation; the canvas could.
    assert to_hex("rgb(1,2,3)") == "#000000"
    assert to_hex("notacolor") == "#000000"  # stays invalid on both sides


def test_the_pane_appends_exactly_one_root_with_the_expected_class_names() -> None:
    """One root, three groups."""
    host, ctl = _mount_paragraph()
    lay = host.layout()
    assert lay is not None
    assert lay.count() == 1  # the host appends the root
    classes = {str(w.objectName() or "") for w in host.findChildren(QWidget)}
    assert "sw-se" in classes  
    assert "sw-se-grp" in classes
    assert "sw-se-row" in classes  
    assert "sw-se-tgls" in classes  
    assert "sw-se-checks" in classes  
    assert "sw-se-color" in classes  
    assert "sw-se-field" in classes  
    ctl.dispose()


def test_controls_are_seeded_with_the_resolved_style_values() -> None:
    """``ch``/``pa`` fill every control."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    resolved = resolve_style(SHEET, "Heading1")

    assert w.name_input.text() == "Heading 1"  
    assert w.based_sel.currentData() == "Normal"  
    assert w.font_sel.currentData() == resolved.char["font_family"]  
    assert w.size_input.text() == str(int(px_to_pt(24.0)))  # - 18pt
    assert w.toggles["bold"].isChecked() is True  
    assert w.toggles["italic"].isChecked() is False
    assert w.color_input.value() == resolved.char["color"]  # (to_hex-seeded)
    assert w.hl_none.text() == "None"  # - Heading1 has no highlight
    assert w.va_sel.currentData() == ""  # - Normal position
    assert w.align_sel is not None
    assert w.align_sel.currentData() == resolved.para["align"]  
    assert w.line_input is not None and w.line_input.text() == "1.5"  
    assert w.before_input is not None and w.before_input.text() == "18"  
    assert w.after_input is not None and w.after_input.text() == "8"  
    assert w.ind_left is not None and w.ind_left.text() == "0"  # (inherited)
    assert w.kwn is not None and w.kwn.isChecked() is True  
    assert w.pbb is not None and w.pbb.isChecked() is False  
    assert w.outline_sel is not None and w.outline_sel.currentData() == ""  
    ctl.dispose()


def test_read_round_trips_the_styles_own_partial_without_flattening() -> None:
    """Unchanged save keeps the inheritance."""
    host, ctl = _mount_paragraph("Heading1")
    own = style_by_id(SHEET, "Heading1")
    assert own is not None
    read = ctl.read()
    assert read == NamedStyleSpec(
        name="Heading 1",
        type="paragraph",
        id="Heading1",
        based_on="Normal",
        char=dict(own.char),  # only the four keys Heading1 defines
        para=dict(own.para),  # space_before/after + keep_with_next only
    )
    # The inherited fields the form SHOWS must not leak into the partial.
    assert "align" not in _para(read)  # shown as "left", inherited from Normal
    assert "line_height" not in _para(read)  # shown as 1.5, inherited
    assert "italic" not in _char(read)  # shown as off, inherited
    assert "highlight_color" not in _char(read)
    ctl.dispose()


def test_touching_a_control_defines_that_field_only() -> None:
    """The paragraph marker makes one field contribute."""
    host, ctl = _mount_paragraph("Heading1")
    before = ctl.read()
    assert "align" not in before.para

    ctl.widgets.align_sel.setCurrentIndex(2)  # selecting an alignment marks the paragraph field
    after = ctl.read()
    assert after.para["align"] == "right"
    # exactly one new field - the rest of the partial is untouched
    assert set(after.para) == set(before.para) | {"align"}
    assert after.char == before.char
    ctl.dispose()


def test_editing_text_inputs_defines_and_reads_their_fields() -> None:
    """Text inputs mark then read."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    w.size_input.setText("20")  # marks the font-size field
    w.line_input.setText("2.25")  # marks the line-height field
    w.before_input.setText("0")  # marks the space-before field
    read = ctl.read()
    assert _char(read)["font_size_px"] == pt_to_px(20.0)  # 20 pt in pixels
    assert _para(read)["line_height"] == 2.25
    assert _para(read)["space_before_px"] == 0.0  # numeric fallback is 0
    ctl.dispose()


def test_the_size_read_falls_back_to_12pt_and_clamps_to_the_expected_range() -> None:
    """Clamp the point size to 6-96 pt, defaulting to 12 when empty or non-numeric."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    w.size_input.setText("")  # empty text falls back to 12pt, then 16px
    assert _char(ctl.read())["font_size_px"] == 16.0

    w.size_input.setText("abc")  # non-numeric input → same fallback
    assert _char(ctl.read())["font_size_px"] == 16.0

    w.size_input.setText("500")  # 500 pt is far above 96 px, so clamp
    assert _char(ctl.read())["font_size_px"] == 96.0

    w.size_input.setText("1")  # 1 pt is about 1.33 px, so clamp
    assert _char(ctl.read())["font_size_px"] == 6.0
    ctl.dispose()


def test_the_character_style_builds_no_paragraph_group() -> None:
    """The paragraph-style flag gates the whole group."""
    # The default gallery ships no ``type: "character"`` style, so build one here.
    # The default gallery ships no ``type: "character"`` style, so build one here.
    host = QWidget()
    spec = NamedStyleSpec(
        name="Emphasis",
        type="character",
        id="Emphasis",
        based_on="Normal",
        char={"italic": True, "color": "#52525b"},
        para={},
    )
    seed = resolve_style(SHEET, "Subtitle")
    ctl = mount_text_style_editor(host, _init(spec, seed))
    w = ctl.widgets
    assert w.is_para is False
    assert w.align_sel is None
    assert w.line_input is None
    assert w.kwn is None and w.klt is None and w.pbb is None
    assert w.outline_sel is None
    assert "Paragraph" not in _labels(host)  # - no group header
    assert "Alignment" not in _labels(host)
    # the Font group still builds, and only char fields read back
    read = ctl.read()
    assert set(_char(read)) == {"italic", "color"}  
    assert _para(read) == {}
    ctl.dispose()


def test_the_highlight_button_drives_the_clear_state_and_the_read() -> None:
    """``hlOn`` gates ``highlightColor``."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    assert "highlight_color" not in _char(ctl.read())  # not defined yet

    w.hl_input.set_value("#ff0000")  # - never ColorButton.click
    assert w.hl_none.text() == "Clear"
    assert _char(ctl.read())["highlight_color"] == "#ff0000"

    w.hl_none.click()  
    assert w.hl_none.text() == "None"
    assert _char(ctl.read())["highlight_color"] is None  # absent → None
    ctl.dispose()


def test_the_highlight_state_seeds_from_a_defined_value() -> None:
    """``hlOn`` starts true when the style has one."""
    style = style_by_id(SHEET, "Quote")
    assert style is not None
    own = dict(style.char)
    own["highlight_color"] = "#ffff00"
    host = QWidget()
    spec = NamedStyleSpec(
        name=style.name, type=style_type(style), id=style.id,
        based_on=style.based_on, char=own, para=style.para,
    )
    ctl = mount_text_style_editor(host, _init(spec, resolve_style(SHEET, "Quote")))
    assert ctl.widgets.hl_none.text() == "Clear"  
    assert _char(ctl.read())["highlight_color"] == "#ffff00"
    ctl.dispose()


def test_the_toggle_buttons_mark_and_keep_the_active_class_in_sync() -> None:
    """``active`` follows the checked state."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    bold = w.toggles["bold"]
    assert bold.property("active") is True  
    assert bold.property("data-k") == "bold"  
    assert bold.toolTip() == "bold"  

    bold.click()  # flips the checkable button
    assert bold.isChecked() is False
    assert bold.property("active") is not True  
    assert _char(ctl.read())["bold"] is False

    bold.click()
    assert bold.property("active") is True
    assert _char(ctl.read())["bold"] is True

    italic = w.toggles["italic"]
    italic.click()
    assert _char(ctl.read())["italic"] is True
    ctl.dispose()


def test_the_position_combo_reads_back_only_when_defined() -> None:
    """Empty value → ``absent``."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    assert "vertical_align" not in _char(ctl.read())  # not defined by Heading1
    w.va_sel.setCurrentIndex(2)  # "sub" marks the vertical-align field
    assert _char(ctl.read())["vertical_align"] == "sub"
    w.va_sel.setCurrentIndex(0)  # back to "Normal"
    assert _char(ctl.read())["vertical_align"] is None  # ``…: None``
    ctl.dispose()


def test_the_paragraph_checkboxes_read_back_only_once_defined() -> None:
    """Checkbox values gate the same way."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    read = ctl.read()
    assert _para(read)["keep_with_next"] is True  # defined by Heading1
    assert "page_break_before" not in _para(read)  # not defined → untouched

    assert w.pbb is not None
    w.pbb.click()  # marks the page-break-before field
    assert _para(ctl.read())["page_break_before"] is True
    w.pbb.click()
    assert _para(ctl.read())["page_break_before"] is False
    ctl.dispose()


def test_the_outline_level_reads_an_integer_only_when_chosen() -> None:
    """The outline level reads an integer only when chosen."""
    style = style_by_id(SHEET, "Heading1")
    assert style is not None
    own_para = dict(style.para)
    own_para["outline_level"] = 2
    host = QWidget()
    spec = NamedStyleSpec(
        name=style.name, type=style_type(style), id=style.id,
        based_on=style.based_on, char=style.char, para=own_para,
    )
    ctl = mount_text_style_editor(host, _init(spec, resolve_style(SHEET, "Heading1")))
    w = ctl.widgets
    assert w.outline_sel is not None and w.outline_sel.currentData() == "2"  
    assert _para(ctl.read())["outline_level"] == 2  # integer

    w.outline_sel.setCurrentIndex(0)  # "Body text"
    assert "outline_level" not in _para(ctl.read())  # ``outlineSel.value`` empty
    ctl.dispose()


def test_the_spacing_and_indent_fields_round_the_seeded_value_like_the_editor() -> None:
    """The spacing and indent fields round the seeded value like the editor."""
    style = style_by_id(SHEET, "Quote")
    assert style is not None
    own_para = dict(style.para)
    own_para["space_before_px"] = 3.6
    own_para["indent_left_px"] = 3.5  # half-up rounding of 3.5 = 4
    host = QWidget()
    spec = NamedStyleSpec(
        name=style.name, type=style_type(style), id=style.id,
        based_on=style.based_on, char=style.char, para=own_para,
    )
    ctl = mount_text_style_editor(host, _init(spec, resolve_style(SHEET, "Quote")))
    w = ctl.widgets
    assert w.before_input is not None and w.before_input.text() == "4"
    assert w.ind_left is not None and w.ind_left.text() == "4"
    ctl.dispose()


def test_a_new_style_reads_name_and_identity_from_the_controls() -> None:
    """New → no id; based-on only when chosen."""
    host = QWidget()
    spec = NamedStyleSpec(name="My Style", type="paragraph", char={}, para={})
    resolved = resolve_style(SHEET, "Normal")
    options = (BasedOnOption(id="Normal", name="Normal"),)
    ctl = mount_text_style_editor(
        host,
        TextStyleEditorInit(
            spec=spec,
            resolved_char=resolved.char,
            resolved_para=resolved.para,
            based_on_options=options,
            is_new=True,
        ),
    )
    w = ctl.widgets
    assert w.name_input.text() == "My Style"  
    assert w.based_sel.findData("Normal") == 1  # - after "(no base style)"

    untouched = ctl.read()
    assert untouched.id is None  # - ``if (init.spec.id)``
    assert untouched.based_on is None  # - ``if (basedSel.value)``
    assert untouched.char == {} and untouched.para == {}  # nothing defined yet

    w.name_input.setText("Fresh")  # → fire (name always reads)
    w.based_sel.setCurrentIndex(1)  # → fire
    w.font_sel.setCurrentIndex((w.font_sel.currentIndex() + 1) % w.font_sel.count())  
    read = ctl.read()
    assert read.name == "Fresh"
    assert read.based_on == "Normal"
    assert "font_family" in _char(read)
    assert read.id is None
    ctl.dispose()


def test_a_based_on_the_caller_filtered_out_stays_visible() -> None:
    """``basedSel.value = …`` keeps an unknown choice."""
    style = style_by_id(SHEET, "Heading2")
    assert style is not None
    host = QWidget()
    ctl = mount_text_style_editor(
        host,
        _init(
            _spec(style),
            resolve_style(SHEET, "Heading2"),
            based_on=(BasedOnOption(id="Normal", name="Normal"),),  # Heading1 omitted
        ),
    )
    w = ctl.widgets
    assert w.based_sel.currentData() == "Heading1"  # kept, not silently reset
    assert w.based_sel.findData("Heading1") >= 0
    assert ctl.read().based_on == "Heading1"
    ctl.dispose()


def test_on_change_fires_for_every_kind_of_control() -> None:
    """One live callback, hit by every listener."""
    host, ctl = _mount_paragraph("Heading1")
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))

    w = ctl.widgets
    w.name_input.setText("Heading One")  
    w.based_sel.setCurrentIndex(0)  
    w.font_sel.setCurrentIndex((w.font_sel.currentIndex() + 1) % w.font_sel.count())  
    w.size_input.setText("19")  
    w.toggles["underline"].click()  
    w.color_input.set_value("#010203")  # (set_value, never click)
    w.hl_none.click()  
    w.va_sel.setCurrentIndex(1)  
    w.align_sel.setCurrentIndex(1)  
    w.line_input.setText("1.6")  
    w.before_input.setText("6")  
    w.kwn.click()  
    w.outline_sel.setCurrentIndex(4)  
    assert len(fired) == 13

    ctl.on_change(lambda: fired.append(2))  # - exactly one live callback
    w.name_input.setText("Again")
    assert fired[-1] == 2 and len(fired) == 14
    ctl.dispose()


def test_dispose_removes_the_root_from_the_host_layout() -> None:
    """``dispose`` detaches the pane."""
    host, ctl = _mount_paragraph("Heading1")
    lay = host.layout()
    assert lay is not None and lay.count() == 1
    ctl.dispose()
    assert lay.count() == 0
    ctl.dispose()  # idempotent - removeWidget of a detached widget is a no-op
    assert lay.count() == 0


def test_the_paragraph_labels_match_the_expected_field_labels() -> None:
    """The paragraph labels match the expected field labels."""
    host, ctl = _mount_paragraph("Heading1")
    labels = _labels(host)
    for expected in (
        "Name",  
        "Based on",  
        "Family",  
        "Size (pt)",  
        "Style",  
        "Text color",  
        "Highlight",  
        "Position",  
        "Font",  
        "Paragraph",  
        "Alignment",  
        "Line spacing",  
        "Space before (px)",  
        "Space after (px)",  
        "Indent left (px)",  
        "Indent right (px)",  
        "First line (px)",  
        "Outline level",  
    ):
        assert expected in labels, expected
    ctl.dispose()


def test_the_paragraph_checkboxes_carry_the_expected_label_text() -> None:
    """The three ``checkbox`` labels verbatim."""
    host, ctl = _mount_paragraph("Heading1")
    boxes = {b.text(): b for b in host.findChildren(QCheckBox)}
    assert set(boxes) == {
        "Keep with next paragraph",
        "Keep lines together",
        "Page break before",
    }
    assert boxes["Keep with next paragraph"].isChecked() is True
    ctl.dispose()


def test_the_mount_does_not_mutate_the_stylesheet_it_was_seeded_from() -> None:
    """``ownChar``/``ch`` are copies, not the source."""
    style = style_by_id(SHEET, "Heading1")
    assert style is not None
    before_char = dict(style.char)
    before_para = dict(style.para)
    host, ctl = _mount_paragraph("Heading1")
    ctl.widgets.size_input.setText("42")
    ctl.read()
    assert dict(style.char) == before_char
    assert dict(style.para) == before_para
    ctl.dispose()


def test_the_font_family_and_position_selects_expose_the_expected_options() -> None:
    """Option lists in source order."""
    host, ctl = _mount_paragraph("Heading1")
    w = ctl.widgets
    assert [w.va_sel.itemText(i) for i in range(w.va_sel.count())] == [
        "Normal",
        "Superscript",
        "Subscript",
    ]  
    assert w.align_sel is not None
    assert [w.align_sel.itemText(i) for i in range(w.align_sel.count())] == [
        "Left",
        "Center",
        "Right",
        "Justify",
    ]  
    assert w.font_sel.count() >= 1  # - TOOLBAR_FONTS
    assert w.outline_sel is not None
    assert [w.outline_sel.itemText(i) for i in range(w.outline_sel.count())] == [
        "Body text",
        *[f"Level {i + 1}" for i in range(9)],
    ]  
    ctl.dispose()


def test_the_toggle_glyphs_and_field_order_follow_the_source() -> None:
    """B/I/U/S in order, checkable, tooltips."""
    host, ctl = _mount_paragraph("Heading1")
    buttons = [b for b in host.findChildren(QToolButton)]
    assert [b.text() for b in buttons] == ["B", "I", "U", "S"]  
    assert [b.property("data-k") for b in buttons] == [
        "bold",
        "italic",
        "underline",
        "strikethrough",
    ]  
    assert all(b.isCheckable() for b in buttons)
    ctl.dispose()


def test_the_based_on_select_starts_with_the_no_base_style_option() -> None:
    """``option(basedSel, "", "(no base style)")``."""
    host, ctl = _mount_paragraph("Heading2")
    sel = ctl.widgets.based_sel
    assert sel.itemText(0) == "(no base style)"
    assert sel.itemData(0) == ""
    texts = [sel.itemText(i) for i in range(sel.count())]
    # - the caller's list, plus Heading1 kept visible when filtered out.
    assert "Heading1" in texts and "Normal" not in texts
    assert sel.currentData() == "Heading1"
    ctl.dispose()
