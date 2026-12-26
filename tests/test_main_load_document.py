# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Launcher support for OOXML and OpenDocument files."""

from __future__ import annotations

from pathlib import Path

import pytest

import solidwriting.formats.docx.pipeline as pipeline
from solidwriting.__main__ import _load_document
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.types import ImportMedia, ImportResult


@pytest.mark.parametrize("suffix", [".doc", ".docx", ".odt"])
def test_load_document_routes_supported_documents_through_the_importer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
) -> None:
    path = tmp_path / f"smoke{suffix}"
    payload = b"synthetic-document"
    path.write_bytes(payload)
    document = DocumentBuilder.create().build()
    media_bytes = b"image-bytes"
    calls: list[tuple[bytes, object]] = []

    def fake_run_import(data: bytes, opts: object, run_import_opts: object) -> ImportResult:
        calls.append((data, run_import_opts))
        return ImportResult(
            doc=document,
            warnings=(),
            media_urls=(),
            media=(ImportMedia(src="sw-media:0", bytes=media_bytes, mime="image/png"),),
        )

    monkeypatch.setattr(pipeline, "run_import", fake_run_import)

    loaded, media = _load_document(path)

    assert loaded is document
    assert media == {"sw-media:0": media_bytes}
    assert calls and calls[0][0] == payload


class _FakeEditor:
    def __init__(self) -> None:
        self.title = ""
        self._save_path: Path | None = None
        self._save_format: str | None = None

    def set_doc_title(self, name: str) -> None:
        self.title = name


def test_attach_initial_document_sets_title_save_target_and_recent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solidwriting import __main__ as launcher

    recorded: list[Path] = []
    monkeypatch.setattr(
        "solidwriting.ui.start_screen.record_recent_document", recorded.append
    )
    path = tmp_path / "report.docm"
    editor = _FakeEditor()

    launcher._attach_initial_document(editor, path)

    assert editor.title == "report.docm"
    assert editor._save_path == path
    assert editor._save_format == "docm"
    assert recorded == [path]

    legacy = tmp_path / "legacy.doc"
    editor2 = _FakeEditor()
    launcher._attach_initial_document(editor2, legacy)
    assert editor2.title == "legacy.doc"
    assert editor2._save_path is None
    assert editor2._save_format is None
    assert recorded[-1] == legacy
