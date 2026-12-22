# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the page layout dialog."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import replace

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from solidwriting.editor.state import Command, EditorState
from solidwriting.model.document import (
    CharStyle,
    ColumnEntry,
    ColumnsSpec,
    Document,
    LineNumbering,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import apply_op
from solidwriting.ui import page_layout as pl_mod
from solidwriting.ui.page_layout import (
    BORDER_STYLES,
    MARGINS,
    SIZES,
    PageLayoutEditor,
    PageLayoutHandle,
    PageLayoutOptions,
    show_page_layout,
)
from solidwriting.ui.paragraph_dialog import _BorderFrame
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface

#: Every literal ``show_page_layout`` renders; see the citation labels below.
_TEXTS: tuple[str, ...] = (
    "Page layout",  
    "Units",  
    "Page",  
    "Margins",  
    "Columns",  
    "Layout",  
    "Background",  
    "Paper size",  
    "Orientation",  
    "Width",  
    "Height",  
    "Top",  
    "Bottom",  
    "Left",  
    "Right",  
    "Number of columns",  
    "Equal column width",  
    "Line between columns",  
    "Spacing between columns",  
    "Header from top",  
    "Footer from bottom",  
    "Start page number at",  
    "Section start",  
    "Different first page",  
    "Different odd & even pages",  
    "Line numbering",  
    "Count by",  
    "Start at",  
    "Restart",  
    "Distance from text",  
    "Page color",  
    "Page border",  
    "Color",  # /
    "Style",  
    "Measure",  
    "Preview",  
    "Cancel",  
    "Apply to this section",  
    "inches",  
    "cm",  
    "New page",  
    "Even page",  
    "Odd page",  
    "Each page",  
    "Each section",  
    "Continuous",  
    "From page edge",  
    "From text",  
    "Custom",  
    "Portrait",  
    "Landscape",  
    "continue",  
)


# --- surface-drain fixture ---------------------------------------------------


def _drain() -> None:
    while has_open_surface():
        close_top_surface()


@pytest.fixture(autouse=True)
def _clean_state() -> Iterator[None]:
    _drain()
    yield
    _drain()


# --- document builders -------------------------------------------------------

MARGIN = PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0)
COLUMNS = ColumnsSpec(count=2, gap_px=24.0, sep=True, cols=None)
SECTION = SectionProps(
    page_width_px=816.0, page_height_px=1056.0, margin_px=MARGIN, columns=COLUMNS
)
RUN_STYLE = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
BASE_PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str) -> Paragraph:
    """One plain body paragraph (the dialog only reads ``doc.section``)."""
    return Paragraph(
        id=block_id, revision=0, runs=(Run(text=block_id, style=RUN_STYLE),), style=BASE_PARA
    )


def default_doc() -> Document:
    """A Letter document whose section carries the two-column seed."""
    return Document(section=SECTION, blocks=(para("p1"),))


# --- fakes -------------------------------------------------------------------


class _FakeEditor:
    """A ``PageLayoutEditor`` stand-in whose ``dispatch`` replays real ops."""

    def __init__(self, doc: Document) -> None:
        self.doc = doc
        self.dispatched: list[Command] = []
        self.focus_count = 0

    def get_document(self) -> Document:
        return self.doc

    def get_selection(self) -> None:
        return None

    def dispatch(self, cmd: Command) -> None:
        self.dispatched.append(cmd)
        txn = cmd(EditorState(doc=self.doc, selection=None))
        if txn is None:
            return
        doc = self.doc
        for op in txn.ops:
            doc = apply_op(doc, op).doc
        self.doc = doc

    def focus(self) -> None:
        self.focus_count += 1


def _open(
    doc: Document | None = None, *, on_close: Callable[[], None] | None = None
) -> tuple[PageLayoutHandle, _FakeEditor]:
    """Open the dialog with ``show_page_layout``."""
    ed = _FakeEditor(default_doc() if doc is None else doc)
    handle = show_page_layout(PageLayoutOptions(editor=ed, on_close=on_close))
    return handle, ed


def _input_of(field: QWidget) -> QLineEdit:
    """The control of a ``.sw-pl-field`` ( - ``<label>`` then control)."""
    lay = field.layout()
    assert lay is not None
    item = lay.itemAt(1)
    assert item is not None
    control = item.widget()
    assert isinstance(control, QLineEdit)
    return control


def _hex(widget: QWidget, role: QPalette.ColorRole) -> str:
    """One role's hex of ``widget``'s live palette (Active group)."""
    return widget.palette().color(QPalette.ColorGroup.Active, role).name()


# ---------------------------------------------------------------------------


def test_the_constants_match_the_expected_literals() -> None:
    assert SIZES == {"Letter": (816, 1056), "A4": (794, 1123), "Legal": (816, 1344)}
    assert [(m.top, m.right, m.bottom, m.left) for m in MARGINS.values()] == [
        (96, 96, 96, 96), (48, 48, 48, 48), (96, 144, 96, 144)
    ]
    assert BORDER_STYLES == ("single", "double", "dashed", "dotted", "thick")
    assert list(SIZES) == ["Letter", "A4", "Legal"]  # declaration order
    assert list(MARGINS) == ["Normal", "Narrow", "Wide"]  # declaration order


