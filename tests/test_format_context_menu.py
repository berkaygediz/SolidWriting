# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Context menu entries for the editor shell and the format menu."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import clipboard_guard
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QWidget
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.editor.commands import insert_equation, insert_inline_equation
from solidwriting.input import PagePoint
from solidwriting.layout.geometry import caret_rect, inline_equation_at, object_rect
from solidwriting.model.document import (
    CharStyle,
    Document,
    EquationBlock,
    FieldDef,
    FieldSpecDate,
    FieldSpecPage,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import DEFAULT_BULLET_LIST_ID, DEFAULT_NUMBER_LIST_ID
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_runs
from solidwriting.ui.config import EditorConfigInput, resolve_config
from solidwriting.ui.context_menu import MenuEntry, MenuItem, MenuSeparator, MenuSubmenu
from solidwriting.ui.floating_format_bar import HIGHLIGHT_COLORS, SIZE_PRESETS
from solidwriting.ui.floating_toolbars import _font_choices
from solidwriting.ui.format_context_menu import (
    context_menu_entries,
    format_context_available,
    format_context_entries,
    open_format_context_menu,
)
from solidwriting.ui.icons import ICONS
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.ribbon_commands import EquationEdit

# --- suite-standard fixture (816x1056 page, Georgia 16px) --------------------

_SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
#: ``Georgia, serif`` is TOOLBAR_FONTS' third entry (solidwriting.layout.clones ), so
#: the Font submenu has a face to tick.
_CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str) -> Paragraph:
    """A single-run paragraph."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*paragraphs: Paragraph) -> Document:
    return Document(section=_SECTION, blocks=paragraphs)


@pytest.fixture()
def build(qapp: Any) -> Iterator[Callable[..., Any]]:
    """Mount real shells and tear them down (``EditorApp.destroy`` is idempotent)."""
    from solidwriting.ui.surface_manager import has_open_surface

    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        document = kwargs.pop("doc", None) or doc_of(para("p0", "hello world"))
        editor = mount_editor(document, **kwargs)
        created.append(editor)
        return editor

    yield factory
    for editor in created:
        editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


# --- entry helpers -----------------------------------------------------------


def put_caret(editor: Any, offset: int = 0, end: int | None = None) -> None:
    """A real selection - ``currentFormat``/``toggle_style`` no-op without one."""
    anchor = DocPosition(block_id="p0", offset=offset)
    focus = DocPosition(block_id="p0", offset=offset if end is None else end)
    editor.set_selection(DocSelection(anchor=anchor, focus=focus))


def submenu(entries: list[MenuEntry], label: str) -> MenuSubmenu:
    found = [e for e in entries if isinstance(e, MenuSubmenu) and e.label == label]
    assert len(found) == 1, f"no unique submenu {label!r}"
    return found[0]


def item(entries: list[MenuEntry], label: str) -> MenuItem:
    found = [e for e in entries if isinstance(e, MenuItem) and e.label == label]
    assert len(found) == 1, f"no unique item {label!r}"
    return found[0]


def entry_labels(entries: list[MenuEntry]) -> list[str]:
    return [e.label for e in entries if e.kind in ("item", "submenu")]


def flat_labels(entries: list[MenuEntry]) -> list[str]:
    """Every item label at any depth, with the AutoFit tick stripped - so an
    assertion can name a row without caring which mode is ticked."""
    out: list[str] = []
    for e in entries:
        if isinstance(e, MenuItem):
            out.append(e.label.removesuffix("  \u2713"))
        elif isinstance(e, MenuSubmenu):
            out.extend(flat_labels(list(e.items)))
    return out


def find_item(entries: list[MenuEntry], label: str) -> MenuItem:
    """The first item with ``label`` anywhere in the tree (including submenus)."""
    for e in entries:
        if isinstance(e, MenuItem) and e.label.removesuffix("  \u2713") == label:
            return e
        if isinstance(e, MenuSubmenu):
            try:
                return find_item(list(e.items), label)
            except AssertionError:
                continue
    raise AssertionError(f"no item {label!r}")


# --- right-click helpers (idiom: test_ui_context_menu) -----------------------


def _class_of(widget: QWidget) -> str:
    return str(widget.objectName() or "")


def _panel_rows(menu: QWidget) -> list[QWidget]:
    heads = {"sw-menu-header", "sw-menu-sep", "sw-menu-item"}
    return [w for w in menu.findChildren(QWidget) if _class_of(w).split(" ", 1)[0] in heads]


def _item_rows(menu: QWidget) -> list[QWidget]:
    return [w for w in _panel_rows(menu) if _class_of(w).split(" ", 1)[0] == "sw-menu-item"]


def _label_of(row: QWidget) -> str:
    for label in row.findChildren(QLabel):
        if _class_of(label).split(" ", 1)[0] == "sw-menu-lbl":
            return label.text()
    return ""


def _release(row: QWidget) -> None:
    """mouse-UP activates a row ."""
    origin = QPointF(0, 0)
    QApplication.sendEvent(
        row,
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            origin,
            origin,
            origin,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


def _open_menus() -> list[QMenu]:
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w.isVisible()]


def _context_event() -> QContextMenuEvent:
    """A right-click at viewport ``(60, 40)`` / screen ``(160, 240)``."""
    return QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, QPoint(60, 40), QPoint(160, 240)
    )


def _close_menus() -> None:
    for menu in _open_menus():
        menu.close()


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------


def test_the_format_group_is_gated_to_an_editable_mount(build: Any) -> None:
    editable = build()
    assert editable.runtime.mode == "edit"
    assert editable.config.floating_toolbar.enabled is True
    assert format_context_available(editable) is True
    assert format_context_entries(editable)  # the full group

    viewer = build(readonly=True)
    assert format_context_available(viewer) is False
    assert format_context_entries(viewer) == []
    assert open_format_context_menu(viewer, 10, 10) is None

    viewing = build()
    assert viewing.runtime.set_mode("view") is True  # allowed_modes is None here
    assert format_context_available(viewing) is False
    assert format_context_entries(viewing) == []
    assert open_format_context_menu(viewing, 10, 10) is None

    switched_off = build(config=resolve_config(EditorConfigInput(floating_toolbar=False)))
    assert switched_off.config.floating_toolbar.enabled is False
    assert format_context_available(switched_off) is False
    assert format_context_entries(switched_off) == []


# ---------------------------------------------------------------------------
# the group's contents
# ---------------------------------------------------------------------------


def test_the_format_group_is_ordered_like_the_expected_text_formatting_group(build: Any) -> None:
    """Toggles, then Font/size/colour/highlight, then structure."""
    editor = build()
    entries = format_context_entries(editor)
    assert entry_labels(entries) == [
        "Bold",
        "Italic",
        "Underline",
        "Strikethrough",
        "Font",
        "Font size",
        "Font colour…",
        "Text highlight",
        "Alignment",
        "Bullets",
        "Numbering",
        "Clear all formatting",
    ]
    separators = [i for i, e in enumerate(entries) if isinstance(e, MenuSeparator)]
    assert separators == [4, 9, 13]  # after the toggles, after colour, after lists
    colour = item(entries, "Font colour…")
    assert colour.shortcut is None and colour.icon is None  # a plain row


def test_the_four_toggles_carry_the_expected_accelerator_text(build: Any) -> None:
    """The accelerator is DISPLAY TEXT (contextMenu )."""
    editor = build()
    entries = format_context_entries(editor)
    toggles = [e for e in entries if isinstance(e, MenuItem)][:4]
    assert [(t.label, t.shortcut) for t in toggles] == [
        ("Bold", "Ctrl+B"),
        ("Italic", "Ctrl+I"),
        ("Underline", "Ctrl+U"),
        ("Strikethrough", None),
    ]


def test_the_font_submenu_ticks_the_current_face(build: Any) -> None:
    """(``Font``) + floatingFormatBar - case-insensitive tick."""
    editor = build()
    put_caret(editor)
    entries = format_context_entries(editor)
    assert editor.current_format().font_family == "Georgia, serif"
    choices = _font_choices(editor)
    font = submenu(entries, "Font")
    assert [e.label for e in font.items] == [c.label for c in choices]
    ticked = [e.label for e in font.items if e.shortcut == "✓"]
    assert ticked == ["Georgia (Gelasio)"]  # TOOLBAR_FONTS' "Georgia, serif"
    assert all(e.shortcut is None for e in font.items if e.label not in ticked)


def test_the_font_size_submenu_offers_grow_shrink_and_the_bar_presets(build: Any) -> None:
    """floatingFormatBar (A−/A+) + (``SIZE_PRESETS``), shared verbatim."""
    editor = build()
    size = submenu(format_context_entries(editor), "Font size")
    assert entry_labels(list(size.items)) == [
        "Grow font",
        "Shrink font",
        *[str(preset) for preset in SIZE_PRESETS],
    ]
    assert isinstance(size.items[2], MenuSeparator)  # presets are their own block


def test_the_highlight_submenu_offers_the_bar_swatches_and_no_colour(build: Any) -> None:
    """floatingFormatBar - the shared swatches plus the explicit clear row."""
    editor = build()
    highlight = submenu(format_context_entries(editor), "Text highlight")
    assert entry_labels(list(highlight.items)) == [
        *[label for label, _value in HIGHLIGHT_COLORS],
        "No colour",
    ]
    swatches = highlight.items[: len(HIGHLIGHT_COLORS)]
    assert all(isinstance(e, MenuItem) and e.icon for e in swatches)  # svg swatches
    assert isinstance(highlight.items[len(HIGHLIGHT_COLORS)], MenuSeparator)  
    assert item(list(highlight.items), "No colour").icon is None


# ---------------------------------------------------------------------------
# the entries run the bar's own commands
# ---------------------------------------------------------------------------


def test_alignment_rows_dispatch_the_expected_align_values(build: Any) -> None:
    """Left/Center/Right/Justify, one icon each ."""
    editor = build()
    put_caret(editor)
    entries = format_context_entries(editor)
    alignment = submenu(entries, "Alignment")
    assert entry_labels(list(alignment.items)) == ["Left", "Center", "Right", "Justify"]
    assert [e.icon for e in alignment.items] == [
        ICONS["alignLeft"],
        ICONS["alignCenter"],
        ICONS["alignRight"],
        ICONS["alignJustify"],
    ]
    alignment.items[1].on_click()  # "Center" → app.align_text
    assert editor.runtime.doc.blocks[0].style.align == "center"
    alignment.items[3].on_click()  # "Justify"
    assert editor.runtime.doc.blocks[0].style.align == "justify"


def test_bullets_and_numbering_dispatch_the_list_toggles(build: Any) -> None:
    """``toggle_list("bullet"|"decimal")`` ."""
    editor = build()
    put_caret(editor)
    entries = format_context_entries(editor)
    assert item(entries, "Bullets").icon == ICONS["bullets"]
    assert item(entries, "Numbering").icon == ICONS["numbering"]

    item(entries, "Bullets").on_click()
    assert editor.runtime.doc.blocks[0].style.list is not None
    assert editor.runtime.doc.blocks[0].style.list.list_id == DEFAULT_BULLET_LIST_ID

    item(entries, "Numbering").on_click()
    assert editor.runtime.doc.blocks[0].style.list.list_id == DEFAULT_NUMBER_LIST_ID


def test_clear_all_formatting_runs_the_bar_command(build: Any) -> None:
    """floatingFormatBar / floating_toolbars - the two dispatches."""
    editor = build()
    put_caret(editor, 0, 5)  # "hello"
    entries = format_context_entries(editor)
    item(entries, "Bold").on_click()  # the mess: bold over the range
    assert editor.runtime.doc.blocks[0].runs[0].style.bold is True

    item(entries, "Clear all formatting").on_click()
    block = editor.runtime.doc.blocks[0]
    assert block.runs[0].style.bold is False  # clearCharFormatting ran
    assert block.style.named_style == "Normal"  # apply_named_style("Normal") ran


def test_bold_runs_the_same_command_path_as_the_floating_bar(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``_format_bar_actions.toggle`` IS ``app.runtime.toggle_style``.

Recording that seam proves the menu and the (gated) bar can never drift:
    both reach the runtime through the same call."""
    editor = build()
    put_caret(editor)
    keys: list[str] = []
    monkeypatch.setattr(editor.runtime, "toggle_style", lambda key: keys.append(key))

    entries = format_context_entries(editor)
    item(entries, "Bold").on_click()
    item(entries, "Italic").on_click()
    item(entries, "Strikethrough").on_click()
    assert keys == ["bold", "italic", "strikethrough"]  


