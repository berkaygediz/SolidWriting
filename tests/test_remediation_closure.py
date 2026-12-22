# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests closing Stage 2.8, 3.7, and 4.6-4.7 open remediation items."""

from __future__ import annotations

import io
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEventPoint, QPointingDevice, QTouchEvent
from PySide6.QtWidgets import QApplication

from solidwriting.editor.commands import insert_shape, set_shape_props
from solidwriting.layout.geometry import object_rect
from solidwriting.model.document import ImageAnchor, Paragraph
from solidwriting.model.ids import fresh_id
from solidwriting.model.ops import ShapePropsPatch
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.phase3_dialogs import ReadAloudBar
from solidwriting.ui.speech_engine import SpeechEngine, build_speech_command


class _CapturingStdin(io.BytesIO):
    def __init__(self, target: list[bytes]) -> None:
        super().__init__()
        self._target = target

    def close(self) -> None:
        self._target.append(self.getvalue())
        super().close()


class _DummyProc:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self.stdin = _CapturingStdin(self.chunks)
        self.terminated = False

    def poll(self) -> int | None:
        return 0 if self.terminated else None

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.terminated = True
        return 0

    def kill(self) -> None:
        self.terminated = True


def test_speech_engine_and_read_aloud_bar_drive_os_tts_lifecycle(qapp: Any) -> None:
    del qapp
    win_cmd = build_speech_command(1.5, platform="win32")
    assert win_cmd is not None and "System.Speech" in win_cmd[-1]
    mac_cmd = build_speech_command(1.5, platform="darwin")
    assert mac_cmd is not None and "-r" in mac_cmd and "270" in mac_cmd

    launched: list[tuple[list[str], _DummyProc]] = []

    def fake_launcher(cmd: list[str]) -> _DummyProc:
        proc = _DummyProc()
        launched.append((cmd, proc))
        return proc

    engine = SpeechEngine(launcher=fake_launcher, platform="win32")
    bar = ReadAloudBar(
        on_step=lambda delta: (
            "Second paragraph [1]" if delta > 0 else "First sentence (Smith, 2024)."
        ),
        speech_engine=engine,
    )
    try:
        bar.toggle_play()
        assert bar.is_playing is True
        assert len(launched) == 1
        assert b"".join(launched[0][1].chunks).decode("utf-8") == "First sentence ."

        bar._step(+1)
        assert len(launched) == 2
        assert launched[0][1].terminated is True
        assert b"".join(launched[1][1].chunks).decode("utf-8") == "Second paragraph"

        bar.stop_speech()
        assert bar.is_playing is False
        assert launched[1][1].terminated is True
    finally:
        bar.close()
        bar.deleteLater()


