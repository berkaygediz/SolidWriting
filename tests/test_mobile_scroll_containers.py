# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for mobile scroll containers: ribbon, About/Backstage pages,
dialogs and overlay panels must follow touch drag, wheel and scrollbars."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEventPoint, QPointingDevice, QTouchEvent, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QTextBrowser,
    QToolButton,
    QWidget,
)

from solidwriting.model.document import CharStyle
from solidwriting.ui import dialog_shell, mobile_sheet
from solidwriting.ui.mobile_sheet import finish_touch_scroll
from solidwriting.ui.platform_profile import ANDROID_PROFILE
from solidwriting.ui.scroll_kinetics import KineticScrollController

_DEVICE: QPointingDevice | None = None


@pytest.fixture(autouse=True)
def _android_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run this file's dialogs through the Android/mobile platform profile."""
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")


def _touch_device() -> QPointingDevice:
    global _DEVICE
    if _DEVICE is None:
        _DEVICE = QPointingDevice(
            "sw-mobile-scroll-test",
            2,
            QPointingDevice.DeviceType.TouchScreen,
            QPointingDevice.PointerType.Finger,
            QPointingDevice.Capability.Position,
            10,
            3,
        )
    return _DEVICE


def _send_touch(
    widget: QWidget,
    kind: QEvent.Type,
    x: int,
    y: int,
    state: QEventPoint.State,
) -> bool:
    local = widget.mapFromGlobal(QPoint(x, y))
    point = QEventPoint(0, state, QPointF(local), QPointF(x, y))
    event = QTouchEvent(
        kind,
        _touch_device(),
        Qt.KeyboardModifier.NoModifier,
        [point],
    )
    return bool(QApplication.sendEvent(widget, event))


def _flush(times: int = 3) -> None:
    for _ in range(times):
        QApplication.processEvents()


