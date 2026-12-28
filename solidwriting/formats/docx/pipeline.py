# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Run the DOCX import pipeline from package bytes to a document model."""

from __future__ import annotations

import gc
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Final, Literal

from unified_libs.cfb.cfb import CfbError
from unified_libs.msdoc.errors import DocError, EncryptedDocError
from unified_libs.ooxml.chart_writer import ChartPayload
from unified_libs.ooxml.diagrams import DiagramPayload
from unified_libs.ooxml_crypto import (
    EncryptedDocumentError,
    EncryptionIntegrityError,
    InvalidPasswordError,
    UnsupportedEncryptionError,
    decrypt_odt,
    decrypt_ooxml,
    is_encrypted_odt,
    is_encrypted_ooxml,
)
from unified_libs.xml.emitter import stringify_verbatim
from unified_libs.xml.model import XmlNode

from solidwriting.formats.doc.importer import load_document
from solidwriting.formats.docx.comments_xml import (
    parse_comments,
    parse_comments_extended,
    parse_comments_extensible,
    parse_comments_ids,
    parse_comments_rels,
)
from solidwriting.formats.docx.content_types import find_main_document_part
from solidwriting.formats.docx.docprops import parse_doc_properties
from solidwriting.formats.docx.document_parser import (
    parse_document_stream,
    parse_document_xml,
    parse_endnotes_xml,
    parse_footnotes_xml,
    parse_header_footer_xml,
)
from solidwriting.formats.docx.map_to_model import (
    LinkResolver,
    Mapper,
    RefPgSize,
    RefSectionOwn,
    build_stylesheet,
    build_table_styles,
    create_mapper,
    map_sdts,
)
from solidwriting.formats.docx.media import MediaStore, create_media_store
from solidwriting.formats.docx.numbering import EMPTY_NUMBERING, parse_numbering_xml
from solidwriting.formats.docx.people_xml import parse_people
from solidwriting.formats.docx.relationships import (
    Relationships,
    find_by_type,
    parse_relationships,
    rels_part_for,
)
from solidwriting.formats.docx.settings_xml import COMPAT_LEGACY_FLAGS, capture_settings_children
from solidwriting.formats.docx.styles import (
    EMPTY_STYLES,
    create_style_resolver,
    parse_styles_xml,
    resolve_table_style,
)
from solidwriting.formats.docx.theme import EMPTY_THEME, Theme, parse_theme_xml
from solidwriting.formats.docx.types import (
    BandRefs,
    ImportError,
    ImportMedia,
    ImportPhase,
    ImportResult,
    IRParagraph,
    IRSdtProps,
    IRWatermark,
    MediaCollector,
    RunImportOpts,
    WarningSink,
)
from solidwriting.formats.docx.units import round2, twips_to_px
from solidwriting.formats.docx.xml import attr, el, els, num_attr, on_off, parse_xml, root_el
from solidwriting.formats.docx.zip import Archive, open_archive
from solidwriting.model.document import (
    Block,
    CommentDef,
    CompatSetting,
    Document,
    ImageBlock,
    Paragraph,
    SectionPatch,
    SectionProps,
    TableBlock,
    Watermark,
)
from solidwriting.model.note_numbering import NoteNumberFormat, first_note_numbering
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.toc import mark_imported_toc_entries, refresh_toc_entries

__all__ = [
    "ParsedSettings",
    "link_resolver_for",
    "map_bands",
    "map_story",
    "parse_settings",
    "part_by_rel_type",
    "part_name_by_rel_type",
    "rels_of",
    "run_import",
]


_DEFAULT_MAIN_PART: Final = "word/document.xml"
_DEFAULT_STYLES_PART: Final = "word/styles.xml"
_DEFAULT_THEME_PART: Final = "word/theme/theme1.xml"
_DEFAULT_NUMBERING_PART: Final = "word/numbering.xml"
_DEFAULT_SETTINGS_PART: Final = "word/settings.xml"
_DEFAULT_FOOTNOTES_PART: Final = "word/footnotes.xml"
_DEFAULT_ENDNOTES_PART: Final = "word/endnotes.xml"
_DEFAULT_COMMENTS_PART: Final = "word/comments.xml"
_DEFAULT_PEOPLE_PART: Final = "word/people.xml"
_DEFAULT_COMMENTS_EXTENDED_PART: Final = "word/commentsExtended.xml"
_DEFAULT_COMMENTS_IDS_PART: Final = "word/commentsIds.xml"
_DEFAULT_COMMENTS_EXTENSIBLE_PART: Final = "word/commentsExtensible.xml"
_DEFAULT_COMMENTS_RELS_PART: Final = "word/_rels/comments.xml.rels"
# Conventional package-property names for producers that skip the root rels part.
_DEFAULT_CORE_PROPS_PART: Final = "docProps/core.xml"
_DEFAULT_APP_PROPS_PART: Final = "docProps/app.xml"
_REF_PAGE_WIDTH_TWIPS: Final = 12240.0
_REF_PAGE_HEIGHT_TWIPS: Final = 15840.0
_DEFAULT_TAB_STOP_TWIPS: Final = 720.0
# Legacy OOXML binary (OLE2/CFB) signature - same bytes zip.py sniffs, kept as a
# local copy so the dispatch does not reach into a private module constant.
_OLE_MAGIC: Final = bytes((0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1))


def _note_numbering(ir: Any) -> tuple[NoteNumberFormat, NoteNumberFormat]:
    """Resolve the document-global note numbering (footnotes, endnotes).

    The effective-section order is the in-paragraph section breaks in document
    order, then the body-level sectPr. The first declaring section wins; the
    model parser falls back to decimal for corruption and keeps the raw token
    for unknown formats so the mapper can warn once.
    """
    fn_xmls: list[str | None] = []
    en_xmls: list[str | None] = []
    for block in ir.blocks:
        if not isinstance(block, IRParagraph):
            continue
        fn_xmls.append(block.props.section_footnote_pr_xml)
        en_xmls.append(block.props.section_endnote_pr_xml)
    body = ir.section
    fn_xmls.append(None if body is None else body.footnote_pr_xml)
    en_xmls.append(None if body is None else body.endnote_pr_xml)
    return first_note_numbering(fn_xmls), first_note_numbering(en_xmls)


