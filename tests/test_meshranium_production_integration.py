# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Comprehensive regression tests for bidirectional Meshranium production integration."""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import Any
from uuid import uuid4

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtNetwork import QLocalServer

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.integrations.meshranium import (
    CAPABILITIES,
    MeshraniumAuditLog,
    MeshraniumEnvelope,
    MeshraniumPolicy,
    build_documentize_doc,
    build_outgoing_envelope,
    dispatch_envelope,
    send_to_relay_http,
)
from solidwriting.integrations.meshranium.relay import (
    disable_relay_session,
    enable_relay_session,
)
from solidwriting.model.document import Paragraph, TableBlock
from solidwriting.ui.meshranium_connect import DiagnosticsPanel, EditorBridge


def _trusted_policy(app: str = "connect", *, consent: bool = True) -> MeshraniumPolicy:
    policy = MeshraniumPolicy()
    policy.set_app_allowed(app, True)
    if consent:
        policy.grant_consent(app)
    return policy


def test_meshranium_ping_reports_real_capabilities_and_no_demo(build: Any) -> None:
    editor = build(doc=doc_of("Contract Spec"), ribbon=True)
    env = MeshraniumEnvelope(v=1, id="p1", origin="desktop", app="solidwriting", action="ping")
    resp = dispatch_envelope(
        env,
        editor,
        endpoint="pipe-x",
        policy=_trusted_policy(),
        source_app="connect",
    )
    assert resp.status == "ok"
    assert resp.data["demo"] is False
    assert resp.data["capabilities"] == list(CAPABILITIES)
    assert "stats" in resp.data
    assert resp.data["stats"]["blocks"] >= 1


def test_meshranium_ukick_structured_blocked_items_builds_table() -> None:
    env = MeshraniumEnvelope.from_dict(
        {
            "v": 1,
            "id": "ukick-table",
            "origin": "extension",
            "source": {"type": "extension", "id": "ukick@example.org", "name": "uKick"},
            "app": "solidwriting",
            "action": "export_blocked_items",
            "payload": {
                "source": {
                    "type": "blocked_items",
                    "content": {
                        "channels": ["SpamChannel", "ClickbaitTV"],
                        "categories": ["Crypto"],
                        "tags": ["spoiler"],
                    },
                }
            },
        }
    )
    doc, title = build_documentize_doc(env)
    assert title == "uKick Blocked Items"
    tables = [b for b in doc.blocks if isinstance(b, TableBlock)]
    assert len(tables) == 1
    assert len(tables[0].rows) == 5  # header + 4 rows


def test_meshranium_insert_content_fill_template_and_apply_review(build: Any) -> None:
    db = DocumentBuilder.create()
    db.paragraph("Dear {{client_name}}, welcome to {{project}}.")
    db.table([["Key", "Value"], ["Owner", "{{owner_name}}"]])
    editor = build(doc=db.build(), ribbon=True)

    policy = _trusted_policy()
    insert_env = MeshraniumEnvelope(
        v=1,
        id="ins1",
        origin="desktop",
        app="solidwriting",
        action="insert_content",
        payload={"text": "Note: "},
    )
    ins_resp = dispatch_envelope(insert_env, editor, policy=policy, source_app="connect")
    assert ins_resp.status == "ok" and ins_resp.data["inserted_blocks"] >= 1

    fill_env = MeshraniumEnvelope(
        v=1,
        id="fill1",
        origin="desktop",
        app="solidwriting",
        action="fill_template",
        payload={
            "values": {
                "client_name": "Ada",
                "project": "SolidWriting",
                "owner_name": "Alex",
                "unused_key": "x",
            }
        },
    )
    fill_resp = dispatch_envelope(fill_env, editor, policy=policy, source_app="connect")
    assert fill_resp.status == "ok"
    assert fill_resp.data["replaced"] == 3
    assert fill_resp.data["missing_keys"] == ["unused_key"]
    full = editor.current_plain_text()
    assert "Dear Ada, welcome to SolidWriting." in full
    assert "Alex" in full

    # Single-step undo cleanly restores template placeholders
    editor.runtime.undo()
    assert "{{client_name}}" in editor.current_plain_text()

    review_env = MeshraniumEnvelope(
        v=1,
        id="rev1",
        origin="desktop",
        app="solidwriting",
        action="apply_review",
        payload={
            "comments": [{"text": "Verify clause 2", "author": "Legal Reviewer", "block_index": 0}],
            "suggestions": [{"find": "{{project}}", "replace": "SolidWriting Suite"}],
        },
    )
    rev_resp = dispatch_envelope(review_env, editor, policy=policy, source_app="connect")
    assert rev_resp.status == "ok", rev_resp.message
    assert rev_resp.data["comments_added"] == 1
    assert rev_resp.data["suggestions_applied"] == 1
    assert len(editor.runtime.review.threads) == 1
    assert "SolidWriting Suite" in editor.current_plain_text()


