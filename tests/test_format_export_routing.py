# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A17a export routing and round-trip coverage for RTF, Markdown, HTML and DOCM."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx_fixture import CONTENT_TYPES_XML, PNG_1PX, document_xml, make_docx
from e2e_helpers import build as build
from e2e_helpers import doc_of
from test_e2e_file_tab_storage import file_dialogs

from solidwriting.cli import convert
from solidwriting.formats.builder import DocumentBuilder, ImageOptions
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.export_types import ExportFormat, export_format_for_suffix
from solidwriting.formats.html import export_html_assets, run_html_import
from solidwriting.formats.markdown import run_markdown_import
from solidwriting.formats.rtf import run_rtf_import
from solidwriting.model.document import ImageBlock, Paragraph, TableBlock


def _paragraphs(doc: Any) -> list[Paragraph]:
    return [block for block in doc.blocks if isinstance(block, Paragraph)]


def _text(doc: Any) -> str:
    return "\n".join("".join(run.text for run in p.runs) for p in _paragraphs(doc))


def _all_text(doc: Any) -> str:
    parts = [_text(doc)]
    for table in _table_values(doc):
        parts.append("\n".join("\t".join(row) for row in table))
    return "\n".join(parts)


def _table_values(doc: Any) -> list[list[list[str]]]:
    tables = [block for block in doc.blocks if isinstance(block, TableBlock)]
    return [
        [
            [
                "".join(
                    run.text
                    for paragraph in cell.blocks
                    if isinstance(paragraph, Paragraph)
                    for run in paragraph.runs
                )
                for cell in row.cells
            ]
            for row in table.rows
        ]
        for table in tables
    ]


def test_a17a_export_format_suffix_mapping_covers_required_formats() -> None:
    assert export_format_for_suffix(".rtf") == "rtf"
    assert export_format_for_suffix(".md") == "md"
    assert export_format_for_suffix(".markdown") == "markdown"
    assert export_format_for_suffix(".html") == "html"
    assert export_format_for_suffix(".htm") == "html"
    assert export_format_for_suffix(".docm") == "docm"
    assert export_format_for_suffix(".DOCM") == "docm"
    assert export_format_for_suffix(".unknown") is None


def test_a17a_run_export_routes_rtf_markdown_and_html_aliases() -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("Route Title", style={"bold": True, "font_size_px": 24.0})
    builder.paragraph("Route body text.")
    builder.table([["Key", "Val"], ["A", "1"]])
    doc = builder.build()

    cases: tuple[tuple[ExportFormat, str, bytes], ...] = (
        ("rtf", "out.rtf", b"{\\rtf"),
        ("markdown", "out.md", b"Route Title"),
        ("md", "out.markdown", b"Route Title"),
        ("html", "out.html", b"<!DOCTYPE html>"),
    )
    for fmt, filename, marker in cases:
        result = run_export(doc, fmt)
        assert isinstance(result.bytes, bytes) and result.bytes
        assert marker in result.bytes
        reimported = load_document_bytes(result.bytes, filename).doc
        combined = _all_text(reimported)
        assert "Route Title" in combined
        assert "Route body text." in combined
        assert "Key" in combined and "Val" in combined and "A" in combined


def test_a17a_rtf_import_export_roundtrip_preserves_core_semantics() -> None:
    source = (
        b"{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Georgia;}}\\uc1\n"
        b"\\pard\\qc{\\fs32\\b Heading}\\par\n"
        b"\\pard\\ql{\\fs24 Plain} {\\b bold} {\\i italic} {\\ul underline}\\par\n"
        b"\\pard{\\fs24 Unicode \\u287? \\u-10179?\\u-8704?}\\par\n"
        b"}"
    )
    imported = load_document_bytes(source, "source.rtf").doc
    exported = run_export(imported, "rtf")
    reimported = load_document_bytes(exported.bytes, "roundtrip.rtf").doc

    paragraphs = _paragraphs(reimported)
    assert len(paragraphs) >= 3
    assert "Heading" in "".join(r.text for r in paragraphs[0].runs)
    assert paragraphs[0].style.align == "center"
    assert any(r.style.bold for r in paragraphs[0].runs)
    body = "".join(r.text for r in paragraphs[1].runs)
    assert "Plain bold italic underline" in body
    assert any(r.style.bold and r.text.strip() == "bold" for r in paragraphs[1].runs)
    assert any(r.style.italic for r in paragraphs[1].runs)
    assert any(r.style.underline for r in paragraphs[1].runs)
    unicode_text = "".join(r.text for r in paragraphs[2].runs)
    assert "ğ" in unicode_text
    assert "😀" in unicode_text

    builder = DocumentBuilder.create()
    builder.table([["Cell A", "Cell B"], ["1", "2"]])
    table_rtf = run_export(builder.build(), "rtf")
    table_doc = run_rtf_import(table_rtf.bytes)
    assert _table_values(table_doc) == [[["Cell A", "Cell B"], ["1", "2"]]]


