# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression coverage for Start Screen, Print, Manage Styles, and Organize Pages polish."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QFont, QPalette, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QLabel,
    QListWidget,
    QPushButton,
    QWidget,
)

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.lists import bullet_list_definition
from solidwriting.model.stylesheet import default_stylesheet
from solidwriting.ui.backstage_print import PrintPreview, _SheetDelegate
from solidwriting.ui.native_theme import THEME_NAMES, contrast_ratio, scrollbar_stylesheet
from solidwriting.ui.organize_pages import (
    HINT,
    OrganizePagesOptions,
    show_organize_pages,
)
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.start_screen import (
    BackstageOptions,
    BackstageView,
    _recent_location,
    _TemplateCard,
    clear_recent_documents,
    record_recent_document,
)
from solidwriting.ui.style_manager import (
    StyleManagerOptions,
    default_table_style,
    show_style_manager,
)
from solidwriting.ui.ui_tokens import tokens_for


def _flush(app: Any, times: int = 4) -> None:
    for _ in range(times):
        app.processEvents()


def _backstage(**overrides: Any) -> BackstageView:
    opts: dict[str, Any] = {
        "theme": "light",
        "platform_profile": DESKTOP_PROFILE,
        "on_back": lambda: None,
        "on_new_template": lambda _tid: None,
        "on_open_file": lambda: None,
        "on_open_recent": lambda _path: None,
    }
    opts.update(overrides)
    return BackstageView(BackstageOptions(**opts))


def _make_recents(tmp_path: Path) -> list[Path]:
    paths = []
    for name in ("Report Q4.docx", "Budget 2027.odt", "Notes.md"):
        path = tmp_path / name
        path.write_text("x", encoding="utf-8")
        record_recent_document(path)
        paths.append(path)
    return paths


# --- Start Screen ------------------------------------------------------------


def test_start_screen_recent_panel_and_actions_use_theme_tokens(
    qapp: Any, tmp_path: Path
) -> None:
    _make_recents(tmp_path)
    bs = _backstage()
    try:
        bs.resize(1200, 760)
        bs.show()
        _flush(qapp)
        t = tokens_for("light")
        panel = bs.findChild(QFrame, "sw-start-recent-panel")
        assert panel is not None
        assert t.surface_subtle in panel.styleSheet()
        assert t.border_subtle in panel.styleSheet()
        recent = bs.findChild(QListWidget, "sw-start-recent")
        assert recent is not None and recent.count() == 3
        item = recent.item(0)
        row = recent.itemWidget(item)
        assert row is not None and row.height() >= 48
        labels = row.findChildren(QLabel)
        name = next(label for label in labels if "Notes" in label.text())
        location = next(
            label for label in labels if label.objectName() != "sw-file-format-pill"
            and label.objectName() != "sw-file-pinned-pill" and label is not name
        )
        assert location.text() == _recent_location(str(tmp_path / "Notes.md"))
        assert "C:\\Users" not in location.text() or location.text().startswith("…")
        assert contrast_ratio(
            name.palette().color(QPalette.ColorRole.WindowText).name(), t.surface_card
        ) >= 4.5
        assert contrast_ratio(
            location.palette().color(QPalette.ColorRole.WindowText).name(), t.surface_card
        ) >= 4.5
        pill = next(label for label in labels if label.text() == "MD")
        assert contrast_ratio(
            pill.palette().color(QPalette.ColorRole.WindowText).name(),
            pill.palette().color(QPalette.ColorRole.Window).name(),
        ) >= 4.5
        pin = bs.findChild(QPushButton, "sw-start-pin")
        remove = bs.findChild(QPushButton, "sw-start-remove")
        clear = bs.findChild(QPushButton, "sw-start-clear")
        open_sel = bs.findChild(QPushButton, "sw-start-open-selected")
        for button in (pin, remove, clear, open_sel):
            assert button is not None
            assert button.minimumHeight() >= 30
            assert button.styleSheet() != ""
        assert t.border_strong in pin.styleSheet()
        assert t.accent_fill in open_sel.styleSheet()
        assert ":disabled" in pin.styleSheet()
        assert pin.isEnabled() is False and clear.isEnabled() is True
        assert open_sel.isEnabled() is False
        recent.setCurrentRow(0)
        _flush(qapp)
        assert pin.isEnabled() and remove.isEnabled() and open_sel.isEnabled()
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_rows_keep_readable_contrast_in_five_themes(
    qapp: Any, tmp_path: Path
) -> None:
    _make_recents(tmp_path)
    for theme in THEME_NAMES:
        bs = _backstage(theme=theme)
        try:
            bs.resize(1000, 720)
            bs.show()
            _flush(qapp)
            t = tokens_for(theme)
            recent = bs.findChild(QListWidget, "sw-start-recent")
            assert recent is not None and recent.count() == 3
            row = recent.itemWidget(recent.item(0))
            assert row is not None
            for label in row.findChildren(QLabel):
                ink = label.palette().color(QPalette.ColorRole.WindowText).name()
                ground = (
                    label.palette().color(QPalette.ColorRole.Window).name()
                    if label.objectName() in ("sw-file-format-pill", "sw-file-pinned-pill")
                    else t.surface_card
                )
                assert contrast_ratio(ink, ground) >= 4.5, (theme, label.text())
            panel = bs.findChild(QFrame, "sw-start-recent-panel")
            assert panel is not None and t.surface_subtle in panel.styleSheet()
        finally:
            bs.close()
            bs.deleteLater()
            _flush(qapp)


