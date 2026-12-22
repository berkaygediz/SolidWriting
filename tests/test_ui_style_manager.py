# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for UI style manager."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any, cast

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from solidwriting.editor.commands import NamedStyleSpec
from solidwriting.editor.state import Command, EditorState
from solidwriting.model.document import Document, PageMargins, SectionProps
from solidwriting.model.lists import bullet_list_definition
from solidwriting.model.ops import apply_op
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, default_stylesheet, style_by_id
from solidwriting.ui.context_menu import MenuItem, MenuSeparator
from solidwriting.ui.style_editor_list import ListStyleController
from solidwriting.ui.style_editor_table import TableStyleController
from solidwriting.ui.style_editor_text import StyleEditorController
from solidwriting.ui.style_manager import (
    FALLBACK_CHAR,
    FALLBACK_PARA,
    KIND_LABELS,
    KIND_ORDER,
    ChildContent,
    ChildRenderOptions,
    RailCard,
    StyleKind,
    StyleManagerController,
    StyleManagerEditor,
    StyleManagerHandle,
    StyleManagerOptions,
    based_on_options,
    default_table_style,
    derive_id,
    sample_blocks,
    show_style_manager,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

# --- fakes -------------------------------------------------------------------


class _FakeChild:
    """The ``ChildDocument`` double - records every render."""

    def __init__(self, *, boom: bool = False) -> None:
        self.rendered: list[tuple[QWidget, ChildContent, ChildRenderOptions]] = []
        self.destroyed = 0
        self.boom = boom

    def render(
        self, host: QWidget, content: ChildContent, opts: ChildRenderOptions
    ) -> None:
        if self.boom and content.kind == "blocks":  # only refreshPreview catches
            raise RuntimeError("preview is best-effort")  
        self.rendered.append((host, content, opts))

    def destroy(self) -> None:
        self.destroyed += 1


class _FakeEditor:
    """``StyleManagerEditor`` - ``dispatch`` runs the command for real."""

    def __init__(self, doc: Document) -> None:
        self.doc = doc
        self.child = _FakeChild()
        self.focus_calls = 0
        self.dispatch_count = 0

    def get_document(self) -> Document:
        return self.doc

    def create_child(self) -> _FakeChild:
        return self.child

    def focus(self) -> None:
        self.focus_calls += 1

    def dispatch(self, cmd: Command) -> None:
        self.dispatch_count += 1
        txn = cmd(EditorState(doc=self.doc, selection=None))
        if txn is not None:
            doc = self.doc
            for op in txn.ops:
                doc = apply_op(doc, op).doc
            self.doc = doc


# --- fixtures + helpers ------------------------------------------------------


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a failure)."""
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


def _doc(*, with_collections: bool = True, dupes: bool = False) -> Document:
    """A document with a character style, one list and one table style."""
    sheet = default_stylesheet()
    styles = (
        *sheet.styles,
        NamedStyle(
            id="Emphasis",
            name="Emphasis",
            type="character",
            char={"italic": True},
            para={},
        ),
    )
    if dupes:  # - identical except for the name ⇒ exactly one merge
        styles = (
            *styles,
            NamedStyle(id="DupA", name="Dup A", char={"bold": True}, para={}),
            NamedStyle(id="DupB", name="Dup B", char={"bold": True}, para={}),
        )
    return Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(),
        stylesheet=replace(sheet, styles=styles),
        lists=(
            {"custom-list-1": bullet_list_definition("custom-list-1", "\u2022")}
            if with_collections
            else None
        ),
        table_styles=(
            {"CustomTable1": default_table_style("CustomTable1")}
            if with_collections
            else None
        ),
    )


def _open(
    doc: Document | None = None,
    *,
    initial: tuple[StyleKind, str] | None = None,
    on_close: Callable[[], None] | None = None,
    boom: bool = False,
    theme: str = "light",
) -> tuple[StyleManagerHandle, _FakeEditor]:
    editor = _FakeEditor(_doc() if doc is None else doc)
    editor.child = _FakeChild(boom=boom)
    handle = show_style_manager(
        StyleManagerOptions(
            editor=editor,
            initial_selection=initial,
            on_close=on_close,
            theme=theme,  # type: ignore[arg-type]
        )
    )
    return handle, editor


def _cls(widget: QWidget) -> list[str]:
    """Native scaffold marker: objectName plus enabled boolean flags."""
    flags = [flag for flag in ("danger", "primary") if widget.property(flag) is True]
    return [widget.objectName(), *flags]


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


def _selected(ctl: StyleManagerController) -> list[RailCard]:
    return [c for c in ctl.rail if c.widget.property("sel") is True]


def _card(ctl: StyleManagerController, id: str) -> RailCard:
    for c in ctl.rail:
        if c.id == id:
            return c
    raise AssertionError(f"no rail card for {id!r}")


def _entries(items: tuple[Any, ...]) -> list[MenuItem]:
    return [e for e in items if isinstance(e, MenuItem)]


def _labels(items: tuple[Any, ...]) -> list[str]:
    return [e.label for e in _entries(items)]


def _sheet_of(ctl: StyleManagerController) -> Stylesheet:
    """The controller's live sheet - ``sheet``."""
    return ctl.sheet()


