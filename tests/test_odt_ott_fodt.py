# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for OpenDocument Text templates (.ott) and flat XML (.fodt)."""

from __future__ import annotations

import base64
import hashlib
import io
import zipfile
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from docx_fixture import PNG_1PX
from e2e_helpers import CHAR, PARA, SECTION, doc_of
from unified_libs.math.mathml.parse import parse_mathml
from unified_libs.math.mathml.to_latex import math_to_latex

from solidwriting.cli import convert
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportError as DocumentImportError
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.export_types import export_format_for_suffix
from solidwriting.formats.odt import (
    is_odt_package,
    run_odt_import,
    write_fodt,
    write_odt,
    write_ott,
)
from solidwriting.formats.odt.export_odt import _DRAW, _MANIFEST, _OFFICE, _q
from solidwriting.formats.odt.import_odt import ODT_MIMETYPE, ODT_TEMPLATE_MIMETYPE
from solidwriting.model.document import (
    Document,
    EquationBlock,
    ImageBlock,
    Paragraph,
    ParaListRef,
    RowProps,
    Run,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import bullet_list_definition
from solidwriting.model.text import text_of_runs

_TEMPLATE_MIMETYPE = ODT_TEMPLATE_MIMETYPE
_MATH_NS = "http://www.w3.org/1998/Math/MathML"

_ODF_ROOT_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:xlink="http://www.w3.org/1999/xlink" '
    'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"'
)


def _ott_package() -> bytes:
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<office:document-content {_ODF_ROOT_NS}>"
        "<office:automatic-styles>"
        '<style:style style:name="TemplateBody" style:family="paragraph">'
        '<style:paragraph-properties fo:text-align="center"/>'
        "</style:style>"
        "</office:automatic-styles>"
        "<office:body><office:text>"
        '<text:h text:outline-level="1">Template Heading</text:h>'
        '<text:p text:style-name="TemplateBody">Template body</text:p>'
        "</office:text></office:body>"
        "</office:document-content>"
    )
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<office:document-styles {_ODF_ROOT_NS}>"
        '<office:automatic-styles><style:page-layout style:name="PM1">'
        '<style:page-layout-properties fo:page-width="8.5in" '
        'fo:page-height="11in" fo:margin-top="1in" fo:margin-right="1in" '
        'fo:margin-bottom="1in" fo:margin-left="1in"/>'
        "</style:page-layout></office:automatic-styles>"
        '<office:master-styles><style:master-page style:name="Standard" '
        'style:page-layout-name="PM1"/></office:master-styles>'
        "</office:document-styles>"
    )
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(
            "mimetype", _TEMPLATE_MIMETYPE, compress_type=zipfile.ZIP_STORED
        )
        archive.writestr("content.xml", content)
        archive.writestr("styles.xml", styles)
    return stream.getvalue()


