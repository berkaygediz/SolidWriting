# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Paket 2: smooth scroll, Recovery, Print pinch, About & Diagnostics."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEventPoint, QInputDevice, QPointingDevice, QTouchEvent, QWheelEvent
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QScrollArea, QWidget

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.recovery import RecoveryStore
from solidwriting.ui.backstage_about import AboutPage
from solidwriting.ui.backstage_print import PrintPreview
from solidwriting.ui.backstage_recover import RecoverPage
from solidwriting.ui.diagnostics_dialog import open_diagnostics_preview_dialog
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.scroll_kinetics import KineticScrollController


def _make_touch_device() -> QPointingDevice:
    return QPointingDevice(
        "test-touch-p2",
        42,
        QInputDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QPointingDevice.Capability.Position,
        10,
        3,
    )


def test_kinetic_scroll_uses_8ms_timer_and_direct_pixel_delta(qapp: QApplication) -> None:
    area = QScrollArea()
    area.resize(260, 220)
    content = QWidget()
    content.setFixedSize(240, 1200)
    area.setWidget(content)
    area.show()
    qapp.processEvents()

    ctl = KineticScrollController(area, horizontal=False, vertical=True)
    assert ctl._motion_timer.interval() == 8

    # Touchpad pixelDelta moves 1:1 immediately without easing delay.
    vp = area.viewport()
    pixel_ev = QWheelEvent(
        QPointF(50, 50),
        QPointF(vp.mapToGlobal(QPoint(50, 50))),
        QPoint(0, -45),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
        False,
    )
    QApplication.sendEvent(vp, pixel_ev)
    assert area.verticalScrollBar().value() == 45

    # Mouse angleDelta arms the 8ms smoother and finish_animation settles cleanly.
    wheel_ev = QWheelEvent(
        QPointF(50, 50),
        QPointF(vp.mapToGlobal(QPoint(50, 50))),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(vp, wheel_ev)
    assert ctl._motion_timer.isActive()
    ctl.finish_animation()
    assert area.verticalScrollBar().value() > 45
    area.close()


def test_recovery_drafts_show_hour_minute_timestamps(qapp: QApplication, tmp_path: Path) -> None:
    store = RecoveryStore(tmp_path / "rec")
    builder = DocumentBuilder.create()
    builder.paragraph("Recovered content with timestamp check")
    store.save(f"{1:032x}", "Meeting Notes", builder.build(), {})

    page = RecoverPage(store, lambda _did: None, theme="light")
    assert page.list.count() == 1
    when = str(page.list.item(0).data(Qt.ItemDataRole.UserRole + 2) or "")
    assert re.fullmatch(r"\d{2}-\d{2}-\d{4} \d{2}:\d{2}", when), when
    page.close()


def test_print_preview_supports_two_finger_touch_pinch_zoom(qapp: QApplication) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Page 1 print preview")
    b.page_break()
    b.paragraph("Page 2 print preview")
    tree = create_layout_engine().layout(b.build())

    preview = PrintPreview(lambda: tree.pages, lambda: True, theme="light")
    preview.resize(420, 700)
    preview.show()
    qapp.processEvents()
    preview._apply_zoom(80)
    start_zoom = preview.zoom.value()

    dev = _make_touch_device()
    vp = preview._preview.viewport()
    p0_a = QEventPoint(0, QEventPoint.State.Pressed, QPointF(160, 200), QPointF(160, 200))
    p1_a = QEventPoint(1, QEventPoint.State.Pressed, QPointF(240, 200), QPointF(240, 200))
    QApplication.sendEvent(
        vp,
        QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [p0_a, p1_a]),
    )
    p0_b = QEventPoint(0, QEventPoint.State.Updated, QPointF(120, 200), QPointF(120, 200))
    p1_b = QEventPoint(1, QEventPoint.State.Updated, QPointF(280, 200), QPointF(280, 200))
    QApplication.sendEvent(
        vp,
        QTouchEvent(QEvent.Type.TouchUpdate, dev, Qt.KeyboardModifier.NoModifier, [p0_b, p1_b]),
    )
    p0_c = QEventPoint(0, QEventPoint.State.Released, QPointF(120, 200), QPointF(120, 200))
    p1_c = QEventPoint(1, QEventPoint.State.Released, QPointF(280, 200), QPointF(280, 200))
    QApplication.sendEvent(
        vp,
        QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [p0_c, p1_c]),
    )
    preview.finish_zoom_animation()
    assert preview.zoom.value() > start_zoom
    preview.close()


def test_about_page_has_system_info_shortcuts_guide_and_dynamic_tab_height(
    qapp: QApplication,
) -> None:
    about = AboutPage("light", on_back=lambda: None, on_export_diagnostics=lambda: None)
    about.resize(900, 680)
    about.show()
    qapp.processEvents()

    # Dynamic height: Contributors tab must be significantly shorter than Licenses tab.
    about.select_tab("licenses")
    qapp.processEvents()
    licenses_h = about._tabs.sizeHint().height()

    about.select_tab("contributors")
    qapp.processEvents()
    contributors_h = about._tabs.sizeHint().height()
    assert contributors_h < licenses_h

    # System Info card lives under Overview without redundant Formats/Active Theme lines.
    about.select_tab("overview")
    qapp.processEvents()
    sys_card = about.findChild(QFrame, "sw-backstage-about-system-card")
    assert sys_card is not None
    sys_text = "\n".join(lbl.text() for lbl in sys_card.findChildren(QLabel))
    assert "Python" in sys_text
    assert "PySide6" in sys_text
    assert "Meshranium" in sys_text
    assert "Live MCP" in sys_text
    assert "Active theme" not in sys_text
    assert "Formats:" not in sys_text
    assert about.findChild(QPushButton, "sw-backstage-about-copy-sys") is not None
    assert about.findChild(QPushButton, "sw-backstage-about-export-diag") is not None

    # First-party unified-libs is separated from third-party libraries; PyJNIus is listed.
    fp_card = about.findChild(QFrame, "sw-backstage-about-firstparty-card")
    assert fp_card is not None
    assert "unified-libs" in "\n".join(lbl.text() for lbl in fp_card.findChildren(QLabel))
    tp_card = about.findChild(QFrame, "sw-backstage-about-libraries-card")
    assert tp_card is not None
    tp_text = "\n".join(lbl.text() for lbl in tp_card.findChildren(QLabel))
    assert "PyJNIus" in tp_text
    assert "unified-libs" not in tp_text
    about.close()


def test_diagnostics_dialog_pins_sticky_footer_and_shows_summary(
    qapp: QApplication, tmp_path: Path
) -> None:
    dlg = open_diagnostics_preview_dialog(paths=[tmp_path / "none.log"])
    try:
        assert dlg.findChild(QFrame, "sw-diagnostics-summary-card") is not None
        assert dlg.findChild(QFrame, "sw-diagnostics-footer") is not None
        assert dlg.findChild(QLabel, "sw-diagnostics-empty-hint") is not None
        assert dlg.findChild(QPushButton, "sw-diagnostics-copy") is not None
    finally:
        dlg.close()


def test_open_shortcuts_redirects_to_backstage_about_shortcuts_tab(
    qapp: QApplication,
) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Shortcuts tab check")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.open_shortcuts_cheatsheet()
        qapp.processEvents()
        assert ed._backstage is not None
        assert ed._backstage._active_page == "about"
        assert isinstance(ed._backstage._about_page, AboutPage)
        assert ed._backstage._about_page._tabs.currentIndex() == 4
    finally:
        ed.destroy()
