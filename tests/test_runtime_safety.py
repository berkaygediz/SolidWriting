# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for runtime rollback, undo budgets, crash hooks and startup privacy."""

from __future__ import annotations

import http.client
import json
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from PySide6.QtWidgets import QApplication

from solidwriting import diagnostics as diagnostics_module
from solidwriting.diagnostics import (
    Diagnostics,
    install_crash_hooks,
    uninstall_crash_hooks,
)
from solidwriting.editor import undo as undo_module
from solidwriting.editor.runtime import EditorRuntime, RuntimeSeams
from solidwriting.editor.state import Transaction
from solidwriting.editor.undo import UndoEntry, UndoManager
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.model.ops import DeleteRangeOp, InsertTextOp, OpError
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _para(block_id: str = "p", text: str = "hello") -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=PARA,
    )


def _doc(*paragraphs: Paragraph) -> Document:
    return Document(section=SECTION, blocks=paragraphs or (_para(),))


def _caret(block_id: str = "p", offset: int = 0) -> DocSelection:
    position = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=position, focus=position)


def _text(runtime: EditorRuntime) -> list[str]:
    return [
        "".join(run.text for run in block.runs)
        for block in runtime.doc.blocks
        if isinstance(block, Paragraph)
    ]


def test_runtime_dispatch_rolls_back_when_command_raises() -> None:
    runtime = EditorRuntime(_doc(_para()))
    runtime.selection = _caret("p", 5)

    def failing_command(_state: Any) -> Transaction | None:
        raise RuntimeError("command boom")

    with pytest.raises(RuntimeError, match="command boom"):
        runtime.dispatch(failing_command)

    assert _text(runtime) == ["hello"]
    assert runtime.selection == _caret("p", 5)
    assert not runtime.can_undo
    assert runtime.change_log() == ()


def test_runtime_dispatch_rolls_back_partial_ops_and_seam_failures() -> None:
    runtime = EditorRuntime(_doc(_para()))
    runtime.selection = _caret("p", 5)

    def partial_transaction(_state: Any) -> Transaction:
        return Transaction(
            ops=[
                InsertTextOp(at=DocPosition("p", 5), text="!"),
                InsertTextOp(at=DocPosition("missing", 0), text="?"),
            ],
            selection_after=_caret("p", 6),
            origin="command",
        )

    with pytest.raises(OpError):
        runtime.dispatch(partial_transaction)

    assert _text(runtime) == ["hello"]
    assert runtime.selection == _caret("p", 5)
    assert not runtime.can_undo
    assert runtime.change_log() == ()

    def failing_notify() -> None:
        raise RuntimeError("seam boom")

    seam_runtime = EditorRuntime(
        _doc(_para()),
        seams=RuntimeSeams(notify_change=failing_notify),
    )
    seam_runtime.selection = _caret("p", 5)

    def valid_transaction(_state: Any) -> Transaction:
        return Transaction(
            ops=[InsertTextOp(at=DocPosition("p", 5), text="!")],
            selection_after=_caret("p", 6),
            origin="command",
        )

    with pytest.raises(RuntimeError, match="seam boom"):
        seam_runtime.dispatch(valid_transaction)

    assert _text(seam_runtime) == ["hello"]
    assert seam_runtime.selection == _caret("p", 5)
    assert not seam_runtime.can_undo
    assert not seam_runtime.can_redo
    assert seam_runtime.change_log() == ()


def test_runtime_dispatch_rolls_back_remote_peer_rebases() -> None:
    runtime = EditorRuntime(_doc(_para()))
    runtime.selection = _caret("p", 3)
    runtime.set_peer_presence("site-b", None, _caret("p", 1))
    original_review = runtime.review

    def partial_transaction(_state: Any) -> Transaction:
        return Transaction(
            ops=[
                InsertTextOp(at=DocPosition("p", 0), text="X"),
                InsertTextOp(at=DocPosition("missing", 0), text="?"),
            ],
            selection_after=_caret("p", 4),
            origin="command",
        )

    with pytest.raises(OpError):
        runtime.dispatch(partial_transaction)

    assert _text(runtime) == ["hello"]
    assert runtime._remote_peers["site-b"].selection == _caret("p", 1)
    assert runtime.review is original_review
    assert not runtime.can_undo


def _undo_entry(index: int, *, text: str = "x" * 2000) -> UndoEntry:
    op = InsertTextOp(at=DocPosition("p0", 0), text=f"{index}:{text}")
    return UndoEntry(
        ops=[op],
        inverse_ops=[DeleteRangeOp(block_id="p0", start=0, end=len(op.text))],
        selection_before=None,
        selection_after=None,
        origin="command",
        time=float(index),
    )