def test_template_grid_adapts_density_on_desktop_and_phones(qapp: Any) -> None:
    bs = _backstage()
    try:
        bs.resize(1200, 760)
        bs.show()
        _flush(qapp)
        bs.select_page("new")
        _flush(qapp)
        strip = bs._new_tpl_strip
        assert strip is not None
        assert bs.template_rows == 3
        cards = [card for card, _tpl in bs._new_tpl_cards]
        assert len(cards) == 30
        assert all(card.width() >= 260 for card in cards)
        rows = sorted({card.geometry().y() for card in cards})
        assert len(rows) <= 3
        assert strip.horizontalScrollBar().maximum() > 0
        last = cards[-1]
        strip.ensureWidgetVisible(last, 0, 0)
        _flush(qapp)
        pos = last.mapTo(strip.viewport(), QPoint(0, 0))
        assert pos.x() >= 0 and pos.x() + last.width() <= strip.viewport().width() + 2
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    mobile = _backstage(platform_profile=ANDROID_PROFILE)
    try:
        mobile.resize(390, 760)
        mobile.show()
        _flush(qapp)
        mobile.select_page("new")
        _flush(qapp)
        strip = mobile._new_tpl_strip
        assert strip is not None
        assert mobile.template_rows == 2
        cards = [card for card, _tpl in mobile._new_tpl_cards]
        first = cards[0]
        assert isinstance(first, _TemplateCard)
        assert first.width() >= 210
        assert first.height() <= 120
        assert len({card.geometry().y() for card in cards}) == 2
        assert strip.horizontalScrollBar().maximum() > 0
    finally:
        mobile.close()
        mobile.deleteLater()
        _flush(qapp)