def run_import(
    data: bytes,
    on_progress: Callable[[ImportPhase, float], None] | None = None,
    opts: RunImportOpts | None = None,
) -> ImportResult:
    """``on_progress`` is the positional callback;
    ``opts.on_progress`` wins over it when both are given.
    The import body runs with gen2 GC suppressed: on schema sample the natural gen2
    runs inside import measured 1.67s of 13.81s (869ms + 479ms + small ones)
    while every gen1 was 3-13ms (~0.2s total), so only gen2 is worth
    deferring.  The exit ``freeze + collect(2) + unfreeze`` resets the gen2
    counter for ~0ms (a frozen collect skips the whole heap), so the deferred
    full traversal lands only after 10 fresh gen1 runs — inside normal
    editing, never on the open path."""
    saved = gc.get_threshold()
    # Windows C long is 32-bit: sys.maxsize overflows set_threshold().
    gc.set_threshold(saved[0], saved[1], 2**31 - 1)
    try:
        return _run_import_impl(data, on_progress, opts)
    finally:
        gc.freeze()
        try:
            gc.collect(2)
        finally:
            gc.unfreeze()
        gc.set_threshold(*saved)


def _run_doc_import(
    data: bytes,
    progress: Callable[[ImportPhase, float], None],
    warnings: WarningSink,
    collector: MediaCollector | None,
    media_records: list[ImportMedia],
) -> ImportResult:
    """Legacy OOXML binary (``.doc``, OLE2/CFB) half of the import dispatch. Python-first
    extension: the docx archive reader only knows "zip or ENCRYPTED", so a healthy ``.doc``
    would be mislabelled as password-protected. The real password test is the FIB
    ``fEncrypted`` bit, raised by the reader as :class:`EncryptedDocError` and mapped to the
    SAME ENCRYPTED code + message the .docx path uses, so callers keep one branch. Everything
    else this reader cannot represent (a broken FIB/piece table, a non-Word compound file)
    surfaces as ``UNSUPPORTED_DOC`` with the format error's own message. Pictures ride the
    same ``MediaCollector`` the docx mapper uses (bytes -> ``sw-media:N`` src +
    """
    progress("unzip", 0)
    add_media = collector.add if collector is not None else None
    try:
        doc = load_document(data, add_media=add_media, warn=warnings.add)
    except EncryptedDocError as exc:
        raise ImportError("ENCRYPTED", "Password-protected documents are not supported.") from exc
    except (DocError, CfbError) as exc:
        raise ImportError("UNSUPPORTED_DOC", str(exc)) from exc
    progress("unzip", 1)
    progress("styles", 1)
    progress("parse", 1)
    progress("map", 1)
    return ImportResult(
        doc=doc,
        warnings=tuple(warnings.list),
        media_urls=(),
        media=tuple(media_records),
    )