def _sheet(editor: _FakeEditor) -> Stylesheet:
    sheet = editor.doc.stylesheet
    assert sheet is not None
    return sheet


def _text_pane(ctl: StyleManagerController) -> StyleEditorController:
    held = ctl.held
    assert held is not None and held.kind == "text"
    return cast(StyleEditorController, held.ctl)


def _list_pane(ctl: StyleManagerController) -> ListStyleController:
    held = ctl.held
    assert held is not None and held.kind == "list"
    return cast(ListStyleController, held.ctl)


def _table_pane(ctl: StyleManagerController) -> TableStyleController:
    held = ctl.held
    assert held is not None and held.kind == "table"
    return cast(TableStyleController, held.ctl)


def _previews(
    editor: _FakeEditor, handle: StyleManagerHandle
) -> list[tuple[ChildContent, ChildRenderOptions]]:
    """Renders that targeted the preview host (``prevHost``, )."""
    return [
        (c, o)
        for h, c, o in editor.child.rendered
        if h is handle.widgets.prev_host
    ]


# The double must satisfy the injected Protocol structurally.
_EDITOR_PROTOCOL: StyleManagerEditor = _FakeEditor(_doc())


# --- constants ---------------------------------------------------------------


def test_the_style_manager_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """The inactive 62-line sheet is gone; every colour rides a role.

    Both themes are probed on the roles the inactive sheet spelled out: the modal ground, the
    head ground and title ink, the close button's ink, the rail and preview-column grounds,
    the section and preview-caption inks, a card's name and ``default`` badge, its selection
    ground and border, the regular footer buttons and the primary Apply button. The two
    DOCUMENT samples - the preview host and the rail swatches - stay white paper in BOTH
    themes.
    """
    for theme in ("light", "dark"):
        handle, _editor = _open(theme=theme)
        shell, w = handle.shell, handle.widgets
        panel, rail = (
            ("#f7f7f5", "#f7f7f5")
            if theme == "light"
            else ("#1e1f22", "#1e1f22")
        )
        assert shell.dialog.styleSheet() == "", f"{theme}: the dialog wears a sheet"
        # NATIVE TITLE BAR: head ground, title ink and × ink are inactive with
        # the frameless-era chrome - ``head``/``title_el``/``close_btn`` are
        # None and only body/foot wear shell chrome.
        assert shell.head is None, f"{theme}: retired head is back"
        assert shell.title_el is None, f"{theme}: retired title is back"
        assert shell.close_btn is None, f"{theme}: retired in-dialog × is back"
        assert shell.dialog.windowTitle() == "Manage Styles"
        for widget in (shell.body, shell.foot):
            assert widget.styleSheet() == "", f"{theme}: shell chrome wears a sheet"
        for widget in (w.list_host, w.editor_host, w.preview_col, w.prev_host):
            assert widget.styleSheet() == "", f"{theme}: a body column wears a sheet"
        assert _hex(shell.dialog, QPalette.ColorRole.Window) == panel
        assert _hex(w.list_host, QPalette.ColorRole.Window) == rail
        assert _hex(w.preview_col, QPalette.ColorRole.Window) == rail

        headings = [
            lab
            for lab in w.list_host.findChildren(QLabel)
            if _cls(lab) == ["h4"]
        ]
        assert len(headings) == 4
        for lab in headings:
            assert _hex(lab, QPalette.ColorRole.WindowText) == (
                "#52525b" if theme == "light" else "#b0b7c3"
            )
        caption = next(
            lab for lab in w.preview_col.findChildren(QLabel) if lab.text() == "Preview"
        )
        assert _hex(caption, QPalette.ColorRole.WindowText) == (
            "#52525b" if theme == "light" else "#b0b7c3"
        )

        card = _card(handle.ctl, "Normal")  # the default card is the selected one
        card_ink, badge_ink, sel_fill, sel_edge = (
            ("#18181b", "#1e3a8a", "#e8f0fe", "#1d4ed8")
            if theme == "light"
            else ("#dfe1e5", "#a9c7ff", "#2e436e", "#7cb0ff")
        )
        for widget in (card.widget, card.name_label, card.badge, card.swatch):
            assert widget is not None and widget.styleSheet() == "", (
                f"{theme}: a rail card wears a sheet"
            )
        assert _hex(card.name_label, QPalette.ColorRole.WindowText) == card_ink
        assert card.badge is not None
        assert _hex(card.badge, QPalette.ColorRole.WindowText) == badge_ink
        assert _hex(card.widget, QPalette.ColorRole.Window) == sel_fill
        assert _hex(card.widget, QPalette.ColorRole.Light) == sel_edge
        assert _hex(card.swatch, QPalette.ColorRole.Window) == "#ffffff"  # paper

        btn_fill, btn_ink, btn_edge = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#25272c", "#dfe1e5", "#8a93a2")
        )
        for button in (w.merge_btn, w.del_btn, w.new_btn, w.close_btn):
            assert _hex(button, QPalette.ColorRole.Button) == btn_fill
            assert _hex(button, QPalette.ColorRole.ButtonText) == btn_ink
            assert _hex(button, QPalette.ColorRole.Light) == btn_edge
        assert _hex(w.apply_btn, QPalette.ColorRole.Button) == (
            "#1d4ed8" if theme == "light" else "#548af7"
        )
        assert _hex(w.apply_btn, QPalette.ColorRole.ButtonText) == (
            "#ffffff" if theme == "light" else "#0b1220"
        )
        handle.close()