def test_touch_viewport_controller_pinch_drag_and_handles(build: Any, qapp: Any) -> None:
    lines = [f"Touch viewport line {i}" for i in range(60)]
    editor = build(doc=doc_of(*lines))
    editor.window.resize(900, 500)
    editor.window.show()
    qapp.processEvents()

    dev = QPointingDevice(
        "touch-test",
        1,
        QPointingDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QPointingDevice.Capability.Position,
        10,
        0,
    )

    # 1. Two-finger pinch-to-zoom scales EditorApp view zoom.
    start_zoom = editor.view.zoom
    p0_a = QEventPoint(0, QEventPoint.State.Pressed, QPointF(200.0, 200.0), QPointF(200.0, 200.0))
    p1_a = QEventPoint(1, QEventPoint.State.Pressed, QPointF(300.0, 200.0), QPointF(300.0, 200.0))
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [p0_a, p1_a]),
    )
    p0_b = QEventPoint(0, QEventPoint.State.Updated, QPointF(150.0, 200.0), QPointF(150.0, 200.0))
    p1_b = QEventPoint(1, QEventPoint.State.Updated, QPointF(350.0, 200.0), QPointF(350.0, 200.0))
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchUpdate, dev, Qt.KeyboardModifier.NoModifier, [p0_b, p1_b]),
    )
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [p0_b]),
    )
    assert editor.view.zoom > start_zoom

    # 2. One-finger swipe scrolls viewport vertically and arms kinetic scroller.
    vbar = editor.view.verticalScrollBar()
    before_scroll = vbar.value()
    s0 = QEventPoint(0, QEventPoint.State.Pressed, QPointF(250.0, 300.0), QPointF(250.0, 300.0))
    s1 = QEventPoint(0, QEventPoint.State.Updated, QPointF(250.0, 140.0), QPointF(250.0, 140.0))
    s2 = QEventPoint(0, QEventPoint.State.Released, QPointF(250.0, 140.0), QPointF(250.0, 140.0))
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [s0]),
    )
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchUpdate, dev, Qt.KeyboardModifier.NoModifier, [s1]),
    )
    assert vbar.value() > before_scroll
    QApplication.sendEvent(
        editor._viewport,
        QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [s2]),
    )

    # 3. Enabling touch simulation + non-collapsed selection shows teardrop grab handles.
    editor.set_touch_simulation(True)
    p0 = editor.runtime.doc.blocks[0]
    assert isinstance(p0, Paragraph)
    editor.set_selection(
        DocSelection(anchor=DocPosition(p0.id, 0), focus=DocPosition(p0.id, 5))
    )
    qapp.processEvents()
    assert editor._touch_controller.start_handle.isVisible() is True
    assert editor._touch_controller.end_handle.isVisible() is True


def test_connectors_canvas_and_textbox_links_workflows(build: Any) -> None:
    editor = build(doc=doc_of("Canvas diagram host"))
    p0 = editor.runtime.doc.blocks[0]
    assert isinstance(p0, Paragraph)
    editor.runtime.selection = DocSelection(
        anchor=DocPosition(p0.id, 0), focus=DocPosition(p0.id, 0)
    )

    s1, s2, canvas_id = fresh_id(), fresh_id(), fresh_id()
    for sid, ox, oy in ((s1, 100.0, 120.0), (s2, 340.0, 140.0), (canvas_id, 80.0, 100.0)):
        editor.runtime.dispatch(insert_shape("rect", sid))
        editor.runtime.dispatch(
            set_shape_props(
                sid,
                ShapePropsPatch(
                    width_px=80.0,
                    height_px=60.0,
                    anchor=ImageAnchor(
                        behind=(sid == canvas_id),
                        rel_from_h="page",
                        rel_from_v="page",
                        offset_x_px=ox,
                        offset_y_px=oy,
                    ),
                ),
            )
        )

    conn_id = editor.connect_shapes(s1, s2, kind="elbow")
    assert conn_id is not None
    r_conn_before = object_rect(editor.tree, conn_id)
    assert r_conn_before is not None

    # Moving shape s2 automatically reroutes the glued connector.
    editor.apply_object_move(s2, 460.0, 260.0, False)
    r_conn_after = object_rect(editor.tree, conn_id)
    assert r_conn_after is not None
    assert r_conn_after.width > r_conn_before.width

    # Drawing Canvas fits tightly around member shapes and expands on demand.
    assert editor.fit_drawing_canvas(canvas_id, (s1, s2), padding_px=12.0) is True
    r_canvas_fit = object_rect(editor.tree, canvas_id)
    assert r_canvas_fit is not None and r_canvas_fit.width >= 300.0
    assert editor.expand_drawing_canvas(canvas_id, delta_px=24.0) is True
    r_canvas_exp = object_rect(editor.tree, canvas_id)
    assert r_canvas_exp is not None and r_canvas_exp.width > r_canvas_fit.width

    # Linked text-box chain links cleanly and prevents cycles.
    assert editor.link_text_boxes(s1, s2) is True
    assert editor._textbox_links.next_of(s1) == s2
    assert editor.link_text_boxes(s2, s1) is False
    assert editor.unlink_text_box(s1) is True
    assert editor._textbox_links.next_of(s1) is None