def _run_import_impl(
    data: bytes,
    on_progress: Callable[[ImportPhase, float], None] | None = None,
    opts: RunImportOpts | None = None,
) -> ImportResult:
    """Body of ``run_import``; the wrapper owns the public contract."""

    def progress(phase: ImportPhase, pct: float) -> None:
        cb = opts.on_progress if opts is not None and opts.on_progress is not None else on_progress
        if cb is not None:
            cb(phase, pct)

    warnings = WarningSink()

    # Collector path: collect raw image bytes instead of minting session image URLs.
    # Each call returns a synthetic src ("sw-media:N") the mapper stamps on the
    # ImageBlock, so the caller can match bytes -> block and swap in a media_id.
    media_records: list[ImportMedia] = []
    collector: MediaCollector | None = (
        _BytesCollector(media_records)
        if opts is not None and opts.collect_media_bytes
        else None
    )

    password = opts.password if opts is not None else None

    progress("unzip", 0)
    # Encrypted OOXML packages live inside an OLE2/CFB envelope with
    # EncryptionInfo + EncryptedPackage streams. Sniff and decrypt those BEFORE
    # falling back to the legacy binary .doc importer so password-protected
    # .docx files never get misclassified as broken .doc containers.
    if data[: len(_OLE_MAGIC)] == _OLE_MAGIC:
        if is_encrypted_ooxml(data):
            if password is None:
                raise ImportError(
                    "ENCRYPTED", "This document is password-protected."
                ) from EncryptedDocumentError(
                    "Password required to open encrypted OOXML document."
                )
            try:
                data = decrypt_ooxml(data, password)
            except InvalidPasswordError as exc:
                raise ImportError(
                    "INVALID_PASSWORD", "Incorrect password for this encrypted document."
                ) from exc
            except (
                UnsupportedEncryptionError,
                EncryptionIntegrityError,
                EncryptedDocumentError,
            ) as exc:
                raise ImportError("ENCRYPTED", str(exc)) from exc
        else:
            return _run_doc_import(data, progress, warnings, collector, media_records)
    from solidwriting.formats.odt import is_odt_package, run_odt_import

    if is_odt_package(data):
        if is_encrypted_odt(data):
            if password is None:
                raise ImportError(
                    "ENCRYPTED", "This document is password-protected."
                ) from EncryptedDocumentError(
                    "Password required to open encrypted ODT document."
                )
            try:
                data = decrypt_odt(data, password)
            except InvalidPasswordError as exc:
                raise ImportError(
                    "INVALID_PASSWORD", "Incorrect password for this encrypted document."
                ) from exc
            except (
                UnsupportedEncryptionError,
                EncryptionIntegrityError,
                EncryptedDocumentError,
            ) as exc:
                raise ImportError("ENCRYPTED", str(exc)) from exc
        result = run_odt_import(data, progress, collector)
        return replace(result, media=tuple(media_records))
    archive = open_archive(data)
    progress("unzip", 1)

    content_types = archive.text("[Content_Types].xml")
    found = find_main_document_part(content_types) if content_types is not None else None
    main_part = _DEFAULT_MAIN_PART if found is None else found
    archive_names = archive.names()
    if main_part not in archive_names:
        raise ImportError(
            "NO_DOCUMENT_PART", f'Main document part "{main_part}" not found in the archive.'
        )
    has_vba_parts = any(
        name.lower().startswith("word/vbaproject")
        or name.lower() in ("word/vbadata.xml", "word/vbasignature.bin")
        for name in archive_names
    )
    macro_enabled_main = content_types is not None and "macroEnabled" in content_types
    if has_vba_parts:
        warnings.add(
            "docm-macros-stripped",
            "VBA macros were removed from this document; "
            "macros are not preserved when saving.",
        )
    elif macro_enabled_main:
        warnings.add(
            "docm-macros-stripped",
            "VBA macros are not supported; macros are not preserved when saving.",
        )

    # Relationships locate styles/theme/header/footer/media parts; conventional
    # names are the fallback for minimal producers that skip the rels part.
    rels = rels_of(archive, main_part)
    custom_xml_relationship_types = {
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml",
        "http://purl.oclc.org/ooxml/officeDocument/relationships/customXml",
    }
    custom_xml_package = None
    if any(rel.type in custom_xml_relationship_types for rel in rels.values()):
        from solidwriting.formats.docx.custom_xml_package import read_package

        custom_xml_package = read_package(archive, main_part, content_types)
        if custom_xml_package is None:
            warnings.add(
                "custom-xml-part-dropped",
                "Custom XML package relationships could not be preserved safely.",
            )

    # Package properties (docProps/*) hang off the PACKAGE root rels, not off
    # the document part, so they need their own lookup - with the same
    # conventional-name fallback for producers that write no _rels/.rels.
    root_rels = rels_of(archive, "")
    core_props_part = (
        part_name_by_rel_type(root_rels, "core-properties") or _DEFAULT_CORE_PROPS_PART
    )
    app_props_part = (
        part_name_by_rel_type(root_rels, "extended-properties") or _DEFAULT_APP_PROPS_PART
    )
    custom_props_part = (
        part_name_by_rel_type(root_rels, "custom-properties") or "docProps/custom.xml"
    )
    custom_props_xml = archive.text(custom_props_part)
    properties = parse_doc_properties(
        archive.text(core_props_part), archive.text(app_props_part), custom_props_xml
    )
    if custom_props_xml is not None and (properties is None or properties.custom_xml is None):
        warnings.add(
            "custom-properties-dropped",
            "Custom properties were not preserved: the part is invalid or uses relationships.",
        )

    progress("styles", 0)
    styles_xml = part_by_rel_type(archive, rels, "styles")
    if styles_xml is None:
        styles_xml = archive.text(_DEFAULT_STYLES_PART)
    styles = parse_styles_xml(styles_xml, warnings) if styles_xml is not None else EMPTY_STYLES
    theme_xml = part_by_rel_type(archive, rels, "theme")
    if theme_xml is None:
        theme_xml = archive.text(_DEFAULT_THEME_PART)
    theme = parse_theme_xml(theme_xml) if theme_xml is not None else EMPTY_THEME
    resolver = create_style_resolver(styles, theme)
    numbering_xml = part_by_rel_type(archive, rels, "numbering")
    if numbering_xml is None:
        numbering_xml = archive.text(_DEFAULT_NUMBERING_PART)
    numbering = parse_numbering_xml(numbering_xml) if numbering_xml is not None else EMPTY_NUMBERING
    progress("styles", 1)

    def _resolve_linked_part(rel_id: str) -> str | None:
        rel = rels.get(rel_id)
        if rel is None or rel.external or not rel.target:
            return None
        return archive.text(rel.target)

    def _resolve_chart_package(rel_id: str) -> ChartPayload | None:
        rel = rels.get(rel_id)
        if rel is None or rel.external or not rel.target:
            return None
        chart_xml = archive.text(rel.target)
        if chart_xml is None:
            return None
        style_xml: str | None = None
        colors_xml: str | None = None
        xlsx_bytes: bytes | None = None
        child_rels_text = archive.text(rels_part_for(rel.target))
        if child_rels_text:
            child_rels = parse_relationships(child_rels_text, rel.target)
            for child_rel in child_rels.values():
                if child_rel.external or not child_rel.target:
                    continue
                rtype = child_rel.type
                if rtype.endswith("/chartStyle") and style_xml is None:
                    style_xml = archive.text(child_rel.target)
                elif rtype.endswith("/chartColorStyle") and colors_xml is None:
                    colors_xml = archive.text(child_rel.target)
                elif (
                    rtype.endswith("/package")
                    or child_rel.target.lower().endswith(".xlsx")
                ) and xlsx_bytes is None:
                    xlsx_bytes = archive.part(child_rel.target)
        return ChartPayload(
            chart_xml=chart_xml,
            style_xml=style_xml,
            colors_xml=colors_xml,
            xlsx_bytes=xlsx_bytes,
            chart_id=rel.target,
        )

    def _resolve_diagram_drawing(dm_rel_id: str) -> str | None:
        rel = rels.get(dm_rel_id)
        if rel is not None and not rel.external and rel.target:
            candidate = rel.target.replace("/data", "/drawing")
            if candidate != rel.target:
                text = archive.text(candidate)
                if text is not None:
                    return text
        for candidate_rel in rels.values():
            if not candidate_rel.external and candidate_rel.type.endswith("/diagramDrawing"):
                text = archive.text(candidate_rel.target)
                if text is not None:
                    return text
        return None

    def _resolve_diagram_package(
        dm_rid: str,
        lo_rid: str | None,
        qs_rid: str | None,
        cs_rid: str | None,
    ) -> DiagramPayload | None:
        data_xml = _resolve_linked_part(dm_rid)
        layout_xml = _resolve_linked_part(lo_rid) if lo_rid else None
        quick_style_xml = _resolve_linked_part(qs_rid) if qs_rid else None
        colors_xml = _resolve_linked_part(cs_rid) if cs_rid else None
        drawing_xml = _resolve_diagram_drawing(dm_rid)
        if data_xml is None and drawing_xml is None:
            return None
        return DiagramPayload(
            data_xml=data_xml or "",
            layout_xml=layout_xml,
            quick_style_xml=quick_style_xml,
            colors_xml=colors_xml,
            drawing_xml=drawing_xml,
        )

    progress("parse", 0)
    # The main part can be hundreds of megabytes in a very large document.
    # Streaming keeps only a bounded window alive; the fallback decodes the
    # whole part once and releases it before the mapper allocates the model.
    stream = getattr(archive, "stream", None)
    if stream is not None:
        ir = parse_document_stream(
            lambda: stream(main_part),
            main_part,
            warnings,
            theme=theme,
            part_resolver=_resolve_linked_part,
            diagram_resolver=_resolve_diagram_drawing,
            chart_package_resolver=_resolve_chart_package,
            diagram_package_resolver=_resolve_diagram_package,
        )
    else:
        document_xml = archive.take_text(main_part)
        if document_xml is None:
            raise ImportError(
                "NO_DOCUMENT_PART",
                f'Main document part "{main_part}" not found in the archive.',
            )
        ir = parse_document_xml(
            document_xml,
            main_part,
            warnings,
            theme=theme,
            part_resolver=_resolve_linked_part,
            diagram_resolver=_resolve_diagram_drawing,
            chart_package_resolver=_resolve_chart_package,
            diagram_package_resolver=_resolve_diagram_package,
        )
        del document_xml
    progress("parse", 1)

    progress("map", 0)
    # Reference page size for section-break geometry comparison: the document's
    # own section, falling back to Letter (so an explicit-size mid-doc section
    # still compares against the implied default).
    ref_pg_size = RefPgSize(
        w=_REF_PAGE_WIDTH_TWIPS
        if ir.section is None or ir.section.page_width_twips is None
        else ir.section.page_width_twips,
        h=_REF_PAGE_HEIGHT_TWIPS
        if ir.section is None or ir.section.page_height_twips is None
        else ir.section.page_height_twips,
    )
    # Model table styles must exist at map time so table cells can borrow
    # conditional shading and formatting (firstRow / band cells) from their w:tblStyle.
    table_styles = build_table_styles(styles, theme=theme)
    mapper = create_mapper(
        warnings,
        resolver,
        ir.sdts,
        numbering,
        lambda style_id: resolve_table_style(styles, style_id),
        ref_pg_size,
        RefSectionOwn(
            line_numbering=None if ir.section is None else ir.section.line_numbering,
            page_number_start=None if ir.section is None else ir.section.page_number_start,
            header_dist_twips=None if ir.section is None else ir.section.header_dist_twips,
            footer_dist_twips=None if ir.section is None else ir.section.footer_dist_twips,
        ),
        # OOXML sizes a run that resolves no w:sz at 10pt once the document
        # defines any styles at all; with no style definitions it falls back
        # to its own template default (12pt) instead.
        has_style_definitions=bool(styles.styles),
        table_styles=table_styles,
        style_data=styles,
        note_numbering=_note_numbering(ir),
    )
    media_stores: list[MediaStore] = []

    def media_for(part_rels: Relationships) -> MediaStore:
        store = create_media_store(archive, part_rels, warnings, collector)
        media_stores.append(store)
        return store

    blocks = mapper.map_blocks(
        ir.blocks, media_for(rels), link_resolver_for(rels), body_story=True
    )
    if len(blocks) == 0:
        blocks.append(mapper.empty_paragraph())  # caret needs a home
    section = mapper.map_section(ir.section)
    # w:background is document-global -> the body section's page fill.
    if ir.page_color_hex:
        object.__setattr__(section, "page_color_hex", f"#{ir.page_color_hex}")

    # Header/footer parts are full block stories with their OWN rels (images and
    # hyperlinks in a header resolve through header1.xml.rels, not the document's).
    # Their content controls join the document's sdt registry. The first/even
    # variants only apply when OOXML would use them (w:titlePg / settings evenAndOdd).
    settings_xml = part_by_rel_type(archive, rels, "settings")
    if settings_xml is None:
        settings_xml = archive.text(_DEFAULT_SETTINGS_PART)
    settings = (
        parse_settings(settings_xml, warnings)
        if settings_xml is not None
        else ParsedSettings(False)
    )
    even_and_odd = settings.even_and_odd
    title_pg = False if ir.section is None or ir.section.title_pg is None else ir.section.title_pg
    # OOXML's text watermark is document-wide and lives in the header parts, so
    # collect it across every band and keep the FIRST one found (matches OOXML,
    # which draws one watermark on every page).
    watermark_out: list[IRWatermark] = []
    map_bands(
        section,
        "header",
        None if ir.section is None else ir.section.header_refs,
        title_pg,
        even_and_odd,
        archive,
        rels,
        mapper,
        media_for,
        warnings,
        ir.sdts,
        watermark_out,
        theme=theme,
    )
    map_bands(
        section,
        "footer",
        None if ir.section is None else ir.section.footer_refs,
        title_pg,
        even_and_odd,
        archive,
        rels,
        mapper,
        media_for,
        warnings,
        ir.sdts,
        watermark_out,
        theme=theme,
    )
    for mid_patch, mid_h_refs, mid_f_refs, mid_title_pg in mapper.mid_section_bands():
        h_ok = map_bands(
            mid_patch,
            "header",
            mid_h_refs,
            mid_title_pg,
            even_and_odd,
            archive,
            rels,
            mapper,
            media_for,
            warnings,
            ir.sdts,
            watermark_out,
            theme=theme,
        )
        f_ok = map_bands(
            mid_patch,
            "footer",
            mid_f_refs,
            mid_title_pg,
            even_and_odd,
            archive,
            rels,
            mapper,
            media_for,
            warnings,
            ir.sdts,
            watermark_out,
            theme=theme,
        )
        if not (h_ok and f_ok):
            warnings.add(
                "section-bands-flattened",
                "Per-section headers/footers on section breaks were not"
                " applied (the document section's are used).",
            )

    # Footnotes: map the bodies of the notes actually referenced (in document
    # order, so numbering matches). Each note's own rels resolve its media/links.
    footnote_part = part_name_by_rel_type(rels, "footnotes")
    if footnote_part is None:
        footnote_part = _DEFAULT_FOOTNOTES_PART
    footnote_xml = archive.text(footnote_part)
    footnote_extras: list[str] = []
    footnote_ir = (
        parse_footnotes_xml(
            footnote_xml, footnote_part, warnings, ir.sdts, footnote_extras
        )
        if footnote_xml is not None
        else {}
    )
    footnotes: dict[str, tuple[Paragraph | ImageBlock, ...]] = {}
    foot_ctx: _NoteCtx | None = None
    for ref in mapper.footnote_refs():
        body_ir = footnote_ir.get(ref.docx_id)
        if body_ir is None:
            warnings.add("footnote-missing", "A footnote reference had no matching note body.")
            continue
        if foot_ctx is None:
            foot_rels = rels_of(archive, footnote_part)
            foot_ctx = _NoteCtx(media=media_for(foot_rels), link=link_resolver_for(foot_rels))
        note_blocks = mapper.map_blocks(body_ir, foot_ctx.media, foot_ctx.link)
        kept = [b for b in note_blocks if isinstance(b, (Paragraph, ImageBlock))]
        if any(isinstance(b, TableBlock) for b in note_blocks):
            warnings.add(
                "footnote-tables",
                "Tables inside footnotes were dropped (note tables are not supported).",
            )
        if any(isinstance(b, ImageBlock) for b in note_blocks):
            warnings.add(
                "footnote-images",
                "Images in footnotes are preserved, but their placement may be approximated: "
                "images can be shown inline, resized, or omitted from the preview.",
            )
        if any(not isinstance(b, (Paragraph, TableBlock, ImageBlock)) for b in note_blocks):
            warnings.add(
                "footnote-blocks",
                "Unsupported content inside footnotes was dropped.",
            )
        if kept:
            footnotes[ref.note_id] = tuple(kept)

    # Endnotes: same shape as footnotes, but laid out at the document end. Map the
    # bodies of the notes actually referenced (document order, so numbering matches).
    endnote_part = part_name_by_rel_type(rels, "endnotes")
    if endnote_part is None:
        endnote_part = _DEFAULT_ENDNOTES_PART
    endnote_xml = archive.text(endnote_part)
    endnote_extras: list[str] = []
    endnote_ir = (
        parse_endnotes_xml(
            endnote_xml, endnote_part, warnings, ir.sdts, endnote_extras
        )
        if endnote_xml is not None
        else {}
    )
    # Walk the refs unconditionally so a document with w:endnoteReference markers
    # but no real note bodies (missing part, only pseudo-notes) still surfaces an
    # endnote-missing warning rather than silently dropping doc.endnotes. The note
    # part's rels/media are resolved lazily, only once a body is actually found.
    endnotes: dict[str, tuple[Paragraph | ImageBlock, ...]] = {}
    end_ctx: _NoteCtx | None = None
    for ref in mapper.endnote_refs():
        body_ir = endnote_ir.get(ref.docx_id)
        if body_ir is None:
            warnings.add("endnote-missing", "An endnote reference had no matching note body.")
            continue
        if end_ctx is None:
            end_rels = rels_of(archive, endnote_part)
            end_ctx = _NoteCtx(media=media_for(end_rels), link=link_resolver_for(end_rels))
        note_blocks = mapper.map_blocks(body_ir, end_ctx.media, end_ctx.link)
        kept = [b for b in note_blocks if isinstance(b, (Paragraph, ImageBlock))]
        if any(isinstance(b, TableBlock) for b in note_blocks):
            warnings.add(
                "endnote-tables",
                "Tables inside endnotes were dropped (note tables are not supported).",
            )
        if any(isinstance(b, ImageBlock) for b in note_blocks):
            warnings.add(
                "endnote-images",
                "Images in endnotes are preserved, but their placement may be approximated: "
                "images can be shown inline, resized, or omitted from the preview.",
            )
        if any(not isinstance(b, (Paragraph, TableBlock, ImageBlock)) for b in note_blocks):
            warnings.add(
                "endnote-blocks",
                "Unsupported content inside endnotes was dropped.",
            )
        if kept:
            endnotes[ref.note_id] = tuple(kept)
    progress("map", 1)

    doc_kw: dict[str, Any] = {"section": section, "blocks": tuple(blocks)}
    if custom_xml_package is not None:
        doc_kw["custom_xml_parts"], doc_kw["custom_xml_roots"] = custom_xml_package
    if footnotes:
        doc_kw["footnotes"] = footnotes
    if endnotes:
        doc_kw["endnotes"] = endnotes
    # Pseudo-notes (separator/continuationSeparator) captured verbatim; absent
    # when the source parts carried none or the capture fell back to the drop.
    if footnote_extras:
        doc_kw["footnote_pseudo_notes_xml"] = tuple(footnote_extras)
    if endnote_extras:
        doc_kw["endnote_pseudo_notes_xml"] = tuple(endnote_extras)
    sdts = map_sdts(ir.sdts)
    if sdts:
        doc_kw["sdts"] = sdts
    lists = mapper.lists()
    if lists:
        doc_kw["lists"] = lists
    bookmarks = mapper.bookmarks()
    if bookmarks:
        doc_kw["bookmarks"] = bookmarks
    # Package comments: word/comments.xml carries the bodies, while the ANCHORS
    # come from the body walk (w:commentRangeStart/End -> mapper.comment_ranges).
    # A comment whose part entry survives but whose anchor did not (or vice
    # versa) still keeps its text; it just has no range to highlight. Only set
    # when the package actually had comments, so a clean document exports no
    # part it never had.
    comments = parse_comments(
        archive.text(part_name_by_rel_type(rels, "comments") or _DEFAULT_COMMENTS_PART)
    )
    if comments:
        comment_ranges = mapper.comment_ranges()
        anchored: dict[str, CommentDef] = {}
        for cid, meta in comments.items():
            anchor = comment_ranges.get(cid)
            anchored[cid] = replace(meta, start=anchor[0], end=anchor[1]) if anchor else meta
        doc_kw["comments"] = anchored
    # word/people.xml pairs comment authors with presence metadata (provider,
    # user id, disabled flag). Captured verbatim: the pairing carries no editing
    # semantics we can model, but dropping the part loses the information. Only
    # set when the package had it.
    people = parse_people(
        archive.text(part_name_by_rel_type(rels, "people") or _DEFAULT_PEOPLE_PART)
    )
    if people is not None:
        doc_kw["people_xml"] = people
    # Comment companion parts (commentsExtended / commentsIds / commentsExtensible)
    # and the comments part's own relationships (word/_rels/comments.xml.rels,
    # which carries the drawings/hyperlinks a comment body can reference) are
    # captured verbatim. The pairings inside them carry no semantics we can
    # model, but dropping the parts breaks formatted comment bodies on save.
    # Only set when the package had the part, and only when it parses - a
    # malformed part is dropped, never fatal.
    for kind, key, default in (
        ("commentsExtended", "comments_extended_xml", _DEFAULT_COMMENTS_EXTENDED_PART),
        ("commentsIds", "comments_ids_xml", _DEFAULT_COMMENTS_IDS_PART),
        ("commentsExtensible", "comments_extensible_xml", _DEFAULT_COMMENTS_EXTENSIBLE_PART),
    ):
        name = part_name_by_rel_type(rels, kind)
        raw = archive.text(name or default)
        if not raw:
            continue
        parsed = {
            "commentsExtended": parse_comments_extended,
            "commentsIds": parse_comments_ids,
            "commentsExtensible": parse_comments_extensible,
        }[kind](raw)
        if parsed is not None:
            doc_kw[key] = parsed
    comments_rels_name = part_name_by_rel_type(rels, "comments")
    if comments_rels_name:
        comments_rels = archive.text(
            rels_part_for(comments_rels_name) or _DEFAULT_COMMENTS_RELS_PART
        )
        if comments_rels:
            parsed = parse_comments_rels(comments_rels)
            if parsed is not None:
                doc_kw["comments_rels_xml"] = parsed
    # The theme part is stored verbatim (people.xml / docDefaults precedent) so
    # a OOXML-authored theme (colour/font scheme) survives a save cycle. Only
    # re-emitted when the source package had one.
    if theme_xml is not None:
        doc_kw["theme_xml"] = theme_xml
    # Tracked changes come entirely from the body walk (w:ins / w:del carry
    # author, date and payload inline), so there is no companion part to read.
    # Only set when the package actually had them, for the same reason as
    # comments: a clean document must export nothing it never had.
    revisions = mapper.revisions()
    if revisions:
        doc_kw["revisions"] = revisions
    # Style gallery: ALL defined paragraph/character styles (w:name labels) -- so
    # authored-but-unapplied styles survive a round-trip (matches OOXML).
    stylesheet = build_stylesheet(styles)
    if stylesheet is not None:
        doc_kw["stylesheet"] = stylesheet
    # All defined table styles -> Document.table_styles (built above, before
    # the mapper so conditional cell shading could borrow them).
    if table_styles is not None:
        doc_kw["table_styles"] = table_styles

    # TOC field: capture its instruction (for verbatim re-emit) and mark the
    # flattened entry paragraphs as live tocEntry (stripping their cached numbers)
    # so export round-trips them as a real, refreshable field, not frozen text.
    # When the field has no entries (e.g. a document that carries an empty TOC field),
    # record the field's block (captured at map time, not by ordinal) so a headless
    # render can BUILD the entries in place.
    toc = mapper.toc_field()
    if toc is not None:
        doc_kw["toc_instruction"] = toc.instruction

    # Custom (non-built-in) fields captured during the body walk -- their result
    # blocks already carry the matching field_id (see map_to_model).
    if ir.fields is not None:
        doc_kw["fields"] = ir.fields

    # the mapper has consumed the IR and its caches. Drop both before
    # constructing the final Document, so the parsed nodes and per-mapper style
    # tables do not overlap with the model at the import peak.
    del ir
    del mapper
    del blocks

    # Document-level settings.xml bits: a non-default tab interval honored at layout,
    # and compat triples round-tripped verbatim.
    if settings.default_tab_stop_px is not None:
        doc_kw["default_tab_stop_px"] = settings.default_tab_stop_px
    # w:mirrorMargins only lands on the model when OOXML actually declared it.
    if settings.mirror_margins:
        doc_kw["mirror_margins"] = True
    if settings.even_and_odd:
        doc_kw["even_and_odd_headers"] = True
    if settings.compat_settings is not None:
        doc_kw["compat_settings"] = settings.compat_settings
    if settings.compat_legacy_flags:
        doc_kw["compat_legacy_flags"] = settings.compat_legacy_flags
    if settings.compat_do_not_use_html_paragraph_auto_spacing is not None:
        doc_kw["compat_do_not_use_html_paragraph_auto_spacing"] = (
            settings.compat_do_not_use_html_paragraph_auto_spacing
        )
    if settings.auto_hyphenation:
        doc_kw["auto_hyphenation"] = True
    if settings.hyphenation_zone_px is not None:
        doc_kw["hyphenation_zone_px"] = settings.hyphenation_zone_px
    if settings.consecutive_hyphen_limit is not None:
        doc_kw["consecutive_hyphen_limit"] = settings.consecutive_hyphen_limit
    if settings.do_not_hyphenate_caps:
        doc_kw["do_not_hyphenate_caps"] = True
    if settings.update_fields_on_open is not None:
        doc_kw["update_fields_on_open"] = settings.update_fields_on_open
    if settings.display_background_shape is not None:
        doc_kw["display_background_shape"] = settings.display_background_shape
    if settings.doc_id:
        doc_kw["doc_id"] = settings.doc_id
    # The Restrict Editing lock, verbatim (absent stays absent - no lock is
    # invented for a file that had none).
    if settings.document_protection_xml:
        doc_kw["document_protection_xml"] = settings.document_protection_xml
    if settings.settings_extra_xml:
        doc_kw["settings_extra_xml"] = settings.settings_extra_xml
    # Package properties: only set when the package actually carried some, so a
    # document without them stays without them (and exports no new part).
    if properties is not None:
        doc_kw["properties"] = properties
    # OOXML's text watermark, hoisted out of the header parts (first one wins).
    if watermark_out:
        w = watermark_out[0]
        doc_kw["watermark"] = Watermark(
            text=w.text,
            font=w.font,
            color_hex=w.color_hex,
            diagonal=w.diagonal,
            semitransparent=w.semitransparent,
        )

    doc = Document(**doc_kw)
    toc_changed = 0
    if toc is not None:
        marked = mark_imported_toc_entries(doc)
        doc = marked.doc
        if marked.count == 0:
            object.__setattr__(doc, "toc_anchor_block_id", toc.block_id)
        else:
            # Recalculate existing TOC entry labels/targets on open so stale
            # cached headings never survive as visible content. Page numbers of
            # live tocEntry rows are resolved by layout; cached text numbers are
            # refreshed at export/layout time.
            refreshed = refresh_toc_entries(doc)
            doc = refreshed.doc
            toc_changed = refreshed.changed

    return ImportResult(
        doc=doc,
        warnings=tuple(warnings.list),
        media_urls=tuple(url for store in media_stores for url in store.urls()),
        media=tuple(media_records),
        toc_changed=toc_changed,
    )