def test_meshranium_convert_and_return_and_documentize_tables(build: Any, tmp_path: Path) -> None:
    editor = build()
    doc_env = MeshraniumEnvelope(
        v=1,
        id="doc-tbl",
        origin="desktop",
        app="solidwriting",
        action="documentize",
        payload={
            "title": "Quarterly Summary",
            "body_markdown": "## Overview\n\nSummary text.",
            "tables": [{"headers": ["Region", "Total"], "rows": [["TR", "42"]]}],
        },
    )
    doc, _title = build_documentize_doc(doc_env)
    assert any(isinstance(b, TableBlock) for b in doc.blocks)
    assert any(
        isinstance(b, Paragraph) and "Summary text." in "".join(r.text for r in b.runs)
        for b in doc.blocks
    )

    out_docx = tmp_path / "converted_out.docx"
    conv_env = MeshraniumEnvelope(
        v=1,
        id="conv1",
        origin="desktop",
        app="solidwriting",
        action="convert_and_return",
        payload={
            "title": "Exported Report",
            "body_markdown": "# Title\n\nBody paragraph.",
            "target_format": "docx",
            "output_path": str(out_docx),
        },
    )
    policy = _trusted_policy()
    policy.allow_path("connect", tmp_path)
    conv_resp = dispatch_envelope(conv_env, editor, policy=policy, source_app="connect")
    assert conv_resp.status == "ok"
    assert conv_resp.data["format"] == "docx"
    assert Path(conv_resp.data["output_path"]).is_file()
    assert conv_resp.data["size_bytes"] > 500


def test_meshranium_policy_matrix_audit_log_and_outgoing_relay(build: Any, tmp_path: Path) -> None:
    policy = MeshraniumPolicy()
    policy.set_app_allowed("ukick", False)
    blocked_env = MeshraniumEnvelope.from_dict(
        {
            "v": 1,
            "id": "b1",
            "origin": "extension",
            "source": {"id": "ukick@example.org", "name": "uKick"},
            "app": "solidwriting",
            "action": "export_blocked_items",
            "payload": {},
        }
    )
    assert policy.is_allowed(blocked_env) == (False, "permission_denied")

    # Roundtrip serialization
    restored = MeshraniumPolicy.from_json(policy.to_json())
    assert restored.allowed_apps["ukick"] is False

    received_bodies: list[dict[str, Any]] = []

    class RelayHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received_bodies.append(data)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok","routed":true}')

    with HTTPServer(("127.0.0.1", 0), RelayHandler) as srv:
        srv.timeout = 2
        enable_relay_session(consent=True, duration_s=30)
        try:
            t = Thread(target=srv.handle_request, daemon=True)
            t.start()
            out_env = build_outgoing_envelope(
                "ukick", "import_table", {"rows": [["A", "B"]]}
            )
            res = send_to_relay_http(out_env, host="127.0.0.1", port=srv.server_port)
            t.join(timeout=2)
        finally:
            disable_relay_session()
    assert res["status"] == "ok"
    assert received_bodies[0]["app"] == "ukick"

    # DiagnosticsPanel renders permission checkboxes and AuditLog without crashes
    editor = build()
    endpoint = (
        rf"\\.\pipe\sw-prod-test-{uuid4().hex}"
        if sys.platform == "win32"
        else str(tmp_path / "prod.sock")
    )
    option = (
        QLocalServer.SocketOption.NoOptions
        if sys.platform == "win32"
        else QLocalServer.SocketOption.UserAccessOption
    )
    log = MeshraniumAuditLog()
    log.record(
        direction="in",
        origin="extension",
        source_app="ukick",
        target_app="solidwriting",
        action="export_blocked_items",
        status="ok",
    )
    bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option, audit_log=log)
    panel = DiagnosticsPanel(bridge)
    try:
        entries = bridge.audit_log.entries()
        assert any(e.direction == "in" and e.source_app == "ukick" for e in entries)
        assert panel._perm_checks["mobile"].isChecked() is False
        assert panel.findChild(type(panel._connect_card), "sw-meshranium-connect-card") is not None
        assert panel.findChild(type(panel._mobile_card), "sw-meshranium-mobile-card") is not None
    finally:
        panel.close()
        bridge.shutdown()