def test_the_kind_labels_and_rail_order_match_the_expected_literals() -> None:
    """(labels) and (the rail's iteration order)."""
    assert dict(KIND_LABELS) == {
        "paragraph": "Paragraph styles", "character": "Character styles",
        "list": "List styles", "table": "Table styles",
    }
    assert KIND_ORDER == ("paragraph", "character", "list", "table")


def test_the_fallback_char_and_para_records_match_the_expected_literals() -> None:
    """The preview fallbacks, key-translated."""
    assert FALLBACK_CHAR == {
        "font_family": "Georgia, serif", "font_size_px": 16, "bold": False,
        "italic": False, "underline": False, "strikethrough": False, "color": "#202124",
    }
    assert FALLBACK_PARA == {
        "align": "left", "line_height": 1.5, "space_before_px": 0,
        "space_after_px": 0, "indent_first_line_px": 0, "indent_left_px": 0,
    }


def test_the_default_table_style_matches_the_expected_seed() -> None:
    """``defaultTableStyle`` (the ``B`` grid)."""
    st = default_table_style("CustomTable9")
    assert st.id == "CustomTable9"
    assert st.name == "New Table Style"
    assert st.row_band_size == 1
    assert st.based_on is None and st.col_band_size is None
    assert set(st.conds) == {"wholeTable", "firstRow", "band1Horz"}
    whole = st.conds["wholeTable"]
    assert whole.borders is not None and whole.margin is not None
    for edge in (whole.borders.top, whole.borders.right, whole.borders.bottom):
        assert edge is not None
        assert (edge.color, edge.width_px, edge.style) == ("#bfbfbf", 1.0, None)
    m = whole.margin
    assert (m.top, m.right, m.bottom, m.left) == (1, 6, 1, 6)
    assert st.conds["firstRow"].shading == "#4472c4"
    assert st.conds["firstRow"].char == {"bold": True, "color": "#ffffff"}
    assert st.conds["band1Horz"].shading == "#d9e2f3"


def test_derive_id_prefers_the_spec_id_then_strips_every_space() -> None:
    r"""The id wins when present; otherwise the name is trimmed and stripped of whitespace."""
    assert derive_id(NamedStyleSpec(name="Anything", type="paragraph", id="KeepMe")) == "KeepMe"
    assert derive_id(NamedStyleSpec(name="  My   Style  ", type="paragraph")) == "MyStyle"
    assert (
        derive_id(NamedStyleSpec(name="New Paragraph Style", type="paragraph"))
        == "NewParagraphStyle"
    )


# --- preview sample ----------------------------------------------------------


def test_the_paragraph_preview_is_one_pangram_paragraph() -> None:
    """``sampleBlocks`` paragraph branch ."""
    spec = NamedStyleSpec(
        name="Body Text", type="paragraph", char={"bold": True}, para={"align": "center"}
    )
    blocks = sample_blocks(spec, default_stylesheet())
    assert len(blocks) == 1
    para = blocks[0]
    assert (para.id, para.revision, para.kind) == ("sw-sm-prev", 0, "paragraph")
    assert [r.text for r in para.runs] == [
        "The quick brown fox jumps over the lazy dog. 0123456789"
    ]
    # - the draft's own deltas layered over the FALLBACK records.
    char = para.runs[0].style
    assert (char.bold, char.font_family, char.font_size_px, char.color) == (
        True,
        "Georgia, serif",
        16,
        "#202124",
    )
    assert para.style.align == "center"
    assert para.style.line_height == 1.5
    assert para.style.space_after_px == 0  # the draft defines no basedOn chain


def test_the_character_preview_brackets_the_styled_sample_with_plain_runs() -> None:
    """Three runs, the middle one resolved."""
    spec = NamedStyleSpec(name="Em", type="character", char={"italic": True})
    blocks = sample_blocks(spec, default_stylesheet())
    assert len(blocks) == 1
    para = blocks[0]
    assert [r.text for r in para.runs] == [
        "Normal text, ",
        "styled sample",
        ", normal text.",
    ]
    plain, styled, tail = (r.style for r in para.runs)
    assert plain is tail  # / share the same base record
    assert plain.italic is False and plain.bold is False
    assert plain.font_family == "Georgia, serif"  # - ``def`` is Normal
    assert styled.italic is True  # - base + resolveCharStyle(draft)
    assert para.style.space_after_px == 12.0  # - ``para`` comes from ``def``


