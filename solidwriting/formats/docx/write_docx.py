# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""No Qt, no filesystem I/O."""

from __future__ import annotations

import io
import os
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import replace
from tempfile import mkstemp
from typing import Literal

from unified_libs.opc.zip_sync import _ZIP_EPOCH

from solidwriting.formats.docx.comments_xml import comments_xml
from solidwriting.formats.docx.content_types_writer import CT, content_types_xml
from solidwriting.formats.docx.docprops import core_properties_xml, valid_custom_properties
from solidwriting.formats.docx.document_xml import (
    ExportBookmarkMark,
    PartCtx,
    build_document_xml,
    iter_document_xml,
)
from solidwriting.formats.docx.endnotes_xml import endnotes_xml
from solidwriting.formats.docx.footnotes_xml import footnotes_xml
from solidwriting.formats.docx.header_footer_xml import header_footer_xml
from solidwriting.formats.docx.media_pack import MediaManager
from solidwriting.formats.docx.numbering_xml import numbering_xml
from solidwriting.formats.docx.people_xml import people_xml
from solidwriting.formats.docx.rel_writer import REL, RelManager, rels_xml
from solidwriting.formats.docx.settings_xml import (
    CompatSetting as SettingsCompatSetting,
)
from solidwriting.formats.docx.settings_xml import (
    SettingsXmlOptions,
    settings_xml,
)
from solidwriting.formats.docx.styles_xml import styles_xml
from solidwriting.formats.export_types import ExportPathResult, ExportResult, ImageBytes
from solidwriting.formats.export_warnings import WarningSink
from solidwriting.model.document import Block, CommentDef, Document, RevisionDef, TableBlock
from solidwriting.model.ordered_mapping import ordered_keys
from solidwriting.model.sdt import SdtProps
from solidwriting.model.toc import refresh_toc_entries

__all__ = [
    "sections_have_even_bands",
    "write_docm",
    "write_docm_to_path",
    "write_docx",
    "write_docx_to_path",
]

_MEDIA_PREFIX = "word/media/"
_DOCM_MACRO_WARNING = (
    "VBA macros are not supported and were stripped; "
    "macros are not preserved in this .docm file."
)


