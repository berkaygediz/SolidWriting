# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for 2.4.1 Android packaging, WYSIWYG font picker, and P0 UI fixes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from unified_libs.ooxml.charts import ChartSeries, ChartSpec

from solidwriting.ui.chart_overlay import ChartStyleColorPopover
from solidwriting.ui.font_picker import ROLE_BADGE, ROLE_KIND, WysiwygFontComboBox
from solidwriting.ui.format_object_pane import FormatObjectPane
from solidwriting.ui.smooth_motion import CaretGlideOverlay, CaretGlideTracker

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_android_release_and_builder_require_unified_libs_chart_diagram_modules() -> None:
    rel_yml = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "--branch v2.3.0" not in rel_yml
    builder_src = (
        REPO_ROOT / "packaging" / "android" / "windows_native" / "build_windows_native_apk.py"
    ).read_text(encoding="utf-8")
    for required in ("ooxml/chart_writer.py", "ooxml/diagrams.py", '"svg"', '"metafile"'):
        assert required in builder_src


def test_wysiwyg_font_picker_theme_sections_and_live_filter(qapp) -> None:
    combo = WysiwygFontComboBox(
        heading_font="Carlito",
        body_font="Liberation Sans",
        theme_header="Tema Yazı Tipleri",
        all_header="Tüm Yazı Tipleri",
        headings_badge="(Başlıklar)",
        body_badge="(Gövde)",
    )
    combo.set_font_entries([("Carlito", "Carlito"), ("Arial", "Arial"), ("Georgia", "Georgia")])
    assert combo.model().rowCount() >= 8
    assert combo.model().item(0).data(ROLE_KIND) == "header"
    assert combo.model().item(1).data(ROLE_BADGE) == "(Başlıklar)"
    assert combo.model().item(2).data(ROLE_BADGE) == "(Gövde)"
    assert combo.model().item(3).data(ROLE_KIND) == "separator"
    assert combo.find_font_index("Georgia") >= 5
    combo._on_filter_typed("geor")
    assert not combo._list_view.isRowHidden(combo.find_font_index("Georgia"))
    assert combo._list_view.isRowHidden(combo.find_font_index("Arial"))
    combo._on_filter_typed("")
    assert not combo._list_view.isRowHidden(combo.find_font_index("Arial"))


def test_format_object_pane_effects_and_shape_palette_callbacks(qapp) -> None:
    effect_calls: list[tuple[str, bool, bool, bool]] = []
    fill_calls: list[tuple[str, str | None, str | None]] = []
    pane = FormatObjectPane(
        on_set_effects=lambda bid, s, g, se: effect_calls.append((bid, s, g, se)),
        on_set_fill_stroke=lambda bid, f, st: fill_calls.append((bid, f, st)),
    )
    pane.load_object("shp-1", section="shape", width_px=120.0, height_px=80.0)
    pane._shadow_chk.setChecked(True)
    assert effect_calls == [("shp-1", True, False, False)]
    pane._palette_combo.setCurrentIndex(1)
    assert fill_calls and fill_calls[-1][0] == "shp-1" and fill_calls[-1][1] is not None


def test_chart_palette_sets_stroke_and_pie_point_colors(qapp) -> None:
    captured: list[ChartSpec] = []
    spec = ChartSpec(
        kind="pie",
        title="Sales",
        categories=("Q1", "Q2", "Q3"),
        series=(ChartSeries(name="S1", values=(10.0, 20.0, 30.0)),),
    )
    pop = ChartStyleColorPopover(spec, "light", on_change=captured.append)
    pal = ("#112233", "#445566", "#778899")
    pop._apply_palette(pal)
    assert captured
    s0 = captured[-1].series[0]
    assert s0.fill_color == "#112233"
    assert s0.stroke_color == "#112233"
    assert s0.point_colors == pal


def test_caret_glide_high_refresh_and_quartic_curve(qapp) -> None:
    tracker = CaretGlideTracker()
    assert tracker.set_target(0.0, 0.0, 16.0, now_ms=0.0) is False
    assert tracker.set_target(100.0, 0.0, 16.0, now_ms=0.0) is True
    mid = tracker.advance(now_ms=55.0)
    assert mid is not None and mid[0] > 90.0  # OutQuart eases quickly to target
    ov = CaretGlideOverlay()
    assert ov._timer.interval() == 8
    ov.shutdown()


