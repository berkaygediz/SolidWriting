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

        # Right-click context menu contains chart-specific actions
        entries = context_menu_entries(app)
        labels = [e.label for e in entries if isinstance(e, MenuItem)]
        assert any("Edit Data" in lbl for lbl in labels)
        assert any("Edit in SolidSheets" in lbl for lbl in labels)
        assert any("Format Legend" in lbl for lbl in labels)
        assert any("Format Chart Area" in lbl for lbl in labels)

        # Format Object side pane opens and updates legend live
        pane = app.open_format_object_pane("ch_ui_1", "legend")
        assert pane is not None and pane.isVisible()
        pane._legend_radios["t"].setChecked(True)
        updated_spec = app._chart_spec_for_block("ch_ui_1")
        assert updated_spec is not None and updated_spec.legend_pos == "t"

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