def test_undo_manager_caps_history_to_step_budget_keeping_newest() -> None:
    manager = UndoManager()
    expected_steps = 100
    assert undo_module.UNDO_MAX_STEPS == expected_steps
    for index in range(expected_steps + 30):
        manager.record(_undo_entry(index, text="x"))

    assert len(manager._undo_stack) == expected_steps
    oldest = manager._undo_stack[0].ops[0]
    newest = manager._undo_stack[-1].ops[0]
    assert isinstance(oldest, InsertTextOp)
    assert isinstance(newest, InsertTextOp)
    assert oldest.text == "30:x"
    assert newest.text == "129:x"
    popped = manager.pop_undo()
    assert popped is not None
    assert isinstance(popped.ops[0], InsertTextOp)
    assert popped.ops[0].text == "129:x"


def test_undo_manager_enforces_memory_budget_keeping_new_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(undo_module, "UNDO_MAX_BYTES", 1000)
    manager = UndoManager()
    for index in range(3):
        manager.record(_undo_entry(index, text="x" * 4000))

    assert len(manager._undo_stack) == 1
    newest = manager._undo_stack[-1].ops[0]
    assert isinstance(newest, InsertTextOp)
    assert newest.text.startswith("2:")


def _events(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_crash_hooks_use_opt_in_diagnostics_and_delegate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log = tmp_path / "crash.log"
    diagnostics = Diagnostics(log, enabled=True, watchdog=False, stack_timeout_s=0)
    delegated_sys: list[tuple[Any, ...]] = []
    delegated_threads: list[Any] = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: delegated_sys.append(args))
    monkeypatch.setattr(
        threading, "excepthook", lambda args: delegated_threads.append(args)
    )
    monkeypatch.setattr(diagnostics_module, "diag", diagnostics)

    try:
        install_crash_hooks()
        assert sys.excepthook is not sys.__excepthook__
        try:
            raise ValueError("main boom")
        except ValueError as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)

        thread = threading.current_thread()
        try:
            raise RuntimeError("thread boom")
        except RuntimeError as exc:
            args = cast(
                Any,
                SimpleNamespace(
                    exc_type=type(exc),
                    exc_value=exc,
                    exc_traceback=exc.__traceback__,
                    thread=thread,
                ),
            )
            threading.excepthook(args)

        assert len(delegated_sys) == 1
        assert delegated_sys[0][0] is ValueError
        assert len(delegated_threads) == 1
        assert delegated_threads[0].exc_value.args == ("thread boom",)
    finally:
        uninstall_crash_hooks()
        diagnostics.close()

    events = _events(log)
    exceptions = [event for event in events if event["kind"] == "exception"]
    by_label = {event["label"]: event for event in exceptions}
    assert by_label["sys_excepthook"]["exception"] == "ValueError"
    assert "main boom" in by_label["sys_excepthook"]["message"]
    assert "ValueError: main boom" in by_label["sys_excepthook"]["stack"]
    assert by_label["threading_excepthook"]["exception"] == "RuntimeError"
    assert "thread boom" in by_label["threading_excepthook"]["message"]
    assert "RuntimeError: thread boom" in by_label["threading_excepthook"]["stack"]


def test_crash_hooks_with_disabled_diagnostics_create_no_log_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log = tmp_path / "disabled-crash.log"
    diagnostics = Diagnostics(log, enabled=False, watchdog=False)
    delegated: list[str] = []
    monkeypatch.setattr(sys, "excepthook", lambda *args: delegated.append("sys"))
    monkeypatch.setattr(threading, "excepthook", lambda args: delegated.append("thread"))
    monkeypatch.setattr(diagnostics_module, "diag", diagnostics)

    try:
        install_crash_hooks()
        try:
            raise RuntimeError("main off")
        except RuntimeError as exc:
            sys.excepthook(type(exc), exc, exc.__traceback__)
        threading.excepthook(
            cast(
                Any,
                SimpleNamespace(
                    exc_type=RuntimeError,
                    exc_value=RuntimeError("thread off"),
                    exc_traceback=None,
                    thread=threading.current_thread(),
                ),
            )
        )
        assert delegated == ["sys", "thread"]
    finally:
        uninstall_crash_hooks()
        diagnostics.close()

    assert not log.exists()


def test_default_startup_opens_no_network_sockets(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    del qapp
    store = MemoryPreferenceStore()
    store.set_item("sw-first-run-notice-seen", "1")
    set_preference_store(store)
    opened: list[str] = []

    def blocked(*_args: Any, **_kwargs: Any) -> Any:
        opened.append("network")
        raise AssertionError("startup attempted to open a network socket")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", blocked)
    editor = None
    try:
        editor = mount_editor(
            _doc(_para(text="Offline startup")),
            view=ViewOptions(zoom=1.0),
            ribbon=True,
        )
        editor.show_window(900, 700)
        QApplication.processEvents()
        assert editor.window.isVisible()
    finally:
        if editor is not None:
            editor.destroy()
            editor.window.deleteLater()
            QApplication.processEvents()
        reset_preference_store()
    assert opened == []
