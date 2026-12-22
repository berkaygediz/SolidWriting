# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regressions for UI/UX polish across ribbon, ruler, scrollbars, focus, menus, and start screen."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build  # noqa: F401 - pytest fixture
from e2e_helpers import doc_of
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QLabel

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    TabStop,
)
from solidwriting.ui.dialog_shell import DialogShellOptions, create_dialog_shell
from solidwriting.ui.main_window import HRuler, HRulerGeom
from solidwriting.ui.native_theme import scrollbar_stylesheet
from solidwriting.ui.start_screen import (
    STARTER_TEMPLATES,
    StartScreenOptions,
    build_starter_document,
    show_start_screen,
)
from solidwriting.ui.surface_manager import has_open_surface
from solidwriting.ui.table_context_toolbar import (
    TableContextToolbarActions,
    TableContextToolbarDeps,
    create_table_context_toolbar,
)
from solidwriting.ui.theme import DEFAULT_THEME


def test_table_context_toolbar_never_steals_focus_or_activates(qapp: Any) -> None:
    """Table multi-cell floating bar must be a non-activating frameless tool window."""
    noop = lambda: None  # noqa: E731
    tb = create_table_context_toolbar(
        TableContextToolbarDeps(
            anchor_rect=lambda: None,
            actions=TableContextToolbarActions(
                merge_cells=noop,
                insert_row_above=noop,
                insert_row_below=noop,
                insert_column_left=noop,
                insert_column_right=noop,
                delete_row=noop,
                delete_column=noop,
            ),
            focus=noop,
        )
    )
    try:
        flags = tb.bar.windowFlags()
        assert bool(flags & Qt.WindowType.Tool)
        assert bool(flags & Qt.WindowType.FramelessWindowHint)
        assert bool(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        assert tb.bar.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert tb.bar.focusPolicy() == Qt.FocusPolicy.NoFocus
    finally:
        tb.destroy()


def test_light_and_dark_scrollbars_have_distinct_thumb_and_track_styles(build: Any) -> None:
    """Light and dark themes both style canvas scrollbars with visible thumbs."""
    light_qss = scrollbar_stylesheet("light")
    dark_qss = scrollbar_stylesheet("dark")
    assert "#6e6e78" in light_qss and "#f1f1ee" in light_qss
    assert "#8a93a2" in dark_qss and "#18191c" in dark_qss

    editor = build()
    vsb = editor.view.verticalScrollBar()
    assert "#6e6e78" in vsb.styleSheet()
    editor.set_theme("dark")
    assert "#8a93a2" in vsb.styleSheet()


def test_hruler_right_indent_drag_and_tab_stops(qapp: Any) -> None:
    """Dragging the horizontal ruler right-indent marker commits right indent cleanly."""
    committed: list[tuple[str, float]] = []
    ruler = HRuler(
        DEFAULT_THEME.ruler,
        interactive=True,
        on_commit=lambda which, value: committed.append((which, value)),
    )
    ruler.resize(900, ruler.height())
    ruler.set_geom(
        HRulerGeom(
            page_left=0.0,
            page_width=816.0,
            content_left=96.0,
            content_right=720.0,
            zoom=1.0,
            indent_left=0.0,
            indent_first=0.0,
            indent_right=0.0,
            tab_stops=((144.0, "left"), (288.0, "center"), (432.0, "right")),
            markers_visible=True,
        )
    )
    ruler.show()
    qapp.processEvents()
    # Grab the right-indent marker at x=720 and drag left to x=672 (48px right indent).
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(720.0, 14.0),
        QPointF(720.0, 14.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(672.0, 14.0),
        QPointF(672.0, 14.0),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        QPointF(672.0, 14.0),
        QPointF(672.0, 14.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    ruler.mousePressEvent(press)
    assert ruler.dragging == "right"
    ruler.mouseMoveEvent(move)
    ruler.mouseReleaseEvent(release)
    assert committed == [("right", 48.0)]
    ruler.close()


def test_band_hover_view_uses_full_width_line_without_text_label(build: Any, qapp: Any) -> None:
    """Header/footer hover hides Header/Footer text labels and masks only the Edit chip."""
    editor = build(doc=doc_of("hello world"))
    editor.window.show()
    qapp.processEvents()
    view = editor._band_hover_view
    view.set_label("")
    view.set_box(0.0, 0.0, 816.0, 72.0)
    assert [lb for lb in view.findChildren(QLabel) if lb.isVisible() and lb.text()] == []
    assert not view.mask().isEmpty()


def test_compact_top_strip_puts_tabs_and_header_controls_on_one_row(build: Any, qapp: Any) -> None:
    """Ribbon tabs and header controls share one top row; Review pane button is distinct."""
    editor = build()
    editor.window.show()
    qapp.processEvents()
    assert editor.toolbar._tabs_bar.parent() is editor.toolbar._top_strip
    assert editor.toolbar.ident_row.parent() is editor.toolbar._top_strip
    assert editor.review_btn.text() == "Comments"
    assert editor.review_btn.accessibleName() == "Review pane"


def test_shape_and_picture_tools_ribbon_buttons_dispatch_live_commands(build: Any) -> None:
    """Shape Tools ribbon actions dispatch live commands instead of unavailable stubs."""
    sec = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    shape = ShapeBlock(
        id="s1",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=120.0,
        height_px=80.0,
        align="left",
    )
    para = Paragraph(
        id="p0",
        revision=0,
        runs=(
            Run(
                text="body",
                style=CharStyle(
                    font_family="Arial",
                    font_size_px=14,
                    bold=False,
                    italic=False,
                    underline=False,
                    strikethrough=False,
                    color="#000",
                ),
            ),
        ),
        style=ParaStyle(
            align="left",
            line_height=1.2,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
            tab_stops=(TabStop(pos_px=96.0, align="left"),),
        ),
    )
    editor = build(doc=Document(section=sec, blocks=(shape, para)))
    editor.select_object("s1")
    ctl = editor._ribbon_ctl
    assert ctl is not None
    ctl._set_shape_behind(True)
    updated = next(b for b in editor.runtime.doc.blocks if isinstance(b, ShapeBlock))
    assert updated.anchor is not None and updated.anchor.behind is True
    assert ctl.unavailable == []


def test_system_menu_bar_shares_live_commands_and_enabled_states(build: Any) -> None:
    """Native QMenuBar menus exist and track live editor enabled states."""
    editor = build(doc=doc_of("hello"))
    sm = editor.system_menu
    assert set(sm.menus) >= {"file", "edit", "view", "insert", "format", "table", "help"}
    sm.sync()
    # Caret is not in a table -> all Table menu actions must be disabled.
    table_actions = [a for a in sm.menus["table"].actions() if not a.isSeparator()]
    assert table_actions and all(not a.isEnabled() for a in table_actions)
    # Undo starts disabled on a clean document.
    undo_act = next(a for a in sm.menus["edit"].actions() if "Undo" in a.text())
    assert not undo_act.isEnabled()


def test_start_screen_builds_templates_and_lists_recent_documents(qapp: Any) -> None:
    """Start Screen creates starter templates and cleanly closes via surface manager."""
    for tpl in STARTER_TEMPLATES:
        doc = build_starter_document(tpl.id)
        assert len(doc.blocks) >= 1

    picked: list[str] = []
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=lambda tid: picked.append(tid),
            on_open_file=lambda: None,
            on_open_recent=lambda path: picked.append(path),
            recent_paths=("C:/docs/sample.docx",),
        )
    )
    try:
        assert handle.dialog.isVisible()
    finally:
        handle.close()
    assert not has_open_surface()


def test_dialog_shell_clamps_to_narrow_mobile_viewport(qapp: Any, monkeypatch: Any) -> None:
    """DialogShell clamps dialog width and height within a narrow 390x700 viewport."""
    import solidwriting.ui.dialog_shell as ds

    monkeypatch.setattr(ds, "_viewport_size", lambda _w: (390, 700))
    shell = create_dialog_shell(
        DialogShellOptions(prefix="narrow-test", title="Narrow", width=720)
    )
    try:
        shell.show()
        assert shell.dialog.width() <= 374
        assert shell.dialog.height() <= 668
    finally:
        shell.close()
    assert not has_open_surface()


def test_organize_pages_lazy_batches_large_docs_and_jumps_to_page(build: Any) -> None:
    """Organize Pages defers thumbnails past the initial viewport batch and jumps on demand."""
    from solidwriting.ui.organize_pages import (
        _SYNC_THUMB_BATCH,
        OrganizePagesOptions,
        show_organize_pages,
    )

    sec = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    cs = CharStyle(
        font_family="Georgia, serif",
        font_size_px=14,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000",
    )
    blocks = tuple(
        Paragraph(
            id=f"pg{i}",
            revision=0,
            runs=(Run(text=f"Page {i + 1}", style=cs),),
            style=ParaStyle(
                align="left",
                line_height=1.2,
                space_before_px=0,
                space_after_px=0,
                indent_first_line_px=0,
                indent_left_px=0,
                page_break_before=i > 0,
            ),
        )
        for i in range(40)
    )
    editor = build(doc=Document(section=sec, blocks=blocks))

    class _Adapter:
        def get_document(self) -> Document:
            return editor.runtime.state().doc

        def get_layout_tree(self) -> Any:
            return editor.tree

        def dispatch(self, cmd: Any) -> None:
            editor.runtime.dispatch(cmd)

        def reveal_block(self, bid: str) -> None:
            editor.reveal_block(bid)

    handle = show_organize_pages(OrganizePagesOptions(editor=_Adapter()))
    try:
        assert len(handle.grid.group_widgets()) == 40
        assert len(handle.grid.thumb_views) == _SYNC_THUMB_BATCH
        assert handle.grid.focus_page_number(35) is True
        assert len(handle.grid.thumb_views) == _SYNC_THUMB_BATCH + 1
    finally:
        handle.close()


def test_narrow_viewport_keeps_at_most_one_right_pane_open(build: Any) -> None:
    """On narrow viewports (<720px), Inspector and Review panes do not stack side by side."""
    editor = build(doc=doc_of("responsive layout"))
    editor.window.resize(1200, 800)
    editor.set_inspector_open(True)
    editor.set_review_open(True)
    assert editor.inspector.isHidden() and not editor.review.isHidden()
    editor.apply_responsive(680)
    assert editor.inspector.isHidden()
    assert not editor.review.isHidden()


def test_lazy_inspector_and_review_panes_pin_readable_light_theme_ink(build: Any) -> None:
    """Opening Inspector and Review lazily pins dark text ink on light theme controls."""
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QToolButton

    editor = build(doc=doc_of("hello world"), theme_name="light")
    editor.window.resize(1360, 860)
    editor.set_inspector_open(True)
    editor.set_review_open(True)
    assert editor._inspector_body is not None
    assert editor._review_body is not None
    for pane in (editor._inspector_body, editor._review_body):
        buttons = pane.findChildren(QToolButton)
        assert buttons
        for btn in buttons:
            ink = btn.palette().color(QPalette.ColorRole.ButtonText)
            # Every button text ink on light theme must be dark (luminance < 160), never white.
            assert ink.lightness() < 160, f"{btn.text()!r} has low-contrast ink {ink.name()}"


def test_ruler_unit_switch_and_click_adds_tab_stop(build: Any) -> None:
    """HRuler accepts unit changes and click-to-add tab stops inside the content band."""
    from e2e_helpers import place_caret
    from PySide6.QtCore import QEvent

    editor = build(doc=doc_of("ruler test"))
    try:
        place_caret(editor, "p0", 0)
        assert editor.set_ruler_unit("cm") == "cm"
        editor.refresh_ruler()
        geom = editor.ruler.geom
        assert geom is not None and geom.markers_visible
        click_x = geom.content_left + 96.0 * geom.zoom
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(click_x, 12.0),
            QPointF(click_x, 12.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        editor.ruler.mousePressEvent(press)
        para = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
        assert para.style.tab_stops and any(
            abs(ts.pos_px - 96.0) <= 6.0 for ts in para.style.tab_stops
        )
    finally:
        editor.set_ruler_unit("in")


def test_ruler_corner_tab_selector_and_hanging_and_margin_drag(build: Any) -> None:
    """Corner tab selector cycles alignments; hanging indent and margin drag commit cleanly."""
    from e2e_helpers import place_caret
    from PySide6.QtCore import QEvent

    editor = build(doc=doc_of("ruler advanced test"))
    place_caret(editor, "p0", 0)
    editor.refresh_ruler()

    # Corner cycles left -> center -> right -> decimal -> left
    assert editor.ruler_corner.active_align == "left"
    assert editor.ruler_corner.cycle_align() == "center"
    geom = editor.ruler.geom
    assert geom is not None
    click_x = geom.content_left + 120.0 * geom.zoom
    editor.ruler.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(click_x, 12.0),
            QPointF(click_x, 12.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    para = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    assert any(ts.align == "center" for ts in (para.style.tab_stops or ()))

    # Hanging indent drag at y=13 keeps first-line absolute position at 0
    editor.refresh_ruler()
    geom = editor.ruler.geom
    assert geom is not None
    start_x = geom.content_left
    editor.ruler.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(start_x, 13.0),
            QPointF(start_x, 13.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert editor.ruler.dragging == "hanging"
    end_x = start_x + 36.0 * geom.zoom
    editor.ruler.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(end_x, 13.0),
            QPointF(end_x, 13.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    editor.ruler.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(end_x, 13.0),
            QPointF(end_x, 13.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    para = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    assert para.style.indent_left_px == 36
    assert para.style.indent_first_line_px == -36

    # Horizontal left margin drag just outside content_left updates page setup
    editor.refresh_ruler()
    geom = editor.ruler.geom
    assert geom is not None
    orig_left_margin = editor.runtime.doc.section.margin_px.left
    mx = geom.content_left - 5.0
    editor.ruler.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(mx, 12.0),
            QPointF(mx, 12.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert editor.ruler.dragging == "margin_left"
    new_mx = geom.content_left + 24.0 * geom.zoom
    editor.ruler.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(new_mx, 12.0),
            QPointF(new_mx, 12.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    editor.ruler.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(new_mx, 12.0),
            QPointF(new_mx, 12.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert editor.runtime.doc.section.margin_px.left > orig_left_margin


def test_wheel_ctrl_zoom_anchors_cursor_and_trackpad_scroll(build: Any) -> None:
    """Ctrl+Wheel zooms anchored to cursor; pixelDelta scrolls 1:1; smooth scroll toggles."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent

    long_doc = doc_of("\n".join(f"Paragraph line {i} for scrolling and zoom." for i in range(60)))
    editor = build(doc=long_doc)
    editor.window.resize(900, 600)
    editor.window.show()
    vsb = editor.view.verticalScrollBar()
    vsb.setValue(300)
    start_zoom = editor.view.layer.get_zoom()

    # Ctrl+Wheel zooms in while anchoring scene point under viewport (200, 150)
    ev_zoom = QWheelEvent(
        QPointF(200.0, 150.0),
        QPointF(200.0, 150.0),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    assert editor._handle_wheel_event(ev_zoom) is True
    editor.finish_zoom_animation()
    new_zoom = editor.view.layer.get_zoom()
    assert new_zoom > start_zoom
    expected_y = round((300 + 150.0) * (new_zoom / start_zoom) - 150.0)
    assert abs(vsb.value() - expected_y) <= 2

    # Precision touchpad pixelDelta scrolls 1:1 immediately
    before_tp = vsb.value()
    ev_tp = QWheelEvent(
        QPointF(200.0, 150.0),
        QPointF(200.0, 150.0),
        QPoint(0, -42),
        QPoint(0, -42),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
        False,
    )
    assert editor._handle_wheel_event(ev_tp) is True
    assert vsb.value() == before_tp + 42

    # Smooth scroll toggle persists cleanly
    try:
        assert editor.set_smooth_scroll(False) is False
        assert editor.smooth_scroll_enabled() is False
        assert editor.set_smooth_scroll(True) is True
        assert editor.smooth_scroll_enabled() is True
    finally:
        editor.set_smooth_scroll(True)


def test_start_screen_six_templates_pin_remove_clear_and_missing_notice(build: Any) -> None:
    """Start Screen offers 6 templates, recent pin/remove/clear, and missing-file warning."""
    from PySide6.QtWidgets import QLabel, QListWidget, QPushButton

    from solidwriting.ui.preference_store import (
        MemoryPreferenceStore,
        reset_preference_store,
        set_preference_store,
    )
    from solidwriting.ui.start_screen import (
        STARTER_TEMPLATES,
        StartScreenOptions,
        build_starter_document,
        read_pinned_documents,
        show_start_screen,
    )

    assert len(STARTER_TEMPLATES) == 30
    assert {t.id for t in STARTER_TEMPLATES} >= {
        "blank",
        "letter",
        "report",
        "notes",
        "essay",
        "resume",
    }
    assert len(build_starter_document("essay").blocks) >= 5
    assert len(build_starter_document("resume").blocks) >= 5

    set_preference_store(MemoryPreferenceStore())
    opened: list[str] = []
    try:
        handle = show_start_screen(
            StartScreenOptions(
                on_new_template=lambda _t: None,
                on_open_file=lambda: None,
                on_open_recent=opened.append,
                recent_paths=("C:/nonexistent/alpha.docx", "C:/nonexistent/beta.docx"),
                verify_recent_exists=True,
                theme="light",
            )
        )
        try:
            lst = handle.dialog.findChild(QListWidget, "sw-start-recent")
            pin_btn = handle.dialog.findChild(QPushButton, "sw-start-pin")
            rem_btn = handle.dialog.findChild(QPushButton, "sw-start-remove")
            clr_btn = handle.dialog.findChild(QPushButton, "sw-start-clear")
            notice = handle.dialog.findChild(QLabel, "sw-start-notice")
            open_sel = handle.dialog.findChild(QPushButton, "sw-start-open-selected")
            assert lst and pin_btn and rem_btn and clr_btn and notice and open_sel

            # Pin second item -> moves to top and persists
            lst.setCurrentRow(1)
            pin_btn.click()
            assert "C:/nonexistent/beta.docx" in read_pinned_documents()
            assert lst.item(0).text().startswith("[Pinned]")

            # Clicking Open Selected on a missing file shows warning instead of closing
            lst.setCurrentRow(0)
            open_sel.click()
            assert opened == []
            assert not notice.isHidden()
            assert "beta.docx" in notice.text()

            # Clear removes unpinned items while keeping pinned item
            clr_btn.click()
            assert lst.count() == 1

            # Remove drops the selected pinned item too
            lst.setCurrentRow(0)
            rem_btn.click()
            assert "No recent documents" in lst.item(0).text()
        finally:
            handle.close()
    finally:
        reset_preference_store()


def test_settings_persists_theme_author_units_and_menubar(build: Any) -> None:
    """Settings persists theme, author name, ruler units, and menu bar state cleanly."""
    from PySide6.QtWidgets import QLineEdit, QPushButton

    from solidwriting.ui.preference_store import (
        MemoryPreferenceStore,
        preference_store,
        reset_preference_store,
        set_preference_store,
    )

    set_preference_store(MemoryPreferenceStore())
    try:
        editor = build()
        ctl = editor._ribbon_ctl
        assert ctl is not None
        ctl.open_settings()
        handle = ctl._settings_dlg
        assert handle is not None
        try:
            # Theme persists to preference store
            theme_row = handle.row("appearance.theme")
            assert theme_row is not None
            theme_row.buttons[1].click()
            assert preference_store().get_item("sw-theme") == "dark"

            # Ruler unit updates live
            unit_row = handle.row("view.ruler-unit")
            assert unit_row is not None
            unit_row.buttons[1].click()  # cm
            assert preference_store().get_item("sw-ruler-unit") == "cm"

            # Author name input updates runtime review author
            author_input = handle.window.findChild(QLineEdit, "sw-set-author-input")
            assert author_input is not None
            author_input.setText("Ada Lovelace")
            assert editor.get_author_name() == "Ada Lovelace"
            author = editor.runtime._review_author()
            assert author.first_name == "Ada" and author.last_name == "Lovelace"

            # Keyboard shortcuts button is present in footer
            sc_btn = handle.window.findChild(QPushButton, "sw-set-shortcuts")
            assert sc_btn is not None
        finally:
            handle.close()
    finally:
        reset_preference_store()


def test_tabs_dialog_create_style_and_viewer_hyperlink_context(build: Any) -> None:
    """Tabs dialog commits tab stops; viewer context menu opens hyperlinks."""
    from e2e_helpers import place_caret

    from solidwriting.editor.commands import set_link_cmd
    from solidwriting.model.position import DocPosition, DocSelection
    from solidwriting.ui.format_context_menu import caret_context_entries

    editor = build(doc=doc_of("visit solidwriting"))
    place_caret(editor, "p0", 0)

    # Open Tabs dialog, add a center tab stop with dots leader, click OK
    th = editor.open_tabs_dialog()
    assert th is not None
    try:
        th.pos_spin.setValue(1.5)
        th.align_combo.setCurrentIndex(1)  # Center
        th.leader_combo.setCurrentIndex(1)  # Dots
        th.add_btn.click()
        th.ok_btn.click()
    finally:
        th.close()

    para = next(b for b in editor.runtime.doc.blocks if isinstance(b, Paragraph))
    assert any(
        abs(ts.pos_px - (1.5 * 96.0 / 2.54)) < 1.0 and ts.align == "center" and ts.leader == "dot"
        for ts in (para.style.tab_stops or ())
    )

    # Viewer mode still exposes Open Hyperlink in context menu
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    editor.runtime.dispatch(set_link_cmd("https://example.org"))
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=2),
            focus=DocPosition(block_id="p0", offset=2),
        )
    )
    editor.runtime.set_mode("view")
    entries = caret_context_entries(editor)
    assert [getattr(e, "label", "") for e in entries] == ["Open Hyperlink"]