def test_based_on_options_excludes_the_style_itself_and_its_descendants() -> None:
    """Same kind, minus self and ``descendantsOf``."""
    sheet = default_stylesheet()
    ids = [o.id for o in based_on_options("paragraph", "Heading1", sheet)]
    assert "Heading1" not in ids  # ``x.id !== currentId``
    assert "Heading2" not in ids  # ``!excl.has(x.id)`` (basedOn: Heading1)
    assert ids == ["Normal", "Title", "Subtitle", "Quote", "Code"]
    assert [o.name for o in based_on_options("paragraph", None, sheet)][0] == "Normal"
    # The built-in gallery has no character styles, so the picker starts empty.
    assert based_on_options("character", None, sheet) == ()


# --- scaffold ----------------------------------------------------------------


def test_the_shell_carries_the_expected_prefix_title_and_style_id() -> None:
    """The dialog carries the expected prefix, title and style id."""
    handle, _editor = _open()
    shell = handle.shell
    assert shell.dialog.objectName() == "sw-sm-modal"  
    # NATIVE TITLE BAR: the window name rides the native title bar now.
    assert shell.title_el is None
    assert shell.dialog.windowTitle() == "Manage Styles"
    assert has_open_surface()  # registered with the surface manager
    w = handle.widgets
    assert _cls(w.list_host) == ["sw-sm-list"]
    assert _cls(w.editor_host) == ["sw-sm-editor"]
    assert _cls(w.preview_col) == ["sw-sm-preview"]
    assert _cls(w.prev_host) == ["sw-sm-prevhost"]
    assert w.list_host.width() == 230  # reference ``flex:0 0 230px``
    assert w.preview_col.width() == 270  # reference ``flex:0 0 270px``
    handle.close()