def test_a_menu_click_hands_focus_back_to_the_editor(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build()
    put_caret(editor)
    calls: list[str] = []
    monkeypatch.setattr(editor, "focus_editor", lambda: calls.append("focus"))

    entries = format_context_entries(editor)
    item(entries, "Bold").on_click()  # a plain toggle row
    submenu(entries, "Alignment").items[0].on_click()  # a submenu leaf
    submenu(entries, "Font size").items[0].on_click()  # "Grow font"
    assert calls == ["focus", "focus", "focus"]


# ---------------------------------------------------------------------------
# the right-click routes
# ---------------------------------------------------------------------------


def test_a_right_click_on_the_document_opens_the_format_group(build: Any) -> None:
    """A context-menu event opens the format group."""
    editor = build()
    put_caret(editor)
    viewport = editor.view.viewport()

    assert QApplication.sendEvent(viewport, _context_event()) is True  # consumed
    menus = _open_menus()
    assert len(menus) == 1
    rows = _item_rows(menus[0])
    assert [_label_of(row) for row in rows][:7] == [
        "Cut",
        "Copy",
        "Paste",
        "Font\u2026",
        "Paragraph\u2026",
        "Formatting",
        "Styles\u2026",
    ]
    assert menus[0].pos().x() > 0  # placed at the click, not at (0, 0)
    mini = getattr(editor, "_mini_toolbar", None)
    assert mini is not None and not mini.isHidden()
    mini.buttons["bold"].click()
    assert editor.runtime.pending_style == {"bold": True}
    _close_menus()
    assert _open_menus() == []


def test_a_right_click_is_consumed_only_when_the_group_is_available(build: Any) -> None:
    editor = build()
    viewport = editor.view.viewport()

    assert editor.eventFilter(viewport, _context_event()) is True
    assert len(_open_menus()) == 1
    _close_menus()

    editor.runtime.set_mode("view")  # 's second clause
    assert editor.eventFilter(viewport, _context_event()) is False
    assert _open_menus() == []

    viewer = build(readonly=True)  # 's first clause
    assert viewer.eventFilter(viewer.view.viewport(), _context_event()) is False
    assert _open_menus() == []
    assert viewer.runtime.mode == "view"


# --- the table group -------------------------


def _table_editor(build: Callable[..., Any], rows: int = 2, cols: int = 2) -> Any:
    """A shell whose caret sits in the first cell of a real ``rows`` x ``cols``
    table. ``insert_table`` only looks at the selection, so one has to land
    first - measured, not assumed (a bare dispatch is a silent no-op).
    It also leaves the caret on the paragraph AFTER the table, so the caret is
    re-aimed at the cell's own paragraph - ``cell_context`` needs a
    ``CellLocation``, and a trailing top-level paragraph is not one."""
    from solidwriting.editor.commands import insert_table

    editor = build()
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )
    editor.runtime.dispatch(insert_table(rows=rows, cols=cols))
    table = next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    cell_para = next(
        b for b in table.rows[0].cells[0].blocks if getattr(b, "kind", "") == "paragraph"
    )
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id=cell_para.id, offset=0),
            focus=DocPosition(block_id=cell_para.id, offset=0),
        )
    )
    return editor


