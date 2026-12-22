# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Imported note images remain exportable when preview fidelity is limited."""

import io
import zipfile
from dataclasses import replace

import pytest
from docx_fixture import PNG_1PX, make_docx
from test_docx_note_relationship_roundtrip import _source

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import ColumnsSpec, ImageAnchor, ImageBlock


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_import_retains_media_with_fallback_warning(kind: str) -> None:
    opts = RunImportOpts(collect_media_bytes=True)
    result = run_import(_source(kind, image=True), opts=opts)
    notes = getattr(result.doc, f"{kind}s")
    assert notes is not None
    story = next(iter(notes.values()))
    image = next(b for b in story if isinstance(b, ImageBlock))
    assert result.media and result.media[0].bytes == PNG_1PX
    assert image.src == result.media[0].src
    warning = next(w for w in result.warnings if w.code == f"{kind}-images")
    assert "preserved" in warning.message and "preview" in warning.message
    tree = create_layout_engine().layout(result.doc)
    assert any(b.block_id == image.id for p in tree.pages for b in p.blocks)
    saved = write_docx(result.doc, {m.src: m.bytes for m in result.media if m.bytes}).bytes
    again = run_import(saved, opts=opts)
    assert any(m.bytes == PNG_1PX for m in again.media)
    assert any(
        isinstance(b, ImageBlock)
        for blocks in (getattr(again.doc, f"{kind}s") or {}).values()
        for b in blocks
    )


def test_note_image_columns_preview_preserves_media() -> None:
    opts = RunImportOpts(collect_media_bytes=True)
    imported = run_import(_source("footnote", image=True), opts=opts)
    registry = imported.doc.footnotes
    assert registry is not None
    note_id, story = next(iter(registry.items()))
    image = next(b for b in story if isinstance(b, ImageBlock))
    anchor = ImageAnchor(
        behind=False, offset_x_px=2, offset_y_px=3,
        rel_from_h="page", rel_from_v="page",
    )
    altered = replace(image, anchor=anchor, wrap="square", height_px=2000)
    blocks = tuple(altered if b is image else b for b in story)
    doc = replace(
        imported.doc,
        section=replace(imported.doc.section, columns=ColumnsSpec(count=2, gap_px=24)),
        footnotes={note_id: blocks},
    )
    tree = create_layout_engine().layout(doc)
    placed = next(b for p in tree.pages for b in p.blocks if b.block_id == image.id)
    assert placed.image is not None and placed.image.height < altered.height_px
    assert any(b is altered for b in doc.footnotes[note_id])
    assert altered.anchor == anchor and altered.wrap == "square"
    archive = write_docx(doc, {m.src: m.bytes for m in imported.media if m.bytes}).bytes
    again = run_import(archive, opts=opts)
    assert any(m.bytes == PNG_1PX for m in again.media)


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_anchored_docx_preserved_with_inline_preview(kind: str) -> None:
    with zipfile.ZipFile(io.BytesIO(_source(kind, image=True))) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    part_name = f"word/{kind}s.xml"
    parts[part_name] = parts[part_name].replace(b"<wp:inline>", b"<wp:anchor>").replace(
        b"</wp:inline>", b"</wp:anchor>"
    ).replace(b"<wp:anchor>", b"<wp:anchor><wp:wrapNone/>")
    opts = RunImportOpts(collect_media_bytes=True)
    result = run_import(make_docx(parts), opts=opts)
    story = next(iter((getattr(result.doc, f"{kind}s") or {}).values()))
    image = next(b for b in story if isinstance(b, ImageBlock))
    assert image.anchor is not None
    assert any(w.code == f"{kind}-images" and "approximated" in w.message for w in result.warnings)
    tree = create_layout_engine().layout(result.doc)
    placed = next(b for p in tree.pages for b in p.blocks if b.block_id == image.id)
    assert placed.image is not None and placed.image.src == image.src
    saved = write_docx(result.doc, {m.src: m.bytes for m in result.media if m.bytes}).bytes
    again = run_import(saved, opts=opts)
    roundtrip = next(
        b for blocks in (getattr(again.doc, f"{kind}s") or {}).values()
        for b in blocks if isinstance(b, ImageBlock)
    )
    assert roundtrip.anchor is not None
    assert any(m.bytes == PNG_1PX for m in again.media)
