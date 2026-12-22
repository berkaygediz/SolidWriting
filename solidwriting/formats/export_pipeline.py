# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run the export pipeline and dispatch PDF output."""

from __future__ import annotations

import os
from dataclasses import replace
from typing import cast

from solidwriting.formats.docx.write_docx import (
    write_docm,
    write_docm_to_path,
    write_docx,
    write_docx_to_path,
)
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pages import resolve_page_refs
from solidwriting.formats.export_types import (
    ExportFormat,
    ExportFormatUnavailable,
    ExportPathResult,
    ExportResult,
    ExportWarning,
    ImageBytes,
)
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.formats.odt import write_fodt, write_odt, write_ott
from solidwriting.formats.recalc.recalc_toc import (
    page_of_block_map as _page_of_block_map,
)
from solidwriting.formats.recalc.recalc_toc import (
    refresh_toc_entries as _refresh_toc_entries,
)
from solidwriting.formats.recalc.recalc_toc import (
    toc_entry_candidates as _toc_entry_candidates,
)
from solidwriting.layout.clones import (
    ARABIC_FONT_FAMILY,
    CJK_FONT_FAMILY,
    HANGUL_FONT_FAMILY,
    HEBREW_FONT_FAMILY,
)
from solidwriting.layout.custom_registry import (
    CustomFontPayload,
    FontsConfig,
    default_font_registry,
    set_active_font_registry,
)
from solidwriting.layout.custom_registry import (
    create_font_registry as _create_font_registry,
)
from solidwriting.layout.engine import LayoutEngineOptions, create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import Block, Document, TableBlock
from solidwriting.model.review_model import ReviewLayer
from solidwriting.model.review_persist import (
    ReviewWarning,
    document_for_docx_with_review,
    document_for_flat_export_with_review,
)

__all__ = [
    "CjkExportConfig",
    "has_toc_entries",
    "page_of_block_map",
    "resolve_page_refs",
    "run_export",
    "run_export_to_path",
]

CjkExportConfig = LayoutEngineOptions

_DEFAULT_CJK = CJK_FONT_FAMILY
_DEFAULT_ARABIC = ARABIC_FONT_FAMILY
_DEFAULT_HANGUL = HANGUL_FONT_FAMILY
_DEFAULT_HEBREW = HEBREW_FONT_FAMILY


def has_toc_entries(doc: Document) -> bool:

    def scan(blocks: tuple[Block, ...]) -> bool:
        for b in blocks:
            if b.kind == "paragraph":
                if b.style.toc_entry:
                    return True
            elif isinstance(b, TableBlock):
                for r in b.rows:
                    for c in r.cells:
                        if scan(c.blocks):
                            return True
        return False

    if scan(doc.blocks):
        return True
    return bool(_toc_entry_candidates(doc))


def page_of_block_map(tree: LayoutTree) -> dict[str, int]:
    """``../recalc/recalcToc`` - same import graph, same name, one implementation."""
    return _page_of_block_map(tree)


def _merge_warnings(
    base: tuple[ExportWarning, ...], extra: tuple[ReviewWarning, ...]
) -> tuple[ExportWarning, ...]:
    if not extra:
        return base
    sink = WarningSink()
    for warning in base:
        for _ in range(max(1, warning.count)):
            sink.warn(warning.code, warning.detail)
    for code, detail in extra:
        sink.warn(code, detail)
    return sink.list()


def run_export(
    doc: Document,
    format: ExportFormat,
    images: ImageBytes | None = None,
    fonts: CustomFontPayload | None = None,
    cjk: LayoutEngineOptions | None = None,
    review: ReviewLayer | None = None,
) -> ExportResult:
    if images is None:
        images = {}
    refreshed = _refresh_toc_entries(doc)
    if refreshed.changed:
        doc = refreshed.doc
    result = _run_export_inner(
        doc, format, images, _resolve_cjk(cjk), fonts, review
    )
    if not result.bytes:
        raise OSError(f"{format.upper()} export produced 0 bytes")
    return result


