# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.ui.command_palette - the Ctrl+K command palette.

- ``interface PaletteCommand`` - one palette at a time (``_active_palette_close``) - the
backdrop/box/input/list scaffold (roles, aria labels) - focus hand-back on dismiss, run path
skips it - the overlay surface registration - ``score`` + ``render`` - token filter, 400-row
cap, empty state - rows: ``sel`` on index 0, ``mousedown``→run, ``mousemove``→select -
``set_sel`` bounds + class repaint - ``run_at`` - close first, then run - input/keydown wiring
(arrows clamp, Enter runs, Escape central)
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from solidwriting.ui.command_palette import (
    CommandPaletteHandle,
    PaletteCommand,
    show_command_palette,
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


class _Recorder:
    """Tests for Recorder."""

    def __init__(self) -> None:
        self.ran: list[str] = []

    def run(self, command_id: str) -> None:
        self.ran.append(command_id)


def _commands(rec: _Recorder) -> tuple[PaletteCommand, ...]:
    """Commands."""
    return (
        PaletteCommand(id="bold", label="Bold", hint="Home > Font", run=lambda: rec.run("bold")),
        PaletteCommand(
            id="underline", label="Underline", hint="Home > Font", run=lambda: rec.run("underline")
        ),
        PaletteCommand(id="undo", label="Undo", run=lambda: rec.run("undo")),
    )


def _open(
    *, commands: tuple[PaletteCommand, ...] | None = None, with_close: bool = True
) -> tuple[CommandPaletteHandle, _Recorder, list[int]]:
    rec = _Recorder()
    calls: list[int] = []
    kwargs: dict[str, object] = {"commands": commands if commands is not None else _commands(rec)}
    if with_close:
        kwargs["on_close"] = lambda: calls.append(1)
    handle = show_command_palette(**kwargs)  # type: ignore[arg-type]
    return handle, rec, calls


def _key(widget: QWidget, key: Qt.Key) -> bool:
    """the input ``keydown`` handler; ``True`` means the filter consumed it."""
    event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier)
    return QApplication.sendEvent(widget, event)


def test_the_palette_wears_no_stylesheet_and_paints_its_colours_from_the_palettes() -> None:
    """The palette wears no stylesheet and paints its colours from the palettes."""
    handle, _rec, _calls = _open()
    assert handle.dialog.styleSheet() == ""
    # `.sw-palette-backdrop` (inactive): rgba(20,22,26,.28), filled by paintEvent.
    backdrop = handle.dialog.palette().color(QPalette.ColorRole.Window)
    assert backdrop.name() == "#14161a"
    assert backdrop.alpha() == 71  # .28 * 255
    # `.sw-palette` (inactive): #fff fill, #1a1a2e text, 13px font.
    box = [w for w in handle.dialog.findChildren(QWidget) if w.property("role") == "dialog"][0]
    box_pal = box.palette()
    assert box_pal.color(QPalette.ColorRole.Window).name() == "#f7f7f5"
    assert box_pal.color(QPalette.ColorRole.WindowText).name() == "#18181b"
    assert box.autoFillBackground() is True
    assert box.font().pixelSize() == 13
    # `.sw-palette-input` (inactive): #fff fill, #18181b text, 15px font.
    input_pal = handle.input.palette()
    assert input_pal.color(QPalette.ColorRole.Base).name() == "#ffffff"
    assert input_pal.color(QPalette.ColorRole.Text).name() == "#18181b"
    assert handle.input.font().pixelSize() == 15
    # `.sw-palette-item.sel` (inactive): #e8f0fe fill, #1e3a8a hint at 11px.
    selected = handle.rows()[0]
    assert selected.palette().color(QPalette.ColorRole.Window).name() == "#e8f0fe"
    assert selected.autoFillBackground() is True
    hint = selected.findChildren(QLabel)[-1]
    assert hint.palette().color(QPalette.ColorRole.WindowText).name() == "#1e3a8a"
    assert hint.font().pixelSize() == 11
    # `.sw-palette-item` (inactive): no fill of its own, #5f6670 hint.
    plain = handle.rows()[1]
    assert plain.autoFillBackground() is False
    assert plain.findChildren(QLabel)[-1].palette().color(QPalette.ColorRole.WindowText).name() == (
        "#52525b"
    )
    # The selected row label inherits the accent-subtle text colour.
    assert selected.findChildren(QLabel)[0].palette().color(
        QPalette.ColorRole.WindowText
    ).name() == "#1e3a8a"
    handle.close()


