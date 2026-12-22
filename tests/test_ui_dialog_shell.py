# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.dialog_shell - the shared floating-dialog scaffold.

- ``DialogShellOptions`` and ``DialogShell`` - the scaffold keeps its body and foot sections
and exposes the ``dialog`` role with an accessible name. - the native title bar owns title and
close: ``title_el`` and ``close_btn`` are None, and ``head`` survives only for ``head_extras``
content rows. - ``close()`` is idempotent, releases the surface, and fires ``on_close`` - the
surface registers as a dialog, and the native close paths (OS close, Escape, ``close()``) all
reach the same teardown.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QSpacerItem

from solidwriting.ui.dialog_shell import (
    ColorButton,
    DialogShell,
    DialogShellOptions,
    create_dialog_shell,
)
from solidwriting.ui.surface_manager import close_top_surface, has_open_surface


def _drain() -> None:
    """Close every open surface (bounded - a runaway stack is a test failure)."""
    n = 0
    while close_top_surface():
        n += 1
        assert n < 50, "surface stack failed to drain"


@pytest.fixture(autouse=True)
def _clean_stack() -> Iterator[None]:
    """Each test starts and ends with an empty surface stack."""
    _drain()
    yield
    _drain()


def _shell(**overrides: object) -> DialogShell:
    """Build a shell ( ``createDialogShell``) with test options."""
    options: dict[str, object] = {
        "prefix": "tst",
        "title": "Title",
        "width": 300,
    }
    options.update(overrides)
    return create_dialog_shell(DialogShellOptions(**options))  # type: ignore[arg-type]


