# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Security defaults and integration hardening regression tests."""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import threading
import time
import uuid
from multiprocessing.connection import Client as MpClient
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from solidwriting.cli import main as cli_main
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.integrations import local_automation
from solidwriting.integrations.ipc_security import (
    endpoint_token_name,
    get_or_create_endpoint_token,
    read_token,
)
from solidwriting.integrations.live_ipc import (
    LiveMcpPipeServer,
    send_live_request,
)
from solidwriting.integrations.mcp_server import McpServer, serve_stdio
from solidwriting.integrations.meshranium import client as mesh_client
from solidwriting.integrations.meshranium import handlers as mesh_handlers
from solidwriting.integrations.meshranium.handlers import (
    approve_staged_preview,
    clear_staged_previews,
    dispatch_envelope,
)
from solidwriting.integrations.meshranium.policy import (
    MeshraniumConsentStore,
    MeshraniumPolicy,
)
from solidwriting.integrations.meshranium.protocol import (
    PROTOCOL_VERSION,
    MeshraniumEnvelope,
    MeshraniumResponse,
    decode_frame,
    encode_frame,
)
from solidwriting.integrations.meshranium.relay import (
    disable_relay_session,
    enable_relay_session,
    probe_relay,
    relay_session_active,
    summarize_at_loopback,
)
from solidwriting.integrations.meshranium.server import (
    MeshraniumIpcServer,
    _win_read_exact,
    _win_write_all,
)
from solidwriting.integrations.meshranium.transport import TransportIdentity
from solidwriting.model.document import Document
from solidwriting.ui.live_mcp_bridge import LiveMcpQtBridge
from solidwriting.ui.meshranium_connect import EditorBridge, PipeRequest
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    set_preference_store,
)


@pytest.fixture(autouse=True)
def _reset_security_state() -> Any:
    clear_staged_previews()
    disable_relay_session()
    yield
    clear_staged_previews()
    disable_relay_session()


@pytest.fixture
def runtime_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "runtime"
    monkeypatch.setenv("SOLIDWRITING_RUNTIME_DIR", str(path))
    return path


class _Bridge:
    def __init__(self) -> None:
        self.opened_docs: list[tuple[Document, str]] = []
        self.opened_files: list[Path] = []
        self.queued: list[Any] = []
        self.fail_next_open = False

    def open_document_from_meshranium(self, doc: Document, title: str) -> None:
        if self.fail_next_open:
            self.fail_next_open = False
            raise RuntimeError("simulated apply failure")
        self.opened_docs.append((doc, title))

    def open_file_from_meshranium(self, path: Path) -> None:
        self.opened_files.append(path)

    def current_plain_text(self) -> str:
        return "Synthetic text"

    def active_document_title(self) -> str:
        return "Synthetic title"

    def active_document_stats(self) -> dict[str, int]:
        return {"blocks": 1}

    def queue_meshranium_consent(self, item: Any) -> None:
        self.queued.append(item)


def _env(action: str, *, origin: str = "desktop", source: dict[str, Any] | None = None,
         payload: dict[str, Any] | None = None, v: int = 1, req_id: str = "req-1",
         app: str = "solidwriting") -> MeshraniumEnvelope:
    return MeshraniumEnvelope(
        v=v,
        id=req_id,
        origin=origin,
        app=app,
        action=action,
        payload=payload or {},
        source=source or {},
    )


def _allowed_policy(app: str = "connect", *, consent: bool = True) -> MeshraniumPolicy:
    policy = MeshraniumPolicy()
    policy.set_app_allowed(app, True)
    if consent:
        policy.grant_consent(app)
    return policy


def _unique_endpoint(tmp_path: Path, prefix: str = "swsec") -> str:
    uid = uuid.uuid4().hex[:10]
    if sys.platform == "win32":
        return rf"\\.\pipe\solidwriting_{prefix}_{uid}"
    return str(tmp_path / f"{prefix}_{uid}.sock")


def _docx_bytes() -> bytes:
    res = write_docx(DocumentBuilder.create().paragraph("Hello").build())
    return res.bytes if hasattr(res, "bytes") else bytes(res)


def _echo_response(env: MeshraniumEnvelope) -> MeshraniumResponse:
    return MeshraniumResponse(id=env.id, status="ok", data={"action": env.action})


# ---------------------------------------------------------------------------
# Meshranium policy, consent, path allowlists
# ---------------------------------------------------------------------------


def test_meshranium_policy_defaults_deny_all_apps() -> None:
    policy = MeshraniumPolicy()
    assert policy.allow_unknown_apps is False
    assert policy.allowed_apps
    assert all(value is False for value in policy.allowed_apps.values())
    for app in ("ukick", "mobile", "connect", "llm", "solidwriting"):
        env = _env("ping", source={"app": app})
        assert policy.is_allowed(env, source_app=app) == (False, "permission_denied")
    env = _env("ping", source={"app": "mystery"})
    assert policy.is_allowed(env, source_app="mystery") == (False, "permission_denied")
    policy.set_app_allowed("ukick", True)
    assert policy.is_allowed(env, source_app="ukick") == (True, None)
    assert policy.is_allowed(env, source_app="mobile") == (False, "permission_denied")


def test_meshranium_policy_corrupt_json_fails_closed() -> None:
    policy = MeshraniumPolicy.from_json("{not json")
    assert policy.load_warning
    assert all(value is False for value in policy.allowed_apps.values())
    assert policy.allow_unknown_apps is False
    env = _env("ping", source={"app": "ukick"})
    assert policy.is_allowed(env, source_app="ukick") == (False, "permission_denied")

    partial = MeshraniumPolicy.from_json(
        '{"allowed_apps":{"ukick":true},"allow_unknown_apps":"true"}'
    )
    assert partial.allowed_apps["ukick"] is True
    assert partial.allow_unknown_apps is False
    assert partial.load_warning