def test_the_empty_state_paints_the_retired_grey_from_its_palette() -> None:
    """``.sw-palette-empty`` (inactive): theme muted ink, 12.5px -> 12px."""
    handle, _rec, _calls = _open()
    handle.input.setText("does not exist")
    empty = handle.list_area.findChildren(QLabel)[0]
    assert empty.palette().color(QPalette.ColorRole.WindowText).name() == "#52525b"
    assert empty.font().pixelSize() == 12
    handle.close()


def test_the_dark_theme_paints_the_command_palette_with_the_dark_hexes() -> None:
    """The inactive sheet's dark twins: #26282c box/input, #2a3f5f selection."""
    handle = show_command_palette(commands=_commands(_Recorder()), theme="dark")
    assert handle.dialog.styleSheet() == ""
    backdrop = handle.dialog.palette().color(QPalette.ColorRole.Window)
    assert backdrop.name() == "#14161a"  # the backdrop dimming is theme-independent
    assert backdrop.alpha() == 71
    box = [w for w in handle.dialog.findChildren(QWidget) if w.property("role") == "dialog"][0]
    box_pal = box.palette()
    assert box_pal.color(QPalette.ColorRole.Window).name() == "#1e1f22"
    assert box_pal.color(QPalette.ColorRole.WindowText).name() == "#dfe1e5"
    input_pal = handle.input.palette()
    assert input_pal.color(QPalette.ColorRole.Base).name() == "#1e1f22"
    assert input_pal.color(QPalette.ColorRole.Text).name() == "#dfe1e5"
    selected = handle.rows()[0]
    assert selected.palette().color(QPalette.ColorRole.Window).name() == "#2e436e"
    assert selected.findChildren(QLabel)[-1].palette().color(
        QPalette.ColorRole.WindowText
    ).name() == "#ffffff"
    plain = handle.rows()[1]
    assert plain.findChildren(QLabel)[-1].palette().color(
        QPalette.ColorRole.WindowText
    ).name() == "#b0b7c3"
    handle.close()


def test_the_box_and_input_carry_the_expected_roles_labels_and_placeholder() -> None:
    """A dialog role, an accessible name, and a placeholder."""
    handle, _rec, _calls = _open()
    box_items = [
        w for w in handle.dialog.findChildren(QWidget) if w.property("role") == "dialog"
    ]
    assert len(box_items) == 1  # one dialog-role box
    assert box_items[0].accessibleName() == "Command palette"  
    assert handle.dialog.objectName() == "sw-palette-backdrop"  
    assert handle.input.accessibleName() == "Type a command"  
    assert handle.input.placeholderText() == "Type a command…"  
    handle.close()


def test_an_unfiltered_palette_lists_every_command_with_the_first_row_selected() -> None:
    """An unfiltered palette lists every command with the first row selected."""
    handle, _rec, _calls = _open()
    assert [c.id for c in handle.filtered()] == ["bold", "underline", "undo"]
    assert handle.sel() == 0
    assert len(handle.rows()) == 3
    first = handle.rows()[0]
    assert first.objectName() == "sw-palette-item" and first.property("selected") is True
    assert all(
        r.objectName() == "sw-palette-item" and r.property("selected") is not True
        for r in handle.rows()[1:]
    )  # only index 0 carries ``sel``
    labels = [c.text() for c in handle.rows()[0].findChildren(QLabel)]
    assert labels == ["Bold", "Home > Font"]  # - ``lbl`` then ``hint``
    handle.close()


def test_the_query_filters_case_insensitively_on_label_and_hint_with_every_token() -> None:
    """``score`` needs EVERY token in ``label hint``."""
    handle, _rec, _calls = _open()
    handle.input.setText("home font")  # - lower-cased, split on whitespace
    assert [c.id for c in handle.filtered()] == ["bold", "underline"]  # hint match
    handle.input.setText("nderl")  # case-insensitive filtering
    assert [c.id for c in handle.filtered()] == ["underline"]
    handle.input.setText("home und")  # two tokens, one from the label, one the hint
    assert [c.id for c in handle.filtered()] == ["underline"]
    handle.input.setText("   ")  # whitespace-only text has no tokens
    assert [c.id for c in handle.filtered()] == ["bold", "underline", "undo"]
    handle.close()


