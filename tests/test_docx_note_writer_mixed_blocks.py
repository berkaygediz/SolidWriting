# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The isolated note writers can emit mixed blocks without enabling note import."""

from xml.etree import ElementTree

import pytest

from solidwriting.formats.docx.document_xml import PartCtx
from solidwriting.formats.docx.endnotes_xml import endnotes_xml
from solidwriting.formats.docx.footnotes_xml import footnotes_xml
from solidwriting.formats.docx.media_pack import MediaManager
from solidwriting.formats.docx.rel_writer import REL, RelManager
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import ImageBlock, Paragraph, Run

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
@pytest.mark.parametrize("image_first", [False, True])
def test_note_writer_mixed_blocks(kind: str, image_first: bool) -> None:
    rels = RelManager()
    media = MediaManager({"image": b"\x89PNG synthetic"})
    ctx = PartCtx(
        rels=rels,
        media=media,
        warn=lambda code, detail: None,
        sdts={},
        nextId=lambda: 1,
        bookmarks_by_block={},
        list_id_map={},
        seen_para_ids=set(),
        seen_drawing_ids=set(),
    )
    para = Paragraph("p", 0, (Run("text", DEFAULT_CHAR_STYLE),), DEFAULT_PARA_STYLE)
    image = ImageBlock("i", 0, "image", 20, 10, "left")
    blocks = (image, para) if image_first else (para, image)
    writer = footnotes_xml if kind == "footnote" else endnotes_xml
    prefix = "fn" if kind == "footnote" else "en"
    root = ElementTree.fromstring(writer({prefix + "2": blocks}, ctx))
    note = root.find(f"{{{W}}}{kind}[@{{{W}}}id='2']")
    assert note is not None
    paragraphs = note.findall(f"{{{W}}}p")
    assert paragraphs[0].find(f".//{{{W}}}{kind}Ref") is not None
    assert len(note.findall(f".//{{{W}}}{kind}Ref")) == 1
    assert "".join(note.itertext()).find("text") >= 0
    blip = note.find(f".//{{{A}}}blip")
    assert blip is not None
    matches = [rel for rel in rels.list_rels() if rel.id == blip.get(f"{{{R}}}embed")]
    assert len(matches) == 1
    assert matches[0].type == REL["image"]
    assert matches[0].target == "media/image1.png"
    assert media.parts() == [("media/image1.png", b"\x89PNG synthetic")]
