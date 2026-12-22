# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Records exchanged between the editor shell and the export pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

__all__ = [
    "EXPORT_FORMAT_EXTENSIONS",
    "ExportFormat",
    "ExportFormatUnavailable",
    "ExportPathResult",
    "ExportPhase",
    "ExportResult",
    "ExportWarning",
    "ImageBytes",
    "export_format_for_suffix",
]

ExportFormat = Literal[
    "pdf", "docx", "docm", "odt", "ott", "fodt", "rtf", "markdown", "md", "html"
]

EXPORT_FORMAT_EXTENSIONS: dict[ExportFormat, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "docx": (".docx",),
    "docm": (".docm",),
    "odt": (".odt",),
    "ott": (".ott",),
    "fodt": (".fodt",),
    "rtf": (".rtf",),
    "markdown": (".md", ".markdown"),
    "md": (".md", ".markdown"),
    "html": (".html", ".htm"),
}

_SUFFIX_TO_FORMAT: dict[str, ExportFormat] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".docm": "docm",
    ".odt": "odt",
    ".ott": "ott",
    ".fodt": "fodt",
    ".rtf": "rtf",
    ".md": "md",
    ".markdown": "markdown",
    ".html": "html",
    ".htm": "html",
}


def export_format_for_suffix(suffix: str) -> ExportFormat | None:
    """Return the export format for a filename extension, or ``None``."""
    key = suffix.lower()
    if key and not key.startswith("."):
        key = f".{key}"
    return _SUFFIX_TO_FORMAT.get(key)


ExportPhase = Literal["measure", "layout", "render", "zip"]

ImageBytes = dict[str, bytes]


class ExportFormatUnavailable(RuntimeError):
    """Raised when an export format's optional backend is not installed."""

    def __init__(self, format: ExportFormat | str, detail: str | None = None) -> None:
        self.format = format
        message = (
            f"exporting to {format} requires the optional PDF dependencies; "
            f"install them with ``pip install solidwriting[pdf]``"
        )
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


@dataclass(slots=True)
class ExportWarning:
    """A deduplicated, lossy-mapping note. ``count`` = how many times it fired.
    Mutable."""

    code: str
    count: int = 1
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ExportResult:

    bytes: bytes
    warnings: tuple[ExportWarning, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class ExportPathResult:
    """A docx written straight to disk, without an in-memory package.

    the 64k-page document's XML is 423 MB. The path exporter streams
    it into the zip entry, so the UI only needs the final file size and the
    warning sink - never the full bytes blob.
    """

    path: str
    bytes_written: int
    warnings: tuple[ExportWarning, ...] = field(default=())