def test_the_page_layout_dialog_wears_no_stylesheet_and_paints_from_the_palette() -> None:
    """No sheet at all; the inactive panel hexes ride palette roles.

    Both themes are probed on the roles the inactive sheet spelled out: the
    panel ground + body ink, the head ground + title ink, the close ink, a
    number field and the unit select (ground/ink/border), the active and rest
    tab inks, the check ink, the preview column ground, the preview frame's
    edge and both footer buttons. The inactive viewport arithmetic rides along:
    the ``min(640px, 95vw)`` width and the ``90vh`` height are evaluated into
    pixels, so the dialog must measure them.

    The one exemption is the ``ColorButton`` swatch (page colour, border
    colour): ``dialog_shell`` repaints its ground through ``set_value``."""
    for theme, ground, ink in (
        ("light", "#f7f7f5", "#18181b"),
        ("dark", "#1e1f22", "#dfe1e5"),
    ):
        handle = show_page_layout(PageLayoutOptions(editor=_FakeEditor(default_doc())), theme=theme)
        w = handle.widgets
        dlg = handle.shell.dialog
        assert dlg.styleSheet() == "", f"{theme}: the dialog wears a sheet"
        body_row_lay = handle.shell.body_layout.itemAt(0).layout()  # main col + preview col
        assert body_row_lay is not None
        right_item = body_row_lay.itemAt(1)
        assert right_item is not None
        right = right_item.widget()
        assert right is not None
        for widget in (
            handle.shell.head,
            handle.shell.body,
            handle.shell.foot,
            right,
            w.prev_host,
            w.cancel,
            w.apply,
        ):
            assert widget.styleSheet() == "", f"{theme}: {widget} wears a sheet"
        screen = QApplication.primaryScreen()
        assert screen is not None
        viewport = screen.availableGeometry()
        assert dlg.width() == min(640, int(viewport.width() * 0.95))  # min(640px, 95vw)
        assert dlg.maximumHeight() == int(viewport.height() * 0.90)  # max-height:90vh
        assert dlg.font().pixelSize() == 13  # the inactive panel font
        assert _hex(dlg, QPalette.ColorRole.Window) == ground
        assert _hex(dlg, QPalette.ColorRole.WindowText) == ink
        assert _hex(handle.shell.head, QPalette.ColorRole.Window) == (
            "#f1f1ee" if theme == "light" else "#18191c"
        )
        # NATIVE TITLE BAR: the 15px DemiBold title label and the in-dialog ×
        # are inactive (frameless-era chrome) - the window name and the close
        # control ride the OS title bar; the extras head keeps its ground.
        assert handle.shell.title_el is None, f"{theme}: retired title is back"
        assert handle.shell.close_btn is None, f"{theme}: retired in-dialog × is back"
        assert dlg.windowTitle() == "Page layout"
        field_fill, field_text, field_edge = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#1e1f22", "#dfe1e5", "#8a93a2")
        )
        for widget in (w.width_num.input, w.unit_sel, w.size_sel):
            assert _hex(widget, QPalette.ColorRole.Base) == field_fill
            assert _hex(widget, QPalette.ColorRole.Text) == field_text
            assert _hex(widget, QPalette.ColorRole.Light) == field_edge
        active_ink, rest_ink = (
            ("#1e3a8a", "#52525b") if theme == "light" else ("#a9c7ff", "#c4c9d2")
        )
        assert _hex(w.tabs["page"], QPalette.ColorRole.ButtonText) == active_ink
        assert _hex(w.tabs["margins"], QPalette.ColorRole.ButtonText) == rest_ink
        check_ink = "#1e3a8a" if theme == "light" else "#a9c7ff"
        assert _hex(w.equal_check, QPalette.ColorRole.WindowText) == check_ink
        assert _hex(right, QPalette.ColorRole.Window) == (
            "#f1f1ee" if theme == "light" else "#18191c"
        )
        assert w.prev_host.border_spec == (
            "1px solid #d4d4d8" if theme == "light" else "1px solid #3c4049"
        )
        assert isinstance(w.prev_host, _BorderFrame)
        btn_fill, btn_text, btn_edge = (
            ("#ffffff", "#18181b", "#6e6e78")
            if theme == "light"
            else ("#30333b", "#dfe1e5", "#8a93a2")
        )
        assert _hex(w.cancel, QPalette.ColorRole.Button) == btn_fill
        assert _hex(w.cancel, QPalette.ColorRole.ButtonText) == btn_text
        assert _hex(w.cancel, QPalette.ColorRole.Light) == btn_edge
        assert _hex(w.apply, QPalette.ColorRole.Button) == (
            "#1d4ed8" if theme == "light" else "#548af7"
        )
        assert _hex(w.apply, QPalette.ColorRole.ButtonText) == (
            "#ffffff" if theme == "light" else "#0b1220"
        )
        handle.close()


# ---------------------------------------------------------------------------


