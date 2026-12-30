# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for encrypted DOCX and ODT detection, decryption, CLI, and UI prompt."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from unified_libs.ooxml_crypto import (
    EncryptedDocumentError,
    InvalidPasswordError,
    encrypt_odt,
    encrypt_ooxml_agile,
)

from solidwriting.cli import main as cli_main
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.document_input import load_document_bytes
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportError as DocImportError
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.odt import run_odt_import
from solidwriting.model.text import iter_paragraphs, text_of_runs


def _doc_text(doc: Any) -> str:
    return "\n".join(text_of_runs(p.runs) for p in iter_paragraphs(doc))


def _make_plain_docx(text: str) -> bytes:
    builder = DocumentBuilder.create()
    builder.paragraph(text)
    return run_export(builder.build(), "docx").bytes


def test_encrypted_docx_import_requires_password_and_decrypts() -> None:
    plain_docx = _make_plain_docx("Gizli DOCX içeriği — Faz 2A")
    encrypted = encrypt_ooxml_agile(plain_docx, "Parola-2026!", spin_count=100)

    with pytest.raises(DocImportError) as no_pw:
        run_import(encrypted)
    assert no_pw.value.code == "ENCRYPTED"
    assert isinstance(no_pw.value.__cause__, EncryptedDocumentError)

    with pytest.raises(DocImportError) as bad_pw:
        run_import(encrypted, opts=RunImportOpts(password="yanlis"))
    assert bad_pw.value.code == "INVALID_PASSWORD"
    assert isinstance(bad_pw.value.__cause__, InvalidPasswordError)

    result = run_import(encrypted, opts=RunImportOpts(password="Parola-2026!"))
    assert "Gizli DOCX içeriği — Faz 2A" in _doc_text(result.doc)


def test_encrypted_odt_import_requires_password_and_decrypts() -> None:
    builder = DocumentBuilder.create()
    builder.paragraph("Gizli ODT içeriği — Faz 2A")
    plain_odt = run_export(builder.build(), "odt").bytes
    encrypted_odt = encrypt_odt(plain_odt, "OdtSifre-42!", iterations=1024)

    with pytest.raises(DocImportError) as direct_err:
        run_odt_import(encrypted_odt)
    assert direct_err.value.code == "ENCRYPTED"
    assert isinstance(direct_err.value.__cause__, EncryptedDocumentError)

    with pytest.raises(DocImportError) as no_pw:
        load_document_bytes(encrypted_odt, "secret.odt")
    assert no_pw.value.code == "ENCRYPTED"

    with pytest.raises(DocImportError) as bad_pw:
        load_document_bytes(encrypted_odt, "secret.odt", password="wrong")
    assert bad_pw.value.code == "INVALID_PASSWORD"

    loaded = load_document_bytes(encrypted_odt, "secret.odt", password="OdtSifre-42!")
    assert "Gizli ODT içeriği — Faz 2A" in _doc_text(loaded.doc)


def test_cli_inspect_and_convert_encrypted_docx_with_password(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    plain_docx = _make_plain_docx("CLI şifreli belge testi")
    enc_path = tmp_path / "protected.docx"
    enc_path.write_bytes(encrypt_ooxml_agile(plain_docx, "CliSecret!", spin_count=50))

    assert cli_main(["inspect", str(enc_path)]) == 1
    capsys.readouterr()

    assert cli_main(["inspect", str(enc_path), "--password", "CliSecret!"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["stats"]["words"] == 4

    monkeypatch.setenv("SW_TEST_DOC_PW", "CliSecret!")
    out_md = tmp_path / "plain.md"
    rc = cli_main(
        ["convert", str(enc_path), str(out_md), "--password-env", "SW_TEST_DOC_PW"]
    )
    assert rc == 0
    assert "CLI şifreli belge testi" in out_md.read_text(encoding="utf-8")


def test_main_window_open_encrypted_docx_prompts_and_retries_on_wrong_password(
    tmp_path: Path,
) -> None:
    from solidwriting.ui.main_window import EditorApp

    plain_docx = _make_plain_docx("Parola diyaloğu açılış testi")
    enc_path = tmp_path / "dialog_test.docx"
    enc_path.write_bytes(encrypt_ooxml_agile(plain_docx, "DogruParola!", spin_count=50))

    prompts: list[tuple[str, bool]] = []
    answers = iter(["YanlisParola", "DogruParola!"])
    installed: list[str] = []
    statuses: list[str] = []

    class _FakeShell:
        _can_retry_with_password = staticmethod(EditorApp._can_retry_with_password)
        open_docx_path = EditorApp.open_docx_path

        def prompt_document_password(self, name: str, *, retry: bool = False) -> str | None:
            prompts.append((name, retry))
            return next(answers, None)

        def _install_import_result(
            self, result: Any, path: Path, *, save_target: Path | str | None = None
        ) -> None:
            installed.append(_doc_text(result.doc))

        def flash_status(self, message: str, ms: int = 0) -> None:
            statuses.append(message)

    shell = _FakeShell()
    assert shell.open_docx_path(enc_path) is True
    assert prompts == [("dialog_test.docx", False), ("dialog_test.docx", True)]
    assert installed and "Parola diyaloğu açılış testi" in installed[0]
    assert not statuses
