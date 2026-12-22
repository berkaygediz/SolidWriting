# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Apply a template document's styles, lists and page setup to a new document."""

from __future__ import annotations

from solidwriting.formats.builder.media import bytes_to_data_url
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportWarning, RunImportOpts
from solidwriting.model.document import BAND_CONTAINERS, Block, Document, ImageBlock, TableBlock
from solidwriting.model.sections import band_attr

__all__ = ["prepare_template"]


def prepare_template(
    docx: bytes, keep_body: bool
) -> tuple[Document, tuple[ImportWarning, ...]]:
    result = run_import(docx, None, RunImportOpts(collect_media_bytes=True))
    doc = result.doc

    # sw-media:N → data: URL (collector mode never minted sw-image: URLs).
    remap = {m.src: bytes_to_data_url(m.bytes, m.mime) for m in result.media}
    if remap:
        def rewrite(blocks: tuple[Block, ...] | None) -> None:
            for b in blocks or ():
                if isinstance(b, ImageBlock):
                    url = remap.get(b.src)
                    if url:
                        object.__setattr__(b, "src", url)
                elif isinstance(b, TableBlock):
                    for row in b.rows:
                        for cell in row.cells:
                            rewrite(cell.blocks)

        rewrite(doc.blocks)
        for band in BAND_CONTAINERS:
            rewrite(getattr(doc.section, band_attr(band)))

    if not keep_body:
        object.__setattr__(doc, "blocks", ())
        # Footnotes are referenced from body runs - with the body gone they are
        # unreachable. Bookmarks and content controls may live in bands, so keep
        # only the ones whose anchors survived.
        object.__setattr__(doc, "footnotes", None)
        _prune_body_anchored(doc)

    return doc, result.warnings


def _prune_body_anchored(doc: Document) -> None:
    block_ids: set[str] = set()
    sdt_ids: set[str] = set()

    def visit(blocks: tuple[Block, ...] | None) -> None:
        for b in blocks or ():
            block_ids.add(b.id)
            for sid in b.sdt_path or ():
                sdt_ids.add(sid)
            if b.kind == "paragraph":
                for r in b.runs:
                    for sid in r.style.sdt_path or ():
                        sdt_ids.add(sid)
            elif b.kind == "table":
                for row in b.rows:
                    for cell in row.cells:
                        visit(cell.blocks)

    visit(doc.blocks)
    for band in BAND_CONTAINERS:
        visit(getattr(doc.section, band_attr(band)))

    if doc.bookmarks:
        for name in list(doc.bookmarks):
            rng = doc.bookmarks[name]
            if rng.start.block_id not in block_ids or rng.end.block_id not in block_ids:
                del doc.bookmarks[name]
        if not doc.bookmarks:
            object.__setattr__(doc, "bookmarks", None)
    if doc.sdts:
        for sid in list(doc.sdts):
            if sid not in sdt_ids:
                del doc.sdts[sid]
        if not doc.sdts:
            object.__setattr__(doc, "sdts", None)
