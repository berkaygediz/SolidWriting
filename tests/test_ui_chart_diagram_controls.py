# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for 7-theme dialogs, Chart overlay, Format pane, and Diagram Text Pane."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build

from solidwriting.editor.commands import (
    default_chart_spec,
    default_diagram_spec,
    insert_chart_cmd,
    insert_diagram_cmd,
)
from solidwriting.ui.chart_data_dialog import ChartDataDialog, DiagramEditorDialog
from solidwriting.ui.chart_overlay import (
    ChartElementsPopover,
    ChartFiltersPopover,
    ChartLayoutPopover,
    ChartStyleColorPopover,
)
from solidwriting.ui.context_menu import MenuItem
from solidwriting.ui.format_context_menu import context_menu_entries
from solidwriting.ui.native_theme import THEME_NAMES


def test_chart_and_diagram_dialogs_adopt_all_seven_themes(build: Any) -> None:
    app = build()
    try:
        c_spec = default_chart_spec("col")
        d_spec = default_diagram_spec("process")
        for theme in THEME_NAMES:
            app.set_theme(theme)
            cdlg = ChartDataDialog(c_spec, app.window)
            assert cdlg.property("sw_theme") == theme
            assert cdlg.styleSheet()
            cdlg.close()

            ddlg = DiagramEditorDialog(d_spec, app.window)
            assert ddlg.property("sw_theme") == theme
            assert ddlg.styleSheet()
            ddlg.close()
    finally:
        app.window.close()


def test_chart_selection_shows_floating_toolbar_context_menu_and_format_pane(
    build: Any,
) -> None:
    app = build()
    try:
        app.window.show()
        app._ensure_paragraph_selection()
        app.runtime.dispatch(insert_chart_cmd(default_chart_spec("col"), block_id="ch_ui_1"))
        app.select_object("ch_ui_1")

        # 4 floating buttons visible beside selected chart
        bar = getattr(app, "_chart_floating_toolbar", None)
        assert bar is not None and bar.isVisible()

        # Right-click context menu contains chart-specific actions (including Edit Data submenu)
        entries = context_menu_entries(app)
        flat_labels: list[str] = []
        for entry in entries:
            lbl = getattr(entry, "label", "")
            if lbl:
                flat_labels.append(lbl)
            for sub in getattr(entry, "items", ()):
                sub_lbl = getattr(sub, "label", "")
                if sub_lbl:
                    flat_labels.append(sub_lbl)
        assert any("Edit Data" in lbl for lbl in flat_labels)
        assert any("Edit Data in SolidSheets" in lbl for lbl in flat_labels)
        assert any("Format Legend" in lbl for lbl in flat_labels)
        assert any("Format Chart Area" in lbl for lbl in flat_labels)

        # Inline mini-spreadsheet opens beneath the chart and stays themed
        inline_sheet = app.open_chart_inline_data_editor("ch_ui_1")
        assert inline_sheet is not None and inline_sheet.isVisible()
        inline_sheet.hide()

        # Format Object side pane embeds natively inside Inspector and survives rebuild()
        pane = app.open_format_object_pane("ch_ui_1", "legend")
        assert pane is not None and pane.isVisible()
        assert app._inspector_body is not None
        app._inspector_body.rebuild()
        assert pane.isVisible()
        pane._legend_radios["t"].setChecked(True)
        updated_spec = app._chart_spec_for_block("ch_ui_1")
        assert updated_spec is not None and updated_spec.legend_pos == "t"

        # Sub-element selection activates the detail overlay
        app.select_chart_sub_element("plot_area")
        det_ov = getattr(app, "_object_detail_overlay", None)
        assert det_ov is not None and det_ov.isVisible()

        # All 4 popovers instantiate cleanly and update spec
        changed: list[object] = []
        p_el = ChartElementsPopover(updated_spec, "dark", on_change=changed.append)
        p_el._chk_labels.setChecked(True)
        assert changed and changed[-1].show_data_labels is True  # type: ignore[attr-defined]
        p_el.close()

        p_st = ChartStyleColorPopover(updated_spec, "dark", on_change=changed.append)
        p_st._apply_style(True, False, "r")
        assert changed[-1].legend_pos == "r"  # type: ignore[attr-defined]
        p_st.close()

        p_fl = ChartFiltersPopover(updated_spec, "dark", on_apply=changed.append)
        if len(p_fl._series_checks) > 1:
            p_fl._series_checks[-1].setChecked(False)
            p_fl._apply_filter()
            assert len(changed[-1].series) == len(updated_spec.series) - 1  # type: ignore[attr-defined]
        p_fl.close()

        wrapped: list[str] = []
        p_ly = ChartLayoutPopover("dark", on_wrap=wrapped.append)
        p_ly.close()

        # Deselecting hides floating bar and format pane
        app.select_object(None)
        assert not bar.isVisible()
        assert not pane.isVisible()
    finally:
        app.window.close()


