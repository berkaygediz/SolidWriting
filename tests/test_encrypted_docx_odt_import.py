# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for encrypted DOCX and ODT detection, decryption, CLI, and UI prompt."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import secrets
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest
from unified_libs.ooxml_crypto import (
    EncryptedDocumentError,
    InvalidPasswordError,
    PurePythonAesCipher,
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


def _encrypt_odt_package(plain_odt: bytes, password: str) -> bytes:
    """Encrypt content.xml in an exported ODT package using ODF 1.2 AES-256-CBC."""
    cipher = PurePythonAesCipher()
    with zipfile.ZipFile(io.BytesIO(plain_odt)) as src:
        names = src.namelist()
        blobs = {name: src.read(name) for name in names}

    content_plain = blobs["content.xml"]
    salt = secrets.token_bytes(16)
    iv = secrets.token_bytes(16)
    iterations = 1024
    start_key = hashlib.sha256(password.encode("utf-8")).digest()
    derived_key = hashlib.pbkdf2_hmac("sha1", start_key, salt, iterations, dklen=32)

    compressor = zlib.compressobj(level=6, method=zlib.DEFLATED, wbits=-15)
    compressed = compressor.compress(content_plain) + compressor.flush()
    pad_len = 16 - (len(compressed) % 16)
    padded = compressed + secrets.token_bytes(pad_len - 1) + bytes([pad_len])
    encrypted_content = cipher.encrypt_cbc(derived_key, iv, padded)
    checksum = hashlib.sha256(compressed[:1024]).digest()

    manifest_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.3">'
        '<manifest:file-entry manifest:full-path="/" '
        'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
        f'<manifest:file-entry manifest:full-path="content.xml" '
        f'manifest:media-type="text/xml" manifest:size="{len(content_plain)}">'
        '<manifest:encryption-data '
        'manifest:checksum-type="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0#sha256-1k" '
        f'manifest:checksum="{base64.b64encode(checksum).decode("ascii")}">'
        '<manifest:algorithm '
        'manifest:algorithm-name="http://www.w3.org/2001/04/xmlenc#aes256-cbc" '
        f'manifest:initialisation-vector="{base64.b64encode(iv).decode("ascii")}"/>'
        '<manifest:key-derivation manifest:key-derivation-name="PBKDF2" '
        f'manifest:key-size="32" manifest:iteration-count="{iterations}" '
        f'manifest:salt="{base64.b64encode(salt).decode("ascii")}"/>'
        '<manifest:start-key-generation '
        'manifest:start-key-generation-name="http://www.w3.org/2000/09/xmldsig#sha256" '
        'manifest:key-size="32"/>'
        "</manifest:encryption-data>"
        "</manifest:file-entry>"
        '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
        "</manifest:manifest>"
    ).encode()

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        dst.writestr("mimetype", blobs["mimetype"], compress_type=zipfile.ZIP_STORED)
        dst.writestr("content.xml", encrypted_content, compress_type=zipfile.ZIP_STORED)
        dst.writestr("META-INF/manifest.xml", manifest_xml, compress_type=zipfile.ZIP_DEFLATED)
        for name in names:
            if name in {"mimetype", "content.xml", "META-INF/manifest.xml"}:
                continue
            dst.writestr(name, blobs[name], compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()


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
    encrypted_odt = _encrypt_odt_package(plain_odt, "OdtSifre-42!")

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
