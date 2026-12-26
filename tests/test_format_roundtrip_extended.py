# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Extended A17a package-level round-trip tests for RTF, Markdown, HTML and DOCM."""

from __future__ import annotations

import base64
import io
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from docx_fixture import CONTENT_TYPES_XML, PNG_1PX, document_xml, make_docx

from solidwriting.formats.builder import DocumentBuilder, ImageOptions
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.write_docx import write_docm, write_docm_to_path
from solidwriting.formats.export_pipeline import run_export, run_export_to_path
from solidwriting.formats.html import (
    export_html,
    export_html_assets,
    run_html_import,
)
from solidwriting.formats.markdown import export_markdown, run_markdown_import
from solidwriting.formats.rtf import export_rtf, run_rtf_import
from solidwriting.model.document import (
    ImageBlock,
    InlineImage,
    Paragraph,
    TableBlock,
)


def _paragraphs(doc: Any) -> list[Paragraph]:
    return [block for block in doc.blocks if isinstance(block, Paragraph)]


def _text(doc: Any) -> str:
    return "\n".join("".join(run.text for run in p.runs) for p in _paragraphs(doc))


def _table_blocks(doc: Any) -> list[TableBlock]:
    return [block for block in doc.blocks if isinstance(block, TableBlock)]


def _table_text(block: TableBlock) -> list[list[str]]:
    return [
        [
            "".join(
                run.text
                for paragraph in cell.blocks
                if isinstance(paragraph, Paragraph)
                for run in paragraph.runs
            )
            for cell in row.cells
        ]
        for row in block.rows
    ]


def _png_hex() -> str:
    return PNG_1PX.hex()


def test_a17a_ext_rtf_pict_import_export_roundtrip_and_invalid_safe() -> None:
    jpeg = b"\xff\xd8\xff\xe0" + b"jpegbody"
    png_hex = _png_hex()
    jpeg_hex = jpeg.hex()
    source = (
        "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Georgia;}}{\\colortbl;\\red255\\green0\\blue0;}\\uc1\n"
        f"{{\\pard\\qc{{\\pict\\pngblip\\picw12\\pich10 {png_hex}}}\\par}}\n"
        f"{{\\pard\\ql{{\\pict\\jpegblip\\picw20\\pich15 {jpeg_hex}}}\\par}}\n"
        "\\pard Color \\cf1{\\b bold}\\par\n"
        "}"
    ).encode("ascii")
    imported = run_rtf_import(source)
    images = [block for block in imported.blocks if isinstance(block, ImageBlock)]
    assert len(images) == 2
    assert images[0].src.startswith("data:image/png;base64,")
    assert images[0].media_id is not None
    assert images[0].width_px == 12 and images[0].height_px == 10
    assert images[1].src.startswith("data:image/jpeg;base64,")
    assert images[1].width_px == 20 and images[1].height_px == 15

    exported = run_export(imported, "rtf").bytes
    assert b"\\pngblip" in exported and b"\\jpegblip" in exported
    reimported = run_rtf_import(exported)
    round_images = [block for block in reimported.blocks if isinstance(block, ImageBlock)]
    assert len(round_images) == 2
    assert base64.b64decode(round_images[0].src.split(",", 1)[1]) == PNG_1PX
    assert base64.b64decode(round_images[1].src.split(",", 1)[1]) == jpeg

    # Malformed, unsupported, and oversized picture groups are skipped safely.
    malformed = (
        b"{\\rtf1\\ansi\\uc1"
        b"{\\pard{\\pict\\pngblip\\picw10\\pich10 not-hex!!}\\par}"
        b"{\\pard{\\pict\\pngblip\\picw10\\pich10 " + b"zz" * 1000 + b"}\\par}"
        b"{\\pict\\pngblip " + png_hex.encode("ascii")[:16]
    )
    safe = run_rtf_import(malformed)
    assert not any(isinstance(block, ImageBlock) for block in safe.blocks)


