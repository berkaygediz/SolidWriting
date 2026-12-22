# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Start Screen / Backstage mobile UX, swipe scrolling and templates."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QWidget,
)

from solidwriting.ui import start_screen
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.start_screen import (
    STARTER_TEMPLATES,
    BackstageOptions,
    BackstageView,
    StartScreenOptions,
    SwipeGestureTracker,
    _TemplateCard,
    _TemplateSlider,
    fling_distance,
    fling_duration_ms,
    fling_target,
    read_pinned_documents,
    record_recent_document,
    show_start_screen,
)
from solidwriting.ui.ui_tokens import tokens_for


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


def _install_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    clock = [1000.0]
    monkeypatch.setattr(start_screen, "_now_ms", lambda: clock[0])
    return clock


def _backstage(**overrides: Any) -> BackstageView:
    opts: dict[str, Any] = {
        "theme": "light",
        "platform_profile": ANDROID_PROFILE,
        "on_back": lambda: None,
        "on_new_template": lambda _tid: None,
        "on_open_file": lambda: None,
        "on_open_recent": lambda _path: None,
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


def _press_drag_release(
    widget: QWidget,
    clock: list[float],
    *,
    start: QPoint,
    dx: int,
    dy: int,
    steps: int = 4,
    step_ms: float = 16.0,
) -> None:
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonPress,
        start,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
    )
    for step in range(1, steps + 1):
        clock[0] += step_ms
        local = QPoint(start.x() + round(dx * step / steps), start.y() + round(dy * step / steps))
        _send_mouse(
            widget,
            QEvent.Type.MouseMove,
            local,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
    clock[0] += step_ms
    end = QPoint(start.x() + dx, start.y() + dy)
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonRelease,
        end,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
    )


def _click_with_clock(widget: QWidget, clock: list[float], local: QPoint) -> None:
    clock[0] += 100.0
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonPress,
        local,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
    )
    clock[0] += 12.0
    _send_mouse(
        widget,
        QEvent.Type.MouseButtonRelease,
        local,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
    )


def test_start_screen_swipe_gesture_math_threshold_axis_and_fling() -> None:
    """Gesture tracker keeps taps under threshold, locks axis and computes fling coast."""
    horizontal = SwipeGestureTracker(horizontal=True, vertical=False)
    horizontal.begin(100.0, 100.0, 0.0)
    assert horizontal.move(94.0, 102.0, 16.0) is False
    assert horizontal.release(24.0) == (0.0, 0.0, False)

    horizontal.begin(100.0, 100.0, 100.0)
    assert horizontal.move(100.0, 140.0, 116.0) is True
    assert horizontal.axis is None
    assert horizontal.drag_offset(100.0, 140.0) == 0.0
    assert horizontal.release(132.0) == (0.0, 0.0, True)

    horizontal.begin(100.0, 100.0, 200.0)
    assert horizontal.move(80.0, 101.0, 216.0) is True
    assert horizontal.axis == "horizontal"
    assert horizontal.drag_offset(80.0, 101.0) == 20.0
    vx, vy, dragged = horizontal.release(232.0)
    assert dragged is True
    assert vx == pytest.approx(-20.0 / 16.0)
    assert vy == 0.0

    both = SwipeGestureTracker(horizontal=True, vertical=True)
    both.begin(0.0, 0.0, 0.0)
    assert both.move(4.0, 30.0, 16.0) is True
    assert both.axis == "vertical"
    assert both.drag_offset(4.0, 30.0) == -30.0

    idle = SwipeGestureTracker(horizontal=True, vertical=False)
    idle.begin(0.0, 0.0, 0.0)
    idle.move(-20.0, 0.0, 16.0)
    assert idle.release(200.0) == (0.0, 0.0, True)

    fast = SwipeGestureTracker(horizontal=True, vertical=False)
    fast.begin(0.0, 0.0, 0.0)
    fast.move(-1000.0, 0.0, 16.0)
    fast_vx, _fast_vy, fast_dragged = fast.release(20.0)
    assert fast_dragged is True
    assert fast_vx == pytest.approx(-3.5)

    assert fling_distance(0.5) == pytest.approx(0.5 * 16.0 / (1.0 - 0.945))
    assert fling_target(100, 0.5, 0, 1000) == 245
    assert fling_target(950, 0.5, 0, 1000) == 1000
    assert fling_target(50, -0.5, 0, 1000) == 0
    assert fling_duration_ms(0.5, 100.0) > 0
    assert fling_duration_ms(0.01, 10.0) == 0