def test_meshranium_policy_string_false_is_false() -> None:
    policy = MeshraniumPolicy.from_json(
        '{"allowed_apps":{"ukick":"false","mobile":"true","connect":1}}'
    )
    assert policy.allowed_apps["ukick"] is False
    assert policy.allowed_apps["mobile"] is False
    assert policy.allowed_apps["connect"] is False
    assert policy.load_warning


def test_meshranium_policy_paths_and_persistent_consent_records(tmp_path: Path) -> None:
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    inside = allowed_root / "sub" / "doc.docx"
    outside = tmp_path / "outside" / "doc.docx"
    policy = _allowed_policy("connect")
    policy.allow_path("connect", allowed_root)
    restored_policy = MeshraniumPolicy.from_json(policy.to_json())
    assert restored_policy.is_path_allowed("connect", inside) is True
    assert policy.is_path_allowed("connect", inside) is True
    assert policy.is_path_allowed("connect", outside) is False
    assert policy.revoke_path("connect", allowed_root) is True
    assert policy.is_path_allowed("connect", inside) is False

    store_path = tmp_path / "consent.json"
    store = MeshraniumConsentStore(store_path)
    policy.consent_store = store
    document = tmp_path / "docs" / "note.docx"
    policy.grant_consent("ukick", document)
    assert policy.is_path_allowed("ukick", document) is True
    assert policy.is_path_allowed("ukick", tmp_path / "docs" / "other.docx") is False
    grants = policy.list_consents()
    assert [(g.app, g.path) for g in grants] == [("ukick", str(document.resolve()))]

    reloaded_store = MeshraniumConsentStore(store_path)
    assert reloaded_store.is_granted("ukick", document) is True
    assert policy.revoke_consent("ukick", document) is True
    assert policy.revoke_consent("ukick", document) is False
    assert MeshraniumConsentStore(store_path).is_granted("ukick", document) is False
    reloaded_store.grant("ukick", document)
    assert reloaded_store.revoke("ukick", document) is True
    assert MeshraniumConsentStore(store_path).is_granted("ukick", document) is False


def test_meshranium_dispatch_enforces_policy_without_ui_listener() -> None:
    bridge = _Bridge()
    env = _env(
        "documentize",
        origin="extension",
        source={"app": "ukick", "name": "uKick"},
        payload={"source": {"title": "Title", "content": "Body"}},
    )
    response = dispatch_envelope(env, bridge, policy=MeshraniumPolicy(), source_app="ukick")
    assert response.status == "error"
    assert response.code == "permission_denied"
    assert bridge.opened_docs == []

    allowed_policy = _allowed_policy("ukick", consent=False)
    bridge.queue_meshranium_consent = None  # type: ignore[method-assign]
    missing_consent = dispatch_envelope(
        env, bridge, policy=allowed_policy, source_app="ukick"
    )
    assert missing_consent.status == "error"
    assert missing_consent.code == "permission_denied"
    assert bridge.opened_docs == []


def test_meshranium_ping_respects_blocked_source() -> None:
    bridge = _Bridge()
    policy = MeshraniumPolicy()
    env = _env("ping", origin="extension", source={"app": "ukick"})
    denied = dispatch_envelope(env, bridge, policy=policy, source_app="ukick")
    assert denied.status == "error"
    assert denied.code == "permission_denied"
    policy.set_app_allowed("ukick", True)
    allowed = dispatch_envelope(env, bridge, policy=policy, source_app="ukick")
    assert allowed.status == "ok"


def test_meshranium_source_identity_not_client_asserted() -> None:
    bridge = _Bridge()
    policy = _allowed_policy("connect", consent=True)
    policy.set_app_allowed("ukick", False)
    env = _env(
        "documentize",
        origin="extension",
        source={"app": "ukick", "name": "uKick"},
        payload={"source": {"title": "Identity", "content": "Body"}},
    )
    allowed = dispatch_envelope(env, bridge, policy=policy, source_app="connect")
    assert allowed.status == "ok"
    assert len(bridge.opened_docs) == 1
    denied = dispatch_envelope(env, bridge, policy=policy, source_app="ukick")
    assert denied.status == "error" and denied.code == "permission_denied"
    missing_identity = dispatch_envelope(env, bridge, policy=policy)
    assert missing_identity.status == "error"
    assert missing_identity.code == "permission_denied"
    permissive = MeshraniumPolicy()
    permissive.allow_unknown_apps = True
    assert permissive.is_allowed(env) == (False, "permission_denied")


