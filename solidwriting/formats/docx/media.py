# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write media parts and image references."""

from __future__ import annotations

import itertools
import re
from typing import Protocol

from solidwriting.formats.docx.relationships import Relationships
from solidwriting.formats.docx.types import MediaCollector, WarningSink
from solidwriting.formats.docx.zip import Archive
from solidwriting.model.persist_media import media_id_for_bytes

__all__ = ["EMPTY_MEDIA", "MediaStore", "create_media_store"]

_CONTENT_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    # TIFF ships inside real documents (OOXML keeps legacy .tiff artwork such as
    # a private document header banner) and Qt decodes it natively, so it is just as
    # displayable here as the raster formats above.
    "tif": "image/tiff",
    "tiff": "image/tiff",
}

_HTTP_URL = re.compile(r"^https?://", re.IGNORECASE)

# Session image URLs are unique within the process, by counter.
_IMAGE_SEQ = itertools.count()


def _mint_image_url() -> str:
    return f"sw-image:import/{next(_IMAGE_SEQ)}"


class MediaStore(Protocol):

    def resolve(self, rel_id: str) -> str | None:
        """Session image URL for an image relationship, or None if missing/unsupported."""
        ...

    def external_url(self, rel_id: str) -> str | None:
        """The external URL of a linked ("Link to File") image (r:link → a
        TargetMode="External", http(s) rel), or None for embedded/local/missing
        rels. The portable handle the model keeps in ImageBlock.externalSrc."""
        ...

    def svg_companion(self, rel_id: str) -> tuple[str, str] | None:
        """Resolve an embedded SVG and its content address."""
        ...

    def content_id(self, rel_id: str) -> str | None:
        """Content address for an embedded image relationship."""
        ...

    def urls(self) -> list[str]:
        """Every URL this store created - for ImportResult.mediaUrls (caller revokes)."""
        ...


class _Store:

    __slots__ = ("_archive", "_by_target", "_collect", "_created", "_rels", "_warnings")

    def __init__(
        self,
        archive: Archive,
        rels: Relationships,
        warnings: WarningSink,
        collect: MediaCollector | None = None,
    ) -> None:
        self._archive = archive
        self._rels = rels
        self._warnings = warnings
        self._collect = collect
        # same image referenced twice → one URL
        self._by_target: dict[str, str | None] = {}
        self._created: list[str] = []

    def resolve(self, rel_id: str) -> str | None:
        rel = self._rels.get(rel_id)
        if rel is None:
            self._warnings.add(
                "media-missing",
                "An image reference had no matching relationship — skipped.",
            )
            return None
        if rel.target in self._by_target:
            return self._by_target[rel.target]

        # Linked ("Link to File") images: the target IS the source. Only http(s)
        # targets are loadable directly; file:/local paths are not reachable.
        if rel.external:
            loadable = _HTTP_URL.match(rel.target) is not None
            if not loadable:
                self._warnings.add(
                    "media-external-unreachable",
                    "Linked images pointing at local files cannot be loaded — skipped.",
                )
            else:
                self._warnings.add(
                    "media-external",
                    "Linked (external) images load from their original URL.",
                )
            src = rel.target if loadable else None
            self._by_target[rel.target] = src
            return src

        url: str | None = None
        ext = rel.target[rel.target.rfind(".") + 1 :].lower()
        content_type = _CONTENT_TYPES.get(ext)
        if content_type is None:
            self._warnings.add(
                "media-unsupported",
                f"Some images use formats the editor cannot display (.{ext}, typically metafiles)"
                " — skipped.",
            )
        else:
            data = self._archive.part(rel.target)
            if data is None:
                self._warnings.add(
                    "media-missing",
                    "An image reference had no matching relationship — skipped.",
                )
            elif self._collect is not None:
                # Collector path: hand the bytes to the caller's collector and
                # use the synthetic src it returns; no session image URL.
                url = self._collect.add(data, content_type)
            else:
                # see module docstring.
                url = _mint_image_url()
                self._created.append(url)
        self._by_target[rel.target] = url
        return url

    def external_url(self, rel_id: str) -> str | None:
        rel = self._rels.get(rel_id)
        # Only http(s) linked images are loadable (and re-emittable as a live
        # link); local file: targets are unreachable, so resolve() skipped them
        # and there is no URL to carry.
        if rel is not None and rel.external and _HTTP_URL.match(rel.target):
            return rel.target
        return None

    def content_id(self, rel_id: str) -> str | None:
        rel = self._rels.get(rel_id)
        if rel is None or rel.external or not rel.type.endswith("/image"):
            return None
        data = self._archive.part(rel.target)
        return media_id_for_bytes(data) if data is not None else None

    def svg_companion(self, rel_id: str) -> tuple[str, str] | None:
        rel = self._rels.get(rel_id)
        if (
            rel is None
            or rel.external
            or not rel.type.endswith("/image")
            or not rel.target.lower().endswith(".svg")
        ):
            self._warnings.add(
                "svg-companion-unresolved",
                "An SVG companion relationship was missing or unsupported.",
            )
            return None
        src = self.resolve(rel_id)
        media_id = self.content_id(rel_id)
        if not src or not media_id:
            self._warnings.add(
                "svg-companion-unresolved",
                "An SVG companion relationship was missing or unsupported.",
            )
            return None
        return src, media_id

    def urls(self) -> list[str]:
        return list(self._created)


class _EmptyStore:

    __slots__ = ()

    def resolve(self, rel_id: str) -> str | None:
        return None

    def external_url(self, rel_id: str) -> str | None:
        return None

    def svg_companion(self, rel_id: str) -> tuple[str, str] | None:
        return None

    def content_id(self, rel_id: str) -> str | None:
        return None

    def urls(self) -> list[str]:
        return []


EMPTY_MEDIA: MediaStore = _EmptyStore()


def create_media_store(
    archive: Archive,
    rels: Relationships,
    warnings: WarningSink,
    collect: MediaCollector | None = None,
) -> MediaStore:
    return _Store(archive, rels, warnings, collect)