def _write_docx(
    doc: Document,
    images: ImageBytes | None = None,
    toc_pages: Mapping[str, int] | None = None,
    path: str | os.PathLike[str] | None = None,
    update_fields: bool = False,
    macro_enabled: bool = False,
) -> ExportResult | ExportPathResult:
    if images is None:
        images = {}
    refreshed = refresh_toc_entries(doc, pages=toc_pages)
    if refreshed.changed:
        doc = refreshed.doc
    warnings = WarningSink()
    if macro_enabled:
        warnings.warn("docm-macros-stripped", _DOCM_MACRO_WARNING)
    parts: dict[str, str | bytes] = {}
    document_content_type = CT["documentMacroEnabled"] if macro_enabled else CT["document"]
    overrides: list[tuple[str, str]] = [("/word/document.xml", document_content_type)]

    id_counter = [1]

    def next_id() -> int:
        n = id_counter[0]
        id_counter[0] = n + 1
        return n

    # OOXML-valid integer numIds for every list, shared between document & numbering.
    list_id_map: dict[str, int] = {}
    next_num_id = 1
    for list_id in ordered_keys(doc.lists or {}):
        list_id_map[list_id] = next_num_id
        next_num_id += 1

    # blockId -> bookmark start/end markers. Keyed by block id, so band (header/
    # footer) blocks resolve when the same map is handed to the band parts. A
    # shared integer id pairs each start with its end.
    bookmarks_by_block: dict[str, list[ExportBookmarkMark]] = {}
    bm_id = [0]

    def push_mark(block_id: str, mark: ExportBookmarkMark) -> None:
        bookmarks_by_block.setdefault(block_id, []).append(mark)

    for name, rng in (doc.bookmarks or {}).items():
        i = bm_id[0]
        bm_id[0] = i + 1
        push_mark(
            rng.start.block_id,
            ExportBookmarkMark(id=i, name=name, kind="start", offset=rng.start.offset),
        )
        push_mark(rng.end.block_id, ExportBookmarkMark(id=i, kind="end", offset=rng.end.offset))

    # blockId -> comment range markers, plus the re-numbered comment bodies.
    # OOXML pairs commentRangeStart/End on the SAME integer id and looks that id
    # up in word/comments.xml, so every comment gets a fresh sequential id here
    # (bookmark ids live in their own namespace and are left untouched).
    comment_marks_by_block: dict[str, list[ExportBookmarkMark]] = {}
    doc_comments: dict[int, CommentDef] = {}
    cm_id = [0]
    for comment in (doc.comments or {}).values():
        i = cm_id[0]
        cm_id[0] = i + 1
        doc_comments[i] = comment
        if comment.start is not None:
            comment_marks_by_block.setdefault(comment.start.block_id, []).append(
                ExportBookmarkMark(
                    id=i, kind="start", offset=comment.start.offset, tag="comment"
                )
            )
        if comment.end is not None:
            comment_marks_by_block.setdefault(comment.end.block_id, []).append(
                ExportBookmarkMark(id=i, kind="end", offset=comment.end.offset, tag="comment")
            )

    # blockId -> tracked-change markers. OOXML pairs w:ins/w:del on their own
    # w:id, so every record gets a fresh sequential id here (bookmark and
    # comment ids live in their own namespaces).
    revision_marks_by_block: dict[str, list[ExportBookmarkMark]] = {}
    rv_id = [0]
    doc_revisions: dict[str, RevisionDef] = doc.revisions or {}
    for revision in doc_revisions.values():
        i = rv_id[0]
        rv_id[0] = i + 1
        # The range pair that brackets a move: OOXML writes it as siblings of
        # the move element, sharing its own id. It is re-emitted only when the
        # record carries one, so a move without a range keeps its shape.
        if revision.range_id is not None and revision.kind in ("moveTo", "moveFrom"):
            range_tag: Literal["moveToRange", "moveFromRange"] = (
                "moveToRange" if revision.kind == "moveTo" else "moveFromRange"
            )
            # A moved-out span collapses start/end to ONE removal point, so both
            # range markers land there; a moved-in span brackets its range.
            if revision.start is not None:
                revision_marks_by_block.setdefault(revision.start.block_id, []).append(
                    ExportBookmarkMark(
                        id=i, kind="start", offset=revision.start.offset, tag=range_tag
                    )
                )
            end_pos = revision.end if revision.end is not None else revision.start
            if end_pos is not None:
                revision_marks_by_block.setdefault(end_pos.block_id, []).append(
                    ExportBookmarkMark(
                        id=i, kind="end", offset=end_pos.offset, tag=range_tag
                    )
                )
        if revision.kind in ("del", "moveFrom"):
            # The text is not part of the document - it rides on the record and
            # is restored verbatim at its removal point.
            if revision.start is not None:
                revision_marks_by_block.setdefault(revision.start.block_id, []).append(
                    ExportBookmarkMark(
                        id=i,
                        kind="point",
                        offset=revision.start.offset,
                        tag=revision.kind,
                        author=revision.author,
                        date=revision.date,
                        text=revision.text,
                    )
                )
            continue
        if revision.start is not None:
            revision_marks_by_block.setdefault(revision.start.block_id, []).append(
                ExportBookmarkMark(
                    id=i,
                    kind="start",
                    offset=revision.start.offset,
                    tag=revision.kind,
                    author=revision.author,
                    date=revision.date,
                )
            )
        if revision.end is not None:
            revision_marks_by_block.setdefault(revision.end.block_id, []).append(
                ExportBookmarkMark(
                    id=i,
                    kind="end",
                    offset=revision.end.offset,
                    tag=revision.kind,
                    author=revision.author,
                    date=revision.date,
                )
            )

    # TOC export: each entry's PAGEREF needs a bookmark on its target heading. Reuse
    # an existing one (imported docs have _Toc bookmarks) or synthesize a point
    # bookmark - but only for headings that actually exist (dangling entries skip).
    para_ids: set[str] = set()

    def collect_ids(blocks: Sequence[Block]) -> None:
        for b in blocks:
            if b.kind == "paragraph":
                para_ids.add(b.id)
            elif isinstance(b, TableBlock):
                for r in b.rows:
                    for c in r.cells:
                        collect_ids(c.blocks)

    collect_ids(doc.blocks)
    bm_name_by_block: dict[str, str] = {}
    for name, rng in (doc.bookmarks or {}).items():
        bm_name_by_block.setdefault(rng.start.block_id, name)
    synth_bm = [0]

    def ensure_toc_bookmark(block_id: str) -> str | None:
        if block_id not in para_ids:
            return None  # dangling target
        existing = bm_name_by_block.get(block_id)
        if existing:
            return existing
        name = f"_Toc9{synth_bm[0]:08d}"  # avoid clashing with real _TocNNN
        synth_bm[0] += 1
        bm_name_by_block[block_id] = name
        i = bm_id[0]
        bm_id[0] = i + 1
        push_mark(block_id, ExportBookmarkMark(id=i, name=name, kind="start", offset=0))
        push_mark(block_id, ExportBookmarkMark(id=i, kind="end", offset=0))
        return name

    sdts: Mapping[str, SdtProps] = doc.sdts or {}
    body_rels = RelManager()
    if doc.custom_xml_parts or doc.custom_xml_roots:
        from solidwriting.formats.docx.custom_xml_package import decode_parts

        custom_parts = decode_parts(doc.custom_xml_parts, doc.custom_xml_roots)
        if custom_parts is None:
            warnings.warn("custom-xml-part-dropped", "Custom XML package data is invalid.")
        else:
            parts.update(custom_parts)
            overrides.extend(("/" + name, ct) for name, ct, _ in doc.custom_xml_parts)
            for kind, target in doc.custom_xml_roots:
                body_rels.add(kind, "../" + target)
    body_media = MediaManager(images)
    # Shared across body + all header/footer parts - paraIds/drawing ids are unique
    # per document.
    seen_para_ids: set[str] = set()
    seen_drawing_ids: set[str] = set()
    inherited_para_by_style = _inherited_para_by_style(doc)
    extra_extensions: dict[str, str] = {}
    extra_part_counters: dict[str, int] = {}

    def add_opc_part(part_name: str, content: str | bytes, content_type: str | None) -> None:
        parts[part_name] = content
        if content_type:
            overrides.append((f"/{part_name}", content_type))

    def ensure_content_extension(ext: str, content_type: str) -> None:
        extra_extensions.setdefault(ext.lower(), content_type)

    def next_part_index(kind: str) -> int:
        nxt = extra_part_counters.get(kind, 0) + 1
        extra_part_counters[kind] = nxt
        return nxt

    body_ctx = PartCtx(
        rels=body_rels,
        media=body_media,
        warn=warnings.warn,
        sdts=sdts,
        nextId=next_id,
        bookmarks_by_block=bookmarks_by_block,
        list_id_map=list_id_map,
        seen_para_ids=seen_para_ids,
        seen_drawing_ids=seen_drawing_ids,
        toc_pages=toc_pages,
        toc_instruction=doc.toc_instruction,
        ensure_toc_bookmark=ensure_toc_bookmark,
        fields=doc.fields,
        comment_marks_by_block=comment_marks_by_block,
        revision_marks_by_block=revision_marks_by_block,
        inherited_para_by_style=inherited_para_by_style,
        add_opc_part=add_opc_part,
        ensure_content_extension=ensure_content_extension,
        next_part_index=next_part_index,
    )

    # Header/footer part factory - each band part gets its own rels + media.
    band_counter = [0]

    def add_band(blocks: Sequence[Block], kind: Literal["header", "footer"]) -> str:
        band_counter[0] += 1
        file_name = f"{kind}{band_counter[0]}.xml"
        band_rels = RelManager()
        band_media = body_media
        band_ctx = PartCtx(
            rels=band_rels,
            media=band_media,
            warn=warnings.warn,
            sdts=sdts,
            nextId=next_id,
            # same map - band block ids resolve here, so band bookmarks export
            bookmarks_by_block=bookmarks_by_block,
            list_id_map=list_id_map,
            # same set - paraIds are unique across body + bands
            seen_para_ids=seen_para_ids,
            seen_drawing_ids=seen_drawing_ids,
            # {page}/{pages} -> live PAGE/NUMPAGES fields in bands
            field_tokens=True,
            # same map - a comment anchored in a band resolves here too
            comment_marks_by_block=comment_marks_by_block,
            revision_marks_by_block=revision_marks_by_block,
            inherited_para_by_style=inherited_para_by_style,
        )
        parts[f"word/{file_name}"] = header_footer_xml(
            blocks,
            kind,
            band_ctx,
            watermark=doc.watermark,
            page_px=(doc.section.page_width_px, doc.section.page_height_px),
            part_index=band_counter[0],
        )
        overrides.append((f"/word/{file_name}", CT["header"] if kind == "header" else CT["footer"]))
        if not band_rels.is_empty():
            parts[f"word/_rels/{file_name}.rels"] = rels_xml(band_rels.list_rels())
        for path, data in band_media.parts():
            parts[f"word/{path}"] = data
        return body_rels.add(REL["header"] if kind == "header" else REL["footer"], file_name)

    # Body - also resolves mid-document section bands (writes their parts too).
    # the path branch streams the body straight into its zip entry.
    # ``add_band`` runs during that iteration, so the finish block below still
    # sees every band override/rel before it builds [Content_Types].xml.
    export_section = (
        replace(doc.section, header=())
        if doc.watermark is not None and doc.section.header is None
        else doc.section
    )
    zf: zipfile.ZipFile | None = None
    temp_path: str | None = None
    path_str = os.fspath(path) if path is not None else None
    if path_str is None:
        parts["word/document.xml"] = build_document_xml(
            doc.blocks, export_section, body_ctx, add_band
        )
    else:
        assert path_str is not None
        target_dir = os.path.dirname(os.path.abspath(path_str))
        fd, temp_path = mkstemp(
            prefix=f".{os.path.basename(path_str)}.", suffix=".part", dir=target_dir
        )
        os.close(fd)
        zf = zipfile.ZipFile(temp_path, "w")
        try:
            info = _zip_info("word/document.xml")
            with zf.open(info, "w") as out:
                for chunk in iter_document_xml(
                    doc.blocks, export_section, body_ctx, add_band
                ):
                    out.write(chunk.encode("utf-8"))
        except BaseException:
            zf.close()
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise

    # styles.xml - paragraph/character styles plus table styles. A captured
    # docDefaults or latentStyles subtree warrants the part on its own: they are
    # the lowest-priority layers every explicit style builds on, so dropping them
    # would change what OOXML renders for otherwise-empty styles.
    has_named = doc.stylesheet is not None and len(doc.stylesheet.styles) > 0
    has_table_styles = doc.table_styles is not None and len(doc.table_styles) > 0
    has_defaults = doc.stylesheet is not None and bool(doc.stylesheet.doc_defaults_xml)
    has_latent = doc.stylesheet is not None and bool(doc.stylesheet.latent_styles_xml)
    if has_named or has_table_styles or has_defaults or has_latent:
        parts["word/styles.xml"] = styles_xml(doc.stylesheet, doc.table_styles)
        overrides.append(("/word/styles.xml", CT["styles"]))
        body_rels.add(REL["styles"], "styles.xml")

    # numbering.xml
    if doc.lists and len(doc.lists) > 0:
        parts["word/numbering.xml"] = numbering_xml(doc.lists, list_id_map)
        overrides.append(("/word/numbering.xml", CT["numbering"]))
        body_rels.add(REL["numbering"], "numbering.xml")

    # footnotes.xml - its part may carry drawings, so it needs its own
    # relationship manager and rels part (ECMA-376: relationships are part-
    # scoped), but SHARES the body's MediaManager: both mint media/imageN
    # from an independent counter, so a private manager would collide with the
    # body's paths and overwrite different bytes under the same zip name.
    # Captured custom separators alone also warrant the part.
    if (doc.footnotes and len(doc.footnotes) > 0) or doc.footnote_pseudo_notes_xml:
        note_rels = RelManager()
        note_ctx = replace(body_ctx, rels=note_rels)
        parts["word/footnotes.xml"] = footnotes_xml(
            doc.footnotes or {}, note_ctx, doc.footnote_pseudo_notes_xml
        )
        overrides.append(("/word/footnotes.xml", CT["footnotes"]))
        body_rels.add(REL["footnotes"], "footnotes.xml")
        if not note_rels.is_empty():
            parts["word/_rels/footnotes.xml.rels"] = rels_xml(note_rels.list_rels())

    # endnotes.xml - same part-scoped treatment as footnotes.
    if (doc.endnotes and len(doc.endnotes) > 0) or doc.endnote_pseudo_notes_xml:
        note_rels = RelManager()
        note_ctx = replace(body_ctx, rels=note_rels)
        parts["word/endnotes.xml"] = endnotes_xml(
            doc.endnotes or {}, note_ctx, doc.endnote_pseudo_notes_xml
        )
        overrides.append(("/word/endnotes.xml", CT["endnotes"]))
        body_rels.add(REL["endnotes"], "endnotes.xml")
        if not note_rels.is_empty():
            parts["word/_rels/endnotes.xml.rels"] = rels_xml(note_rels.list_rels())

    # word/comments.xml - only when the model actually carries comments, so an
    # export of a comment-less document keeps the exact part list it had before
    # this feature existed.
    if doc_comments:
        comments_part = comments_xml(doc_comments)
        if comments_part is not None:
            parts["word/comments.xml"] = comments_part
            overrides.append(("/word/comments.xml", CT["comments"]))
            body_rels.add(REL["comments"], "comments.xml")
            # The comments part's own relationships (drawings/hyperlinks the
            # bodies reference) are re-emitted verbatim. Never declared in
            # [Content_Types].xml - .rels parts have no content-type entry.
            if doc.comments_rels_xml:
                parts["word/_rels/comments.xml.rels"] = doc.comments_rels_xml
            # Comment companion parts (author ids, resolved state), verbatim.
            for key_name, override_key, target in (
                ("comments_extended_xml", "commentsExtended", "word/commentsExtended.xml"),
                ("comments_ids_xml", "commentsIds", "word/commentsIds.xml"),
                ("comments_extensible_xml", "commentsExtensible", "word/commentsExtensible.xml"),
            ):
                raw = getattr(doc, key_name)
                if raw:
                    parts[target] = raw
                    overrides.append((f"/{target}", CT[override_key]))
                    body_rels.add(REL[override_key], target.split("/", 1)[1])

    # word/people.xml - comment-author presence metadata, captured verbatim from
    # the source package. Absent in the model means the source had none: the part
    # list stays exactly what it was.
    if doc.people_xml:
        people_part = people_xml(doc.people_xml)
        if people_part is not None:
            parts["word/people.xml"] = people_part
            overrides.append(("/word/people.xml", CT["people"]))
            body_rels.add(REL["people"], "people.xml")

    # word/theme/theme1.xml - the source's colour/font theme, captured verbatim.
    # The reader uses it only to resolve style references at import time; the
    # writer re-emits it so the saved file keeps the author's theme.
    if doc.theme_xml is not None:
        parts["word/theme/theme1.xml"] = doc.theme_xml
        overrides.append(("/word/theme/theme1.xml", CT["theme"]))
        body_rels.add(REL["theme"], "theme/theme1.xml")

    # Axis B - embed the bundled script fallback faces (Arabic/Hebrew/Hangul/
    # CJK) the document actually needs. A Latin-only document embeds nothing,
    # so the emitted part list matches the pre-embedding writer exactly.
    embed_parts = None
    try:
        from solidwriting.formats.docx import fallback_fonts

        embed_parts = fallback_fonts.collect_embedding(doc)
    except Exception as exc:
        # A packaging/face-read failure must not break the export; OOXML will
        # fall back to system faces for the missing scripts.
        warnings.warn("font-embedding-failed", str(exc))

    # settings.xml (always - carries the even/odd flag, background-display flag, a
    # non-default tab interval, any round-tripped compat settings, and the verbatim
    # Restrict Editing lock).
    even_and_odd = doc.even_and_odd_headers or sections_have_even_bands(doc)
    parts["word/settings.xml"] = settings_xml(
        SettingsXmlOptions(
            even_and_odd=even_and_odd,
            mirror_margins=doc.mirror_margins,
            display_background_shape=(
                doc.display_background_shape
                if doc.display_background_shape is not None
                else (True if doc.section.page_color_hex is not None else None)
            ),
            default_tab_stop_px=doc.default_tab_stop_px,
            compat_settings=tuple(
                SettingsCompatSetting(name=c.name, uri=c.uri, val=c.val)
                for c in (doc.compat_settings or ())
            ),
            compat_do_not_use_html_paragraph_auto_spacing=(
                doc.compat_do_not_use_html_paragraph_auto_spacing
            ),
            compat_legacy_flags=doc.compat_legacy_flags,
            auto_hyphenation=doc.auto_hyphenation,
            hyphenation_zone_px=doc.hyphenation_zone_px,
            consecutive_hyphen_limit=doc.consecutive_hyphen_limit,
            do_not_hyphenate_caps=doc.do_not_hyphenate_caps,
            doc_id=doc.doc_id,
            document_protection_xml=doc.document_protection_xml,
            update_fields=True if update_fields else doc.update_fields_on_open,
            embed_fonts=embed_parts is not None,
            settings_extra_xml=doc.settings_extra_xml,
        )
    )
    overrides.append(("/word/settings.xml", CT["settings"]))
    body_rels.add(REL["settings"], "settings.xml")

    if embed_parts is not None:
        parts["word/fontTable.xml"] = embed_parts.font_table_xml
        parts["word/_rels/fontTable.xml.rels"] = embed_parts.font_table_rels_xml
        for part_name, data in embed_parts.odttf_parts:
            parts[part_name] = data
        overrides.append(("/word/fontTable.xml", CT["fontTable"]))
        body_rels.add(REL["fontTable"], embed_parts.document_relationship_target)

    # Body media + rels (after all rels are registered).
    for path, data in body_media.parts():
        parts[f"word/{path}"] = data
    parts["word/_rels/document.xml.rels"] = rels_xml(body_rels.list_rels())

    # Package-level parts: docProps carry the document's own properties (Title/
    # Author/... typed, app.xml echoed verbatim). Both parts are written ONLY
    # when the model has them, so an export of a property-less document keeps
    # the exact part list it had before this feature existed.
    props = doc.properties
    core_xml = core_properties_xml(props) if props is not None else None
    if core_xml is not None:
        parts["docProps/core.xml"] = core_xml
        overrides.append(("/docProps/core.xml", CT["coreProperties"]))
    if props is not None and props.app_xml:
        parts["docProps/app.xml"] = props.app_xml
        overrides.append(("/docProps/app.xml", CT["appProperties"]))
    custom_xml = props.custom_xml if props is not None else None
    if custom_xml and not valid_custom_properties(custom_xml):
        warnings.warn(
            "custom-properties-dropped", "Custom properties are invalid or use relationships."
        )
        custom_xml = None
    if custom_xml:
        parts["docProps/custom.xml"] = custom_xml
        overrides.append(("/docProps/custom.xml", CT["customProperties"]))

    # Package-level parts.
    content_extensions = list(body_media.extensions())
    if embed_parts is not None:
        content_extensions.append(embed_parts.odttf_extension)
    existing_exts = {ext.lower() for ext, _ in content_extensions}
    for ext, ct in extra_extensions.items():
        if ext not in existing_exts:
            content_extensions.append((ext, ct))
            existing_exts.add(ext)
    parts["[Content_Types].xml"] = content_types_xml(overrides, content_extensions)
    root_rels = RelManager()
    root_rels.add(REL["officeDocument"], "word/document.xml")
    if core_xml is not None:
        root_rels.add(REL["coreProperties"], "docProps/core.xml")
    if props is not None and props.app_xml:
        root_rels.add(REL["appProperties"], "docProps/app.xml")
    if custom_xml:
        root_rels.add(REL["customProperties"], "docProps/custom.xml")
    parts["_rels/.rels"] = rels_xml(root_rels.list_rels())

    if zf is not None:
        assert path_str is not None
        assert temp_path is not None
        try:
            for name, content in parts.items():
                _zip_write(zf, name, content)
            zf.close()
            with open(temp_path, "rb+") as handle:
                os.fsync(handle.fileno())
            temp_size = os.path.getsize(temp_path)
            if temp_size <= 0:
                format_label = "DOCM" if macro_enabled else "DOCX"
                raise OSError(f"{format_label} export wrote 0 bytes to {path_str}")
            os.replace(temp_path, path_str)
            written_size = os.path.getsize(path_str)
            if written_size <= 0 or written_size != temp_size:
                raise OSError(
                    f"Write verification failed for {path_str}: "
                    f"expected {temp_size} bytes, found {written_size}"
                )
        except BaseException:
            try:
                zf.close()
            except Exception:  # noqa: BLE001 - cleanup must not mask the real failure
                pass
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise
        return ExportPathResult(
            path=path_str,
            bytes_written=written_size,
            warnings=warnings.list(),
        )
    return ExportResult(bytes=_zip_parts(parts), warnings=warnings.list())


