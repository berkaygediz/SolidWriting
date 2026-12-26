# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Android P0 regression tests: pause recovery, protocol deep links, staged intents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of, type_text
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.integrations.meshranium.policy import MeshraniumConsentStore
from solidwriting.integrations.meshranium.protocol import (
    MeshraniumEnvelope,
    build_meshranium_request_id_url,
    build_meshranium_url,
    parse_meshranium_request_id,
)
from solidwriting.model.change import UserInfo
from solidwriting.model.document import Run
from solidwriting.model.position import DocPosition
from solidwriting.model.review_model import (
    Comment,
    CommentThread,
    ReviewAnchor,
    ReviewLayer,
)
from solidwriting.ui.android_entry import install_android_bridge, poll_pending_intent
from solidwriting.ui.backstage_recover import RecoverPage
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    set_preference_store,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_android_on_pause_snapshot_uses_real_recovery_store(
    build: Any,
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_home = tmp_path / "config"
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(config_home))
    previous_preferences = preference_store()
    memory_preferences = MemoryPreferenceStore()
    memory_preferences.set_item("sw-mcp-enabled", "on")
    memory_preferences.set_item("sw-meshranium-enabled", "on")
    set_preference_store(memory_preferences)
    try:
        editor = build(doc=doc_of("Android pause production wiring"), ribbon=True)
        type_text(editor, " unsaved")
        block_id = editor.runtime.doc.blocks[0].id
        run_style = editor.runtime.doc.blocks[0].runs[0].style
        review = ReviewLayer(
            doc_id="android-pause",
            base_version=0,
            suggestions=(),
            threads=(
                CommentThread(
                    id="thread-pause",
                    anchor=ReviewAnchor(
                        DocPosition(block_id=block_id, offset=0),
                        DocPosition(block_id=block_id, offset=7),
                    ),
                    status="open",
                    comments=(
                        Comment(
                            id="comment-pause",
                            author=UserInfo(
                                id="bob", first_name="Bob", last_name="Reviewer"
                            ),
                            body=(Run(text="Pause review note", style=run_style),),
                            created_at=1_700_000_000_000,
                        ),
                    ),
                ),
            ),
        )
        editor.runtime.seed_review(review)
        bridge = install_android_bridge(editor, qapp, force=True)
        assert bridge is not None

        calls: list[str] = []
        original = editor.save_recovery_snapshot

        def counted() -> Path | None:
            calls.append("save")
            return original()

        monkeypatch.setattr(editor, "save_recovery_snapshot", counted)

        # Qt emits Inactive then Suspended on Android; one suspension saves once.
        bridge._on_application_state_changed(Qt.ApplicationState.ApplicationInactive)
        bridge._on_application_state_changed(Qt.ApplicationState.ApplicationSuspended)
        assert calls == ["save"]
        assert bridge.pause_count == 1
        assert bridge.last_error is None
        saved = bridge.last_recovery_path
        assert saved is not None and saved.is_file()
        assert saved.suffix == ".sw-recovery"
        assert saved.parent == config_home / "recovery"
        assert not (saved.parent / "android_pause_recovery.json").exists()
        raw = saved.read_bytes()
        assert b"Android pause production wiring" not in raw

        store = editor.recovery_session().store
        assert store.directory == saved.parent
        drafts = store.drafts()
        assert any(draft.id == saved.stem for draft in drafts)
        restored_doc, title, _media, restored_review = store.restore_with_review(
            saved.stem
        )
        assert title
        assert restored_review == review
        restored_text = " ".join(
            run.text
            for block in restored_doc.blocks
            for run in getattr(block, "runs", ())
        )
        assert "Android pause production wiring" in restored_text
        assert "unsaved" in restored_text

        # The real RecoverPage lists and restores the pause snapshot.
        editor.replace_document(doc_of("replacement document"))
        editor.window.show()
        editor.open_start_screen(page="recover")
        page = editor._backstage._stack.currentWidget()
        assert isinstance(page, RecoverPage)
        found = False
        for row in range(page.list.count()):
            item = page.list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == saved.stem:
                page.list.setCurrentRow(row)
                found = True
                break
        assert found
        page.restore_button.click()
        assert "unsaved" in editor.current_plain_text()
        assert editor.runtime.review.threads
        assert editor.runtime.review.threads[0].comments[0].body[0].text == (
            "Pause review note"
        )
        editor.close_start_screen()

        # Returning to the foreground re-arms pause capture.
        bridge._on_application_state_changed(Qt.ApplicationState.ApplicationActive)
        bridge._on_application_state_changed(Qt.ApplicationState.ApplicationInactive)
        assert calls == ["save", "save"]
        assert bridge.pause_count == 2

        # Android pause recovery must not rewrite unrelated preferences.
        assert memory_preferences.get_item("sw-mcp-enabled") == "on"
        assert memory_preferences.get_item("sw-meshranium-enabled") == "on"
        assert config_home.is_dir()
    finally:
        set_preference_store(previous_preferences)