def _flat_document() -> bytes:
    image_data = base64.b64encode(PNG_1PX).decode("ascii")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<office:document {_ODF_ROOT_NS} "
        'office:version="1.3" '
        f'office:mimetype="{ODT_MIMETYPE}">'
        "<office:font-face-decls>"
        '<style:font-face style:name="Georgia" svg:font-family="Georgia"/>'
        "</office:font-face-decls>"
        "<office:styles>"
        '<style:style style:name="Strong" style:family="text">'
        '<style:text-properties fo:font-weight="bold"/>'
        "</style:style>"
        "</office:styles>"
        "<office:automatic-styles>"
        '<style:style style:name="Body" style:family="paragraph">'
        '<style:paragraph-properties fo:text-align="center" '
        'fo:margin-top="2mm"/>'
        "</style:style>"
        '<style:style style:name="BodyText" style:family="paragraph">'
        '<style:text-properties fo:font-size="18pt"/>'
        "</style:style>"
        '<style:page-layout style:name="PM1">'
        '<style:page-layout-properties fo:page-width="8.5in" '
        'fo:page-height="11in" fo:margin-top="1in" fo:margin-right="1in" '
        'fo:margin-bottom="1in" fo:margin-left="1in"/>'
        "</style:page-layout>"
        "</office:automatic-styles>"
        "<office:master-styles>"
        '<style:master-page style:name="Standard" style:page-layout-name="PM1">'
        "<style:header><text:p>Flat Header</text:p></style:header>"
        "<style:footer><text:p>Flat Footer</text:p></style:footer>"
        "</style:master-page>"
        "</office:master-styles>"
        "<office:body><office:text>"
        '<text:h text:outline-level="2" text:style-name="Body">Flat Heading</text:h>'
        '<text:p text:style-name="Body">Hello '
        '<text:span text:style-name="Strong">flat</text:span> world</text:p>'
        '<text:p text:style-name="BodyText">Styled paragraph</text:p>'
        "<table:table>"
        "<table:table-row>"
        "<table:table-cell><text:p>Cell A</text:p></table:table-cell>"
        "<table:table-cell><text:p>Cell B</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table>"
        '<text:p><draw:frame text:anchor-type="as-char" '
        'svg:width="1in" svg:height="0.5in">'
        '<draw:image draw:mime-type="image/png">'
        f"<office:binary-data>{image_data}</office:binary-data>"
        "</draw:image></draw:frame></text:p>"
        '<text:p><draw:frame text:anchor-type="as-char">'
        "<draw:object>"
        f'<math:math xmlns:math="{_MATH_NS}" display="block">'
        "<math:mrow><math:mi>x</math:mi><math:mo>=</math:mo>"
        "<math:mn>1</math:mn></math:mrow></math:math>"
        "</draw:object></draw:frame></text:p>"
        "</office:text></office:body>"
        "</office:document>"
    ).encode()


def test_ott_import_accepts_text_template_mimetype_through_pipeline() -> None:
    """A valid OTT template must import instead of failing its mimetype check."""
    ott = _ott_package()
    assert is_odt_package(ott) is True

    direct = run_odt_import(ott)
    assert direct.warnings == ()
    paragraphs = [
        block for block in direct.doc.blocks if isinstance(block, Paragraph)
    ]
    assert [text_of_runs(block.runs) for block in paragraphs] == [
        "Template Heading",
        "Template body",
    ]
    assert paragraphs[0].style.outline_level == 0
    assert paragraphs[1].style.align == "center"
    assert direct.doc.section.page_width_px == pytest.approx(816)
    assert direct.doc.section.page_height_px == pytest.approx(1056)

    pipeline = run_import(ott)
    assert [
        text_of_runs(block.runs)
        for block in pipeline.doc.blocks
        if isinstance(block, Paragraph)
    ] == ["Template Heading", "Template body"]
    loaded = load_document_bytes(ott, "template.ott")
    assert [
        text_of_runs(block.runs)
        for block in loaded.doc.blocks
        if isinstance(block, Paragraph)
    ] == ["Template Heading", "Template body"]


def test_ott_import_still_rejects_wrong_zip_mimetype() -> None:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(
            "mimetype",
            "application/vnd.oasis.opendocument.spreadsheet",
            compress_type=zipfile.ZIP_STORED,
        )
        archive.writestr("content.xml", "<office:document-content/>")
    assert is_odt_package(stream.getvalue()) is False
    with pytest.raises(DocumentImportError) as excinfo:
        run_odt_import(stream.getvalue())
    assert excinfo.value.code == "NOT_ZIP"