def test_a17a_markdown_import_export_roundtrip_supports_commonmark_gfm_constructs() -> None:
    source = (
        b"# Project Spec\n\n"
        b"## Details\n\n"
        b"Paragraph with **bold**, *italic*, ~~strike~~, `code`, and "
        b"[link](https://example.com).\n\n"
        b"Literal \\*stars\\* and a pipe \\| stay literal.\n\n"
        b"- first **item**\n- second item\n\n"
        b"1. one\n2. two\n\n"
        b"| Col A | Col B |\n| --- | --- |\n| A \\| B | 2 |\n\n"
        b"```\nprint('hi')\n```\n"
    )
    imported = load_document_bytes(source, "source.md").doc
    exported = run_export(imported, "md")
    exported_text = exported.bytes.decode("utf-8")
    assert "# Project Spec" in exported_text
    assert "**bold**" in exported_text
    assert "*italic*" in exported_text
    assert "~~strike~~" in exported_text
    assert "`code`" in exported_text
    assert "[link](https://example.com)" in exported_text
    assert "| Col A | Col B |\n| --- | --- |" in exported_text

    reimported = load_document_bytes(exported.bytes, "roundtrip.md").doc
    paragraphs = _paragraphs(reimported)
    assert paragraphs[0].style.named_style == "Heading1"
    assert "".join(r.text for r in paragraphs[0].runs) == "Project Spec"
    body = next(p for p in paragraphs if "Paragraph with" in "".join(r.text for r in p.runs))
    assert any(r.style.bold and r.text == "bold" for r in body.runs)
    assert any(r.style.italic and r.text == "italic" for r in body.runs)
    assert any(r.style.strikethrough and r.text == "strike" for r in body.runs)
    assert any(
        (r.style.font_family or "").startswith("Courier") and r.text == "code"
        for r in body.runs
    )
    assert any(r.style.link == "https://example.com" for r in body.runs)
    literal = next(p for p in paragraphs if "Literal" in "".join(r.text for r in p.runs))
    assert "*stars*" in "".join(r.text for r in literal.runs)
    assert "|" in "".join(r.text for r in literal.runs)
    listed = [p for p in paragraphs if p.style.list is not None]
    assert len(listed) >= 4
    assert any("first item" in "".join(r.text for r in p.runs) for p in listed)
    tables = _table_values(reimported)
    assert tables and tables[0][0] == ["Col A", "Col B"]
    assert tables[0][1] == ["A | B", "2"]
    code = next(p for p in paragraphs if p.style.named_style == "Code")
    assert "print('hi')" in "".join(r.text for r in code.runs)


def test_a17a_html_import_export_roundtrip_and_self_contained_images(tmp_path: Path) -> None:
    source = (
        b"<h1>Title</h1><h2>Subtitle</h2>"
        b"<p>Hello <strong>world</strong> <em>ital</em> <u>under</u> "
        b"<s>strike</s> <a href=\"https://example.com\">link</a> "
        b"<a href=\"javascript:alert(1)\">bad</a></p>"
        b"<ul><li>item one</li><li>item two</li></ul>"
        b"<table><tr><td>A</td><td><strong>B</strong></td></tr>"
        b"<tr><td>1</td><td>2</td></tr></table>"
        b"<script>alert('skip')</script>"
    )
    imported = load_document_bytes(source, "source.html").doc
    exported = run_export(imported, "html")
    exported_text = exported.bytes.decode("utf-8")
    assert exported_text.startswith("<!DOCTYPE html>")
    assert '<meta charset="utf-8">' in exported_text
    assert "<h1>Title</h1>" in exported_text
    assert "<h2>Subtitle</h2>" in exported_text
    assert "<table>" in exported_text
    assert "javascript:" not in exported_text
    assert "alert('skip')" not in exported_text

    reimported = load_document_bytes(exported.bytes, "roundtrip.html").doc
    paragraphs = _paragraphs(reimported)
    assert paragraphs[0].style.named_style == "Heading1"
    assert paragraphs[1].style.named_style == "Heading2"
    body = next(p for p in paragraphs if "Hello" in "".join(r.text for r in p.runs))
    assert any(r.style.bold and r.text.strip() == "world" for r in body.runs)
    assert any(r.style.italic and r.text.strip() == "ital" for r in body.runs)
    assert any(r.style.underline and r.text.strip() == "under" for r in body.runs)
    assert any(r.style.strikethrough and r.text.strip() == "strike" for r in body.runs)
    assert any(r.style.link == "https://example.com" for r in body.runs)
    assert all(r.style.link != "javascript:alert(1)" for r in body.runs)
    listed = [p for p in paragraphs if p.style.list is not None]
    assert len(listed) == 2
    assert _table_values(reimported)[0][0] == ["A", "B"]

    # Self-contained image embedding from registered image bytes.
    builder = DocumentBuilder.create()
    builder.paragraph("With image")
    builder.image("sw-image:test", ImageOptions(width_px=12.0, height_px=12.0))
    doc = builder.build()
    html_bytes = run_export(doc, "html", images={"sw-image:test": PNG_1PX}).bytes
    assert b"data:image/png;base64," in html_bytes
    assert html_bytes.count(b"sw-image:test") == 0
    reimported_image = run_html_import(html_bytes)
    images = [b for b in reimported_image.blocks if isinstance(b, ImageBlock)]
    assert images and images[0].src.startswith("data:image/png;base64,")
    bundle = export_html_assets(doc, images={"sw-image:test": PNG_1PX})
    assert set(bundle) == {"index.html", "assets/image-1.png"}
    assert bundle["assets/image-1.png"] == PNG_1PX
    assert b'<img src="assets/image-1.png"' in bundle["index.html"]


