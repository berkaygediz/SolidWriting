# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Source preservation and format safety when saving OOXML documents."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx
from e2e_helpers import build as build
from e2e_helpers import doc_of
from test_e2e_file_tab_storage import file_dialogs

from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.pipeline import run_import


def _synthetic_document() -> bytes:
    return make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml("<w:p><w:r><w:t>Example</w:t></w:r></w:p>"),
        "word/vbaProject.bin": b"synthetic macro payload",
    })


def _macro_enabled_document() -> bytes:
    content_types = CONTENT_TYPES_XML.replace(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        "application/vnd.ms-word.document.macroEnabled.main+xml",
    )
    return make_docx({
        "[Content_Types].xml": content_types,
        "word/document.xml": document_xml("<w:p><w:r><w:t>Example</w:t></w:r></w:p>"),
        "word/vbaProject.bin": b"synthetic macro payload",
    })


def _assert_stripped_docm(data: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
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


def _text_of(data: bytes, name: str) -> str:
    doc = load_document_bytes(data, name).doc
    return "\n".join(
        "".join(run.text for run in block.runs)
        for block in doc.blocks
        if getattr(block, "runs", None) is not None
    )


def test_imported_doc_requires_new_docx_destination(build: Any, tmp_path: Path) -> None:
    editor = build()
    source = tmp_path / "original.doc"
    original = _synthetic_document()
    source.write_bytes(original)
    # The real importer sniffs bytes, including when the extension is .doc.
    assert editor.open_docx_path(source)
    assert editor._save_path is None
    assert "macros are not preserved" in editor.flash_item.text()

    with file_dialogs() as calls:
        assert not editor.save_docx()
    assert calls == [("getSaveFileName", "original.docx")]
    assert source.read_bytes() == original

    with file_dialogs(save_path=str(source)):
        assert not editor.save_docx()
    assert source.read_bytes() == original

    destination = tmp_path / "converted.docx"
    with file_dialogs(save_path=str(destination)):
        assert editor.save_docx()
    assert source.read_bytes() == original
    assert editor._save_path == destination
    assert run_import(destination.read_bytes()).doc.blocks


@pytest.mark.parametrize("suffix", [".docm", ".DOCM"])
def test_opened_docm_saves_stripped_macro_enabled_docm_in_place(
    build: Any, tmp_path: Path, suffix: str
) -> None:
    editor = build()
    source = tmp_path / f"original{suffix}"
    original = _macro_enabled_document()
    source.write_bytes(original)

    assert editor.open_docx_path(source)
    assert editor._save_path == source
    assert editor._save_format == "docm"
    assert "macros are not preserved" in editor.flash_item.text()

    assert editor.save_docx()
    saved = source.read_bytes()
    assert saved != original
    _assert_stripped_docm(saved)
    assert "macros are not preserved" in editor.flash_item.text()
    assert "stripped" in editor.flash_item.text()
    assert _text_of(saved, source.name) == "Example"


def test_docm_export_and_save_as_write_real_docm_and_warn(
    build: Any, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("hello world"))
    target = tmp_path / "out.docm"
    with file_dialogs(save_path=str(target)) as calls:
        assert editor.export_as("docm")
    assert calls == [("getSaveFileName", "document.docm")]
    assert editor._save_path == target
    assert editor._save_format == "docm"
    _assert_stripped_docm(target.read_bytes())
    assert "Exported out.docm (" in editor.flash_item.text()
    assert "macros are not preserved" in editor.flash_item.text()
    assert "stripped" in editor.flash_item.text()

    save_as_target = tmp_path / "save-as.docm"
    with file_dialogs(
        save_path=str(save_as_target),
        selected="OOXML macro-enabled document (*.docm)",
    ):
        editor.save_docx_as()
    assert editor._save_path == save_as_target
    assert editor._save_format == "docm"
    _assert_stripped_docm(save_as_target.read_bytes())
    assert "macros are not preserved" in editor.flash_item.text()

    typed_target = tmp_path / "typed.docm"
    with file_dialogs(save_path=str(typed_target)):
        assert editor.export_as("docx")
    assert editor._save_path == typed_target
    assert editor._save_format == "docm"
    _assert_stripped_docm(typed_target.read_bytes())
    assert not typed_target.with_suffix(".docx").exists()
    assert "macros are not preserved" in editor.flash_item.text()

    typed_save_target = tmp_path / "typed-save.docm"
    with file_dialogs(
        save_path=str(typed_save_target),
        selected="OOXML document (*.docx)",
    ):
        editor.save_docx_as()
    assert editor._save_path == typed_save_target
    assert editor._save_format == "docm"
    _assert_stripped_docm(typed_save_target.read_bytes())
    assert "macros are not preserved" in editor.flash_item.text()


def test_docm_stream_worker_writes_stripped_docm_and_finalizes(
    build: Any, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("stream docm body"))
    payloads: list[Any] = []
    editor._save_finished.connect(payloads.append)
    temp = tmp_path / ".stream.docm.part"
    target = tmp_path / "stream.docm"
    editor._saving_document = editor.runtime.doc
    editor._saving_review = editor.runtime.review
    editor._run_stream_save(
        editor.runtime.doc,
        temp,
        target,
        {},
        None,
        None,
        None,
        False,
        editor.runtime.review,
        "docm",
    )
    assert len(payloads) == 1
    ok, saved_target, bytes_written, warnings, error = payloads[0]
    assert ok is True
    assert error is None
    assert saved_target == target
    assert bytes_written == target.stat().st_size > 0
    assert any(w.code == "docm-macros-stripped" for w in warnings)
    _assert_stripped_docm(target.read_bytes())

    editor._on_save_finished(payloads[0])
    assert editor._save_path == target
    assert editor._save_format == "docm"
    assert "macros are not preserved" in editor.flash_item.text()


@pytest.mark.parametrize("fmt", ["docx", "docm", "pdf"])
def test_export_preserves_legacy_doc_named_destination(
    build: Any, tmp_path: Path, fmt: str
) -> None:
    editor = build()
    source = tmp_path / "source.doc"
    source.write_bytes(b"original bytes")
    with file_dialogs(save_path=str(source)):
        assert not editor.export_as(fmt)
    with file_dialogs(save_path=str(source)):
        editor.save_docx_as()
    assert source.read_bytes() == b"original bytes"
    assert not source.with_suffix(".docx").exists()
    assert not source.with_suffix(".docm").exists()


def test_export_refuses_non_document_format_at_docm_destination(
    build: Any, tmp_path: Path
) -> None:
    editor = build()
    source = tmp_path / "source.docm"
    source.write_bytes(b"original bytes")
    with file_dialogs(save_path=str(source)):
        assert not editor.export_as("pdf")
    with file_dialogs(save_path=str(source), selected="PDF document (*.pdf)"):
        editor.save_docx_as()
    assert source.read_bytes() == b"original bytes"


def test_docx_open_still_saves_in_place(build: Any, tmp_path: Path) -> None:
    editor = build()
    source = tmp_path / "original.DOCX"
    source.write_bytes(_synthetic_document())
    assert editor.open_docx_path(source)
    assert editor._save_path == source
    assert editor.save_docx()
    assert run_import(source.read_bytes()).doc.blocks
