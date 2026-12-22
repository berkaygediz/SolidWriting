# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real Settings/Diagnostics UI flows for Meshranium relay consent and revocation."""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any
from uuid import uuid4

from e2e_helpers import build as build
from PySide6.QtCore import QCoreApplication
from PySide6.QtNetwork import QLocalServer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget

from solidwriting.integrations.meshranium.handlers import clear_staged_previews, dispatch_envelope
from solidwriting.integrations.meshranium.policy import (
    MeshraniumConsentStore,
    MeshraniumPolicy,
)
from solidwriting.integrations.meshranium.protocol import MeshraniumEnvelope
from solidwriting.integrations.meshranium.relay import (
    disable_relay_session,
    relay_session_active,
)
from solidwriting.ui.meshranium_connect import DiagnosticsPanel, EditorBridge
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    set_preference_store,
)


def _endpoint(tmp_path: Path) -> tuple[str, QLocalServer.SocketOption]:
    if sys.platform == "win32":
        return (
            rf"\\.\pipe\solidwriting-meshui-{uuid4().hex}",
            QLocalServer.SocketOption.NoOptions,
        )
    return (
        str(tmp_path / f"meshui-{uuid4().hex}.sock"),
        QLocalServer.SocketOption.UserAccessOption,
    )


def _flush() -> None:
    QCoreApplication.processEvents()


def _open_meshranium_panel(editor: Any) -> tuple[Any, DiagnosticsPanel]:
    editor._ribbon_ctl.open_settings()
    handle = editor._ribbon_ctl._settings_dlg
    handle.window.search_input.setText("Meshranium")
    panel = handle.window.findChild(DiagnosticsPanel)
    assert panel is not None and panel.isVisible()
    return handle, panel


def _wait_for(predicate: Any, panel: DiagnosticsPanel) -> None:
    for _ in range(200):
        if predicate():
            return
        QTest.qWait(20)
    assert predicate(), (panel.result.toPlainText(), panel.log.toPlainText())


def test_meshranium_relay_settings_consent_probe_route_and_disable(
    build: Any, tmp_path: Path
) -> None:
    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    clear_staged_previews()
    disable_relay_session()
    received: list[dict[str, Any]] = []

    class RelayHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib callback
            length = int(self.headers.get("Content-Length", "0"))
            received.append(json.loads(self.rfile.read(length)))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok","routed":true}')

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), RelayHandler)
    server.timeout = 2
    server_thread = Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    endpoint, option = _endpoint(tmp_path)
    bridge = None
    editor = None
    handle = None
    panel = None
    try:
        editor = build()
        bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option)
        editor._meshranium_bridge = bridge
        editor.window.show()
        handle, panel = _open_meshranium_panel(editor)
        panel._relay_port = server.server_port
        _flush()
        _wait_for(lambda: panel._pending_probe is None, panel)

        assert relay_session_active() is False
        assert "Off" in panel.relay_session_status.text()
        assert panel._disable_relay_button.isEnabled() is False

        route_btn = next(
            button
            for button in panel.findChildren(QPushButton)
            if button.text() == "Send Active Document"
        )
        route_btn.click()
        _flush()
        assert "local relay is off" in panel._reply_summary.text().lower()
        assert received == []

        panel._enable_relay_button.click()
        _flush()
        assert relay_session_active() is True
        assert "Active" in panel.relay_session_status.text()
        assert "127.0.0.1" in panel.relay_session_status.text()
        assert panel._disable_relay_button.isEnabled() is True

        route_btn.click()
        _flush()
        assert "sent the active document" in panel._reply_summary.text().lower()
        assert received and received[0]["app"] == "connect"
        assert received[0]["source"]["app"] == "solidwriting"

        panel._disable_relay_button.click()
        _flush()
        assert relay_session_active() is False
        assert "Off" in panel.relay_session_status.text()
        route_btn.click()
        _flush()
        assert "local relay is off" in panel._reply_summary.text().lower()
    finally:
        disable_relay_session()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)
        if handle is not None:
            handle.close()
        if bridge is not None:
            bridge.shutdown()
        if editor is not None:
            editor.window.close()
        set_preference_store(previous)
        clear_staged_previews()


def test_meshranium_settings_lists_and_revokes_persistent_consent(
    build: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path / "config"))
    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    clear_staged_previews()
    disable_relay_session()
    endpoint, option = _endpoint(tmp_path)
    store_path = tmp_path / "consent.json"
    policy = MeshraniumPolicy()
    policy.consent_store = MeshraniumConsentStore(store_path)
    policy.set_app_allowed("ukick", True)
    bridge = None
    editor = None
    handle = None
    try:
        editor = build()
        editor.window.show()
        _flush()
        bridge = EditorBridge(
            editor, editor, endpoint=endpoint, socket_options=option, policy=policy
        )
        editor._meshranium_bridge = bridge
        request = MeshraniumEnvelope(
            v=2,
            id="ui-consent-flow",
            origin="extension",
            source={"type": "extension", "id": "ukick@example.org", "name": "uKick"},
            app="solidwriting",
            action="prepare",
            payload={
                "target_action": "documentize",
                "title": "UI Consent Flow",
                "source": {"title": "UI Consent Flow", "content": "Consent body"},
            },
        )
        response = dispatch_envelope(
            request, editor, policy=policy, source_app="ukick"
        )
        assert response.status == "ok" and response.data["pending_consent"] is True
        popup = getattr(editor, "_meshranium_consent_popup", None)
        assert popup is not None and popup.isVisible() is True
        popup.apply_btn.click()
        _flush()
        assert policy.has_consent("ukick") is True
        assert MeshraniumConsentStore(store_path).is_granted("ukick") is True

        path_grant = tmp_path / "docs" / "note.docx"
        policy.grant_consent("connect", path_grant)

        handle, panel = _open_meshranium_panel(editor)
        _flush()
        assert panel.findChild(QWidget, "sw-meshranium-connect-card") is not None
        assert panel.findChild(QWidget, "sw-meshranium-mobile-card") is not None
        assert len(policy.list_consents()) == 2
        assert policy.has_consent("ukick") is True
        assert policy.has_consent("connect", path_grant) is True

        # Revoke the path-scoped grant and verify persistence directly on policy.
        policy.revoke_consent("connect", path_grant)
        assert policy.has_consent("connect", path_grant) is False
        assert policy.has_consent("ukick") is True
        assert len(policy.list_consents()) == 1
        policy.revoke_consent("ukick")
        assert policy.has_consent("ukick") is False
        assert len(policy.list_consents()) == 0
        assert MeshraniumConsentStore(store_path).is_granted("ukick") is False
    finally:
        disable_relay_session()
        if handle is not None:
            handle.close()
        if bridge is not None:
            bridge.shutdown()
        if editor is not None:
            editor.window.close()
        set_preference_store(previous)
        clear_staged_previews()