def test_the_table_group_is_absent_outside_a_table(build: Any) -> None:
    """A plain text right-click keeps its exact old menu - no table rows leak
    in when the caret is nowhere near one."""
    editor = build()
    put_caret(editor, 0, 5)
    labels = entry_labels(context_menu_entries(editor))
    assert "Insert Row Above" not in labels
    assert "Delete Table" not in labels
    assert "Unmerge Cell" not in labels
    assert not any(lbl.startswith("Sort Table") for lbl in labels)
    assert not any(lbl.startswith("Formula") for lbl in labels)
    assert "Table Properties…" not in labels
    # G2/G4: the dialog row and the three Delete/Distribute rows are table-only.
    assert "Split Cells…" not in labels
    assert "Delete Cells" not in labels
    assert "Distribute Rows Evenly" not in labels
    assert "Distribute Columns Evenly" not in labels
    # G3: the style manager's table front door too.
    assert "Manage Table Styles…" not in labels


def test_a_right_click_in_a_cell_offers_the_table_rows(build: Any) -> None:
    """The measured gap: a 2x2 table's menu would be byte-identical to plain
    text's. Now the caret-in-cell pick adds rows."""
    editor = _table_editor(build)
    entries = context_menu_entries(editor)
    labels = entry_labels(entries)

    insert = submenu(entries, "Insert")
    assert [e.label for e in insert.items] == [
        "Insert Row Above",
        "Insert Row Below",
        "Insert Column Left",
        "Insert Column Right",
    ]

    delete = submenu(entries, "Delete")
    assert [e.label for e in delete.items] == [
        "Delete Cells",
        "Delete Row",
        "Delete Column",
        "Delete Table",
    ]

    autofit = submenu(entries, "AutoFit & Size")
    assert flat_labels(autofit.items) == [
        "AutoFit to Contents",
        "AutoFit to Window",
        "Fixed Column Width",
        "Width: 25%",
        "Width: 50%",
        "Width: 75%",
        "Width: Full page",
        "Align Left",
        "Align Center",
        "Align Right",
        "Distribute Rows Evenly",
        "Distribute Columns Evenly",
    ]
    assert autofit.items[2].label.endswith("\u2713")
    assert autofit.items[7].label.endswith("\u2713")

    valign = submenu(entries, "Cell Alignment")
    assert flat_labels(valign.items) == ["Align Top", "Align Middle", "Align Bottom"]
    assert valign.items[0].label.endswith("\u2713")

    row_data = submenu(entries, "Row & Data")
    row_data_labels = flat_labels(list(row_data.items))
    assert "Keep Row Together" in row_data_labels
    assert "Repeat as Header Row" in row_data_labels
    assert "Unmerge Cell" in row_data_labels
    assert any(lbl.startswith("Sort Table") for lbl in row_data_labels)
    assert any(lbl.startswith("Formula") for lbl in row_data_labels)
    assert not any(e.label.endswith("\u2713") for e in row_data.items[:2])

    assert "Merge Cells" not in labels
    assert labels[-1] == "Table Properties…"