def _resolve_cjk(cjk: LayoutEngineOptions | None) -> LayoutEngineOptions:
    """Resolve the CJK config once and thread it into every layout this job runs.

    The fallback defaults to the bundled CJK face so a consumer that calls
    ``run_export`` without a cjk config still gets Chinese glyphs (not tofu);
    an empty string opts out. The same applies to the Arabic, Hangul and
    Hebrew fallbacks.
    """
    base = cjk if cjk is not None else LayoutEngineOptions()
    return LayoutEngineOptions(
        cjk_fallback=_DEFAULT_CJK if base.cjk_fallback is None else base.cjk_fallback,
        cjk_locale=base.cjk_locale,
        arabic_fallback=(
            _DEFAULT_ARABIC if base.arabic_fallback is None else base.arabic_fallback
        ),
        hangul_fallback=(
            _DEFAULT_HANGUL if base.hangul_fallback is None else base.hangul_fallback
        ),
        hebrew_fallback=(
            _DEFAULT_HEBREW if base.hebrew_fallback is None else base.hebrew_fallback
        ),
    )


def _attach_review_warnings(
    result: ExportResult, extra: tuple[ReviewWarning, ...]
) -> ExportResult:
    if not extra:
        return result
    return ExportResult(
        bytes=result.bytes,
        warnings=_merge_warnings(result.warnings, extra),
    )


def _run_export_inner(
    doc: Document,
    format: ExportFormat,
    images: ImageBytes,
    cjk_opts: LayoutEngineOptions,
    fonts: CustomFontPayload | None,
    review: ReviewLayer | None = None,
) -> ExportResult:
    review_warnings: tuple[ReviewWarning, ...] = ()
    review_active = review is not None and (
        bool(getattr(review, "suggestions", ())) or bool(getattr(review, "threads", ()))
    )
    if review_active and review is not None:
        if format in ("docx", "docm"):
            doc, review_warnings = document_for_docx_with_review(doc, review)
        else:
            doc, review_warnings = document_for_flat_export_with_review(doc, review)
    # Each job owns its custom-font state: renderPdf builds + tears down a per-job
    # CustomFontRegistry internally, so a later export that omits a family can't
    # inherit an earlier job's fonts.
    if format == "pdf":
        try:
            from solidwriting.formats.pdf.render_pdf import run_pdf_export
        except ModuleNotFoundError as exc:
            raise ExportFormatUnavailable("pdf", str(exc)) from exc
        return _attach_review_warnings(
            run_pdf_export(doc, images, fonts, cjk_opts), review_warnings
        )

    if format == "odt":
        return _attach_review_warnings(write_odt(doc, images), review_warnings)

    if format == "ott":
        return _attach_review_warnings(write_ott(doc, images), review_warnings)

    if format == "fodt":
        return _attach_review_warnings(write_fodt(doc, images), review_warnings)

    if format == "rtf":
        from solidwriting.formats.rtf import export_rtf

        warnings = WarningSink()
        return _attach_review_warnings(
            ExportResult(
                export_rtf(doc, images=images, warn=warnings.warn),
                warnings=warnings.list(),
            ),
            review_warnings,
        )

    if format in ("markdown", "md"):
        from solidwriting.formats.markdown import export_markdown

        warnings = WarningSink()
        return _attach_review_warnings(
            ExportResult(
                export_markdown(doc, images=images, warn=warnings.warn),
                warnings=warnings.list(),
            ),
            review_warnings,
        )

    if format == "html":
        from solidwriting.formats.html import export_html

        warnings = WarningSink()
        title = (
            doc.properties.title
            if doc.properties is not None and doc.properties.title
            else "Document"
        )
        return _attach_review_warnings(
            ExportResult(
                export_html(doc, title=title, images=images, warn=warnings.warn),
                warnings=warnings.list(),
            ),
            review_warnings,
        )

    if format not in ("docx", "docm"):
        raise ValueError(f"Unsupported export format: {format!r}")

    # DOCX/DOCM write family names verbatim, but a live TOC field export still needs a
    # layout pass for each heading's real page (cached PAGEREF result). Scope that
    # pass's custom fonts to a per-job registry, just like the PDF path.
    if not has_toc_entries(doc):
        if format == "docm":
            result = write_docm(doc, images)
        else:
            result = write_docx(doc, images)
    else:
        # A live TOC only refreshes in Word/LibreOffice when settings.xml asks.
        toc_pages = _toc_pages_for_export(doc, cjk_opts, fonts)
        if format == "docm":
            result = write_docm(doc, images, toc_pages, update_fields=True)
        else:
            result = write_docx(doc, images, toc_pages, update_fields=True)
    return _attach_review_warnings(result, review_warnings)