def test_the_dialog_builds_the_scaffold_and_tabs() -> None:
    handle, _ = _open()
    w = handle.widgets
    dlg = handle.shell.dialog
    root = dlg.layout()
    assert root is not None
    assert root.count() == 3  # head, body, foot
    head_item, body_item, foot_item = root.itemAt(0), root.itemAt(1), root.itemAt(2)
    assert head_item is not None and body_item is not None and foot_item is not None
    assert handle.shell.head is head_item.widget()
    assert handle.shell.body is body_item.widget()
    assert handle.shell.foot is foot_item.widget()
    # NATIVE TITLE BAR - the window name moved to the native title bar with
    # the inactive in-dialog title label.
    assert dlg.windowTitle() == "Page layout"  
    assert handle.shell.title_el is None
    assert handle.shell.close_btn is None
    assert dlg.objectName() == "sw-pl-modal"
    assert handle.shell.body.objectName() == "sw-pl-body"

    # / - the unit dropdown rides alone in the extras head now (the
    # title label and the × that would flank it are inactive).
    head_lay = handle.shell.head_layout
    assert head_lay is not None
    assert head_lay.count() == 1
    head_extra = head_lay.itemAt(0)
    assert head_extra is not None
    unit_wrap = head_extra.widget()
    assert unit_wrap is not None
    assert unit_wrap.objectName() == "sw-pl-unit"  
    unit_lay = unit_wrap.layout()
    assert unit_lay is not None
    assert unit_lay.itemAt(1).widget() is w.unit_sel  # the layout appends the unit selector

    # - mainCol + the fixed 200px preview column
    body_lay = handle.shell.body_layout
    assert body_lay.count() == 1
    body_row_item = body_lay.itemAt(0)
    assert body_row_item is not None
    body_row = body_row_item.layout()
    assert body_row is not None
    assert body_row.count() == 2  # the layout appends the main column and the right column
    main_item, right_item = body_row.itemAt(0), body_row.itemAt(1)
    assert main_item is not None and right_item is not None
    main_col, right = main_item.widget(), right_item.widget()
    assert main_col is not None and right is not None
    assert main_col.objectName() == "sw-pl-main"  
    assert right.objectName() == "sw-pl-right"  
    assert right.minimumWidth() == right.maximumWidth() == 200  # styling

    # / + - the tab bar first, then one pane per tab
    main_lay = main_col.layout()
    assert main_lay is not None
    assert main_lay.count() == 6
    tabs_item = main_lay.itemAt(0)
    assert tabs_item is not None and tabs_item.widget() is not None
    assert tabs_item.widget().objectName() == "sw-pl-tabs"  
    ids = ("page", "margins", "columns", "layout", "background")
    for i, tab_id in enumerate(ids, start=1):
        item = main_lay.itemAt(i)
        assert item is not None
        assert item.widget() is w.panes[tab_id]
        assert w.panes[tab_id].objectName() == "sw-pl-pane"  
    assert list(w.tabs) == list(ids)  # /260/284/339/424 creation order
    assert [t.text() for t in w.tabs.values()] == [
        "Page",
        "Margins",
        "Columns",
        "Layout",
        "Background",
    ]

    # + - exactly one active pane and one active tab
    assert [k for k, pane in w.panes.items() if not pane.isHidden()] == ["page"]
    assert w.tabs["page"].property("active") is True
    assert w.tabs["layout"].property("active") is not True


    foot_lay = handle.shell.foot_layout
    assert foot_lay.count() == 3
    cancel_item, apply_item = foot_lay.itemAt(1), foot_lay.itemAt(2)
    assert cancel_item is not None and apply_item is not None
    assert cancel_item.widget() is w.cancel
    assert apply_item.widget() is w.apply


def test_the_static_text_matches_the_the_reference() -> None:
    w = _open()[0].widgets
    assert w.prev_ttl.text() == "Preview"  
    assert w.cancel.text() == "Cancel"  
    assert w.apply.text() == "Apply to this section"  
    assert w.apply.property("primary") is True  # ``sw-pl-btn primary``
    assert [t.text() for t in w.tabs.values()] == [
        "Page",
        "Margins",
        "Columns",
        "Layout",
        "Background",
    ]
    assert w.width_num.label.text() == "Width"  
    assert w.height_num.label.text() == "Height"  
    assert w.margin_nums["top"].label.text() == "Top"  
    assert w.margin_nums["right"].label.text() == "Right"  
    assert w.header_num.label.text() == "Header from top"  
    assert w.equal_check.text() == "Equal column width"  
    assert w.sep_check.text() == "Line between columns"  
    assert w.first_check.text() == "Different first page"  
    assert w.even_check.text() == "Different odd & even pages"  
    assert w.line_num_check.text() == "Line numbering"  
    assert w.color_check.text() == "Page color"  
    assert w.border_check.text() == "Page border"  
    assert w.start_in.placeholderText() == "continue"  
    assert [w.size_sel.itemText(i) for i in range(w.size_sel.count())] == [
        "Letter",
        "A4",
        "Legal",
        "Custom",  # +
    ]
    assert [w.orient_sel.itemText(i) for i in range(2)] == ["Portrait", "Landscape"]  
    assert [w.unit_sel.itemText(i) for i in range(2)] == ["inches", "cm"]  
    assert [w.section_start_sel.itemText(i) for i in range(3)] == [
        "New page",
        "Even page",
        "Odd page",
    ]  
    assert [w.ln_restart_sel.itemText(i) for i in range(3)] == [
        "Each page",
        "Each section",
        "Continuous",
    ]  
    assert [w.offset_sel.itemText(i) for i in range(2)] == [
        "From page edge",
        "From text",
    ]  
    assert [w.border_style_sel.itemText(i) for i in range(w.border_style_sel.count())] == [
        "Single",
        "Double",
        "Dashed",
        "Dotted",
        "Thick",
    ]  # title-cased style names
    assert list(w.margin_chips) == list(MARGINS)  # the same margin keys