def write_docx(
    doc: Document,
    images: ImageBytes | None = None,
    toc_pages: Mapping[str, int] | None = None,
    update_fields: bool = False,
) -> ExportResult:
    result = _write_docx(doc, images, toc_pages, None, update_fields)
    assert isinstance(result, ExportResult)
    return result


def write_docx_to_path(
    doc: Document,
    path: str | os.PathLike[str],
    images: ImageBytes | None = None,
    toc_pages: Mapping[str, int] | None = None,
    update_fields: bool = False,
) -> ExportPathResult:
    """Write a docx straight to ``path`` without a full XML string or zip blob."""
    result = _write_docx(doc, images, toc_pages, path, update_fields)
    assert isinstance(result, ExportPathResult)
    return result


def write_docm(
    doc: Document,
    images: ImageBytes | None = None,
    toc_pages: Mapping[str, int] | None = None,
    update_fields: bool = False,
) -> ExportResult:
    """Write a macro-enabled docm package with no VBA parts."""
    result = _write_docx(
        doc, images, toc_pages, None, update_fields, macro_enabled=True
    )
    assert isinstance(result, ExportResult)
    return result


def write_docm_to_path(
    doc: Document,
    path: str | os.PathLike[str],
    images: ImageBytes | None = None,
    toc_pages: Mapping[str, int] | None = None,
    update_fields: bool = False,
) -> ExportPathResult:
    """Write a macro-enabled docm straight to ``path`` with no VBA parts."""
    result = _write_docx(
        doc, images, toc_pages, path, update_fields, macro_enabled=True
    )
    assert isinstance(result, ExportPathResult)
    return result