class _BytesCollector:

    __slots__ = ("records",)

    def __init__(self, records: list[ImportMedia]) -> None:
        self.records = records

    def add(self, bytes: bytes, mime: str) -> str:
        src = f"sw-media:{media_id_for_bytes(bytes)}"
        self.records.append(ImportMedia(src=src, bytes=bytes, mime=mime))
        return src


@dataclass(frozen=True, slots=True)
class _NoteCtx:

    media: MediaStore
    link: LinkResolver


def map_story(
    archive: Archive,
    document_rels: Relationships,
    rel_id: str | None,
    mapper: Mapper,
    media_for: Callable[[Relationships], MediaStore],
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps],
    watermark_out: list[IRWatermark] | None = None,
    *,
    theme: Theme = EMPTY_THEME,
) -> list[Block] | None:
    if not rel_id:
        return None
    rel = document_rels.get(rel_id)
    xml = archive.text(rel.target) if rel is not None and not rel.external else None
    if rel is None or xml is None:
        warnings.add(
            "header-missing", "A referenced header/footer part was missing from the archive."
        )
        return None
    part_rels = rels_of(archive, rel.target)
    story_ir = parse_header_footer_xml(xml, rel.target, warnings, sdts, watermark_out, theme=theme)
    blocks = mapper.map_blocks(story_ir, media_for(part_rels), link_resolver_for(part_rels))
    return blocks if len(blocks) > 0 else None


