# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Exercise the v1 document, ping and relay action contract."""

import socket
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from solidwriting.integrations.meshranium.handlers import build_documentize_doc, dispatch_envelope
from solidwriting.integrations.meshranium.policy import (
    MeshraniumConsentStore,
    MeshraniumPolicy,
)
from solidwriting.integrations.meshranium.protocol import MeshraniumEnvelope
from solidwriting.integrations.meshranium.relay import (
    disable_relay_session,
    enable_relay_session,
    probe_relay,
    summarize_at_loopback,
)
from solidwriting.model.document import Document, Paragraph


def _policy() -> MeshraniumPolicy:
    policy = MeshraniumPolicy()
    policy.set_app_allowed("connect", True)
    policy.grant_consent("connect")
    return policy


class _Bridge:
    def open_document_from_meshranium(self, doc: Document, title: str) -> None:
        raise AssertionError("The probe must not open a document")

    def open_file_from_meshranium(self, path: Path) -> None:
        raise AssertionError("The probe must not open a file")

    def current_plain_text(self) -> str:
        return "Synthetic test text"

    def active_document_title(self) -> str:
        return "Synthetic test document"


def test_protocol_routes_ping_and_rejects_other_versions() -> None:
    request = MeshraniumEnvelope(
        v=1, id="phase5", origin="desktop", app="solidwriting", action="ping"
    )
    policy = _policy()
    response = dispatch_envelope(
        request, _Bridge(), endpoint="test-endpoint", policy=policy, source_app="connect"
    )
    assert response.id == request.id and response.status == "ok"
    assert {"ok", "app", "protocol", "version", "pipe", "uptime_ms", "active_document"} <= (
        response.data.keys()
    )
    assert response.data["pipe"] == "test-endpoint"
    assert response.data["active_document"] == "Synthetic test document"
    v2_caps = dispatch_envelope(
        replace(request, v=2, action="capabilities"),
        _Bridge(),
        policy=policy,
        source_app="connect",
    )
    assert v2_caps.status == "ok" and v2_caps.v == 2
    assert v2_caps.data["protocol"] == "v2"
    assert "prepare" in v2_caps.data["capabilities"]
    assert dispatch_envelope(replace(request, v=99), _Bridge()).code == "unsupported_version"


def test_protocol_documentize_imports_markdown_and_word_examples() -> None:
    request = MeshraniumEnvelope(v=1, id="phase5", origin="mobile", app="solidwriting",
        action="documentize", payload={"title": "Notes", "body_markdown": "# Section\n\nBody",
                                       "metadata": {"subject": "Test"}})
    document, title = build_documentize_doc(request)
    assert title == "Notes"
    assert document.properties is not None and document.properties.subject == "Test"
    paragraphs = [
        "".join(run.text for run in p.runs) for p in document.blocks if isinstance(p, Paragraph)
    ]
    assert paragraphs == ["Notes", "Section", "Body"]

    request = replace(request, action="share_word_to_solidwriting", payload={
        "word": "quill", "definition": "A pen made from a feather.",
        "examples": ["Write with a quill."], "source": "Sample dictionary",
    })
    document, title = build_documentize_doc(request)
    assert title == "quill"
    paragraphs = [
        "".join(run.text for run in p.runs) for p in document.blocks if isinstance(p, Paragraph)
    ]
    assert paragraphs[-2:] == ["Write with a quill.", "Sample dictionary"]


def test_relay_probe_is_non_blocking_and_checks_loopback() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        enable_relay_session(consent=True, duration_s=30)
        try:
            result = probe_relay(port=port).result(timeout=2.0)
        finally:
            disable_relay_session()
    assert result.connected and result.latency_ms >= 0


