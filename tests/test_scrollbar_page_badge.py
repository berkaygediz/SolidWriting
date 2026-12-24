# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for page-area scrollbar sizing and the drag page badge."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QPoint

from solidwriting.ui.native_theme import scrollbar_stylesheet
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.ui_tokens import tokens_for


def test_scrollbar_stylesheet_widens_desktop_and_mobile_handles() -> None:
    desktop = scrollbar_stylesheet("light")
    mobile = scrollbar_stylesheet("light", large_handle=True)
    assert "width: 12px" in desktop
    assert "min-height: 32px" in desktop
    assert "width: 20px" in mobile
    assert "min-height: 72px" in mobile


def test_page_scrollbar_handle_size_profile_badge_and_theme(build: Any, qapp: Any) -> None:
    doc = doc_of(*[f"Paragraph {index}" for index in range(80)])
    editor = build(doc=doc)
    editor.window.resize(1200, 760)
    editor.window.show()
    qapp.processEvents()

    vsb = editor.view.verticalScrollBar()
    assert "width: 12px" in vsb.styleSheet()
    assert "min-height: 32px" in vsb.styleSheet()

    editor.set_platform_profile(ANDROID_PROFILE)
    qapp.processEvents()
    assert "width: 20px" in vsb.styleSheet()
    assert "min-height: 72px" in vsb.styleSheet()
    editor.set_platform_profile(DESKTOP_PROFILE)
    qapp.processEvents()
    assert "width: 12px" in vsb.styleSheet()

    assert vsb.maximum() > 0
    badge = editor._scroll_page_badge
    assert badge.isHidden()
    assert tokens_for("light").surface_card in badge.styleSheet()

    vsb.setValue(0)
    vsb.sliderPressed.emit()
    qapp.processEvents()
    assert not badge.isHidden()
    assert badge.text().startswith("Page ")
    assert " of " in badge.text()
    first_text = badge.text()

    vsb.setValue(vsb.maximum())
    qapp.processEvents()
    assert not badge.isHidden()
    assert badge.text() != first_text
    viewport = editor.view.viewport()
    bar_left = viewport.mapFromGlobal(vsb.mapToGlobal(QPoint(0, 0))).x()
    assert viewport.rect().contains(badge.geometry())
    assert badge.geometry().right() <= bar_left

    editor.set_theme("dark")
    assert tokens_for("dark").surface_card in badge.styleSheet()
    vsb.sliderReleased.emit()
    qapp.processEvents()
    assert badge.isHidden()