def test_open_page_rows_have_single_labels_and_empty_states(
    qapp: Any, tmp_path: Path
) -> None:
    _make_recents(tmp_path)
    bs = _backstage()
    try:
        bs.resize(900, 700)
        bs.show()
        _flush(qapp)
        bs.select_page("open")
        _flush(qapp)
        assert bs._open_list is not None and bs._open_list.count() == 3
        row = bs._open_list.itemWidget(bs._open_list.item(0))
        assert row is not None
        labels = [label.text() for label in row.findChildren(QLabel)]
        assert labels.count("Notes.md") == 1
        assert "MD" in labels
        assert bs._open_btn is not None and bs._open_btn.isEnabled() is False
        bs._open_list.setCurrentRow(0)
        _flush(qapp)
        assert bs._open_btn.isEnabled() is True
        bs._open_filter.setText("no-such-file")
        _flush(qapp)
        assert bs._open_empty is not None and bs._open_empty.isVisible()
        assert bs._open_empty_title is not None
        assert bs._open_empty_title.text() == "No matches"
        clear_recent_documents()
        bs._open_filter.setText("")
        bs.select_page("open")
        _flush(qapp)
        assert bs._open_empty is not None and bs._open_empty.isVisible()
        assert bs._open_empty_title is not None
        assert bs._open_empty_title.text() == "No recent files yet"
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_document_info_tiles_reflow_and_drop_redundant_units(qapp: Any) -> None:
    info = {
        "title": "Quarterly Report",
        "pages": "16",
        "words": "7128 words",
        "chars": "48836 chars",
        "chars_no_spaces": "41520 chars",
        "blocks": "203",
        "tables": "4",
        "media": "3",
        "styles": "10",
        "location": "C:/docs/Quarterly Report.docx",
        "format": "DOCX",
        "size": "84 KB",
        "page_setup": '8.27" x 11.69"',
        "sections": "2 sections",
        "language": "English (US)",
        "author": "Ada Lovelace",
    }
    bs = _backstage(get_doc_info=lambda: info)
    try:
        bs.resize(1100, 760)
        bs.show()
        _flush(qapp)
        bs.select_page("info")
        _flush(qapp)
        assert bs._info_stat_columns == 1
        words = bs.findChild(QLabel, "sw-backstage-info-words")
        assert words is not None and words.text() == "7128"
        assert bs.findChild(QLabel, "sw-backstage-info-pages").text() == "16"  # type: ignore[union-attr]
        rows = bs.findChildren(QWidget, "sw-backstage-info-row")
        assert len(rows) == 8
        assert not bs.findChildren(QFrame, "sw-backstage-info-tile")
        assert all(row.height() <= 64 for row in rows)
        labels = [label.text() for label in bs._pages["info"].findChildren(QLabel)]
        assert "TITLE" not in labels
        assert "Live details for the open document." not in labels
        bs.resize(380, 760)
        _flush(qapp)
        assert bs._info_stat_columns == 1
        info["pages"] = "17"
        bs.on_layout_status_changed()
        assert bs.findChild(QLabel, "sw-backstage-info-pages").text() == "17"  # type: ignore[union-attr]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_export_page_lists_all_formats_and_wires_callbacks(qapp: Any) -> None:
    called: list[str] = []
    bs = _backstage(
        on_export_docx=lambda: called.append("docx"),
        on_export_odt=lambda: called.append("odt"),
        on_export_pdf=lambda: called.append("pdf"),
    )
    try:
        bs.resize(1000, 720)
        bs.show()
        _flush(qapp)
        bs.select_page("export")
        _flush(qapp)
        keys = ("docx", "docm", "odt", "ott", "fodt", "rtf", "md", "html", "txt", "pdf")
        for key in keys:
            button = bs.findChild(QPushButton, f"sw-backstage-export-format-{key}")
            assert button is not None, key
        docx_btn = bs.findChild(QPushButton, "sw-backstage-export-format-docx")
        assert docx_btn is not None and docx_btn.isChecked() is True
        docm_btn = bs.findChild(QPushButton, "sw-backstage-export-format-docm")
        assert docm_btn is not None and docm_btn.isEnabled() is False
        odt_btn = bs.findChild(QPushButton, "sw-backstage-export-format-odt")
        assert odt_btn is not None and odt_btn.isEnabled() is True
        save = bs.findChild(QPushButton, "sw-backstage-export-save")
        assert save is not None and save.text() == "Export"
        odt_btn.click()
        _flush(qapp)
        assert odt_btn.isChecked() is True
        save.click()
        assert called == ["odt"]
        for label in bs._pages["export"].findChildren(QLabel):
            if not label.wordWrap():
                continue
            pos = label.mapTo(bs._pages["export"], QPoint(0, 0))
            assert pos.x() >= 0
            assert pos.x() + label.width() <= bs._pages["export"].width() + 2
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    generic: list[str] = []
    bs = _backstage(on_export_format=generic.append)
    try:
        bs.resize(900, 700)
        bs.show()
        _flush(qapp)
        bs.select_page("export")
        _flush(qapp)
        for key in ("docm", "ott", "fodt", "rtf", "md", "html", "pdf"):
            button = bs.findChild(QPushButton, f"sw-backstage-export-format-{key}")
            assert button is not None and button.isEnabled(), key
        txt_btn = bs.findChild(QPushButton, "sw-backstage-export-format-txt")
        assert txt_btn is not None and txt_btn.isEnabled() is False
        html_btn = bs.findChild(QPushButton, "sw-backstage-export-format-html")
        assert html_btn is not None
        html_btn.click()
        _flush(qapp)
        bs.findChild(QPushButton, "sw-backstage-export-save").click()  # type: ignore[union-attr]
        assert generic == ["html"]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


