# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX font embedding (Axis B).

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`.
OOXML compatibility of the produced package cannot be verified locally and
is not claimed; these tests pin the package shape the exporter emits.
"""

from __future__ import annotations

import io
import itertools
import zipfile
from dataclasses import replace

from unified_libs.odttf import deobfuscate_odttf, obfuscate_odttf

from solidwriting.formats.docx.fallback_fonts import FONT_FILES, FONTS_DIR
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import Document, PageMargins, Paragraph, Run, SectionProps

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = itertools.count()


def para(text: str, **style_overrides: object) -> Paragraph:
    style = (
        replace(DEFAULT_CHAR_STYLE, **style_overrides) if style_overrides
        else DEFAULT_CHAR_STYLE
    )
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=style),),
        style=DEFAULT_PARA_STYLE,
    )


def doc_of(*blocks: Paragraph) -> Document:
    return Document(section=SECTION, blocks=blocks)


def package_parts(doc: Document) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def test_obfuscate_odttf_roundtrip_restores_the_original_bytes() -> None:
    data = (FONTS_DIR / FONT_FILES["Noto Sans Arabic"]).read_bytes()
    key = "1ba6a5ad-6a52-4d25-b320-47f2e3b1bb9e"
    obfuscated = obfuscate_odttf(data, key)
    assert obfuscated != data
    assert deobfuscate_odttf(obfuscated, key) == data


def test_odttf_obfuscation_only_changes_the_first_32_bytes() -> None:
    data = (FONTS_DIR / FONT_FILES["Noto Sans Arabic"]).read_bytes()
    key = "00000000-1111-2222-3333-444444444444"
    obfuscated = obfuscate_odttf(data, key)
    assert obfuscated[32:] == data[32:]
    assert len(obfuscated) == len(data)


def test_latin_document_embeds_no_font_parts() -> None:
    parts = package_parts(doc_of(para("Hello world")))
    assert "word/fontTable.xml" not in parts
    assert "word/_rels/fontTable.xml.rels" not in parts
    assert not any(name.startswith("word/fonts/") for name in parts)


def test_latin_document_keeps_cs_default_to_latin() -> None:
    parts = package_parts(doc_of(para("Hello world")))
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:cs="Georgia"' in document


def test_arabic_document_packs_font_embedding_parts() -> None:
    parts = package_parts(doc_of(para("مرحبا بالعالم")))
    assert "word/fontTable.xml" in parts
    assert "word/_rels/fontTable.xml.rels" in parts
    odttf_parts = [name for name in parts if name.startswith("word/fonts/")]
    assert len(odttf_parts) == 1


def test_arabic_document_embeds_only_the_arabic_face() -> None:
    parts = package_parts(doc_of(para("مرحبا بالعالم")))
    font_table = parts["word/fontTable.xml"].decode("utf-8")
    assert "Noto Sans Arabic" in font_table
    assert "Noto Sans Hebrew" not in font_table
    assert "Noto Sans KR" not in font_table
    assert "Noto Sans SC" not in font_table


def test_hebrew_document_embeds_only_the_hebrew_face() -> None:
    parts = package_parts(doc_of(para("שלום עולם")))
    font_table = parts["word/fontTable.xml"].decode("utf-8")
    assert "Noto Sans Hebrew" in font_table
    assert "Noto Sans Arabic" not in font_table
    assert "Noto Sans KR" not in font_table
    assert "Noto Sans SC" not in font_table


def test_korean_and_chinese_document_embeds_kr_and_sc() -> None:
    parts = package_parts(doc_of(para("한글 中文")))
    font_table = parts["word/fontTable.xml"].decode("utf-8")
    assert "Noto Sans KR" in font_table
    assert "Noto Sans SC" in font_table
    assert "Noto Sans Arabic" not in font_table


def test_package_content_types_cover_the_font_table_and_odttf_parts() -> None:
    parts = package_parts(doc_of(para("مرحبا")))
    content_types = parts["[Content_Types].xml"].decode("utf-8")
    assert 'PartName="/word/fontTable.xml"' in content_types
    assert "wordprocessingml.fontTable+xml" in content_types
    assert 'Extension="odttf"' in content_types
    assert "obfuscatedFont" in content_types


def test_document_relationships_point_to_the_font_table() -> None:
    parts = package_parts(doc_of(para("مرحبا")))
    document_rels = parts["word/_rels/document.xml.rels"].decode("utf-8")
    assert "relationships/fontTable" in document_rels
    assert 'Target="fontTable.xml"' in document_rels


def test_font_table_relationships_target_the_embedded_fonts() -> None:
    parts = package_parts(doc_of(para("مرحبا")))
    font_rels = parts["word/_rels/fontTable.xml.rels"].decode("utf-8")
    odttf_parts = [name for name in parts if name.startswith("word/fonts/")]
    assert odttf_parts, "expected at least one embedded font part"
    assert (
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"'
        in font_rels
    )
    for name in odttf_parts:
        assert f'Target="fonts/{name.split("/")[-1]}"' in font_rels


def test_settings_flag_font_embedding() -> None:
    parts = package_parts(doc_of(para("مرحبا")))
    settings = parts["word/settings.xml"].decode("utf-8")
    assert "embedTrueTypeFonts" in settings


def test_arabic_run_points_complex_script_at_the_embedded_face() -> None:
    parts = package_parts(doc_of(para("مرحبا")))
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:cs="Noto Sans Arabic"' in document


def test_hebrew_run_points_complex_script_at_the_embedded_face() -> None:
    parts = package_parts(doc_of(para("שלום")))
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:cs="Noto Sans Hebrew"' in document


def test_korean_run_points_east_asia_at_the_embedded_face() -> None:
    parts = package_parts(doc_of(para("한글")))
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:eastAsia="Noto Sans KR"' in document


def test_chinese_run_points_east_asia_at_the_embedded_face() -> None:
    parts = package_parts(doc_of(para("中文")))
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:eastAsia="Noto Sans SC"' in document


def test_model_complex_script_slot_survives_an_arabic_run() -> None:
    parts = package_parts(
        doc_of(para("مرحبا", font_family_complex_script="Scheherazade New, serif"))
    )
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:cs="Scheherazade New"' in document


def test_model_east_asia_slot_survives_a_korean_run() -> None:
    parts = package_parts(doc_of(para("한글", font_family_east_asia="Malgun Gothic, sans-serif")))
    document = parts["word/document.xml"].decode("utf-8")
    assert 'w:eastAsia="Malgun Gothic"' in document


def test_latin_runs_are_deterministic_across_exports() -> None:
    first = package_parts(doc_of(para("Hello world")))
    second = package_parts(doc_of(para("Hello world")))
    assert first["word/document.xml"] == second["word/document.xml"]


def test_latin_only_document_references_no_embedded_faces() -> None:
    parts = package_parts(doc_of(para("Hello world")))
    document = parts["word/document.xml"].decode("utf-8")
    assert "Noto Sans" not in document


def test_roundtrip_keeps_embedded_fonts_out_of_the_importer() -> None:
    doc = doc_of(para("مرحبا"))
    imported = run_import(write_docx(doc).bytes)
    texts: list[str] = []
    for block in imported.doc.blocks:
        runs = getattr(block, "runs", ())
        texts.append("".join(run.text for run in runs))
    assert "مرحبا" in "".join(texts)


def test_no_font_embedding_warning_for_a_latin_document() -> None:
    result = write_docx(doc_of(para("Hello world")))
    assert all(warning.code != "font-embedding-failed" for warning in result.warnings)