def test_start_screen_template_slider_drag_is_kinetic_and_tap_safe(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dragging the template strip scrolls with momentum without activating a card."""
    clock = _install_clock(monkeypatch)
    picked: list[str] = []
    bs = _backstage(on_new_template=picked.append)
    try:
        bs.resize(360, 640)
        bs.show()
        _flush(qapp)
        slider = bs.findChild(_TemplateSlider, "sw-start-tpl-slider")
        assert slider is not None
        assert slider.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        hbar = slider.horizontalScrollBar()
        assert hbar.maximum() > 0
        card = slider.cards[0]
        assert card is not None
        center = card.rect().center()

        _send_mouse(
            card,
            QEvent.Type.MouseButtonPress,
            center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        for step in range(1, 5):
            clock[0] += 16.0
            local = QPoint(center.x() - step * 30, center.y())
            _send_mouse(
                card,
                QEvent.Type.MouseMove,
                local,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
            )
            assert card.isDown() is False
        dragged_value = hbar.value()
        assert dragged_value >= 100
        clock[0] += 16.0
        end_local = QPoint(center.x() - 120, center.y())
        _send_mouse(
            card,
            QEvent.Type.MouseButtonRelease,
            end_local,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
        _flush(qapp)
        assert picked == []
        release_value = hbar.value()
        assert release_value >= dragged_value
        slider.finish_scroll_animation()
        assert hbar.value() > release_value

        # Dragging away and back to the origin still must not tap-activate.
        hbar.setValue(0)
        _flush(qapp)
        _send_mouse(
            card,
            QEvent.Type.MouseButtonPress,
            center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
        )
        clock[0] += 16.0
        _send_mouse(
            card,
            QEvent.Type.MouseMove,
            QPoint(center.x() - 40, center.y()),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        clock[0] += 16.0
        _send_mouse(
            card,
            QEvent.Type.MouseMove,
            center,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
        )
        clock[0] += 16.0
        _send_mouse(
            card,
            QEvent.Type.MouseButtonRelease,
            center,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
        )
        _flush(qapp)
        assert picked == []
        assert card.isDown() is False

        # A clean tap still opens the template.
        _click_with_clock(card, clock, center)
        _flush(qapp)
        expected_id = card.objectName().removeprefix("sw-start-tpl-")
        assert picked == [expected_id]

        # Mouse wheel still scrolls horizontally on desktop and compact layouts.
        before = hbar.value()
        wheel = QWheelEvent(
            QPointF(40.0, 40.0),
            QPointF(slider.viewport().mapToGlobal(QPoint(40, 40))),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(slider.viewport(), wheel)
        _flush(qapp)
        slider.finish_scroll_animation()
        assert hbar.value() > before
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_template_catalog_all_30_search_handoff_and_resize(qapp: Any) -> None:
    """Home search reaches all 30 templates, hands off to New, and reflows cleanly."""
    bs = _backstage()
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        home_filter = bs.findChild(QLineEdit, "sw-start-tpl-filter")
        slider = bs.findChild(_TemplateSlider, "sw-start-tpl-slider")
        assert home_filter is not None and slider is not None
        assert bs.findChild(QLabel, "sw-start-template-count") is None
        assert len(slider.cards) == 10
        assert bs.findChild(QPushButton, "sw-start-more-templates") is not None
        all_btn = bs.findChild(QPushButton, "sw-start-all-templates")
        assert all_btn is not None and all_btn.text() == "All"

        # Searching on Home reaches templates outside the first 15.
        home_filter.setText("recipe")
        _flush(qapp)
        assert [card.objectName() for card in slider.cards] == ["sw-start-tpl-recipe_card"]

        all_btn.click()
        _flush(qapp)
        assert bs._active_page == "new"
        new_filter = bs.findChild(QLineEdit, "sw-new-tpl-filter")
        new_count = bs.findChild(QLabel, "sw-new-template-count")
        assert new_filter is not None and new_count is not None
        assert new_filter.text() == "recipe"
        assert new_count.text() == "1 / 30"

        new_filter.setText("")
        _flush(qapp)
        assert new_count.text() == "30"
        catalog_cards = [
            child
            for child in bs.findChildren(QWidget)
            if child.objectName().startswith("sw-new-tpl-")
            and child.objectName() != "sw-new-tpl-filter"
        ]
        assert {card.objectName() for card in catalog_cards} == {
            f"sw-new-tpl-{tpl.id}" for tpl in STARTER_TEMPLATES
        }

        # Filtering then resizing keeps visible cards contiguous (no grid holes).
        new_filter.setText("project")
        _flush(qapp)
        assert new_count.text() == "2 / 30"
        bs.resize(768, 1024)
        _flush(qapp)
        visible = [card for card in catalog_cards if not card.isHidden()]
        assert len(visible) == 2
        positions = {(card.geometry().x(), card.geometry().y()) for card in visible}
        assert len(positions) == 2
        bs.resize(360, 640)
        _flush(qapp)
        visible = [card for card in catalog_cards if not card.isHidden()]
        assert len(visible) == 2
        positions = {(card.geometry().x(), card.geometry().y()) for card in visible}
        assert len(positions) == 2

        new_filter.setText("zzzz-no-such-template")
        _flush(qapp)
        empty = bs.findChild(QLabel, "sw-new-template-empty")
        assert empty is not None and empty.isVisible()
        assert "zzzz-no-such-template" in empty.text()
        assert new_count.text() == "0 / 30"

        new_filter.setText("")
        _flush(qapp)
        home_filter_after = bs.findChild(QLineEdit, "sw-start-tpl-filter")
        assert home_filter_after is not None and home_filter_after.text() == ""
        assert len(slider.cards) == 10
        assert not empty.isVisible()
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_mobile_home_layout_fills_viewport_without_dead_scroll(qapp: Any) -> None:
    """Hidden tall pages do not inflate Home into a huge empty scroll region."""
    bs = _backstage()
    try:
        for width, height in ((360, 640), (390, 844)):
            bs.resize(width, height)
            bs.show()
            _flush(qapp)
            viewport = bs._scroll.viewport()
            home = bs._pages["home"]
            recent = home.findChild(QListWidget, "sw-start-recent")
            assert bs._stack.height() == viewport.height()
            assert home.height() == viewport.height()
            assert bs._scroll.verticalScrollBar().maximum() == 0
            assert recent is not None
            assert recent.height() >= recent.minimumHeight()
            assert recent.height() < home.height()
            assert recent.mapTo(home, recent.rect().bottomLeft()).y() >= home.height() - 30

        bs.resize(1280, 800)
        _flush(qapp)
        home = bs._pages["home"]
        recent = home.findChild(QListWidget, "sw-start-recent")
        viewport = bs._scroll.viewport()
        assert bs._stack.height() == viewport.height()
        assert viewport.height() > 0
        assert bs._compact_rail
        assert bs._scroll.verticalScrollBar().maximum() == 0
        assert recent is not None and recent.height() > 200

        bs.resize(360, 640)
        _flush(qapp)
        bs.select_page("new")
        _flush(qapp)
        strip = bs._new_tpl_strip
        assert strip is not None
        assert strip.horizontalScrollBar().maximum() > 0
        assert bs._scroll.verticalScrollBar().maximum() == 0
        assert bs.template_rows <= 3
        new_filter = bs.findChild(QLineEdit, "sw-new-tpl-filter")
        assert new_filter is not None
        new_filter.setText("resume")
        _flush(qapp)
        assert bs._scroll.verticalScrollBar().maximum() == 0
        assert [card.objectName() for card in strip.visible_cards] == [
            "sw-new-tpl-resume"
        ]
        assert bs._stack.height() == bs._scroll.viewport().height()
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_mobile_content_swipe_and_compact_rail_navigation(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catalog cards swipe-scroll vertically and the compact rail swipes to other pages."""
    clock = _install_clock(monkeypatch)
    picked: list[str] = []
    back_calls: list[bool] = []
    bs = _backstage(
        on_new_template=picked.append, on_back=lambda: back_calls.append(True)
    )
    try:
        bs.resize(360, 640)
        bs.show()
        _flush(qapp)
        assert bs._compact_rail is True
        bs.select_page("new")
        _flush(qapp)
        strip = bs._new_tpl_strip
        assert strip is not None
        hbar = strip.horizontalScrollBar()
        assert hbar.maximum() > 0
        first = bs.findChild(QWidget, "sw-new-tpl-blank")
        assert first is not None
        start = first.rect().center()
        _press_drag_release(strip.viewport(), clock, start=QPoint(220, 50), dx=-120, dy=0)
        _flush(qapp)
        assert hbar.value() >= 90
        assert first.isDown() is False
        assert picked == []
        release_value = hbar.value()
        strip.finish_scroll_animation()
        assert hbar.value() >= release_value

        hbar.setValue(0)
        _flush(qapp)
        _click_with_clock(first, clock, start)
        _flush(qapp)
        assert picked == ["blank"]

        rail = bs._rail_scroll
        rail_bar = rail.horizontalScrollBar()
        bs.select_page("home")
        _flush(qapp)
        assert rail_bar.maximum() > 0
        start_value = rail_bar.value()
        button = bs._nav_buttons["home"]
        _press_drag_release(button, clock, start=QPoint(20, 16), dx=-75, dy=0, steps=3)
        _flush(qapp)
        assert rail_bar.value() > start_value
        assert bs._active_page == "home"

        bs.select_page("export")
        _flush(qapp)
        assert bs._active_page == "export"
        export_btn = bs._nav_buttons["export"]
        pos = export_btn.mapTo(rail.viewport(), QPoint(0, 0))
        assert pos.x() >= 0
        assert pos.x() + export_btn.width() <= rail.viewport().width()

        visible_backs = [
            button
            for button in bs.findChildren(QPushButton, "sw-backstage-page-back")
            if button.isVisible()
        ]
        assert len(visible_backs) == 1
        back_calls.clear()
        visible_backs[0].click()
        _flush(qapp)
        assert back_calls == [True]
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_recent_actions_and_mobile_tap_open(
    qapp: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Recent actions track selection, open on mobile tap and swipe without opening."""
    clock = _install_clock(monkeypatch)
    for idx in range(16):
        target = tmp_path / f"doc{idx:02d}.docx"
        target.write_text("x", encoding="utf-8")
        record_recent_document(target)
    opened: list[str] = []
    bs = _backstage(platform_profile=DESKTOP_PROFILE, on_open_recent=opened.append)
    try:
        bs.resize(1280, 800)
        bs.show()
        _flush(qapp)
        recent = bs.findChild(QListWidget, "sw-start-recent")
        pin_btn = bs.findChild(QPushButton, "sw-start-pin")
        rem_btn = bs.findChild(QPushButton, "sw-start-remove")
        clr_btn = bs.findChild(QPushButton, "sw-start-clear")
        open_btn = bs.findChild(QPushButton, "sw-start-open-selected")
        assert recent and pin_btn and rem_btn and clr_btn and open_btn
        assert recent.count() == 16
        assert not open_btn.isEnabled()
        assert not pin_btn.isEnabled()
        assert not rem_btn.isEnabled()

        recent.setCurrentRow(0)
        _flush(qapp)
        assert open_btn.isEnabled() and pin_btn.isEnabled() and rem_btn.isEnabled()
        first_raw = recent.currentItem().data(Qt.ItemDataRole.UserRole)
        assert isinstance(first_raw, str)
        assert pin_btn.text() == "Pin"
        pin_btn.click()
        _flush(qapp)
        assert first_raw in read_pinned_documents()
        assert not open_btn.isEnabled()

        recent.setCurrentRow(0)
        _flush(qapp)
        pinned_item = recent.item(0)
        assert str(pinned_item.data(Qt.ItemDataRole.AccessibleTextRole)).startswith("[Pinned] ")
        assert pin_btn.text() == "Unpin"
        rect = recent.visualItemRect(pinned_item)
        QTest.mouseClick(
            recent.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            rect.center(),
        )
        _flush(qapp)
        assert opened == []
        open_btn.click()
        _flush(qapp)
        assert opened == [first_raw]

        missing = tmp_path / "missing.docx"
        missing.write_text("x", encoding="utf-8")
        record_recent_document(missing)
        missing.unlink()
        bs.select_page("home")
        _flush(qapp)
        recent = bs.findChild(QListWidget, "sw-start-recent")
        assert recent is not None
        missing_row = next(
            idx
            for idx in range(recent.count())
            if recent.item(idx).data(Qt.ItemDataRole.UserRole) == str(missing)
        )
        recent.setCurrentRow(missing_row)
        _flush(qapp)
        open_btn = bs.findChild(QPushButton, "sw-start-open-selected")
        assert open_btn is not None
        open_btn.click()
        _flush(qapp)
        notice = bs.findChild(QLabel, "sw-start-notice")
        assert notice is not None and notice.isVisible()
        assert "missing.docx" in notice.text()
        assert opened == [first_raw]

        clr_btn = bs.findChild(QPushButton, "sw-start-clear")
        assert clr_btn is not None
        clr_btn.click()
        _flush(qapp)
        recent = bs.findChild(QListWidget, "sw-start-recent")
        assert recent is not None and recent.count() == 1
        recent.setCurrentRow(0)
        _flush(qapp)
        rem_btn = bs.findChild(QPushButton, "sw-start-remove")
        assert rem_btn is not None
        rem_btn.click()
        _flush(qapp)
        assert read_pinned_documents() == ()

        # Mobile: single tap opens a recent file; swiping the list scrolls without opening.
        bs.close()
        bs.deleteLater()
        _flush(qapp)
        bs = _backstage(platform_profile=ANDROID_PROFILE, on_open_recent=opened.append)
        bs.resize(360, 640)
        bs.show()
        _flush(qapp)
        for idx in range(16):
            target = tmp_path / f"mobile{idx:02d}.docx"
            target.write_text("x", encoding="utf-8")
            record_recent_document(target)
        bs.select_page("home")
        _flush(qapp)
        recent = bs.findChild(QListWidget, "sw-start-recent")
        assert recent is not None
        assert recent.verticalScrollBar().maximum() > 50
        opened.clear()
        newest = recent.item(0)
        QTest.mouseClick(
            recent.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            recent.visualItemRect(newest).center(),
        )
        _flush(qapp)
        assert len(opened) == 1
        assert opened[0].endswith("mobile15.docx")

        opened.clear()
        vbar = recent.verticalScrollBar()
        vbar.setValue(0)
        viewport = recent.viewport()
        _press_drag_release(viewport, clock, start=QPoint(100, 100), dx=0, dy=-60)
        _flush(qapp)
        assert vbar.value() >= 45
        assert opened == []
        assert bs._recent_scroller is not None
        bs._recent_scroller.finish_animation()
        assert vbar.value() >= 45

        # Open page also opens on a compact single tap.
        bs.select_page("open")
        _flush(qapp)
        open_list = bs.findChild(QListWidget, "sw-backstage-open-list")
        assert open_list is not None and open_list.count() > 0
        opened.clear()
        QTest.mouseClick(
            open_list.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            open_list.visualItemRect(open_list.item(0)).center(),
        )
        _flush(qapp)
        assert len(opened) == 1
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_standalone_all_30_templates_search_and_narrow_fit(
    qapp: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Standalone Start Screen exposes all 30 templates, search, and fits narrow phones."""
    import solidwriting.ui.dialog_shell as dialog_shell

    viewport = [(1024, 768)]
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w: viewport[0])
    picked: list[str] = []
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=picked.append,
            on_open_file=lambda: None,
            on_open_recent=lambda _path: None,
            theme="light",
        )
    )
    try:
        _flush(qapp)
        dialog = handle.dialog
        slider = dialog.findChild(_TemplateSlider, "sw-start-tpl-slider")
        tpl_filter = dialog.findChild(QLineEdit, "sw-start-tpl-filter")
        assert slider is not None and tpl_filter is not None
        assert dialog.findChild(QLabel, "sw-start-template-count") is None
        assert {card.objectName() for card in slider.cards} == {
            f"sw-start-tpl-{tpl.id}" for tpl in STARTER_TEMPLATES
        }

        tpl_filter.setText("invoice")
        _flush(qapp)
        assert [card.objectName() for card in slider.cards] == ["sw-start-tpl-invoice"]

        tpl_filter.setText("zzzz-no-match")
        _flush(qapp)
        assert slider.cards == ()
        empty = dialog.findChild(QLabel, "sw-start-template-empty")
        assert empty is not None and empty.isVisible()

        tpl_filter.setText("")
        _flush(qapp)
        assert len(slider.cards) == 30
    finally:
        handle.close()
        _flush(qapp)

    viewport[0] = (390, 700)
    recent_file = tmp_path / "recent.docx"
    recent_file.write_text("x", encoding="utf-8")
    opened: list[str] = []
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=lambda _tid: None,
            on_open_file=lambda: None,
            on_open_recent=opened.append,
            recent_paths=(str(recent_file),),
            verify_recent_exists=True,
            theme="light",
        )
    )
    try:
        _flush(qapp)
        dialog = handle.dialog
        assert dialog.width() <= 374
        assert dialog.height() <= 628
        body_scroll = dialog.findChild(QScrollArea, "sw-start-scroll")
        assert body_scroll is not None
        assert body_scroll.horizontalScrollBar().maximum() == 0
        assert body_scroll.widget().width() <= body_scroll.viewport().width()
        slider = dialog.findChild(_TemplateSlider, "sw-start-tpl-slider")
        assert slider is not None
        assert slider.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        for name in (
            "sw-start-open",
            "sw-start-tpl-filter",
            "sw-start-filter",
            "sw-start-pin",
            "sw-start-remove",
            "sw-start-clear",
            "sw-start-recent",
            "sw-start-open-selected",
            "sw-start-close",
        ):
            child = dialog.findChild(QWidget, name)
            assert child is not None, name
            bottom_right = child.mapTo(dialog, child.rect().bottomRight())
            assert bottom_right.x() <= dialog.width(), name
            assert bottom_right.y() <= dialog.height(), name
        recent = dialog.findChild(QListWidget, "sw-start-recent")
        assert recent is not None and recent.count() == 1
        QTest.mouseClick(
            recent.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            recent.visualItemRect(recent.item(0)).center(),
        )
        _flush(qapp)
        assert opened == [str(recent_file)]
    finally:
        handle.close()
        _flush(qapp)

    clock = _install_clock(monkeypatch)
    picked.clear()
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=picked.append,
            on_open_file=lambda: None,
            on_open_recent=lambda _path: None,
            theme="light",
        )
    )
    try:
        _flush(qapp)
        dialog = handle.dialog
        slider = dialog.findChild(_TemplateSlider, "sw-start-tpl-slider")
        assert slider is not None
        card = slider.cards[0]
        expected_id = card.objectName().removeprefix("sw-start-tpl-")
        hbar = slider.horizontalScrollBar()
        start = card.rect().center()
        _press_drag_release(card, clock, start=start, dx=-100, dy=0)
        _flush(qapp)
        assert hbar.value() >= 90
        assert picked == []
        slider.finish_scroll_animation()
        assert hbar.value() >= 90
        _click_with_clock(card, clock, start)
        _flush(qapp)
        assert picked == [expected_id]
    finally:
        handle.close()
        _flush(qapp)