# --- Print -------------------------------------------------------------------


def _print_pages() -> list[Any]:
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    style = CharStyle(
        font_family="Georgia, serif",
        font_size_px=14,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000",
    )
    para = ParaStyle(
        align="left",
        line_height=1.35,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
    )
    block = Paragraph(
        id="p",
        revision=0,
        runs=(Run(text="Print preview page", style=style),),
        style=para,
    )
    doc = Document(section=section, blocks=(block,))
    page = create_layout_engine().layout(doc).pages[0]
    return [page, page, page]


def test_print_preview_numbers_pages_top_left_and_exposes_zoom_controls(qapp: Any) -> None:
    pages = _print_pages()
    panel = PrintPreview(lambda: pages, lambda: True, theme="light")
    try:
        panel.resize(900, 720)
        panel.show()
        _flush(qapp)
        assert panel._model.rowCount() == 3
        index = panel._model.index(0)
        assert panel._model.data(index) == "1"
        assert panel._model.data(index, Qt.ItemDataRole.ToolTipRole) == "Page 1"
        assert panel._model.data(panel._model.index(1)) == "2"
        delegate = panel._delegate
        assert isinstance(delegate, _SheetDelegate)
        cell = panel._preview.rect()
        label_rect = delegate.label_rect(cell)
        image_rect = delegate.image_rect(cell, panel.sheet_size())
        label_rect.moveLeft(image_rect.x())
        assert label_rect.top() < image_rect.top()
        assert label_rect.bottom() < image_rect.top()
        assert image_rect.left() == label_rect.left()
        assert panel._preview.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOn
        assert panel._preview.verticalScrollBar().styleSheet() == scrollbar_stylesheet("light")
        assert panel._scroller is not None
        assert panel.zoom_out_btn.objectName() == "sw-print-zoom-out"
        assert panel.zoom_in_btn.objectName() == "sw-print-zoom-in"
        assert panel.zoom_fit_btn.objectName() == "sw-print-zoom-fit"

        panel.zoom.setValue(70)
        _flush(qapp)
        panel.zoom_in_btn.click()
        assert panel.zoom.value() == 80
        panel.zoom_out_btn.click()
        assert panel.zoom.value() == 70
        panel.zoom.setValue(100)
        _flush(qapp)
        wheel = QWheelEvent(
            QPointF(40.0, 40.0),
            QPointF(panel._preview.viewport().mapToGlobal(QPoint(40, 40))),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(panel._preview.viewport(), wheel)
        assert panel.zoom.value() == 110
        QTest.keyClick(panel, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
        assert panel.zoom.value() == 100
        QTest.keyClick(panel, Qt.Key.Key_Plus, Qt.KeyboardModifier.ControlModifier)
        assert panel.zoom.value() == 110
        QTest.keyClick(panel, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
        assert panel.zoom.value() == 100

        panel.fit_to_width()
        _flush(qapp)
        assert panel.sheet_size().width() <= panel._preview.viewport().width()
        assert panel._auto_fit is True

        panel._preview.verticalScrollBar().setValue(0)
        panel.zoom.setValue(110)
        _flush(qapp)
        scroll = QWheelEvent(
            QPointF(40.0, 40.0),
            QPointF(panel._preview.viewport().mapToGlobal(QPoint(40, 40))),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(panel._preview.viewport(), scroll)
        panel.finish_scroll_animation()
        assert panel._preview.verticalScrollBar().value() > 0

        panel.resize(380, 720)
        _flush(qapp)
        assert panel._root_layout.direction() == panel._root_layout.Direction.TopToBottom
        assert panel._preview.minimumHeight() >= 300
        panel.resize(900, 720)
        _flush(qapp)
        assert panel._root_layout.direction() == panel._root_layout.Direction.LeftToRight
    finally:
        panel.close()
        panel.deleteLater()
        _flush(qapp)


# --- Manage Styles -----------------------------------------------------------


class _NoopChild:
    def render(self, *args: Any, **kwargs: Any) -> None:
        del args, kwargs

    def destroy(self) -> None:
        pass


class _StyleEditor:
    def __init__(self) -> None:
        sheet = default_stylesheet()
        self.doc = Document(
            section=SectionProps(
                page_width_px=816,
                page_height_px=1056,
                margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
            ),
            blocks=(),
            stylesheet=sheet,
            lists={"list-1": bullet_list_definition("list-1", "\u2022")},
            table_styles={"CustomTable1": default_table_style("CustomTable1")},
        )
        self.child = _NoopChild()

    def get_document(self) -> Document:
        return self.doc

    def create_child(self) -> _NoopChild:
        return self.child

    def focus(self) -> None:
        pass

    def dispatch(self, cmd: Any) -> None:
        del cmd


def test_style_manager_cards_and_disabled_buttons_are_distinct_in_all_themes(qapp: Any) -> None:
    for theme in THEME_NAMES:
        handle = show_style_manager(
            StyleManagerOptions(editor=_StyleEditor(), theme=theme)  # type: ignore[arg-type]
        )
        try:
            _flush(qapp)
            t = tokens_for(theme)
            ctl = handle.ctl
            rail_ground = handle.widgets.list_host.palette().color(QPalette.ColorRole.Window).name()
            cards = list(ctl.rail)
            assert cards
            selected = [c for c in cards if c.widget.property("sel") is True]
            assert len(selected) == 1
            unselected = [c for c in cards if c.widget.property("sel") is not True]
            assert unselected
            assert (
                selected[0].widget.palette().color(QPalette.ColorRole.Window).name()
                != unselected[0].widget.palette().color(QPalette.ColorRole.Window).name()
            )
            for card in cards:
                ink = card.name_label.palette().color(QPalette.ColorRole.WindowText).name()
                ground = card.widget.palette().color(QPalette.ColorRole.Window).name()
                assert contrast_ratio(ink, ground) >= 4.5, (theme, card.id)
            selected_edge = selected[0].widget.palette().color(QPalette.ColorRole.Light).name()
            assert contrast_ratio(selected_edge, rail_ground) >= 3.0, theme
            headings = [
                lab
                for lab in handle.widgets.list_host.findChildren(QLabel)
                if lab.objectName() == "h4"
            ]
            assert len(headings) == 4
            for heading in headings:
                ink = heading.palette().color(QPalette.ColorRole.WindowText).name()
                assert contrast_ratio(ink, rail_ground) >= 4.5, theme
                assert heading.font().weight() >= QFont.Weight.Bold
            for button in (
                handle.widgets.new_btn,
                handle.widgets.del_btn,
                handle.widgets.merge_btn,
                handle.widgets.apply_btn,
                handle.widgets.close_btn,
            ):
                pal = button.palette()
                enabled_fg = pal.color(
                    QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText
                ).name()
                enabled_bg = pal.color(
                    QPalette.ColorGroup.Active, QPalette.ColorRole.Button
                ).name()
                assert contrast_ratio(enabled_fg, enabled_bg) >= 4.5, (theme, button.text())
                disabled_fg = pal.color(
                    QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText
                ).name()
                disabled_bg = pal.color(
                    QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button
                ).name()
                assert contrast_ratio(disabled_fg, disabled_bg) >= 4.5, (theme, button.text())
            assert (
                handle.widgets.new_btn.palette().color(QPalette.ColorRole.Button).name()
                != handle.widgets.del_btn.palette()
                .color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button)
                .name()
            )
            assert handle.widgets.del_btn.isEnabled() is False
            assert handle.widgets.new_btn.isEnabled() is True
            assert (
                handle.widgets.new_btn.palette().color(QPalette.ColorRole.Light).name()
                == t.border_strong
            )
        finally:
            handle.close()
            _flush(qapp)


# --- Organize Pages ----------------------------------------------------------


class _OrganizeEditor:
    def __init__(self) -> None:
        section = SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        )
        style = CharStyle(
            font_family="Georgia, serif",
            font_size_px=14,
            bold=False,
            italic=False,
            underline=False,
            strikethrough=False,
            color="#000",
        )
        para = ParaStyle(
            align="left",
            line_height=1.35,
            space_before_px=0,
            space_after_px=0,
            indent_first_line_px=0,
            indent_left_px=0,
        )
        blocks = (
            Paragraph(id="a", revision=0, runs=(Run(text="Alpha", style=style),), style=para),
            Paragraph(
                id="b",
                revision=0,
                runs=(Run(text="Beta", style=style),),
                style=replace(para, page_break_before=True),
            ),
            Paragraph(
                id="c",
                revision=0,
                runs=(Run(text="Gamma", style=style),),
                style=replace(para, page_break_before=True),
            ),
        )
        self.doc = Document(section=section, blocks=blocks)
        self.tree = create_layout_engine().layout(self.doc)

    def get_document(self) -> Document:
        return self.doc

    def get_layout_tree(self) -> Any:
        return self.tree

    def dispatch(self, cmd: Any) -> None:
        del cmd

    def reveal_block(self, block_id: str) -> None:
        del block_id


def test_organize_pages_uses_theme_tokens_and_visible_drag_handles(qapp: Any) -> None:
    for theme in THEME_NAMES:
        handle = show_organize_pages(
            OrganizePagesOptions(editor=_OrganizeEditor()), theme=theme
        )
        try:
            _flush(qapp)
            t = tokens_for(theme)
            assert handle.grid.palette().color(QPalette.ColorRole.Window).name() == t.surface_subtle
            group = handle.grid.group_widgets()[0]
            assert group.border_spec == f"1px solid {t.border_subtle}"
            grip = group.findChild(QLabel, "sw-orgpg-handle")
            assert grip is not None
            assert grip.toolTip() == "Drag to reorder"
            assert grip.text() == "\u22ee\u22ee"
            group.focusInEvent(
                QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason)
            )
            assert group.border_spec == f"2px solid {t.focus_ring}"
            assert handle.done.palette().color(QPalette.ColorRole.Button).name() == t.accent_fill
            assert handle.done.palette().color(QPalette.ColorRole.ButtonText).name() == t.accent_ink
            assert handle.marker.palette().color(QPalette.ColorRole.Window).name() == t.accent_fill
        finally:
            handle.close()
            _flush(qapp)
    assert "6b3fa0" not in Path("solidwriting/ui/organize_pages.py").read_text(encoding="utf-8")
    assert "f7f3fc" not in Path("solidwriting/ui/organize_pages.py").read_text(encoding="utf-8")
    assert len(HINT) <= 120


def test_owned_surface_copy_has_no_marketing_or_verbose_phrases() -> None:
    files = (
        "solidwriting/ui/start_screen.py",
        "solidwriting/ui/backstage_print.py",
        "solidwriting/ui/style_manager.py",
        "solidwriting/ui/organize_pages.py",
    )
    text = "\n".join(Path(name).read_text(encoding="utf-8") for name in files)
    banned = (
        "deterministic engine",
        "Live metadata, layout geometry, and element summary",
        "Choose a layout or filter by template name and purpose.",
        "Create a new document from a template or open an existing file.",
        "Open-standard OASIS OpenDocument Text format.",
        "Standard Office Open XML document for editing and collaboration.",
        "Linked pages (no break between them) move together.",
    )
    for phrase in banned:
        assert phrase not in text, phrase