def test_a17a_rtf_and_markdown_export_embed_resolved_images() -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("Image host")
    builder.image("sw-image:test", ImageOptions(width_px=12.0, height_px=12.0))
    doc = builder.build()
    images = {"sw-image:test": PNG_1PX}

    rtf_bytes = run_export(doc, "rtf", images=images).bytes
    assert b"\\pict" in rtf_bytes
    assert b"\\pngblip" in rtf_bytes
    assert PNG_1PX.hex().encode("ascii")[:32] in rtf_bytes

    markdown_bytes = run_export(doc, "markdown", images=images).bytes
    assert b"data:image/png;base64," in markdown_bytes
    reimported = run_markdown_import(markdown_bytes)
    assert any(isinstance(block, ImageBlock) for block in reimported.blocks)


def test_a17a_docm_import_strips_macros_and_docx_export_normalizes_package() -> None:
    content_types = CONTENT_TYPES_XML.replace(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        "application/vnd.ms-word.document.macroEnabled.main+xml",
    )
    docm = make_docx(
        {
            "[Content_Types].xml": content_types,
            "word/document.xml": document_xml(
                "<w:p><w:r><w:t>Macro document body</w:t></w:r></w:p>"
            ),
            "word/vbaProject.bin": b"macro payload",
        }
    )
    result = load_document_bytes(docm, "macro.docm")
    imported = result.doc
    assert _text(imported) == "Macro document body"
    assert any(
        warning.code == "docm-macros-stripped" for warning in result.warnings
    )
    normalized = run_export(imported, "docx").bytes
    with zipfile.ZipFile(io.BytesIO(normalized)) as archive:
        names = archive.namelist()
        assert not any("vba" in name.lower() for name in names)
        content_xml = archive.read("[Content_Types].xml").decode("utf-8")
        assert "macroEnabled" not in content_xml
        assert (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
            in content_xml
        )
    assert _text(load_document_bytes(normalized, "normalized.docx").doc) == (
        "Macro document body"
    )


def test_a17a_docm_export_writes_macro_enabled_package_without_macros_and_roundtrips() -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("DOCM export body")
    builder.table([["Key", "Val"], ["A", "1"]])
    doc = builder.build()

    result = run_export(doc, "docm")
    assert result.bytes[:2] == b"PK"
    assert any(
        warning.code == "docm-macros-stripped"
        and "macro" in (warning.detail or "").lower()
        and "not preserved" in (warning.detail or "").lower()
        for warning in result.warnings
    )
    with zipfile.ZipFile(io.BytesIO(result.bytes)) as archive:
        names = archive.namelist()
        assert not any("vba" in name.lower() for name in names)
        assert not any("macro" in name.lower() for name in names)
        content_xml = archive.read("[Content_Types].xml").decode("utf-8")
        assert "application/vnd.ms-word.document.macroEnabled.main+xml" in content_xml
        assert "wordprocessingml.document.main+xml" not in content_xml
        rels = "".join(
            archive.read(name).decode("utf-8")
            for name in names
            if name.endswith(".rels")
        )
        assert "vbaProject" not in rels
        assert "macroEnabled" not in rels

    imported = load_document_bytes(result.bytes, "exported.docm")
    assert "DOCM export body" in _all_text(imported.doc)
    assert _table_values(imported.doc) == [[["Key", "Val"], ["A", "1"]]]
    assert any(
        warning.code == "docm-macros-stripped"
        and "macros are not preserved" in warning.message.lower()
        for warning in imported.warnings
    )
    reexported = run_export(imported.doc, "docm").bytes
    assert _all_text(load_document_bytes(reexported, "roundtrip.docm").doc) == (
        _all_text(imported.doc)
    )

    docx_bytes = run_export(doc, "docx").bytes
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as archive:
        content_xml = archive.read("[Content_Types].xml").decode("utf-8")
        assert "macroEnabled" not in content_xml
        assert (
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document.main+xml" in content_xml
        )