def map_bands(
    section: SectionProps | SectionPatch,
    kind: Literal["header", "footer"],
    refs: BandRefs | None,
    title_pg: bool,
    even_and_odd: bool,
    archive: Archive,
    rels: Relationships,
    mapper: Mapper,
    media_for: Callable[[Relationships], MediaStore],
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps],
    watermark_out: list[IRWatermark] | None = None,
    *,
    theme: Theme = EMPTY_THEME,
) -> bool:
    """
    Map a band's default/first/even references onto the section's slots. First
    applies only with w:titlePg; even only with settings evenAndOdd -- matching
    when OOXML actually renders them. Returns False if any active ref failed.
    """
    if refs is None:
        return True

    def slot(variant: Literal["", "First", "Even"]) -> str:
        # `${kind}${variant}` (headerFirst) -> the model's snake_case field.
        return kind if variant == "" else f"{kind}_{variant.lower()}"

    all_resolved = True

    def set_band(container: str, rel_id: str | None) -> None:
        nonlocal all_resolved
        if rel_id is None:
            return
        story = map_story(
            archive, rels, rel_id, mapper, media_for, warnings, sdts, watermark_out, theme=theme,
        )
        if story is not None:
            object.__setattr__(section, container, tuple(story))
        else:
            all_resolved = False

    set_band(slot(""), refs.default)
    if title_pg:
        set_band(slot("First"), refs.first)
    if even_and_odd:
        set_band(slot("Even"), refs.even)
    return all_resolved


