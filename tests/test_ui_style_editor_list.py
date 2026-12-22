# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.style_editor_list - the list-definition form.

- the controller and init dataclasses - the format table (verbatim value/label pairs, re-read
at test time) - the border-style labels, re-read at test time - mounting and the deep clone of
the definition - name to id, enabled only for a new list - the level selector and the format
heading - rebuilding the level form when the format changes - the bullet branch
(four-character limit, fallback bullet) - the number branch (pattern seed and tooltip, minimum
one) - indent and marker-hang seeds - level switches rebuild the form without firing callbacks
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QWidget

from solidwriting.model.lists import ListDefinition, ListLevel
from solidwriting.ui.style_editor_list import (
    FORMATS,
    ListStyleEditorInit,
    mount_list_style_editor,
    slug_list,
)


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _definition() -> ListDefinition:
    """A three-level list: one bullet level, two number levels ( shapes)."""
    return ListDefinition(
        id="numId5",
        levels=(
            ListLevel(
                format="bullet",
                text="%1.",
                indent_left_px=36.0,
                hanging_px=18.0,
                start=1,
                bullet_char=None,
            ),
            ListLevel(
                format="decimal",
                text="%1.%2.",
                indent_left_px=72.5,
                hanging_px=18.0,
                start=3,
            ),
            ListLevel(
                format="lowerRoman",
                text="",
                indent_left_px=108.0,
                hanging_px=0.0,
                start=1,
            ),
        ),
    )


def _mount(
    definition: ListDefinition | None = None, *, is_new: bool = False, theme: str = "light"
) -> tuple[QWidget, Any]:
    host = QWidget()
    ctl = mount_list_style_editor(
        host,
        ListStyleEditorInit(definition=definition or _definition(), is_new=is_new),
        theme=theme,
    )
    return host, ctl


def _labels(host: QWidget) -> list[str]:
    return [lab.text() for lab in host.findChildren(QLabel)]


def test_the_list_style_editor_pane_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """No stylesheet at all; the inactive sheet's hexes ride palette roles.

    Both themes are probed on the same roles the inactive sheet spelled out:
    the host pane, a field label, an input's ground/ink/border and the
    ``Level format`` heading."""
    for theme in ("light", "dark"):
        host, ctl = _mount(theme=theme)
        assert host.styleSheet() == "", f"{theme}: the pane wears a sheet"
        labels = {lab.text(): lab for lab in host.findChildren(QLabel)}
        label_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(labels["List id"], QPalette.ColorRole.WindowText) == label_ink
        heading_ink = "#52525b" if theme == "light" else "#c4c9d2"
        assert _hex(labels["Level format"], QPalette.ColorRole.WindowText) == heading_ink

        field_fill, field_text, field_border = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        assert _hex(ctl.widgets.name_input, QPalette.ColorRole.Base) == field_fill
        assert _hex(ctl.widgets.name_input, QPalette.ColorRole.Text) == field_text
        assert _hex(ctl.widgets.name_input, QPalette.ColorRole.Light) == field_border
        assert _hex(ctl.widgets.level_sel, QPalette.ColorRole.Base) == field_fill
        ctl.dispose()


def test_the_formats_table_matches_the_expected_literal_in_order() -> None:
    """The six ``FORMATS`` pairs, verbatim."""
    assert FORMATS == (
        ("bullet", "Bullet"),
        ("decimal", "1, 2, 3"),
        ("lowerLetter", "a, b, c"),
        ("upperLetter", "A, B, C"),
        ("lowerRoman", "i, ii, iii"),
        ("upperRoman", "I, II, III"),
    )


def test_the_slug_helper_applies_the_expected_rules() -> None:
    """Trim, hyphenate, strip non-word characters, lowercase, else "list"."""
    assert slug_list("My Bullet List!") == "my-bullet-list"
    assert slug_list("  spaced   out  ") == "spaced-out"
    assert slug_list("Already-Slugged") == "already-slugged"
    assert slug_list("") == "list"  # fallback when empty
    assert slug_list("   ") == "list"
    assert slug_list("!!!") == "list"  # every character stripped → fallback
    assert slug_list("Ünicode") == "nicode"  # ``\w`` is ASCII


def test_the_name_field_is_enabled_only_for_a_new_list() -> None:
    """``disabled = !isNew`` and the two labels."""
    host_new, ctl_new = _mount(is_new=True)
    assert ctl_new.widgets.name_input.isEnabled() is True
    assert "List name" in _labels(host_new)  

    host_old, ctl_old = _mount()
    assert ctl_old.widgets.name_input.isEnabled() is False  
    assert ctl_old.widgets.name_input.text() == "numId5"  # ``nameInput.value = def.id``
    assert "List id" in _labels(host_old)
    assert "List name" not in _labels(host_old)
    ctl_new.dispose()
    ctl_old.dispose()