def test_fodt_import_reads_flat_document_with_styles_media_and_math() -> None:
    """Flat FODT XML must import through run_odt_import and load_document_bytes."""
    flat = _flat_document()
    assert is_odt_package(flat) is True

    imported = run_odt_import(flat)
    assert imported.warnings == ()
    blocks = imported.doc.blocks
    heading = blocks[0]
    assert isinstance(heading, Paragraph)
    assert text_of_runs(heading.runs) == "Flat Heading"
    assert heading.style.outline_level == 1
    assert heading.style.align == "center"
    body = blocks[1]
    assert isinstance(body, Paragraph)
    assert text_of_runs(body.runs) == "Hello flat world"
    assert next(run for run in body.runs if run.text == "flat").style.bold
    assert body.style.space_before_px == pytest.approx(2 * 96 / 25.4)
    styled = blocks[2]
    assert isinstance(styled, Paragraph)
    assert text_of_runs(styled.runs) == "Styled paragraph"
    assert styled.runs[0].style.font_size_px == pytest.approx(24)
    table = blocks[3]
    assert isinstance(table, TableBlock)
    assert [
        text_of_runs(cell.blocks[0].runs)  # type: ignore[union-attr]
        for cell in table.rows[0].cells
    ] == ["Cell A", "Cell B"]
    image = blocks[4]
    assert isinstance(image, Paragraph)
    assert len(image.runs) == 1 and image.runs[0].text == "\uFFFC"
    inline_image = image.runs[0].style.inline_image
    assert inline_image is not None
    assert inline_image.media_id == hashlib.sha256(PNG_1PX).hexdigest()
    assert inline_image.width_px == pytest.approx(96)
    assert inline_image.height_px == pytest.approx(48)
    equation = blocks[5]
    assert isinstance(equation, EquationBlock)
    assert equation.equation.display is True
    assert math_to_latex(equation.equation.root) == "x = 1"
    assert imported.doc.section.header is not None
    assert text_of_runs(imported.doc.section.header[0].runs) == "Flat Header"
    assert imported.doc.section.footer is not None
    assert text_of_runs(imported.doc.section.footer[0].runs) == "Flat Footer"

    loaded = load_document_bytes(flat, "sample.fodt")
    assert loaded.warnings == ()
    loaded_image = loaded.doc.blocks[4]
    assert isinstance(loaded_image, Paragraph)
    loaded_inline_image = loaded_image.runs[0].style.inline_image
    assert loaded_inline_image is not None
    assert loaded_inline_image.media_id == hashlib.sha256(PNG_1PX).hexdigest()
    assert loaded.media[0].bytes == PNG_1PX
    assert loaded.media[0].mime == "image/png"