def test_a17a_ext_rtf_headings_lists_links_fonts_colors_and_table_shading() -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("Heading").with_style("Heading1")
    builder.paragraph("Linked").link("https://example.com").end()
    builder.paragraph("Styled").color("#0000ff").font("Arial").font_size(19.0)
    builder.bullet_list(["bullet one", "bullet two"])
    builder.numbered_list(["number one"])
    builder.table([["A", "B"], ["1", "2"]])
    doc = builder.build()
    blocks = list(doc.blocks)
    for index, block in enumerate(blocks):
        if isinstance(block, TableBlock):
            row0 = block.rows[0]
            cell0 = replace(row0.cells[0], shading="#ff0000")
            blocks[index] = replace(
                block,
                rows=(replace(row0, cells=(cell0,) + row0.cells[1:]),) + block.rows[1:],
            )
    doc = replace(doc, blocks=tuple(blocks))

    raw = export_rtf(doc)
    assert b"\\outlinelevel0" in raw
    assert b"\\field" in raw and b"HYPERLINK" in raw
    assert b"\\pnlvlblt" in raw and b"\\pnlvlbody" in raw
    assert b"\\f1" in raw and b"\\cf" in raw and b"\\clcbpat" in raw

    back = run_rtf_import(raw)
    paragraphs = _paragraphs(back)
    heading = paragraphs[0]
    assert heading.style.named_style == "Heading1"
    assert heading.style.outline_level == 0
    linked = next(p for p in paragraphs if "Linked" in "".join(r.text for r in p.runs))
    assert any(run.style.link == "https://example.com" for run in linked.runs)
    styled = next(p for p in paragraphs if "Styled" in "".join(r.text for r in p.runs))
    assert styled.runs[0].style.color == "#0000ff"
    assert styled.runs[0].style.font_family == "Arial"
    assert abs(styled.runs[0].style.font_size_px - 19.0) < 0.5
    listed = [p for p in paragraphs if p.style.list is not None]
    assert len(listed) == 3
    assert back.lists is not None
    bullet_id = listed[0].style.list.list_id if listed[0].style.list else ""
    number_id = listed[2].style.list.list_id if listed[2].style.list else ""
    assert back.lists[bullet_id].levels[0].format == "bullet"
    assert back.lists[number_id].levels[0].format != "bullet"
    table = _table_blocks(back)[0]
    assert table.rows[0].cells[0].shading == "#ff0000"
    assert _table_text(table) == [["A", "B"], ["1", "2"]]