def test_the_dialog_wears_the_native_window_frame() -> None:
    """The dialog wears an OS frame, never a frameless one.

    The whole dialog family was rebuilt in one place (``dialog_shell`` lost
    its FramelessWindowHint); this pins Manage Styles itself so a regression
    there cannot hide behind the shared shell's own test.
    """
    handle, _editor = _open()
    dialog = handle.shell.dialog
    assert not (dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert dialog.windowTitle() == "Manage Styles"
    handle.close()


def test_the_footer_holds_the_five_reference_buttons_in_reference_order() -> None:
    """Labels, classes, tooltip and the spacer's place."""
    handle, _editor = _open()
    foot = handle.shell.foot_layout
    texts: list[str] = []
    classes: list[list[str]] = []
    for i in range(foot.count()):
        item = foot.itemAt(i)
        w = item.widget() if item is not None else None
        if isinstance(w, QPushButton):
            texts.append(w.text())
            classes.append(_cls(w))
    assert texts == ["New \u25be", "Delete", "Merge duplicates", "Apply", "Close"]
    # The shell's stretch IS the ``.spacer`` and sits BETWEEN Merge and Apply.
    assert texts.index("Merge duplicates") + 1 == texts.index("Apply")
    assert classes[1] == ["sw-sm-btn", "danger"]  
    assert classes[3] == ["sw-sm-btn", "primary"]  
    merge_btn = cast(QPushButton, foot.itemAt(2).widget())
    assert merge_btn.toolTip() == (
        "Collapse styles that are identical except for their name"
    )  
    handle.close()


# --- opening state -----------------------------------------------------------


def test_opening_selects_the_default_paragraph_style() -> None:
    """No selection ⇒ ``select_style("paragraph", default)``."""""
    handle, _editor = _open()
    ctl = handle.ctl
    assert (ctl.sel_kind, ctl.sel_id) == ("paragraph", "Normal")
    assert [(c.kind, c.id) for c in _selected(ctl)] == [("paragraph", "Normal")]
    assert ctl.held is not None and ctl.held.kind == "text"
    # - the default style is not deletable.
    assert handle.widgets.del_btn.isEnabled() is False
    # - the built-in gallery has no duplicates.
    assert handle.widgets.merge_btn.isEnabled() is False
    assert handle.widgets.merge_btn.text() == "Merge duplicates"
    handle.close()


def test_opening_uses_the_initial_selection_when_it_exists() -> None:
    """``init`` is honoured when the id resolves."""
    handle, _editor = _open(initial=("list", "custom-list-1"))
    ctl = handle.ctl
    assert (ctl.sel_kind, ctl.sel_id) == ("list", "custom-list-1")
    assert ctl.held is not None and ctl.held.kind == "list"
    assert [(c.kind, c.id) for c in _selected(ctl)] == [("list", "custom-list-1")]
    handle.close()


def test_an_unknown_initial_selection_falls_back_to_the_default() -> None:
    """``exists`` false ⇒ the default paragraph style."""
    handle, _editor = _open(initial=("table", "Nope"))
    ctl = handle.ctl
    assert (ctl.sel_kind, ctl.sel_id) == ("paragraph", "Normal")
    assert _selected(ctl)[0].id == "Normal"
    handle.close()


# --- rail --------------------------------------------------------------------


def test_the_rail_groups_every_style_under_the_expected_section_labels() -> None:
    """Four sections, cards in document order."""
    handle, _editor = _open()
    ctl = handle.ctl
    assert [(c.kind, c.id) for c in ctl.rail] == [
        ("paragraph", "Normal"),
        ("paragraph", "Title"),
        ("paragraph", "Subtitle"),
        ("paragraph", "Heading1"),
        ("paragraph", "Heading2"),
        ("paragraph", "Quote"),
        ("paragraph", "Code"),
        ("character", "Emphasis"),
        ("list", "custom-list-1"),
        ("table", "CustomTable1"),
    ]
    headings = [
        lab.text()
        for lab in handle.widgets.list_host.findChildren(QLabel)
        if _cls(lab) == ["h4"]
    ]
    assert headings == [KIND_LABELS[k] for k in KIND_ORDER]  
    # The list card shows the DEFINITION id, the others the display name.
    assert _card(ctl, "custom-list-1").name_label.text() == "custom-list-1"
    assert _card(ctl, "Heading1").name_label.text() == "Heading 1"
    handle.close()


def test_empty_sections_say_none_yet() -> None:
    """An empty group renders ``None yet``."""
    handle, _editor = _open(_doc(with_collections=False))
    empties = [
        lab.text()
        for lab in handle.widgets.list_host.findChildren(QLabel)
        if _cls(lab) == ["sw-sm-empty"]
    ]
    assert empties == ["None yet", "None yet"]  # the list + table sections only
    assert len(handle.ctl.rail) == 8  # 7 paragraph + 1 character
    handle.close()


def test_only_the_default_style_card_carries_the_default_badge() -> None:
    """The ``default`` pill rides on the default card."""
    handle, _editor = _open()
    ctl = handle.ctl
    normal = _card(ctl, "Normal")
    assert normal.badge is not None
    assert normal.badge.text() == "default"
    assert _cls(normal.badge) == ["def"]
    assert _card(ctl, "Title").badge is None
    assert _card(ctl, "custom-list-1").badge is None  # list cards have no pill
    handle.close()


def test_clicking_a_card_selects_that_style_and_marks_it_selected() -> None:
    """Click ⇒ ``select_style`` ⇒ the ``sel`` class moves."""
    handle, _editor = _open()
    ctl = handle.ctl
    _card(ctl, "Heading1").widget.click()
    assert (ctl.sel_kind, ctl.sel_id) == ("paragraph", "Heading1")
    assert [(c.kind, c.id) for c in _selected(ctl)] == [("paragraph", "Heading1")]
    assert _text_pane(ctl).widgets.name_input.text() == "Heading 1"  # seeded

    _card(ctl, "Emphasis").widget.click()  # a CHARACTER style uses the same pane
    assert (ctl.sel_kind, ctl.sel_id) == ("character", "Emphasis")
    assert _text_pane(ctl).widgets.is_para is False
    handle.close()


def test_every_card_renders_its_sample_through_the_child_document() -> None:
    """Every rail card keeps its own persistent swatch label while preview owns child."""
    handle, editor = _open()
    named = [
        "Normal",
        "Title",
        "Subtitle",
        "Heading1",
        "Heading2",
        "Quote",
        "Code",
        "Emphasis",
    ]
    cards = [c for c in handle.ctl.rail if c.kind in ("paragraph", "character")]
    assert [c.id for c in cards] == named
    for card in cards:
        sample = card.swatch.findChild(QLabel, "sw-sm-swatch-label")
        assert sample is not None and sample.text() == "AaBbCcDd"
    for card in handle.ctl.rail:
        if card.kind in ("list", "table"):
            sample = card.swatch.findChild(QLabel, "sw-sm-swatch-label")
            assert sample is not None and sample.text().strip()
    # The shared child preview is reserved strictly for the right preview pane.
    rendered_hosts = {host for host, _c, _o in editor.child.rendered}
    assert rendered_hosts == {handle.widgets.prev_host}
    handle.close()


# --- context menus -----------------------------------------------------------


def test_the_named_card_menu_matches_the_expected_entries() -> None:
    """Modify/Duplicate/sep/Set as default/Delete."""
    handle, _editor = _open()
    ctl = handle.ctl
    sheet = _sheet_of(ctl)
    default_st = style_by_id(sheet, "Normal")
    title = style_by_id(sheet, "Title")
    emphasis = style_by_id(sheet, "Emphasis")
    assert default_st is not None and title is not None and emphasis is not None

    entries = ctl.card_entries("paragraph", default_st, True)
    assert len(entries) == 5
    assert isinstance(entries[2], MenuSeparator)
    assert _labels(entries) == ["Modify", "Duplicate", "Set as default", "Delete"]
    # - the default style can be neither defaulted again nor deleted.
    assert [e.disabled for e in _entries(entries)] == [False, False, True, True]
    assert _entries(entries)[3].danger is True

    fresh = ctl.card_entries("paragraph", title, False)
    assert [e.disabled for e in _entries(fresh)] == [False, False, False, False]

    char = ctl.card_entries("character", emphasis, False)
    assert [e.disabled for e in _entries(char)] == [False, False, True, False]  
    handle.close()


def test_the_list_and_table_card_menus_match_the_expected_entries() -> None:
    """Two entries, neither disabled."""
    handle, _editor = _open()
    ctl = handle.ctl
    list_entries = ctl.list_card_entries(_list_def(ctl))
    table_entries = ctl.table_card_entries(_table_st(ctl))
    assert _labels(list_entries) == ["Modify", "Delete"]
    assert _labels(table_entries) == ["Modify", "Delete"]
    assert [e.disabled for e in _entries(list_entries)] == [False, False]
    assert [e.disabled for e in _entries(table_entries)] == [False, False]
    assert _entries(list_entries)[1].danger is True
    assert _entries(table_entries)[1].danger is True
    handle.close()


def test_the_new_menu_matches_the_expected_entries_and_mounts_each_kind() -> None:
    """Four entries, each mounting its own pane."""
    handle, _editor = _open()
    ctl = handle.ctl
    entries = _entries(ctl.new_menu_entries())
    assert [e.label for e in entries] == [
        "Paragraph style",
        "Character style",
        "List style",
        "Table style",
    ]
    expected_held = {
        "paragraph": "text",
        "character": "text",
        "list": "list",
        "table": "table",
    }
    for entry, kind in zip(
        entries, ("paragraph", "character", "list", "table"), strict=True
    ):
        entry.on_click()
        assert ctl.sel_kind == kind
        assert ctl.sel_id is None  # - an unsaved new style
        assert ctl.held is not None
        assert ctl.held.kind == expected_held[kind]
    handle.close()


def test_new_text_styles_seed_the_expected_names_and_bases() -> None:
    """The seed spec of a brand-new text style."""
    handle, _editor = _open()
    ctl = handle.ctl
    ctl.new_style("paragraph")
    spec = _text_pane(ctl).read()
    assert (spec.name, spec.type, spec.based_on) == (
        "New Paragraph Style",
        "paragraph",
        "Normal",
    )  # - ``basedOn: sheet.defaultStyleId``
    assert spec.char == {} and spec.para == {}

    ctl.new_style("character")
    spec = _text_pane(ctl).read()
    assert (spec.name, spec.type, spec.based_on) == (
        "New Character Style",
        "character",
        None,
    )  # - only a paragraph style inherits the default
    handle.close()


def test_new_list_and_table_styles_take_the_next_free_id() -> None:
    """``custom-list-<n>`` / ``CustomTable<n>`` loops."""
    handle, _editor = _open()
    ctl = handle.ctl
    ctl.new_style("list")
    assert _list_pane(ctl).read().id == "custom-list-2"  # custom-list-1 exists

    # The ``CustomTable<n>`` seed never survives: the table pane re-slugs the
    # NAME for a new style and seeds the name input with it. The list pane
    # instead seeds its input with the id, so ``custom-list-2`` DOES survive.
    ctl.new_style("table")
    style = _table_pane(ctl).read()
    assert style.id == "NewTableStyle"
    assert style.name == "New Table Style"
    handle.close()


def test_duplicate_seeds_a_copy_named_after_the_source() -> None:
    """``${seedFrom.name} Copy`` over the source partials."""
    handle, _editor = _open()
    ctl = handle.ctl
    title = style_by_id(_sheet_of(ctl), "Title")
    assert title is not None
    _entries(ctl.card_entries("paragraph", title, False))[1].on_click()  
    assert ctl.sel_id is None
    spec = _text_pane(ctl).read()
    assert spec.name == "Title Copy"
    assert spec.type == "paragraph"
    assert spec.based_on == "Normal"  # - ``seedFrom.basedOn``
    assert style_by_id(_sheet_of(ctl), "Title") is not None  # nothing was written
    handle.close()


# --- actions -----------------------------------------------------------------


def test_apply_turns_a_new_text_style_into_a_document_style() -> None:
    """``upsertNamedStyle`` then reselect the new id."""
    handle, editor = _open()
    ctl = handle.ctl
    ctl.new_style("paragraph")
    _text_pane(ctl).widgets.name_input.setText("Body Text")
    handle.widgets.apply_btn.click()  

    sheet = _sheet(editor)
    assert [s.id for s in sheet.styles][-1] == "BodyText"  # slug (cf. )
    made = style_by_id(sheet, "BodyText")
    assert made is not None and made.name == "Body Text"
    assert made.type == "paragraph"
    assert (ctl.sel_kind, ctl.sel_id) == ("paragraph", "BodyText")  # reselect
    # ``init.isNew`` flipped false: the pane now EDITS the stored style.
    assert _text_pane(ctl).widgets.name_input.isEnabled() is True  # text pane never locks
    assert handle.widgets.del_btn.isEnabled() is True  # - not the default
    assert [c.id for c in ctl.rail if c.kind == "paragraph"][-1] == "BodyText"
    handle.close()


def test_apply_with_a_blank_name_refocuses_without_dispatching() -> None:
    """An empty name never reaches the editor."""
    handle, editor = _open()
    ctl = handle.ctl
    ctl.new_style("paragraph")
    _text_pane(ctl).widgets.name_input.setText("   ")
    handle.widgets.apply_btn.click()
    assert editor.focus_calls == 1
    assert editor.dispatch_count == 0
    assert ctl.sel_id is None
    assert len([c for c in ctl.rail if c.kind == "paragraph"]) == 7
    handle.close()


def test_apply_dispatches_the_list_definition_and_reselects_it() -> None:
    """``upsert_list_definition`` then ``select_style``."""
    handle, editor = _open()
    ctl = handle.ctl
    ctl.new_style("list")
    handle.widgets.apply_btn.click()
    assert set(editor.doc.lists or {}) == {"custom-list-1", "custom-list-2"}
    assert (ctl.sel_kind, ctl.sel_id) == ("list", "custom-list-2")  
    # The list pane's id field locks once the style exists (styleEditorList ).
    assert _list_pane(ctl).widgets.name_input.isEnabled() is False
    assert _card(ctl, "custom-list-2").kind == "list"
    handle.close()


def test_apply_dispatches_the_table_style_and_reselects_it() -> None:
    """``upsert_table_style`` then ``select_style``."""
    handle, editor = _open()
    ctl = handle.ctl
    ctl.new_style("table")
    handle.widgets.apply_btn.click()
    # ``st = held.ctl.read`` carries the slug-of-the-name id, so the
    # document gains ``NewTableStyle`` - not the discarded ``CustomTable2``
    # seed (see the new-style test above).
    assert set(editor.doc.table_styles or {}) == {"CustomTable1", "NewTableStyle"}
    assert (ctl.sel_kind, ctl.sel_id) == ("table", "NewTableStyle")  
    assert _card(ctl, "NewTableStyle").name_label.text() == "New Table Style"
    handle.close()


def test_delete_dispatches_the_kind_specific_command() -> None:
    """Named/list/table each dispatch their own delete."""
    handle, editor = _open()
    ctl = handle.ctl
    ctl.delete_style("paragraph", "Title")  # the selection is on Normal ⇒ rebuild
    assert style_by_id(_sheet(editor), "Title") is None
    assert ctl.sel_id == "Normal"
    assert "Title" not in [c.id for c in ctl.rail]

    ctl.delete_style("list", "custom-list-1")
    assert set(editor.doc.lists or {}) == set()
    ctl.delete_style("table", "CustomTable1")
    assert set(editor.doc.table_styles or {}) == set()
    assert editor.dispatch_count == 3
    handle.close()


def test_deleting_the_selected_style_falls_back_to_the_default() -> None:
    """Deleting the selection reselects the default style."""
    handle, editor = _open()
    ctl = handle.ctl
    ctl.select_style("paragraph", "Title")
    ctl.delete_style("paragraph", "Title")
    assert style_by_id(_sheet(editor), "Title") is None
    assert (ctl.sel_kind, ctl.sel_id) == ("paragraph", "Normal")  
    assert [c.id for c in _selected(ctl)] == ["Normal"]
    assert ctl.held is not None and ctl.held.kind == "text"
    handle.close()


def test_set_as_default_dispatches_and_rebuilds_the_rail() -> None:
    """``setDefaultStyle`` + ``rebuildList`` (no footer sync)."""
    handle, editor = _open()
    ctl = handle.ctl
    title = style_by_id(_sheet_of(ctl), "Title")
    normal = style_by_id(_sheet_of(ctl), "Normal")
    assert title is not None and normal is not None
    _entries(ctl.card_entries("paragraph", title, False))[2].on_click()
    assert _sheet(editor).default_style_id == "Title"
    # rebuilds the rail only: the badge moved …
    assert _card(ctl, "Title").badge is not None
    assert _card(ctl, "Normal").badge is None

    assert handle.widgets.del_btn.isEnabled() is False
    # The rebuilt rail computes ``isDefault`` from the NEW default.
    normal_entries = ctl.card_entries(
        "paragraph", normal, _sheet(editor).default_style_id == normal.id
    )
    assert _entries(normal_entries)[3].disabled is False  # - deletable now
    handle.close()


def test_the_merge_button_counts_disables_and_collapses_duplicates() -> None:
    """The count, the label and the collapse."""
    handle, editor = _open(_doc(dupes=True))
    btn = handle.widgets.merge_btn
    assert btn.isEnabled() is True
    assert btn.text() == "Merge duplicates (1)"  
    ids = [s.id for s in _sheet(editor).styles]
    assert "DupA" in ids and "DupB" in ids

    btn.click()  
    ids = [s.id for s in _sheet(editor).styles]
    assert "DupA" in ids and "DupB" not in ids
    assert btn.text() == "Merge duplicates"
    assert btn.isEnabled() is False
    assert handle.ctl.sel_id == "Normal"  # still exists ⇒ the else branch
    handle.close()


def test_the_delete_button_is_disabled_for_the_default_and_for_a_new_style() -> None:
    """The delete button is disabled for the default and for a new style."""
    handle, editor = _open()
    btn = handle.widgets.del_btn
    assert btn.isEnabled() is False  # the default style
    handle.ctl.select_style("paragraph", "Quote")
    assert btn.isEnabled() is True
    handle.ctl.new_style("paragraph")  # no style id is selected
    assert btn.isEnabled() is False
    btn.click()  # - a missing selection never reaches ``deleteStyle``
    assert editor.dispatch_count == 0
    assert handle.ctl.sel_id is None
    handle.close()


def test_refresh_re_reads_the_document_and_rebuilds_the_rail() -> None:
    """``refresh: rebuildList; syncFooter``."""
    handle, editor = _open()
    assert "FooterNote" not in [c.id for c in handle.ctl.rail]
    sheet = _sheet(editor)
    added = NamedStyle(id="FooterNote", name="Footer Note", char={}, para={})
    editor.doc = replace(
        editor.doc, stylesheet=replace(sheet, styles=(*sheet.styles, added))
    )
    handle.refresh()
    assert "FooterNote" in [c.id for c in handle.ctl.rail]
    assert handle.widgets.merge_btn.text() == "Merge duplicates"
    handle.close()


# --- preview + lifecycle -----------------------------------------------------


def test_the_preview_follows_the_held_pane() -> None:
    """Blocks / listSample / tableSample per held pane."""
    handle, editor = _open()
    ctl = handle.ctl
    preview = _previews(editor, handle)
    assert preview[-1][0].kind == "blocks"  # the opened text pane
    assert preview[-1][1] == ChildRenderOptions(padding=8)  
    assert preview[-1][0].blocks[0].id == "sw-sm-prev"

    ctl.select_style("list", "custom-list-1")
    content = _previews(editor, handle)[-1][0]
    assert content.kind == "listSample"
    assert content.list_def is not None and content.list_def.id == "custom-list-1"

    ctl.select_style("table", "CustomTable1")
    content = _previews(editor, handle)[-1][0]
    assert content.kind == "tableSample"
    assert content.table_style is not None and content.table_style.id == "CustomTable1"

    # An edit inside the held pane re-renders ( ``onChange(refreshPreview)``).
    before = len(_previews(editor, handle))
    ctl.new_style("paragraph")
    assert len(_previews(editor, handle)) == before + 1
    assert _previews(editor, handle)[-1][0].kind == "blocks"
    handle.close()


def test_the_preview_is_cleared_and_not_rendered_once_closed() -> None:
    """With no ``held`` the preview host is emptied."""
    handle, editor = _open()
    ctl = handle.ctl
    handle.close()
    assert ctl.held is None  # the held control is disposed
    before = len(editor.child.rendered)
    ctl.refresh_preview()
    assert len(editor.child.rendered) == before  # ``replaceChildren``
    assert editor.child.destroyed == 1  


def test_the_preview_is_best_effort_when_render_throws() -> None:
    """``catch { }`` keeps the dialog usable."""
    handle, editor = _open(boom=True)
    assert _previews(editor, handle) == []  # every preview render was swallowed
    ctl = handle.ctl
    assert ctl.sel_id == "Normal"  # the dialog opened normally
    ctl.select_style("paragraph", "Title")
    assert ctl.sel_id == "Title"
    assert _previews(editor, handle) == []
    handle.close()
    assert editor.child.destroyed == 1  # teardown still runs


def test_close_disposes_the_pane_destroys_the_child_and_runs_on_close_once() -> None:
    """Dispose, ``child.destroy``, ``onClose``, once."""
    closed: list[int] = []
    handle, editor = _open(on_close=lambda: closed.append(1))
    ctl = handle.ctl
    lay = handle.widgets.editor_host.layout()
    assert lay is not None and lay.count() == 1  # exactly one pane is mounted

    handle.close()
    assert closed == [1]
    assert editor.child.destroyed == 1
    assert has_open_surface() is False
    assert ctl.held is None
    assert lay is not None and lay.count() == 0  # the pane root was removed

    handle.close()  # idempotent
    assert closed == [1]
    assert editor.child.destroyed == 1


# --- helpers used above ------------------------------------------------------


def _list_def(ctl: StyleManagerController) -> Any:
    card = next(c for c in ctl.rail if c.kind == "list")
    return ctl.lists()[card.id]


def _table_st(ctl: StyleManagerController) -> Any:
    card = next(c for c in ctl.rail if c.kind == "table")
    return ctl.table_styles()[card.id]