def test_start_screen_theme_tokens_keep_template_cards_readable(qapp: Any) -> None:
    """Dark and high-contrast themes use semantic tokens instead of hardcoded light colors."""
    bs = _backstage(theme="dark")
    try:
        bs.resize(360, 640)
        bs.show()
        _flush(qapp)
        card = bs.findChild(_TemplateCard, "sw-start-tpl-blank")
        cta = bs.findChild(QPushButton, "sw-start-more-templates")
        assert card is not None and cta is not None
        dark_tokens = tokens_for("dark")
        assert dark_tokens.surface_subtle in cta.styleSheet()
        assert dark_tokens.ink_primary in cta.styleSheet()
        assert dark_tokens.border_strong in cta.styleSheet()
        image = card.grab().toImage()
        border_pixel = image.pixelColor(82, 11)
        # SolidWriting dark border_strong (#8a93a2) antialiases to lightness 202.
        assert border_pixel.lightness() < 215

        bs.apply_theme("high_contrast")
        _flush(qapp)
        cta = bs.findChild(QPushButton, "sw-start-more-templates")
        card = bs.findChild(_TemplateCard, "sw-start-tpl-blank")
        tpl_filter = bs.findChild(QLineEdit, "sw-start-tpl-filter")
        assert cta is not None and card is not None and tpl_filter is not None
        hc_tokens = tokens_for("high_contrast")
        assert hc_tokens.surface_subtle in cta.styleSheet()
        assert hc_tokens.ink_primary in cta.styleSheet()
        assert hc_tokens.ink_primary in tpl_filter.styleSheet()
        image = card.grab().toImage()
        assert image.pixelColor(82, 11).lightness() > 180
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_start_screen_placeholder_tokens_clear_wcag_contrast_all_themes(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtGui import QPalette

    from solidwriting.ui.native_theme import THEME_NAMES, WCAG_AA_TEXT, contrast_ratio

    for theme in THEME_NAMES:
        bs = _backstage(theme=theme)
        try:
            bs.resize(360, 640)
            bs.show()
            _flush(qapp)
            expected = tokens_for(theme).placeholder_ink.lower()
            edits = [
                bs._filter_input,
                bs._open_filter,
                bs.findChild(QLineEdit, "sw-start-tpl-filter"),
                bs.findChild(QLineEdit, "sw-new-tpl-filter"),
            ]
            for edit in edits:
                assert edit is not None, theme
                palette = edit.palette()
                placeholder = palette.color(
                    QPalette.ColorRole.PlaceholderText
                ).name().lower()
                background = palette.color(QPalette.ColorRole.Base).name().lower()
                assert placeholder == expected, (theme, edit.objectName(), placeholder)
                assert contrast_ratio(placeholder, background) >= WCAG_AA_TEXT, (
                    theme,
                    edit.objectName(),
                    placeholder,
                    background,
                )
        finally:
            bs.close()
            bs.deleteLater()
            _flush(qapp)

    import solidwriting.ui.dialog_shell as dialog_shell

    monkeypatch.setattr(
        dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 390, 700)
    )
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (390, 700))
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=lambda _tid: None,
            on_open_file=lambda: None,
            on_open_recent=lambda _path: None,
            theme="dark",
        )
    )
    try:
        _flush(qapp)
        dark = tokens_for("dark")
        for name in ("sw-start-filter", "sw-start-tpl-filter"):
            edit = handle.dialog.findChild(QLineEdit, name)
            assert edit is not None
            palette = edit.palette()
            placeholder = palette.color(QPalette.ColorRole.PlaceholderText).name().lower()
            background = palette.color(QPalette.ColorRole.Base).name().lower()
            assert placeholder == dark.placeholder_ink.lower()
            assert contrast_ratio(placeholder, background) >= WCAG_AA_TEXT
    finally:
        handle.close()
        _flush(qapp)