def test_the_row_list_is_capped_at_four_hundred() -> None:
    """``slice(0, 400)`` on both branches."""
    rec = _Recorder()
    many = tuple(
        PaletteCommand(id=f"c{i}", label=f"Command {i}", run=lambda i=i: rec.run(f"c{i}"))
        for i in range(405)
    )
    handle, _rec2, _calls = _open(commands=many)
    assert len(handle.filtered()) == 400
    handle.input.setText("command")  # the filtered branch caps too
    assert len(handle.filtered()) == 400
    assert len(handle.rows()) == 400
    handle.close()


def test_a_long_title_elides_to_the_row_width_and_keeps_the_full_text() -> None:
    """The ribbon's 128-char titles must not clip or stretch the row.

    Measured: the longest palette label is the Page layout button at 128
    characters, far wider than the 560px box - the row keeps one line and
    the full text stays reachable through the tooltip."""
    long_label = (
        "Page layout (size, orientation, margins, columns, header/footer "
        "distance, page color & borders - applies to the caret's section)"
    )
    rec = _Recorder()
    handle, _rec, _calls = _open(
        commands=(
            _commands(rec)[0],
            PaletteCommand(
                id="page-layout", label=long_label, hint="Layout",
                run=lambda: rec.run("page-layout"),
            ),
        )
    )
    short_row, long_row = handle.rows()[0], handle.rows()[1]
    long_lbl = long_row.findChildren(QLabel)[0]
    assert long_lbl.toolTip() == long_label, "the full title must stay reachable"
    assert long_lbl.text() != long_label
    assert long_lbl.text().endswith("\u2026")  # ElideRight marker
    assert long_lbl.width() <= long_row.width()
    # The long row is exactly as tall as the short one: no layout growth.
    assert long_row.sizeHint().height() == short_row.sizeHint().height()
    handle.close()


def test_no_match_shows_the_empty_state_and_no_rows() -> None:
    """``sw-palette-empty`` / "No matching commands."."""
    handle, _rec, _calls = _open()
    handle.input.setText("does not exist")
    assert handle.empty_shown() is True
    assert handle.rows() == ()
    empty = [
        w
        for w in handle.list_area.findChildren(QLabel)
        if w.objectName() == "sw-palette-empty"
    ]
    assert len(empty) == 1
    assert empty[0].text() == "No matching commands."  
    handle.close()


def test_arrow_keys_move_the_selection_with_the_expected_clamps() -> None:
    """Down ``min(sel+1, len-1)``, Up ``max(sel-1, 0)``."""
    handle, _rec, _calls = _open()
    assert handle.sel() == 0
    assert _key(handle.input, Qt.Key.Key_Down) is True  # claimed
    assert handle.sel() == 1
    assert _key(handle.input, Qt.Key.Key_Up) is True
    assert handle.sel() == 0
    assert _key(handle.input, Qt.Key.Key_Up) is True  # clamped at 0
    assert handle.sel() == 0
    assert _key(handle.input, Qt.Key.Key_Down) is True
    assert _key(handle.input, Qt.Key.Key_Down) is True
    assert handle.sel() == 2  # clamped at ``filtered.length - 1``
    assert _key(handle.input, Qt.Key.Key_Down) is True  # stays at the end
    assert handle.sel() == 2
    handle.close()


def test_enter_runs_the_selection_and_closes_the_palette() -> None:
    """``run_at(sel)`` closes first, then ``cmd.run``."""
    handle, rec, calls = _open()
    assert _key(handle.input, Qt.Key.Key_Down) is True
    assert handle.sel() == 1
    assert _key(handle.input, Qt.Key.Key_Enter) is True  
    assert rec.ran == ["underline"]  
    assert not has_open_surface()  # ``close(...)``
    assert calls == [1]


def _move(widget: QWidget) -> None:
    """Synthesize the row's ``mousemove`` listener (``set_sel(i)``).

    ``QTest.mouseMove`` does not deliver to an unmapped-position row offscreen,
    so the move is synthesized directly (the scene/global overloads are the
    non-deprecated Qt6 form)."""
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(4, 4),
        QPointF(4, 4),
        QPointF(4, 4),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def _press(widget: QWidget) -> None:
    """Synthesize the row's ``mousedown`` listener (``run_at(i)``)."""
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def test_mouse_down_on_a_row_runs_it_and_mouse_move_selects_it() -> None:
    """``mousedown`` → ``run_at(i)``, ``mousemove`` → ``set_sel(i)``."""
    handle, rec, _calls = _open()
    second = handle.rows()[1]
    # Child events bubble to the row: its labels never eat them.
    assert all(
        lab.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        for lab in handle.rows()[0].findChildren(QLabel)
    )
    _move(second)  
    assert handle.sel() == 1
    assert second.objectName() == "sw-palette-item" and second.property("selected") is True
    first = handle.rows()[0]
    assert first.objectName() == "sw-palette-item" and first.property("selected") is not True

    _press(handle.rows()[2])  
    assert rec.ran == ["undo"]
    assert not has_open_surface()