def test_first_run_mobile_sheet_reparents_without_overlap(qapp: Any, monkeypatch: Any) -> None:
    """FirstRunNoticeDialog mobile bottom sheet keeps header above body with zero overlap."""
    from PySide6.QtWidgets import QLabel, QPushButton, QWidget

    from solidwriting.ui.first_run_notice import FirstRunNoticeDialog

    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    host = QWidget()
    host.resize(390, 844)
    host.show()
    qapp.processEvents()
    dlg = FirstRunNoticeDialog(host)
    dlg.show()
    qapp.processEvents()
    assert dlg._sheet_mobile is True
    chrome = dlg.findChild(QWidget, "sw-first-run-sheet-chrome")
    scroll = dlg._sheet_wrapper.scroll if dlg._sheet_wrapper is not None else None
    assert chrome is not None and scroll is not None
    assert scroll.geometry().top() >= chrome.geometry().bottom()
    content = scroll.widget()
    assert content is not None
    assert len(content.findChildren(QLabel)) >= 1
    assert len(content.findChildren(QPushButton)) >= 1
    dlg.close()
    host.close()


def test_font_picker_resolves_css_stack_to_installed_family(qapp: Any) -> None:
    """CSS fallback font stacks resolve to a concrete family name and preserve WYSIWYG delegate."""
    from solidwriting.ui.font_picker import _resolve_preview_family, _WysiwygFontDelegate
    from solidwriting.ui.mobile_sheet import configure_mobile_combo_popup

    resolved = _resolve_preview_family("Georgia, Gelasio, serif")
    assert "," not in resolved
    assert resolved != ""

    combo = WysiwygFontComboBox()
    configure_mobile_combo_popup(combo, mobile=True)
    assert isinstance(combo.view().itemDelegate(), _WysiwygFontDelegate)
    assert combo._delegate._touch_mode is True


def test_sdt_update_props_and_ooxml_date_picture_formatting() -> None:
    """OOXML date picture tokens format cleanly and update_sdt_props updates control metadata."""
    from e2e_helpers import CHAR, SECTION

    from solidwriting.editor.commands import insert_content_control, update_sdt_props
    from solidwriting.editor.state import EditorState
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import Document, Paragraph, Run
    from solidwriting.model.ops import apply_op
    from solidwriting.model.position import DocPosition, DocSelection
    from solidwriting.model.sdt import SdtProps
    from solidwriting.ui.sdt_popup import format_date_text

    assert format_date_text("dddd, MMMM d, yyyy", 2026, 5, 4) == "Monday, May 4, 2026"
    assert format_date_text("yyyy-MM-dd", 2026, 1, 9) == "2026-01-09"
    assert format_date_text("M/d/yy", 2026, 12, 3) == "12/3/26"

    p0 = Paragraph(
        id="p0", revision=1, style=DEFAULT_PARA_STYLE, runs=(Run(text="Hello", style=CHAR),)
    )
    doc = Document(blocks=(p0,), section=SECTION)
    sel = DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 5))
    st = EditorState(doc=doc, selection=sel)
    tr1 = insert_content_control("plainText", {"alias": "OldTitle"})(st)
    assert tr1 is not None
    doc1 = doc
    for op in tr1.ops:
        doc1 = apply_op(doc1, op).doc
    sdt_id = next(iter(doc1.sdts or {}))
    updated = SdtProps(type="plainText", alias="NewTitle", tag="customer_id", lock_content=True)
    tr2 = update_sdt_props(sdt_id, updated)(EditorState(doc=doc1, selection=tr1.selection_after))
    assert tr2 is not None
    doc2 = doc1
    for op in tr2.ops:
        doc2 = apply_op(doc2, op).doc
    assert doc2.sdts is not None
    assert doc2.sdts[sdt_id].alias == "NewTitle"
    assert doc2.sdts[sdt_id].tag == "customer_id"
    assert doc2.sdts[sdt_id].lock_content is True


