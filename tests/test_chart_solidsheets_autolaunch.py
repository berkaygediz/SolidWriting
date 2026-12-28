# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for SolidWriting -> SolidSheets auto-launch bridge and inline fallback."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from solidwriting.integrations.meshranium import client as mesh_client
from solidwriting.integrations.meshranium.protocol import MeshraniumResponse


def test_send_edit_embedded_chart_or_launch_retries_after_spawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"send": 0, "popen": 0}

    def fake_send(**kwargs):
        calls["send"] += 1
        if calls["send"] == 1:
            raise OSError("pipe not listening")
        return MeshraniumResponse(v=1, id="1", status="ok", data={"block_id": kwargs["block_id"]})

    def fake_popen(cmd, **kwargs):
        calls["popen"] += 1
        assert cmd == ["solidsheets"]
        return MagicMock()

    monkeypatch.setattr(mesh_client, "send_edit_embedded_chart", fake_send)
    monkeypatch.setattr(mesh_client, "find_solidsheets_command", lambda: ["solidsheets"])
    monkeypatch.setattr(mesh_client.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(mesh_client.time, "sleep", lambda _s: None)

    resp = mesh_client.send_edit_embedded_chart_or_launch(
        block_id="blk-1",
        xlsx_bytes=b"PK\x03\x04",
        title="Sales",
        launch_wait_seconds=1.0,
    )
    assert resp is not None
    assert resp.status == "ok"
    assert calls["popen"] == 1
    assert calls["send"] == 2


def test_send_edit_embedded_chart_or_launch_returns_none_when_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_send(**_kwargs):
        raise OSError("pipe not listening")

    monkeypatch.setattr(mesh_client, "send_edit_embedded_chart", fake_send)
    monkeypatch.setattr(mesh_client, "find_solidsheets_command", lambda: None)

    resp = mesh_client.send_edit_embedded_chart_or_launch(
        block_id="blk-2",
        xlsx_bytes=b"PK\x03\x04",
        title="Sales",
    )
    assert resp is None