def test_the_backdrop_click_closes_without_running_anything() -> None:
    """The backdrop click closes without running anything."""
    handle, rec, calls = _open()
    # A press that lands on the window itself (not the box) IS a backdrop press.
    QTest.mouseClick(
        handle.dialog,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(4, 4),
    )
    assert rec.ran == []  # nothing ran
    assert not has_open_surface()
    assert calls == [1]


def test_only_one_palette_is_open_at_a_time() -> None:
    """A second Ctrl+K closes the first palette."""
    first, _rec1, _calls1 = _open()
    assert _active_count() == 1  # module ``_active_palette_close`` is armed
    second, _rec2, _calls2 = _open()  # the armed close callback fires
    assert first.dialog.isVisible() is False  # the first was closed …
    assert second.dialog.isVisible() is True  # … and the second took over
    assert _active_count() == 1  # now pointing at the second palette's close
    assert has_open_surface()  # exactly the one overlay is registered
    second.close()
    assert _active_count() == 0  # the active palette close is None
    assert not has_open_surface()


def _active_count() -> int:
    """1 when the module-level ``_active_palette_close`` is armed."""
    from solidwriting.ui import command_palette as cp

    return 1 if cp._active_palette_close is not None else 0


def test_escape_closes_the_topmost_surface() -> None:
    """Escape goes to the surface manager."""
    handle, rec, calls = _open()
    assert _key(handle.input, Qt.Key.Key_Escape) is True
    assert rec.ran == []
    assert not has_open_surface()
    assert calls == [1]


def test_a_dismiss_restores_focus_while_a_run_leaves_it_to_the_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restore on dismiss, not on run.

    The offscreen platform grants no real focus (``QApplication.focusWidget()``
    is always ``None`` there), so the restore callback is patched in - the
    assertion is that the DISMISS path calls ``setFocus`` and the RUN path does
    not."""

    class _Spy(QWidget):
        """Records focus calls without needing real focus."""

        def __init__(self) -> None:
            super().__init__()
            self.focus_calls = 0

        def setFocus(self, *args: object, **kwargs: object) -> None:  # noqa: N802
            del args, kwargs
            self.focus_calls += 1

    host = _Spy()
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: host))

    handle, _rec, _calls = _open()
    handle.close()  # dismiss path ( ``returnFocus.focus``)
    assert host.focus_calls == 1

    handle2, rec, _calls2 = _open()
    handle2.run_at(0)  # run path ( ``restoreFocus: !cmd`` → false)
    assert rec.ran == ["bold"]
    assert host.focus_calls == 1  # the command owns focus now


def test_palette_height_shrinks_tightly_for_single_match() -> None:
    """Filtering down to 1 command shrinks the palette box height instead of leaving blank void."""
    handle, _rec, _calls = _open()
    box = handle.dialog.box
    assert box is not None
    full_h = box.height()
    handle.input.setText("bold")
    assert len(handle.filtered()) == 1
    single_h = box.height()
    assert single_h < full_h
    handle.close()


def test_busy_progress_dialog_clamps_to_phone_viewport() -> None:
    """BusyProgressDialog clamps width inside a 360px phone viewport without overflowing."""
    from solidwriting.ui.busy_overlay import BusyProgressDialog

    host = QWidget()
    host.resize(360, 640)
    dlg = BusyProgressDialog(
        host,
        title="Open document",
        subtitle="Opening big.docx...",
        theme="light",
    )
    assert dlg.width() <= 360 - 32
    dlg.close()
    host.close()


def test_the_handle_is_frozen_and_exposes_the_shell() -> None:
    """``void`` return plus the widgets."""
    handle, _rec, _calls = _open(with_close=False)
    assert dataclasses.is_dataclass(CommandPaletteHandle)
    assert not hasattr(handle, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        handle.sel = handle.sel  # type: ignore[misc]
    assert handle.input is not None
    handle.close()