@dataclass(frozen=True, slots=True)
class ParsedSettings:

    # w:evenAndOddHeaders -- even-page bands only apply when on.
    even_and_odd: bool
    # w:mirrorMargins -- inside/outside margins swap on even pages.
    mirror_margins: bool = False
    # w:defaultTabStop (twips) -> px -- the layout's tab interval past the last stop.
    default_tab_stop_px: float | None = None
    # w:compat/w:compatSetting triples, round-tripped verbatim.
    compat_settings: tuple[CompatSetting, ...] | None = None
    compat_do_not_use_html_paragraph_auto_spacing: bool | None = None
    compat_legacy_flags: tuple[tuple[str, str | None], ...] = ()
    update_fields_on_open: bool | None = None
    display_background_shape: bool | None = None
    # w15:docId -- the document's persistent identity GUID, preserved verbatim.
    doc_id: str | None = None
    # w:documentProtection -- Restrict Editing's lock (w:edit, w:enforcement, the
    # password hash). Kept as a VERBATIM subtree (the same rule as pPrChange):
    # there is no protection subsystem to decode it into, and regenerating the
    # part without it would silently unlock a protected file on save.
    document_protection_xml: str | None = None
    # Unmodeled catalog children of settings.xml, verbatim. Absent = none were
    # kept (or capture dropped them; a warning says why).
    settings_extra_xml: tuple[str, ...] = ()
    # w:autoHyphenation -- OOXML breaks words at syllable boundaries.
    auto_hyphenation: bool = False
    # w:hyphenationZone (twips -> px) -- how far a word may reach past the margin
    # before OOXML hyphenates it instead of wrapping.
    hyphenation_zone_px: float | None = None
    # w:consecutiveHyphenLimit -- hyphen-ended lines allowed in a row.
    consecutive_hyphen_limit: int | None = None
    # w:doNotHyphenateCaps -- leave all-capitalised words whole.
    do_not_hyphenate_caps: bool = False


