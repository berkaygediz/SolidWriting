# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Launcher regression tests for corrupt document inputs."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from solidwriting.__main__ import _load_document, main


@pytest.mark.parametrize("suffix", [".docx", ".doc"])
def test_launcher_rejects_corrupt_documents_with_a_typed_import_error(
    tmp_path: Path, suffix: str
) -> None:
    path = tmp_path / f"corrupt{suffix}"
    path.write_bytes(b"\x00\x01not-a-word-document")

    with pytest.raises(Exception) as excinfo:  # noqa: BLE001 - error type is caller-owned code
        _load_document(path)

    err = excinfo.value
    assert getattr(err, "code", None) in {
        "NOT_ZIP",
        "UNSUPPORTED_DOC",
        "MALFORMED_XML",
        "ENCRYPTED",
    }


def test_launcher_rejects_truncated_docx_invalid_xml(tmp_path: Path) -> None:
    path = tmp_path / "truncated.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<broken>")
        archive.writestr("word/document.xml", "<w:document />")

    with pytest.raises(Exception) as excinfo:  # noqa: BLE001 - preserve caller error surface
        _load_document(path)

    assert getattr(excinfo.value, "code", None) == "MALFORMED_XML"


def test_launcher_reports_import_failure_without_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "corrupt.docx"
    path.write_bytes(b"")
    shown: list[tuple[Path, BaseException]] = []

    monkeypatch.setattr(
        "solidwriting.__main__._show_load_failure", lambda p, e: shown.append((p, e))
    )

    result = main([str(path)])

    assert result == 1
    assert shown == [(path, shown[0][1])]
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
