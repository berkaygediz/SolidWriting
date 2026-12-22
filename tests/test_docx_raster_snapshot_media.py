# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Imported raster images keep their content identity in snapshots."""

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
from solidwriting.model.document import ImageBlock
from solidwriting.model.persist_media import media_id_for_bytes
from solidwriting.model.persist_serialize import (
    collect_media_ids,
    deserialize_document,
    serialize_document,
)


def test_docx_raster_media_id_survives_snapshot() -> None:
    body = "<w:p><w:r>" + drawing_xml("img", 952500, 952500) + "</w:r></w:p>"
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec("img", REL_TYPES.image, "media/image.png")]
            ),
            "word/media/image.png": PNG_1PX,
        }
    )
    result = run_import(data, opts=RunImportOpts(collect_media_bytes=True))
    expected_id = media_id_for_bytes(PNG_1PX)
    assert collect_media_ids(result.doc) == frozenset({expected_id})
    restored = deserialize_document(
        serialize_document(result.doc),
        lambda media_id: "restored" if media_id == expected_id else None,
    )
    image = next(block for block in restored.blocks if isinstance(block, ImageBlock))
    assert image.src == "restored"
    assert image.media_id == expected_id


def test_docx_import_media_sources_are_content_addressed() -> None:
    body = "<w:p><w:r>" + drawing_xml("img", 952500, 952500) + "</w:r></w:p>"

    def imported(payload: bytes) -> str:
        data = make_docx(
            {
                "[Content_Types].xml": CONTENT_TYPES_XML,
                "word/document.xml": document_xml(body),
                "word/_rels/document.xml.rels": rels_xml(
                    [RelSpec("img", REL_TYPES.image, "media/image.png")]
                ),
                "word/media/image.png": payload,
            }
        )
        result = run_import(data, opts=RunImportOpts(collect_media_bytes=True))
        assert result.media[0].src == f"sw-media:{media_id_for_bytes(payload)}"
        return result.media[0].src

    assert imported(PNG_1PX) == imported(PNG_1PX)
    assert imported(PNG_1PX) != imported(PNG_1PX + b"other")