def test_the_field_and_row_helpers_carry_the_expected_classes() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert w.width_num.field.objectName() == "sw-pl-field"  
    row = w.width_num.field.parentWidget()
    assert row is not None
    assert row.objectName() == "sw-pl-row"  
    assert w.margin_chips["Normal"].objectName() == "sw-pl-chip"  
    assert w.margin_chips["Normal"].parentWidget().objectName() == "sw-pl-presets"
    assert w.equal_check.objectName() == "sw-pl-check"  
    assert w.cols_host.objectName() == "sw-pl-cols"  
    assert w.ln_detail.objectName() == "sw-pl-cols"  
    assert w.prev_host.objectName() == "sw-pl-prev"  
    assert w.prev_ttl.objectName() == "sw-pl-prev-ttl"  
    assert w.prev_host.height() == 240  # reference ``height:240px``


# ---------------------------------------------------------------------------


def test_the_page_tab_seeds_preset_orientation_and_size() -> None:
    handle, _ = _open()
    w = handle.widgets
    geo = handle.build_geometry()
    assert (geo.page_width_px, geo.page_height_px) == (816.0, 1056.0)
    assert w.orient_sel.currentData() == "portrait"  # ``syncOrient``
    assert w.size_sel.currentData() == "Letter"  # a seeded page size
    assert w.width_num.input.text() == "8.5"  # 816px @96dpi
    assert w.height_num.input.text() == "11"
    assert w.width_num.px == 816.0  # ``get_px``
    assert list(SIZES) == ["Letter", "A4", "Legal"]  


def test_a_named_preset_resizes_to_the_orientation() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.size_sel.setCurrentIndex(w.size_sel.findData("A4"))  # ``change``
    geo = handle.build_geometry()
    assert (geo.page_width_px, geo.page_height_px) == (794.0, 1123.0)  
    assert w.width_num.input.text() == "8.27"  # ``setPx``
    assert w.height_num.input.text() == "11.7"  
    assert w.size_sel.currentData() == "A4"
    w.orient_sel.setCurrentIndex(w.orient_sel.findData("landscape"))  
    geo = handle.build_geometry()
    assert (geo.page_width_px, geo.page_height_px) == (1123.0, 794.0)  # swapped
    assert w.size_sel.currentData() == "A4"  # an orientation flip never marks Custom


def test_the_orientation_select_swaps_the_dimensions() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.orient_sel.setCurrentIndex(w.orient_sel.findData("landscape"))
    geo = handle.build_geometry()
    assert (geo.page_width_px, geo.page_height_px) == (1056.0, 816.0)  
    assert w.width_num.input.text() == "11"  # ``setPx``
    assert w.height_num.input.text() == "8.5"  
    w.orient_sel.setCurrentIndex(w.orient_sel.findData("portrait"))  # flips back
    geo = handle.build_geometry()
    assert (geo.page_width_px, geo.page_height_px) == (816.0, 1056.0)
    # a re-select of the already-current index fires no ``change`` in Qt, and

    # makes a repeated write a no-op too - the dimensions stay put
    w.orient_sel.setCurrentIndex(w.orient_sel.findData("portrait"))
    geo = handle.build_geometry()
    assert (geo.page_width_px, geo.page_height_px) == (816.0, 1056.0)


def test_typing_a_width_marks_the_preset_custom() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.width_num.input.setText("12")  # 12in = 1152px
    geo = handle.build_geometry()
    assert geo.page_width_px == 1152.0
    assert geo.page_height_px == 1056.0  # untouched
    assert w.size_sel.currentData() == "Custom"  # ``sizeSel.value = "Custom"``
    assert w.orient_sel.currentData() == "landscape"  # (1152 > 1056)
    w.height_num.input.setText("5")  # 5in = 480px
    geo = handle.build_geometry()
    assert geo.page_height_px == 480.0
    assert w.size_sel.currentData() == "Custom"
    assert w.orient_sel.currentData() == "landscape"  # 1152 > 480


def test_a_non_finite_typed_width_keeps_the_previous_px() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.width_num.input.setText("10")
    assert w.width_num.px == 960.0
    w.width_num.input.setText("abc")  # non-numeric text is not a number → the ``px`` arm
    assert w.width_num.px == 960.0
    assert handle.build_geometry().page_width_px == 960.0
    w.width_num.input.setText("Infinity")  # the finite-number guard
    assert w.width_num.px == 960.0


def test_a_zero_page_size_renders_a_blank_preview() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert w.preview.image is not None
    w.width_num.input.setText("-5")  # the lower clamp sends this to 0
    assert w.width_num.px == 0.0  
    assert handle.build_geometry().page_width_px == 0.0
    assert w.preview.image is None  # the Qt-side guard
    assert w.preview.surface_size == (1.0, 1.0)


def test_number_and_round_half_up() -> None:
    number = pl_mod._parse_number
    assert number("") == 0.0  # empty text is 0
    assert number("  12 ") == 12.0  # surrounding whitespace is trimmed
    assert number("0x10") == 16.0  # hexadecimal text is parsed
    assert number("1e3") == 1000.0
    assert number("-.5") == -0.5
    assert math.isnan(number("abc"))
    assert math.isnan(number("1_0"))  # not a number here (Python reads 10)
    assert math.isnan(number("inf"))  # "inf" is not a number in the reader
    assert math.isinf(number("Infinity"))
    assert number("-Infinity") == -math.inf
    round_ = pl_mod._round_half_up
    assert round_(2.5) == 3  # The design rounds halves UP
    assert round_(-2.5) == -2  # floor(v + .5)
    assert round_(0.4) == 0


