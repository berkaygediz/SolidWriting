# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for local-only redacted diagnostics export."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from solidwriting.diagnostics_export import (
    build_preview,
    redact_text,
    write_preview_zip,
)


def test_redact_text_masks_personal_paths_accounts_and_addresses() -> None:
    raw = (
        "user C:" + "\\Users\\" + "Alex\\Documents\\draft.docx failed"
        "\n/home/alex/.config/solidwriting/settings.json"
        "\ncontact alex@example.com from 192.168.1.42"
        "\nserial ABC123-987654321"
    )
    redacted = redact_text(raw, extra_tokens=("Alex",))
    assert "Alex" not in redacted
    assert "alex@example.com" not in redacted
    assert "192.168.1.42" not in redacted
    assert "ABC123-987654321" not in redacted
    assert "<USER_HOME>" in redacted
    assert "<HOME>" in redacted
    assert "<EMAIL>" in redacted
    assert "<PRIVATE_IP>" in redacted
    assert "<ID>" in redacted


def test_build_preview_and_zip_are_local_redacted_artifacts(
    tmp_path: Path, monkeypatch
) -> None:
    log = tmp_path / "solidwriting-diag-1.log"
    log.write_text(
        "error at C:" + "\\Users\\" + "Alex\\AppData\\diagnostic.json for Alex\n"
        "session contact@example.org\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SW_DIAG_FILE", str(log))
    preview = build_preview([log])
    assert len(preview.entries) == 1
    assert "Alex" not in preview.summary_text()
    assert "contact@example.org" not in preview.summary_text()
    assert preview.entries[0].original_bytes > 0

    destination = tmp_path / "diagnostics.zip"
    write_preview_zip(preview, destination, app_version="1.0.0")
    with zipfile.ZipFile(destination) as archive:
        names = set(archive.namelist())
        assert names == {"manifest.json", "logs/solidwriting-diag-1.log"}
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        assert manifest["application"] == "SolidWriting"
        assert manifest["version"] == "1.0.0"
        assert manifest["files"][0]["sha256"]
        exported = archive.read("logs/solidwriting-diag-1.log").decode("utf-8")
    assert "Alex" not in exported
    assert "contact@example.org" not in exported


def test_preview_tolerates_missing_files(tmp_path: Path) -> None:
    preview = build_preview([tmp_path / "missing.log"])
    assert preview.entries == ()
    assert write_preview_zip(preview, tmp_path / "empty.zip").is_file()
