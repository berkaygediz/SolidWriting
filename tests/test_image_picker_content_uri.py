# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for Insert Pictures with Android content URIs."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from PySide6.QtCore import QFileDevice, QIODeviceBase
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QFileDialog

from solidwriting.model.document import ImageBlock
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui import android_entry
from solidwriting.ui.image_registry import clear_images

_CONTENT_URI = "content://com.example.provider/docs/Photo%20One.png"
_GIF_BYTES = base64.b64decode(
    "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
)


class _FakeByteArray:
    """Minimal QByteArray stand-in carrying the ``data()`` accessor QFile uses."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def data(self) -> bytes:
        return self._data


def _fake_qfile_class(store: dict[str, bytes]) -> type[Any]:
    class FakeQFile:
        def __init__(self, path: str) -> None:
            self._path = str(path)
            self._pos = 0
            self._error = QFileDevice.FileError.NoError
            self._error_text = ""

        def open(self, flags: Any) -> bool:
            if flags & QIODeviceBase.OpenModeFlag.ReadOnly:
                if self._path not in store:
                    self._error = QFileDevice.FileError.OpenError
                    self._error_text = "missing content document"
                    return False
                self._pos = 0
                return True
            return False

        def close(self) -> None:
            return None

        def errorString(self) -> str:
            return self._error_text or "fake provider error"

        def size(self) -> int:
            return len(store.get(self._path, b""))

        def read(self, count: int) -> _FakeByteArray:
            data = store.get(self._path, b"")
            chunk = data[self._pos : self._pos + count]
            self._pos += len(chunk)
            return _FakeByteArray(chunk)

    return FakeQFile


def _stub_standard_paths(root: Path) -> type[Any]:
    class _StubStandardPaths:
        class StandardLocation:
            CacheLocation = "cache"

        @staticmethod
        def writableLocation(_location: Any) -> str:
            return str(root)

    return _StubStandardPaths


@pytest.fixture(autouse=True)
def _fresh_registry() -> Iterator[None]:
    clear_images()
    yield
    clear_images()


def _png(tmp_path: Path) -> Path:
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("#3366cc"))
    destination = tmp_path / "picked.png"
    assert image.save(str(destination))
    return destination


def _image_payload(tmp_path: Path, extension: str) -> bytes:
    if extension == ".gif":
        return _GIF_BYTES
    image = QImage(32, 24, QImage.Format.Format_RGB32)
    image.fill(QColor("#3366cc"))
    destination = tmp_path / f"sample{extension}"
    assert image.save(str(destination))
    return destination.read_bytes()


def _caret(editor: Any) -> None:
    editor.set_selection(DocSelection(DocPosition("p0", 0), DocPosition("p0", 0)))


def test_ui_image_picker_stages_content_uri_and_inserts(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _png(tmp_path)
    blob = source.read_bytes()
    fake_qfile = _fake_qfile_class({_CONTENT_URI: blob})
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    monkeypatch.setattr(
        android_entry, "QStandardPaths", _stub_standard_paths(tmp_path / "cache-root")
    )
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(lambda *_a, **_k: (_CONTENT_URI, "PNG image")),
    )
    editor = build()
    _caret(editor)

    editor._ribbon_ctl._pick_and_insert_image()  # noqa: SLF001 - seam under test

    staged = tmp_path / "cache-root" / "content_cache" / "Photo One.png"
    assert staged.is_file()
    assert staged.read_bytes() == blob
    images = [block for block in editor.runtime.doc.blocks if isinstance(block, ImageBlock)]
    assert len(images) == 1
    assert images[0].width_px == 64
    assert images[0].height_px == 48


def test_ui_image_picker_content_uri_error_is_visible(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_qfile = _fake_qfile_class({})
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(lambda *_a, **_k: (_CONTENT_URI, "PNG image")),
    )
    editor = build()
    _caret(editor)

    editor._ribbon_ctl._pick_and_insert_image()  # noqa: SLF001 - seam under test

    assert not [block for block in editor.runtime.doc.blocks if isinstance(block, ImageBlock)]
    box = editor._save_error_box  # noqa: SLF001 - visible notice under test
    assert box is not None
    assert box.windowTitle() == "Could not insert image"
    assert "Image not inserted" in box.text()
    box.close()
    box.deleteLater()


def test_ui_image_picker_rejects_executable_disguised_as_image(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = b"MZ\x90\x00" + b"\x00" * 64
    fake_qfile = _fake_qfile_class({_CONTENT_URI: executable})
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)
    monkeypatch.setattr(
        android_entry, "QStandardPaths", _stub_standard_paths(tmp_path / "cache-root")
    )
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(lambda *_a, **_k: (_CONTENT_URI, "PNG image")),
    )
    editor = build()
    _caret(editor)

    editor._ribbon_ctl._pick_and_insert_image()  # noqa: SLF001 - seam under test

    assert not [block for block in editor.runtime.doc.blocks if isinstance(block, ImageBlock)]
    box = editor._save_error_box  # noqa: SLF001 - visible notice under test
    assert box is not None
    assert box.windowTitle() == "Could not insert image"
    assert "Unsupported content URI image type" in box.text()
    box.close()
    box.deleteLater()


@pytest.mark.parametrize("extension", [".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"])
def test_ui_image_staging_accepts_supported_extensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extension: str
) -> None:
    payload = _image_payload(tmp_path, extension)
    uri = f"content://com.example.provider/images/Photo%20One{extension}"
    fake_qfile = _fake_qfile_class({uri: payload})
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)

    staged = android_entry.stage_image_content_uri(uri, cache_dir=tmp_path / "cache")

    assert staged.name == f"Photo One{extension}"
    assert staged.read_bytes() == payload


@pytest.mark.parametrize(
    ("filename", "payload", "content_type"),
    [
        ("tool.exe", b"MZ\x90\x00" + b"\x00" * 64, None),
        ("photo.png", b"MZ\x90\x00" + b"\x00" * 64, None),
        ("photo.png", b"not an image", "image/png"),
        ("photo.jpg", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, None),
        ("photo.png", None, "application/x-msdownload"),
    ],
)
def test_ui_image_staging_rejects_unsupported_or_mismatched_content(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    payload: bytes | None,
    content_type: str | None,
) -> None:
    if payload is None:
        payload = _png(tmp_path).read_bytes()
    uri = f"content://com.example.provider/images/{filename}"
    fake_qfile = _fake_qfile_class({uri: payload})
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)

    with pytest.raises(OSError, match="Unsupported content URI image type"):
        android_entry.stage_image_content_uri(
            uri, cache_dir=tmp_path / "cache", content_type=content_type
        )
    assert not (tmp_path / "cache").exists()


def test_ui_document_staging_keeps_image_extensions_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blob = _png(tmp_path).read_bytes()
    uri = _CONTENT_URI
    fake_qfile = _fake_qfile_class({uri: blob})
    monkeypatch.setattr(android_entry, "QFile", fake_qfile)

    with pytest.raises(OSError, match="Unsupported content URI document type"):
        android_entry.stage_content_uri(uri, cache_dir=tmp_path / "cache")