def test_remove_content_control_strips_paragraph_sdt_path() -> None:
    """Removing a block-level content control strips its id from Paragraph.sdt_path too."""
    from e2e_helpers import CHAR, SECTION

    from solidwriting.editor.commands import remove_content_control
    from solidwriting.editor.state import EditorState
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import Document, Paragraph, Run
    from solidwriting.model.ops import apply_op
    from solidwriting.model.position import DocPosition, DocSelection
    from solidwriting.model.sdt import SdtProps

    doc = Document(
        blocks=(
            Paragraph(
                id="p0",
                revision=1,
                style=DEFAULT_PARA_STYLE,
                runs=(Run(text="Wrapped", style=CHAR),),
                sdt_path=("c1",),
            ),
        ),
        section=SECTION,
        sdts={"c1": SdtProps(type="richText", alias="Block")},
    )
    sel = DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 0))
    st = EditorState(doc=doc, selection=sel)
    trn = remove_content_control("c1", False)(st)
    assert trn is not None
    doc2 = doc
    for op in trn.ops:
        doc2 = apply_op(doc2, op).doc
    assert not doc2.sdts
    blk = doc2.blocks[0]
    assert isinstance(blk, Paragraph)
    assert blk.sdt_path is None


def test_document_with_bookmarks_auto_reveals_navigator_marks(build: Any, qapp: Any) -> None:
    """Loading a document with user bookmarks slides open the Navigator on the Marks tab."""
    from e2e_helpers import CHAR, SECTION

    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import BookmarkRange, Document, Paragraph, Run
    from solidwriting.model.position import DocPosition

    p0 = Paragraph(
        id="p0", revision=1, style=DEFAULT_PARA_STYLE, runs=(Run(text="Intro", style=CHAR),)
    )
    doc = Document(
        blocks=(p0,),
        section=SECTION,
        bookmarks={
            "part3": BookmarkRange(
                start=DocPosition("p0", 0),
                end=DocPosition("p0", 5),
            )
        },
    )
    editor = build(doc=doc)
    editor.window.resize(1280, 800)
    editor._maybe_reveal_bookmarks_navigator(doc)
    qapp.processEvents()
    assert editor.outline_open() is True
    assert editor._navigator is not None
    assert editor._navigator._nav == "marks"


def test_textbox_editing_mode_enables_dashed_frame(build: Any, qapp: Any) -> None:
    """Entering text editing on a TextBox switches its frame to dashed editing mode."""
    from e2e_helpers import CHAR, SECTION

    from solidwriting.editor.commands import insert_text_box
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import Document, Paragraph, Run, ShapeBlock
    from solidwriting.model.position import DocPosition, DocSelection

    p0 = Paragraph(
        id="p0", revision=1, style=DEFAULT_PARA_STYLE, runs=(Run(text="Body", style=CHAR),)
    )
    doc = Document(blocks=(p0,), section=SECTION)
    editor = build(doc=doc)
    editor.set_selection(DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 0)))
    editor.runtime.dispatch(insert_text_box("tb1", "tbp1"))
    qapp.processEvents()
    shp = next(b for b in editor.runtime.doc.blocks if isinstance(b, ShapeBlock))
    assert shp.anchor is not None  # floating anchor seeded on insert
    assert shp.text is not None and shp.text.blocks
    first_p = shp.text.blocks[0]
    ok = editor._enter_shape_text(shp.id, DocPosition(block_id=first_p.id, offset=0))
    assert ok is True
    assert editor.object_frame_view._frame._editing is True
    editor._exit_shape_text(False)
    assert editor.object_frame_view._frame._editing is False


def test_run_paint_and_style_patch_never_emit_none_colour() -> None:
    """None/empty/'None' CharStyle colours sanitize to '#202124' so canvas qcolor never crashes."""
    from dataclasses import replace

    from e2e_helpers import CHAR

    from solidwriting.layout.paint_style import run_paint
    from solidwriting.model.document import Run
    from solidwriting.model.ops import apply_style_patch_to_runs
    from solidwriting.ui.qt_canvas import qcolor

    for bad in (None, "", "None", "auto"):
        corrupted = replace(CHAR, color=bad)  # type: ignore[arg-type]
        rp = run_paint(corrupted)
        assert rp.color == "#202124"
        assert qcolor(rp.color).isValid()
        assert qcolor(rp.underline_color).isValid()

    runs = (Run(text="Hello", style=CHAR),)
    patched = apply_style_patch_to_runs(runs, 0, 5, {"color": None})
    assert patched[0].style.color == "#202124"


