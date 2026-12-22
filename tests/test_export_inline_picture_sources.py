# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Export image discovery includes inline pictures in nested stories."""

from dataclasses import replace

import pymupdf
from docx_fixture import PNG_1PX
from test_persist_serialize import _doc_with_break

from solidwriting.formats.export_images import collect_image_srcs, resolve_images
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    InlineImage,
    PageMargins,
    Paragraph,
    Run,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)


def test_export_collects_nested_inline_picture_sources() -> None:
    def paragraph(name: str, src: str, svg: str | None = None) -> Paragraph:
        image = InlineImage(src=src, width_px=4, height_px=2, svg_src=svg)
        return Paragraph(
            id=name,
            revision=0,
            runs=(Run("\ufffc", replace(DEFAULT_CHAR_STYLE, inline_image=image)),),
            style=DEFAULT_PARA_STYLE,
        )

    body = paragraph("body", "data:image/png;base64,QQ==")
    nested = paragraph("nested", "data:image/png;base64,Qg==", "data:image/svg+xml;base64,Qw==")
    note = paragraph("note", "data:image/png;base64,RA==")
    leaf = ShapeBlock(
        id="leaf", revision=0, geometry=ShapeGeometry(preset="rect"),
        width_px=20, height_px=20, align="left", text=ShapeTextBody(blocks=(nested,)),
    )
    group = replace(
        leaf, id="group", text=None,
        group=ShapeGroup(
            children=(ShapeGroupChild(x_px=0, y_px=0, shape=leaf),),
            child_offset_x_px=0, child_offset_y_px=0,
            child_extent_x_px=20, child_extent_y_px=20,
        ),
    )
    table = TableBlock(
        id="table", revision=0,
        rows=(TableRow(cells=(TableCell(id="cell", blocks=(group,)),)),),
    )
    section = SectionProps(
        page_width_px=800, page_height_px=1000,
        margin_px=PageMargins(top=50, right=50, bottom=50, left=50),
        header=(table,),
    )
    doc = Document(section=section, blocks=(body,), footnotes={"fn1": (note,)})
    sources = collect_image_srcs(doc)
    assert sources == [
        "data:image/png;base64,QQ==",
        "data:image/png;base64,Qg==",
        "data:image/svg+xml;base64,Qw==",
        "data:image/png;base64,RA==",
    ]
    assert list(resolve_images(doc).images.values()) == [b"A", b"B", b"C", b"D"]


def test_export_inline_picture_in_shape_from_data_url() -> None:
    import base64

    src = "data:image/png;base64," + base64.b64encode(PNG_1PX).decode("ascii")
    image = InlineImage(src=src, width_px=40, height_px=20)
    paragraph = Paragraph(
        id="text", revision=0,
        runs=(Run("\ufffc", replace(DEFAULT_CHAR_STYLE, inline_image=image)),),
        style=DEFAULT_PARA_STYLE,
    )
    shape = ShapeBlock(
        id="shape", revision=0, geometry=ShapeGeometry(preset="rect"),
        width_px=200, height_px=100, align="left", text=ShapeTextBody(blocks=(paragraph,)),
    )
    section = SectionProps(
        page_width_px=800, page_height_px=1000,
        margin_px=PageMargins(top=50, right=50, bottom=50, left=50),
    )
    doc = Document(section=section, blocks=(shape,))
    resolved = resolve_images(doc)
    assert resolved.images[src] == PNG_1PX
    result = run_pdf_export(doc, images=resolved.images)
    assert not any(w.code == "image-not-found" for w in result.warnings)
    with pymupdf.open(stream=result.bytes, filetype="pdf") as pdf:
        images = pdf[0].get_image_info()
        assert len(images) == 1
        x0, y0, x1, y1 = images[0]["bbox"]
        assert abs((x1 - x0) - 30) < 0.05
        assert abs((y1 - y0) - 15) < 0.05


def test_export_picture_sources_earlier_band_and_shape_fill() -> None:
    image = InlineImage(src="data:image/png;base64,QQ==", width_px=1, height_px=1)
    paragraph = Paragraph(
        id="earlier", revision=0,
        runs=(Run("\ufffc", replace(DEFAULT_CHAR_STYLE, inline_image=image)),),
        style=DEFAULT_PARA_STYLE,
    )
    shape = ShapeBlock(
        id="fill", revision=0, geometry=ShapeGeometry(preset="rect"),
        width_px=10, height_px=10, align="left", fill_image_src="data:image/png;base64,Qg==",
    )
    doc = _doc_with_break(SectionPatch(header=(paragraph, shape)))
    assert collect_image_srcs(doc) == [image.src, shape.fill_image_src]
    assert list(resolve_images(doc).images.values()) == [b"A", b"B"]