def test_a17a_ext_markdown_advanced_constructs_roundtrip() -> None:
    png_b64 = base64.b64encode(PNG_1PX).decode("ascii")
    source = (
        "Setext Title\n"
        "============\n\n"
        "> quoted first line\n"
        "> quoted second line\n\n"
        "[ref label][site] and <https://example.org> and bare https://bare.example/x.\n\n"
        "Line one  \n"
        "Line two\\\n"
        "Line three\n\n"
        "1. first\n"
        "   - nested **bullet**\n"
        "   - nested two\n"
        "2. second\n\n"
        "| Left | Center | Right |\n"
        "| :--- | :---: | ---: |\n"
        "| A \\| pipe | ![alt](data:image/png;base64," + png_b64 + ") | 3 |\n\n"
        "<div>HTML <strong>block</strong><script>alert(1)</script></div>\n\n"
        "Inline ![tiny](data:image/png;base64," + png_b64 + ") image.\n\n"
        "[site]: https://example.com \"Title\"\n"
    )
    imported = load_document_bytes(source.encode("utf-8"), "advanced.md").doc
    paragraphs = _paragraphs(imported)
    assert paragraphs[0].style.named_style == "Heading1"
    assert paragraphs[0].runs[0].text == "Setext Title"
    quote = next(p for p in paragraphs if p.style.named_style == "Quote")
    assert "quoted first line quoted second line" in "".join(
        r.text for r in quote.runs
    )
    ref_para = next(p for p in paragraphs if "ref label" in "".join(r.text for r in p.runs))
    assert any(run.style.link == "https://example.com" for run in ref_para.runs)
    assert any(run.style.link == "https://example.org" for run in ref_para.runs)
    assert any(run.style.link == "https://bare.example/x" for run in ref_para.runs)
    hard = next(p for p in paragraphs if "Line one" in "".join(r.text for r in p.runs))
    assert "\n" in "".join(r.text for r in hard.runs)
    listed = [p for p in paragraphs if p.style.list is not None]
    assert [(p.style.list.level if p.style.list else -1) for p in listed] == [0, 1, 1, 0]
    table = _table_blocks(imported)[0]
    assert _table_text(table)[0] == ["Left", "Center", "Right"]
    assert _table_text(table)[1][0] == "A | pipe"
    assert [p.style.align for p in table.rows[0].cells[1].blocks if isinstance(p, Paragraph)] == [
        "center"
    ]
    assert _table_text(table)[1][1] == "\ufffc"
    assert any(
        isinstance(block, InlineImage)
        for block in (
            run.style.inline_image
            for paragraph in paragraphs
            for run in paragraph.runs
        )
    )
    html_para = next(p for p in paragraphs if "HTML block" in "".join(r.text for r in p.runs))
    assert "alert" not in "".join(r.text for r in html_para.runs)
    assert any(run.style.bold and run.text.strip() == "block" for run in html_para.runs)

    exported = export_markdown(imported).decode("utf-8")
    assert "javascript:" not in exported
    back = run_markdown_import(exported.encode("utf-8"))
    back_paragraphs = _paragraphs(back)
    assert any(p.style.named_style == "Quote" for p in back_paragraphs)
    back_ref = next(
        p for p in back_paragraphs if "ref label" in "".join(r.text for r in p.runs)
    )
    assert any(run.style.link == "https://example.com" for run in back_ref.runs)
    back_hard = next(
        p for p in back_paragraphs if "Line one" in "".join(r.text for r in p.runs)
    )
    assert "\n" in "".join(r.text for r in back_hard.runs)
    assert _table_text(_table_blocks(back)[0])[1][0] == "A | pipe"
    assert any(
        run.style.inline_image is not None
        for p in back_paragraphs
        for run in p.runs
    )


def test_a17a_ext_markdown_safe_links_and_autolink_rejection() -> None:
    source = (
        "Good [link](https://example.com) and bad [bad](javascript:alert(1)) "
        "and <javascript:alert(2)> and <mailto:user@example.com>.\n"
    )
    doc = run_markdown_import(source.encode("utf-8"))
    paragraph = _paragraphs(doc)[0]
    links = [run.style.link for run in paragraph.runs if run.style.link]
    assert set(links) == {"https://example.com", "mailto:user@example.com"}
    assert all("javascript:" not in (link or "") for link in links)
    exported = export_markdown(doc)
    assert b"javascript:alert(1))" not in exported


