# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Faz B–H: Responsive, Home icon, Smooth Zoom, Meshranium IPC, Web bridge."""

from __future__ import annotations

import importlib.util
import json
from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import QApplication, QBoxLayout

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.integrations.meshranium import (
    MeshraniumEnvelope,
    MeshraniumIpcServer,
    MeshraniumPolicy,
    build_meshranium_url,
    decode_frame,
    dispatch_envelope,
    encode_frame,
    parse_meshranium_url,
)
from solidwriting.model.document import Document
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.responsive import clamp_dialog_size, classify_viewport


def test_v3_responsive_classifies_all_phone_tablet_desktop_orientations():
    assert classify_viewport(360, 780).viewport_class == "phone_portrait_narrow"
    assert classify_viewport(430, 932).viewport_class == "phone_portrait_wide"
    assert classify_viewport(640, 360).viewport_class == "phone_landscape"
    assert classify_viewport(844, 390).viewport_class == "phone_landscape"
    assert classify_viewport(768, 1024).viewport_class == "tablet_portrait"
    assert classify_viewport(1000, 768).viewport_class == "tablet_landscape"
    assert classify_viewport(1080, 800).viewport_class == "desktop_narrow"
    assert classify_viewport(1360, 860).viewport_class == "desktop_standard"
    assert classify_viewport(2560, 1080).viewport_class == "desktop_ultrawide"

    sim = classify_viewport(1360, 860, touch_sim=True)
    assert sim.touch_mode is True
    assert sim.min_hit_px >= 44
    assert clamp_dialog_size(800, 600, 360, 640) == (344, 600)


def test_v3_home_icon_smooth_zoom_and_responsive_backstage(qapp):
    doc = DocumentBuilder.create().paragraph("Home and Zoom test").build()
    ed = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        assert ed.toolbar.home_btn.objectName() == "sw-home-btn"
        ed.toolbar.home_btn.click()
        QApplication.processEvents()
        assert ed.root_stack.currentIndex() == 1
        assert ed._backstage is not None

        # Narrow phone width -> TopToBottom rail
        ed.window.show()
        ed.window.resize(420, 780)
        QApplication.processEvents()
        assert ed._backstage._root_layout.direction() == QBoxLayout.Direction.TopToBottom

        # Desktop width -> LeftToRight sidebar rail
        ed.window.resize(1200, 800)
        QApplication.processEvents()
        assert ed._backstage._root_layout.direction() == QBoxLayout.Direction.LeftToRight
        ed.close_start_screen()

        # Smooth zoom + touch simulation toggles
        ed.set_smooth_zoom_enabled(False)
        ed.animate_zoom_to(1.5)
        assert abs(ed.view.layer.get_zoom() - 1.5) < 0.01
        ed.set_smooth_zoom_enabled(True)
        ed.set_touch_simulation(True)
        assert ed.responsive_state is not None
        assert ed.responsive_state.touch_mode is True
        ed.set_touch_simulation(False)
    finally:
        ed.destroy()


def test_v3_meshranium_protocol_framing_url_and_handlers(tmp_path: Path):
    env = MeshraniumEnvelope(
        v=1,
        id="abc123def456",
        origin="extension",
        source={"type": "extension", "id": "usozluk@example.org", "name": "uSözlük"},
        app="solidwriting",
        action="documentize",
        payload={"source": {"title": "Notes", "content": "Line 1\nLine 2"}},
    )
    framed = encode_frame(env.to_dict())
    decoded, rest = decode_frame(framed)
    assert rest == b""
    assert decoded["action"] == "documentize"

    url = build_meshranium_url(env)
    assert url.startswith("meshranium://solidwriting/documentize?d=")
    parsed = parse_meshranium_url(url)
    assert parsed.id == env.id
    assert parsed.action == "documentize"

    opened_docs: list[tuple[Document, str]] = []
    opened_files: list[Path] = []

    class _Bridge:
        def open_document_from_meshranium(self, doc: Document, title: str) -> None:
            opened_docs.append((doc, title))

        def open_file_from_meshranium(self, path: Path) -> None:
            opened_files.append(path)

        def current_plain_text(self) -> str:
            return "hello world"

    bridge = _Bridge()
    policy = MeshraniumPolicy()
    policy.set_app_allowed("connect", True)
    policy.grant_consent("connect")
    server = MeshraniumIpcServer(
        lambda e: dispatch_envelope(e, bridge, policy=policy, source_app="connect"),
        auth_token="test-token",
    )
    reply_framed = server.handle_raw_frame(
        encode_frame(replace(env, auth="test-token").to_dict())
    )
    reply_obj, _ = decode_frame(reply_framed)
    assert reply_obj["status"] == "ok"
    assert len(opened_docs) == 1
    assert opened_docs[0][1] == "Notes"

    sample = tmp_path / "note.txt"
    sample.write_text("from mobile", encoding="utf-8")
    f_env = MeshraniumEnvelope(
        v=1,
        id="f1",
        origin="mobile",
        app="solidwriting",
        action="send_file",
        payload={"source": {"file": {"path": str(sample)}}},
    )
    mobile_policy = MeshraniumPolicy()
    mobile_policy.set_app_allowed("mobile", True)
    mobile_policy.allow_path("mobile", tmp_path)
    mobile_policy.grant_consent("mobile", sample)
    f_resp = dispatch_envelope(f_env, bridge, policy=mobile_policy, source_app="mobile")
    assert f_resp.status == "ok"
    assert opened_files == [sample.resolve()]


def test_v3_solidwriting_web_bridge_roundtrips_formats():
    bridge_path = Path(__file__).resolve().parents[1] / "solidwriting-web" / "bridge.py"
    spec = importlib.util.spec_from_file_location("sw_web_bridge", bridge_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    initial = json.loads(mod.get_layout_json())
    assert len(initial["pages"]) >= 1
    docx_bytes = mod.export_bytes("docx")
    assert docx_bytes[:2] == b"PK"
    reloaded = json.loads(mod.open_bytes("sample.md", b"# Web Title\n\nBody text"))
    assert len(reloaded["pages"]) >= 1
    assert b"Web Title" in mod.export_bytes("rtf")