def test_dark_theme_rethemes_view_checkboxes_font_picker_and_backstage_entries(
    build: Any, qapp: Any
) -> None:
    """Dark mode updates View QCheckBox ink and Home FontPicker; Settings/About use Backstage."""
    from solidwriting.ui.ui_tokens import tokens_for

    editor = build(theme_name="light")
    editor.set_theme("dark")
    qapp.processEvents()

    dark_tok = tokens_for("dark")
    ctl = editor._ribbon_ctl
    assert ctl is not None
    assert len(ctl._ribbon_checkboxes) >= 6
    for cb in ctl._ribbon_checkboxes:
        assert dark_tok.ink_primary.lower() in cb.styleSheet().lower()
    assert ctl._font_select is not None
    assert dark_tok.surface_card.lower() in ctl._font_select._list_view.styleSheet().lower()

    # Programmatic tab fallback keeps a collapsed ribbon collapsed
    editor.toolbar.set_collapsed(True)
    editor.toolbar.show_tab("home", user_initiated=False)
    assert editor.toolbar.collapsed is True

    # User-facing File > Settings and Help > About route to unified Backstage
    ctl.items_by_id["file.settings.settings"].run()
    assert editor._backstage is not None
    assert editor.root_stack.currentWidget() is editor._backstage
    editor.close_start_screen()
    about_id = next(k for k in ctl.items_by_id if k.startswith("help.") and "about" in k)
    ctl.items_by_id[about_id].run()
    assert editor.root_stack.currentWidget() is editor._backstage


def test_chart_overlay_hides_offscreen_and_restores_on_return(build: Any, qapp: Any) -> None:
    """Chart floating toolbar & inline sheet hide off-viewport and restore on return."""
    from e2e_helpers import CHAR, SECTION

    from solidwriting.editor.commands import default_chart_spec, insert_chart_cmd
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import Document, Paragraph, Run, ShapeBlock
    from solidwriting.model.position import DocPosition, DocSelection

    paras = tuple(
        Paragraph(
            id=f"p{i}",
            revision=1,
            style=DEFAULT_PARA_STYLE,
            runs=(Run(text=f"Paragraph line {i} " * 8, style=CHAR),),
        )
        for i in range(60)
    )
    editor = build(doc=Document(blocks=paras, section=SECTION))
    editor.window.resize(1200, 600)
    editor.window.show()
    qapp.processEvents()
    editor.set_selection(DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 0)))
    editor.runtime.dispatch(insert_chart_cmd(default_chart_spec("col")))
    qapp.processEvents()

    chart_blk = next(
        b for b in editor.runtime.doc.blocks if isinstance(b, ShapeBlock) and b.chart is not None
    )
    editor.select_object(chart_blk.id)
    editor.open_chart_inline_data_editor(chart_blk.id)
    qapp.processEvents()
    assert editor._chart_floating_toolbar is not None
    assert editor._chart_floating_toolbar.isVisible() is True
    assert editor._chart_inline_data is not None
    assert editor._chart_inline_data.isVisible() is True

    # Scroll far below the chart -> overlays must hide instead of clamping to viewport
    vbar = editor.view.verticalScrollBar()
    vbar.setValue(vbar.maximum())
    editor._position_chart_and_diagram_overlays()
    qapp.processEvents()
    assert editor._chart_floating_toolbar.isVisible() is False
    assert editor._chart_inline_data.isVisible() is False

    # Scroll back to top -> overlays restore automatically
    vbar.setValue(0)
    editor._position_chart_and_diagram_overlays()
    qapp.processEvents()
    assert editor._chart_floating_toolbar.isVisible() is True
    assert editor._chart_inline_data.isVisible() is True


def test_review_and_inspector_panes_retheme_cleanly(build: Any, qapp: Any) -> None:
    """ReviewPane and InspectorPane both support live Dark retheme without crashing."""
    editor = build(theme_name="light")
    editor.set_review_open(True)
    editor.set_inspector_open(True)
    qapp.processEvents()
    editor.set_theme("dark")
    qapp.processEvents()
    assert editor._review_body is not None and hasattr(editor._review_body, "apply_theme")
    assert editor._inspector_body is not None and hasattr(editor._inspector_body, "apply_theme")