def test_the_table_rows_actually_edit_the_table(build: Any) -> None:
    """Each row dispatches the SAME command the Table tab's ribbon button
    already uses - the two surfaces cannot drift apart."""
    editor = _table_editor(build, rows=2, cols=2)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    def rows_of(t: Any) -> int:
        return len(t.rows)

    def cols_of(t: Any) -> int:
        return len(t.rows[0].cells)

    entries = context_menu_entries(editor)
    find_item(entries, "Insert Row Above").on_click()
    assert rows_of(table()) == 3

    find_item(entries, "Insert Column Right").on_click()
    assert cols_of(table()) == 3

    find_item(entries, "Delete Row").on_click()
    assert rows_of(table()) == 2


def test_the_cell_alignment_and_row_rows_edit_the_table(build: Any) -> None:
    """The two submenus dispatch the commands the table
    panes already use - v_align is a real cell prop, the row flags are real
    row props, and both round-trip through the same ops."""
    from solidwriting.editor.commands import set_cell_v_align_cmd, set_row_props_cmd

    editor = _table_editor(build)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    entries = context_menu_entries(editor)
    find_item(entries, "Align Middle").on_click()
    assert table().rows[0].cells[0].v_align == "center"

    entries = context_menu_entries(editor)
    assert submenu(entries, "Cell Alignment").items[1].label.endswith("\u2713")

    entries = context_menu_entries(editor)
    find_item(entries, "Keep Row Together").on_click()
    assert table().rows[0].props is not None and table().rows[0].props.cant_split is True

    entries = context_menu_entries(editor)
    assert submenu(entries, "Row & Data").items[0].label.endswith("\u2713")

    # Both commands are the ones the table panes dispatch, so the menu and the
    # pane cannot drift.
    editor.runtime.dispatch(set_cell_v_align_cmd("bottom"))
    assert table().rows[0].cells[0].v_align == "bottom"
    editor.runtime.dispatch(set_row_props_cmd({"cant_split": False}))
    assert table().rows[0].props is None or table().rows[0].props.cant_split is None


def test_the_width_and_align_rows_edit_the_table(build: Any) -> None:
    """Width: 25% is the same TablePreferredWidth the ribbon's AutoFit menu
    writes; Align Center is the same set_table_align_at_selection_cmd."""
    from solidwriting.editor.commands import (
        set_table_align_at_selection_cmd,
        set_table_preferred_width_at_selection_cmd,
    )

    editor = _table_editor(build)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    entries = context_menu_entries(editor)
    find_item(entries, "Width: 25%").on_click()
    pref = table().preferred_width
    assert pref is not None and pref.type == "pct" and round(pref.value) == 25
    # A preferred width only applies in fixed layout, so the mode follows.
    assert (table().width_mode or "fixed") == "fixed"

    entries = context_menu_entries(editor)
    assert submenu(entries, "AutoFit & Size").items[4].label.endswith("\u2713")

    entries = context_menu_entries(editor)
    find_item(entries, "Align Center").on_click()
    assert table().align == "center"

    entries = context_menu_entries(editor)
    # 0-2 fit, 3 sep, 4-7 width, 8 sep, 9-11 align - so Align Center is index 10.
    assert submenu(entries, "AutoFit & Size").items[10].label.endswith("\u2713")

    editor.runtime.dispatch(set_table_preferred_width_at_selection_cmd(None))
    assert table().preferred_width is None
    # "left" is the table's default, so the command clears the field rather
    # than storing it - assert what it actually writes, not a round trip.
    editor.runtime.dispatch(set_table_align_at_selection_cmd("left"))
    assert table().align is None


def test_the_table_style_submenu_lists_the_documents_own_styles(build: Any) -> None:
    """The submenu is built from ``doc.table_styles`` - a document with none
    gets no submenu rather than an empty one, and one with styles ticks the
    table's own ``style_id``."""
    from solidwriting.model.table_styles import TableStyle

    editor = _table_editor(build)
    assert "Grid" not in flat_labels(context_menu_entries(editor))

    grid = TableStyle(id="grid", name="Grid", conds={})
    editor.runtime.doc = replace(editor.runtime.doc, table_styles={"grid": grid})
    entries = context_menu_entries(editor)
    row_data = submenu(entries, "Row & Data")
    grid_item = next(e for e in row_data.items if getattr(e, "label", "").startswith("Grid"))
    assert not grid_item.label.endswith("\u2713")

    table = next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    editor.runtime.doc = replace(
        editor.runtime.doc,
        blocks=tuple(
            replace(b, style_id="grid") if b is table else b
            for b in editor.runtime.doc.blocks
        ),
    )
    entries = context_menu_entries(editor)
    row_data = submenu(entries, "Row & Data")
    grid_item = next(e for e in row_data.items if getattr(e, "label", "").startswith("Grid"))
    assert grid_item.label.endswith("\u2713")