def _doc_default_para_props(doc_defaults_xml: str | None) -> dict[str, object]:
    """Extract inherited paragraph defaults from raw ``w:docDefaults`` XML."""
    if not doc_defaults_xml:
        return {}
    try:
        from solidwriting.formats.docx.xml import el as xml_el
        from solidwriting.formats.docx.xml import parse_xml, root_el

        wrapped = (
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"{doc_defaults_xml}</w:styles>"
        )
        root = root_el(parse_xml(wrapped, "styles.xml"), "w:styles")
        if root is None:
            return {}
        dd = xml_el(root, "w:docDefaults")
        ppr_def = xml_el(dd, "w:pPrDefault") if dd is not None else None
        ppr = xml_el(ppr_def, "w:pPr") if ppr_def is not None else None
        if ppr is None:
            return {}
        out: dict[str, object] = {}
        ind = xml_el(ppr, "w:ind")
        if ind is not None:
            for attr_name, key in (
                ("w:left", "indent_left_px"),
                ("w:start", "indent_left_px"),
                ("w:right", "indent_right_px"),
                ("w:end", "indent_right_px"),
                ("w:firstLine", "indent_first_line_px"),
                ("w:hanging", "indent_first_line_px"),
            ):
                raw = ind.attributes.get(attr_name)
                if raw is not None:
                    try:
                        val = int(raw)
                    except ValueError:
                        continue
                    if val != 0:
                        out[key] = -val if attr_name == "w:hanging" else val
        for tag, key in (
            ("w:keepNext", "keep_with_next"),
            ("w:keepLines", "keep_lines_together"),
            ("w:pageBreakBefore", "page_break_before"),
        ):
            child = xml_el(ppr, tag)
            if child is not None:
                v = (child.attributes.get("w:val") or "1").lower()
                out[key] = v not in ("0", "false", "off")
        return out
    except Exception:
        return {}


