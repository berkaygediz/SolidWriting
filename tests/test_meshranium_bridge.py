# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip real local IPC from the Settings diagnostics surface."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from e2e_helpers import build as build
from PySide6.QtNetwork import QLocalServer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from solidwriting.integrations.meshranium.protocol import MeshraniumEnvelope
from solidwriting.ui.meshranium_connect import DiagnosticsPanel, EditorBridge, PipeRequest


def test_settings_meshranium_diagnostics_runs_loopback_ping(build: Any, tmp_path: Path) -> None:
    if os.environ.get("SOLIDWRITING_IPC_TEST_CHILD") != "1":
        env = dict(os.environ, SOLIDWRITING_IPC_TEST_CHILD="1")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", __file__],
            env=env, capture_output=True, text=True, timeout=60, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return
    editor = build()
    endpoint = (
        rf"\\.\pipe\solidwriting-test-{uuid4().hex}"
        if sys.platform == "win32"
        else str(tmp_path / "connect.sock")
    )
    # Windows AppContainer / restricted-token sandboxes reject explicit DACL creation
    # on ephemeral test named pipes, so use default ACLs on Windows.
    option = (
        QLocalServer.SocketOption.NoOptions
        if sys.platform == "win32"
        else QLocalServer.SocketOption.UserAccessOption
    )
    bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option)
    bridge.policy.grant_consent("connect")
    bridge.policy.allow_path("connect", tmp_path)
    bridge.policy.grant_consent("solidwriting")
    bridge.policy.allow_path("solidwriting", tmp_path)
    editor._meshranium_bridge = bridge
    editor.window.show()
    editor._ribbon_ctl.open_settings()
    handle = editor._ribbon_ctl._settings_dlg
    try:
        handle.window.search_input.setText("Meshranium")
        panel = handle.window.findChild(DiagnosticsPanel)
        assert panel is not None and panel.isVisible()
        bridge.policy.set_app_allowed("solidwriting", True)
        bridge.policy.set_app_allowed("connect", True)
        assert bridge.policy.allowed_apps["solidwriting"] is True
        assert bridge.policy.allowed_apps["connect"] is True
        panel._toggle_btn.click()

        def wait_for(predicate: Any) -> None:
            for _ in range(150):
                if predicate():
                    return
                QTest.qWait(20)
            assert predicate(), (bridge.detail, panel._reply_summary.text())

        wait_for(lambda: bridge.listening)
        assert not any("demo" in b.text().lower() for b in panel.findChildren(QPushButton))
        next(b for b in panel.findChildren(QPushButton) if b.text() == "Test Connection").click()
        wait_for(lambda: panel._reply_summary.text().startswith("Connection works."))
        assert any(
            e.action == "ping" and e.status == "ok" for e in bridge.audit_log.entries()
        )

        doc_replies: list[dict[str, Any]] = []
        doc_req = MeshraniumEnvelope(
            v=1,
            id="real-doc-req",
            origin="desktop",
            app="solidwriting",
            action="documentize",
            payload={
                "title": "Meshranium Production Brief",
                "body_markdown": "## Delivery\n\nStructured delivery works.",
            },
        )
        doc_pipe = PipeRequest(endpoint, doc_req, panel, auth_token=bridge.self_auth_token)
        doc_pipe.finished.connect(lambda response, _ms: doc_replies.append(response))
        doc_pipe.start()
        wait_for(lambda: doc_replies)
        assert doc_replies[0]["status"] == "ok", doc_replies[0]
        if doc_replies[0].get("data", {}).get("pending_consent"):
            popup = getattr(editor, "_meshranium_consent_popup", None)
            if popup is not None and popup.isVisible():
                popup.apply_btn.click()
                QTest.qWait(20)
        assert editor.active_document_title() == "Meshranium Production Brief"
        assert "Structured delivery works." in editor.current_plain_text()

        word_replies: list[dict[str, Any]] = []
        word_req = MeshraniumEnvelope(
            v=1,
            id="real-word-req",
            origin="desktop",
            app="solidwriting",
            action="share_word_to_solidwriting",
            payload={
                "word": "quill",
                "definition": "A pen made from a feather.",
                "examples": ["Write with a quill."],
                "source": "Lexicon",
            },
        )
        word_pipe = PipeRequest(endpoint, word_req, panel, auth_token=bridge.self_auth_token)
        word_pipe.finished.connect(lambda response, _ms: word_replies.append(response))
        word_pipe.start()
        wait_for(lambda: word_replies)
        assert word_replies[0]["status"] == "ok"
        assert "A pen made from a feather." in editor.current_plain_text()

        confirm = handle.row("sw-meshranium-confirm-files")
        confirm.buttons[0].click()
        fixture = tmp_path / "incoming.md"
        fixture.write_text("# Incoming note", encoding="utf-8")
        replies: list[dict[str, Any]] = []
        file_request = MeshraniumEnvelope(
            v=1, id="synthetic-file", origin="desktop", app="solidwriting", action="send_file",
            payload={"file": {"path": str(fixture)}},
        )
        transfer = PipeRequest(endpoint, file_request, panel, auth_token=bridge.self_auth_token)
        transfer.finished.connect(lambda response, _ms: replies.append(response))
        transfer.start()
        wait_for(lambda: replies)
        assert replies[0]["status"] == "ok", replies[0]
        assert editor.current_plain_text() == "Incoming note"

        panel._toggle_btn.click()
        wait_for(lambda: not bridge.listening)
    finally:
        if bridge.listening and panel._toggle_btn is not None:
            panel._toggle_btn.click()
        confirm = handle.row("sw-meshranium-confirm-files")
        if confirm is not None:
            confirm.buttons[0].click()
        handle.close()
        bridge.shutdown()
        editor.window.close()