def test_android_meshranium_deeplink_uses_protocol_and_rejects_paths(
    build: Any,
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    previous_preferences = preference_store()
    memory_preferences = MemoryPreferenceStore()
    set_preference_store(memory_preferences)
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path / "config"))
    try:
        editor = build(doc=doc_of("Initial document"), ribbon=True)
        bridge = install_android_bridge(editor, qapp, force=True)
        assert bridge is not None

        handoff = MeshraniumEnvelope(
            v=1,
            id="android-handoff-1",
            origin="mobile",
            app="solidwriting",
            action="documentize",
            payload={
                "source": {
                    "title": "Meshranium Handoff",
                    "content": "Protocol body from Connect",
                }
            },
        )
        content_url = build_meshranium_url(handoff)
        word_handoff = MeshraniumEnvelope(
            v=1,
            id="android-word-1",
            origin="mobile",
            app="solidwriting",
            action="share_word_to_solidwriting",
            payload={
                "word": "quill",
                "definition": "A pen made from a feather.",
                "examples": ["Write with a quill."],
                "source": "Lexicon",
            },
        )
        word_url = build_meshranium_url(word_handoff)
        initial_text = editor.current_plain_text()

        # Default-off: Meshranium deep links cannot replace the document.
        for link in (content_url, word_url):
            bridge.last_error = None
            assert bridge.dispatch_intent(
                "android.intent.action.VIEW", url=link
            ) is False
            assert bridge.last_error is not None
            assert "disabled" in bridge.last_error.lower()
            assert editor.current_plain_text() == initial_text

        # Enabled but source denied: still rejected.
        memory_preferences.set_item("sw-meshranium-enabled", "on")
        bridge.last_error = None
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=content_url
        ) is False
        assert bridge.last_error is not None
        assert "permission" in bridge.last_error.lower()
        assert editor.current_plain_text() == initial_text

        # Explicit source permission without consent: still rejected.
        memory_preferences.set_item(
            "sw-meshranium-permissions",
            json.dumps({"allowed_apps": {"scheme": True}}),
        )
        bridge.last_error = None
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=content_url
        ) is False
        assert bridge.last_error is not None
        assert "consent" in bridge.last_error.lower()
        assert editor.current_plain_text() == initial_text

        # Explicit consent unlocks content and word handoffs.
        MeshraniumConsentStore().grant("scheme")
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=content_url
        ) is True
        assert "Protocol body from Connect" in editor.current_plain_text()
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=word_url
        ) is True
        assert "A pen made from a feather." in editor.current_plain_text()

        target_doc = DocumentBuilder.create().paragraph("Local secret").build()
        written = write_docx(target_doc)
        target_bytes = written.bytes if hasattr(written, "bytes") else bytes(written)
        target = tmp_path / "secret.docx"
        target.write_bytes(target_bytes)
        before_text = editor.current_plain_text()
        bad_urls = (
            f"meshranium://solidwriting/documentize?file={target}",
            f"meshranium://solidwriting/documentize?path={target}",
            f"meshranium://solidwriting/documentize?text=Injected{target}",
            "meshranium://open?text=MeshNote",
            f"meshranium://evil/documentize?file={target}",
            f"meshranium://solidwriting/send_file?file={target}",
            "meshranium://solidwriting/documentize?d=%%%",
            f"meshranium://solidwriting/documentize?d=&file={target}",
            "meshranium://user@solidwriting/documentize?d=abc",
            "meshranium://solidwriting/documentize/extra?d=abc",
            f"meshranium://solidwriting/documentize?d=abc&file={target}",
        )
        for bad_url in bad_urls:
            bridge.last_error = None
            assert bridge.dispatch_intent(
                "android.intent.action.VIEW", url=bad_url
            ) is False, bad_url
            assert bridge.last_error, bad_url
            assert editor.current_plain_text() == before_text

        file_payload = MeshraniumEnvelope(
            v=1,
            id="android-file-envelope",
            origin="mobile",
            app="solidwriting",
            action="documentize",
            payload={
                "source": {
                    "title": "Stolen",
                    "file": {"path": str(target)},
                }
            },
        )
        file_url = build_meshranium_url(file_payload)
        # Local file paths remain outside the allowlist until explicitly granted.
        bridge.last_error = None
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=file_url
        ) is False
        assert bridge.last_error is not None
        assert "local files" in bridge.last_error
        assert editor.current_plain_text() == before_text

        # An explicitly allowlisted path plus per-path consent is validated and opens.
        memory_preferences.set_item(
            "sw-meshranium-permissions",
            json.dumps(
                {
                    "allowed_apps": {"scheme": True},
                    "allowed_paths": {"scheme": [str(tmp_path)]},
                }
            ),
        )
        bridge.last_error = None
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=file_url
        ) is False
        assert bridge.last_error is not None
        assert "consent" in bridge.last_error.lower()
        assert editor.current_plain_text() == before_text
        MeshraniumConsentStore().grant("scheme", target)
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=file_url
        ) is True
        assert "Local secret" in editor.current_plain_text()

        bridge.last_error = None
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", url=target.as_uri()
        ) is False
        assert bridge.last_error is not None and "file://" in bridge.last_error
        bridge.last_error = None
        assert bridge.dispatch_intent(
            "android.intent.action.VIEW", path=target.as_uri()
        ) is False
        assert bridge.last_error is not None and "file://" in bridge.last_error
    finally:
        set_preference_store(previous_preferences)