# ---------------------------------------------------------------------------


def test_the_unit_select_reformats_every_bound_field() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert w.unit_sel.currentData() == "in"  # ``option("in", "inches")``
    assert w.margin_nums["top"].input.text() == "1"  # 96px = 1in
    w.unit_sel.setCurrentIndex(w.unit_sel.findData("cm"))  # ``change``
    assert w.unit_sel.currentData() == "cm"
    assert w.margin_nums["top"].input.text() == "2.54"
    assert w.width_num.input.text() == "21.59"  # 8.5in → cm
    assert w.width_num.px == 816.0  # the model stays px ( refreshes text only)
    w.unit_sel.setCurrentIndex(w.unit_sel.findData("in"))  # round-trip
    assert w.width_num.input.text() == "8.5"
    assert w.margin_nums["top"].input.text() == "1"
    # a conversion is applied to whatever the field holds *now*
    w.margin_nums["left"].input.setText("2")  # 2in = 192px
    w.unit_sel.setCurrentIndex(w.unit_sel.findData("cm"))
    assert w.margin_nums["left"].input.text() == "5.08"  # 192px → 2in → cm


# ---------------------------------------------------------------------------


def test_the_margin_preset_chips_copy_the_expected_preset() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.margin_chips["Wide"].click()  # ``click``
    assert handle.build_geometry().margin_px == MARGINS["Wide"]  # spread
    assert w.margin_nums["right"].input.text() == "1.5"  # ``setPx``
    assert w.margin_nums["top"].input.text() == "1"
    w.margin_chips["Narrow"].click()
    assert handle.build_geometry().margin_px == MARGINS["Narrow"]
    assert w.margin_nums["left"].input.text() == "0.5"  # 48px
    w.margin_chips["Normal"].click()
    assert handle.build_geometry().margin_px == MARGINS["Normal"]


def test_typing_a_margin_updates_the_draft() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.margin_nums["left"].input.setText("2")  # 2in = 192px
    assert handle.build_geometry().margin_px.left == 192.0
    assert w.margin_nums["left"].px == 192.0  # ``get_px``
    w.margin_nums["top"].input.setText("0.5")  # 48px
    assert handle.build_geometry().margin_px.top == 48.0
    # The frozen preset object is never mutated in place.
    assert MARGINS["Normal"].left == 96.0
    assert handle.build_geometry().margin_px is not MARGINS["Normal"]


# ---------------------------------------------------------------------------


def test_the_column_fields_follow_count_equal_and_sep() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert w.count_in.text() == "2"  # columns count seeded from the draft
    assert w.equal_check.isChecked()  # (cols absent ⇒ equal)
    assert w.sep_check.isChecked()  
    gap_lay, cols_lay = w.gap_host.layout(), w.cols_host.layout()
    assert gap_lay is not None and gap_lay.count() == 1  
    assert cols_lay is not None and cols_lay.count() == 0  # (equal ⇒ no widths)
    assert handle.build_geometry().columns == ColumnsSpec(
        count=2, gap_px=24.0, sep=True, cols=None
    )

    w.count_in.setText("3")  # → rebuildColumns
    geo = handle.build_geometry()
    assert geo.columns is not None
    assert geo.columns.count == 3  # clamp 1..6
    w.equal_check.setChecked(False)  # → the per-column widths appear
    assert cols_lay is not None and cols_lay.count() == 3  #: 2 rows + 1 lone field
    first_item = cols_lay.itemAt(0)
    assert first_item is not None
    row = first_item.widget()
    assert row is not None
    assert row.objectName() == "sw-pl-row"  # ``rowOf``
    row_lay = row.layout()
    assert row_lay is not None and row_lay.count() == 2
    row_first, row_second = row_lay.itemAt(0), row_lay.itemAt(1)
    assert row_first is not None and row_second is not None
    assert row_first.widget() is not None and row_second.widget() is not None
    width_in = _input_of(row_first.widget())
    space_in = _input_of(row_second.widget())
    assert width_in.text() == "2"  # ``round((624 - 2·24) / 3)`` = 192px = 2in
    assert space_in.text() == "0.25"  # ``24``px

    width_in.setText("3")  # ``c.widthPx = px`` → 288px
    space_in.setText("0.5")  # ``c.spaceAfterPx = px`` → 48px
    geo = handle.build_geometry()
    assert geo.columns is not None and geo.columns.cols is not None
    assert geo.columns.cols[0].width_px == 288.0
    assert geo.columns.cols[0].space_after_px == 48.0
    assert geo.columns.cols[1].width_px == 192.0  # untouched

    w.sep_check.setChecked(False)  # - only the flag flips, no rebuild
    geo = handle.build_geometry()
    assert geo.columns is not None and geo.columns.cols is not None
    assert geo.columns.sep is False  # ``sep: sepCheck.checked``
    assert geo.columns.cols[0].width_px == 288.0  # the fields are kept
    assert cols_lay.count() == 3

    w.count_in.setText("1")  # → single column
    assert handle.build_geometry().columns is None
    assert cols_lay.count() == 0
    assert gap_lay.count() == 0