def test_meshranium_bridge_transport_identity_rejects_spoofed_source_and_lan() -> None:
    host = _Bridge()
    policy = MeshraniumPolicy()
    policy.set_app_allowed("ukick", True)
    policy.grant_consent("ukick")
    parent = QObject()
    bridge = EditorBridge(
        host,
        parent,
        endpoint=_unique_pipe_name(),
        policy=policy,
        auth_token="secret-token",
        transport_source_app="connect",
        transport_origin="local",
    )
    try:
        bridge.enabled = True
        replies: list[MeshraniumResponse] = []
        bridge._reply.connect(lambda _token, reply: replies.append(reply))

        spoofed_source = MeshraniumEnvelope(
            v=1,
            id="spoof-source",
            origin="desktop",
            app="solidwriting",
            action="documentize",
            payload={"source": {"title": "Spoof", "content": "Body"}},
            source={"app": "ukick"},
            auth="secret-token",
        )
        bridge._deliver(1, spoofed_source)
        assert replies and replies[-1].status == "error"
        assert replies[-1].code == "permission_denied"
        assert host.opened_docs == []

        # Once the trusted transport identity (connect) is allowed, the same
        # envelope claiming ukick is authorized by transport identity only.
        policy.set_app_allowed("connect", True)
        policy.grant_consent("connect")
        replies.clear()
        bridge._deliver(2, spoofed_source)
        assert replies and replies[-1].status == "ok"
        assert len(host.opened_docs) == 1

        # A remote trusted transport cannot bypass the LAN gate with origin=desktop.
        spoofed_origin = MeshraniumEnvelope(
            v=1,
            id="spoof-origin",
            origin="desktop",
            app="solidwriting",
            action="ping",
            auth="secret-token",
        )
        replies.clear()
        bridge._deliver(3, spoofed_origin, TransportIdentity("connect", origin="lan"))
        assert replies and replies[-1].status == "error"
        assert replies[-1].code == "peer_not_allowed"
        bridge.allow_lan_peers = True
        replies.clear()
        bridge._deliver(4, spoofed_origin, TransportIdentity("connect", origin="lan"))
        assert replies and replies[-1].status == "ok"
    finally:
        bridge.shutdown()
        parent.deleteLater()
        QTest.qWait(10)


def test_meshranium_server_handler_uses_trusted_transport_identity() -> None:
    seen: list[tuple[str, str, str]] = []

    def handler(
        env: MeshraniumEnvelope, transport: TransportIdentity
    ) -> MeshraniumResponse:
        seen.append((env.id, transport.source_app, transport.origin))
        return _echo_response(env)

    server = MeshraniumIpcServer(
        handler,
        endpoint=_unique_pipe_name(),
        auth_token="secret",
        transport_identity=TransportIdentity("connect", origin="local"),
    )
    spoofed = MeshraniumEnvelope(
        v=1,
        id="server-spoof",
        origin="relay",
        app="solidwriting",
        action="ping",
        source={"app": "ukick"},
        auth="secret",
    )
    reply, _ = decode_frame(server.handle_raw_frame(encode_frame(spoofed.to_dict())))
    assert reply["status"] == "ok"
    assert seen == [("server-spoof", "connect", "local")]

    host = _Bridge()
    policy = MeshraniumPolicy()
    policy.set_app_allowed("ukick", True)
    policy.grant_consent("ukick")

    def dispatch_handler(
        env: MeshraniumEnvelope, transport: TransportIdentity
    ) -> MeshraniumResponse:
        return dispatch_envelope(
            env, host, policy=policy, source_app=transport.source_app
        )

    dispatch_server = MeshraniumIpcServer(
        dispatch_handler,
        endpoint=_unique_pipe_name(),
        auth_token="secret",
        transport_source_app="connect",
    )
    doc_spoof = MeshraniumEnvelope(
        v=1,
        id="server-doc-spoof",
        origin="desktop",
        app="solidwriting",
        action="documentize",
        payload={"source": {"title": "Spoof", "content": "Body"}},
        source={"app": "ukick"},
        auth="secret",
    )
    denied_obj, _ = decode_frame(
        dispatch_server.handle_raw_frame(encode_frame(doc_spoof.to_dict()))
    )
    assert denied_obj["status"] == "error"
    assert denied_obj["code"] == "permission_denied"
    assert host.opened_docs == []


def test_meshranium_missing_consent_callback_denies_action() -> None:
    bridge = _Bridge()
    bridge.queue_meshranium_consent = None  # type: ignore[method-assign]
    policy = _allowed_policy("connect", consent=False)
    env = _env(
        "documentize",
        origin="desktop",
        payload={"source": {"title": "No Callback", "content": "Body"}},
    )
    response = dispatch_envelope(env, bridge, policy=policy, source_app="connect")
    assert response.status == "error"
    assert response.code == "permission_denied"
    assert bridge.opened_docs == []


def test_meshranium_v1_desktop_origin_requires_consent() -> None:
    bridge = _Bridge()
    policy = _allowed_policy("connect", consent=False)
    env = _env(
        "documentize",
        origin="desktop",
        payload={"source": {"title": "Desktop Draft", "content": "Body"}},
    )
    response = dispatch_envelope(env, bridge, policy=policy, source_app="connect")
    assert response.status == "ok"
    assert response.data["pending_consent"] is True
    assert bridge.opened_docs == []
    assert len(bridge.queued) == 1
    token = response.data["preview_token"]
    commit_env = _env(
        "commit",
        origin="desktop",
        payload={"preview_token": token, "target": "new_document"},
    )
    denied = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert denied.status == "error" and denied.code == "permission_denied"
    assert approve_staged_preview(token) is True
    committed = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert committed.status == "ok"
    assert len(bridge.opened_docs) == 1


def test_meshranium_commit_requires_recorded_user_consent() -> None:
    bridge = _Bridge()
    policy = _allowed_policy("connect", consent=False)
    request = _env(
        "prepare",
        origin="extension",
        payload={
            "target_action": "documentize",
            "title": "Prepared",
            "source": {"title": "Prepared", "content": "Body"},
        },
    )
    prepared = dispatch_envelope(request, bridge, policy=policy, source_app="connect")
    assert prepared.status == "ok" and prepared.data["pending_consent"] is True
    token = prepared.data["preview_token"]
    commit_env = _env(
        "commit",
        origin="extension",
        payload={"preview_token": token, "target": "new_document"},
    )
    denied = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert denied.status == "error" and denied.code == "permission_denied"
    assert bridge.opened_docs == []
    assert approve_staged_preview(token) is True
    applied = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert applied.status == "ok" and len(bridge.opened_docs) == 1
    duplicate = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert duplicate.status == "error" and duplicate.code == "conflict"


