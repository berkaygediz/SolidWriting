# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Android SAF Save As / PDF export write validation and error surfacing."""

from __future__ import annotations

import importlib
import io
import logging
import zipfile
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of, type_text, wait_for_open
from PySide6.QtCore import QFileDevice, QIODeviceBase
from test_e2e_file_tab_storage import file_dialogs

import solidwriting.formats.export_pipeline as export_pipeline
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx, write_docx_to_path
from solidwriting.formats.export_pipeline import run_export, run_export_to_path
from solidwriting.formats.export_types import (
    ExportFormatUnavailable,
    ExportPathResult,
    ExportResult,
)
from solidwriting.ui import android_entry
from solidwriting.ui.android_entry import (
    content_uri_size,
    write_path_or_content_uri,
)
from solidwriting.ui.main_window import _write_replace

write_docx_module = importlib.import_module("solidwriting.formats.docx.write_docx")

REPO_ROOT = Path(__file__).resolve().parents[1]
ANDROID_URI = "content://com.example.provider/document/audit-output.docx"


class _FakeByteArray:
    """Minimal QByteArray stand-in carrying the ``data()`` accessor QFile uses."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def data(self) -> bytes:
        return self._data


def _fake_qfile_class(
    *,
    drop_writes: bool = False,
    max_write: int | None = None,
    store_limit: int | None = None,
) -> tuple[type[Any], dict[str, bytes], list[int]]:
    store: dict[str, bytes] = {}
    writes: list[int] = []

    class FakeQFile:
        def __init__(self, path: str) -> None:
            self._path = str(path)
            self._buf = bytearray(store.get(self._path, b""))
            self._pos = 0
            self._write = False
            self._error = QFileDevice.FileError.NoError
            self._error_text = ""

        def open(self, flags: Any) -> bool:
            if flags & QIODeviceBase.OpenModeFlag.WriteOnly:
                self._buf = bytearray()
                if drop_writes:
                    store.setdefault(self._path, b"")
                else:
                    store[self._path] = b""
                self._write = True
                self._pos = 0
                return True
            if flags & QIODeviceBase.OpenModeFlag.ReadOnly:
                if self._path not in store:
                    self._error = QFileDevice.FileError.OpenError
                    self._error_text = "missing content document"
                    return False
                self._buf = bytearray(store[self._path])
                self._write = False
                self._pos = 0
                return True
            return False

        def write(self, data: bytes) -> int:
            payload = bytes(data)
            writes.append(len(payload))
            if drop_writes:
                return len(payload)
            accepted = payload if max_write is None else payload[:max_write]
            self._buf = bytearray(self._buf[: self._pos]) + bytearray(accepted)
            self._pos += len(accepted)
            stored = bytes(self._buf)
            if store_limit is not None:
                stored = stored[:store_limit]
            store[self._path] = stored
            return len(accepted)

        def flush(self) -> bool:
            return self._error == QFileDevice.FileError.NoError

        def close(self) -> None:
            if self._write and not drop_writes and store_limit is None:
                store[self._path] = bytes(self._buf)

        def error(self) -> QFileDevice.FileError:
            return self._error

        def errorString(self) -> str:
            return self._error_text or "fake provider error"

        def size(self) -> int:
            return len(store.get(self._path, b""))

        def read(self, count: int) -> _FakeByteArray:
            data = store.get(self._path, b"")
            chunk = data[self._pos : self._pos + count]
            self._pos += len(chunk)
            return _FakeByteArray(chunk)

        def readAll(self) -> _FakeByteArray:
            return _FakeByteArray(store.get(self._path, b""))

    return FakeQFile, store, writes


def test_android_saf_local_write_rejects_empty_and_partial_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "data.bin"
    with pytest.raises(OSError, match="empty"):
        write_path_or_content_uri(target, b"")
    assert not target.exists()

    write_path_or_content_uri(target, b"complete-bytes")
    assert target.read_bytes() == b"complete-bytes"

    original = target.read_bytes()

    def refuse_swap(_src: object, _dst: object) -> None:
        raise OSError("swap refused")

    monkeypatch.setattr(android_entry.os, "replace", refuse_swap)
    with pytest.raises(OSError, match="swap refused"):
        write_path_or_content_uri(target, b"replacement")
    assert target.read_bytes() == original
    assert [p.name for p in tmp_path.iterdir()] == ["data.bin"]


def test_android_saf_content_uri_write_chunks_and_stats_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_qfile, store, writes = _fake_qfile_class(max_write=128)
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    uri = "content://com.example.provider/document/chunked.docx"
    payload = bytes(range(256)) * 40

    write_path_or_content_uri(uri, payload)

    assert store[uri] == payload
    assert content_uri_size(uri) == len(payload)
    assert len(writes) >= (len(payload) + 127) // 128


def test_android_saf_content_uri_write_rejects_silent_zero_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class(drop_writes=True)
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    uri = "content://com.example.provider/document/zero.docx"

    with pytest.raises(OSError, match="0 bytes"):
        write_path_or_content_uri(uri, b"%PDF-1.4 should not disappear")
    assert store[uri] == b""

    partial_qfile, partial_store, _ = _fake_qfile_class(store_limit=16)
    monkeypatch.setattr(android_entry, "QFile", partial_qfile)
    partial_uri = "content://com.example.provider/document/partial.pdf"
    with pytest.raises(OSError, match="provider reports 16"):
        write_path_or_content_uri(partial_uri, b"%PDF-1.4 " * 10)
    assert len(partial_store[partial_uri]) == 16


def test_write_replace_rejects_empty_blob_and_preserves_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out.pdf"
    target.write_bytes(b"%PDF-1.4 old payload")

    with pytest.raises(OSError, match="empty"):
        _write_replace(target, b"")
    assert target.read_bytes() == b"%PDF-1.4 old payload"

    original_write = Path.write_bytes

    def short_write(self: Path, data: bytes) -> int:
        return original_write(self, data[: max(1, len(data) // 2)])

    monkeypatch.setattr(Path, "write_bytes", short_write)
    with pytest.raises(OSError, match="Write verification failed"):
        _write_replace(target, b"%PDF-1.4 new payload that must not land")
    assert target.read_bytes() == b"%PDF-1.4 old payload"
    assert not any(p.name.endswith(".part") for p in tmp_path.iterdir())


def test_write_docx_to_path_atomic_failure_preserves_target_and_cleans_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = DocumentBuilder.create().paragraph("atomic docx").build()
    target = tmp_path / "atomic.docx"
    write_docx_to_path(doc, target)
    original = target.read_bytes()

    def fail_zip(_zf: Any, _name: str, _content: Any) -> None:
        raise OSError("simulated zip write failure")

    monkeypatch.setattr(write_docx_module, "_zip_write", fail_zip)
    with pytest.raises(OSError, match="simulated zip write failure"):
        write_docx_to_path(doc, target)
    assert target.read_bytes() == original
    assert not any(p.name.endswith(".part") for p in tmp_path.iterdir())


def test_export_pipeline_rejects_empty_renderer_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = doc_of("empty output guard")
    monkeypatch.setattr(
        export_pipeline,
        "_run_export_inner",
        lambda *_a, **_k: ExportResult(bytes=b"", warnings=()),
    )
    with pytest.raises(OSError, match="produced 0 bytes"):
        run_export(doc, "docx")

    target = tmp_path / "zero.docx"
    target.write_bytes(b"")
    monkeypatch.setattr(
        export_pipeline,
        "write_docx_to_path",
        lambda *_a, **_k: ExportPathResult(path=str(target), bytes_written=0),
    )
    with pytest.raises(OSError, match="wrote 0 bytes"):
        run_export_to_path(doc, "docx", target)


def test_stream_save_validation_rejects_zero_byte_output(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=doc_of("stream validation"))
    temp = tmp_path / ".stream.docx.part"
    target = tmp_path / "stream.docx"
    payloads: list[Any] = []
    editor._save_finished.connect(payloads.append)

    monkeypatch.setattr(
        export_pipeline,
        "run_export_to_path",
        lambda *_a, **_k: ExportPathResult(path=str(temp), bytes_written=0),
    )
    editor._run_stream_save(
        editor.runtime.doc, temp, target, {}, None, None, None, False
    )

    assert payloads
    ok, _target, bytes_written, _warnings, error = payloads[0]
    assert ok is False
    assert bytes_written == 0
    assert error is not None and "0 bytes" in str(error)
    assert not target.exists()
    assert not temp.exists()

    editor._saving_document = editor.runtime.doc
    editor._on_save_finished(payloads[0])
    assert editor.flash_item.text().startswith('Could not save "stream.docx"')
    assert editor._save_error_box is not None
    assert "0 bytes" in editor._save_error_box.text()
    editor._save_error_box.close()


def test_android_saf_save_as_docx_content_uri_preserves_uri_and_retargets_save(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    editor = build(doc=doc_of("content uri document"))
    type_text(editor, " edited")
    uri = "content://com.example.provider/document/solidwriting_saveas.docx"
    monkeypatch.setattr(editor, "_should_stream_save", lambda: True)

    with file_dialogs(
        save_path=uri, selected="OOXML document (*.docx)"
    ):
        editor.save_docx_as()

    blob = store[uri]
    assert len(blob) > 0
    assert blob[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        assert "word/document.xml" in archive.namelist()
    assert editor._save_path == uri
    assert editor._save_format == "docx"
    assert editor.is_document_dirty() is False
    assert editor._save_error_box is None

    type_text(editor, " again")
    with file_dialogs() as calls:
        assert editor.save_docx() is True
    assert calls == []
    assert editor._save_path == uri
    updated = store[uri]
    assert updated != blob
    assert updated[:2] == b"PK"


def test_android_saf_save_as_docm_uses_remembered_provider_display_name(
    build: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import json
    import zipfile

    from solidwriting.ui.main_window import _target_name, _target_suffix

    opaque_uri = "content://com.android.providers.downloads.documents/document/228"
    names = tmp_path / "content_uri_names.json"
    names.write_text(json.dumps({opaque_uri: "phone-saved.docm"}), encoding="utf-8")
    monkeypatch.setenv("SOLIDWRITING_CONTENT_URI_NAMES", str(names))
    assert _target_suffix(opaque_uri) == ".docm"
    assert _target_name(opaque_uri) == "phone-saved.docm"

    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    editor = build(doc=doc_of("docm cached name document"))
    type_text(editor, " edited")
    monkeypatch.setattr(editor, "_should_stream_save", lambda: True)
    with file_dialogs(save_path=opaque_uri, selected="OOXML document (*.docx)"):
        editor.save_docx_as()
    assert editor._save_error_box is None
    assert editor._save_path == opaque_uri
    assert editor._save_format == "docm"
    assert not editor._doc_dirty
    saved = store[opaque_uri]
    assert saved[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(saved)) as archive:
        content_types = archive.read("[Content_Types].xml").decode("utf-8")
        assert "application/vnd.ms-word.document.macroEnabled.main+xml" in content_types
        assert (
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document.main+xml"
        ) not in content_types
        assert not any("vba" in name.lower() for name in archive.namelist())


def test_android_saf_save_as_docx_content_uri_failure_is_visible(
    build: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class(drop_writes=True)
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    editor = build(doc=doc_of("failing content uri"))
    type_text(editor, " dirty")
    uri = "content://com.example.provider/document/broken.docx"
    caplog.set_level(logging.ERROR, logger="solidwriting.ui.main_window")

    with file_dialogs(save_path=uri, selected="OOXML document (*.docx)"):
        editor.save_docx_as()

    assert store.get(uri, b"") == b""
    assert editor._save_path is None
    assert editor.is_document_dirty() is True
    assert editor.flash_item.text().startswith("Could not export document:")
    assert "0 bytes" in editor.flash_item.text()
    assert editor._save_error_box is not None
    box = editor._save_error_box
    assert box.isVisible()
    assert "Could not export document" in box.text()
    assert "0 bytes" in box.text()
    assert any("Could not export document" in rec.getMessage() for rec in caplog.records)
    box.close()


def test_android_saf_pdf_export_content_uri_writes_nonempty_pdf(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    editor = build(doc=doc_of("pdf content uri"))
    type_text(editor, " for export")
    uri = "content://com.example.provider/document/audit-export.pdf"

    with file_dialogs(save_path=uri, selected="PDF document (*.pdf)"):
        assert editor.export_as("pdf") is True

    blob = store[uri]
    assert len(blob) > 100
    assert blob.startswith(b"%PDF")
    assert editor._save_path is None
    assert editor.flash_item.text().startswith("Exported document (")
    assert editor._save_error_box is None


def test_android_saf_pdf_export_failure_surfaces_visible_error(
    build: Any,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    uri = "content://com.example.provider/document/audit-export.pdf"
    store[uri] = b""
    editor = build(doc=doc_of("pdf failure content"))
    editor._doc_dirty = True

    def fail_pdf(_fmt: Any) -> Any:
        raise ExportFormatUnavailable("pdf", "reportlab/uharfbuzz missing")

    monkeypatch.setattr(editor, "_export_bytes", fail_pdf)
    caplog.set_level(logging.ERROR, logger="solidwriting.ui.main_window")
    with file_dialogs(save_path=uri, selected="PDF document (*.pdf)"):
        assert editor.export_as("pdf") is False

    assert store[uri] == b""
    assert editor._save_path is None
    assert editor.is_document_dirty() is True
    assert editor.flash_item.text().startswith("Could not export document:")
    assert "optional PDF dependencies" in editor.flash_item.text()
    assert editor._save_error_box is not None
    box = editor._save_error_box
    assert box.isVisible()
    assert "optional PDF dependencies" in box.text()
    assert any("Could not export document" in rec.getMessage() for rec in caplog.records)
    box.close()


def test_android_activity_takes_persistable_uri_permission() -> None:
    template = (
        REPO_ROOT
        / "packaging"
        / "android"
        / "windows_native"
        / "templates"
        / "SolidWritingActivity.java"
    ).read_text(encoding="utf-8")
    assert "onActivityResult(" in template
    assert "takePersistableUriPermission(" in template
    assert "FLAG_GRANT_PERSISTABLE_URI_PERMISSION" in template


def test_android_content_uri_ctrl_s_keeps_original_target(
    build: Any,
    qapp: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)

    class _StubStandardPaths:
        class StandardLocation:
            CacheLocation = "cache"

        @staticmethod
        def writableLocation(_location: Any) -> str:
            return str(tmp_path / "cache")

    monkeypatch.setattr(android_entry, "QStandardPaths", _StubStandardPaths)

    editor = build(doc=doc_of("scratch"), ribbon=True)
    original_doc = DocumentBuilder.create().paragraph("Provider original text").build()
    written = write_docx(original_doc)
    original_blob = written.bytes if hasattr(written, "bytes") else bytes(written)
    uri = "content://com.example.provider/document/original.docx"
    store[uri] = original_blob

    with file_dialogs(open_path=uri, selected="OOXML document (*.docx)"):
        editor.open_docx()
    assert wait_for_open(editor, qapp)
    assert editor._save_path == uri
    assert editor._save_format == "docx"
    assert editor.current_plain_text() == "Provider original text"
    cache_path = tmp_path / "cache" / "content_cache" / "original.docx"
    assert cache_path.is_file()
    staged_before = cache_path.read_bytes()
    assert staged_before == original_blob

    type_text(editor, " edited")
    assert editor.is_document_dirty() is True
    assert editor.save_docx() is True
    assert editor._save_path == uri
    assert editor.is_document_dirty() is False
    assert store[uri] != original_blob
    updated_blob = store[uri]
    assert updated_blob[:2] == b"PK"
    updated_doc = run_import(updated_blob).doc
    updated_text = " ".join(
        run.text
        for block in updated_doc.blocks
        for run in getattr(block, "runs", ())
    )
    assert "Provider original text" in updated_text
    assert "edited" in updated_text
    assert cache_path.read_bytes() == staged_before

    new_uri = "content://com.example.provider/document/copy.docx"
    with file_dialogs(save_path=new_uri, selected="OOXML document (*.docx)"):
        editor.save_docx_as()
    assert editor._save_path == new_uri
    assert store[new_uri][:2] == b"PK"
    new_blob = store[new_uri]
    original_after_save_as = store[uri]
    assert original_after_save_as == updated_blob

    type_text(editor, " second")
    assert editor.save_docx() is True
    assert editor._save_path == new_uri
    assert store[uri] == original_after_save_as
    assert store[new_uri] != new_blob
    assert cache_path.read_bytes() == staged_before


def test_android_staged_content_uri_validates_name_and_size(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    sample = DocumentBuilder.create().paragraph("Staged content").build()
    written = write_docx(sample)
    blob = written.bytes if hasattr(written, "bytes") else bytes(written)

    traversal_uri = "content://com.example.provider/user/..%2F..%2Fevil.docx"
    store[traversal_uri] = blob
    cache_dir = tmp_path / "cache"
    staged = android_entry.stage_content_uri(traversal_uri, cache_dir=cache_dir)
    assert staged.name == "evil.docx"
    assert staged.resolve().parent == cache_dir.resolve()
    assert staged.read_bytes() == blob

    empty_uri = "content://com.example.provider/document/empty.docx"
    store[empty_uri] = b""
    with pytest.raises(OSError, match="empty"):
        android_entry.stage_content_uri(empty_uri, cache_dir=cache_dir)

    bad_uri = "content://com.example.provider/document/tool.exe"
    store[bad_uri] = b"MZ-not-a-document"
    with pytest.raises(OSError, match="Unsupported content URI document type"):
        android_entry.stage_content_uri(bad_uri, cache_dir=cache_dir)

    monkeypatch.setattr(android_entry, "MAX_STAGED_URI_BYTES", 8)
    big_uri = "content://com.example.provider/document/big.docx"
    store[big_uri] = b"x" * 9
    with pytest.raises(OSError, match="too large"):
        android_entry.stage_content_uri(big_uri, cache_dir=cache_dir)


@pytest.mark.parametrize(
    "extension", [".docx", ".doc", ".odt", ".rtf", ".md", ".txt"]
)
def test_android_staged_document_content_uri_allowlist_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extension: str,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    uri = f"content://com.example.provider/document/sample{extension}"
    payload = f"valid document payload for {extension}".encode()
    store[uri] = payload

    staged = android_entry.stage_content_uri(uri, cache_dir=tmp_path / "cache")

    assert staged.name == f"sample{extension}"
    assert staged.read_bytes() == payload


def test_android_staged_document_content_uri_rejects_executable_payload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_qfile, store, _writes = _fake_qfile_class()
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    uri = "content://com.example.provider/document/disguised.docx"
    store[uri] = b"MZ\x90\x00" + b"\x00" * 64

    with pytest.raises(OSError, match="Unsupported content URI document type"):
        android_entry.stage_content_uri(uri, cache_dir=tmp_path / "cache")
    assert not (tmp_path / "cache").exists()
