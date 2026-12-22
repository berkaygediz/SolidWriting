# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write the ZIP container that holds a DOCX package."""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from typing import Protocol

from solidwriting.formats.docx.types import ImportError

__all__ = ["Archive", "open_archive"]

_ZIP_MAGIC = b"PK"
_OLE_MAGIC = bytes((0xD0, 0xCF, 0x11, 0xE0))
_IS_MEDIA = re.compile(r"^word/media/")

#: Parts at or below this size are inflated eagerly at open. The main part of
#: a normal document is far smaller; the 64k-page fixture's 423 MB main part
#: stays on disk and is streamed to the parser instead.
_EAGER_MAX_BYTES = 16 * 1024 * 1024

#: Read size for a streamed part. One MiB keeps the parser's window bounded
#: without turning the zip reader into a per-byte call.
_STREAM_CHUNK = 1 << 20


def _is_media(name: str) -> bool:
    return bool(_IS_MEDIA.match(name))


class Archive(Protocol):

    def part(self, name: str) -> bytes | None:
        """Raw bytes of a part by exact name, e.g. "word/document.xml"."""
        ...

    def text(self, name: str) -> str | None:
        """Part decoded as UTF-8 text."""
        ...

    def take_text(self, name: str) -> str | None:
        """Decode a one-shot part and release its raw bytes."""
        ...

    def stream(self, name: str) -> Iterator[bytes]:
        """Yield a part's raw bytes in bounded chunks, without holding it."""
        ...

    def names(self) -> list[str]:
        ...


class _ZipArchive:
    """The open archive and the reads served from it.

    The :class:`zipfile.ZipFile` must outlive lazy media reads. The archive
    also keeps the eagerly inflated ``entries``, the large parts left in the
    container (``_infos``), the media names recorded at open, the decoded-text
    cache and the one-shot ``media_batch_tried`` flag.
    """

    __slots__ = (
        "_entries",
        "_infos",
        "_media_batch_tried",
        "_media_infos",
        "_texts",
        "_zf",
    )

    def __init__(
        self,
        zf: zipfile.ZipFile,
        entries: dict[str, bytes],
        infos: dict[str, zipfile.ZipInfo],
        media_infos: list[zipfile.ZipInfo],
    ) -> None:
        self._zf = zf
        self._entries = entries
        self._infos = infos
        self._media_infos = media_infos
        self._texts: dict[str, str] = {}
        self._media_batch_tried = False

    def part(self, name: str) -> bytes | None:
        found = self._entries.get(name)
        if found is not None:
            return found
        info = self._infos.get(name)
        if info is not None:
            return self._read_large(name, info)
        if _is_media(name):
            return self._lazy_extract(name)
        return None

    def _read_large(self, name: str, info: zipfile.ZipInfo) -> bytes | None:
        try:
            raw = self._zf.read(info)
        except Exception as e:  # a corrupt large part is still a bad container
            raise ImportError("NOT_ZIP", f"Corrupt zip container: {e}") from None
        self._entries[name] = raw  # an explicit full read caches it
        return raw

    def _lazy_extract(self, name: str) -> bytes | None:
        if not self._media_batch_tried:
            self._media_batch_tried = True
            try:
                for info in self._media_infos:
                    if info.filename not in self._entries:
                        self._entries[info.filename] = self._zf.read(info)
                return self._entries.get(name)
            except Exception:  # a corrupt sibling media file falls through
                # to the per-part extraction below, so one bad image doesn't
                # take down every other image.
                pass
        try:
            extracted = self._zf.read(name)
        except KeyError:
            return None
        self._entries[name] = extracted  # cache for repeated references
        return extracted

    def text(self, name: str) -> str | None:
        cached = self._texts.get(name)
        if cached is not None:
            return cached
        raw = self._entries.get(name)
        if raw is None:
            info = self._infos.get(name)
            if info is None:
                return None
            raw = self._read_large(name, info)
            if raw is None:
                return None
        # Replace undecodable bytes instead of failing, matching a lenient
        # text decode.
        decoded = raw.decode("utf-8", errors="replace")
        self._texts[name] = decoded
        return decoded

    def take_text(self, name: str) -> str | None:
        """Decode a large one-shot part and release its raw bytes.

        ``word/document.xml`` is 423MB uncompressed in the 64k-page document.
        Caching both the raw bytes and the decoded string while the parser and
        model mapping run keeps ~846MB alive for no later reader.
        This path pops the raw entry and does not cache the string; the caller
        drops its local after parsing. Missing parts still return None, and an
        already-decoded text (from an earlier ``text`` call) is returned from
        the cache.
        """
        raw = self._entries.pop(name, None)
        if raw is None:
            info = self._infos.get(name)
            if info is None:
                return self._texts.get(name)
            try:
                raw = self._zf.read(info)
            except Exception as e:
                raise ImportError("NOT_ZIP", f"Corrupt zip container: {e}") from None
        return raw.decode("utf-8", errors="replace")

    def stream(self, name: str) -> Iterator[bytes]:
        """Yield a part in bounded chunks, reading it only as it is consumed.

        An eagerly inflated part is yielded as one chunk; a large part is
        inflated chunk by chunk straight from the container, so it is never
        materialised as a second full copy. Streaming does not pop the part:
        an explicit :meth:`part` call still works and caches the full bytes.
        """
        raw = self._entries.get(name)
        if raw is not None:
            yield raw
            return
        info = self._infos.get(name)
        if info is None:
            if _is_media(name):
                raw = self._lazy_extract(name)
                if raw is not None:
                    yield raw
            return
        try:
            with self._zf.open(info) as fp:
                while True:
                    chunk = fp.read(_STREAM_CHUNK)
                    if not chunk:
                        return
                    yield chunk
        except Exception as e:
            raise ImportError("NOT_ZIP", f"Corrupt zip container: {e}") from None

    def names(self) -> list[str]:
        pending = [i.filename for i in self._media_infos if i.filename not in self._entries]
        lazy = [name for name in self._infos if name not in self._entries]
        return [*self._entries, *lazy, *pending]


def open_archive(data: bytes | bytearray) -> Archive:
    """Open a package, or raise the import error the caller shows the user.

    OLE magic → ENCRYPTED, missing PK magic → NOT_ZIP, anything the container
    throws while inflating the non-media half → NOT_ZIP
    ``Corrupt zip container: …``.
    """
    if bytes(data[: len(_OLE_MAGIC)]) == _OLE_MAGIC:
        raise ImportError("ENCRYPTED", "Password-protected documents are not supported.")
    if bytes(data[: len(_ZIP_MAGIC)]) != _ZIP_MAGIC:
        raise ImportError("NOT_ZIP", "Not a .docx file (zip container signature missing).")
    entries: dict[str, bytes] = {}
    infos: dict[str, zipfile.ZipInfo] = {}
    media_infos: list[zipfile.ZipInfo] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(bytes(data)))
        # Eager pass over the central directory in order. Small parts are
        # inflated now; a very large part keeps only its ZipInfo and is read
        # through ``stream`` when the parser needs it.
        for info in zf.infolist():
            if _is_media(info.filename):
                media_infos.append(info)
            elif info.file_size <= _EAGER_MAX_BYTES:
                entries[info.filename] = zf.read(info)
            else:
                infos[info.filename] = info
    except Exception as e:
        raise ImportError("NOT_ZIP", f"Corrupt zip container: {e}") from None
    return _ZipArchive(zf, entries, infos, media_infos)