def test_meshranium_commit_failure_does_not_mark_token_committed() -> None:
    bridge = _Bridge()
    policy = _allowed_policy("connect", consent=False)
    request = _env(
        "prepare",
        origin="extension",
        payload={
            "target_action": "documentize",
            "title": "Retryable",
            "source": {"title": "Retryable", "content": "Body"},
        },
    )
    prepared = dispatch_envelope(request, bridge, policy=policy, source_app="connect")
    token = prepared.data["preview_token"]
    assert approve_staged_preview(token) is True
    commit_env = _env(
        "commit",
        origin="extension",
        payload={"preview_token": token, "target": "new_document"},
    )
    bridge.fail_next_open = True
    failed = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert failed.status == "error" and failed.code == "app_error"
    retried = dispatch_envelope(commit_env, bridge, policy=policy, source_app="connect")
    assert retried.status == "ok" and len(bridge.opened_docs) == 1


def test_meshranium_staged_previews_ttl_swept_and_capped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bridge = _Bridge()
    policy = _allowed_policy("connect", consent=False)
    now = [1000.0]
    monkeypatch.setattr(mesh_handlers, "monotonic", lambda: now[0])
    request = _env(
        "prepare",
        origin="extension",
        payload={
            "target_action": "documentize",
            "title": "Cap",
            "source": {"title": "Cap", "content": "Body"},
        },
    )
    tokens: list[str] = []
    for _ in range(mesh_handlers._MAX_STAGED_PREVIEWS + 5):
        response = dispatch_envelope(request, bridge, policy=policy, source_app="connect")
        assert response.status == "ok"
        tokens.append(response.data["preview_token"])
        now[0] += 0.01
    assert len(mesh_handlers._STAGED_PREVIEWS) <= mesh_handlers._MAX_STAGED_PREVIEWS
    now[0] += mesh_handlers._PREVIEW_TTL_SECONDS + 1.0
    expired = dispatch_envelope(
        _env(
            "commit",
            origin="extension",
            payload={"preview_token": tokens[-1], "target": "new_document"},
        ),
        bridge,
        policy=policy,
        source_app="connect",
    )
    assert expired.status == "error" and expired.code == "conflict"
    assert len(mesh_handlers._STAGED_PREVIEWS) == 0


def test_meshranium_documentize_rejects_path_outside_allowlist(tmp_path: Path) -> None:
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    outside = tmp_path / "outside.docx"
    outside.write_bytes(_docx_bytes())
    policy = _allowed_policy("connect", consent=True)
    policy.allow_path("connect", allowed_root)
    bridge = _Bridge()
    env = _env(
        "documentize",
        origin="desktop",
        payload={"source": {"file": {"path": str(outside)}}},
    )
    response = dispatch_envelope(env, bridge, policy=policy, source_app="connect")
    assert response.status == "error"
    assert response.code == "permission_denied"
    assert bridge.opened_docs == []


def test_meshranium_convert_output_restricted_and_atomic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    policy = _allowed_policy("connect", consent=True)
    policy.allow_path("connect", allowed_root)
    bridge = _Bridge()
    target = allowed_root / "report.docx"
    request = _env(
        "convert_and_return",
        origin="desktop",
        payload={
            "title": "Report",
            "body_markdown": "# Report\n\nBody.",
            "target_format": "docx",
            "output_path": str(target),
        },
    )
    ok = dispatch_envelope(request, bridge, policy=policy, source_app="connect")
    assert ok.status == "ok"
    assert target.is_file()

    outside = tmp_path / "escaped.docx"
    escaped_request = _env(
        "convert_and_return",
        origin="desktop",
        payload={
            "title": "Escaped",
            "body_markdown": "Body.",
            "target_format": "docx",
            "output_path": str(outside),
        },
    )
    denied = dispatch_envelope(escaped_request, bridge, policy=policy, source_app="connect")
    assert denied.status == "error" and denied.code == "permission_denied"
    assert not outside.exists()

    existing = allowed_root / "keep.docx"
    existing.write_bytes(b"ORIGINAL")
    from solidwriting.formats import export_pipeline

    def failing_export(doc: Any, fmt: str, path: Any, **kwargs: Any) -> Any:
        del doc, fmt, kwargs
        Path(path).write_bytes(b"PARTIAL")
        raise RuntimeError("simulated export failure")

    monkeypatch.setattr(export_pipeline, "run_export_to_path", failing_export)
    failing_request = _env(
        "convert_and_return",
        origin="desktop",
        payload={
            "title": "Keep",
            "body_markdown": "Body.",
            "target_format": "docx",
            "output_path": str(existing),
        },
    )
    failed = dispatch_envelope(failing_request, bridge, policy=policy, source_app="connect")
    assert failed.status == "error"
    assert existing.read_bytes() == b"ORIGINAL"
    assert not list(allowed_root.glob(".keep.docx.*.tmp"))


def test_meshranium_send_file_checks_actual_path_extension(tmp_path: Path) -> None:
    policy = _allowed_policy("connect", consent=True)
    policy.allow_path("connect", tmp_path)
    sneaky = tmp_path / "payload.exe"
    sneaky.write_bytes(b"MZ")
    bridge = _Bridge()
    env = _env(
        "send_file",
        origin="desktop",
        payload={"source": {"file": {"name": "looks_safe.txt", "path": str(sneaky)}}},
    )
    response = dispatch_envelope(env, bridge, policy=policy, source_app="connect")
    assert response.status == "error"
    assert bridge.opened_files == []