def test_android_pending_intent_rejects_unstaged_paths_and_reports_errors(
    build: Any,
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    opened_dir = tmp_path / "cache" / "opened"
    opened_dir.mkdir(parents=True)
    monkeypatch.setenv("SOLIDWRITING_STAGED_INTENT_DIR", str(opened_dir))
    editor = build(doc=doc_of("Staged intent baseline"), ribbon=True)
    bridge = install_android_bridge(editor, qapp, force=True)
    assert bridge is not None
    bundle_dir = tmp_path / "pybundle"
    bundle_dir.mkdir()
    pending_file = bundle_dir / "pending_intent.json"

    outside = tmp_path / "outside.docx"
    sample_doc = DocumentBuilder.create().paragraph("Outside document").build()
    result = write_docx(sample_doc)
    outside.write_bytes(result.bytes if hasattr(result, "bytes") else bytes(result))
    pending_file.write_text(
        json.dumps({"action": "android.intent.action.VIEW", "path": str(outside)}),
        encoding="utf-8",
    )
    assert poll_pending_intent(bridge, bundle_dir=bundle_dir) is False
    assert not pending_file.exists()
    assert bridge.last_error is not None
    assert "staged intent cache" in bridge.last_error
    assert editor.current_plain_text() == "Staged intent baseline"

    inside = opened_dir / "inside.docx"
    inside.write_bytes(outside.read_bytes())
    pending_file.write_text(
        json.dumps({"action": "android.intent.action.VIEW", "path": str(inside)}),
        encoding="utf-8",
    )
    assert poll_pending_intent(bridge, bundle_dir=bundle_dir) is True
    assert "Outside document" in editor.current_plain_text()

    pending_file.write_text(
        json.dumps({"action": "android.intent.action.VIEW", "error": "Rejected by Java"}),
        encoding="utf-8",
    )
    assert poll_pending_intent(bridge, bundle_dir=bundle_dir) is False
    assert bridge.last_error == "Rejected by Java"


def test_android_java_activity_rejects_file_scheme_and_narrows_meshranium() -> None:
    template = (
        REPO_ROOT
        / "packaging"
        / "android"
        / "windows_native"
        / "templates"
        / "SolidWritingActivity.java"
    ).read_text(encoding="utf-8")
    for token in (
        "SOLIDWRITING_STAGED_INTENT_DIR",
        "validateMeshraniumUri",
        "MESHRANIUM_HOST = \"solidwriting\"",
        "meshranium://",
        "Unsupported Meshranium action",
        "SUPPORTED_DOCUMENT_EXTENSIONS",
        "safeStagedName",
        "queryReportedSize",
        "MAX_STAGED_BYTES",
        "MAX_STAGED_NAME_LENGTH",
        "MAX_MESHRANIUM_URL_LENGTH",
        "file:// links are not accepted",
        "rejectIntent",
        "Toast.makeText",
        "rawQuery.indexOf('&')",
        'rawQuery.startsWith("request_id=")',
        "getContentResolver().openInputStream(uri)",
    ):
        assert token in template, token
    assert (
        'file".equalsIgnoreCase(scheme)) {\n'
        "                    resolvedPath = data.getPath();"
    ) not in template


def test_android_meshranium_request_id_stash_handoff(
    build: Any,
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    previous_preferences = preference_store()
    memory_preferences = MemoryPreferenceStore()
    set_preference_store(memory_preferences)
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path / "config"))

    stashed: dict[str, dict[str, Any]] = {
        "req-stash-42": {
            "v": 2,
            "id": "req-stash-42",
            "origin": "mobile",
            "app": "solidwriting",
            "action": "documentize",
            "payload": {
                "source": {
                    "title": "Stashed Mobile Draft",
                    "content": "Pulled securely from loopback stash",
                }
            },
        }
    }
    requested_paths: list[str] = []

    class StashHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - stdlib callback
            requested_paths.append(self.path)
            req_id = self.path.removeprefix("/stash/")
            env = stashed.pop(req_id, None)
            if env is None:
                body = json.dumps(
                    {
                        "v": 2,
                        "status": "error",
                        "code": "preview_expired",
                        "message": "Stashed request_id expired or unknown",
                    }
                ).encode("utf-8")
                self.send_response(404)
            else:
                body = json.dumps(
                    {"v": 2, "status": "ok", "envelope": env}
                ).encode("utf-8")
                self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), StashHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("SOLIDWRITING_MESHRANIUM_RELAY_PORT", str(server.server_port))
    try:
        editor = build(doc=doc_of("Before stash"), ribbon=True)
        bridge = install_android_bridge(editor, qapp, force=True)
        assert bridge is not None

        short_url = build_meshranium_request_id_url(
            "solidwriting", "documentize", "req-stash-42"
        )
        assert parse_meshranium_request_id(short_url) == (
            "solidwriting",
            "documentize",
            "req-stash-42",
        )

        # Disabled by default: must not contact loopback relay at all.
        assert bridge.dispatch_intent("android.intent.action.VIEW", url=short_url) is False
        assert bridge.last_error and "disabled" in bridge.last_error.lower()
        assert requested_paths == []

        # Malformed request_id links are rejected before any HTTP call.
        memory_preferences.set_item("sw-meshranium-enabled", "on")
        for bad in (
            "meshranium://solidwriting/documentize?request_id=../secret",
            "meshranium://solidwriting/documentize?request_id=ok&d=abc",
            "meshranium://solidwriting/documentize?request_id=",
        ):
            assert bridge.dispatch_intent("android.intent.action.VIEW", url=bad) is False
        assert requested_paths == []

        # Enabled + permitted + consented pulls single-use envelope and opens it.
        memory_preferences.set_item(
            "sw-meshranium-permissions",
            json.dumps({"allowed_apps": {"scheme": True}}),
        )
        MeshraniumConsentStore().grant("scheme")
        assert bridge.dispatch_intent("android.intent.action.VIEW", url=short_url) is True
        assert requested_paths == ["/stash/req-stash-42"]
        assert "Pulled securely from loopback stash" in editor.current_plain_text()

        # Replaying the same single-use request_id fails cleanly (404 preview_expired).
        before_replay = editor.current_plain_text()
        bridge.last_error = None
        assert bridge.dispatch_intent("android.intent.action.VIEW", url=short_url) is False
        assert bridge.last_error and "expired" in bridge.last_error.lower()
        assert editor.current_plain_text() == before_replay
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        set_preference_store(previous_preferences)
