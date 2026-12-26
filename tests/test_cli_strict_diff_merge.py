# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Phase 3C CLI --strict, --json, diff, and merge commands."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from solidwriting.cli import main as cli_main
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportResult, ImportWarning
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.text import iter_paragraphs, text_of_runs


def _write_docx(path: Path, paragraphs: list[str]) -> None:
    b = DocumentBuilder.create()
    for p in paragraphs:
        b.paragraph(p)
    path.write_bytes(run_export(b.build(), "docx").bytes)


def test_cli_convert_strict_and_json_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src = tmp_path / "clean.docx"
    dst = tmp_path / "clean.odt"
    _write_docx(src, ["Temiz belge içeriği"])

    rc = cli_main(["convert", str(src), str(dst), "--strict", "--json"])
    assert rc == 0
    assert dst.exists()
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "ok"
    assert report["import_warnings"] == []
    assert report["export_warnings"] == []

    # Inject a synthetic import warning -> --strict must fail closed (exit 2) and not write output.
    from solidwriting import cli as cli_mod

    orig_load = cli_mod.load_document_bytes

    def _warn_load(data: bytes, name: str, *, password: str | None = None) -> ImportResult:
        res = orig_load(data, name, password=password)
        return ImportResult(
            doc=res.doc,
            warnings=(ImportWarning(code="synthetic-loss", message="dropped feature"),),
            media_urls=res.media_urls,
            media=res.media,
        )

    monkeypatch.setattr(cli_mod, "load_document_bytes", _warn_load)
    blocked = tmp_path / "should_not_exist.odt"
    rc_strict = cli_main(["convert", str(src), str(blocked), "--strict"])
    assert rc_strict == 2
    assert not blocked.exists()
    capsys.readouterr()

    rc_inspect = cli_main(["inspect", str(src), "--strict"])
    assert rc_inspect == 2


def test_cli_diff_json_track_changes_and_strict_exit_code(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    a = tmp_path / "v1.docx"
    b = tmp_path / "v2.docx"
    tracked = tmp_path / "tracked.docx"
    _write_docx(a, ["Satır bir", "Eski satır iki"])
    _write_docx(b, ["Satır bir", "Yeni satır iki"])

    # Identical documents pass --strict with exit 0.
    assert cli_main(["diff", str(a), str(a), "--strict", "--json"]) == 0
    same = json.loads(capsys.readouterr().out)
    assert same["identical"] is True

    # Different documents write Track Changes DOCX and return exit 2 under --strict.
    rc = cli_main(
        [
            "diff",
            str(a),
            str(b),
            "--out-docx",
            str(tracked),
            "--author",
            "CliBot",
            "--strict",
            "--json",
        ]
    )
    assert rc == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["identical"] is False
    assert tracked.exists()
    reimported = run_import(tracked.read_bytes()).doc
    assert reimported.revisions is not None
    assert any(r.author == "CliBot" for r in reimported.revisions.values())


def test_cli_merge_three_way_clean_and_strict_conflict_fail_closed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base = tmp_path / "base.docx"
    ours = tmp_path / "ours.docx"
    theirs = tmp_path / "theirs.docx"
    _write_docx(base, ["Bölüm 1", "Bölüm 2"])
    _write_docx(ours, ["Bölüm 1 (Biz)", "Bölüm 2"])
    _write_docx(theirs, ["Bölüm 1", "Bölüm 2 (Onlar)"])

    merged_ok = tmp_path / "merged_ok.docx"
    rc = cli_main(
        [
            "merge",
            str(base),
            str(ours),
            str(theirs),
            "--output",
            str(merged_ok),
            "--strict",
            "--json",
        ]
    )
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["has_conflicts"] is False
    texts = [text_of_runs(p.runs) for p in iter_paragraphs(run_import(merged_ok.read_bytes()).doc)]
    assert texts == ["Bölüm 1 (Biz)", "Bölüm 2 (Onlar)"]

    # Create a conflict on paragraph 1 -> --strict must refuse to write output (exit 2).
    theirs_conflict = tmp_path / "theirs_conflict.docx"
    _write_docx(theirs_conflict, ["Bölüm 1 (Onlar)", "Bölüm 2"])
    blocked = tmp_path / "merged_blocked.docx"
    rc_conflict = cli_main(
        [
            "merge",
            str(base),
            str(ours),
            str(theirs_conflict),
            "--output",
            str(blocked),
            "--strict",
        ]
    )
    assert rc_conflict == 2
    assert not blocked.exists()


def test_cli_diff_encrypted_out_docx_and_merge_per_file_passwords(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from unified_libs.ooxml_crypto import (
        encrypt_ooxml_agile,
        is_encrypted_odt,
        is_encrypted_ooxml,
    )

    from solidwriting.formats.document_input import load_document_bytes
    from solidwriting.formats.docx.write_docx import write_docx

    def _write_enc(path: Path, paragraphs: list[str], pw: str) -> None:
        builder = DocumentBuilder.create()
        for text in paragraphs:
            builder.paragraph(text)
        raw = write_docx(builder.build()).bytes
        path.write_bytes(encrypt_ooxml_agile(raw, pw))

    base = tmp_path / "base_enc.docx"
    ours = tmp_path / "ours_enc.docx"
    theirs = tmp_path / "theirs_enc.docx"
    _write_enc(base, ["Madde 1", "Madde 2"], "pw-base")
    _write_enc(ours, ["Madde 1 (Biz)", "Madde 2"], "pw-ours")
    _write_enc(theirs, ["Madde 1", "Madde 2 (Onlar)"], "pw-theirs")

    diff_out = tmp_path / "diff_enc.docx"
    rc_diff = cli_main(
        [
            "diff",
            str(base),
            str(ours),
            "--base-password",
            "pw-base",
            "--revised-password",
            "pw-ours",
            "--out-docx",
            str(diff_out),
            "--encrypt-password",
            "pw-diff",
            "--json",
        ]
    )
    assert rc_diff == 0
    _ = json.loads(capsys.readouterr().out)
    assert is_encrypted_ooxml(diff_out.read_bytes())
    diff_doc = load_document_bytes(diff_out.read_bytes(), diff_out.name, password="pw-diff").doc
    assert diff_doc.revisions is not None and len(diff_doc.revisions) >= 1

    merge_out = tmp_path / "merged_enc.odt"
    rc_merge = cli_main(
        [
            "merge",
            str(base),
            str(ours),
            str(theirs),
            "--base-password",
            "pw-base",
            "--ours-password",
            "pw-ours",
            "--theirs-password",
            "pw-theirs",
            "--encrypt-password",
            "pw-merged",
            "--output",
            str(merge_out),
            "--strict",
            "--json",
        ]
    )
    assert rc_merge == 0
    _ = json.loads(capsys.readouterr().out)
    assert is_encrypted_odt(merge_out.read_bytes())
    merged_doc = load_document_bytes(
        merge_out.read_bytes(), merge_out.name, password="pw-merged"
    ).doc
    merged_texts = [text_of_runs(p.runs) for p in iter_paragraphs(merged_doc)]
    assert merged_texts == ["Madde 1 (Biz)", "Madde 2 (Onlar)"]
