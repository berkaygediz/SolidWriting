# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""DOCX package archive adapter over :mod:`unified_libs.opc.archive`."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NoReturn, cast

from unified_libs.opc.archive import _EAGER_MAX_BYTES as _EAGER_MAX_BYTES
from unified_libs.opc.archive import _IS_MEDIA as _IS_MEDIA
from unified_libs.opc.archive import _OLE_MAGIC as _OLE_MAGIC
from unified_libs.opc.archive import _STREAM_CHUNK as _STREAM_CHUNK
from unified_libs.opc.archive import _ZIP_MAGIC as _ZIP_MAGIC
from unified_libs.opc.archive import Archive
from unified_libs.opc.archive import _is_media as _is_media
from unified_libs.opc.archive import open_archive as _open_opc_archive
from unified_libs.opc.errors import PackageError

from solidwriting.formats.docx.types import ImportError, ImportErrorCode

__all__ = ["Archive", "open_archive"]


def _raise_import_error(exc: PackageError) -> NoReturn:
    raise ImportError(cast(ImportErrorCode, exc.code), str(exc)) from None


class _ZipArchive:
    """Compatibility wrapper that maps OPC package errors to import errors."""

    __slots__ = ("_inner",)

    def __init__(self, inner: Archive) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def part(self, name: str) -> bytes | None:
        try:
            return self._inner.part(name)
        except PackageError as exc:
            _raise_import_error(exc)

    def text(self, name: str) -> str | None:
        try:
            return self._inner.text(name)
        except PackageError as exc:
            _raise_import_error(exc)

    def take_text(self, name: str) -> str | None:
        try:
            return self._inner.take_text(name)
        except PackageError as exc:
            _raise_import_error(exc)

    def stream(self, name: str) -> Iterator[bytes]:
        try:
            yield from self._inner.stream(name)
        except PackageError as exc:
            _raise_import_error(exc)

    def names(self) -> list[str]:
        return self._inner.names()


def open_archive(data: bytes | bytearray) -> Archive:
    """Open a DOCX package, mapping :class:`PackageError` to ``ImportError``.

    OLE magic → ``ENCRYPTED``, missing PK magic → ``NOT_ZIP``, anything the
    container throws while inflating the non-media half → ``NOT_ZIP``
    ``Corrupt zip container: …``.
    """
    try:
        inner = _open_opc_archive(
            data,
            eager_max_bytes=_EAGER_MAX_BYTES,
            stream_chunk=_STREAM_CHUNK,
        )
    except PackageError as exc:
        _raise_import_error(exc)
    return _ZipArchive(inner)