def run_export_to_path(
    doc: Document,
    format: ExportFormat,
    path: str | os.PathLike[str],
    images: ImageBytes | None = None,
    fonts: CustomFontPayload | None = None,
    cjk: LayoutEngineOptions | None = None,
    toc_pages: dict[str, int] | None = None,
    review: ReviewLayer | None = None,
) -> ExportPathResult:
    """Write a DOCX or DOCM directly to ``path`` without an in-memory zip.

    The UI save path uses this so a large ``word/document.xml`` is streamed
    into the archive instead of being built as one string and copied through a
    ``BytesIO``. PDF stays on :func:`run_export`: its renderer already owns its
    output pipeline and the path writer is OOXML-specific.

    ``toc_pages`` lets a caller that already owns a complete layout tree skip
    the export-time re-layout. That re-layout is the dominant cost of saving a
    large document with a live TOC (measured ~38s on the 707-page schema sample
    fixture); the editor passes its installed tree's page map instead.
    """
    if format not in ("docx", "docm"):
        raise ValueError("run_export_to_path supports DOCX and DOCM only")
    if images is None:
        images = {}
    review_warnings: tuple[ReviewWarning, ...] = ()
    if review is not None and (review.suggestions or review.threads):
        doc, review_warnings = document_for_docx_with_review(doc, review)
    refreshed = _refresh_toc_entries(doc)
    if refreshed.changed:
        doc = refreshed.doc
    result = _run_export_to_path_inner(
        doc, path, images, _resolve_cjk(cjk), fonts, toc_pages, format
    )
    if review_warnings:
        result = cast(
            ExportPathResult,
            replace(
                result,
                warnings=_merge_warnings(result.warnings, review_warnings),
            ),
        )
    try:
        actual_size = os.path.getsize(result.path)
    except OSError as exc:
        raise OSError(f"Cannot stat exported {format.upper()} {result.path}: {exc}") from exc
    if result.bytes_written <= 0 or actual_size <= 0:
        raise OSError(f"{format.upper()} export wrote 0 bytes to {result.path}")
    if actual_size != result.bytes_written:
        raise OSError(
            f"Write verification failed for {result.path}: "
            f"expected {result.bytes_written} bytes, found {actual_size}"
        )
    return result


def _run_export_to_path_inner(
    doc: Document,
    path: str | os.PathLike[str],
    images: ImageBytes,
    cjk_opts: LayoutEngineOptions,
    fonts: CustomFontPayload | None,
    toc_pages: dict[str, int] | None = None,
    format: ExportFormat = "docx",
) -> ExportPathResult:
    if not has_toc_entries(doc):
        if format == "docm":
            return write_docm_to_path(doc, path, images)
        return write_docx_to_path(doc, path, images)
    pages = (
        toc_pages
        if toc_pages is not None
        else _toc_pages_for_export(doc, cjk_opts, fonts)
    )
    if format == "docm":
        return write_docm_to_path(doc, path, images, pages, update_fields=True)
    return write_docx_to_path(doc, path, images, pages, update_fields=True)


def _toc_pages_for_export(
    doc: Document,
    cjk_opts: LayoutEngineOptions,
    fonts: CustomFontPayload | None,
) -> dict[str, int]:
    """Lay the document out once for live-TOC page numbers.

    A per-job font registry keeps this pass from inheriting an earlier export's
    families, exactly like the PDF renderer. The registry is restored before
    returning; the caller then writes the DOCX with the resulting map.
    """
    install_measure_host()  # idempotent; BEFORE the synchronous font span
    font_reg = _create_font_registry()
    if fonts is not None:
        font_reg.register(
            FontsConfig(
                disable_builtin=fonts.defs.disable_builtin,
                fonts=fonts.defs.fonts,
            )
        )
    set_active_font_registry(font_reg)
    try:
        try:
            # Same font-backed measurement as the editor host, so the cached
            # PAGEREF page numbers match what the editor (and Word) paginate to -
            # the deterministic context breaks at different lines.
            from solidwriting.formats.pdf.measure_context import PdfMeasureContext
            from solidwriting.layout.metrics import swap_measure_context
        except ModuleNotFoundError as exc:
            raise ExportFormatUnavailable("docx", str(exc)) from exc

        prev_ctx = swap_measure_context(PdfMeasureContext())
        try:
            return page_of_block_map(
                create_layout_engine(font_reg, cjk_opts).layout(doc)
            )
        finally:
            swap_measure_context(prev_ctx)
    finally:
        # Python's per-job registry holds only in-memory definitions (no PDF face
        # bytes to release - metrics come from ``def.sizing``), so dropping the
        # reference IS the clear; the default registry is restored below.
        set_active_font_registry(default_font_registry())