def test_backstage_compact_rail_scroll_affordance_and_position(qapp: Any) -> None:
    bs = _backstage(build_options_page=lambda: QWidget())
    try:
        for width, height in ((360, 640), (390, 844)):
            bs.resize(width, height)
            bs.show()
            _flush(qapp)
            assert bs._compact_rail is True
            rail = bs._rail_scroll
            bar = rail.horizontalScrollBar()
            assert (
                rail.horizontalScrollBarPolicy()
                == Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            assert bar.maximum() > 0
            assert bar.isVisible()
            assert tokens_for("light").border_strong in bar.styleSheet()

            bar.setValue(bar.maximum())
            _flush(qapp)
            settings_pos = bs._settings_btn.mapTo(rail.viewport(), QPoint(0, 0))
            assert settings_pos.x() >= 0
            assert (
                settings_pos.x() + bs._settings_btn.width()
                <= rail.viewport().width() + 1
            )

            bs.select_page("export")
            _flush(qapp)
            export_btn = bs._nav_buttons["export"]
            export_pos = export_btn.mapTo(rail.viewport(), QPoint(0, 0))
            assert export_pos.x() >= 0
            assert export_pos.x() + export_btn.width() <= rail.viewport().width() + 1
            value_at_export = bar.value()
            assert 0 <= value_at_export <= bar.maximum()
            bs.select_page("export")
            _flush(qapp)
            assert bar.value() == value_at_export

            bs.select_page("options")
            _flush(qapp)
            assert bs._active_page == "options"
            options_pos = bs._settings_btn.mapTo(rail.viewport(), QPoint(0, 0))
            assert options_pos.x() >= 0
            assert (
                options_pos.x() + bs._settings_btn.width()
                <= rail.viewport().width() + 1
            )
            assert bar.value() > 0
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)