def test_html_clipboard_preserves_css_styles_br_tail_lists_and_cells() -> None:
    """HTML paste preserves kebab-case CSS styles, text after <br>, <li> lists, and <td> tabs."""
    from solidwriting.input.clipboard import html_to_fragment

    frag = html_to_fragment(
        '<p style="text-align: center">'
        '<span style="font-weight: bold; font-style: italic; background-color: #ffff00; '
        'font-size: 12pt; font-family: Georgia">Hello</span><br>World</p>'
        "<ul><li>Bullet one</li></ul>"
        "<table><tr><td>ColA</td><td>ColB</td></tr></table>"
    )
    assert frag is not None
    assert len(frag.blocks) == 3
    p0 = frag.blocks[0]
    assert p0.style.align == "center"
    assert p0.runs[0].text == "Hello"
    assert p0.runs[0].style.bold is True
    assert p0.runs[0].style.italic is True
    assert p0.runs[0].style.highlight_color == "#ffff00"
    assert abs(p0.runs[0].style.font_size_px - 16.0) < 0.2
    assert p0.runs[0].style.font_family == "Georgia"
    assert "".join(r.text for r in p0.runs) == "Hello\vWorld"
    assert frag.blocks[1].style.list is not None
    from solidwriting.model.lists import DEFAULT_BULLET_LIST_ID

    assert frag.blocks[1].style.list.list_id == DEFAULT_BULLET_LIST_ID
    assert "".join(r.text for r in frag.blocks[2].runs) == "ColA\tColB"


def test_object_copy_cut_and_readonly_context_menu_gating(build: Any, qapp: Any) -> None:
    """Selected objects copy/cut to clipboard; readonly hides mutating table/object menus."""
    from e2e_helpers import CHAR, SECTION

    from solidwriting.editor.commands import insert_shape
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import Document, Paragraph, Run, ShapeBlock
    from solidwriting.model.position import DocPosition, DocSelection
    from solidwriting.ui.format_context_menu import object_context_entries, table_context_entries

    p0 = Paragraph(
        id="p0", revision=1, style=DEFAULT_PARA_STYLE, runs=(Run(text="Intro", style=CHAR),)
    )
    editor = build(doc=Document(blocks=(p0,), section=SECTION))
    editor.set_selection(DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 0)))
    editor.runtime.dispatch(insert_shape("rect"))
    qapp.processEvents()
    shp = next(b for b in editor.runtime.doc.blocks if isinstance(b, ShapeBlock))
    editor.select_object(shp.id)

    payload = editor.clipboard_payload()
    assert payload is not None and payload.content is not None
    assert payload.content.blocks is not None
    assert len(payload.content.blocks.blocks) == 1
    assert editor.cut() is True
    assert not any(isinstance(b, ShapeBlock) for b in editor.runtime.doc.blocks)

    # Readonly / view mode must suppress mutating object & table context entries
    editor.runtime.set_mode("view")
    assert object_context_entries(editor) == []
    assert table_context_entries(editor) == []