def test_a17a_ext_html_css_nested_lists_tables_assets_and_safe_parsing() -> None:
    png_b64 = base64.b64encode(PNG_1PX).decode("ascii")
    source = (
        "<!DOCTYPE html><html><head><style>.x{color:red}</style>"
        "<script>alert('head')</script></head><body>"
        "<h1 class=\"text-center\" style=\"color:#ff0000\">Title</h1>"
        "<p style=\"text-align:center;color:#0000ff;background-color:#ffff00;"
        "font-family:Arial;font-size:20px\">Hello "
        "<span style=\"font-weight:bold;text-decoration:underline line-through\">styled</span>"
        " <mark>marked</mark> <code>code</code> "
        "<a href=\"javascript:alert(1)\">bad</a></p>"
        "<blockquote><p>Quoted</p></blockquote>"
        "<ul><li>one<ul><li>nested</li></ul></li><li>two</li></ul>"
        "<table><tr><td colspan=\"2\" style=\"background-color:#eeeeee;text-align:center\">"
        "A</td></tr><tr><td style=\"color:#ff0000\">B</td><td>C</td></tr></table>"
        f"<p><img src=\"data:image/png;base64,{png_b64}\" alt=\"pixel\" width=\"9\" "
        "height=\"9\"></p>"
        "<p>Before</p><style>unclosed"
    ).encode()
    imported = load_document_bytes(source, "styled.html").doc
    paragraphs = _paragraphs(imported)
    heading = paragraphs[0]
    assert heading.style.named_style == "Heading1"
    assert heading.style.align == "center"
    assert heading.runs[0].style.color == "#ff0000"
    body = next(p for p in paragraphs if "Hello" in "".join(r.text for r in p.runs))
    assert body.style.align == "center"
    first = body.runs[0]
    assert first.style.color == "#0000ff"
    assert first.style.highlight_color == "#ffff00"
    assert first.style.font_family == "Arial"
    assert first.style.font_size_px == 20.0
    styled = next(r for r in body.runs if r.text.strip() == "styled")
    assert styled.style.bold and styled.style.underline and styled.style.strikethrough
    assert all(run.style.link is None for run in body.runs)
    quote = next(p for p in paragraphs if p.style.named_style == "Quote")
    assert "Quoted" in "".join(r.text for r in quote.runs)
    listed = [p for p in paragraphs if p.style.list is not None]
    assert [(p.style.list.level if p.style.list else -1) for p in listed] == [0, 1, 0]
    table = _table_blocks(imported)[0]
    assert table.rows[0].cells[0].col_span == 2
    assert table.rows[0].cells[0].shading == "#eeeeee"
    cell_para = next(
        block for block in table.rows[0].cells[0].blocks if isinstance(block, Paragraph)
    )
    assert cell_para.style.align == "center"
    assert any(isinstance(block, ImageBlock) for block in imported.blocks)
    assert "unclosed" not in _text(imported)

    exported = run_export(imported, "html").bytes.decode("utf-8")
    assert 'class="text-center"' not in exported
    assert 'style="text-align: center"' in exported
    assert "color:#0000ff" in exported
    assert "background-color:#ffff00" in exported
    assert "font-family:Arial" in exported
    assert "<blockquote>" in exported
    assert "<ul><li>one<ul><li>nested</li></ul></li><li>two</li></ul>" in exported
    assert 'colspan="2"' in exported
    assert "background-color:#eeeeee" in exported
    assert "data:image/png;base64," in exported
    assert "alert(" not in exported

    reimported = run_html_import(exported.encode("utf-8"))
    re_paragraphs = _paragraphs(reimported)
    re_heading = re_paragraphs[0]
    assert re_heading.style.named_style == "Heading1"
    assert re_heading.runs[0].style.color == "#ff0000"
    re_body = next(
        p for p in re_paragraphs if "Hello" in "".join(r.text for r in p.runs)
    )
    assert re_body.runs[0].style.color == "#0000ff"
    assert re_body.runs[0].style.highlight_color == "#ffff00"
    re_listed = [p for p in re_paragraphs if p.style.list is not None]
    assert [(p.style.list.level if p.style.list else -1) for p in re_listed] == [0, 1, 0]
    re_table = _table_blocks(reimported)[0]
    assert re_table.rows[0].cells[0].col_span == 2
    assert re_table.rows[0].cells[0].shading == "#eeeeee"

    builder = DocumentBuilder.create()
    builder.paragraph("With pixel")
    builder.image("sw-image:pixel", ImageOptions(width_px=9.0, height_px=9.0))
    doc = builder.build()
    bundle = export_html_assets(doc, images={"sw-image:pixel": PNG_1PX})
    assert set(bundle) == {"index.html", "assets/image-1.png"}
    assert bundle["assets/image-1.png"] == PNG_1PX
    assert b'src="assets/image-1.png"' in bundle["index.html"]
    non_embedded = export_html(
        doc, images={"sw-image:pixel": PNG_1PX}, embed_images=False
    )
    assert b'src="assets/image-1.png"' in non_embedded
    assert b"data:image/png;base64," not in non_embedded


