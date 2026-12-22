# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Dalga 2 real button wiring and Dalga 3 UI/UX rework."""

from __future__ import annotations

from PySide6.QtWidgets import QAbstractButton, QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import iter_paragraphs
from solidwriting.ui.main_window import _current_ruler_unit, mount_editor
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.preference_store import reset_preference_store


def _find_ribbon_btn(app: object, group_id: str, text_part: str) -> object:
    ctl = app._ribbon_ctl  # type: ignore[attr-defined]
    for iid in ctl.items(group_id):
        node = ctl.items_by_id[iid]
        label = getattr(node.widget, "text", lambda: "")().replace("\n", " ")
        if text_part in label:
            return node
    raise AssertionError(f"Button {text_part!r} not found in {group_id}")


def test_wave3_ui_dalga2_theme_fonts_cover_page_and_draw() -> None:
    """Verify Design Theme Fonts, Insert Cover Page, Draw actions, and scope cleanup."""
    reset_preference_store()
    doc = DocumentBuilder.create().paragraph("First line of body").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        QApplication.processEvents()
        ctl = app._ribbon_ctl
        assert ctl is not None

        first_p = next(iter_paragraphs(app.runtime.doc))
        caret = DocSelection(DocPosition(first_p.id, 0), DocPosition(first_p.id, 0))
        app.set_selection(caret)

        # Design > Theme Fonts applies font_family across body even when selection is collapsed.
        app.toolbar.button("design").click()
        theme_fonts_node = _find_ribbon_btn(
            app, "design.document-formatting", "Theme Fonts"
        )
        assert theme_fonts_node.widget.isEnabled()  # type: ignore[attr-defined]
        theme_fonts_node.run()  # type: ignore[attr-defined]
        QApplication.processEvents()
        pop = next(
            w
            for w in QApplication.topLevelWidgets()
            if type(w).__name__ == "_Popover" and w.isVisible()
        )
        georgia_btn = next(
            b
            for b in pop.findChildren(QAbstractButton)
            if "Georgia" in (b.text() or b.accessibleName())
        )
        georgia_btn.click()
        QApplication.processEvents()
        updated_p = next(iter_paragraphs(app.runtime.doc))
        assert updated_p.runs[0].style.font_family == "Georgia"
        ctl.close_pop()
        # Citations and Mailings entry points are deferred beyond 1.0.0.
        assert "citations" not in ctl.tabs_by_id
        assert "mailings" not in ctl.tabs_by_id
        assert "references.citations-bibliography" not in ctl.groups("references")
        assert "review.speech" not in ctl.groups("review")
        assert "review.accessibility" not in ctl.groups("review")

        # Draw > Pen creates a line shape and Draw > Select clears object selection.
        app.toolbar.button("draw").click()
        pen_node = _find_ribbon_btn(app, "draw.drawing-tools", "Pen")
        pen_node.run()  # type: ignore[attr-defined]
        assert app._selected_object is not None
        select_node = _find_ribbon_btn(app, "draw.drawing-tools", "Select")
        select_node.run()  # type: ignore[attr-defined]
        assert app._selected_object is None

        # Insert > Cover Page inserts styled Title + page break creating >= 2 pages.
        app.toolbar.button("insert").click()
        cover_node = _find_ribbon_btn(app, "insert.pages", "Cover Page")
        cover_node.run()  # type: ignore[attr-defined]
        assert len(app.tree.pages) >= 2
        texts = ["".join(r.text for r in p.runs) for p in iter_paragraphs(app.runtime.doc)]
        assert any("Document Title" in t for t in texts)
    finally:
        reset_preference_store()
        app.destroy()


def test_wave3_ui_cm_ruler_default_and_unit_cycling() -> None:
    """Verify default ruler unit is cm and status bar cycles cm -> in -> mm -> pt."""
    reset_preference_store()
    assert _current_ruler_unit() == "cm"
    doc = DocumentBuilder.create().paragraph("Metric ruler").build()
    app = mount_editor(doc, ribbon=True)
    try:
        assert app.unit_item.text() == "cm"
        assert app.cycle_ruler_unit() == "in"
        assert app.unit_item.text() == "in"
        assert app.cycle_ruler_unit() == "mm"
        assert app.unit_item.text() == "mm"
        assert app.cycle_ruler_unit() == "pt"
        assert app.unit_item.text() == "pt"
        assert app.cycle_ruler_unit() == "cm"
        assert app.unit_item.text() == "cm"
    finally:
        reset_preference_store()
        app.destroy()


def test_wave3_ui_side_by_side_multipage_and_zoom_reset() -> None:
    """Verify Multiple Pages mode places two pages side by side cleanly."""
    reset_preference_store()
    doc = (
        DocumentBuilder.create()
        .paragraph("Page one content")
        .page_break()
        .paragraph("Page two content")
        .build()
    )
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        QApplication.processEvents()
        QApplication.processEvents()

        assert len(app.tree.pages) == 2
        geom_single = app.view.layer._geometry
        assert len(geom_single) == 2
        assert geom_single[1][1] > geom_single[0][1]

        app.apply_multiple_pages_zoom()
        QApplication.processEvents()
        assert app.view.layer.get_page_layout_mode() == "multiple"
        assert app.multi_page_btn.isChecked() is True
        geom_multi = app.view.layer._geometry
        assert geom_multi[0][1] == geom_multi[1][1]
        assert geom_multi[1][0] > geom_multi[0][0]

        app.set_page_layout_mode("single")
        QApplication.processEvents()
        assert app.view.layer.get_page_layout_mode() == "single"
        assert app.print_layout_btn.isChecked() is True
        assert app.view.layer._geometry[1][1] > app.view.layer._geometry[0][1]
    finally:
        reset_preference_store()
        app.destroy()


def test_wave3_ui_responsive_status_bar_and_mobile_layout_revert() -> None:
    """Verify mobile 384dp compacts status bar + reverts side-by-side layout safely."""
    reset_preference_store()
    doc = (
        DocumentBuilder.create()
        .paragraph("First page")
        .page_break()
        .paragraph("Second page")
        .build()
    )
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        QApplication.processEvents()
        app.apply_multiple_pages_zoom()
        assert app.view.layer.get_page_layout_mode() == "multiple"

        # Mobile 384dp compacts status controls and uses single-column reading flow.
        app.apply_responsive_layout(384, 780, platform_profile=ANDROID_PROFILE)
        assert app.unit_item.isHidden() is True
        assert app.multi_page_btn.isHidden() is True
        assert app.zoom_slider.isHidden() is True
        assert app.view.layer.get_page_layout_mode() == "single"

        # Returning to desktop restores controls and side-by-side preference.
        app.apply_responsive_layout(
            1360, 860, touch_sim=False, platform_profile=DESKTOP_PROFILE
        )
        assert app.unit_item.isHidden() is False
        assert app.multi_page_btn.isHidden() is False
        assert app.zoom_slider.isHidden() is False
        assert app.view.layer.get_page_layout_mode() == "multiple"
    finally:
        reset_preference_store()
        app.destroy()