# ---------------------------------------------------------------------------


def test_the_layout_tab_seeds_the_band_and_page_number_controls() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert w.header_num.input.text() == "0.5"  # 48px = 0.5in when absent
    assert w.footer_num.input.text() == "0.5"  
    assert handle.build_geometry().header_distance_px is None  # the seed is display-only
    assert w.start_in.text() == ""  # None becomes empty text
    assert w.start_in.placeholderText() == "continue"  
    assert not w.first_check.isChecked()  # (no first-page band in this doc)
    assert not w.even_check.isChecked()  
    assert w.section_start_sel.currentData() == "nextPage"  # default is nextPage
    assert handle.build_geometry().break_type is None  # "New page" ⇒ None
    assert not w.line_num_check.isChecked()  # line numbering off
    assert w.ln_count_by.text() == "1"  # default count is 1
    assert w.ln_start.text() == "1"  
    assert w.ln_restart_sel.currentData() == "newPage"  # default restart is newPage
    assert w.ln_distance.input.text() == "0"  # default distance is 0
    assert w.ln_detail.isHidden()  # hidden until line numbering is enabled
    assert handle.build_geometry().line_numbering is None


def test_line_numbering_toggles_the_detail_block() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.tabs["layout"].click()  # - the pane must be active to be measured
    w.line_num_check.setChecked(True)  # ``change`` → syncLineNumbering
    assert not w.ln_detail.isHidden()  # ``display = ""``
    assert handle.build_geometry().line_numbering == LineNumbering()  # all defaults
    w.ln_count_by.setText("5")  
    w.ln_start.setText("7")  
    w.ln_restart_sel.setCurrentIndex(w.ln_restart_sel.findData("continuous"))  
    w.ln_distance.input.setText("0.5")  # → 48px
    assert handle.build_geometry().line_numbering == LineNumbering(
        count_by=5, start=7, restart="continuous", distance_px=48.0
    )
    w.line_num_check.setChecked(False)  
    assert handle.build_geometry().line_numbering is None
    assert w.ln_detail.isHidden()  # hidden until line numbering is enabled


def test_the_layout_tab_seeds_the_page_vertical_alignment() -> None:
    """The dialog seeds w:vAlign from the caret's section; "top" is stored as nothing."""
    handle, _ = _open()
    w = handle.widgets
    w.tabs["layout"].click()
    assert w.valign_sel.currentData() == "top"
    assert handle.build_geometry().valign is None  # "top" ⇒ None


def test_the_page_vertical_alignment_select_reaches_apply() -> None:
    """Choosing an alignment seeds build_geometry and is dispatched on Apply."""
    handle, ed = _open()
    w = handle.widgets
    w.tabs["layout"].click()
    w.valign_sel.setCurrentIndex(w.valign_sel.findData("center"))
    assert handle.build_geometry().valign == "center"
    w.apply.click()
    assert len(ed.dispatched) == 1


def test_the_page_number_start_parses_numbers() -> None:
    handle, _ = _open()
    w = handle.widgets
    w.start_in.setText("3")
    assert handle.build_geometry().page_number_start == 3
    w.start_in.setText(" 4 ")  # surrounding whitespace is trimmed
    assert handle.build_geometry().page_number_start == 4
    w.start_in.setText("-4")
    assert handle.build_geometry().page_number_start == 0  # a max(0, …) clamp
    w.start_in.setText("1.9")
    assert handle.build_geometry().page_number_start == 1  # (model is int)
    w.start_in.setText("abc")
    assert handle.build_geometry().page_number_start == 0  # non-numeric text falls back to 0
    w.start_in.setText("")
    assert handle.build_geometry().page_number_start is None  # ``None``


def test_the_band_variant_checkboxes_dispatch_live() -> None:
    handle, ed = _open()
    w = handle.widgets
    assert ed.dispatched == []
    w.first_check.setChecked(True)  
    assert len(ed.dispatched) == 1
    assert ed.doc.section.header_first is not None  # both bands are seeded
    assert ed.doc.section.footer_first is not None
    w.even_check.setChecked(True)  
    assert len(ed.dispatched) == 2
    assert ed.doc.section.header_even is not None
    w.first_check.setChecked(False)  # again - disabling removes the bands
    assert len(ed.dispatched) == 3
    assert ed.doc.section.header_first is None
    assert ed.doc.section.footer_first is None


# ---------------------------------------------------------------------------


def test_the_background_tab_toggles_the_page_color() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert not w.color_check.isChecked()  # (the draft starts with None)
    assert handle.build_geometry().page_color_hex is None
    w.color_check.setChecked(True)  # enabling the colour
    assert handle.build_geometry().page_color_hex == "#ffffff"  # default white
    w.color_input.set_value("#ff0000")  # a typed value; never opens a picker
    assert handle.build_geometry().page_color_hex == "#ff0000"
    assert (w.color_input.width(), w.color_input.height()) == (60, 30)  # fixed box
    w.color_check.setChecked(False)
    assert handle.build_geometry().page_color_hex is None  # cleared


