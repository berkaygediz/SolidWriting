# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Preparatory checks for paragraph editing in mixed note stories."""

import io
import json
import posixpath
import zipfile
from dataclasses import replace
from xml.etree import ElementTree

import pytest

from solidwriting.editor.commands import (
    delete_backward,
    delete_image,
    set_image_layer,
    set_image_props,
    wrap_image_in_content_control,
)
from solidwriting.editor.state import EditorState
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CharStyle,
    Document,
    ImageBlock,
    ImageCrop,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.merge import reconcile_source
from solidwriting.model.ops import (
    ImagePropsPatch,
    InsertTextOp,
    MergeParagraphsOp,
    NoteImageLocation,
    OpError,
    SetEndnoteOp,
    SetFootnoteOp,
    SplitParagraphOp,
    apply_op,
    locate_image,
)
from solidwriting.model.persist_serialize import (
    collect_media_ids,
    deserialize_document,
    from_json,
    serialize_document,
    to_json,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.query import get_endnotes, get_footnotes
from solidwriting.model.text import block_by_id, block_exists, locate_paragraph, paragraphs_of


def _mixed_note(kind: str) -> tuple[Document, ImageBlock]:
    char = CharStyle(
        font_family="Arial", font_size_px=12, bold=False, italic=False,
        underline=False, strikethrough=False, color="#000",
    )
    style = ParaStyle(
        align="left", line_height=1.0, space_before_px=0, space_after_px=0,
        indent_first_line_px=0, indent_left_px=0,
    )
    section = SectionProps(
        page_width_px=600, page_height_px=800,
        margin_px=PageMargins(top=40, right=40, bottom=40, left=40),
    )
    before = Paragraph(
        id="before", revision=0, runs=(Run(text="before", style=char),), style=style
    )
    after = Paragraph(id="after", revision=0, runs=(Run(text="after", style=char),), style=style)
    image = ImageBlock(
        id="image", revision=0, src="image", width_px=20, height_px=30, align="left"
    )
    # Import does not yet admit mixed stories; exercise the consumer in isolation.
    story = (before, image, after)
    return Document(section=section, blocks=(), **{f"{kind}s": {"n": story}}), image


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_blocks_index_and_edit(kind: str) -> None:
    doc, image = _mixed_note(kind)
    assert [p.id for p in paragraphs_of(doc)] == ["before", "after"]
    assert block_exists(doc, image.id)
    assert block_by_id(doc, image.id) is None
    assert locate_paragraph(doc, image.id) is None
    loc = locate_paragraph(doc, "after")
    assert loc is not None and loc.pi == 2
    edit = apply_op(doc, InsertTextOp(at=DocPosition(block_id="after", offset=0), text="X"))
    story = getattr(edit.doc, f"{kind}s")["n"]
    assert story[1] is image
    assert story[2].runs[0].text == "Xafter"
    restored = apply_op(edit.doc, edit.inverse).doc
    assert getattr(restored, f"{kind}s")["n"][1] is image
    split = apply_op(doc, SplitParagraphOp(
        at=DocPosition(block_id="after", offset=2), new_block_id="tail"
    ))
    assert getattr(split.doc, f"{kind}s")["n"][1] is image
    merged = apply_op(split.doc, split.inverse).doc
    assert getattr(merged, f"{kind}s")["n"][1] is image
    paragraph = block_by_id(merged, "after")
    assert paragraph is not None and paragraph.runs[0].text == "after"


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_blocks_merge_guard(kind: str) -> None:
    doc, image = _mixed_note(kind)
    with pytest.raises(OpError, match="no next paragraph"):
        apply_op(doc, MergeParagraphsOp(first_block_id="before"))
    story = getattr(doc, f"{kind}s")["n"]
    assert story[1] is image


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_blocks_location_cache_distinguishes_block_kind(kind: str) -> None:
    doc, image = _mixed_note(kind)
    assert locate_paragraph(doc, image.id) is None
    story = getattr(doc, f"{kind}s")["n"]
    same_id_paragraph = replace(story[0], id=image.id)
    other = replace(doc, **{f"{kind}s": {"n": (story[0], same_id_paragraph, story[2])}})
    loc = locate_paragraph(other, image.id)
    assert loc is not None and loc.pi == 1


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_blocks_snapshot_media_staging(kind: str) -> None:
    doc, image = _mixed_note(kind)
    story = getattr(doc, f"{kind}s")["n"]
    image = replace(image, src="sw-image:session", media_id="content-address")
    doc = replace(doc, **{f"{kind}s": {"n": (story[0], image, story[2])}})
    assert collect_media_ids(doc) == frozenset({"content-address"})
    restored = deserialize_document(serialize_document(doc))
    result = getattr(restored, f"{kind}s")["n"]
    assert [block.id for block in result] == ["before", "image", "after"]
    assert result[1].src == ""
    assert result[1].media_id == "content-address"
    assert image.src == "sw-image:session"


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_json_roundtrip(kind: str) -> None:
    doc, image = _mixed_note(kind)
    story = getattr(doc, f"{kind}s")["n"]
    image = replace(image, src="sw-image:session", media_id="hash", svg_media_id="svg-hash")
    doc = replace(doc, **{f"{kind}s": {"n": (story[0], image, story[2])}})
    wire = json.loads(json.dumps(to_json(doc)))
    restored = deserialize_document(from_json(wire))
    result = getattr(restored, f"{kind}s")["n"]
    assert [b.id for b in result] == ["before", "image", "after"]
    assert isinstance(result[1], ImageBlock)
    assert result[1].src == ""
    assert result[1].media_id == "hash" and result[1].svg_media_id == "svg-hash"
    assert collect_media_ids(restored) == frozenset({"hash", "svg-hash"})
    query = get_footnotes(restored) if kind == "footnote" else get_endnotes(restored)
    assert query[0].blocks == result
    assert [p.id for p in query[0].paragraphs] == ["before", "after"]
    # Paragraph-only snapshots earlier did not require an explicit kind.
    del wire["doc"][f"{kind}s"]["n"][0]["kind"]
    legacy = from_json(wire).doc
    assert isinstance(getattr(legacy, f"{kind}s")["n"][0], Paragraph)


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_wrapped_image_preserved_inline_preview(kind: str) -> None:
    doc = _referenced_note(kind)
    story = getattr(doc, f"{kind}s")["n"]
    image = replace(story[1], wrap="square")
    doc = replace(doc, **{f"{kind}s": {"n": (story[0], image, story[2])}})
    tree = create_layout_engine().layout(doc)
    placed = next(b for p in tree.pages for b in p.blocks if b.block_id == "image")
    assert placed.image is not None and placed.image.src == image.src
    assert getattr(doc, f"{kind}s")["n"][1].wrap == "square"


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_backspace_boundary(kind: str) -> None:
    doc, _image = _mixed_note(kind)
    pos = DocPosition(block_id="after", offset=0)
    state = EditorState(doc=doc, selection=DocSelection(anchor=pos, focus=pos))
    assert delete_backward()(state) is None


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_delete_undo_retains_image(kind: str) -> None:
    doc, image = _mixed_note(kind)
    op = SetFootnoteOp(note_id="n", paras=None) if kind == "footnote" else SetEndnoteOp(
        note_id="n", paras=None
    )
    removed = apply_op(doc, op)
    restored = apply_op(removed.doc, removed.inverse).doc
    story = getattr(restored, f"{kind}s")["n"]
    assert [b.id for b in story] == ["before", "image", "after"]
    assert story[1] is image


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_mixed_merge_reconcile(kind: str) -> None:
    source, image = _mixed_note(kind)
    image = replace(image, media_id="hash")
    story = getattr(source, f"{kind}s")["n"]
    source = replace(source, **{f"{kind}s": {"n": (story[0], image, story[2])}})
    dest = replace(source, **{f"{kind}s": {"n": (story[0],)}})
    result = reconcile_source(dest, source)
    mapped = getattr(result.id_map, f"{kind}s")["n"]
    cloned = getattr(result, f"{kind}s")[mapped]
    assert [block.id for block in cloned] == [
        result.id_map.blocks["before"],
        result.id_map.blocks["image"],
        result.id_map.blocks["after"],
    ]
    assert isinstance(cloned[1], ImageBlock)
    assert cloned[1].media_id == "hash"
    assert getattr(result, f"{kind}s")["n"] == (story[0],)


def _referenced_note(kind: str) -> Document:
    doc, image = _mixed_note(kind)
    story = getattr(doc, f"{kind}s")["n"]
    char = story[0].runs[0].style
    body = replace(
        story[0], id="body",
        runs=(Run(text="1", style=replace(char, **{f"{kind}_ref": "n"})),),
    )
    image = replace(
        image, align="center", crop=ImageCrop(left=0.1, top=0, right=0, bottom=0),
        rotation=15,
    )
    return replace(doc, blocks=(body,), **{f"{kind}s": {"n": (story[0], image, story[2])}})


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_flow_layout_geometry(kind: str) -> None:
    doc = _referenced_note(kind)
    tree = create_layout_engine().layout(doc)
    page = next(page for page in tree.pages if any(b.block_id == "image" for b in page.blocks))
    note = [b for b in page.blocks if b.block_id in {"before", "image", "after"}]
    assert [b.block_id for b in note] == ["before", "image", "after"]
    image = note[1]
    assert image.image is not None
    assert image.image.src == "image"
    assert image.image.width == 20 and image.image.height == 30
    assert image.image.crop is not None and image.image.crop.left == 0.1
    assert image.image.rotation == 15
    assert image.y >= note[0].y + sum(line.height for line in note[0].lines)
    assert note[2].y == pytest.approx(image.y + 30)
    assert image.x == pytest.approx(40 + 18 + (520 - 18 - 20) / 2)
    assert image.y + 30 <= page.content_bottom_px
    if kind == "footnote":
        body = next(b for b in page.blocks if b.block_id == "body")
        assert page.footnote_rule_y is not None
        assert body.y + sum(line.height for line in body.lines) <= page.footnote_rule_y - 4


def test_note_image_endnote_block_pagination() -> None:
    doc = _referenced_note("endnote")
    story = doc.endnotes["n"]
    image = replace(story[1], height_px=60)
    doc = replace(
        doc, section=replace(doc.section, page_height_px=150),
        endnotes={"n": (story[0], image, story[2])},
    )
    tree = create_layout_engine().layout(doc)
    found = {
        b.block_id: (page.index, b)
        for page in tree.pages for b in page.blocks
        if b.block_id in {"before", "image", "after"}
    }
    assert found["before"][0] < found["image"][0] < found["after"][0]
    assert found["image"][1].image is not None
    assert found["image"][1].y + 60 <= tree.pages[found["image"][0]].content_bottom_px


def test_note_image_footnote_overflow_preview() -> None:
    doc = _referenced_note("footnote")
    story = doc.footnotes["n"]
    image = replace(story[1], height_px=720)
    doc = replace(doc, footnotes={"n": (story[0], image, story[2])})
    tree = create_layout_engine().layout(doc)
    page = next(p for p in tree.pages if any(b.block_id == "image" for b in p.blocks))
    placed = next(b for b in page.blocks if b.block_id == "image")
    assert placed.image is not None and placed.image.height < 720
    assert placed.y + placed.image.height <= page.content_bottom_px + 0.001
    assert doc.footnotes["n"][1].height_px == 720


def test_note_image_reference_moves_when_reservation_does_not_fit() -> None:
    doc = _referenced_note("footnote")
    body = doc.blocks[0]
    filler = tuple(replace(body, id=f"filler{i}", runs=(
        replace(body.runs[0], text="line", style=replace(body.runs[0].style, footnote_ref=None)),
    )) for i in range(3))
    doc = replace(
        doc, blocks=(*filler, body), section=replace(doc.section, page_height_px=180)
    )
    tree = create_layout_engine().layout(doc)
    body_page = next(page for page in tree.pages if any(b.block_id == "body" for b in page.blocks))
    assert body_page.index > 0
    assert body_page.footnote_rule_y is not None
    placed = next(b for b in body_page.blocks if b.block_id == "body")
    assert placed.y + sum(line.height for line in placed.lines) <= body_page.footnote_rule_y - 4
    assert any(b.block_id == "image" for b in body_page.blocks)


def test_note_image_footnote_table_reservation() -> None:
    doc = _referenced_note("footnote")
    cell = TableCell(id="cell", blocks=doc.blocks)
    table = TableBlock(id="table", revision=0, rows=(TableRow(cells=(cell,)),))
    tree = create_layout_engine().layout(replace(doc, blocks=(table,)))
    page = next(page for page in tree.pages if any(b.block_id == "image" for b in page.blocks))
    placed_table = next(b for b in page.blocks if b.block_id == "table")
    assert placed_table.table is not None
    assert page.footnote_rule_y is not None
    table_bottom = max(row.y + row.height for row in placed_table.table.rows)
    assert table_bottom <= page.footnote_rule_y - 4


def test_note_image_endnote_oversized_preview() -> None:
    doc = _referenced_note("endnote")
    story = doc.endnotes["n"]
    image = replace(story[1], height_px=721)
    doc = replace(doc, endnotes={"n": (story[0], image, story[2])})
    tree = create_layout_engine().layout(doc)
    page = next(p for p in tree.pages if any(b.block_id == "image" for b in p.blocks))
    placed = next(b for b in page.blocks if b.block_id == "image")
    assert placed.image is not None and placed.image.height <= 720
    assert placed.y + placed.image.height <= page.content_bottom_px + 0.001
    assert doc.endnotes["n"][1].height_px == 721


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_layout_incremental_undo(kind: str) -> None:
    doc = _referenced_note(kind)
    engine = create_layout_engine()
    initial = engine.layout(doc)
    change = apply_op(
        doc, InsertTextOp(at=DocPosition(block_id="after", offset=0), text="changed ")
    )
    incremental = engine.layout(change.doc, dirty_block_ids=change.dirty_block_ids)
    fresh = create_layout_engine().layout(change.doc)
    assert incremental.pages == fresh.pages
    restored = apply_op(change.doc, change.inverse)
    undo = engine.layout(restored.doc, dirty_block_ids=restored.dirty_block_ids)
    assert undo.pages == create_layout_engine().layout(restored.doc).pages
    assert undo.pages == initial.pages
    redo = apply_op(restored.doc, restored.inverse)
    assert engine.layout(redo.doc, dirty_block_ids=redo.dirty_block_ids).pages == fresh.pages


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_props_edit_undo_preserves_identity(kind: str) -> None:
    doc = _referenced_note(kind)
    original = locate_image(doc, "image")
    assert isinstance(original, NoteImageLocation)
    state = EditorState(doc=doc, selection=None)
    transaction = set_image_props("image", ImagePropsPatch(width_px=35, height_px=25))(state)
    assert transaction is not None
    result = apply_op(doc, transaction.ops[0])
    edited = locate_image(result.doc, "image")
    assert isinstance(edited, NoteImageLocation)
    assert edited.image.width_px == 35 and edited.image.height_px == 25
    assert edited.image.src == original.image.src and edited.image.crop == original.image.crop
    undo = apply_op(result.doc, result.inverse)
    restored = locate_image(undo.doc, "image")
    assert isinstance(restored, NoteImageLocation)
    assert restored.image == replace(original.image, revision=restored.image.revision)
    engine = create_layout_engine()
    assert engine.layout(undo.doc).pages == create_layout_engine().layout(doc).pages
    assert engine.layout(result.doc, dirty_block_ids=result.dirty_block_ids).pages == (
        create_layout_engine().layout(result.doc).pages
    )


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_delete_edit_undo(kind: str) -> None:
    doc = _referenced_note(kind)
    original = getattr(doc, f"{kind}s")["n"]
    transaction = delete_image("image")(EditorState(doc=doc, selection=None))
    assert transaction is not None and transaction.selection_after is not None
    assert transaction.selection_after.focus.block_id == "after"
    result = apply_op(doc, transaction.ops[0])
    assert [b.id for b in getattr(result.doc, f"{kind}s")["n"]] == ["before", "after"]
    undo = apply_op(result.doc, result.inverse).doc
    assert getattr(undo, f"{kind}s")["n"] == original
    assert create_layout_engine().layout(undo).pages == create_layout_engine().layout(doc).pages


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_command_blocks_unsupported_wrap(kind: str) -> None:
    doc = _referenced_note(kind)
    state = EditorState(doc=doc, selection=None)
    assert set_image_props("image", ImagePropsPatch(wrap="square"))(state) is None
    assert set_image_layer("image", True)(state) is None


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_content_control(kind: str) -> None:
    doc = _referenced_note(kind)
    transaction = wrap_image_in_content_control("image")(EditorState(doc=doc, selection=None))
    assert transaction is not None
    changed = doc
    inverses = []
    for op in transaction.ops:
        result = apply_op(changed, op)
        changed = result.doc
        inverses.append(result.inverse)
    loc = locate_image(changed, "image")
    assert isinstance(loc, NoteImageLocation) and loc.image.sdt_path
    for inverse in reversed(inverses):
        changed = apply_op(changed, inverse).doc
    assert getattr(changed, f"{kind}s")["n"] == getattr(doc, f"{kind}s")["n"]


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_image_snapshot_rehydrate_and_export(kind: str) -> None:
    doc = _referenced_note(kind)
    story = getattr(doc, f"{kind}s")["n"]
    image = replace(story[1], src="temporary", media_id="hash")
    doc = replace(doc, **{f"{kind}s": {"n": (story[0], image, story[2])}})
    snap = from_json(json.loads(json.dumps(to_json(doc))))
    assert getattr(snap.doc, f"{kind}s")["n"][1].src == ""
    loaded = deserialize_document(snap, lambda key: "restored" if key == "hash" else None)
    assert getattr(loaded, f"{kind}s")["n"][1].src == "restored"
    assert getattr(snap.doc, f"{kind}s")["n"][1].src == ""
    data = b"\x89PNG synthetic note image"
    archive_data = write_docx(loaded, {"restored": data}).bytes
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
        xml = ElementTree.fromstring(archive.read(f"word/{kind}s.xml"))
        blip = xml.find(f".//{{{a}}}blip")
        assert blip is not None
        rel_id = blip.get(f"{{{r}}}embed")
        rels = ElementTree.fromstring(archive.read(f"word/_rels/{kind}s.xml.rels"))
        relationship = next(rel for rel in rels if rel.get("Id") == rel_id)
        target = relationship.get("Target")
        assert target is not None
        assert archive.read(posixpath.normpath(posixpath.join("word", target))) == data