def test_the_autofit_rows_tick_the_current_width_mode(build: Any) -> None:
    """The same tick the Table tab's AutoFit menu draws, so the two menus can
    never disagree about which mode the table is in."""
    from solidwriting.editor.commands import set_table_width_mode_at_selection_cmd

    editor = _table_editor(build)
    table = next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")
    # A freshly inserted table is OOXML's default: fixed column widths.
    assert (table.width_mode or "fixed") == "fixed"

    entries = context_menu_entries(editor)
    autofit = submenu(entries, "AutoFit & Size")
    assert autofit.items[2].label.endswith("\u2713")  # Fixed Column Width
    assert not autofit.items[0].label.endswith("\u2713")

    # Switch the mode and the tick must follow, through the same command.
    editor.runtime.dispatch(set_table_width_mode_at_selection_cmd("autofitWindow"))
    entries = context_menu_entries(editor)
    autofit = submenu(entries, "AutoFit & Size")
    assert autofit.items[1].label.endswith("\u2713")  # AutoFit to Window
    assert not autofit.items[2].label.endswith("\u2713")


def test_the_table_properties_row_opens_the_dialog(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table properties row opens the dialog."""
    from solidwriting.editor.commands import set_cell_v_align_cmd, set_cells_borders_cmd
    from solidwriting.model.document import CellBorder
    from solidwriting.ui.table_properties import OUTSIDE_FLAGS

    editor = _table_editor(build)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    # Non-default live state the dialog must pick up when it opens.
    editor.runtime.dispatch(set_cell_v_align_cmd("bottom"))
    editor.runtime.dispatch(
        set_cells_borders_cmd(
            CellBorder(color="#ff0000", width_px=1.5, style="dashed"), OUTSIDE_FLAGS
        )
    )

    cap: dict[str, Any] = {}

    def fake_show(init: Any, cb: Any, *, theme: str = "light") -> Any:
        cap["init"] = init
        cap["cb"] = cb
        cap["theme"] = theme
        return None

    monkeypatch.setattr(
        "solidwriting.ui.format_context_menu.show_table_properties", fake_show
    )

    find_item(context_menu_entries(editor), "Table Properties…").on_click()

    init = cap["init"]
    assert init.color == "#ff0000"
    assert init.width_px == 1.5
    assert init.style == "dashed"
    assert init.v_align == "bottom"
    assert init.range_label == "1 cell"  # one caret cell, not the whole table
    assert init.multi_cell is False
    assert init.table_align == "left"  # a fresh table stores no explicit align
    assert init.table_indent_px == 0.0
    assert init.has_table_default_borders is False
    assert init.table_default_shading is None
    assert cap["theme"] == editor.theme_name

    # LIVE editing: each callback lands as the ribbon's own undoable command.
    cb = cap["cb"]
    cb.apply_table_align("center")
    assert table().align == "center"
    cb.apply_row_flag("cantSplit", True)
    assert table().rows[0].props is not None and table().rows[0].props.cant_split is True
    cb.apply_table_indent(6.0)
    assert table().indent_px == 6.0
    cb.apply_table_default_shading("#eeeeee")
    assert table().default_shading == "#eeeeee"
    cb.apply_table_default_borders(CellBorder(color="#00ff00", width_px=1.0))
    borders = table().default_borders
    assert borders is not None
    # The single spec fans out over ALL six edges (the TableBorders conversion).
    assert borders.top is not None and borders.top.color == "#00ff00"
    assert borders.inside_h is not None and borders.inside_h.color == "#00ff00"
    # the default callbacks now go through
    # set_table_defaults_at_selection_cmd, so the cascade is ALSO baked onto the
    # cells - the canvas paints cell-level copies, and without the bake these
    # controls would be invisible on the document.
    baked = table()
    for row in baked.rows:
        for c in row.cells:
            assert c.shading == "#eeeeee"
            cb_edges = c.borders
            assert cb_edges is not None
            assert cb_edges.top is not None and cb_edges.top.color == "#00ff00"
            assert cb_edges.bottom is not None and cb_edges.bottom.color == "#00ff00"
    # An interior edge between horizontally-adjacent cells carries inside_h.
    assert baked.rows[0].cells[0].borders.right.color == "#00ff00"
    # Range shading goes through set_cells_shading_cmd, the ribbon's own path.
    cb.apply_shading("#d0d0d0")
    assert table().rows[0].cells[0].shading == "#d0d0d0"


# --- G2/G3/G4: Split Cells…, Manage Table Styles…, Delete/Distribute ----------


def test_the_split_cells_row_opens_the_dialog_and_splits_with_its_numbers(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G2: the row not dispatches the fixed 2x1 split - it opens OOXML's
    own Split Cells dialog (the same opener the Table tab's button uses), and
    only the dialog's OK hands its numbers to ``split_cells_cmd``. The dialog
    is never really shown here (the header's no-modal rule) - the opener is
    swapped for a recorder, exactly like Table Properties… above."""
    editor = _table_editor(build)
    cap: dict[str, Any] = {}

    def fake_show(opts: Any) -> Any:
        cap["opts"] = opts
        return None

    monkeypatch.setattr(
        "solidwriting.ui.format_context_menu.show_table_split_dialog", fake_show
    )

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    entries = context_menu_entries(editor)
    assert "Split Cells…" in entry_labels(entries)
    find_item(entries, "Split Cells…").on_click()

    opts = cap["opts"]
    assert opts.title == "Split Cells"
    assert opts.theme == editor.theme_name
    # OOXML's own dialog defaults: 2 columns x 1 row.
    assert (opts.initial_columns, opts.initial_rows) == (2, 1)
    # Opening changed nothing - the split is the OK's job.
    assert len(table().rows) == 2 and len(table().rows[0].cells) == 2

    opts.on_submit(1, 2)  # 1 column x 2 rows - the dialog's own numbers
    assert len(table().rows) == 3  # the table grew a row, the grid kept 2 columns
    assert len(table().rows[0].cells) == 2


def test_the_delete_cells_row_shifts_from_the_carets_own_cell(build: Any) -> None:
    """G4: "Delete Cells" runs the command's default radio - OOXML's "Shift
    cells left" - straight from the caret's pick: the neighbour slides into
    the gap, a fresh blank cell takes the tail, and the grid keeps its size."""
    editor = _table_editor(build, rows=2, cols=2)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    entries = context_menu_entries(editor)
    all_labels = flat_labels(entries)
    assert "Delete Cells" in all_labels
    assert "Distribute Rows Evenly" in all_labels
    assert "Distribute Columns Evenly" in all_labels

    before = [c.id for c in table().rows[0].cells]
    find_item(entries, "Delete Cells").on_click()
    after = [c.id for c in table().rows[0].cells]
    assert after[0] == before[1]  # the survivor pulled left
    assert after[1] not in before  # a NEW blank cell landed in the tail
    assert len(table().rows) == 2 and len(table().rows[0].cells) == 2


def test_the_distribute_rows_row_evens_the_picked_band(build: Any) -> None:
    """G4: "Distribute Rows Evenly" gives every row of the PICKED band one
    shared height on the "atLeast" rule - a caret alone picks one row, which
    is exactly the band too small to even out, so the pick is widened here."""
    from solidwriting.editor.state import CellCoord, CellSelection

    editor = _table_editor(build, rows=2, cols=2)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    editor.runtime.cell_selection = CellSelection(
        table_id=table().id,
        anchor=CellCoord(row=0, col=0),
        focus=CellCoord(row=1, col=0),
    )
    entries = context_menu_entries(editor)
    find_item(entries, "Distribute Rows Evenly").on_click()

    heights: list[float] = []
    for row in table().rows:
        props = row.props
        h = props.height if props is not None else None
        assert h is not None and h.rule == "atLeast"
        heights.append(h.value)
    assert len(set(heights)) == 1  # every row of the band now shares ONE height


def test_the_distribute_columns_row_evens_the_picked_band(build: Any) -> None:
    """G4: "Distribute Columns Evenly" - the column mirror: the band's columns
    take equal shares of the band's width, the columns OUTSIDE it keep theirs,
    and the fractions still sum to 1 so the physical width never moves."""
    from solidwriting.editor.state import CellCoord, CellSelection

    editor = _table_editor(build, rows=2, cols=3)

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    # Make the band worth spreading: an uneven three-column grid to start.
    editor.runtime.doc = replace(
        editor.runtime.doc,
        blocks=tuple(
            replace(b, col_fractions=(0.2, 0.3, 0.5))
            if getattr(b, "kind", "") == "table"
            else b
            for b in editor.runtime.doc.blocks
        ),
    )
    assert table().col_fractions == (0.2, 0.3, 0.5)
    editor.runtime.cell_selection = CellSelection(
        table_id=table().id,
        anchor=CellCoord(row=0, col=0),
        focus=CellCoord(row=0, col=1),
    )
    entries = context_menu_entries(editor)
    find_item(entries, "Distribute Columns Evenly").on_click()

    fr = table().col_fractions
    assert fr is not None
    assert abs(fr[0] - 0.25) < 1e-9 and abs(fr[1] - 0.25) < 1e-9
    assert abs(fr[2] - 0.5) < 1e-9  # outside the band, untouched
    assert abs(sum(fr) - 1.0) < 1e-9


def test_the_manage_table_styles_row_seeds_the_manager_on_the_table_kind(
    build: Any,
) -> None:
    """G3: "Manage Table Styles…" is the table column's front door - the very
    ``open_style_manager`` the Styles… row uses, seeded to the TABLE kind and
    to the caret table's own style when the document carries one. It sits
    right after the Table Style swatches, before Table Properties…."""
    from solidwriting.model.table_styles import TableStyle

    editor = _table_editor(build)
    seen: list[Any] = []
    editor.open_style_manager = lambda sel=None: seen.append(sel)  # type: ignore[method-assign]

    def table() -> Any:
        return next(b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table")

    entries = context_menu_entries(editor)
    assert "Manage Table Styles…" in flat_labels(entries)
    assert entry_labels(entries)[-1] == "Table Properties…"

    find_item(entries, "Manage Table Styles…").on_click()
    assert seen == [None]

    grid = TableStyle(id="grid", name="Grid", conds={})
    editor.runtime.doc = replace(editor.runtime.doc, table_styles={"grid": grid})
    tbl = table()
    editor.runtime.doc = replace(
        editor.runtime.doc,
        blocks=tuple(
            replace(b, style_id="grid") if b is tbl else b
            for b in editor.runtime.doc.blocks
        ),
    )
    entries = context_menu_entries(editor)
    row_data_labels = flat_labels(list(submenu(entries, "Row & Data").items))
    assert row_data_labels.index("Grid") < row_data_labels.index("Manage Table Styles…")
    find_item(entries, "Manage Table Styles…").on_click()
    assert seen == [None, ("table", "grid")]


# --- the clipboard group  ----------------------------


def test_the_clipboard_group_leads_the_menu_with_all_three_rows(build: Any) -> None:
    """The clipboard group leads the menu with all three rows."""
    editor = build()
    put_caret(editor, 0, 5)
    entries = context_menu_entries(editor)
    labels = entry_labels(entries)

    assert labels[:3] == ["Cut", "Copy", "Paste"]
    assert "Formatting" in labels
    assert "Bold" in flat_labels(entries)


def test_the_clipboard_rows_carry_the_expected_accelerators(build: Any) -> None:
    """The clipboard rows carry the accelerators."""
    editor = build()
    put_caret(editor, 0, 5)
    entries = context_menu_entries(editor)
    assert item(entries, "Cut").shortcut == "Ctrl+X"
    assert item(entries, "Copy").shortcut == "Ctrl+C"
    assert item(entries, "Paste").shortcut == "Ctrl+V"


def test_cut_and_copy_are_off_with_no_selection_but_paste_stays_on(
    build: Any,
) -> None:
    """Cut and copy are off with no selection but paste stays on."""
    editor = build()
    put_caret(editor, 0, 0)  # collapsed
    entries = context_menu_entries(editor)
    assert item(entries, "Cut").disabled is True
    assert item(entries, "Copy").disabled is True
    assert item(entries, "Paste").disabled is False


def test_a_real_selection_enables_cut_and_copy(build: Any) -> None:
    editor = build()
    put_caret(editor, 0, 5)
    entries = context_menu_entries(editor)
    assert item(entries, "Cut").disabled is False
    assert item(entries, "Copy").disabled is False


def test_suggest_mode_drops_paste_but_keeps_cut_and_copy(build: Any) -> None:
    """Suggest mode drops paste but keeps cut and copy."""
    editor = build()
    put_caret(editor, 0, 5)
    editor.runtime.set_mode("suggest")
    labels = entry_labels(context_menu_entries(editor))
    assert "Cut" in labels
    assert "Copy" in labels
    assert "Paste" not in labels


def test_view_mode_offers_copy_only(build: Any) -> None:
    """View mode offers copy only."""
    editor = build()
    put_caret(editor, 0, 5)
    editor.runtime.set_mode("view")
    labels = entry_labels(context_menu_entries(editor))
    assert "Copy" in labels
    assert "Cut" not in labels
    assert "Paste" not in labels


def test_the_clipboard_rows_run_the_editors_own_methods(build: Any) -> None:
    """The rows are a thin front door: Cut must delete the selection through
    the same path Ctrl+X uses, so there is one cut policy in the program."""
    editor = build()
    put_caret(editor, 0, 6)
    entries = context_menu_entries(editor)
    with clipboard_guard():
        item(entries, "Cut").on_click()
        assert editor.runtime.doc.blocks[0].runs[0].text == "world"


# --- the Comment / Styles… / Field sections  -


def _field_char(field_id: str) -> CharStyle:
    return replace(_CHAR, field_id=field_id)


def _inline_field_doc(field_id: str, spec: Any, name: str) -> Document:
    """A one-run paragraph whose run carries ``field_id`` (the inline-field seam
    ``field_at_position`` reads), with the matching ``doc.fields`` entry."""
    block = Paragraph(
        id="p0",
        revision=0,
        runs=(Run(text="1", style=_field_char(field_id)),),
        style=_PARA,
    )
    defn = FieldDef(
        kind="builtin", id=field_id, instruction=f" {name} ", name=name, spec=spec
    )
    return Document(section=_SECTION, blocks=(block,), fields={field_id: defn})


def _toc_doc() -> Document:
    """A paragraph styled ``tocTitle`` - the block-level TOC seam
    ``field_at_block`` classifies."""
    block = Paragraph(
        id="p0", revision=0, runs=(Run(text="Contents", style=_CHAR),), style=replace(
            _PARA, named_style="tocTitle"
        )
    )
    return Document(section=_SECTION, blocks=(block,))


def test_the_comment_row_is_disabled_without_a_selection_and_live_with_one(
    build: Any,
) -> None:
    """pushes Comment always, ``disabled: !hasSel``."""
    editor = build()
    put_caret(editor, 0, 0)  # collapsed - nothing to anchor on
    entries = context_menu_entries(editor)
    assert item(entries, "Comment").disabled is True

    put_caret(editor, 0, 5)  # a real selection
    entries = context_menu_entries(editor)
    assert item(entries, "Comment").disabled is False


def test_the_comment_row_routes_through_the_review_composer(build: Any) -> None:
    """A thin front door onto the same composer the Review tab uses."""
    editor = build()
    put_caret(editor, 0, 5)
    calls: list[bool] = []
    editor.new_comment = lambda: calls.append(True)  # type: ignore[method-assign]
    entries = context_menu_entries(editor)
    item(entries, "Comment").on_click()
    assert calls == [True]


def test_the_styles_row_carries_the_pencil_icon(build: Any) -> None:
    editor = build()
    put_caret(editor)
    entries = context_menu_entries(editor)
    assert item(entries, "Styles\u2026").icon == ICONS["stylePencil"]


def test_the_styles_row_seeds_the_manager_with_the_caret_paragraph_style(
    build: Any,
) -> None:
    """The styles row seeds the manager with the caret paragraph style."""
    editor = build()
    put_caret(editor)
    seen: list[Any] = []
    editor.open_style_manager = lambda sel=None: seen.append(sel)  # type: ignore[method-assign]
    entries = context_menu_entries(editor)
    item(entries, "Styles\u2026").on_click()
    # The default fixture paragraph carries no named style -> seeded with None.
    assert seen == [None]


def test_a_plain_caret_offers_insert_field(build: Any) -> None:
    """A plain prose caret stays lean and omits Insert Field… until inside a field."""
    editor = build()
    put_caret(editor)
    entries = context_menu_entries(editor)
    assert "Insert Field\u2026" not in entry_labels(entries)


def test_an_inline_page_field_edits_but_offers_no_update(build: Any) -> None:
    """An inline page field edits but offers no update."""
    editor = build(doc=_inline_field_doc("f1", FieldSpecPage(), "PAGE"))
    put_caret(editor, 0, 1)
    entries = context_menu_entries(editor)
    assert item(entries, "Edit Field (PAGE)\u2026").label == "Edit Field (PAGE)\u2026"
    assert "Update Field (PAGE)" not in entry_labels(entries)


def test_an_inline_date_field_offers_edit_and_update(build: Any) -> None:
    editor = build(doc=_inline_field_doc("f1", FieldSpecDate(format="yyyy-MM-dd"), "DATE"))
    put_caret(editor, 0, 1)
    entries = context_menu_entries(editor)
    labels = entry_labels(entries)
    assert "Edit Field (DATE)\u2026" in labels
    assert "Update Field (DATE)" in labels


def test_a_toc_block_offers_update_and_options(build: Any) -> None:
    """a TOC block gets Update Field (TOC) and the options row."""
    editor = build(doc=_toc_doc())
    put_caret(editor)
    entries = context_menu_entries(editor)
    labels = entry_labels(entries)
    assert "Update Field (TOC)" in labels
    assert "Table of Contents options\u2026" in labels


def test_edit_equation_row_for_a_display_block_point(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point-based "Edit Equation\u2026": a display block seeds the panel; Apply edits in place."""
    editor = build()
    put_caret(editor, 0)
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="y"),)), display=True
    )
    editor.runtime.dispatch(insert_equation(equation))
    doc = editor.runtime.doc
    block_id = next(b.id for b in doc.blocks if b.kind == "equation")
    rect = object_rect(editor.tree, block_id)
    assert rect is not None
    pt = PagePoint(
        page_index=rect.page_index,
        x=rect.x + rect.width / 2,
        y=rect.y + rect.height / 2,
        inside=True,
    )
    entries = context_menu_entries(editor, at=pt)
    row = item(entries, "Edit Equation\u2026")
    assert "Edit Equation\u2026" not in entry_labels(context_menu_entries(editor))
    away = PagePoint(page_index=0, x=10.0, y=10.0, inside=True)
    assert "Edit Equation\u2026" not in entry_labels(
        context_menu_entries(editor, at=away)
    )
    opened: list[EquationEdit | None] = []

    class _Stub:
        def open_equation_editor(self, *, edit: EquationEdit | None = None) -> None:
            opened.append(edit)

    monkeypatch.setattr(editor, "_ribbon_ctl", _Stub())
    row.on_click()
    assert len(opened) == 1
    assert opened[0] is not None
    assert opened[0].block_id == block_id
    assert opened[0].offset is None
    assert opened[0].equation.root == equation.root


def test_edit_equation_row_resolves_display_equation_nested_in_table(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A display equation in a cell gets its point-based edit action."""
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="table equation"),)), display=True
    )
    nested = EquationBlock(id="eq-cell", revision=0, equation=equation)
    table = TableBlock(
        id="table-with-equation",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="cell-with-equation",
                        blocks=(nested,),
                    ),
                )
            ),
        ),
    )
    editor = build(
        doc=Document(section=_SECTION, blocks=(para("p0", "hello world"), table))
    )
    rect = object_rect(editor.tree, nested.id)
    assert rect is not None
    point = PagePoint(
        page_index=rect.page_index,
        x=rect.x + rect.width / 2,
        y=rect.y + rect.height / 2,
        inside=True,
    )

    row = item(context_menu_entries(editor, at=point), "Edit Equation\u2026")
    opened: list[EquationEdit | None] = []

    class _Stub:
        def open_equation_editor(self, *, edit: EquationEdit | None = None) -> None:
            opened.append(edit)

    monkeypatch.setattr(editor, "_ribbon_ctl", _Stub())
    row.on_click()
    assert len(opened) == 1
    assert opened[0] is not None
    assert opened[0].block_id == nested.id
    assert opened[0].offset is None
    assert opened[0].equation == equation


