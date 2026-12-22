# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the standalone launcher's application icon."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication

from solidwriting.__main__ import _window_icon, main
from solidwriting.ui import main_window


def test_the_packaged_icon_resource_exists() -> None:
    """The runtime icon ships inside the package resource tree."""

    path = Path(__file__).resolve().parents[1] / "solidwriting" / "assets" / "icon.png"
    assert path.is_file()


def test_the_launcher_sets_the_application_window_icon(qapp: Any, monkeypatch: Any) -> None:
    """``main()`` gives every top-level window the product icon."""

    set_icons: list[Any] = []

    def _record_set_window_icon(self: QApplication, icon: Any) -> None:  # noqa: ANN401
        set_icons.append(icon)

    class _FakeEditor:  # noqa: D105
        def enter_no_document_state(self) -> None:
            pass

        def open_start_screen(self, *, page: str = "home") -> None:  # noqa: ARG002
            pass

        def show_window(self) -> None:
            pass

    monkeypatch.setattr(QApplication, "setWindowIcon", _record_set_window_icon)
    monkeypatch.setattr(QApplication, "exec", lambda self: 0)  # noqa: ARG005
    monkeypatch.setattr(main_window, "mount_editor", lambda *args, **kwargs: _FakeEditor())

    assert main([]) == 0
    assert len(set_icons) == 1
    assert not set_icons[0].isNull()


def test_the_packaged_icon_loads_as_a_qicon(qapp: Any) -> None:  # noqa: ARG001
    """The packaged PNG decodes through Qt as a non-null icon."""

    icon = _window_icon()
    assert not icon.isNull()
    assert len(icon.availableSizes()) > 0