# ---------------------------------------------------------------------------
# Meshranium transport/relay hardening
# ---------------------------------------------------------------------------


def test_meshranium_server_requires_token_and_rejects_unauthorized() -> None:
    seen: list[str] = []

    def handler(env: MeshraniumEnvelope) -> MeshraniumResponse:
        seen.append(env.id)
        return _echo_response(env)

    server = MeshraniumIpcServer(handler, endpoint=_unique_pipe_name(), auth_token="secret-token")
    for auth in ("", "wrong-token"):
        env = MeshraniumEnvelope(
            v=1, id="auth-1", origin="desktop", app="solidwriting", action="ping", auth=auth
        )
        reply, _ = decode_frame(server.handle_raw_frame(encode_frame(env.to_dict())))
        assert reply["status"] == "error"
        assert reply["code"] == "unauthorized"
    assert seen == []
    valid = MeshraniumEnvelope(
        v=1, id="auth-2", origin="desktop", app="solidwriting", action="ping",
        auth="secret-token",
    )
    reply, _ = decode_frame(server.handle_raw_frame(encode_frame(valid.to_dict())))
    assert reply["status"] == "ok"
    assert seen == ["auth-2"]


def _unique_pipe_name() -> str:
    return rf"\\.\pipe\solidwriting_swsec_{uuid.uuid4().hex[:10]}"


def test_meshranium_client_rejects_mismatched_response_id_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_roundtrip(endpoint: str, framed: bytes, *, timeout: float) -> bytes:
        del endpoint, framed, timeout
        return encode_frame(
            {"v": 99, "id": "different-id", "status": "ok", "data": {}}
        )

    monkeypatch.setattr(mesh_client, "_roundtrip_unix_socket", fake_roundtrip)
    env = MeshraniumEnvelope(
        v=PROTOCOL_VERSION, id="client-id", origin="desktop", app="solidwriting", action="ping"
    )
    with pytest.raises(ValueError, match="mismatched"):
        mesh_client.send_envelope_sync(env, endpoint="/nonexistent/socket", auth_token="tok")


def test_meshranium_server_start_stop_unblocks(tmp_path: Path, runtime_dir: Path) -> None:
    endpoint = _unique_endpoint(tmp_path, "meshstop")
    server = MeshraniumIpcServer(_echo_response, endpoint=endpoint, auth_token="tok")
    assert server.start(wait_ready_s=2.0) is True
    started = time.monotonic()
    server.stop()
    elapsed = time.monotonic() - started
    assert elapsed < 1.5
    assert not server.running


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX Unix socket permissions")
def test_meshranium_unix_socket_is_user_only_and_no_unlink_race(
    tmp_path: Path, runtime_dir: Path
) -> None:
    endpoint = _unique_endpoint(tmp_path, "meshsock")
    victim = tmp_path / "victim.txt"
    victim.write_text("keep", encoding="utf-8")
    os.symlink(victim, endpoint)
    server = MeshraniumIpcServer(_echo_response, endpoint=endpoint, auth_token="tok")
    try:
        assert server.start(wait_ready_s=1.0) is False
        assert victim.read_text(encoding="utf-8") == "keep"
        assert os.path.islink(endpoint)
    finally:
        server.stop()
    os.unlink(endpoint)
    assert server.start(wait_ready_s=2.0) is True
    try:
        assert (os.stat(endpoint).st_mode & 0o777) == 0o600
    finally:
        server.stop()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX Unix socket accept loop")
def test_meshranium_unix_slow_client_does_not_block_accept(
    tmp_path: Path, runtime_dir: Path
) -> None:
    endpoint = _unique_endpoint(tmp_path, "meshslow")
    server = MeshraniumIpcServer(
        _echo_response, endpoint=endpoint, auth_token="tok", request_timeout=1.0
    )
    assert server.start(wait_ready_s=2.0) is True
    slow = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        slow.connect(endpoint)
        reply = mesh_client.send_envelope_sync(
            MeshraniumEnvelope(
                v=1, id="fast", origin="desktop", app="solidwriting", action="ping"
            ),
            endpoint=endpoint,
            timeout=2.0,
            auth_token="tok",
        )
        assert reply.status == "ok" and reply.id == "fast"
    finally:
        slow.close()
        server.stop()


def test_meshranium_windows_pipe_retries_partial_read_write() -> None:
    import ctypes

    writes: list[bytes] = []

    class FakeK32:
        def WriteFile(
            self,
            handle: Any,
            buf: Any,
            size: int,
            nwritten: Any,
            overlapped: Any,
        ) -> bool:
            del handle, overlapped
            chunk = ctypes.string_at(buf, min(2, size))
            writes.append(chunk)
            nwritten._obj.value = len(chunk)
            return True

    stop = threading.Event()
    assert _win_write_all(FakeK32(), 1, b"abcdef", stop) is True
    assert b"".join(writes) == b"abcdef"
    assert [len(chunk) for chunk in writes] == [2, 2, 2]

    source = b"response-bytes"
    cursor = [0]

    class ReadK32:
        def PeekNamedPipe(
            self,
            handle: Any,
            buf: Any,
            size: int,
            read: Any,
            available: Any,
            left: Any,
        ) -> bool:
            del handle, buf, size, read, left
            available._obj.value = min(2, len(source) - cursor[0])
            return True

        def ReadFile(
            self,
            handle: Any,
            buf: Any,
            size: int,
            nread: Any,
            overlapped: Any,
        ) -> bool:
            del handle, overlapped
            take = min(2, size, len(source) - cursor[0])
            data = source[cursor[0] : cursor[0] + take]
            ctypes.memmove(buf, data, take)
            cursor[0] += take
            nread._obj.value = take
            return True

    result = _win_read_exact(ReadK32(), 1, len(source), time.monotonic() + 2.0, stop)
    assert result == source