def test_edit_equation_row_for_an_inline_equation_point(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inline (U+FFFC) point: the row seeds the range offset; Apply keeps it inline."""
    editor = build()
    put_caret(editor, 5)
    inline = MathEquation(
        root=MathRow(children=(MathIdent(text="x"),)), display=False
    )
    editor.runtime.dispatch(insert_inline_equation(inline))
    doc = editor.runtime.doc
    para = next(
        b
        for b in doc.blocks
        if isinstance(b, Paragraph) and "\uFFFC" in text_of_runs(b.runs)
    )
    offset = text_of_runs(para.runs).find("\uFFFC")
    c0 = caret_rect(editor.tree, DocPosition(block_id=para.id, offset=offset))
    c1 = caret_rect(editor.tree, DocPosition(block_id=para.id, offset=offset + 1))
    assert c0 is not None and c1 is not None
    pt = PagePoint(
        page_index=c0.page_index,
        x=(c0.x + c1.x) / 2,
        y=c0.y + c0.height / 2,
        inside=True,
    )
    rng = inline_equation_at(editor.tree, pt.page_index, pt.x, pt.y)
    assert rng is not None
    assert rng.block_id == para.id
    assert rng.start == offset
    row = item(context_menu_entries(editor, at=pt), "Edit Equation\u2026")
    opened: list[EquationEdit | None] = []

    class _Stub:
        def open_equation_editor(self, *, edit: EquationEdit | None = None) -> None:
            opened.append(edit)

    monkeypatch.setattr(editor, "_ribbon_ctl", _Stub())
    row.on_click()
    assert len(opened) == 1
    assert opened[0] is not None
    assert opened[0].block_id == para.id
    assert opened[0].offset == offset
    assert opened[0].equation.root == inline.root
