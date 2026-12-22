# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: key/IME events must route from WHICHEVER surface holds focus.

Real-session bug (user report, first run of ``run_editor.py``): *"ben klavyemle yazamıyorum"*
- typing did nothing even though mouse selection worked. Probe evidence (``_probe_typing.py``,
real platform, QTest click):
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.text import text_of_runs
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.surface_manager import has_open_surface


def _text(editor: Any) -> str:
    """All paragraph text in the live document (runs only)."""
    doc = editor.runtime.doc
    return " ".join(
        text_of_runs(b.runs) for b in doc.blocks if hasattr(b, "runs") and b.runs
    )


def _key(text: str) -> QKeyEvent:
    """A synthetic key press (9-arg PySide6 6.11 ctor - ``test_main_window_shell.qkey``)."""
    return QKeyEvent(
        QEvent.Type.KeyPress,
        ord(text.upper()),
        Qt.KeyboardModifier.NoModifier,
        0,
        0,
        0,
        text,
        False,
        1,
    )


def _press_caret(editor: Any) -> None:
    """Place the caret the way a real session does - a left press into the canvas."""
    origin = QPointF(120, 100)
    QApplication.sendEvent(
        editor.view.viewport(),
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            origin,
            origin,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )


@pytest.fixture()
def build(qapp: Any) -> Iterator[Any]:
    """Mount one shell on an empty builder document (the probe's exact setup)."""
    editor = mount_editor(DocumentBuilder.create().build(), ribbon=True)
    yield editor
    editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def test_a_key_press_delivered_to_the_view_inserts_text(build: Any) -> None:
    """The focus widget itself (PaintView) routes keys - the pre-fix path.

    Pre-fix this delivered event never reached ``handle_key_press`` (the view
    branch handled ``Wheel`` only), which is exactly why a real session could
    not type: Qt parks focus on the view both after mount and after a click.
    """
    editor = build
    _press_caret(editor)
    before = _text(editor)
    assert editor.eventFilter(editor.view, _key("a")) in (True, False)
    assert _text(editor) != before, "the view branch dropped the keystroke"


def test_a_key_press_delivered_to_the_viewport_still_inserts_text(build: Any) -> None:
    """No behavior cut on the historical viewport route (suite's original path)."""
    editor = build
    _press_caret(editor)
    before = _text(editor)
    assert editor.eventFilter(editor.view.viewport(), _key("b")) in (True, False)
    assert _text(editor) != before, "the viewport branch regressed"


def test_a_real_click_then_type_at_the_focus_widget_writes(
    build: Any, qapp: Any
) -> None:
    """The user flow end-to-end: click the canvas, then type at whatever focused.

    This is the exact repro from the report: QTest delivers a REAL mouse click
    (Qt focus handling runs), then a ``Key_A`` goes to ``qapp.focusWidget()``.
    Pre-fix the focus widget was the un-routed PaintView → nothing happened.
    """
    editor = build
    editor.window.show()
    qapp.processEvents()
    viewport = editor.view.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(120, 100))
    qapp.processEvents()
    focus = qapp.focusWidget()
    assert focus is not None, "a click must leave some widget focused"
    before = _text(editor)
    QApplication.sendEvent(focus, _key("a"))
    qapp.processEvents()
    assert _text(editor) != before, (
        f"typing at the focus widget ({type(focus).__name__}) did nothing"
    )


def test_an_input_method_event_delivered_to_the_view_reaches_the_ime(
    build: Any,
) -> None:
    """IME follows the same split: ``InputMethod`` must route from the view too.

    Pre-fix, composition (CJK/IME input) had the same failure mode as typing
    - Qt delivers the composition event to the focused view, which the filter
    ignored.
    """
    editor = build
    seen: list[QInputMethodEvent] = []
    original = editor.ime.handle
    editor.ime.handle = lambda ev: (seen.append(ev), original(ev))  # type: ignore[method-assign]
    editor.eventFilter(editor.view, QInputMethodEvent())
    assert seen, "the view branch dropped the IME event"


def test_a_ribbon_combo_click_keeps_typing_in_the_document(
    build: Any, qapp: Any
) -> None:
    """A click on the ribbon's chrome keeps typing in the document.

    A ribbon QComboBox (font/size/style) with Qt's default focus policy moves
    keyboard focus off the PaintView on a click, and the NEXT keystroke goes to
    the combo and is swallowed. The ribbon keeps those combos out of Qt's focus
    chain (``_no_focus_chrome``) the same way every ribbon button already does,
    so a click never takes the keyboard and the next keystroke lands in the
    document.
    """
    editor = build
    editor.window.show()
    qapp.processEvents()
    combos = editor._focus_combos()
    assert combos, "the ribbon must own at least one combo (font/size/style)"
    for combo in combos:
        assert combo.focusPolicy() == Qt.FocusPolicy.NoFocus, (
            "a ribbon combo must stay out of the focus chain: "
            f"{combo.accessibleName()!r} policy={combo.focusPolicy()}"
        )
        popup = combo.view()
        if popup is not None:
            assert popup.focusPolicy() == Qt.FocusPolicy.NoFocus, (
                "a ribbon combo's popup must stay out of the focus chain: "
                f"{combo.accessibleName()!r} popup policy={popup.focusPolicy()}"
            )

    viewport = editor.view.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(120, 100))
    qapp.processEvents()
    assert qapp.focusWidget() is editor.view, "the canvas click must focus the view"

    # Clicking a combo opens Qt's popup (a QListView Qt parents to the combo).
    # Qt parks focus there while the popup is open - that is Qt's own popup
    # plumbing, not the ribbon stealing the keyboard - but the next keystroke
    # still lands in the document, which is the regression this pins: with
    # the combo on its default focus policy the keystroke was swallowed.
    combo = editor._focus_combos()[0]
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton, pos=QPoint(4, 4))
    qapp.processEvents()
    # The release branch hands focus back on a zero-delay timer (so the popup
    # can close first); a second turn lets it run, matching a real session.
    qapp.processEvents()

    before = _text(editor)
    QTest.keyClick(qapp.focusWidget(), Qt.Key.Key_A)
    qapp.processEvents()
    assert _text(editor) != before, "the keystroke after the combo click was swallowed"