def _parity_document() -> Document:
    heading = Paragraph(
        id="heading",
        revision=0,
        runs=(Run("Café heading", replace(CHAR, bold=True, font_size_px=24.0)),),
        style=replace(PARA, align="center", outline_level=1, space_after_px=8),
    )
    body = Paragraph(
        id="body",
        revision=0,
        runs=(
            Run("Body ", CHAR),
            Run("bold", replace(CHAR, bold=True)),
            Run(" and ", CHAR),
            Run("italic", replace(CHAR, italic=True)),
        ),
        style=PARA,
    )
    table = TableBlock(
        id="table",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="cell-a",
                        blocks=(
                            Paragraph(
                                id="cell-a-p",
                                revision=0,
                                runs=(Run("Cell A", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                    TableCell(
                        id="cell-b",
                        blocks=(
                            Paragraph(
                                id="cell-b-p",
                                revision=0,
                                runs=(Run("Cell B", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                ),
                props=RowProps(repeat_header=True),
            ),
            TableRow(
                cells=(
                    TableCell(
                        id="cell-c",
                        blocks=(
                            Paragraph(
                                id="cell-c-p",
                                revision=0,
                                runs=(Run("Cell C", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                    TableCell(
                        id="cell-d",
                        blocks=(
                            Paragraph(
                                id="cell-d-p",
                                revision=0,
                                runs=(Run("Cell D", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    image_id = hashlib.sha256(PNG_1PX).hexdigest()
    image = ImageBlock(
        id="image",
        revision=0,
        src=f"sw-image:{image_id}",
        width_px=24.0,
        height_px=12.0,
        align="center",
        media_id=image_id,
    )
    equation = EquationBlock(
        id="equation",
        revision=0,
        equation=parse_mathml(
            f'<math xmlns="{_MATH_NS}" display="block">'
            "<mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mi>c</mi>"
            "</mfrac></math>"
        ),
    )
    bullet = Paragraph(
        id="bullet",
        revision=0,
        runs=(Run("Bullet item", CHAR),),
        style=replace(PARA, list=ParaListRef(list_id="bullets", level=0)),
    )
    header = Paragraph(id="header", revision=0, runs=(Run("Header", CHAR),), style=PARA)
    footer = Paragraph(id="footer", revision=0, runs=(Run("Footer", CHAR),), style=PARA)
    section = replace(
        SECTION,
        page_width_px=816,
        page_height_px=1056,
        margin_px=replace(SECTION.margin_px, top=72, right=80, bottom=88, left=96),
        header_distance_px=34,
        footer_distance_px=42,
        header=(header,),
        footer=(footer,),
    )
    return replace(
        doc_of(""),
        section=section,
        blocks=(heading, body, table, image, equation, bullet),
        lists={"bullets": bullet_list_definition("bullets", "◦")},
    )


def test_fodt_export_roundtrips_and_matches_odt_import_parity() -> None:
    """FODT export uses one XML file and reimports with ODT-equivalent content."""
    document = _parity_document()
    image_id = hashlib.sha256(PNG_1PX).hexdigest()
    images = {f"sw-image:{image_id}": PNG_1PX}

    result = run_export(document, "fodt", images=images)
    assert result.warnings == ()
    flat = result.bytes
    assert flat.startswith(b"<?xml")
    assert not flat.startswith(b"PK")
    assert is_odt_package(flat)
    assert write_fodt(document, images).bytes == flat

    root = ET.fromstring(flat)
    assert root.tag == _q(_OFFICE, "document")
    assert root.get(_q(_OFFICE, "mimetype")) == ODT_MIMETYPE
    assert root.find(_q(_OFFICE, "styles")) is not None
    assert root.find(_q(_OFFICE, "automatic-styles")) is not None
    assert root.find(_q(_OFFICE, "master-styles")) is not None
    assert root.find(f"{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}") is not None
    image_node = root.find(f".//{_q(_DRAW, 'image')}")
    assert image_node is not None
    assert image_node.get("{http://www.w3.org/1999/xlink}href") is None
    binary = image_node.find(_q(_OFFICE, "binary-data"))
    assert binary is not None and binary.text is not None
    assert base64.b64decode(binary.text) == PNG_1PX
    object_node = root.find(f".//{_q(_DRAW, 'object')}")
    assert object_node is not None
    assert object_node.find(f"{{{_MATH_NS}}}math") is not None

    reimported = load_document_bytes(flat, "roundtrip.fodt")
    assert reimported.warnings == ()
    assert reimported.media[0].bytes == PNG_1PX
    text_blocks = [
        block for block in reimported.doc.blocks if isinstance(block, Paragraph)
    ]
    assert text_of_runs(text_blocks[0].runs) == "Café heading"
    assert text_blocks[0].runs[0].style.bold is True
    assert text_blocks[1].runs[1].style.bold is True
    assert text_blocks[1].runs[3].style.italic is True
    assert isinstance(reimported.doc.blocks[2], TableBlock)
    assert isinstance(reimported.doc.blocks[3], Paragraph)
    image_run = reimported.doc.blocks[3].runs[0]
    assert image_run.style.inline_image is not None
    assert image_run.style.inline_image.media_id == image_id
    equation_block = reimported.doc.blocks[4]
    assert isinstance(equation_block, EquationBlock)
    assert math_to_latex(equation_block.equation.root) == r"\frac{a + b}{c}"
    assert reimported.doc.section.header is not None
    assert text_of_runs(reimported.doc.section.header[0].runs) == "Header"
    assert reimported.doc.section.footer is not None
    assert text_of_runs(reimported.doc.section.footer[0].runs) == "Footer"

    odt_imported = run_odt_import(write_odt(document, images).bytes)
    fodt_imported = run_odt_import(flat)
    assert fodt_imported.warnings == odt_imported.warnings == ()
    assert fodt_imported.doc == odt_imported.doc


def test_ott_export_roundtrips_and_matches_odt_content_parity() -> None:
    """OTT export uses the template mimetype and keeps ODT content parity."""
    document = _parity_document()
    image_id = hashlib.sha256(PNG_1PX).hexdigest()
    images = {f"sw-image:{image_id}": PNG_1PX}

    result = run_export(document, "ott", images=images)
    assert result.warnings == ()
    ott_package = result.bytes
    assert ott_package.startswith(b"PK")
    assert is_odt_package(ott_package)
    assert write_ott(document, images).bytes == ott_package
    assert export_format_for_suffix(".ott") == "ott"

    odt_package = write_odt(document, images).bytes
    with zipfile.ZipFile(io.BytesIO(ott_package)) as ott_zip:
        infos = ott_zip.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert ott_zip.read("mimetype") == ODT_TEMPLATE_MIMETYPE.encode("ascii")
        assert ott_zip.read("mimetype") != ODT_MIMETYPE.encode("ascii")
        ott_manifest = ET.fromstring(ott_zip.read("META-INF/manifest.xml"))
        root_entry = next(
            entry
            for entry in ott_manifest.findall(_q(_MANIFEST, "file-entry"))
            if entry.get(_q(_MANIFEST, "full-path")) == "/"
        )
        assert root_entry.get(_q(_MANIFEST, "media-type")) == ODT_TEMPLATE_MIMETYPE
        ott_content = ott_zip.read("content.xml")
        ott_styles = ott_zip.read("styles.xml")
        with zipfile.ZipFile(io.BytesIO(odt_package)) as odt_zip:
            assert ott_content == odt_zip.read("content.xml")
            assert ott_styles == odt_zip.read("styles.xml")
            assert sorted(ott_zip.namelist()) == sorted(odt_zip.namelist())

    imported = load_document_bytes(ott_package, "roundtrip.ott")
    assert imported.warnings == ()
    assert imported.media[0].bytes == PNG_1PX
    direct = run_odt_import(ott_package)
    assert direct.warnings == ()
    odt_direct = run_odt_import(odt_package)
    assert direct.doc == odt_direct.doc
    texts = [
        text_of_runs(block.runs)
        for block in direct.doc.blocks
        if isinstance(block, Paragraph)
    ]
    assert texts == ["Café heading", "Body bold and italic", "\ufffc", "Bullet item"]
    assert isinstance(direct.doc.blocks[2], TableBlock)
    equation_block = direct.doc.blocks[4]
    assert isinstance(equation_block, EquationBlock)
    assert math_to_latex(equation_block.equation.root) == r"\frac{a + b}{c}"
    assert direct.doc.section.header is not None
    assert text_of_runs(direct.doc.section.header[0].runs) == "Header"
    assert direct.doc.section.footer is not None
    assert text_of_runs(direct.doc.section.footer[0].runs) == "Footer"


def test_ott_template_import_then_export_roundtrips_through_pipeline() -> None:
    """A mixed template import/export cycle stays a template and keeps content."""
    imported = load_document_bytes(_ott_package(), "incoming.ott")
    assert imported.warnings == ()

    exported = run_export(imported.doc, "ott")
    assert exported.warnings == ()
    assert is_odt_package(exported.bytes)
    with zipfile.ZipFile(io.BytesIO(exported.bytes)) as archive:
        assert archive.read("mimetype") == ODT_TEMPLATE_MIMETYPE.encode("ascii")

    reloaded = load_document_bytes(exported.bytes, "mixed.ott")
    assert reloaded.warnings == ()
    paragraphs = [
        block for block in reloaded.doc.blocks if isinstance(block, Paragraph)
    ]
    assert [text_of_runs(block.runs) for block in paragraphs] == [
        "Template Heading",
        "Template body",
    ]
    assert paragraphs[1].style.align == "center"


def test_ott_export_cli_convert_writes_template_package(tmp_path: Path) -> None:
    """The CLI conversion route writes a template-mimetype OTT package."""
    source = tmp_path / "source.odt"
    source.write_bytes(write_odt(doc_of("CLI template")).bytes)
    target = tmp_path / "converted.ott"
    convert(source, target)
    with zipfile.ZipFile(target) as archive:
        assert archive.read("mimetype") == ODT_TEMPLATE_MIMETYPE.encode("ascii")
    loaded = load_document_bytes(target.read_bytes(), target.name)
    assert loaded.warnings == ()
    paragraphs = [
        block for block in loaded.doc.blocks if isinstance(block, Paragraph)
    ]
    assert [text_of_runs(block.runs) for block in paragraphs] == ["CLI template"]


def test_fodt_import_rejects_non_text_flat_document() -> None:
    flat = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        b'office:mimetype="application/vnd.oasis.opendocument.spreadsheet"/>'
    )
    assert is_odt_package(flat) is False
    with pytest.raises(DocumentImportError) as excinfo:
        run_odt_import(flat)
    assert excinfo.value.code == "NOT_ZIP"