def parse_settings(
    settings_xml: str, warnings: WarningSink | None = None
) -> ParsedSettings:
    root = root_el(parse_xml(settings_xml, "settings.xml"), "w:settings")
    if root is None:
        return ParsedSettings(False)
    even_headers = el(root, "w:evenAndOddHeaders")
    if even_headers is None:
        # Accept documents written with the former nonstandard element name.
        even_headers = el(root, "w:evenAndOddHeadersAndFooters")
    kw: dict[str, Any] = {"even_and_odd": on_off(even_headers) is True}
    kw["settings_extra_xml"] = capture_settings_children(root, warnings)
    kw["mirror_margins"] = on_off(el(root, "w:mirrorMargins")) is True
    kw["update_fields_on_open"] = on_off(el(root, "w:updateFields"))
    kw["display_background_shape"] = on_off(el(root, "w:displayBackgroundShape"))
    # w:documentProtection, verbatim: OOXML's password attributes are a hash
    # drops the lock. An absent element stays absent (nothing is invented).
    protection = el(root, "w:documentProtection")
    if protection is not None:
        kw["document_protection_xml"] = stringify_verbatim(protection)
    twips = num_attr(el(root, "w:defaultTabStop"), "w:val")
    # OOXML's own default is 720 twips; only carry an explicit, non-default value so a
    # plain document keeps the engine's fallback constant (no needless model field).
    if twips is not None and twips > 0 and twips != _DEFAULT_TAB_STOP_TWIPS:
        kw["default_tab_stop_px"] = round2(twips_to_px(twips))
    # Automatic hyphenation. OOXML's zone is in twips and describes how far the
    # word may reach past the right margin; absent keeps the engine's default.
    kw["auto_hyphenation"] = on_off(el(root, "w:autoHyphenation")) is True
    zone = num_attr(el(root, "w:hyphenationZone"), "w:val")
    if zone is not None and zone > 0:
        kw["hyphenation_zone_px"] = round2(twips_to_px(zone))
    limit = num_attr(el(root, "w:consecutiveHyphenLimit"), "w:val")
    if limit is not None and limit > 0:
        kw["consecutive_hyphen_limit"] = int(limit)
    kw["do_not_hyphenate_caps"] = on_off(el(root, "w:doNotHyphenateCaps")) is True
    compat = el(root, "w:compat")
    if compat is not None:
        legacy: list[tuple[str, str | None]] = []
        seen: set[str] = set()
        for child in compat.children:
            if not isinstance(child, XmlNode):
                continue
            if child.tagName == "w:doNotUseHTMLParagraphAutoSpacing":
                continue
            if child.tagName == "w:compatSetting" and _attr_or(child, "w:name", ""):
                continue
            name = child.tagName.removeprefix("w:")
            value = child.attributes.get("w:val")
            valid = (
                child.tagName == "w:" + name
                and name in COMPAT_LEGACY_FLAGS
                and name not in seen
                and value in (None, "0", "1", "true", "false", "on", "off")
                and all(k == "w:val" or k == "xmlns" or k.startswith("xmlns:")
                        for k in child.attributes)
                and all(isinstance(c, str) and not c.strip() for c in child.children)
            )
            if valid:
                legacy.append((name, value))
                seen.add(name)
            elif warnings is not None:
                warnings.add(
                    f"compat-setting-dropped: {child.tagName}",
                    f"An unsupported or incomplete <{child.tagName}> in w:compat was dropped.",
                )
        kw["compat_legacy_flags"] = tuple(legacy)
        kw["compat_do_not_use_html_paragraph_auto_spacing"] = on_off(
            el(compat, "w:doNotUseHTMLParagraphAutoSpacing")
        )
        settings = tuple(
            CompatSetting(
                name=_attr_or(c, "w:name", ""),
                uri=_attr_or(c, "w:uri", ""),
                val=_attr_or(c, "w:val", ""),
            )
            for c in els(compat, "w:compatSetting")
        )
        kept = tuple(s for s in settings if s.name != "")
        if kept:
            kw["compat_settings"] = kept
    # w15:docId (Office 2013+) -- a GUID OOXML keeps stable across edits. Parsers see it
    # under either the w15 or (older) w14 namespace; accept both, prefer w15.
    doc_id_15 = el(root, "w15:docId")
    doc_id_14 = el(root, "w14:docId")
    doc_id = attr(doc_id_15, "w15:val") if doc_id_15 is not None else None
    if doc_id is None and doc_id_14 is not None:
        # Only an absent w15 falls through to the w14 value.
        doc_id = attr(doc_id_14, "w14:val")
    if doc_id:
        kw["doc_id"] = doc_id
    return ParsedSettings(**kw)


def _attr_or(node: Any, name: str, fallback: str) -> str:
    value = attr(node, name)
    return fallback if value is None else value


def rels_of(archive: Archive, part_name: str) -> Relationships:
    rels_xml = archive.text(rels_part_for(part_name))
    return parse_relationships(rels_xml, part_name) if rels_xml is not None else {}


def link_resolver_for(rels: Relationships) -> LinkResolver:
    """
    External rels carry the raw URL as target.
    """

    def resolve(rel_id: str) -> str | None:
        rel = rels.get(rel_id)
        return rel.target if rel is not None and rel.external else None

    return resolve


def part_by_rel_type(archive: Archive, rels: Relationships, kind: str) -> str | None:
    rel = find_by_type(rels, kind)
    if rel is None or rel.external:
        return None
    return archive.text(rel.target)


def part_name_by_rel_type(rels: Relationships, kind: str) -> str | None:
    """
    Part NAME for a relationship type (footnotes need their rels resolved separately).
    """
    rel = find_by_type(rels, kind)
    if rel is None or rel.external:
        return None
    return rel.target