def test_a17a_cli_convert_writes_docm_without_macros(tmp_path: Path) -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("CLI DOCM body")
    source = tmp_path / "source.docx"
    source.write_bytes(run_export(builder.build(), "docx").bytes)
    target = tmp_path / "out.docm"

    convert(source, target)
    data = target.read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        assert not any("vba" in name.lower() for name in names)
        content_xml = archive.read("[Content_Types].xml").decode("utf-8")
        assert "application/vnd.ms-word.document.macroEnabled.main+xml" in content_xml
        assert "wordprocessingml.document.main+xml" not in content_xml
    assert "CLI DOCM body" in _text(load_document_bytes(data, target.name).doc)


def test_a17a_cli_convert_routes_rtf_markdown_and_html(tmp_path: Path) -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("CLI conversion body")
    source = tmp_path / "source.docx"
    source.write_bytes(run_export(builder.build(), "docx").bytes)

    targets = {
        "out.rtf": b"{\\rtf",
        "out.md": b"CLI conversion body",
        "out.markdown": b"CLI conversion body",
        "out.html": b"<!DOCTYPE html>",
        "out.htm": b"<!DOCTYPE html>",
    }
    for name, marker in targets.items():
        target = tmp_path / name
        convert(source, target)
        assert target.read_bytes().startswith(marker)
        reimported = load_document_bytes(target.read_bytes(), name).doc
        assert "CLI conversion body" in _text(reimported)
    with pytest.raises(ValueError):
        convert(source, tmp_path / "out.xyz")


@pytest.mark.parametrize(
    ("fmt", "filename", "marker"),
    (
        ("rtf", "export.rtf", b"{\\rtf"),
        ("markdown", "export.md", b"Exported text"),
        ("md", "export.md", b"Exported text"),
        ("html", "export.html", b"<!DOCTYPE html>"),
    ),
)
def test_a17a_editor_export_as_routes_new_formats(
    build: Any,
    tmp_path: Path,
    fmt: str,
    filename: str,
    marker: bytes,
) -> None:
    editor = build(doc=doc_of("Exported text"))
    target = tmp_path / filename
    with file_dialogs(save_path=str(target)):
        assert editor.export_as(fmt)
    assert target.read_bytes().startswith(marker)
    assert "Exported text" in _text(
        load_document_bytes(target.read_bytes(), filename).doc
    )
    assert editor._save_path is None


def test_a17a_markdown_source_apply_roundtrips_headings_and_lists(
    build: Any, monkeypatch: Any
) -> None:
    from PySide6.QtWidgets import QMessageBox

    from solidwriting.editor.commands import insert_text
    from solidwriting.model.position import DocPosition, DocSelection

    editor = build(doc=doc_of("Original"))
    editor.window.show()
    overlay = editor.toggle_markdown_source(True)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes),
    )
    overlay._editor.setPlainText("# Updated\n\n- first\n- second\n\nNew **body**")
    overlay._apply()
    paragraphs = _paragraphs(editor.runtime.doc)
    assert paragraphs[0].style.named_style == "Heading1"
    assert sum(p.style.list is not None for p in paragraphs) == 2
    assert "New body" in editor.current_plain_text()
    # The overlay uses the shared importer, so applying is one undoable transaction.
    editor.runtime.undo()
    assert editor.current_plain_text().strip() == "Original"
    editor.runtime.redo()
    caret = DocPosition(block_id=editor.runtime.doc.blocks[0].id, offset=0)
    editor.set_selection(DocSelection(anchor=caret, focus=caret))
    editor.runtime.dispatch(insert_text("Other "))
    assert editor.current_plain_text().startswith("Other ")