def test_diagram_context_menu_and_live_text_pane_overlay(build: Any) -> None:
    app = build()
    try:
        app.window.show()
        app._ensure_paragraph_selection()
        app.runtime.dispatch(
            insert_diagram_cmd(default_diagram_spec("list"), block_id="sa_ui_1")
        )
        app.select_object("sa_ui_1")

        entries = context_menu_entries(app)
        labels = [e.label for e in entries if isinstance(e, MenuItem)]
        assert any("Text Pane" in lbl for lbl in labels)
        assert any("Add Shape After" in lbl for lbl in labels)
        assert any("Reset Graphic" in lbl for lbl in labels)
        assert any("Format Object" in lbl for lbl in labels)

        pane = app.toggle_diagram_text_pane("sa_ui_1")
        assert pane is not None and pane.isVisible()
        initial_count = len(pane._items)
        pane.add_shape_after()
        assert len(pane._items) == initial_count + 1

        # Toggle again hides it
        app.toggle_diagram_text_pane("sa_ui_1")
        assert not pane.isVisible()
    finally:
        app.window.close()


def test_shape_drag_clears_align_never_hides_behind_ghost_and_fixed_pos_keeps_y(
    build: Any,
) -> None:
    """Dragging a shape keeps it visible, clears align/valign, and preserves Y on re-frame."""
    from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from solidwriting.layout.geometry import object_rect
    from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
    from solidwriting.model.document import (
        Document,
        ImageAnchor,
        PageMargins,
        Paragraph,
        Run,
        SectionProps,
        ShapeBlock,
        ShapeFillSolid,
        ShapeGeometry,
        ShapeStrokeSolid,
    )

    doc = Document(
        blocks=(
            Paragraph(
                id="p0",
                revision=0,
                runs=(Run(text="Paragraph line", style=DEFAULT_CHAR_STYLE),),
                style=DEFAULT_PARA_STYLE,
            ),
            ShapeBlock(
                id="s_drag_1",
                revision=0,
                geometry=ShapeGeometry(preset="rect"),
                width_px=150.0,
                height_px=90.0,
                align="center",
                wrap="square",
                anchor=ImageAnchor(
                    behind=False,
                    offset_x_px=0.0,
                    offset_y_px=20.0,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    align="center",
                    valign="top",
                ),
                fill=ShapeFillSolid("#2563eb"),
                stroke=ShapeStrokeSolid("#1e3a8a", 1.0),
            ),
        ),
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(96, 96, 96, 96),
        ),
    )
    app = build(doc=doc)
    try:
        app.window.resize(1280, 820)
        app.window.show()
        QCoreApplication.processEvents()
        r0 = object_rect(app.tree, "s_drag_1")
        assert r0 is not None
        pt = app._page_to_viewport_xy(r0.page_index, r0.x + r0.width / 2, r0.y + r0.height / 2)
        assert pt is not None
        cx, cy = pt
        vp = app.view.viewport()
        QTest.mousePress(
            vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(cx), int(cy))
        )
        QCoreApplication.processEvents()
        for step in range(1, 5):
            local_pt = QPointF(cx + step * 25, cy + step * 15)
            global_pt = QPointF(vp.mapToGlobal(local_pt.toPoint()))
            ev = QMouseEvent(
                QMouseEvent.Type.MouseMove,
                local_pt,
                global_pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(vp, ev)
            QCoreApplication.processEvents()
            assert not app.object_frame_view._ghost.isVisible()
        QTest.mouseRelease(
            vp,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            QPoint(int(cx + 100), int(cy + 60)),
        )
        QCoreApplication.processEvents()
        r1 = object_rect(app.tree, "s_drag_1")
        assert r1 is not None
        shp = next(b for b in app.runtime.doc.blocks if isinstance(b, ShapeBlock))
        assert shp.anchor is not None
        assert shp.anchor.align is None and shp.anchor.valign is None
        assert abs((r1.x - r0.x) - 100.0) <= 6.0
        assert abs((r1.y - r0.y) - 60.0) <= 6.0

        app.set_object_fixed_position("s_drag_1", False)
        QCoreApplication.processEvents()
        r2 = object_rect(app.tree, "s_drag_1")
        assert r2 is not None and abs(r2.y - r1.y) <= 2.0
    finally:
        app.window.close()