def test_meshranium_relay_defaults_off_and_requires_consent_session() -> None:
    assert relay_session_active() is False
    probe = probe_relay(port=9, timeout=0.1).result(timeout=2.0)
    assert probe.connected is False
    assert probe.error == "Relay opt-in is off"
    env = MeshraniumEnvelope(
        v=1, id="relay", origin="desktop", app="solidwriting", action="ping"
    )
    with pytest.raises(PermissionError):
        mesh_client.send_to_relay_http(env, host="127.0.0.1", port=9, timeout=0.1)
    with pytest.raises(ValueError):
        enable_relay_session(consent=False, duration_s=10)
    enable_relay_session(consent=True, duration_s=0.05)
    assert relay_session_active() is True
    time.sleep(0.08)
    assert relay_session_active() is False
    bounded = enable_relay_session(consent=True, duration_s=999999)
    assert bounded <= 3600.0
    disable_relay_session()
    assert relay_session_active() is False


def test_meshranium_relay_rejects_non_loopback_hosts() -> None:
    enable_relay_session(consent=True, duration_s=30)
    env = MeshraniumEnvelope(
        v=1, id="relay", origin="desktop", app="solidwriting", action="ping"
    )
    for host in ("0.0.0.0", "localhost", "::1", "192.168.1.5"):
        with pytest.raises(PermissionError):
            mesh_client.send_to_relay_http(env, host=host, port=9, timeout=0.1)
    for url in (
        "http://[::1]:9/summary",
        "http://localhost:9/summary",
        "http://192.168.1.5:9/summary",
    ):
        with pytest.raises(PermissionError):
            summarize_at_loopback(url, "text")


# ---------------------------------------------------------------------------
# Live IPC / MCP / automation defaults and auth
# ---------------------------------------------------------------------------


def test_live_mcp_defaults_off_on_fresh_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solidwriting.ui import preference_store as pref_module

    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    monkeypatch.setattr(pref_module, "preference_directory", lambda: tmp_path / "config")
    try:
        assert preference_store().get_item("sw-mcp-enabled") is None
        assert cli_main(["mcp"]) == 1
        from solidwriting.ui.main_window import mount_editor

        app = mount_editor(
            DocumentBuilder.create().paragraph("Fresh").build(),
            ribbon=False,
            desktop_services=True,
        )
        try:
            assert app._live_mcp_bridge is None
            assert app._automation_bridge is None
        finally:
            app.destroy()
    finally:
        set_preference_store(previous)


def test_live_mcp_pipe_is_user_scoped_and_token_protected(
    tmp_path: Path, runtime_dir: Path
) -> None:
    from solidwriting.integrations.ipc_security import default_user_endpoint, user_scope_key

    endpoint_default = default_user_endpoint("mcp")
    assert user_scope_key() in endpoint_default or str(runtime_dir) in endpoint_default
    if sys.platform == "win32":
        assert endpoint_default.startswith(r"\\.\pipe\solidwriting.mcp.")
    else:
        assert endpoint_default.startswith(str(runtime_dir))

    calls: list[str] = []
    endpoint = _unique_endpoint(tmp_path, "liveauth")
    server = LiveMcpPipeServer(
        lambda action, params: calls.append(action) or {"ok": True},
        endpoint=endpoint,
        auth_token="correct-token",
    )
    assert server.start(wait_ready_s=2.0) is True
    try:
        raw = MpClient(endpoint)
        try:
            raw.send({"action": "live_status", "params": {}})
            assert raw.poll(2.0) is True
            reply = raw.recv()
            assert reply["ok"] is False
            assert "unauthorized" in reply["error"]
        finally:
            raw.close()
        assert calls == []
        assert send_live_request(
            "live_status", endpoint=endpoint, token="correct-token", timeout=2.0
        ) == {"ok": True}
        assert calls == ["live_status"]
    finally:
        server.stop()