def _inherited_para_by_style(doc: Document) -> dict[str, dict[str, object]]:
    """Resolve inherited paragraph defaults per style id (plus ``""`` for Normal)."""
    sheet = doc.stylesheet
    if sheet is None:
        return {}
    base_defaults = _doc_default_para_props(getattr(sheet, "doc_defaults_xml", None))
    by_id = {s.id: s for s in sheet.styles if s.type in (None, "paragraph")}
    resolved: dict[str, dict[str, object]] = {}

    def _resolve(style_id: str, seen: set[str]) -> dict[str, object]:
        hit = resolved.get(style_id)
        if hit is not None:
            return hit
        if style_id in seen:
            return dict(base_defaults)
        node = by_id.get(style_id)
        if node is None:
            return dict(base_defaults)
        seen.add(style_id)
        merged = dict(_resolve(node.based_on, seen)) if node.based_on else dict(base_defaults)
        if node.para:
            merged.update(node.para)
        resolved[style_id] = merged
        return merged

    for sid in by_id:
        _resolve(sid, set())
    normal = resolved.get("Normal") or next(
        (resolved[s.id] for s in sheet.styles if s.id in resolved and s.name == "Normal"),
        base_defaults,
    )
    resolved[""] = dict(normal)
    return resolved


def _zip_info(name: str) -> zipfile.ZipInfo:
    # Media bytes are already entropy-coded - deflating them burns CPU for
    # ~0% size gain (OOXML stores media essentially uncompressed too).
    method = zipfile.ZIP_STORED if name.startswith(_MEDIA_PREFIX) else zipfile.ZIP_DEFLATED
    info = zipfile.ZipInfo(filename=name, date_time=_ZIP_EPOCH)
    info.compress_type = method
    info.external_attr = 0o600 << 16
    return info


def _zip_write(zf: zipfile.ZipFile, name: str, content: str | bytes) -> None:
    data = content.encode("utf-8") if isinstance(content, str) else content
    zf.writestr(_zip_info(name), data)


def _zip_parts(parts: Mapping[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in parts.items():
            _zip_write(zf, name, content)
    return buf.getvalue()


def sections_have_even_bands(doc: Document) -> bool:
    s = doc.section
    if s.header_even or s.footer_even:
        return True
    for b in doc.blocks:
        if b.kind == "paragraph" and b.style.section_break:
            p = b.style.section_break.props
            if p.header_even or p.footer_even:
                return True
    return False