def test_pagination_repeated_header_with_body_rowspan_and_down_navigation() -> None:
    """Repeating table headers stay active when body rows use row_span, and Down crosses pages."""
    from dataclasses import replace

    from e2e_helpers import CHAR, SECTION

    from solidwriting.layout.engine import create_layout_engine
    from solidwriting.layout.geometry import position_in_table_column
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import (
        Document,
        Paragraph,
        RowProps,
        Run,
        TableBlock,
        TableCell,
        TableRow,
    )
    from solidwriting.model.position import DocPosition

    def _cell(cid: str, text: str, rowspan: int = 1) -> TableCell:
        return TableCell(
            id=cid,
            blocks=(
                Paragraph(
                    id=f"p_{cid}",
                    revision=1,
                    style=DEFAULT_PARA_STYLE,
                    runs=(Run(text=text, style=CHAR),),
                ),
            ),
            col_span=1,
            row_span=rowspan,
        )

    rows: list[TableRow] = [
        TableRow(
            cells=(_cell("c0_0", "Header A"), _cell("c0_1", "Header B")),
            props=RowProps(repeat_header=True),
        )
    ]
    for i in range(1, 28):
        if i == 2:
            rows.append(
                TableRow(
                    cells=(_cell(f"c{i}_0", f"Span {i}", rowspan=2), _cell(f"c{i}_1", f"Val {i}")),
                )
            )
        elif i == 3:
            rows.append(TableRow(cells=(_cell(f"c{i}_1", f"Val {i}"),)))
        else:
            rows.append(
                TableRow(
                    cells=(_cell(f"c{i}_0", f"Row {i} text"), _cell(f"c{i}_1", f"Value {i}")),
                )
            )
    small_sec = replace(SECTION, page_height_px=420.0)
    tbl = TableBlock(id="t1", revision=1, rows=tuple(rows))
    doc = Document(blocks=(tbl,), section=small_sec)
    tree = create_layout_engine().layout(doc)
    assert len(tree.pages) >= 2
    # Page 2 must start with the repeated header row ("p_c0_0")
    p2_tables = [b for b in tree.pages[1].blocks if b.table is not None]
    assert p2_tables
    p2_first_cell_ids = [
        blk.block_id for cell in p2_tables[0].table.rows[0].cells for blk in cell.blocks
    ]
    assert "p_c0_0" in p2_first_cell_ids

    # Pressing Down from the last row on page 1 must advance into page 2's first body row
    p1_tables = [b for b in tree.pages[0].blocks if b.table is not None]
    last_p1_row = p1_tables[-1].table.rows[-1]
    last_p1_bid = last_p1_row.cells[0].blocks[0].block_id
    nxt = position_in_table_column(tree, DocPosition(last_p1_bid, 0), "down", 100.0)
    assert nxt is not None
    assert nxt.block_id != "p_c0_0"
    assert nxt.block_id.startswith("p_c")


def test_pagination_anchored_shape_align_and_section_inheritance() -> None:
    """Anchored shapes respect align='right'; resolve_sections inherits previous section."""
    from dataclasses import replace

    from e2e_helpers import CHAR, SECTION

    from solidwriting.layout.engine import create_layout_engine
    from solidwriting.model.defaults import DEFAULT_PARA_STYLE
    from solidwriting.model.document import (
        Document,
        ImageAnchor,
        Paragraph,
        Run,
        SectionBreak,
        SectionPatch,
        ShapeBlock,
        ShapeGeometry,
    )
    from solidwriting.model.sections import resolve_sections

    # 1. Anchored shape with align="right" on page must land near right edge, not x=0
    shp = ShapeBlock(
        id="s_right",
        revision=1,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120.0,
        height_px=60.0,
        align="left",
        anchor=ImageAnchor(
            rel_from_h="page",
            rel_from_v="page",
            offset_x_px=0.0,
            offset_y_px=40.0,
            behind=False,
            align="right",
        ),
    )
    doc = Document(blocks=(shp,), section=SECTION)
    tree = create_layout_engine().layout(doc)
    placed_shp = next(b for b in tree.pages[0].blocks if b.shape is not None)
    assert abs(placed_shp.x - (SECTION.page_width_px - 120.0)) < 1.0

    # 2. Section 2 inherits landscape width from Section 1 (not final doc.section)
    s1_break = SectionBreak(
        type="nextPage",
        props=SectionPatch(page_width_px=1000.0),
    )
    s2_break = SectionBreak(type="nextPage", props=SectionPatch())
    p0 = Paragraph(
        id="p0",
        revision=1,
        style=replace(DEFAULT_PARA_STYLE, section_break=s1_break),
        runs=(Run(text="Sec1", style=CHAR),),
    )
    p1 = Paragraph(
        id="p1",
        revision=1,
        style=replace(DEFAULT_PARA_STYLE, section_break=s2_break),
        runs=(Run(text="Sec2", style=CHAR),),
    )
    p2 = Paragraph(
        id="p2", revision=1, style=DEFAULT_PARA_STYLE, runs=(Run(text="Sec3", style=CHAR),)
    )
    sec_doc = Document(blocks=(p0, p1, p2), section=SECTION)
    resolved = resolve_sections(sec_doc)
    assert len(resolved) == 3
    assert resolved[0].props.page_width_px == 1000.0
    assert resolved[1].props.page_width_px == 1000.0
    assert resolved[2].props.page_width_px == SECTION.page_width_px




