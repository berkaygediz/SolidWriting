# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Note-part image and hyperlink relationships survive DOCX round trips."""

from __future__ import annotations

import io
import posixpath
import zipfile
from xml.etree import ElementTree

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    drawing_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.docx.write_docx import write_docx

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
TARGET = "https://example.com/note-target"


def _source(kind: str, image: bool) -> bytes:
    part = f"{kind}s"
    rel_type = getattr(REL_TYPES, part)
    content = (
        f"<w:r>{drawing_xml('rShared', 914400, 457200)}</w:r>"
        if image
        else '<w:hyperlink r:id="rShared"><w:r><w:t>note link</w:t></w:r></w:hyperlink>'
    )
    note_xml = (
        f'<w:{part} xmlns:w="{W}" xmlns:r="{R}" xmlns:a="{A}" '
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<w:{kind} w:id="2"><w:p><w:r><w:{kind}Ref/></w:r>'
        f"<w:r><w:t>note text</w:t></w:r>{content}</w:p>"
        f"</w:{kind}></w:{part}>"
    )
    rel = (
        RelSpec("rShared", REL_TYPES.image, "media/note.png")
        if image
        else RelSpec("rShared", REL_TYPES.hyperlink, TARGET, external=True)
    )
    content_types = CONTENT_TYPES_XML.replace(
        "</Types>",
        '<Default Extension="png" ContentType="image/png"/>'
        f'<Override PartName="/word/{part}.xml" '
        f'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.{part}+xml"/>'
        "</Types>",
    )
    return make_docx({
        "[Content_Types].xml": content_types,
        "word/document.xml": document_xml(
            f'<w:p><w:r><w:{kind}Reference w:id="2"/></w:r></w:p>'
        ),
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec("rNotes", rel_type, f"{part}.xml"),
            RelSpec("rShared", REL_TYPES.hyperlink, "https://example.com/decoy", external=True),
        ]),
        f"word/{part}.xml": note_xml,
        f"word/_rels/{part}.xml.rels": rels_xml([rel]),
        "word/media/note.png": PNG_1PX,
    })


def _relationship(archive: zipfile.ZipFile, kind: str, tag: str, attr: str) -> ElementTree.Element:
    part = f"{kind}s"
    note = ElementTree.fromstring(archive.read(f"word/{part}.xml"))
    element = note.find(f".//{tag}")
    assert element is not None
    rel_id = element.get(attr)
    assert rel_id
    rels = ElementTree.fromstring(archive.read(f"word/_rels/{part}.xml.rels"))
    matches = [rel for rel in rels if rel.get("Id") == rel_id]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_part_relationship_image_roundtrip(kind: str) -> None:
    opts = RunImportOpts(collect_media_bytes=True)
    imported = run_import(_source(kind, image=True), opts=opts)
    exported = write_docx(
        imported.doc,
        {media.src: media.bytes for media in imported.media if media.bytes is not None},
    ).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        rel = _relationship(archive, kind, f"{{{A}}}blip", f"{{{R}}}embed")
        assert rel.get("Type") == REL_TYPES.image
        assert rel.get("TargetMode") != "External"
        target = rel.get("Target")
        assert target
        assert archive.read(posixpath.normpath(posixpath.join("word", target))) == PNG_1PX
    again = run_import(exported, opts=opts)
    assert any(media.bytes == PNG_1PX for media in again.media)


@pytest.mark.parametrize("kind", ["footnote", "endnote"])
def test_note_part_relationship_hyperlink_roundtrip(kind: str) -> None:
    imported = run_import(_source(kind, image=False))
    notes = getattr(imported.doc, f"{kind}s")
    assert notes is not None
    key = "fn2" if kind == "footnote" else "en2"
    assert any(run.text == "note link" and run.style.link == TARGET
               for para in notes[key] for run in para.runs)
    exported = write_docx(imported.doc).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        rel = _relationship(archive, kind, f"{{{W}}}hyperlink", f"{{{R}}}id")
        assert rel.get("Type") == REL_TYPES.hyperlink
        assert rel.get("Target") == TARGET
        assert rel.get("TargetMode") == "External"
    again = run_import(exported)
    notes = getattr(again.doc, f"{kind}s")
    assert notes is not None
    assert any(run.text == "note link" and run.style.link == TARGET
               for para in notes[key] for run in para.runs)
