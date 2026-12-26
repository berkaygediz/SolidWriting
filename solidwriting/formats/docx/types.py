# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Application pipeline records and the public DOCX intermediate-record facade."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from unified_libs.ooxml.wml.types import (
    BandRefs,
    BookmarkMarker,
    CommentMarker,
    IRAnchorFloat,
    IRBlock,
    IRBorders,
    IRCellMargin,
    IRColumnEntry,
    IRColumns,
    IRCrop,
    IRDocGrid,
    IRDocument,
    IREastAsianLayout,
    IRInline,
    IRInlineBreak,
    IRInlineImage,
    IRInlineMath,
    IRInlinePict,
    IRInlineRuby,
    IRInlineRun,
    IRInlineShape,
    IRLang,
    IRLineNumbering,
    IRListDefinition,
    IRListLevel,
    IRMath,
    IRPageBorderEdge,
    IRPageBorders,
    IRParaBorders,
    IRParagraph,
    IRParaListRef,
    IRParaProps,
    IRPreferredWidth,
    IRPreferredWidthAbs,
    IRPreferredWidthPct,
    IRRawBorder,
    IRRunProps,
    IRSdtListItem,
    IRSdtProps,
    IRSdtStateSymbol,
    IRSection,
    IRSectionPgSize,
    IRShapeChild,
    IRShapeFill,
    IRShapeFillNone,
    IRShapeFillSolid,
    IRShapeGroup,
    IRShapeStroke,
    IRShapeStrokeNone,
    IRShapeStrokeSolid,
    IRSymbol,
    IRTable,
    IRTableCell,
    IRTableFloat,
    IRTableLook,
    IRTableRow,
    IRTableRowProps,
    IRTabStop,
    IRWatermark,
    RevisionMarker,
)

from solidwriting.model.document import Document

__all__ = [
    "BandRefs",
    "BookmarkMarker",
    "CommentMarker",
    "RevisionMarker",
    "FromWorker",
    "FromWorkerDone",
    "FromWorkerError",
    "FromWorkerProgress",
    "IRAnchorFloat",
    "IRBlock",
    "IRBorders",
    "IRCellMargin",
    "IRColumnEntry",
    "IRColumns",
    "IRCrop",
    "IRDocGrid",
    "IRDocument",
    "IRInline",
    "IRInlineBreak",
    "IRInlineImage",
    "IRInlineMath",
    "IRInlinePict",
    "IRInlineRun",
    "IRInlineRuby",
    "IRInlineShape",
    "IRLang",
    "IREastAsianLayout",
    "IRListDefinition",
    "IRListLevel",
    "IRLineNumbering",
    "IRMath",
    "IRPageBorderEdge",
    "IRPageBorders",
    "IRParaBorders",
    "IRParaListRef",
    "IRParaProps",
    "IRParagraph",
    "IRPreferredWidth",
    "IRPreferredWidthAbs",
    "IRPreferredWidthPct",
    "IRRawBorder",
    "IRRunProps",
    "IRSdtListItem",
    "IRSdtProps",
    "IRSdtStateSymbol",
    "IRSection",
    "IRSectionPgSize",
    "IRShapeChild",
    "IRShapeFill",
    "IRShapeFillNone",
    "IRShapeFillSolid",
    "IRShapeGroup",
    "IRShapeStroke",
    "IRShapeStrokeNone",
    "IRWatermark",
    "IRShapeStrokeSolid",
    "IRSymbol",
    "IRTable",
    "IRTableCell",
    "IRTableFloat",
    "IRTableLook",
    "IRTableRow",
    "IRTableRowProps",
    "IRTabStop",
    "ImportError",
    "ImportErrorCode",
    "ImportMedia",
    "ImportPhase",
    "ImportResult",
    "ImportWarning",
    "MediaCollector",
    "RunImportOpts",
    "ToWorker",
    "WarningSink",
]


# ---------------------------------------------------------------------------


ImportPhase = Literal["unzip", "styles", "parse", "map"]

# UNSUPPORTED_DOC: the bytes ARE a compound-file container but not a OOXML 97+
# document this importer understands (broken FIB / piece table / non-Word OLE).
# The importer accepts ``.doc`` separately, so this code covers only broken
# OOXML 97+ files.
ImportErrorCode = Literal[
    "NOT_ZIP",
    "ENCRYPTED",
    "INVALID_PASSWORD",
    "NO_DOCUMENT_PART",
    "MALFORMED_XML",
    "UNSUPPORTED_DOC",
]


class ImportError(Exception):

    def __init__(self, code: ImportErrorCode, message: str) -> None:
        super().__init__(message)
        self.name = "ImportError"
        self.code = code


@dataclass(frozen=True, slots=True)
class ImportWarning:

    code: str
    message: str


class WarningSink:
    """Deduplicating warning collector - a 70-page doc with 400 tabs should say
    (append-only from the outside); ``seen`` is the private ``Set``."""

    __slots__ = ("_seen", "list")

    def __init__(self) -> None:
        self.list: list[ImportWarning] = []
        self._seen: set[str] = set()

    def add(self, code: str, message: str) -> None:
        if code in self._seen:
            return
        self._seen.add(code)
        self.list.append(ImportWarning(code=code, message=message))


@dataclass(frozen=True, slots=True)
class ImportMedia:

    # The synthetic src the mapper put on the ImageBlock (e.g. "sw-media:0").
    src: str
    bytes: bytes
    mime: str


@dataclass(frozen=True, slots=True)
class ImportResult:

    doc: Document
    # Every lossy mapping decision - surfaced, not swallowed.
    warnings: tuple[ImportWarning, ...]
    # Session image URLs created for embedded media; caller revokes when discarded.
    media_urls: tuple[str, ...]
    # Raw embedded image bytes, populated only when run_import is called with
    # collect_media_bytes=True - the collector path, which content-addresses
    # them into its own media store instead of minting session image URLs.
    # Each `src` matches the ImageBlock.src the mapper assigned, so the caller
    # can swap in a media_id. Empty (and media_urls carry session image URLs)
    # in the direct path.
    media: tuple[ImportMedia, ...]
    # TOC entries refreshed automatically while opening the document.
    toc_changed: int = 0


class MediaCollector(Protocol):
    """
    Sink the media store routes raw image bytes to instead of creating a
    session image URL. Returns the src string to stamp on the ImageBlock.
    """

    def add(self, bytes: bytes, mime: str) -> str: ...


@dataclass(frozen=True, slots=True)
class RunImportOpts:

    on_progress: Callable[[ImportPhase, float], None] | None = None
    # Collect raw image bytes (and skip session image URL creation) for
    # callers that content-address media themselves.
    collect_media_bytes: bool | None = None
    # Optional password for decrypting MS-OFFCRYPTO OOXML or encrypted ODT files.
    password: str | None = None


@dataclass(frozen=True, slots=True)
class ToWorker:

    id: int
    buf: bytes


@dataclass(frozen=True, slots=True)
class FromWorkerProgress:

    id: int
    phase: ImportPhase
    pct: float
    type: Literal["progress"] = "progress"


@dataclass(frozen=True, slots=True)
class FromWorkerDone:

    id: int
    result: ImportResult
    type: Literal["done"] = "done"


@dataclass(frozen=True, slots=True)
class FromWorkerError:

    id: int
    code: ImportErrorCode
    message: str
    type: Literal["error"] = "error"


FromWorker = FromWorkerProgress | FromWorkerDone | FromWorkerError