def test_the_level_selector_lists_every_level_starting_at_the_first() -> None:
    """``Level ${i + 1}`` options, value ``"0"``."""
    host, ctl = _mount()
    sel = ctl.widgets.level_sel
    assert sel.count() == 3
    assert [sel.itemText(i) for i in range(sel.count())] == [
        "Level 1",
        "Level 2",
        "Level 3",
    ]
    assert sel.currentIndex() == 0  
    assert "Editing level" in _labels(host)
    assert "Level format" in _labels(host)  # ``h3``
    ctl.dispose()


def test_the_first_level_form_shows_the_branch_its_format_selects() -> None:
    """Level 0 is a bullet: bullet field, no start."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None
    assert form.fmt_sel.currentData() == "bullet"  
    assert form.bullet is not None  
    assert form.bullet.maxLength() == 4  
    assert form.bullet.text() == "•"  # default bullet
    assert form.pattern is None and form.start is None  # the else branch is empty
    assert form.indent is not None and form.indent.text() == "36"  
    assert form.hanging is not None and form.hanging.text() == "18"  
    assert "Bullet character" in _labels(host)  
    assert "Indent (px)" in _labels(host) and "Marker hang (px)" in _labels(host)
    ctl.dispose()


def test_switching_levels_rebuilds_the_form_without_firing_on_change() -> None:
    """Set the active level and rebuild the level form, without firing."""
    host, ctl = _mount()
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))

    ctl.widgets.level_sel.setCurrentIndex(1)  
    form = ctl.form
    assert form is not None
    assert fired == []  # the level switch itself never notifies
    assert form.fmt_sel.currentData() == "decimal"
    assert form.pattern is not None and form.pattern.text() == "%1.%2."  
    assert form.start is not None and form.start.text() == "3"  
    assert form.bullet is None  # the number branch replaced the bullet branch
    assert form.indent is not None  # the indent row is built for every branch
    ctl.dispose()


def test_the_indent_seed_is_the_rounded_level_value() -> None:
    """The indent seed is the rounded level value."""
    host, ctl = _mount()
    ctl.widgets.level_sel.setCurrentIndex(1)  # indentLeftPx = 72.5
    form = ctl.form
    assert form is not None
    assert form.indent is not None
    assert form.indent.text() == "73"  # half-up rounding of 72.5 = 73
    ctl.dispose()


def test_the_number_branch_seeds_the_pattern_placeholder_when_empty() -> None:
    """The number branch seeds the pattern placeholder when the text is empty."""
    host, ctl = _mount()
    ctl.widgets.level_sel.setCurrentIndex(2)  # level 3, ``text: ""``
    form = ctl.form
    assert form is not None and form.pattern is not None
    assert form.pattern.text() == "%3."  # active = 2 → %3.
    assert form.pattern.toolTip() == "%N = level N's counter, e.g. %1.%2."  
    assert "Number pattern (%1, %2…)" in _labels(host)  
    ctl.dispose()


def test_the_start_field_follows_the_expected_max_zero_expression() -> None:
    """The level seed is max(0, value or 1)."""
    host, ctl = _mount()
    ctl.widgets.level_sel.setCurrentIndex(1)
    form = ctl.form
    assert form is not None and form.start is not None
    assert "Start at" in _labels(host)  

    form.start.setText("0")  # zero falls back to 1
    assert ctl.read().levels[1].start == 1
    form.start.setText("")  # blank → 1
    assert ctl.read().levels[1].start == 1
    form.start.setText("-3")  # truthy → max(0, -3) = 0
    assert ctl.read().levels[1].start == 0
    form.start.setText("7")
    assert ctl.read().levels[1].start == 7
    ctl.dispose()


def test_the_indent_and_hanging_fields_read_back_as_numbers() -> None:
    """The indent and hanging fields read back as numbers, defaulting to 0."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None and form.indent is not None and form.hanging is not None
    form.indent.setText("40.5")
    form.hanging.setText("")
    lvl = ctl.read().levels[0]
    assert lvl.indent_left_px == 40.5  # - no rounding on the way IN
    assert lvl.hanging_px == 0.0  # empty text falls back to 0
    ctl.dispose()


def test_editing_a_level_never_mutates_the_definition_it_was_mounted_from() -> None:
    """The clone is what gets edited."""
    definition = _definition()
    host, ctl = _mount(definition)

    ctl.form.fmt_sel.setCurrentIndex(1)  # bullet → decimal
    form = ctl.form
    assert form is not None
    assert form.pattern is not None
    form.pattern.setText("%1)")  
    form.indent.setText("999")  
    ctl.read()

    # The document's definition is untouched, field by field.
    assert definition.id == "numId5"
    assert definition.levels[0].format == "bullet"
    assert definition.levels[0].text == "%1."
    assert definition.levels[0].indent_left_px == 36.0
    assert definition.levels[0].hanging_px == 18.0
    assert definition.levels[1].text == "%1.%2."
    ctl.dispose()