def test_a17a_ext_export_pipeline_surfaces_lossy_warnings() -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("Underlined").underline()
    builder.equation("x^2 + y^2")
    doc = builder.build()
    rtf_warnings = {w.code for w in run_export(doc, "rtf").warnings}
    assert "rtf-block-dropped" in rtf_warnings
    markdown_warnings = {w.code for w in run_export(doc, "markdown").warnings}
    assert "markdown-underline-dropped" in markdown_warnings
    assert "markdown-block-dropped" in markdown_warnings
    html_warnings = {w.code for w in run_export(doc, "html").warnings}
    assert "html-block-dropped" in html_warnings


def test_a17a_ext_docm_writer_and_path_writer_roundtrip_without_macros(
    tmp_path: Path,
) -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("Path DOCM body")
    doc = builder.build()

    memory = write_docm(doc)
    assert any(w.code == "docm-macros-stripped" for w in memory.warnings)
    target = tmp_path / "direct.docm"
    disk = write_docm_to_path(doc, target)
    assert disk.path == str(target)
    assert disk.bytes_written == target.stat().st_size
    assert any(w.code == "docm-macros-stripped" for w in disk.warnings)
    for data in (memory.bytes, target.read_bytes()):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            assert not any("vba" in name.lower() for name in names)
            content_xml = archive.read("[Content_Types].xml").decode("utf-8")
            assert "application/vnd.ms-word.document.macroEnabled.main+xml" in content_xml
            assert "wordprocessingml.document.main+xml" not in content_xml
        imported = load_document_bytes(data, "direct.docm")
        assert _text(imported.doc) == "Path DOCM body"
        assert any(w.code == "docm-macros-stripped" for w in imported.warnings)

    pipeline_target = tmp_path / "pipeline.docm"
    pipeline_result = run_export_to_path(doc, "docm", pipeline_target)
    assert pipeline_target.read_bytes()[:2] == b"PK"
    assert any(w.code == "docm-macros-stripped" for w in pipeline_result.warnings)
    assert _text(load_document_bytes(pipeline_target.read_bytes(), "pipeline.docm").doc) == (
        "Path DOCM body"
    )


def test_a17a_ext_docm_reexport_strips_source_macros() -> None:
    content_types = CONTENT_TYPES_XML.replace(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        "application/vnd.ms-word.document.macroEnabled.main+xml",
    )
    source = make_docx(
        {
            "[Content_Types].xml": content_types,
            "word/document.xml": document_xml(
                "<w:p><w:r><w:t>Source macro body</w:t></w:r></w:p>"
            ),
            "word/vbaProject.bin": b"macro bytes",
        }
    )
    imported = load_document_bytes(source, "source.docm")
    exported = run_export(imported.doc, "docm")
    assert any(w.code == "docm-macros-stripped" for w in exported.warnings)
    with zipfile.ZipFile(io.BytesIO(exported.bytes)) as archive:
        names = archive.namelist()
        assert not any("vba" in name.lower() for name in names)
        content_xml = archive.read("[Content_Types].xml").decode("utf-8")
        assert "application/vnd.ms-word.document.macroEnabled.main+xml" in content_xml
        assert "wordprocessingml.document.main+xml" not in content_xml
        rels = "".join(
            archive.read(name).decode("utf-8")
            for name in names
            if name.endswith(".rels")
        )
        assert "vbaProject" not in rels
    roundtripped = load_document_bytes(exported.bytes, "exported.docm")
    assert _text(roundtripped.doc) == "Source macro body"