def test_the_border_controls_build_the_uniform_four_edge_box() -> None:
    handle, _ = _open()
    w = handle.widgets
    assert not w.border_check.isChecked()  
    assert handle.build_geometry().page_borders is None
    w.border_check.setChecked(True)  # enabling the border updates it
    edges = handle.build_geometry().page_borders
    assert edges is not None
    assert edges.offset_from == "page"  # default offset is page
    expected = PageBorderEdge(style="single", width_px=1.0, color="#000000", space_px=None)
    assert edges.top == expected  # default width 1 and colour #000000
    assert (edges.right, edges.bottom, edges.left) == (expected, expected, expected)  
    sides = (edges.top, edges.right, edges.bottom, edges.left)
    assert len({id(side) for side in sides}) == 4  # ``{...edge }`` per side

    w.border_style_sel.setCurrentIndex(w.border_style_sel.findData("dashed"))  
    w.border_width_num.input.setText("4")  # 4in = 384px (the unit is "in")
    w.offset_sel.setCurrentIndex(w.offset_sel.findData("text"))  
    edges = handle.build_geometry().page_borders
    assert edges is not None and edges.top is not None
    assert edges.top.style == "dashed"  # cast of the select's value
    assert edges.top.width_px == 384.0  # ``borderWidthNum.get_px``
    assert edges.top.color == "#000000"  
    assert edges.offset_from == "text"  
    w.border_check.setChecked(False)  
    assert handle.build_geometry().page_borders is None


def test_a_seeded_border_style_outside_the_options_falls_back_to_single() -> None:
    edge = PageBorderEdge(style="none", width_px=2.0, color="#000000")
    seeded = replace(default_doc(), section=replace(SECTION, page_borders=PageBorders(top=edge)))
    handle, _ = _open(seeded)
    w = handle.widgets
    assert w.border_check.isChecked()  
    assert w.border_style_sel.currentIndex() == -1  # ``findData`` misses "none"
    seeded_edges = handle.build_geometry().page_borders
    assert seeded_edges is not None and seeded_edges.top is not None
    assert seeded_edges.top.style == "none"  # seed, no rebuild at init
    w.border_style_sel.setCurrentIndex(w.border_style_sel.findData("double"))  
    rebuilt = handle.build_geometry().page_borders
    assert rebuilt is not None and rebuilt.top is not None
    assert rebuilt.top.style == "double"
    assert rebuilt.top.width_px == 2.0  # default width is 1, seeded from the model


# ---------------------------------------------------------------------------