def test_the_format_switch_rebuilds_the_branch_and_fires() -> None:
    """Mutate, rebuild the level form, then fire."""
    host, ctl = _mount()
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))
    form = ctl.form
    assert form is not None and form.bullet is not None

    form.fmt_sel.setCurrentIndex(1)  # decimal
    assert fired == [1]
    rebuilt = ctl.form
    assert rebuilt is not None
    assert rebuilt.fmt_sel.currentData() == "decimal"  # re-seeds the select
    assert rebuilt.bullet is None and rebuilt.pattern is not None
    assert rebuilt.start is not None and rebuilt.start.text() == "1"  
    assert ctl.read().levels[0].format == "decimal"

    # back to the bullet branch
    rebuilt.fmt_sel.setCurrentIndex(0)
    assert fired == [1, 1]
    again = ctl.form
    assert again is not None and again.bullet is not None
    assert ctl.read().levels[0].format == "bullet"
    ctl.dispose()


def test_the_bullet_field_falls_back_to_the_bullet_character() -> None:
    """The bullet field stores its character, falling back when the text is empty."""
    host, ctl = _mount()
    form = ctl.form
    assert form is not None and form.bullet is not None

    form.bullet.setText("▪")
    assert ctl.read().levels[0].bullet_char == "▪"
    form.bullet.setText("")  # empty → the fallback is stored, not ""
    assert ctl.read().levels[0].bullet_char == "•"
    ctl.dispose()


def test_the_pattern_field_stores_empty_text_verbatim() -> None:
    """The pattern field stores empty text verbatim (no fallback)."""
    host, ctl = _mount()
    ctl.widgets.level_sel.setCurrentIndex(1)
    form = ctl.form
    assert form is not None and form.pattern is not None
    form.pattern.setText("")
    assert ctl.read().levels[1].text == ""
    assert form.pattern.text() == ""  # the seeded ``%1.%2.`` is replaced, not restored
    ctl.dispose()


def test_read_keeps_the_id_of_an_existing_list() -> None:
    """``init.isNew ? slug(…): def.id``."""
    host, ctl = _mount()  # is_new=False
    ctl.widgets.name_input.setText("whatever")  # the field is disabled anyway
    assert ctl.read().id == "numId5"
    ctl.dispose()


def test_read_slugs_the_name_for_a_new_list() -> None:
    """``slug(nameInput.value)`` for a new list."""
    host, ctl = _mount(is_new=True)
    # Seeded with ``def.id`` and lowercased by ``slug``.
    assert ctl.read().id == "numid5"
    ctl.widgets.name_input.setText("Task List")
    assert ctl.read().id == "task-list"
    ctl.widgets.name_input.setText("   ")
    assert ctl.read().id == "list"
    ctl.dispose()


def test_read_returns_frozen_levels_copied_from_the_clone() -> None:
    """``levels: def.levels`` (the clone, not the doc)."""
    host, ctl = _mount()
    read = ctl.read()
    assert isinstance(read, ListDefinition)
    assert [lv.format for lv in read.levels] == ["bullet", "decimal", "lowerRoman"]
    assert read.levels[1].start == 3
    assert read.levels[0].marker_style is None  # preserved through the clone
    ctl.dispose()


def test_on_change_fires_for_every_editable_list_control() -> None:
    """One live callback."""
    host, ctl = _mount()
    fired: list[int] = []
    ctl.on_change(lambda: fired.append(1))

    ctl.widgets.name_input.setText("Renamed")  
    assert fired == [1]
    form = ctl.form
    assert form is not None
    form.indent.setText("50")  
    form.hanging.setText("25")  
    assert fired == [1, 1, 1]
    assert form.pattern is None  # level 0 is a bullet - the number branch never built
    ctl.widgets.level_sel.setCurrentIndex(1)  # - no fire
    assert fired == [1, 1, 1]
    form2 = ctl.form
    assert form2 is not None and form2.pattern is not None
    form2.pattern.setText("%1-%2")  
    form2.start.setText("4")  
    assert fired == [1, 1, 1, 1, 1]

    ctl.on_change(lambda: fired.append(2))  # - exactly one live callback
    form2.start.setText("5")
    assert fired[-1] == 2
    ctl.dispose()


def test_dispose_detaches_the_list_pane_from_the_host() -> None:
    """``dispose`` removes the root."""
    host, ctl = _mount()
    lay = host.layout()
    assert lay is not None and lay.count() == 1  
    ctl.dispose()
    assert lay.count() == 0
    ctl.dispose()  # idempotent
    assert lay.count() == 0


def test_the_field_labels_match_the_expected_text() -> None:
    """The field labels match the expected text."""
    host, ctl = _mount()
    labels = _labels(host)
    for expected in (
        "List id",  # (existing list)
        "Editing level",  
        "Level format",  
        "Format",  
        "Bullet character",  
        "Indent (px)",  
        "Marker hang (px)",  
    ):
        assert expected in labels, expected
    ctl.dispose()


def test_the_mount_builds_exactly_one_root_with_the_expected_class_names() -> None:
    """Root + inner ``sw-le`` + the row."""
    host, ctl = _mount()
    lay = host.layout()
    assert lay is not None and lay.count() == 1  # the host appends the root
    classes = {str(w.objectName() or "") for w in host.findChildren(QWidget)}
    assert "sw-le" in classes  # +
    assert "sw-le-field" in classes  
    assert "sw-le-row" in classes  
    assert "sw-le-h3" in classes  
    ctl.dispose()