def test_a17a_ext_docm_warning_and_normalized_export() -> None:
    content_types = CONTENT_TYPES_XML.replace(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        "application/vnd.ms-word.document.macroEnabled.main+xml",
    )
    docm = make_docx(
        {
            "[Content_Types].xml": content_types,
            "word/document.xml": document_xml(
                "<w:p><w:r><w:t>Macro warning body</w:t></w:r></w:p>"
            ),
            "word/vbaProject.bin": b"macro bytes",
        }
    )
    result = load_document_bytes(docm, "macro.docm")
    assert _text(result.doc) == "Macro warning body"
    assert any(
        warning.code == "docm-macros-stripped" and "macro" in warning.message.lower()
        for warning in result.warnings
    )
    exported = run_export(result.doc, "docx").bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        names = archive.namelist()
        assert not any("vba" in name.lower() for name in names)
        content_xml = archive.read("[Content_Types].xml").decode("utf-8")
        assert "macroEnabled" not in content_xml
        assert (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
            in content_xml
        )


def test_rtf_stops_at_root_group_close_and_preserves_word_tables_and_shppict() -> None:
    """RTF import stops at the root closing brace, preserves OOXML's repeated
    {\\trowd...\\row} cells with \\cellx/\\trrh, parses page setup/spacing, and
    imports {\\*\\shppict{\\pict...}} using scaled \\picwgoal/\\pichgoal."""
    png_hex = _png_hex()
    rtf = (
        "{\\rtf1\\ansi\\deff0"
        "{\\fonttbl{\\f0 Times New Roman;}}"
        "\\paperw11906\\paperh16838\\margl1134\\margr1134\\margt1134\\margb1134"
        "\\pard\\sb120\\sa60\\sl288\\slmult1 Intro\\line Second line\\par"
        "\\pard{\\*\\shppict{\\pict{\\*\\picprop{\\sp{\\sn wzDescription}{\\sv abc}}}"
        "\\picscalex50\\picscaley50\\picw9000\\pich6000\\picwgoal6000\\pichgoal3000"
        f"\\pngblip {png_hex}}}}}"
        "{\\nonshppict{\\pict\\wmetafile8 01000900}}\\par"
        "\\trowd\\trrh1500\\cellx3000\\cellx9000"
        "\\pard\\intbl Cell A\\cell Cell B\\cell"
        "{\\trowd\\trrh1500\\cellx3000\\cellx9000\\row}"
        "\\pard\\page After table\\par"
        "}\r\n\x00STALE GARBAGE AFTER ROOT CLOSE\\par"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    assert abs(doc.section.page_width_px - 11906 / 15.0) < 0.1
    assert abs(doc.section.margin_px.left - 1134 / 15.0) < 0.1

    paras = _paragraphs(doc)
    assert "".join(r.text for r in paras[0].runs) == "Intro\vSecond line"
    assert abs(paras[0].style.line_height - 1.2) < 0.01
    assert abs(paras[0].style.space_before_px - 8.0) < 0.1
    assert abs(paras[0].style.space_after_px - 4.0) < 0.1
    assert not any("STALE GARBAGE" in "".join(r.text for r in p.runs) for p in paras)

    images = [b for b in doc.blocks if isinstance(b, ImageBlock)]
    assert len(images) == 1
    assert images[0].width_px == 200.0
    assert images[0].height_px == 100.0

    tables = _table_blocks(doc)
    assert len(tables) == 1
    assert _table_text(tables[0]) == [["Cell A", "Cell B"]]
    assert tables[0].col_fractions is not None
    assert abs(tables[0].col_fractions[0] - (1.0 / 3.0)) < 0.01
    assert tables[0].rows[0].props is not None
    assert tables[0].rows[0].props.height is not None
    assert abs(tables[0].rows[0].props.height.value - 100.0) < 0.1

    after = next(p for p in paras if "After table" in "".join(r.text for r in p.runs))
    assert after.style.page_break_before is True