def test_the_scaffold_carries_the_expected_class_names_and_role() -> None:
    """- objectNames ``{prefix}-modal/-head/-title/-x/-body/-foot``.

NATIVE TITLE BAR (doctrine): the frameless-era in-dialog title label and
    × button are inactive - they duplicated the OS title bar. ``head``,
    ``title_el``, ``close_btn`` and ``head_layout`` are therefore ``None``
    without ``head_extras``, and the window name lives in the native title bar."""
    shell = _shell(prefix="sw-toc")
    assert {
        shell.dialog.objectName(),
        shell.body.objectName(),
        shell.foot.objectName(),
    } == {
        "sw-toc-modal",
        "sw-toc-body",
        "sw-toc-foot",
    }
    # No in-dialog chrome without head_extras (native frame owns it).
    assert shell.head is None
    assert shell.head_layout is None
    assert shell.title_el is None
    assert shell.close_btn is None
    # The dialog role and an accessible name.
    assert shell.dialog.property("role") == "dialog"
    assert shell.dialog.accessibleName() == "Title"
    # a modeless QDialog replaces backdrop + modal; the window
    # frame is native (the OS owns minimize/maximize/close), and the inactive
    # in-dialog title/× are replaced by the native title bar's own name+×.
    assert not (shell.dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert shell.dialog.windowTitle() == "Title"


def test_the_head_carries_only_the_extras_when_the_dialog_has_them() -> None:
    """The head holds only the extras row.

    NATIVE TITLE BAR: the title label and the × button are inactive, so an
    extras head holds the ``head_extras`` content row and nothing else."""
    extra = QLabel("unit")
    shell = _shell(head_extras=(extra,))
    assert shell.head_layout is not None
    order = [shell.head_layout.itemAt(i).widget() for i in range(shell.head_layout.count())]
    assert order == [extra]


def test_the_foot_leads_with_a_stretch_so_the_buttons_sit_right() -> None:
    """(``.spacer`` + ``justify-content: flex-end``) - ."""
    shell = _shell()
    assert isinstance(shell.foot_layout.itemAt(0), QSpacerItem)


def test_layout_gaps_come_from_the_dialog_metrics() -> None:
    """Layout gaps come from the dialog style.

``head_gap`` only has a layout to live in when ``head_extras`` exist (the
    extras head), which is why the head row is built here."""
    extra = QLabel("unit")
    shell = _shell(head_extras=(extra,), head_gap=10, body_gap=5, foot_gap=8)
    assert shell.head_layout is not None
    assert shell.head_layout.spacing() == 10
    assert shell.body_layout.spacing() == 5
    assert shell.foot_layout.spacing() == 8


def test_the_head_is_tagged_as_a_drag_handle_and_the_dialog_carries_its_class() -> None:
    """Tag the head as a drag handle and give the dialog its class.

    The drag handle rides the extras head only: a plain body has the native
    title bar to grab (see the no-extras spy test below)."""
    extra = QLabel("unit")
    shell = _shell(head_extras=(extra,))
    assert shell.head is not None
    assert shell.head.property("sw-drag-handle") is True
    assert shell.dialog.objectName() == "tst-modal"


def test_a_shell_without_head_extras_never_installs_the_drag_handle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``make_floating_dialog`` is a head-only affordance - never called without one.

    Native title bar: no head means no in-dialog drag surface and no inactive
    × to exclude, so the shell skips the floating-dialog hookup entirely; with
    ``head_extras`` it installs on the head itself.
    """
    installed: list[object] = []
    monkeypatch.setattr(
        "solidwriting.ui.dialog_shell.make_floating_dialog",
        lambda opts: installed.append(opts.handle),
    )
    plain = _shell()
    assert plain.head is None
    assert installed == []
    extra = QLabel("unit")
    with_extra = _shell(head_extras=(extra,))
    assert with_extra.head is not None
    assert installed == [with_extra.head]
    plain.close()
    with_extra.close()


def test_close_is_idempotent_and_fires_on_close_exactly_once() -> None:
    """Close is idempotent and fires on close exactly once."""
    closed: list[str] = []
    shell = _shell(on_close=lambda: closed.append("x"))
    assert has_open_surface()
    shell.close()
    shell.close()
    shell.close()
    assert closed == ["x"]
    assert not has_open_surface()


def test_the_os_window_close_closes_the_shell_exactly_once() -> None:
    """Native close path: ``QWidget.close`` → ``closeEvent`` → ``on_window_close``.

    Close paths (doctrine): the OS title-bar × (this route), Escape and the
    ``close()`` closure. The in-dialog × button is inactive, so the OS-close
    hook is the path that has to release the surface and fire ``on_close``
    exactly once.
    """
    closed: list[str] = []
    shell = _shell(on_close=lambda: closed.append("x"))
    assert has_open_surface()
    shell.dialog.close()
    shell.dialog.close()  # a second OS close never re-fires the hook
    assert closed == ["x"]
    assert not has_open_surface()


def test_escape_closes_the_topmost_surface_and_plain_keys_do_not() -> None:
    """SurfaceManager one Escape, topmost only."""
    shell = _shell()
    shell.show()
    QApplication.sendEvent(
        shell.dialog, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.NoModifier)
    )
    assert has_open_surface()  # a plain key never closes the shell

    escape = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(shell.dialog, escape)
    assert escape.isAccepted()
    assert not has_open_surface()


def test_a_second_shell_evicts_the_first_dialog() -> None:
    """via surfaceManager - dialog exclusivity."""
    first_closed: list[str] = []
    first = _shell(on_close=lambda: first_closed.append("first"))
    first.show()
    second = _shell(prefix="tst2")
    second.show()
    assert first_closed == ["first"]
    assert has_open_surface()
    second.close()
    assert not has_open_surface()


def test_show_places_the_dialog_inside_the_viewport_at_the_fixed_width() -> None:
    """Clamped placement at the dialog's fixed width."""
    shell = _shell(width=300)
    shell.show()
    shell.show()  # show() may run twice without side effects
    assert shell.dialog.isVisible()
    assert shell.dialog.width() == 300
    assert shell.dialog.pos().x() >= 4
    assert shell.dialog.pos().y() >= 4
    shell.close()


def test_the_shell_record_is_frozen_and_slots() -> None:
    """``DialogShell`` is the frozen slots coverage of the interface."""
    shell = _shell()
    assert dataclasses.is_dataclass(DialogShell)
    assert not hasattr(shell, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        shell.dialog = shell.dialog  # type: ignore[misc]
    shell.close()


def test_a_native_shell_wears_no_stylesheet_and_paints_from_the_theme() -> None:
    """The shell is native: no stylesheet anywhere, palette only.

    The dialog fills its background from its own palette. NATIVE TITLE BAR:
    ``head``/``title_el``/``close_btn`` are inactive (None), so the inactive
    head's × palette, flat close button and bold title font have no Qt target
    any more - the window name and the × live in the OS title bar. Both
    themes ride this path.
    """
    shell = _shell()
    assert shell.head is None
    assert shell.title_el is None
    assert shell.close_btn is None
    assert shell.dialog.styleSheet() == ""
    for widget in (shell.body, shell.foot):
        assert widget.styleSheet() == ""
    assert shell.dialog.autoFillBackground() is True
    assert shell.dialog.palette().color(QPalette.ColorRole.Window).name() == "#f7f7f5"
    assert shell.dialog.palette().color(QPalette.ColorRole.WindowText).name() == "#18181b"
    # The scaffold itself is untouched: names, role and the window title stay.
    assert shell.dialog.objectName() == "tst-modal"
    assert shell.dialog.windowTitle() == "Title"
    shell.close()


def test_a_native_shell_paints_the_dark_theme_when_asked() -> None:
    """The same shell in the dark theme takes the dark table's Window pair."""
    shell = _shell(theme="dark")
    assert shell.dialog.styleSheet() == ""
    palette = shell.dialog.palette()
    assert palette.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert palette.color(QPalette.ColorRole.WindowText).name() == "#dfe1e5"
    shell.close()


class TestColorButton:
    """The ``<input type="color">`` stand-in ( family)."""

    def test_it_carries_the_dynamic_property_the_qss_selector_matches(self) -> None:
        button = ColorButton("#112233")
        assert button.property("sw_kind") == "color"
        assert button.value() == "#112233"
        button.deleteLater()

    def test_set_value_updates_and_emits_color_changed(self) -> None:
        """Set value updates and emits color changed."""
        button = ColorButton("#000000")
        seen: list[str] = []
        button.colorChanged.connect(seen.append)
        button.set_value("#445566")
        assert seen == ["#445566"]
        assert button.value() == "#445566"
        assert button.palette().button().color().name() == "#445566"
        button.deleteLater()