def _touch_drag(
    widget: QWidget,
    dx: int,
    dy: int,
    *,
    start: QPoint | None = None,
    steps: int = 5,
) -> None:
    if start is None:
        start = widget.mapToGlobal(
            QPoint(max(8, widget.width() // 2), max(8, widget.height() // 2))
        )
    _send_touch(widget, QEvent.Type.TouchBegin, start.x(), start.y(), QEventPoint.State.Pressed)
    for step in range(1, steps + 1):
        x = start.x() + round(dx * step / steps)
        y = start.y() + round(dy * step / steps)
        _send_touch(
            widget,
            QEvent.Type.TouchUpdate,
            x,
            y,
            QEventPoint.State.Updated,
        )
    _send_touch(
        widget,
        QEvent.Type.TouchEnd,
        start.x() + dx,
        start.y() + dy,
        QEventPoint.State.Released,
    )
    _flush()


def _touch_tap(widget: QWidget, global_pos: QPoint) -> None:
    _send_touch(
        widget,
        QEvent.Type.TouchBegin,
        global_pos.x(),
        global_pos.y(),
        QEventPoint.State.Pressed,
    )
    _send_touch(
        widget,
        QEvent.Type.TouchEnd,
        global_pos.x(),
        global_pos.y(),
        QEventPoint.State.Released,
    )
    _flush()


def _send_wheel(
    widget: QWidget,
    delta: QPoint | None = None,
    *,
    shift: bool = False,
) -> None:
    if delta is None:
        delta = QPoint(0, -120)
    local = QPointF(max(4, widget.width() // 2), max(4, widget.height() // 2))
    event = QWheelEvent(
        local,
        QPointF(widget.mapToGlobal(local.toPoint())),
        QPoint(0, 0),
        delta,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ShiftModifier
        if shift
        else Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)
    _flush()


def _patch_viewport(monkeypatch: pytest.MonkeyPatch, width: int, height: int) -> None:
    monkeypatch.setattr(
        dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, width, height)
    )
    monkeypatch.setattr(
        dialog_shell, "_viewport_size", lambda _w=None: (width, height)
    )
    monkeypatch.setattr(
        mobile_sheet,
        "dialog_viewport_bounds",
        lambda _w=None: (0, 0, width, height),
    )


def _mobile_editor(build: Callable[..., Any], width: int, height: int) -> Any:
    editor = build(doc=doc_of("Mobile scroll container test"), platform_profile=ANDROID_PROFILE)
    editor.set_platform_profile(ANDROID_PROFILE)
    editor.window.resize(width, height)
    editor.window.show()
    _flush(2)
    editor.apply_responsive_layout(width, height, platform_profile=ANDROID_PROFILE)
    _flush()
    return editor


def _close_handle(handle: Any) -> None:
    shell = getattr(handle, "shell", None)
    if shell is not None:
        shell.close()
    else:
        handle.close()
    _flush()


def _assert_vertical_scroll(
    area: QAbstractScrollArea,
    *,
    require_range: bool = True,
) -> None:
    bar = area.verticalScrollBar()
    if require_range:
        assert bar.maximum() > bar.minimum(), f"{area.objectName()} has no vertical range"
    if bar.maximum() <= bar.minimum():
        return
    assert isinstance(
        getattr(area, "_sw_kinetic_scroller", None), KineticScrollController
    )

    viewport = area.viewport()
    assert viewport is not None
    bar.setValue(bar.minimum())
    _flush(2)
    start = viewport.mapToGlobal(
        QPoint(viewport.width() // 2, max(16, viewport.height() // 2))
    )
    _touch_drag(
        viewport,
        0,
        -min(120, max(40, viewport.height() // 2)),
        start=start,
    )
    assert bar.value() > bar.minimum(), f"{area.objectName()} touch drag did not scroll"
    finish_touch_scroll(area)

    bar.setValue(bar.minimum())
    _flush(2)
    _send_wheel(viewport, QPoint(0, -120))
    finish_touch_scroll(area)
    assert bar.value() > bar.minimum(), f"{area.objectName()} wheel did not scroll"


def _main_body_scroll(dialog: QWidget) -> QScrollArea:
    for scroll in dialog.findChildren(QScrollArea):
        if not scroll.isVisibleTo(dialog) or not scroll.objectName().endswith("-scroll"):
            continue
        parent = scroll.parentWidget()
        nested = False
        while parent is not None and parent is not dialog:
            if isinstance(parent, QAbstractScrollArea):
                nested = True
                break
            parent = parent.parentWidget()
        if not nested:
            return scroll
    raise AssertionError("no top-level mobile body scroll found")


def _assert_main_scroll_reaches_bottom(
    dialog: QWidget, scroll: QScrollArea
) -> None:
    assert scroll.horizontalScrollBar().maximum() == 0
    widget = scroll.widget()
    assert widget is not None
    assert widget.width() <= scroll.viewport().width() + 1
    viewport = scroll.viewport()

    def _positions() -> list[tuple[int, int, QWidget]]:
        out: list[tuple[int, int, QWidget]] = []
        for child in widget.findChildren(QWidget):
            if not child.isVisibleTo(dialog) or child.width() <= 0 or child.height() <= 0:
                continue
            ancestor = child.parentWidget()
            nested = False
            while ancestor is not None and ancestor is not widget:
                if isinstance(ancestor, QAbstractScrollArea):
                    nested = True
                    break
                ancestor = ancestor.parentWidget()
            if nested:
                continue
            pos = child.mapTo(viewport, QPoint(0, 0))
            out.append((pos.y(), pos.y() + child.height(), child))
        return out

    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().minimum())
    _flush(2)
    for top, _bottom, child in _positions():
        assert top >= -1, f"{type(child).__name__} {child.objectName()} clipped at top"
    _assert_vertical_scroll(scroll, require_range=False)
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    _flush(2)
    for _top, bottom, child in _positions():
        assert bottom <= viewport.height() + 2, (
            f"{type(child).__name__} {child.objectName()} clipped at bottom"
        )


def _segmented_row(
    row_id: str,
    label: str,
    hint: str,
    options: tuple[tuple[str, str], ...],
    store: dict[str, str],
    key: str,
) -> Any:
    from solidwriting.ui.settings_dialog import SettingsSegmentedRow

    return SettingsSegmentedRow(
        id=row_id,
        label=label,
        hint=hint,
        options=options,
        get=lambda: store[key],
        set=lambda value: store.__setitem__(key, value),
    )


@pytest.mark.parametrize(
    ("width", "height"),
    [
        (360, 640),
        (390, 844),
        (640, 360),
        (844, 390),
        (768, 1024),
        (1024, 768),
    ],
)
def test_mobile_ribbon_tabs_and_body_scroll_by_touch_and_wheel(
    build: Any,
    qapp: Any,
    width: int,
    height: int,
) -> None:
    editor = _mobile_editor(build, width, height)
    toolbar = editor.ribbon
    tab_scroll = toolbar._tab_scroll
    tab_viewport = tab_scroll.viewport()
    expected_tabs = (
        "file",
        "home",
        "insert",
        "draw",
        "design",
        "layout",
        "references",
        "review",
        "view",
        "help",
    )
    assert isinstance(
        getattr(tab_scroll, "_sw_kinetic_scroller", None), KineticScrollController
    )
    for tab_id in expected_tabs:
        button = toolbar.button(tab_id)
        assert button is not None and not button.isHidden()
        assert button.height() >= 44
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())
        assert button.width() <= tab_viewport.width()
    tab_bar = tab_scroll.horizontalScrollBar()
    if tab_bar.maximum() > 0:
        tab_bar.setValue(0)
        _flush(2)
        start = tab_viewport.mapToGlobal(
            QPoint(max(12, tab_viewport.width() - 12), tab_viewport.height() // 2)
        )
        _touch_drag(tab_viewport, -90, 0, start=start)
        assert tab_bar.value() > 0, "ribbon tab swipe did not scroll the tab strip"
        finish_touch_scroll(tab_scroll)
        tab_bar.setValue(0)
        _flush(2)
        _send_wheel(tab_viewport, QPoint(0, -120))
        finish_touch_scroll(tab_scroll)
        assert tab_bar.value() > 0, "ribbon tab wheel did not scroll the tab strip"
        _flush(2)
        toolbar.show_tab("home")
        _flush(2)
        insert_button = toolbar.button("insert")
        assert insert_button is not None
        tab_scroll.ensureWidgetVisible(insert_button, 4, 0)
        _flush(2)
        _touch_tap(
            tab_viewport,
            insert_button.mapToGlobal(insert_button.rect().center()),
        )
        assert toolbar.active_tab == "insert", "touch tap on a ribbon tab did not activate it"

    # The overflow menu is unnecessary when every tab lives on the scroll strip.
    overflow = editor._ribbon_ctl._overflow_btn
    assert overflow is not None and not overflow.isVisible()
    qat = toolbar._qat_slot
    assert qat.isVisibleTo(toolbar)
    # The narrow ribbon tab strip intentionally hides redundant QAT icons
    # (ribbon_chrome.py:188-194); verify no stale sw-qat-btn controls remain.
    qat_buttons = [
        b for b in qat.findChildren(QToolButton) if b.objectName() == "sw-qat-btn"
    ]
    assert not qat_buttons

    bodies_scroll = toolbar._bodies_scroll
    assert isinstance(
        getattr(bodies_scroll, "_sw_kinetic_scroller", None), KineticScrollController
    )
    bodies_viewport = bodies_scroll.viewport()
    for tab_id in expected_tabs:
        toolbar.show_tab(tab_id)
        _flush(2)
        assert toolbar.active_tab == tab_id
        button = toolbar.button(tab_id)
        assert button is not None
        if tab_bar.maximum() > 0:
            tab_scroll.ensureWidgetVisible(button, 4, 0)
            _flush()
        pos = button.mapTo(tab_viewport, QPoint(0, 0))
        assert pos.x() >= -1
        assert pos.x() + button.width() <= tab_viewport.width() + 1
        assert bodies_scroll.isVisible()

        panel = toolbar._panels[tab_id]
        groups = [
            child
            for child in panel.children()
            if isinstance(child, QWidget) and child.objectName() == "rib-group"
        ]
        assert groups, f"{tab_id} has no ribbon groups"
        body_bar = bodies_scroll.horizontalScrollBar()
        body_bar.setValue(0)
        _flush(2)
        first_group = groups[0]
        assert first_group.mapTo(bodies_viewport, QPoint(0, 0)).x() >= -1
        if body_bar.maximum() == 0:
            assert panel.width() <= bodies_viewport.width() + 1
            continue
        body_bar.setValue(body_bar.maximum())
        _flush(2)
        last_group = groups[-1]
        last_pos = last_group.mapTo(bodies_viewport, QPoint(0, 0))
        assert last_pos.x() + last_group.width() <= bodies_viewport.width() + 1

        body_bar.setValue(0)
        _flush(2)
        start = bodies_viewport.mapToGlobal(
            QPoint(max(12, bodies_viewport.width() - 12), bodies_viewport.height() // 2)
        )
        _touch_drag(bodies_viewport, -80, 0, start=start)
        assert body_bar.value() > 0, f"{tab_id} ribbon body touch drag failed"
        finish_touch_scroll(bodies_scroll)
        body_bar.setValue(0)
        _flush(2)
        _send_wheel(bodies_viewport, QPoint(0, -120))
        finish_touch_scroll(bodies_scroll)
        assert body_bar.value() > 0, f"{tab_id} ribbon body wheel failed"

    if (width, height) == (360, 640):
        # Nested horizontal galleries (Home styles, Design cards) follow touch too.
        toolbar.show_tab("home")
        _flush(2)
        gallery = toolbar._panels["home"].findChild(QScrollArea, "rib-gallery")
        assert gallery is not None
        assert isinstance(
            getattr(gallery, "_sw_kinetic_scroller", None), KineticScrollController
        )
        gallery_bar = gallery.horizontalScrollBar()
        assert gallery_bar.maximum() > 0
        gallery_bar.setValue(0)
        _touch_drag(gallery.viewport(), -80, 0)
        assert gallery_bar.value() > 0
        finish_touch_scroll(gallery)
        toolbar.show_tab("design")
        _flush(2)
        design_gallery = toolbar._panels["design"].findChild(
            QScrollArea, "rib-design-gallery"
        )
        assert design_gallery is not None
        design_bar = design_gallery.horizontalScrollBar()
        if design_bar.maximum() > 0:
            assert isinstance(
                getattr(design_gallery, "_sw_kinetic_scroller", None),
                KineticScrollController,
            )
            design_bar.setValue(0)
            _touch_drag(design_gallery.viewport(), -80, 0)
            assert design_bar.value() > 0
            finish_touch_scroll(design_gallery)

        # A shorter ribbon viewport exercises the vertical body scroll path.
        toolbar.show_tab("home")
        _flush(2)
        bodies_scroll.setFixedHeight(70)
        _flush(2)
        vbar = bodies_scroll.verticalScrollBar()
        assert vbar.maximum() > 0
        vbar.setValue(0)
        _flush(2)
        _touch_drag(
            bodies_viewport,
            0,
            -30,
            start=bodies_viewport.mapToGlobal(
                QPoint(bodies_viewport.width() // 2, bodies_viewport.height() // 2)
            ),
        )
        assert vbar.value() > 0
        finish_touch_scroll(bodies_scroll)
        toolbar._pin_body_height()
        _flush(2)


@pytest.mark.parametrize(("width", "height"), [(360, 640), (390, 844), (640, 360), (768, 1024)])
def test_mobile_about_dialog_tabs_and_text_scroll_by_touch_and_wheel(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
) -> None:
    _patch_viewport(monkeypatch, width, height)
    editor = _mobile_editor(build, width, height)
    handle = editor.open_about_guide_dialog(initial_tab="about")
    try:
        _flush(4)
        dialog = handle.dialog
        assert dialog.property("_swMobileSheet") is True
        assert dialog.width() <= width
        assert dialog.pos().y() + dialog.height() <= height + 1
        tabs = dialog.findChild(QTabWidget, "sw-about-tabs")
        strip = dialog.findChild(QScrollArea, "sw-about-tab-strip")
        outer = dialog.findChild(QScrollArea, "about-scroll")
        assert tabs is not None and tabs.count() == 6
        assert tabs.tabBar().isHidden()
        assert strip is not None and strip.isVisible() and strip.height() >= 44
        assert outer is not None and outer.isVisible()
        buttons = dialog.findChildren(QPushButton, "sw-about-tab-btn")
        assert len(buttons) == 6
        assert all(button.height() >= 44 for button in buttons)
        for button in buttons:
            strip.ensureWidgetVisible(button, 8, 0)
            _flush(2)
            pos = button.mapTo(strip.viewport(), QPoint(0, 0))
            assert pos.x() >= -1
            assert pos.x() + button.width() <= strip.viewport().width() + 1
        strip_bar = strip.horizontalScrollBar()
        if strip_bar.maximum() > 0:
            assert isinstance(
                getattr(strip, "_sw_kinetic_scroller", None), KineticScrollController
            )
            strip_bar.setValue(0)
            _flush(2)
            _touch_drag(strip.viewport(), -80, 0)
            assert strip_bar.value() > 0, "About tab strip touch scroll failed"
            finish_touch_scroll(strip)
            strip_bar.setValue(0)
            _flush(2)
            _send_wheel(strip.viewport(), QPoint(0, -120))
            finish_touch_scroll(strip)
            assert strip_bar.value() > 0, "About tab strip wheel scroll failed"

        # A touch tap still selects a tab after the scroll container consumed the touch.
        target = buttons[3]
        strip.ensureWidgetVisible(target, 8, 0)
        _flush(2)
        if strip_bar.maximum() > 0:
            _touch_tap(strip.viewport(), target.mapToGlobal(target.rect().center()))
        else:
            target.click()
        assert tabs.currentIndex() == 3
        assert target.isChecked()
        # Re-tapping the active tab keeps it selected.
        if strip_bar.maximum() > 0:
            _touch_tap(strip.viewport(), target.mapToGlobal(target.rect().center()))
            assert tabs.currentIndex() == 3
            assert target.isChecked()

        tabs.setCurrentIndex(1)
        _flush(2)
        assert outer.horizontalScrollBar().maximum() == 0
        outer_widget = outer.widget()
        assert outer_widget is not None
        assert outer_widget.width() <= outer.viewport().width() + 1
        outer_bar = outer.verticalScrollBar()
        if outer_bar.maximum() > 0:
            assert isinstance(
                getattr(outer, "_sw_kinetic_scroller", None), KineticScrollController
            )
            outer_bar.setValue(0)
            _flush(2)
            _touch_drag(outer.viewport(), 0, -120)
            assert outer_bar.value() > 0, "About outer touch scroll failed"
            finish_touch_scroll(outer)
            outer_bar.setValue(0)
            _flush(2)
            _send_wheel(outer.viewport(), QPoint(0, -120))
            finish_touch_scroll(outer)
            assert outer_bar.value() > 0, "About outer wheel scroll failed"
        outer_bar.setValue(outer_bar.maximum())
        _flush(2)
        for name in ("sw-about-export-diagnostics", "sw-about-copy-sysinfo"):
            button = dialog.findChild(QPushButton, name)
            assert button is not None
            dpos = button.mapTo(dialog, QPoint(0, 0))
            assert 0 <= dpos.x() and dpos.x() + button.width() <= dialog.width() + 1
            vpos = button.mapTo(outer.viewport(), QPoint(0, 0))
            assert 0 <= vpos.y()
            assert vpos.y() + button.height() <= outer.viewport().height() + 2

        # License text scrolls inside its tab by touch and wheel.
        tabs.setCurrentIndex(4)
        _flush(2)
        license_view = dialog.findChild(QPlainTextEdit, "sw-about-lic")
        assert license_view is not None
        assert isinstance(
            getattr(license_view, "_sw_kinetic_scroller", None),
            KineticScrollController,
        )
        _assert_vertical_scroll(license_view)

        # Ecosystem HTML text scrolls when taller than the page.
        tabs.setCurrentIndex(5)
        _flush(2)
        eco = dialog.findChild(QTextBrowser, "sw-about-eco")
        assert eco is not None
        assert isinstance(
            getattr(eco, "_sw_kinetic_scroller", None), KineticScrollController
        )
        if eco.verticalScrollBar().maximum() > 0:
            _assert_vertical_scroll(eco)

        # CLI & MCP table and configuration box scroll by touch; copy button reachable.
        tabs.setCurrentIndex(2)
        _flush(2)
        mcp_table = dialog.findChild(QTableWidget, "sw-about-mcp-table")
        mcp_cfg = dialog.findChild(QPlainTextEdit, "sw-about-mcp-cfg")
        assert mcp_table is not None and mcp_cfg is not None
        _assert_vertical_scroll(mcp_table)
        _assert_vertical_scroll(mcp_cfg)
        outer_bar.setValue(outer_bar.maximum())
        _flush(2)
        copy_mcp = dialog.findChild(QPushButton, "sw-about-copy-mcp")
        assert copy_mcp is not None
        vpos = copy_mcp.mapTo(outer.viewport(), QPoint(0, 0))
        assert 0 <= vpos.y()
        assert vpos.y() + copy_mcp.height() <= outer.viewport().height() + 2

        # Libraries table scrolls when its rows exceed the tab page.
        tabs.setCurrentIndex(3)
        _flush(2)
        libs = dialog.findChild(QTableWidget, "sw-about-libs-table")
        assert libs is not None
        assert isinstance(
            getattr(libs, "_sw_kinetic_scroller", None), KineticScrollController
        )
        if libs.verticalScrollBar().maximum() > 0:
            _assert_vertical_scroll(libs)

        # User Guide copy button is reachable after the outer scroll reaches bottom.
        tabs.setCurrentIndex(0)
        _flush(2)
        outer_bar.setValue(outer_bar.maximum())
        _flush(2)
        copy_guide = dialog.findChild(QPushButton, "sw-about-copy-guide")
        assert copy_guide is not None
        vpos = copy_guide.mapTo(outer.viewport(), QPoint(0, 0))
        assert 0 <= vpos.y()
        assert vpos.y() + copy_guide.height() <= outer.viewport().height() + 2
    finally:
        handle.close()
        _flush()


@pytest.mark.parametrize(("width", "height"), [(360, 640), (390, 844), (640, 360), (768, 1024)])
def test_mobile_backstage_pages_and_template_slider_scroll_by_touch_and_wheel(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
) -> None:
    _patch_viewport(monkeypatch, width, height)
    editor = _mobile_editor(build, width, height)
    handle = editor.open_start_screen(page="home")
    try:
        _flush(4)
        backstage = editor._backstage
        assert backstage is not None
        slider = backstage.findChild(QScrollArea, "sw-start-tpl-slider")
        assert slider is not None
        slider_bar = slider.horizontalScrollBar()
        assert slider_bar.maximum() > 0
        slider_bar.setValue(0)
        _flush(2)
        _touch_drag(slider.viewport(), -90, 0)
        assert slider_bar.value() > 0, "template slider touch scroll failed"
        finish_touch_scroll(slider)
        slider_bar.setValue(0)
        _flush(2)
        _send_wheel(slider.viewport(), QPoint(0, -120))
        finish_touch_scroll(slider)
        assert slider_bar.value() > 0, "template slider wheel scroll failed"

        rail = backstage._rail_scroll
        assert rail.isVisible()
        rail_bar = rail.horizontalScrollBar()
        new_nav = backstage._nav_buttons["new"]
        if rail_bar.maximum() > 0:
            rail_bar.setValue(0)
            _flush(2)
            _touch_drag(rail.viewport(), -80, 0)
            assert rail_bar.value() > 0, "compact Backstage rail touch scroll failed"
            finish_touch_scroll(rail)
            rail.ensureWidgetVisible(new_nav, 8, 0)
            _flush(2)
            _touch_tap(rail.viewport(), new_nav.mapToGlobal(new_nav.rect().center()))
        else:
            new_nav.click()
        assert backstage._active_page == "new"

        for key in ("home", "new", "open", "info", "export", "print", "recover", "options"):
            backstage.select_page(key)
            _flush(3)
            page = backstage._pages[key]
            assert page.width() <= backstage._scroll.viewport().width() + 2
            for child in page.findChildren(QWidget):
                if not child.isVisibleTo(page) or child.width() <= 0 or child.height() <= 0:
                    continue
                ancestor = child.parentWidget()
                inside_scroll = False
                while ancestor is not None and ancestor is not page:
                    if isinstance(ancestor, QAbstractScrollArea):
                        inside_scroll = True
                        break
                    ancestor = ancestor.parentWidget()
                if inside_scroll:
                    continue
                pos = child.mapTo(page, QPoint(0, 0))
                assert pos.x() >= -1, (key, type(child).__name__, child.objectName(), pos.x())
                assert pos.x() + child.width() <= page.width() + 2, (
                    key,
                    type(child).__name__,
                    child.objectName(),
                )
            scroll_bar = backstage._scroll.verticalScrollBar()
            if scroll_bar.maximum() > 0:
                scroll_bar.setValue(0)
                _flush(2)
                _touch_drag(backstage._scroll.viewport(), 0, -120)
                assert scroll_bar.value() > 0, f"Backstage {key} touch scroll failed"
                finish_touch_scroll(backstage._scroll)
                scroll_bar.setValue(0)
                _flush(2)
                _send_wheel(backstage._scroll.viewport(), QPoint(0, -120))
                finish_touch_scroll(backstage._scroll)
                assert scroll_bar.value() > 0, f"Backstage {key} wheel scroll failed"

        backstage.select_page("new")
        _flush(3)
        strip = backstage._new_tpl_strip
        assert strip is not None
        assert backstage.template_rows <= 3
        assert strip.horizontalScrollBar().maximum() > 0
        last_card = backstage._new_tpl_cards[-1][0]
        strip.ensureWidgetVisible(last_card, 0, 0)
        _flush(2)
        pos = last_card.mapTo(strip.viewport(), QPoint(0, 0))
        assert 0 <= pos.x()
        assert pos.x() + last_card.width() <= strip.viewport().width() + 2
        outer_bar = backstage._scroll.verticalScrollBar()
        assert outer_bar.maximum() < 600

        options = backstage._pages.get("options")
        if options is not None:
            strip = getattr(options, "_compact_strip", None)
            if strip is not None and strip.isVisible():
                strip_bar = strip.horizontalScrollBar()
                assert strip_bar.maximum() > 0
                assert isinstance(
                    getattr(strip, "_sw_kinetic_scroller", None),
                    KineticScrollController,
                )
                strip_bar.setValue(0)
                _flush(2)
                _touch_drag(strip.viewport(), -80, 0)
                assert strip_bar.value() > 0
                finish_touch_scroll(strip)
    finally:
        handle.close()
        _flush()


@pytest.mark.parametrize(
    ("kind", "width", "height"),
    [
        ("paragraph", 360, 640),
        ("paragraph", 390, 844),
        ("tabs", 360, 640),
        ("settings", 360, 640),
        ("equation", 360, 640),
        ("field", 360, 640),
    ],
)
def test_mobile_compact_dialogs_reflow_and_scroll_by_touch_and_wheel(
    build: Any,
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    width: int,
    height: int,
) -> None:
    _patch_viewport(monkeypatch, width, height)
    handle: Any
    if kind == "paragraph":
        from solidwriting.ui.paragraph_dialog import (
            ParagraphDialogCallbacks,
            ParagraphDialogInit,
            show_paragraph_dialog,
        )

        handle = show_paragraph_dialog(
            ParagraphDialogInit(
                borders=None,
                shading=None,
                contextual_spacing=False,
                line_rule="auto",
                line_height=1.15,
                line_height_px=16.0,
                widow_control=True,
                text_alignment="baseline",
                mirror_indents=False,
                suppress_line_numbers=False,
                adjust_right_ind=False,
            ),
            ParagraphDialogCallbacks(apply=lambda _patch: None),
        )
    elif kind == "tabs":
        from solidwriting.ui.tabs_dialog import TabsDialogOptions, show_tabs_dialog

        handle = show_tabs_dialog(
            TabsDialogOptions(initial_stops=(), on_apply=lambda _stops: None)
        )
    elif kind == "settings":
        from solidwriting.ui.settings_dialog import (
            SettingsDialogOptions,
            SettingsGroup,
            show_settings_dialog,
        )

        store = {"theme": "light", "units": "mm", "auto": "off"}
        rows = (
            _segmented_row(
                "appearance.theme",
                "Theme",
                "Applied immediately",
                (("light", "Light"), ("dark", "Dark"), ("system", "Match system")),
                store,
                "theme",
            ),
            _segmented_row(
                "units.length",
                "Measurement units",
                "Used in rulers and dialog fields",
                (("mm", "Millimeters"), ("in", "Inches")),
                store,
                "units",
            ),
            _segmented_row(
                "save.autosave",
                "AutoSave",
                "Automatically save changes after edits",
                (("off", "Off"), ("on", "On")),
                store,
                "auto",
            ),
        )
        handle = show_settings_dialog(
            SettingsDialogOptions(
                groups=(SettingsGroup(title="Appearance", rows=rows),)
            )
        )
    elif kind == "equation":
        from solidwriting.ui.equation_editor import (
            EquationEditorOptions,
            show_equation_editor,
        )

        handle = show_equation_editor(
            EquationEditorOptions(on_apply=lambda _equation: None)
        )
    else:
        from solidwriting.ui.field_constructor import (
            FieldConstructorOptions,
            show_field_constructor,
        )

        handle = show_field_constructor(
            FieldConstructorOptions(
                base_style=CharStyle(
                    font_family="Georgia",
                    font_size_px=16,
                    bold=False,
                    italic=False,
                    underline=False,
                    strikethrough=False,
                    color="#000",
                ),
                on_apply=lambda _spec: None,
                bookmarks=(),
                now=None,
                render_result=None,
            )
        )
    try:
        _flush(4)
        dialog = handle.shell.dialog
        assert dialog.property("_swMobileSheet") is True
        assert dialog.width() <= width
        assert dialog.pos().y() + dialog.height() <= height + 1
        main = _main_body_scroll(dialog)
        _assert_main_scroll_reaches_bottom(dialog, main)
        if kind == "equation":
            palette = dialog.findChild(QWidget, "sw-eqe-palette")
            assert palette is not None
            assert palette.width() <= main.viewport().width() + 1
            assert dialog.findChildren(QPushButton)
        if kind == "field":
            preview = dialog.findChild(QWidget, "sw-fc-right")
            assert preview is not None
            assert preview.width() <= dialog.width() + 1
    finally:
        _close_handle(handle)


@pytest.mark.parametrize(("width", "height"), [(360, 640), (390, 844)])
def test_mobile_symbol_picker_and_shortcuts_cheatsheet_fit_and_scroll(
    qapp: Any,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    height: int,
) -> None:
    from solidwriting.ui.shortcuts_cheatsheet import show_shortcuts_cheatsheet
    from solidwriting.ui.symbol_picker import (
        SymbolPickerOptions,
        show_symbol_picker,
    )

    _patch_viewport(monkeypatch, width, height)
    symbols = show_symbol_picker(SymbolPickerOptions(on_pick=lambda _font, _char: None))
    try:
        _flush(4)
        grid = symbols.grid
        assert grid.horizontalScrollBar().maximum() == 0
        assert grid.widget() is not None
        assert grid.widget().width() <= grid.viewport().width() + 1
        buttons = symbols.grid_buttons()
        assert len(buttons) >= 24
        for button in buttons:
            assert button.height() >= 44
            pos = button.mapTo(grid.widget(), QPoint(0, 0))
            assert 0 <= pos.x() and pos.x() + button.width() <= grid.widget().width() + 1
        assert grid.verticalScrollBar().maximum() > 0
        assert isinstance(
            getattr(grid, "_sw_kinetic_scroller", None), KineticScrollController
        )
        _assert_vertical_scroll(grid)
        grid.verticalScrollBar().setValue(grid.verticalScrollBar().maximum())
        _flush(2)
        last = buttons[-1]
        pos = last.mapTo(grid.viewport(), QPoint(0, 0))
        assert 0 <= pos.y()
        assert pos.y() + last.height() <= grid.viewport().height() + 2
    finally:
        _close_handle(symbols)

    shortcuts = show_shortcuts_cheatsheet()
    try:
        _flush(4)
        dialog = shortcuts.shell.dialog
        main = _main_body_scroll(dialog)
        assert main.horizontalScrollBar().maximum() == 0
        assert main.widget() is not None
        assert main.widget().width() <= main.viewport().width() + 1
        for scroll in dialog.findChildren(QScrollArea):
            if scroll.isVisibleTo(dialog):
                assert scroll.horizontalScrollBar().maximum() == 0
        scrollable = [
            scroll
            for scroll in dialog.findChildren(QScrollArea)
            if scroll.isVisibleTo(dialog) and scroll.verticalScrollBar().maximum() > 0
        ]
        assert scrollable
        for scroll in scrollable:
            if isinstance(getattr(scroll, "_sw_kinetic_scroller", None), KineticScrollController):
                _assert_vertical_scroll(scroll)
    finally:
        _close_handle(shortcuts)


def test_mobile_overlay_panels_scroll_by_touch_and_keep_controls_reachable(
    build: Any,
    qapp: Any,
) -> None:
    width, height = 360, 640
    editor = _mobile_editor(build, width, height)
    pane = editor.open_format_object_inspector()
    pane.load_object(
        block_id="shape-1",
        kind="shape",
        width_px=120.0,
        height_px=80.0,
        x_px=40.0,
        y_px=50.0,
        fill_hex="#ff0000",
        outline_hex="#000000",
    )
    pane.show()
    editor._reposition_side_overlays()
    _flush(4)
    assert pane.isVisible()
    assert pane.width() <= editor.window.width()
    tab_scrolls = [
        scroll
        for scroll in pane.findChildren(QScrollArea)
        if scroll.isVisibleTo(pane)
    ]
    assert tab_scrolls
    scroll = tab_scrolls[0]
    assert isinstance(
        getattr(scroll, "_sw_kinetic_scroller", None), KineticScrollController
    )
    _assert_vertical_scroll(scroll)
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    _flush(2)
    fix_cb = pane._fix_pos_cb
    pos = fix_cb.mapTo(scroll.viewport(), QPoint(0, 0))
    assert 0 <= pos.y()
    assert pos.y() + fix_cb.height() <= scroll.viewport().height() + 2
    pane.hide()

    overlay = editor.toggle_markdown_source(True)
    overlay.set_markdown("\n".join(f"Paragraph {index}" for index in range(200)))
    _flush(3)
    scroll_edit = overlay.findChild(QPlainTextEdit)
    assert scroll_edit is not None
    assert isinstance(
        getattr(scroll_edit, "_sw_kinetic_scroller", None), KineticScrollController
    )
    _assert_vertical_scroll(scroll_edit)
    editor.toggle_markdown_source(False)
    _flush()