def test_backstage_phone_filter_row_and_export_cards_fit_width(qapp: Any) -> None:
    bs = _backstage(on_open_template_file=lambda _path: False)
    try:
        for width, height in ((360, 640), (390, 844)):
            bs.resize(width, height)
            bs.show()
            _flush(qapp)
            bs.select_page("new")
            _flush(qapp)
            new_page = bs._pages["new"]
            assert new_page.width() <= width + 1
            search = bs.findChild(QLineEdit, "sw-new-tpl-filter")
            browse = bs.findChild(QPushButton, "sw-backstage-browse-template")
            assert search is not None and browse is not None
            search_pos = search.mapTo(new_page, QPoint(0, 0))
            browse_pos = browse.mapTo(new_page, QPoint(0, 0))
            assert browse_pos.y() > search_pos.y()
            assert search_pos.x() >= 0
            assert search_pos.x() + search.width() <= new_page.width() + 1
            assert browse_pos.x() >= 0
            assert browse_pos.x() + browse.width() <= new_page.width() + 1

            bs.select_page("export")
            _flush(qapp)
            export_page = bs._pages["export"]
            assert export_page.width() <= width + 1
            for key in ("docx", "odt", "pdf"):
                button = bs.findChild(QPushButton, f"sw-backstage-export-format-{key}")
                assert button is not None
                pos = button.mapTo(export_page, QPoint(0, 0))
                assert pos.x() >= 0
                assert pos.x() + button.width() <= export_page.width() + 1
            for label in export_page.findChildren(QLabel):
                if not label.wordWrap():
                    continue
                pos = label.mapTo(export_page, QPoint(0, 0))
                assert pos.x() >= 0
                assert pos.x() + label.width() <= export_page.width() + 1
    finally:
        bs.close()
        bs.deleteLater()
        _flush(qapp)
