# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the 2.1.0 Start, Backstage and in-app About release work."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QWidget,
)

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx import write_docx
from solidwriting.ui.backstage_about import AboutPage, display_version
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.start_screen import (
    TEMPLATES_FOLDER_KEY,
    BackstageOptions,
    BackstageView,
    StartScreenOptions,
    _TemplateGridScroll,
    read_recent_documents,
    record_recent_document,
    resolve_templates_folder,
    show_start_screen,
    toggle_pin_document,
)
from solidwriting.ui.ui_tokens import tokens_for

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _memory_preferences() -> Any:
    set_preference_store(MemoryPreferenceStore())
    try:
        yield
    finally:
        reset_preference_store()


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
        "on_open_template_file": lambda _path: False,
    }
    opts.update(overrides)
    return BackstageView(BackstageOptions(**opts))


def _send_mouse(
    widget: QWidget,
    kind: QEvent.Type,
    local: QPoint,
    button: Qt.MouseButton,
    buttons: Qt.MouseButton,
) -> None:
    global_pos = widget.mapToGlobal(local)
    event = QMouseEvent(
        kind,
        QPointF(local),
        QPointF(global_pos),
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def _drag(widget: QWidget, start: QPoint, dx: int, dy: int, steps: int = 4) -> None:
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonPress,
        start,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
    )
    for step in range(1, steps + 1):
        point = QPoint(start.x() + round(dx * step / steps), start.y() + round(dy * step / steps))
        _send_mouse(
            widget,
            QEvent.Type.MouseMove,
            point,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
    end = QPoint(start.x() + dx, start.y() + dy)
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonRelease,
        end,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
    )


def _send_wheel(
    widget: QWidget,
    *,
    angle: QPoint | None = None,
    pixel: QPoint | None = None,
) -> None:
    event = QWheelEvent(
        QPointF(40.0, 40.0),
        QPointF(widget.mapToGlobal(QPoint(40, 40))),
        pixel if pixel is not None else QPoint(0, 0),
        angle if angle is not None else QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


def _make_recents(tmp_path: Path, count: int = 16) -> list[Path]:
    paths: list[Path] = []
    for index in range(count):
        path = tmp_path / f"recent{index:02d}.docx"
        path.write_text("x", encoding="utf-8")
        record_recent_document(path)
        paths.append(path)
    return paths


def _write_template(path: Path, text: str) -> Path:
    doc = DocumentBuilder.create().paragraph(text).build()
    path.write_bytes(write_docx(doc).bytes)
    return path


def test_release_home_labels_icons_and_standalone_controls(qapp: Any) -> None:
    bs = _backstage()
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        home = bs._pages["home"]
        assert bs.findChild(QLabel, "sw-start-template-count") is None
        open_btn = home.findChild(QPushButton, "sw-start-open")
        open_sel = home.findChild(QPushButton, "sw-start-open-selected")
        remove_btn = home.findChild(QPushButton, "sw-start-remove")
        clear_btn = home.findChild(QPushButton, "sw-start-clear")
        all_btn = home.findChild(QPushButton, "sw-start-all-templates")
        more_btn = home.findChild(QPushButton, "sw-start-more-templates")
        assert open_btn is not None and open_btn.text() == "Open"
        assert open_btn.toolTip() and open_btn.accessibleName()
        assert open_sel is not None and open_sel.text() == "Open"
        assert remove_btn is not None and remove_btn.text() == "Remove"
        assert clear_btn is not None and clear_btn.text() == "Clear"
        assert all_btn is not None and all_btn.text() == "All"
        assert more_btn is not None and more_btn.text() == "All"
        assert all_btn.toolTip() and all_btn.accessibleName()
        for button in (open_sel, remove_btn, clear_btn, all_btn, more_btn):
            assert button.icon().isNull(), button.objectName()
        for button in (open_sel, remove_btn, clear_btn):
            assert button.toolTip() and button.accessibleName()
        assert open_sel.isEnabled() is False
        assert remove_btn.isEnabled() is False
        assert clear_btn.isEnabled() is True

        all_btn.click()
        _flush(qapp)
        assert bs._active_page == "new"
        new_page = bs._pages["new"]
        browse = new_page.findChild(QPushButton, "sw-backstage-browse-template")
        assert browse is not None and browse.text() == "Open template"
        assert browse.toolTip() and browse.accessibleName()
        labels = [label.text() for label in new_page.findChildren(QLabel)]
        assert not any("Pick a layout or search by name." in text for text in labels)
        assert not any(
            "Open template file" in button.text()
            for button in new_page.findChildren(QPushButton)
        )
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=lambda _tid: None,
            on_open_file=lambda: None,
            on_open_recent=lambda _path: None,
            theme="light",
        )
    )
    try:
        _flush(qapp)
        dialog = handle.dialog
        assert dialog.findChild(QLabel, "sw-start-template-count") is None
        for name in ("sw-start-open", "sw-start-open-selected"):
            button = dialog.findChild(QPushButton, name)
            assert button is not None and button.text() == "Open"
        for name in ("sw-start-remove", "sw-start-clear", "sw-start-open-selected"):
            button = dialog.findChild(QPushButton, name)
            assert button is not None and button.icon().isNull()
    finally:
        handle.close()
        _flush(qapp)


def test_release_home_smooth_scroll_desktop_wheel_trackpad_and_touch(
    qapp: Any, tmp_path: Path
) -> None:
    _make_recents(tmp_path, 16)
    bs = _backstage()
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        recent = bs._recent_list
        assert recent is not None and recent.verticalScrollBar().maximum() > 40
        assert bs._recent_scroller is not None
        vbar = recent.verticalScrollBar()
        vbar.setValue(0)
        _send_wheel(recent.viewport(), angle=QPoint(0, -120))
        assert bs._recent_scroller._anim is not None
        bs._recent_scroller.finish_animation()
        assert vbar.value() > 0

        vbar.setValue(0)
        _send_wheel(recent.viewport(), angle=QPoint(0, 0), pixel=QPoint(0, -40))
        bs._recent_scroller.finish_animation()
        assert vbar.value() >= 40

        slider = bs._home_tpl_slider
        assert slider is not None
        hbar = slider.horizontalScrollBar()
        assert hbar.maximum() > 0
        hbar.setValue(0)
        _send_wheel(slider.viewport(), angle=QPoint(0, -120))
        slider.finish_scroll_animation()
        assert hbar.value() > 0
        hbar.setValue(0)
        _send_wheel(slider.viewport(), angle=QPoint(0, 0), pixel=QPoint(0, -40))
        slider.finish_scroll_animation()
        assert hbar.value() > 0
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    mobile = _backstage(platform_profile=ANDROID_PROFILE)
    try:
        mobile.resize(360, 640)
        mobile.show()
        _flush(qapp)
        recent = mobile._recent_list
        slider = mobile._home_tpl_slider
        assert recent is not None and slider is not None
        assert recent.verticalScrollBar().maximum() > 40
        vbar = recent.verticalScrollBar()
        vbar.setValue(0)
        _drag(recent.viewport(), QPoint(100, 120), 0, -70)
        assert vbar.value() > 0
        hbar = slider.horizontalScrollBar()
        hbar.setValue(0)
        _drag(slider.viewport(), QPoint(150, 60), -90, 0)
        assert hbar.value() > 0
    finally:
        mobile.close()
        mobile.deleteLater()
        _flush(qapp)