def test_meshranium_summary_only_posts_to_configured_loopback() -> None:
    body: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - standard-library callback
            body.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"summary":"Sample summary"}')

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 2
        thread = Thread(target=server.handle_request, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/summary"
        enable_relay_session(consent=True, duration_s=30)
        try:
            result = summarize_at_loopback(url, "Synthetic test text")
            assert result.result(timeout=3) == "Sample summary"
            thread.join(timeout=3)
        finally:
            disable_relay_session()
    assert body == [b'{"text": "Synthetic test text"}']


def test_protocol_accepts_idless_ping_and_ukick_export_blocked_items() -> None:
    probe = MeshraniumEnvelope.from_dict({"app": "solidwriting", "action": "ping"})
    assert probe.id == "probe"
    resp = dispatch_envelope(
        probe,
        _Bridge(),
        endpoint="test-endpoint",
        policy=_policy(),
        source_app="connect",
    )
    assert resp.status == "ok" and resp.data["ok"] is True

    ukick_req = MeshraniumEnvelope.from_dict(
        {
            "v": 1,
            "id": "ukick1",
            "origin": "extension",
            "source": {"type": "extension", "id": "ukick@example.org", "name": "uKick"},
            "app": "solidwriting",
            "action": "export_blocked_items",
            "payload": {"source": {"type": "blocked_items", "content": {"site": "example.com"}}},
        }
    )
    doc, title = build_documentize_doc(ukick_req)
    assert title == "uKick Blocked Items"
    paras = ["".join(r.text for r in p.runs) for p in doc.blocks if isinstance(p, Paragraph)]
    assert paras == ["uKick Blocked Items", "site: example.com"]


def test_meshranium_scheme_payloads_require_policy_and_consent(tmp_path: Path) -> None:
    body_env = MeshraniumEnvelope(
        v=1,
        id="scheme-body",
        origin="scheme",
        app="solidwriting",
        action="documentize",
        payload={"source": {"title": "Handoff", "content": "Scheme body"}},
    )
    with pytest.raises(PermissionError):
        build_documentize_doc(body_env, policy=MeshraniumPolicy(), source_app="scheme")

    policy = MeshraniumPolicy()
    policy.set_app_allowed("scheme", True)
    with pytest.raises(PermissionError):
        build_documentize_doc(body_env, policy=policy, source_app="scheme")

    policy.grant_consent("scheme")
    doc, title = build_documentize_doc(body_env, policy=policy, source_app="scheme")
    assert title == "Handoff"
    assert any(
        isinstance(block, Paragraph)
        and "Scheme body" in "".join(run.text for run in block.runs)
        for block in doc.blocks
    )

    word_env = MeshraniumEnvelope(
        v=1,
        id="scheme-word",
        origin="scheme",
        app="solidwriting",
        action="share_word_to_solidwriting",
        payload={
            "word": "quill",
            "definition": "A pen made from a feather.",
            "examples": ["Write with a quill."],
        },
    )
    word_doc, word_title = build_documentize_doc(
        word_env, policy=policy, source_app="scheme"
    )
    assert word_title == "quill"
    assert any(
        isinstance(block, Paragraph)
        and "A pen made from a feather." in "".join(r.text for r in block.runs)
        for block in word_doc.blocks
    )

    # File payloads still require both the path allowlist and path-scoped consent.
    allowed_root = tmp_path / "allowed"
    allowed_root.mkdir()
    first = allowed_root / "first.md"
    first.write_text("# First\n\nAllowed body", encoding="utf-8")
    second = allowed_root / "second.md"
    second.write_text("# Second\n\nNeeds new consent", encoding="utf-8")
    file_policy = MeshraniumPolicy()
    file_policy.consent_store = MeshraniumConsentStore(persist=False)
    file_policy.set_app_allowed("scheme", True)
    file_policy.allow_path("scheme", allowed_root)
    file_env = MeshraniumEnvelope(
        v=1,
        id="scheme-file",
        origin="scheme",
        app="solidwriting",
        action="documentize",
        payload={"source": {"title": "File", "file": {"path": str(first)}}},
    )
    with pytest.raises(PermissionError):
        build_documentize_doc(file_env, policy=file_policy, source_app="scheme")
    file_policy.grant_consent("scheme", first)
    loaded, _loaded_title = build_documentize_doc(
        file_env, policy=file_policy, source_app="scheme"
    )
    assert any(
        isinstance(block, Paragraph)
        and "Allowed body" in "".join(r.text for r in block.runs)
        for block in loaded.blocks
    )
    second_env = MeshraniumEnvelope(
        v=1,
        id="scheme-file-2",
        origin="scheme",
        app="solidwriting",
        action="documentize",
        payload={"source": {"title": "File 2", "file": {"path": str(second)}}},
    )
    with pytest.raises(PermissionError):
        build_documentize_doc(second_env, policy=file_policy, source_app="scheme")


def test_meshranium_export_moderation_report_builds_table_doc() -> None:
    class _CaptureBridge:
        def __init__(self) -> None:
            self.opened_docs: list[tuple[Document, str]] = []

        def open_document_from_meshranium(self, doc: Document, title: str) -> None:
            self.opened_docs.append((doc, title))

        def open_file_from_meshranium(self, path: Path) -> None:
            raise AssertionError("export_moderation_report opens in-memory doc")

        def current_plain_text(self) -> str:
            return ""

    req = MeshraniumEnvelope.from_dict(
        {
            "v": 1,
            "id": "lml1",
            "origin": "extension",
            "source": {
                "type": "extension",
                "id": "localmoderation-lemmy@example.org",
                "name": "LocalModeration for Lemmy",
            },
            "app": "solidwriting",
            "action": "export_moderation_report",
            "payload": {
                "source": {
                    "title": "Lemmy Community Audit",
                    "community": "!turkiye@lemmy.world",
                    "entries": [
                        {
                            "target": "@spammer@example.org",
                            "action": "hide_local",
                            "reason": "Flood",
                            "timestamp": "2026-12-07T00:00Z",
                        }
                    ],
                }
            },
        }
    )
    bridge = _CaptureBridge()
    resp = dispatch_envelope(req, bridge, policy=_policy(), source_app="connect")
    assert resp.status == "ok"
    assert resp.data["title"] == "Lemmy Community Audit"
    assert resp.data["tables"] == 1
    assert len(bridge.opened_docs) == 1


def test_meshranium_ipc_server_allows_current_user_roundtrip() -> None:
    import shutil
    import sys
    import tempfile
    from uuid import uuid4

    from solidwriting.integrations.meshranium.client import send_envelope_sync
    from solidwriting.integrations.meshranium.server import MeshraniumIpcServer

    unix_dir: str | None = None
    if sys.platform == "win32":
        endpoint = rf"\\.\pipe\solidwriting-meshranium-test-{uuid4().hex}"
    else:
        # Keep Unix socket path well under Linux's 107-byte AF_UNIX sun_path limit.
        unix_dir = tempfile.mkdtemp(prefix="swm-")
        endpoint = str(Path(unix_dir) / "m.sock")
    policy = _policy()

    def _handler(env: MeshraniumEnvelope, transport: object) -> object:
        source_app = getattr(transport, "source_app", "connect")
        return dispatch_envelope(
            env,
            _Bridge(),
            endpoint=endpoint,
            policy=policy,
            source_app=source_app,
        )

    server = MeshraniumIpcServer(_handler, endpoint=endpoint)
    assert server.start(wait_ready_s=2.0), server.last_error
    try:
        ping = MeshraniumEnvelope(
            v=2,
            id=f"rt-{uuid4().hex[:8]}",
            origin="desktop",
            app="solidwriting",
            action="capabilities",
            payload={},
        )
        reply = send_envelope_sync(ping, endpoint=endpoint, timeout=3.0)
        assert reply.status == "ok"
        assert reply.v == 2
        assert reply.data["protocol"] == "v2"
        assert "prepare" in reply.data["capabilities"]
    finally:
        server.stop()
        if unix_dir is not None:
            shutil.rmtree(unix_dir, ignore_errors=True)