def test_live_mcp_start_failure_returns_false_and_error(
    tmp_path: Path, runtime_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solidwriting.integrations import live_ipc

    def failing_listener(_endpoint: str) -> Any:
        raise OSError("simulated bind failure")

    monkeypatch.setattr(live_ipc, "Listener", failing_listener)
    endpoint = _unique_endpoint(tmp_path, "livefail")
    server = LiveMcpPipeServer(lambda action, params: {}, endpoint=endpoint, auth_token="tok")
    assert server.start(wait_ready_s=1.0) is False
    assert server.last_error and "simulated bind failure" in server.last_error


def test_live_mcp_rejects_unauthenticated_actions(
    tmp_path: Path, runtime_dir: Path
) -> None:
    calls: list[str] = []
    endpoint = _unique_endpoint(tmp_path, "liveunauth")
    server = LiveMcpPipeServer(
        lambda action, params: calls.append(action) or {},
        endpoint=endpoint,
        auth_token="secret",
    )
    assert server.start(wait_ready_s=2.0) is True
    try:
        with pytest.raises(RuntimeError, match="unauthorized|invalid|failed"):
            send_live_request("live_read", endpoint=endpoint, token="wrong", timeout=2.0)
        assert calls == []
    finally:
        server.stop()


def test_live_mcp_save_requires_allowlisted_target(
    tmp_path: Path, runtime_dir: Path
) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    saved: list[tuple[str, str, bool]] = []

    class FakeEditor:
        _save_path = None

        def _save_bytes_to(self, target: Path, fmt: str, *, in_place: bool) -> bool:
            saved.append((str(target), fmt, in_place))
            Path(target).write_bytes(b"doc")
            return True

    editor = FakeEditor()
    bridge = LiveMcpQtBridge(
        editor,  # type: ignore[arg-type]
        endpoint=_unique_endpoint(tmp_path, "livesave"),
        allowed_roots=[allowed],
    )
    try:
        inside = allowed / "safe.docx"
        result = bridge.handle_action("live_save", {"path": str(inside)})
        assert result["saved"] is True
        assert result["path"] == str(inside.resolve())
        assert saved
        with pytest.raises(PermissionError):
            bridge.handle_action("live_save", {"path": str(tmp_path / "outside.docx")})
        with pytest.raises(ValueError):
            bridge.handle_action("live_save", {"path": str(allowed / "bad.exe")})

        # live_save without an explicit path must still enforce allowed roots.
        outside_current = tmp_path / "outside-current.docx"
        editor._save_path = outside_current  # type: ignore[assignment]
        with pytest.raises(PermissionError):
            bridge.handle_action("live_save", {})
        assert not outside_current.exists()

        inside_current = allowed / "current.docx"
        editor._save_path = inside_current  # type: ignore[assignment]
        current_result = bridge.handle_action("live_save", {})
        assert current_result == {"saved": True, "path": str(inside_current.resolve())}
        assert inside_current.is_file()
        assert saved[-1][0] == str(inside_current.resolve())
    finally:
        bridge.shutdown()
        app = QApplication.instance()
        if app is not None:
            app.processEvents()


def test_live_mcp_idle_client_does_not_starve_other_clients(
    tmp_path: Path, runtime_dir: Path
) -> None:
    endpoint = _unique_endpoint(tmp_path, "liveidle")
    server = LiveMcpPipeServer(
        lambda action, params: {"action": action},
        endpoint=endpoint,
        auth_token="tok",
        request_timeout=1.0,
        max_clients=4,
    )
    assert server.start(wait_ready_s=2.0) is True
    idle = MpClient(endpoint)
    try:
        started = time.monotonic()
        result = send_live_request("live_status", endpoint=endpoint, token="tok", timeout=2.0)
        elapsed = time.monotonic() - started
        assert result == {"action": "live_status"}
        assert elapsed < 1.0
    finally:
        idle.close()
        server.stop()


def test_live_mcp_shutdown_does_not_block_gui_thread(
    tmp_path: Path, runtime_dir: Path
) -> None:
    endpoint = _unique_endpoint(tmp_path, "liveshut")
    started = threading.Event()
    release = threading.Event()

    def slow_handler(action: str, params: dict[str, Any]) -> dict[str, Any]:
        del action, params
        started.set()
        release.wait(timeout=3.0)
        return {}

    server = LiveMcpPipeServer(
        slow_handler, endpoint=endpoint, auth_token="tok", request_timeout=5.0
    )
    assert server.start(wait_ready_s=2.0) is True
    sender = threading.Thread(
        target=lambda: _swallow_call(endpoint),
        daemon=True,
    )
    sender.start()
    assert started.wait(timeout=2.0)
    t0 = time.monotonic()
    server.stop()
    elapsed = time.monotonic() - t0
    release.set()
    assert elapsed < 1.0


def _swallow_call(endpoint: str) -> None:
    try:
        send_live_request("blocked", endpoint=endpoint, token="tok", timeout=2.0)
    except Exception:  # noqa: BLE001
        pass


def test_mcp_stdio_rejects_oversized_deep_lines_and_non_utf8(tmp_path: Path) -> None:
    oversized = b'{"jsonrpc":"2.0","id":1,"method":"ping","pad":"' + b"x" * 300 + b'"}\n'
    deep = (
        b'{"jsonrpc":"2.0","id":2,"method":"ping","params":'
        + b"[" * 20
        + b"]" * 20
        + b"}\n"
    )
    non_utf8 = b'{"jsonrpc":"2.0","id":3,"method":"ping","x":"\xff"}\n'
    valid = b'{"jsonrpc":"2.0","id":4,"method":"ping"}\n'

    class BinaryStdin:
        def __init__(self, payload: bytes) -> None:
            self.buffer = io.BytesIO(payload)

    out = io.StringIO()
    code = serve_stdio(
        stdin=BinaryStdin(oversized + deep + non_utf8 + valid),  # type: ignore[arg-type]
        stdout=out,
        roots=[tmp_path],
        max_line_bytes=256,
        max_json_depth=8,
    )
    assert code == 0
    replies = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert len(replies) == 4
    assert sum(1 for r in replies if "error" in r) == 3
    assert replies[-1]["id"] == 4 and replies[-1]["result"] == {}


def test_mcp_create_document_restricts_extension_and_path(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    srv = McpServer(allowed_roots=[allowed])

    def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        reply = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        assert reply is not None
        return reply

    good = allowed / "ok.docx"
    created = call("create_document", {"target_path": str(good), "title": "T", "paragraphs": ["P"]})
    assert created["result"]["isError"] is False
    assert good.is_file()

    bad_ext = call("create_document", {"target_path": str(allowed / "bad.exe")})
    assert bad_ext["result"]["isError"] is True
    outside = tmp_path / "outside.docx"
    escaped = call("create_document", {"target_path": str(outside)})
    assert escaped["result"]["isError"] is True
    assert not outside.exists()
    traversal = call(
        "create_document", {"target_path": str(allowed / ".." / "traversal.docx")}
    )
    assert traversal["result"]["isError"] is True
    assert not (tmp_path / "traversal.docx").exists()

    read_outside = call("read_document", {"path": str(outside)})
    assert read_outside["result"]["isError"] is True
    assert call("read_document", {"path": str(good)})["result"]["isError"] is False

    convert_outside = call(
        "convert_document",
        {"source_path": str(good), "target_path": str(tmp_path / "conv.pdf")},
    )
    assert convert_outside["result"]["isError"] is True
    convert_bad_ext = call(
        "convert_document",
        {"source_path": str(good), "target_path": str(allowed / "conv.exe")},
    )
    assert convert_bad_ext["result"]["isError"] is True


def test_mcp_notification_gets_no_response(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    srv = McpServer(allowed_roots=[allowed])
    assert srv.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    target = allowed / "not_created.docx"
    notification = {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "params": {
            "name": "create_document",
            "arguments": {"target_path": str(target)},
        },
    }
    assert srv.handle_request(notification) is None
    assert not target.exists()

    source = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"})
        + "\n"
    )
    out = io.StringIO()
    assert serve_stdio(stdin=source, stdout=out, roots=[allowed]) == 0
    lines = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1 and lines[0]["id"] == 7


def test_mcp_stdio_forces_utf8_on_windows_codepage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    class FakeStream:
        def __init__(self, *, readable: bool = False) -> None:
            self.readable = readable
            self.parts: list[str] = []

        def reconfigure(self, **kwargs: Any) -> None:
            calls.append(kwargs)

        def readline(self, _limit: int = -1) -> str:
            return ""

        def write(self, text: str) -> int:
            self.parts.append(text)
            return len(text)

        def flush(self) -> None:
            pass

    fake_in = FakeStream(readable=True)
    fake_out = FakeStream()
    fake_err = FakeStream()
    monkeypatch.setattr(sys, "stdin", fake_in)
    monkeypatch.setattr(sys, "stdout", fake_out)
    monkeypatch.setattr(sys, "stderr", fake_err)
    assert serve_stdio(roots=[]) == 0
    assert any(call.get("encoding") == "utf-8" for call in calls)
    assert len(calls) >= 3


def test_mcp_cli_requires_enabled_preference_and_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solidwriting.integrations import mcp_server
    from solidwriting.ui import preference_store as pref_module

    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    monkeypatch.setattr(pref_module, "preference_directory", lambda: tmp_path / "config")
    try:
        assert cli_main(["mcp"]) == 1
        preference_store().set_item("sw-mcp-enabled", "on")
        assert cli_main(["mcp"]) == 1
        captured: list[Any] = []
        monkeypatch.setattr(
            mcp_server,
            "serve_stdio",
            lambda **kwargs: captured.append(kwargs) or 0,
        )
        assert cli_main(["mcp", "--root", str(tmp_path)]) == 0
        assert captured and captured[0]["roots"] == [tmp_path.resolve()]
    finally:
        set_preference_store(previous)


def test_local_automation_requires_token_when_enabled(
    tmp_path: Path, runtime_dir: Path
) -> None:
    endpoint = _unique_endpoint(tmp_path, "automation")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(local_automation, "AUTOMATION_ENDPOINT", endpoint)
    try:
        with pytest.raises(RuntimeError, match="token is unavailable"):
            local_automation.request_automation("ping", timeout=0.5)
        token = get_or_create_endpoint_token("automation", endpoint)
        assert token == read_token(endpoint_token_name("automation", endpoint))
        policy = MeshraniumPolicy()
        policy.set_app_allowed(local_automation.AUTOMATION_APP, True)
        host = _Bridge()
        bridge_parent = QObject()
        bridge = EditorBridge(
            host,
            bridge_parent,
            endpoint=endpoint,
            handler=_echo_response,
            policy=policy,
            token_scope="automation",
        )
        try:
            bridge.set_enabled(True)
            deadline = time.monotonic() + 3.0
            while not bridge.listening and time.monotonic() < deadline:
                QTest.qWait(20)
            assert bridge.listening is True
            result_box: list[dict[str, Any]] = []
            error_box: list[Exception] = []

            def call() -> None:
                try:
                    result_box.append(local_automation.request_automation("ping", timeout=3))
                except Exception as exc:  # noqa: BLE001
                    error_box.append(exc)

            worker = threading.Thread(target=call, daemon=True)
            worker.start()
            deadline = time.monotonic() + 4.0
            while not result_box and not error_box and time.monotonic() < deadline:
                QTest.qWait(20)
            worker.join(timeout=1.0)
            assert not error_box, error_box
            assert result_box and result_box[0]["status"] == "ok"
            replies: list[dict[str, Any]] = []
            unauthorized = MeshraniumEnvelope(
                v=1, id="bad-auth", origin="desktop", app=local_automation.AUTOMATION_APP,
                action="ping", source={"app": local_automation.AUTOMATION_APP},
            )
            request_parent = QObject()
            request = PipeRequest(endpoint, unauthorized, request_parent, auth_token="wrong")
            request.finished.connect(lambda response, _ms: replies.append(response))
            request.start()
            deadline = time.monotonic() + 3.0
            while not replies and time.monotonic() < deadline:
                QTest.qWait(20)
            assert replies and replies[0]["code"] == "unauthorized"
        finally:
            bridge.shutdown()
            bridge_parent.deleteLater()
    finally:
        monkeypatch.undo()