def test_release_templates_three_row_layout_all_reachable_and_clickable(qapp: Any) -> None:
    picked: list[str] = []
    bs = _backstage(on_new_template=picked.append)
    try:
        bs.resize(1200, 760)
        bs.show()
        _flush(qapp)
        bs.select_page("new")
        _flush(qapp)
        strip = bs._new_tpl_strip
        assert isinstance(strip, _TemplateGridScroll)
        assert bs.template_rows == 3
        assert len(bs._new_tpl_cards) == 30
        assert len(strip.cards) == 30
        rows = {card.geometry().y() for card in strip.cards}
        assert len(rows) <= 3
        assert strip.horizontalScrollBar().maximum() > 0
        assert all(card.isEnabled() for card in strip.cards)
        last_card, last_tpl = bs._new_tpl_cards[-1]
        strip.ensureWidgetVisible(last_card, 0, 0)
        _flush(qapp)
        pos = last_card.mapTo(strip.viewport(), QPoint(0, 0))
        assert pos.x() >= 0
        assert pos.x() + last_card.width() <= strip.viewport().width() + 2
        last_card.click()
        _flush(qapp)
        assert picked == [last_tpl.id]

        bs.resize(768, 1024)
        _flush(qapp)
        assert bs.template_rows == 2
        assert len({card.geometry().y() for card in strip.cards}) <= 2
        bs.resize(360, 640)
        _flush(qapp)
        assert bs.template_rows == 2
        assert len({card.geometry().y() for card in strip.cards}) == 2
        assert strip.horizontalScrollBar().maximum() > 0
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_release_templates_personal_folder_resolution_refresh_and_error(
    qapp: Any, tmp_path: Path
) -> None:
    folder = tmp_path / "templates"
    folder.mkdir()
    first = _write_template(folder / "Client_Letter.dotx", "Client letter template")
    preference_store().set_item(TEMPLATES_FOLDER_KEY, str(folder))
    assert resolve_templates_folder() == folder.resolve()
    opened: list[Path] = []
    bs = _backstage(on_open_template_file=lambda path: opened.append(path) or True)
    try:
        bs.resize(1200, 760)
        bs.show()
        _flush(qapp)
        bs.select_page("new")
        _flush(qapp)
        strip = bs._new_tpl_strip
        assert strip is not None
        folder_label = bs.findChild(QLabel, "sw-new-template-folder")
        assert folder_label is not None
        assert str(folder.resolve()) in folder_label.text()
        personal = [
            (card, tpl) for card, tpl in bs._new_tpl_cards if tpl.source == "personal"
        ]
        assert len(personal) == 1
        personal_card, personal_tpl = personal[0]
        assert personal_tpl.path == first.resolve()
        assert personal_card.objectName() == f"sw-new-tpl-{personal_tpl.id}"
        personal_title = bs.findChild(QLabel, "sw-new-template-personal-title")
        assert personal_title is not None and personal_title.text() == "My templates"
        personal_count = bs.findChild(QLabel, "sw-new-personal-count")
        assert personal_count is not None and personal_count.text() == "1"
        personal_strip = bs.findChild(QScrollArea, "sw-new-personal-template-scroll")
        assert isinstance(personal_strip, _TemplateGridScroll)
        assert personal_strip.isVisible() is True
        all_rows = {
            card.geometry().y()
            for card, tpl in bs._new_tpl_cards
            if tpl.source == "builtin" and card.isVisible()
        }
        assert len(all_rows) <= 3
        personal_card.click()
        _flush(qapp)
        assert opened == [first.resolve()]

        second = _write_template(folder / "Second_Template.dotx", "Second template")
        refresh = bs.findChild(QPushButton, "sw-new-template-refresh")
        assert refresh is not None
        refresh.click()
        _flush(qapp)
        personal = [tpl for _card, tpl in bs._new_tpl_cards if tpl.source == "personal"]
        assert {tpl.path for tpl in personal} == {first.resolve(), second.resolve()}
        assert len(bs._new_tpl_cards) == 32
        assert personal_count.text() == "2"

        missing = tmp_path / "missing-templates"
        preference_store().set_item(TEMPLATES_FOLDER_KEY, str(missing))
        refresh.click()
        _flush(qapp)
        assert folder_label.text().startswith("Templates folder:")
        assert "not found" in folder_label.text()
        assert str(missing) in folder_label.text()
        assert tokens_for("light").danger_ink in folder_label.palette().color(
            folder_label.foregroundRole()
        ).name()
        status = bs.findChild(QLabel, "sw-new-template-personal-status")
        assert status is not None and "not found" in status.text()
        assert len([tpl for _c, tpl in bs._new_tpl_cards if tpl.source == "builtin"]) == 30
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_release_open_page_parity_wording_failures_and_draft_separation(
    qapp: Any, tmp_path: Path
) -> None:
    paths = _make_recents(tmp_path, 3)
    missing = tmp_path / "gone.docx"
    missing.write_text("x", encoding="utf-8")
    record_recent_document(missing)
    missing.unlink()
    attempts: list[str] = []
    bs = _backstage(on_open_recent=lambda path: attempts.append(path) or False)
    try:
        bs.resize(1000, 720)
        bs.show()
        _flush(qapp)
        bs.select_page("open")
        _flush(qapp)
        open_page = bs._pages["open"]
        labels = [label.text() for label in open_page.findChildren(QLabel)]
        assert not any("Pick a recent file or browse your device." in text for text in labels)
        assert not any("Browse device" in text for text in labels)
        browse = open_page.findChild(QPushButton, "sw-backstage-browse")
        assert browse is not None and browse.text() == "Browse"
        panel = open_page.findChild(QFrame, "sw-backstage-open-panel")
        assert panel is not None
        light = tokens_for("light")
        assert light.surface_subtle in panel.styleSheet()
        assert light.border_subtle in panel.styleSheet()
        assert bs._open_list is not None and bs._open_list.count() == 4
        row = bs._open_list.itemWidget(bs._open_list.item(0))
        assert row is not None and row.height() >= 48
        row_labels = [label.text() for label in row.findChildren(QLabel)]
        assert any(label.endswith(".docx") for label in row_labels)
        assert "DOCX" in row_labels
        open_btn = bs.findChild(QPushButton, "sw-backstage-open-selected")
        assert open_btn is not None and open_btn.text() == "Open"
        assert open_btn.icon().isNull()
        assert open_btn.isEnabled() is False

        # Failed callbacks keep the page open and show the error inline.
        existing_row = next(
            index
            for index in range(bs._open_list.count())
            if bs._open_list.item(index).data(Qt.ItemDataRole.UserRole) == str(paths[-1])
        )
        bs._open_list.setCurrentRow(existing_row)
        _flush(qapp)
        assert open_btn.isEnabled() is True
        open_btn.click()
        _flush(qapp)
        assert bs._active_page == "open"
        notice = bs.findChild(QLabel, "sw-backstage-open-notice")
        assert notice is not None and notice.isVisible()
        assert "Could not open" in notice.text()
        assert attempts == [str(paths[-1])]

        # Missing files report inline too, without calling the opener.
        missing_row = next(
            index
            for index in range(bs._open_list.count())
            if bs._open_list.item(index).data(Qt.ItemDataRole.UserRole) == str(missing)
        )
        bs._open_list.setCurrentRow(missing_row)
        _flush(qapp)
        open_btn.click()
        _flush(qapp)
        assert notice.isVisible()
        assert "gone.docx" in notice.text()
        assert attempts == [str(paths[-1])]

        # Open remains recent-only: drafts with Restore/Discard live under Recover.
        buttons_text = [button.text() for button in open_page.findChildren(QPushButton)]
        assert "Restore" not in buttons_text
        assert "Discard" not in buttons_text
        assert not any("Restore" in text or "Discard" in text for text in labels)
        home = bs._pages["home"]
        clear_btn = home.findChild(QPushButton, "sw-start-clear")
        assert clear_btn is not None and "not deleted" in clear_btn.toolTip()
        assert paths
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_release_info_compact_rows_metadata_and_refresh(qapp: Any) -> None:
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
        page = bs._pages["info"]
        labels = [label.text() for label in page.findChildren(QLabel)]
        assert "Live details for the open document." not in labels
        assert "TITLE" not in labels
        assert not page.findChildren(QLineEdit)
        title = page.findChild(QLabel, "sw-backstage-info-title")
        assert title is not None and title.text() == "Quarterly Report"
        expected_values = {
            "pages": "16",
            "words": "7128",
            "chars": "48836",
            "chars_no_spaces": "41520",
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
        for key, expected in expected_values.items():
            label = page.findChild(QLabel, f"sw-backstage-info-{key}")
            assert label is not None and label.text() == expected, key
        location = page.findChild(QLabel, "sw-backstage-info-location")
        assert location is not None and location.toolTip() == expected_values["location"]
        rows = page.findChildren(QWidget, "sw-backstage-info-row")
        assert len(rows) == 8
        assert all(row.height() <= 64 for row in rows)
        assert bs._info_stat_columns == 1

        bs.resize(360, 640)
        _flush(qapp)
        assert bs._info_stat_columns == 1
        info["pages"] = "17"
        info["words"] = "42 words"
        bs.on_layout_status_changed()
        pages = page.findChild(QLabel, "sw-backstage-info-pages")
        words = page.findChild(QLabel, "sw-backstage-info-words")
        assert pages is not None and pages.text() == "17"
        assert words is not None and words.text() == "42"
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_release_export_vertical_cards_descriptions_and_no_save_icon(qapp: Any) -> None:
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
        page = bs._pages["export"]
        labels = [label.text() for label in page.findChildren(QLabel)]
        assert "Pick a format, then save a copy." not in labels
        save = page.findChild(QPushButton, "sw-backstage-export-save")
        assert save is not None and save.text() == "Export"
        assert save.icon().isNull()
        cards = [page.findChild(QFrame, f"sw-backstage-export-card-{key}") for key in (
            "docx", "docm", "odt", "ott", "fodt", "rtf", "md", "html", "txt", "pdf"
        )]
        assert all(card is not None for card in cards)
        card_frames = [card for card in cards if card is not None]
        xs = {card.geometry().x() for card in card_frames}
        assert len(xs) == 1
        ys = [card.geometry().y() for card in card_frames]
        assert ys == sorted(ys) and len(set(ys)) == len(ys)
        for key, card in zip(
            ("docx", "docm", "odt", "ott", "fodt", "rtf", "md", "html", "txt", "pdf"),
            card_frames,
            strict=True,
        ):
            desc = card.findChild(QLabel, f"sw-backstage-export-desc-{key}")
            button = card.findChild(QPushButton, f"sw-backstage-export-format-{key}")
            assert desc is not None and button is not None
            assert desc.parentWidget() is card
            assert desc.wordWrap() and desc.text().strip()
        txt_btn = page.findChild(QPushButton, "sw-backstage-export-format-txt")
        txt_desc = page.findChild(QLabel, "sw-backstage-export-desc-txt")
        assert txt_btn is not None and txt_btn.isEnabled() is False
        assert txt_desc is not None and "Not available in this build." in txt_desc.text()
        docx_desc = page.findChild(QLabel, "sw-backstage-export-desc-docx")
        pdf_desc = page.findChild(QLabel, "sw-backstage-export-desc-pdf")
        assert docx_desc is not None and "editing" in docx_desc.text().lower()
        assert pdf_desc is not None and "printing" in pdf_desc.text().lower()
        odt = page.findChild(QPushButton, "sw-backstage-export-format-odt")
        assert odt is not None
        odt.click()
        _flush(qapp)
        save.click()
        assert called == ["odt"]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    mobile = _backstage(on_export_pdf=lambda: None)
    try:
        mobile.resize(360, 640)
        mobile.show()
        _flush(qapp)
        mobile.select_page("export")
        _flush(qapp)
        page = mobile._pages["export"]
        cards = mobile._export_cards
        assert len(cards) == 10
        assert len({card.geometry().x() for card in cards}) == 1
        for card in cards:
            pos = card.mapTo(page, QPoint(0, 0))
            assert pos.x() >= 0
            assert pos.x() + card.width() <= page.width() + 1
    finally:
        mobile.close()
        mobile.deleteLater()
        _flush(qapp)


def test_release_about_in_app_desktop_and_mobile_navigation(qapp: Any) -> None:
    bs = _backstage(build_options_page=lambda: QWidget())
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        rail = bs._rail_scroll
        settings = bs._settings_btn
        about_btn = bs._about_btn
        assert about_btn.objectName() == "sw-backstage-nav-about"
        assert about_btn.text() == "About"
        settings_pos = settings.mapTo(rail.viewport(), QPoint(0, 0))
        about_pos = about_btn.mapTo(rail.viewport(), QPoint(0, 0))
        assert about_pos.y() >= settings_pos.y() + settings.height()
        assert about_pos.x() == settings_pos.x()
        about_btn.click()
        _flush(qapp)
        assert bs._active_page == "about"
        about = bs._about_page
        assert isinstance(about, AboutPage)
        assert not isinstance(about, QDialog)
        assert about.parentWidget() is bs._stack
        title = about.findChild(QLabel, "sw-backstage-about-title")
        assert title is not None and title.text() == "About"
        tabs = about.findChild(QTabWidget, "sw-backstage-about-tabs")
        assert tabs is not None and tabs.count() == 5
        tab_names = [tabs.tabText(index) for index in range(tabs.count())]
        assert tab_names == [
            "Overview",
            "Licenses",
            "Contributors",
            "User Guide",
            "Shortcuts",
        ]
        name_lbl = about.findChild(QLabel, "sw-backstage-about-name")
        version_lbl = about.findChild(QLabel, "sw-backstage-about-version")
        copyright_lbl = about.findChild(QLabel, "sw-backstage-about-copyright")
        license_btn = about.findChild(QPushButton, "sw-backstage-about-license")
        github_btn = about.findChild(QPushButton, "sw-backstage-about-github")
        issues_btn = about.findChild(QPushButton, "sw-backstage-about-issues")
        links_wrap = about.findChild(QWidget, "sw-backstage-about-links")
        assert name_lbl is not None and name_lbl.text() == "SolidWriting"
        assert version_lbl is not None
        assert (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip() in version_lbl.text()
        assert version_lbl.text() == display_version()
        assert copyright_lbl is not None
        assert copyright_lbl.text() == (
            "Copyright 2026 Berkay Gediz and SolidWriting contributors"
        )
        assert links_wrap is not None
        assert license_btn is not None and license_btn.text() == "Apache 2.0"
        assert license_btn.toolTip() == "https://www.apache.org/licenses/LICENSE-2.0"
        assert github_btn is not None and github_btn.text() == "GitHub"
        assert github_btn.toolTip() == "https://github.com/berkaygediz/SolidWriting"
        assert issues_btn is not None and issues_btn.text() == "Issues"
        assert issues_btn.toolTip() == "https://github.com/berkaygediz/SolidWriting/issues"

        legal_tab = tabs.widget(0)
        legal_view = legal_tab.findChild(QPlainTextEdit, "sw-backstage-about-license-text")
        assert legal_view is not None
        assert legal_view.minimumHeight() >= 240
        assert legal_view.maximumHeight() >= 480
        legal = legal_view.toPlainText()
        assert "Apache License" in legal
        assert "Copyright 2026 Berkay Gediz and SolidWriting contributors" in legal
        assert "Bootstrap Icons" in legal

        licenses_tab = tabs.widget(1)
        assert licenses_tab.findChild(QLabel, "sw-backstage-about-locales") is None
        licenses_text = "\n".join(
            label.text() for label in licenses_tab.findChildren(QLabel)
        )
        assert "Unicode Character Database 17.0.0" in licenses_text
        assert "Moby Hyphenator II" in licenses_text
        assert "Not bundled" in licenses_text
        assert "uharfbuzz" in licenses_text and "Apache-2.0" in licenses_text
        assert "Bundled fonts" in licenses_text and "OFL-1.1" in licenses_text

        contributors = about.findChild(QLabel, "sw-backstage-about-contributors")
        assert contributors is not None
        assert "Berkay Gediz" in contributors.text()
        assert "SolidWriting contributors" not in contributors.text()
        assert about.findChild(QLabel, "sw-backstage-about-models") is None
        assert about.findChild(QPushButton, "sw-backstage-about-back") is not None
        assert about.findChild(QPushButton, "sw-backstage-about-back").isVisible() is False
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    mobile = _backstage(platform_profile=ANDROID_PROFILE)
    try:
        mobile.resize(360, 640)
        mobile.show()
        _flush(qapp)
        mobile.select_page("about")
        _flush(qapp)
        about = mobile._about_page
        assert isinstance(about, AboutPage)
        tabs = about.findChild(QTabWidget, "sw-backstage-about-tabs")
        assert tabs is not None and tabs.tabBar().isHidden()
        strip = about.findChild(QScrollArea, "sw-backstage-about-tab-strip")
        assert strip is not None and strip.isVisible()
        buttons = about.findChildren(QPushButton, "sw-backstage-about-tab-btn")
        assert len(buttons) == 5
        assert all(button.height() >= 44 for button in buttons)
        back = about.findChild(QPushButton, "sw-backstage-about-back")
        assert back is not None and back.isVisible()
        outer = mobile._scroll
        assert outer.verticalScrollBar().maximum() > 0
        outer.verticalScrollBar().setValue(0)
        _send_wheel(outer.viewport(), angle=QPoint(0, -120))
        mobile._scroll_scroller.finish_animation()
        assert outer.verticalScrollBar().value() > 0
        if strip.horizontalScrollBar().maximum() > 0:
            strip.horizontalScrollBar().setValue(0)
            _send_wheel(strip.viewport(), angle=QPoint(0, -120))
            finish = getattr(strip, "_sw_kinetic_scroller", None)
            assert finish is not None
            finish.finish_animation()
            assert strip.horizontalScrollBar().value() > 0
        buttons[-1].click()
        _flush(qapp)
        assert tabs.currentIndex() == 4
        back.click()
        _flush(qapp)
        assert mobile._active_page == "home"
    finally:
        mobile.close()
        mobile.deleteLater()
        _flush(qapp)


def test_release_mobile_first_open_header_starts_left_with_logo_and_back(qapp: Any) -> None:
    for width, height in ((360, 640), (390, 844)):
        bs = _backstage(platform_profile=ANDROID_PROFILE)
        try:
            bs.resize(width, height)
            bs.show()
            _flush(qapp)
            assert bs._compact_rail is True
            rail = bs._rail_scroll
            bar = rail.horizontalScrollBar()
            assert bar.value() == 0
            viewport = rail.viewport()
            icon = bs._brand_icon
            back = bs._back_btn
            assert icon.isVisible() and not icon.pixmap().isNull()
            assert back.isVisible()
            assert bs._brand_title.isHidden()
            icon_pos = icon.mapTo(viewport, QPoint(0, 0))
            back_pos = back.mapTo(viewport, QPoint(0, 0))
            assert icon_pos.x() >= 0
            assert icon_pos.x() + icon.width() <= viewport.width()
            assert back_pos.x() >= icon_pos.x() + icon.width()
            assert back_pos.x() - (icon_pos.x() + icon.width()) <= 20
            assert back_pos.x() + back.width() <= viewport.width()
            assert bs._about_btn.isVisible()

            bs.select_page("about")
            _flush(qapp)
            assert bs._active_page == "about"
            assert bar.value() > 0
            about = bs._about_page
            assert isinstance(about, AboutPage)
            about._back_btn.click()
            _flush(qapp)
            assert bs._active_page == "home"
            assert bar.value() == 0
            icon_pos = icon.mapTo(viewport, QPoint(0, 0))
            assert icon_pos.x() >= 0
            assert icon_pos.x() + icon.width() <= viewport.width()
        finally:
            bs.close()
            bs.deleteLater()
            _flush(qapp)


def test_release_backstage_autosave_options_about_rail_alignment(qapp: Any) -> None:
    autosave = {"on": False}
    bs = _backstage(
        get_autosave=lambda: autosave["on"],
        set_autosave=lambda value: autosave.__setitem__("on", bool(value)),
    )
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        rail = bs._rail
        home = bs._nav_buttons["home"]
        settings = bs._settings_btn
        about = bs._about_btn
        switch = bs.findChild(QAbstractButton, "sw-qat-autosave")
        wrapper = bs._autosave_wrapper
        assert switch is not None and wrapper is not None
        for button in (home, settings, about):
            assert "text-align: center" in button.styleSheet()
            assert "padding-left: 10px" in button.styleSheet()
        settings_pos = settings.mapTo(rail, QPoint(0, 0))
        about_pos = about.mapTo(rail, QPoint(0, 0))
        home_pos = home.mapTo(rail, QPoint(0, 0))
        wrapper_pos = wrapper.mapTo(rail, QPoint(0, 0))
        switch_pos = switch.mapTo(rail, QPoint(0, 0))
        assert home_pos.x() == settings_pos.x() == about_pos.x() == wrapper_pos.x()
        assert home.width() == settings.width() == about.width() == wrapper.width()
        assert wrapper_pos.y() > home_pos.y()
        assert about_pos.y() >= settings_pos.y() + settings.height()
        # Switch sits horizontally centered inside the rail wrapper.
        left_gap = switch_pos.x() - wrapper_pos.x()
        right_gap = (wrapper_pos.x() + wrapper.width()) - (switch_pos.x() + switch.width())
        assert abs(left_gap - right_gap) <= 2
        assert bs._rail_layout.indexOf(about) == bs._rail_layout.indexOf(settings) + 1
        switch.click()
        assert autosave["on"] is True
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_release_backstage_navigation_save_save_as_close_order_callbacks_and_doc_state(
    qapp: Any,
) -> None:
    events: list[str] = []
    document_open = {"open": True}
    bs = _backstage(
        on_back=lambda: events.append("back"),
        on_save=lambda: events.append("save"),
        on_save_as=lambda: events.append("save-as"),
        on_close_document=lambda: events.append("close"),
        has_document=lambda: document_open["open"],
        build_print_page=lambda: QWidget(),
        build_recover_page=lambda: QWidget(),
    )
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        rail_layout = bs._rail_layout
        ordered_keys = (
            "home",
            "new",
            "open",
            "info",
            "recover",
            "save",
            "save-as",
            "print",
            "export",
            "close",
        )
        ordered_buttons = [bs._nav_buttons[key] for key in ordered_keys]
        positions = [rail_layout.indexOf(button) for button in ordered_buttons]
        assert all(index >= 0 for index in positions)
        assert positions == sorted(positions)
        assert rail_layout.indexOf(bs._settings_btn) > positions[-1]
        assert rail_layout.indexOf(bs._about_btn) > rail_layout.indexOf(bs._settings_btn)
        rail_texts = [
            button.text() for button in bs._rail.findChildren(QPushButton)
        ]
        assert not any(text in ("Discord", "Community", "Exit") for text in rail_texts)

        for key, label in (("save", "Save"), ("save-as", "Save As"), ("close", "Close")):
            button = bs._nav_buttons[key]
            assert button.objectName() == f"sw-backstage-nav-{key}"
            assert button.text() == label
            assert button.toolTip() and button.accessibleName()
            assert button.isCheckable() is False
        for key in ("save", "save-as", "close", "print", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is True, key

        bs._nav_buttons["save"].click()
        _flush(qapp)
        assert events == ["back", "save"]
        assert bs._active_page == "home"
        events.clear()
        bs._nav_buttons["save-as"].click()
        _flush(qapp)
        assert events == ["back", "save-as"]
        events.clear()
        bs._nav_buttons["close"].click()
        _flush(qapp)
        assert events == ["back", "close"]

        events.clear()
        document_open["open"] = False
        bs.select_page("home")
        _flush(qapp)
        for key in ("save", "save-as", "close", "print", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is False, key
        for key in ("home", "new", "open", "recover"):
            assert bs._nav_buttons[key].isEnabled() is True, key
        assert bs._settings_btn.isEnabled() and bs._about_btn.isEnabled()
        bs._nav_buttons["save"].click()
        bs._nav_buttons["save-as"].click()
        bs._nav_buttons["close"].click()
        assert events == []

        document_open["open"] = True
        bs.select_page("home")
        _flush(qapp)
        for key in ("save", "save-as", "close", "print", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is True, key
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    legacy = _backstage(
        build_print_page=lambda: QWidget(),
        build_recover_page=lambda: QWidget(),
    )
    try:
        for key in ("save", "save-as", "close"):
            assert legacy._nav_buttons[key].isEnabled() is False, key
        assert legacy._nav_buttons["print"].isEnabled() is True
        assert legacy._nav_buttons["export"].isEnabled() is True
        assert legacy._nav_buttons["info"].isEnabled() is True
    finally:
        legacy.close()
        legacy.deleteLater()
        _flush(qapp)


def test_release_backstage_escape_back_keys_and_print_enter_behavior(qapp: Any) -> None:
    back_calls: list[bool] = []
    print_calls: list[str] = []

    class _PrintPageStub(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.submit = QPushButton("Print", self)
            self.submit.setObjectName("sw-print-submit")
            self.submit.clicked.connect(lambda _c=False: print_calls.append("submit"))

    print_stub = _PrintPageStub()
    bs = _backstage(
        on_back=lambda: back_calls.append(True),
        build_print_page=lambda: print_stub,
        build_options_page=lambda: QWidget(),
        has_document=lambda: True,
    )
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        for page_key in ("about", "options", "open"):
            bs.select_page(page_key)
            _flush(qapp)
            QApplication.sendEvent(
                bs,
                QKeyEvent(
                    QEvent.Type.KeyPress,
                    Qt.Key.Key_Escape,
                    Qt.KeyboardModifier.NoModifier,
                ),
            )
            _flush(qapp)
        assert len(back_calls) == 3

        bs.select_page("about")
        _flush(qapp)
        QApplication.sendEvent(
            bs,
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Back, Qt.KeyboardModifier.NoModifier),
        )
        _flush(qapp)
        assert len(back_calls) == 4
        about = bs._about_page
        assert isinstance(about, AboutPage)
        about._tab_buttons[1].click()
        _flush(qapp)
        QTest.keyClick(about._tab_buttons[1], Qt.Key.Key_Escape)
        _flush(qapp)
        assert len(back_calls) == 5
        bs.select_page("about")
        _flush(qapp)
        about._back_btn.click()
        _flush(qapp)
        assert bs._active_page == "home"

        bs.select_page("print")
        _flush(qapp)
        QApplication.sendEvent(
            bs,
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Return,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        _flush(qapp)
        assert print_calls == ["submit"]

        QApplication.sendEvent(
            bs,
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Enter,
                Qt.KeyboardModifier.KeypadModifier,
            ),
        )
        _flush(qapp)
        assert print_calls == ["submit", "submit"]

        QApplication.sendEvent(
            bs,
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Return,
                Qt.KeyboardModifier.ControlModifier,
            ),
        )
        print_stub.submit.setEnabled(False)
        QApplication.sendEvent(
            bs,
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Return,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        _flush(qapp)
        assert print_calls == ["submit", "submit"]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_release_home_and_open_rows_share_metadata_tooltips_and_inline_actions(
    qapp: Any, tmp_path: Path
) -> None:
    import os
    import time

    current = tmp_path / "Current Plan.docx"
    current.write_text("x", encoding="utf-8")
    older = tmp_path / "Older Notes.odt"
    older.write_text("x", encoding="utf-8")
    old_stamp = time.time() - 5 * 86400
    os.utime(older, (old_stamp, old_stamp))
    record_recent_document(current)
    record_recent_document(older)
    toggle_pin_document(older)
    opened: list[str] = []
    bs = _backstage(on_open_recent=lambda path: opened.append(path) or False)
    try:
        bs.resize(1000, 720)
        bs.show()
        _flush(qapp)
        assert bs._recent_list is not None and bs._open_list is not None
        for list_widget in (bs._recent_list, bs._open_list):
            for expected_path, expected_format in (
                (str(current), "DOCX"),
                (str(older), "ODT"),
            ):
                index = next(
                    idx
                    for idx in range(list_widget.count())
                    if list_widget.item(idx).data(Qt.ItemDataRole.UserRole) == expected_path
                )
                item = list_widget.item(index)
                assert item.toolTip() == expected_path
                row = list_widget.itemWidget(item)
                assert row is not None and row.height() >= 44
                assert row.toolTip() == expected_path
                labels = row.findChildren(QLabel)
                texts = [label.text() for label in labels]
                assert expected_format in texts
                stamp = row.findChild(QLabel, "sw-file-timestamp")
                assert stamp is not None and stamp.text()
                assert re.fullmatch(r"\d{2}-\d{2}-\d{4}", stamp.text()) is not None
                # The location label keeps the human-friendly subtitle, not the raw path.
                name_text = current.name if expected_path == str(current) else older.name
                location = next(
                    label
                    for label in labels
                    if label.objectName()
                    not in ("sw-file-format-pill", "sw-file-pinned-pill", "sw-file-timestamp")
                    and label.text() != name_text
                )
                assert location.text()
                assert "\\" not in location.text() or location.text().startswith(("…", "~"))

        open_remove = bs.findChild(QPushButton, "sw-backstage-open-remove")
        open_clear = bs.findChild(QPushButton, "sw-backstage-open-clear")
        assert open_remove is not None and open_clear is not None
        assert open_remove.objectName() == "sw-backstage-open-remove"
        assert open_remove.text() == "Remove"
        assert open_clear.text() == "Clear"
        assert open_remove.toolTip() and open_remove.accessibleName()
        assert open_clear.toolTip() and open_clear.accessibleName()
        assert "not deleted" in open_remove.toolTip()
        assert "not deleted" in open_clear.toolTip()
        assert open_remove.isEnabled() is False
        assert open_clear.isEnabled() is True

        bs.select_page("open")
        _flush(qapp)
        assert bs._open_list is not None
        current_row = next(
            idx
            for idx in range(bs._open_list.count())
            if bs._open_list.item(idx).data(Qt.ItemDataRole.UserRole) == str(current)
        )
        bs._open_list.setCurrentRow(current_row)
        _flush(qapp)
        assert open_remove.isEnabled() is True
        open_remove.click()
        _flush(qapp)
        assert str(current) not in read_recent_documents()
        assert read_recent_documents() == (str(older),)
        assert bs._open_list.count() == 1
        open_clear.click()
        _flush(qapp)
        assert read_recent_documents() == (str(older),)
        assert bs._open_list.count() == 1
        assert bs._open_empty is not None and bs._open_empty.isHidden()
        bs.select_page("open")
        _flush(qapp)
        assert bs._open_list is not None
        bs._open_list.setCurrentRow(0)
        _flush(qapp)
        open_selected = bs.findChild(QPushButton, "sw-backstage-open-selected")
        assert open_selected is not None
        open_selected.click()
        _flush(qapp)
        notice = bs.findChild(QLabel, "sw-backstage-open-notice")
        assert notice is not None and notice.isVisible()
        assert "Could not open" in notice.text()
        assert opened == [str(older)]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)

    mobile = _backstage(platform_profile=ANDROID_PROFILE)
    try:
        mobile.resize(360, 640)
        mobile.show()
        _flush(qapp)
        mobile.select_page("open")
        _flush(qapp)
        for button_name in (
            "sw-start-pin",
            "sw-start-remove",
            "sw-start-clear",
            "sw-start-open-selected",
            "sw-backstage-open-remove",
            "sw-backstage-open-clear",
            "sw-backstage-open-selected",
        ):
            button = mobile.findChild(QPushButton, button_name)
            assert button is not None, button_name
            assert button.minimumHeight() >= 44, button_name
        open_list = mobile.findChild(QListWidget, "sw-backstage-open-list")
        assert open_list is not None and open_list.count() == 1
        row = open_list.itemWidget(open_list.item(0))
        assert row is not None and row.height() >= 44
    finally:
        mobile.close()
        mobile.deleteLater()
        _flush(qapp)


def test_recent_timestamp_formats_numeric_dd_mm_yyyy(tmp_path: Path) -> None:
    import os
    from datetime import datetime

    from solidwriting.ui.start_screen import _recent_timestamp

    sample = tmp_path / "dated.docx"
    sample.write_bytes(b"data")
    target_dt = datetime(2025, 3, 9, 14, 30, 0)
    os.utime(sample, (target_dt.timestamp(), target_dt.timestamp()))
    assert _recent_timestamp(str(sample)) == "09-03-2025"
    assert _recent_timestamp("content://com.android.providers/doc/1") == ""
    assert _recent_timestamp(str(tmp_path / "missing.docx")) == ""


def test_start_template_sections_separate_builtin_and_my_templates_with_2_mobile_3_desktop_rows(
    qapp: Any, tmp_path: Path
) -> None:
    folder = tmp_path / "my_tpls"
    folder.mkdir()
    _write_template(folder / "Custom_One.dotx", "Custom template one")
    preference_store().set_item(TEMPLATES_FOLDER_KEY, str(folder))
    bs = _backstage(on_open_template_file=lambda _p: True)
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        bs.select_page("new")
        _flush(qapp)

        builtin_title = bs.findChild(QLabel, "sw-new-template-builtin-title")
        builtin_count = bs.findChild(QLabel, "sw-new-template-count")
        personal_title = bs.findChild(QLabel, "sw-new-template-personal-title")
        personal_count = bs.findChild(QLabel, "sw-new-personal-count")
        personal_strip = bs.findChild(QScrollArea, "sw-new-personal-template-scroll")
        builtin_strip = bs.findChild(QScrollArea, "sw-new-template-scroll")
        assert builtin_title is not None and builtin_title.text() == "Built-in templates"
        assert builtin_count is not None and builtin_count.text() == "30"
        assert personal_title is not None and personal_title.text() == "My templates"
        assert personal_count is not None and personal_count.text() == "1"
        assert isinstance(builtin_strip, _TemplateGridScroll)
        assert isinstance(personal_strip, _TemplateGridScroll)
        assert bs.findChild(QFrame, "sw-new-template-personal-separator") is None
        assert bs.template_rows == 3
        assert builtin_strip._rows == 3
        assert personal_strip._rows == 3
        all_texts = [lbl.text() for lbl in bs._pages["new"].findChildren(QLabel)]
        assert "Personal templates" not in all_texts
        assert "1 personal template" not in all_texts

        bs.resize(360, 640)
        _flush(qapp)
        assert bs.template_rows == 2
        assert builtin_strip._rows == 2
        assert personal_strip._rows == 2
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_export_row_click_anywhere_selects_format_and_single_export_button(
    qapp: Any,
) -> None:
    called: list[str] = []
    bs = _backstage(
        on_export_docx=lambda: called.append("docx"),
        on_export_odt=lambda: called.append("odt"),
        on_export_pdf=lambda: called.append("pdf"),
    )
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)

        # Info statistics stack in a single column on desktop just like File details.
        bs.select_page("info")
        _flush(qapp)
        assert bs._info_stat_columns == 1
        assert len({row.geometry().x() for row in bs._info_stat_rows}) == 1
        ys = [row.geometry().y() for row in bs._info_stat_rows]
        assert ys == sorted(ys) and len(set(ys)) == len(ys)

        # Clicking anywhere on an Export row selects that format; one Export button triggers it.
        bs.select_page("export")
        _flush(qapp)
        pdf_card = bs.findChild(QFrame, "sw-backstage-export-card-pdf")
        pdf_btn = bs.findChild(QPushButton, "sw-backstage-export-format-pdf")
        export_btn = bs.findChild(QPushButton, "sw-backstage-export-save")
        assert pdf_card is not None and pdf_btn is not None and export_btn is not None
        assert export_btn.text() == "Export"
        assert pdf_btn.isChecked() is False
        QTest.mouseClick(pdf_card, Qt.MouseButton.LeftButton)
        _flush(qapp)
        assert pdf_btn.isChecked() is True
        export_btn.click()
        assert called == ["pdf"]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_no_document_startup_and_close_document_lifecycle(qapp: Any) -> None:
    from e2e_helpers import mount_editor

    editor = mount_editor(DocumentBuilder.create().build(), ribbon=True)
    try:
        editor.window.resize(1200, 760)
        editor.window.show()
        editor.enter_no_document_state()
        bs = editor.open_start_screen(page="home").dialog
        _flush(qapp)

        assert editor.has_open_document() is False
        for key in ("save", "save-as", "close", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is False, key
        for key in ("home", "new", "open"):
            assert bs._nav_buttons[key].isEnabled() is True, key

        editor.close_start_screen()
        _flush(qapp)
        assert editor.root_stack.currentWidget() is bs
        assert editor.has_open_document() is False

        from solidwriting.ui.start_screen import STARTER_TEMPLATES

        bs._trigger_template(STARTER_TEMPLATES[0])
        _flush(qapp)
        assert editor.has_open_document() is True
        assert editor.root_stack.currentWidget() is editor.editor_shell

        editor.close_document()
        _flush(qapp)
        assert editor.has_open_document() is False
        assert editor.root_stack.currentWidget() is bs
        assert bs._active_page == "home"
        assert bs._nav_buttons["save"].isEnabled() is False
    finally:
        editor.destroy()


def test_open_file_from_start_screen_reveals_editor_and_syncs_document_actions(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Browse from the Start Screen stays put on cancel and reveals the opened document."""
    from e2e_helpers import mount_editor, wait_for_open
    from PySide6.QtWidgets import QFileDialog

    docx = REPO_ROOT / "tools" / "fixtures" / "docx" / "00_real_word_basic.docx"
    answers = [("", ""), (str(docx), "")]

    def fake_open(*_args: Any, **_kwargs: Any) -> tuple[str, str]:
        return answers.pop(0)

    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(fake_open))
    editor = mount_editor(DocumentBuilder.create().build(), ribbon=True)
    try:
        editor.window.resize(1200, 760)
        editor.window.show()
        editor.enter_no_document_state()
        bs = editor.open_start_screen(page="open").dialog
        _flush(qapp)

        assert editor.has_open_document() is False
        for key in ("save", "save-as", "close", "print", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is False, key

        browse = bs._pages["open"].findChild(QPushButton, "sw-backstage-browse")
        assert browse is not None

        # Cancelling the picker leaves the user on the Open page with no document.
        browse.click()
        _flush(qapp)
        assert editor.root_stack.currentWidget() is bs
        assert bs._active_page == "open"
        assert editor.has_open_document() is False

        # Choosing a file opens it, closes the Start Screen and enables document actions.
        browse.click()
        assert wait_for_open(editor, qapp)
        _flush(qapp)
        assert editor.has_open_document() is True
        assert editor.root_stack.currentWidget() is editor.editor_shell
        assert editor._start_screen is None
        assert editor.window.windowTitle() == "00_real_word_basic - SolidWriting"
        assert editor._save_path == docx
        for key in ("save", "save-as", "close", "print", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is True, key

        # Re-entering the Start Screen keeps the opened document's actions enabled.
        bs = editor.open_start_screen(page="home").dialog
        _flush(qapp)
        for key in ("save", "save-as", "close", "print", "export", "info"):
            assert bs._nav_buttons[key].isEnabled() is True, key
        editor.close_start_screen()
        _flush(qapp)
    finally:
        editor.destroy()
        editor.window.hide()


def test_about_contributors_virtualized_search_and_attribution_only(qapp: Any) -> None:
    from PySide6.QtWidgets import QListView

    about = AboutPage(theme="light")
    try:
        about.resize(900, 720)
        about.show()
        _flush(qapp)

        legal_view = about.findChild(QPlainTextEdit, "sw-backstage-about-license-text")
        assert legal_view is not None
        assert legal_view.minimumHeight() >= 240
        assert legal_view.maximumHeight() >= 480
        assert legal_view.isReadOnly() is True
        flags = legal_view.textInteractionFlags()
        assert bool(flags & Qt.TextInteractionFlag.TextSelectableByMouse)

        search = about.findChild(QLineEdit, "sw-backstage-about-contributors-search")
        list_view = about.findChild(QListView, "sw-backstage-about-contributors-list")
        assert search is not None and list_view is not None
        assert list_view.uniformItemSizes() is True
        model = list_view.model()
        assert model is not None
        all_items = [model.index(i, 0).data() for i in range(model.rowCount())]
        assert all_items == ["Berkay Gediz"]

        search.setText("Gediz")
        _flush(qapp)
        assert model.rowCount() == 1
        assert model.index(0, 0).data() == "Berkay Gediz"

        search.setText("nobody-xyz")
        _flush(qapp)
        assert model.rowCount() == 0
    finally:
        about.close()
        about.deleteLater()
        _flush(qapp)


def test_recover_rows_use_dd_mm_yyyy_and_recent_design_language(
    qapp: Any, tmp_path: Path
) -> None:
    from solidwriting.model.recovery import RecoveryStore
    from solidwriting.ui.backstage_recover import RecoverPage

    store = RecoveryStore(tmp_path / "recovery")
    store.save(
        f"{1:032x}",
        "Notes",
        DocumentBuilder.create().paragraph("Draft body text").build(),
        {},
    )
    page = RecoverPage(store, lambda _draft_id: None, theme="light")
    try:
        page.resize(800, 600)
        page.show()
        page.refresh()
        _flush(qapp)

        assert page.list.count() == 1
        item = page.list.item(0)
        assert item is not None
        date_text = str(item.data(Qt.ItemDataRole.UserRole + 2) or "")
        assert re.fullmatch(r"\d{2}-\d{2}-\d{4} \d{2}:\d{2}", date_text) is not None
        assert item.data(Qt.ItemDataRole.UserRole + 4) == "DRAFT"
        from PySide6.QtWidgets import QStyleOptionViewItem

        hint = page._draft_delegate.sizeHint(
            QStyleOptionViewItem(), page.list.model().index(0, 0)
        )
        assert hint.height() >= 44
    finally:
        page.close()
        page.deleteLater()
        _flush(qapp)


def test_bookmarks_toggle_opens_and_closes_and_inspector_review_are_mutually_exclusive(
    qapp: Any,
) -> None:
    """View > Bookmarks toggles closed on second click; Inspector and Review exclude each other."""
    from solidwriting.ui.main_window import mount_editor

    doc = DocumentBuilder.create().paragraph("Bookmark and sidebar check").build()
    editor = mount_editor(doc, ribbon=True)
    try:
        editor.window.resize(1280, 760)
        editor.window.show()
        _flush(qapp)

        editor.toggle_bookmarks()
        _flush(qapp)
        assert editor.outline_open() is True
        assert editor._navigator is not None
        assert editor._navigator._nav == "marks"

        editor.toggle_bookmarks()
        _flush(qapp)
        assert editor.outline_open() is False

        editor.set_inspector_open(True)
        _flush(qapp)
        assert not editor.inspector.isHidden()
        assert editor.review.isHidden()

        editor.set_review_open(True)
        _flush(qapp)
        assert not editor.review.isHidden()
        assert editor.inspector.isHidden()
    finally:
        editor.destroy()


def test_zoom_wider_than_viewport_keeps_page_left_edge_reachable(
    qapp: Any,
) -> None:
    """Zooming wider than a phone viewport anchors page at x>=0 so panning reaches both edges."""
    from solidwriting.ui.main_window import mount_editor

    doc = DocumentBuilder.create().paragraph("Mobile zoom panning check").build()
    editor = mount_editor(doc, ribbon=True)
    try:
        editor.window.resize(400, 720)
        editor.window.show()
        _flush(qapp)
        editor.set_zoom(2.0)
        _flush(qapp)
        left0, _top0, width0, _height0 = editor.view.layer.page_geometry(0)
        assert left0 >= 0.0
        assert width0 > editor.view.viewport().width() / 2.0
        hbar = editor.view.horizontalScrollBar()
        assert hbar.maximum() > 0
        hbar.setValue(0)
        assert hbar.value() == 0
        hbar.setValue(hbar.maximum())
        assert hbar.value() == hbar.maximum()
    finally:
        editor.destroy()


def test_new_template_grid_left_aligns_single_card(qapp: Any) -> None:
    """A single card in the template grid stays anchored on the left, never centered."""
    from solidwriting.ui.start_screen import StarterTemplate

    grid = _TemplateGridScroll(theme="light")
    try:
        grid.set_templates(
            (StarterTemplate(id="only", title="Only Template", description="One card."),),
            on_template=lambda _t: None,
        )
        grid.apply_filter("")
        grid.reflow(rows=3, card_width=232, compact=False)
        grid.resize(900, 360)
        grid.show()
        _flush(qapp)
        cards = grid.cards_with_templates
        assert len(cards) == 1
        assert cards[0][0].x() <= 24
    finally:
        grid.close()


def test_mobile_ribbon_combobox_opens_popup_on_tap_without_scroll_swallow(
    qapp: Any,
) -> None:
    """Tapping mobile ribbon combos opens their popups while swiping still scrolls."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QEventPoint, QInputDevice, QPointingDevice, QTouchEvent
    from PySide6.QtWidgets import QAbstractItemView

    from solidwriting.ui.main_window import mount_editor

    doc = DocumentBuilder.create().paragraph("Mobile combo tap check").build()
    editor = mount_editor(doc, ribbon=True)
    device = QPointingDevice(
        "touch",
        1,
        QInputDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QInputDevice.Capability.Position,
        10,
        0,
    )

    def _touch(
        target: QWidget, kind: QEvent.Type, gpos: QPointF, state: QEventPoint.State
    ) -> None:
        point = QEventPoint(1, state, gpos, gpos)
        event = QTouchEvent(kind, device, Qt.KeyboardModifier.NoModifier, [point])
        qapp.sendEvent(target, event)

    try:
        editor.set_platform_profile("android")
        editor.window.resize(412, 860)
        editor.window.show()
        _flush(qapp)

        font_combo = editor._ribbon_ctl.items_by_id["home.font.font-family"].widget
        size_combo = editor._ribbon_ctl.items_by_id["home.font.font-size"].widget
        assert size_combo.width() >= 76
        assert font_combo.view().verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
        assert size_combo.view().verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
        opt = font_combo.view().model().index(0, 0)
        assert font_combo.view().sizeHintForIndex(opt).height() >= 40

        font_edit = font_combo.lineEdit()
        size_edit = size_combo.lineEdit()
        assert font_edit is not None and size_edit is not None
        viewport = editor.toolbar._bodies_scroll.viewport()
        assert viewport is not None

        # Clean touch tap on Font family lineEdit opens the popup.
        font_pt = QPointF(font_edit.mapToGlobal(QPoint(10, 12)))
        _touch(viewport, QEvent.Type.TouchBegin, font_pt, QEventPoint.State.Pressed)
        _touch(viewport, QEvent.Type.TouchEnd, font_pt, QEventPoint.State.Released)
        _flush(qapp)
        assert font_combo.view().isVisible() is True
        font_combo.hidePopup()
        _flush(qapp)

        # Clean touch tap on Font family dropdown arrow opens the popup.
        arrow_pt = QPointF(
            font_combo.mapToGlobal(QPoint(font_combo.width() - 6, font_combo.height() // 2))
        )
        _touch(viewport, QEvent.Type.TouchBegin, arrow_pt, QEventPoint.State.Pressed)
        _touch(viewport, QEvent.Type.TouchEnd, arrow_pt, QEventPoint.State.Released)
        _flush(qapp)
        assert font_combo.view().isVisible() is True
        font_combo.hidePopup()
        _flush(qapp)

        # Clean touch tap on Font size lineEdit opens the popup.
        size_pt = QPointF(size_edit.mapToGlobal(QPoint(10, 12)))
        _touch(viewport, QEvent.Type.TouchBegin, size_pt, QEventPoint.State.Pressed)
        _touch(viewport, QEvent.Type.TouchEnd, size_pt, QEventPoint.State.Released)
        _flush(qapp)
        assert size_combo.view().isVisible() is True
        size_combo.hidePopup()
        _flush(qapp)

        # Synthesized mouse click on editable combo body on mobile also opens popup.
        from PySide6.QtGui import QMouseEvent

        rel_pt = QPointF(10, 12)
        g_pt = QPointF(font_edit.mapToGlobal(rel_pt.toPoint()))
        qapp.sendEvent(
            font_edit,
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                rel_pt,
                g_pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        _flush(qapp)
        assert font_combo.view().isVisible() is True
        font_combo.hidePopup()
        _flush(qapp)

        # Horizontal drag starting on Font family scrolls the ribbon without opening popup.
        hbar = editor.toolbar._bodies_scroll.horizontalScrollBar()
        assert hbar.maximum() > 0
        before_h = hbar.value()
        drag_start = QPointF(font_edit.mapToGlobal(QPoint(40, 12)))
        drag_end = QPointF(font_edit.mapToGlobal(QPoint(-30, 12)))
        _touch(viewport, QEvent.Type.TouchBegin, drag_start, QEventPoint.State.Pressed)
        _touch(viewport, QEvent.Type.TouchUpdate, drag_end, QEventPoint.State.Updated)
        _touch(viewport, QEvent.Type.TouchEnd, drag_end, QEventPoint.State.Released)
        _flush(qapp)
        assert font_combo.view().isVisible() is False
        assert hbar.value() > before_h

        # Desktop restores compact size combo width.
        editor.set_platform_profile("desktop")
        _flush(qapp)
        assert size_combo.width() == 54
    finally:
        editor.destroy()


def test_backstage_open_recent_item_handles_none_and_single_double_click(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Double-clicking a recent item fires once and tolerates None items without crashing."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    monkeypatch.setenv("SOLIDWRITING_CONFIG_DIR", str(tmp_path / "cfg"))
    doc_path = tmp_path / "memo.docx"
    doc_path.write_bytes(b"placeholder")
    record_recent_document(str(doc_path))

    opened: list[str] = []

    def _open_and_refresh(path: str) -> bool:
        opened.append(path)
        bs._populate_recents()
        return True

    bs = _backstage(on_open_recent=_open_and_refresh)
    try:
        bs.resize(1100, 720)
        bs.show()
        _flush(qapp)

        # Direct None calls are clean no-ops.
        bs._open_recent_item(None)
        bs._on_recent_item_clicked(None)

        assert bs._recent_list is not None
        assert bs._recent_list.count() == 1
        item = bs._recent_list.item(0)
        assert item is not None
        pt = QPointF(bs._recent_list.visualItemRect(item).center())
        g_pt = QPointF(bs._recent_list.viewport().mapToGlobal(pt.toPoint()))
        for ev_type, buttons in (
            (QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
            (QEvent.Type.MouseButtonDblClick, Qt.MouseButton.LeftButton),
            (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton),
        ):
            ev = QMouseEvent(
                ev_type,
                pt,
                g_pt,
                Qt.MouseButton.LeftButton,
                buttons,
                Qt.KeyboardModifier.NoModifier,
            )
            qapp.sendEvent(bs._recent_list.viewport(), ev)
        _flush(qapp)
        assert opened == [str(doc_path)]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)