def test_the_preview_paints_the_page_box_and_column_fill() -> None:
    handle, _ = _open()
    preview = handle.widgets.preview
    img = preview.image
    assert img is not None and not img.isNull()
    assert preview.device_pixel_ratio >= 1.0  
    assert preview.surface_size[0] > 0 and preview.surface_size[1] > 0  
    assert preview.surface_size[1] > preview.surface_size[0]  # portrait Letter
    # - the page fill: the margin gutter is the plain white page
    gutter = img.pixelColor(4, 4)
    assert (gutter.red(), gutter.green(), gutter.blue()) == (255, 255, 255)
    # - ``rgba(26,115,232,0.06)`` over the fill, sampled inside column 1
    tinted = img.pixelColor(img.width() // 4, img.height() // 2)
    assert tinted.red() < 250 and tinted.blue() > tinted.red()
    # - the bitmap keeps the draft's aspect ratio
    geo = handle.build_geometry()
    ratio = preview.surface_size[0] / preview.surface_size[1]
    assert abs(ratio - geo.page_width_px / geo.page_height_px) < 0.02


def test_the_preview_follows_the_draft_live() -> None:
    handle, _ = _open()
    w = handle.widgets
    first = w.preview.image
    before = w.preview.surface_size
    assert first is not None
    w.size_sel.setCurrentIndex(w.size_sel.findData("Legal"))  # → redrawPreview
    after = w.preview.surface_size
    assert w.preview.image is not first  # a fresh bitmap every redraw
    assert after[1] > before[1]  # 1344px tall fits a smaller scale
    assert handle.build_geometry().page_height_px == 1344.0
    w.color_check.setChecked(True)  # → redrawPreview
    w.color_input.set_value("#00ff00")
    img = w.preview.image
    assert img is not None
    corner = img.pixelColor(4, 4)
    assert (corner.red(), corner.green(), corner.blue()) == (0, 255, 0)  # fill


# ---------------------------------------------------------------------------
# the hug


def test_the_dialog_hugs_the_pane_height() -> None:
    """( / / ) - ``hug`` resizes to the pane."""
    handle, _ = _open()
    dlg = handle.shell.dialog
    w = handle.widgets
    screen = QApplication.primaryScreen()
    assert screen is not None
    assert dlg.maximumHeight() == int(screen.availableGeometry().height() * 0.90)  # styling
    page_height = dlg.height()
    assert 0 < page_height <= dlg.maximumHeight()
    w.tabs["layout"].click()  # → selectTab + re-hug
    layout_height = dlg.height()
    assert layout_height != page_height
    assert layout_height <= dlg.maximumHeight()
    assert [k for k, pane in w.panes.items() if not pane.isHidden()] == ["layout"]
    before = dlg.height()
    w.line_num_check.setChecked(True)  # → syncLineNumbering + re-hug
    after = dlg.height()
    assert after >= before
    assert after <= dlg.maximumHeight()  # never past the 90vh clamp


# ---------------------------------------------------------------------------


def test_apply_dispatches_apply_page_setup_and_closes() -> None:
    closed: list[int] = []
    handle, ed = _open(on_close=lambda: closed.append(1))
    w = handle.widgets
    assert w.apply.property("primary") is True  
    w.size_sel.setCurrentIndex(w.size_sel.findData("Legal"))  
    before = len(ed.dispatched)
    w.apply.click()  # ``apply.listener("click", …)``
    assert len(ed.dispatched) == before + 1  
    assert not handle.shell.dialog.isVisible()  # ``shell.close``
    assert ed.focus_count == 1  # ``editor.focus``
    assert closed == [1]  # ``onClose``
    section = ed.doc.section
    assert (section.page_width_px, section.page_height_px) == (816.0, 1344.0)  # Legal
    assert section.columns == ColumnsSpec(count=2, gap_px=24.0, sep=True, cols=None)


def test_the_cancel_button_closes_without_dispatching() -> None:
    closed: list[int] = []
    handle, ed = _open(on_close=lambda: closed.append(1))
    handle.widgets.cancel.click()  
    assert ed.dispatched == []
    assert ed.focus_count == 0
    assert closed == [1]
    assert not handle.shell.dialog.isVisible()
    handle.close()  # the handle's close is idempotent
    assert closed == [1]


def test_build_geometry_returns_a_fresh_copy() -> None:
    unequal = ColumnsSpec(
        count=2,
        gap_px=24.0,
        sep=True,
        cols=(
            ColumnEntry(width_px=300.0, space_after_px=24.0),
            ColumnEntry(width_px=300.0, space_after_px=24.0),
        ),
    )
    doc = replace(default_doc(), section=replace(SECTION, columns=unequal))
    handle, _ = _open(doc)
    first = handle.build_geometry()
    second = handle.build_geometry()
    assert first == second
    assert first is not second
    assert first.margin_px is not second.margin_px  # ``{...draft.margin }``
    assert first.columns is not second.columns  # spread
    assert first.columns is not None and second.columns is not None
    assert first.columns.cols is not None and second.columns.cols is not None
    assert first.columns.cols[0] is not second.columns.cols[0]  # copy each column
    # …and nothing a caller does to a returned copy leaks back into the draft
    assert replace(first, page_width_px=1.0).page_width_px == 1.0
    assert handle.build_geometry().page_width_px == 816.0
    assert handle.build_geometry().margin_px == MARGIN


def test_the_dialog_carries_a_binding_gutter_through_to_apply() -> None:
    """Apply never wipes a gutter it has no control for yet: buildGeometry hands it back."""
    handle, _ = _open()
    assert handle.build_geometry().gutter_px == 0.0  # a section with no gutter

    bound = replace(default_doc(), section=replace(SECTION, gutter_px=36.0))
    handle, ed = _open(bound)
    assert handle.build_geometry().gutter_px == 36.0
    handle.widgets.apply.click()
    assert ed.doc.section.gutter_px == 36.0


def test_the_gutter_field_edits_the_binding_strip() -> None:
    """The Margins tab's Gutter number is the dialog's own control for w:pgMar/@w:gutter."""
    handle, _ = _open()
    handle.widgets.gutter_num.input.setText("0.5")  # 0.5in = 48px
    assert handle.build_geometry().gutter_px == 48.0


def test_the_mirror_switch_seeds_from_the_document_and_reaches_apply() -> None:
    """The Page Setup Multiple-pages switch reads w:mirrorMargins and hands it back."""
    handle, ed = _open()
    assert handle.widgets.mirror_check.isChecked() is False
    handle.widgets.mirror_check.setChecked(True)
    handle.widgets.apply.click()
    assert ed.doc.mirror_margins is True

    mirrored = replace(default_doc(), mirror_margins=True)
    handle, _ = _open(mirrored)
    assert handle.widgets.mirror_check.isChecked() is True


def test_the_mirror_switch_leaves_the_flag_alone_when_it_is_never_touched() -> None:
    """Apply always states the flag, so an unmirrored document stays unmirrored."""
    handle, ed = _open()
    handle.widgets.apply.click()
    assert ed.doc.mirror_margins is False


def test_the_two_side_captions_follow_the_mirror_switch() -> None:
    """Left/Right become Inside/Outside, Page Setup's own relabel."""
    handle, _ = _open()
    left = handle.widgets.margin_nums["left"].label
    right = handle.widgets.margin_nums["right"].label
    assert left.text() == "Left"
    assert right.text() == "Right"

    handle.widgets.mirror_check.setChecked(True)
    assert left.text() == "Inside"
    assert right.text() == "Outside"

    handle.widgets.mirror_check.setChecked(False)
    assert left.text() == "Left"
    assert right.text() == "Right"


def test_the_editor_protocol_accepts_the_editor_double() -> None:
    handle, ed = _open()
    assert isinstance(ed, PageLayoutEditor)  # (runtime_checkable)
    assert isinstance(handle, PageLayoutHandle)  # +
    assert handle.dialog is handle.shell.dialog
    assert handle.widgets.tabs and handle.widgets.panes  # 's reach-through
    options = PageLayoutOptions(editor=ed)
    assert options.on_close is None  # optional on_close callback
    with pytest.raises(TypeError):
        PageLayoutOptions()  # ``editor`` is keyword-only and required
