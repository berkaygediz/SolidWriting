# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for the docs freshness and cleanup-audit tooling."""

from __future__ import annotations

from pathlib import Path

from tools import check_docs, test_catalog

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_docs_freshness_clean_repository_passes() -> None:
    findings = check_docs.collect_findings(REPO_ROOT)
    assert findings == []
    assert check_docs.main(["--check", "--root", str(REPO_ROOT)]) == 0


def test_docs_freshness_reports_missing_required_doc(tmp_path: Path) -> None:
    findings = check_docs.check_required(tmp_path)
    assert any("README.md" in finding and "missing" in finding for finding in findings)
    assert any("docs/ARCHITECTURE.md" in finding for finding in findings)


def test_docs_freshness_reports_broken_local_link(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text(
        "# Test\n\n"
        "[valid](docs/ok.md)\n"
        "[broken](docs/missing.md#anchor)\n"
        "[external](https://example.com/x)\n"
        "[plan](.opencode/plan/section.md)\n"
        "[anchor](#top)\n",
        encoding="utf-8",
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ok.md").write_text("# OK\n", encoding="utf-8")
    findings = check_docs.check_local_links(tmp_path)
    assert len(findings) == 1
    assert "broken local markdown link" in findings[0]
    assert "docs/missing.md" in findings[0]


def test_docs_freshness_rejects_pii_and_absolute_path(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "active.md").write_text(
        "Local path " + "C:" + "\\Users\\" + "Someone\\secret.txt and "
        + "-----BEGIN RSA PRIVATE KEY-----\n",
        encoding="utf-8",
    )
    findings = check_docs.check_content_policy(tmp_path)
    assert any("local Windows user path" in finding for finding in findings)
    assert any("private key or token marker" in finding for finding in findings)


def test_docs_freshness_rejects_invented_gate_email_and_support_url(tmp_path: Path) -> None:
    (tmp_path / "PRIVACY.md").write_text(
        "Contact support@example.com or visit https://support.invalid.example/help.\n",
        encoding="utf-8",
    )
    findings = check_docs.check_content_policy(tmp_path)
    assert any("invented/unapproved email" in finding for finding in findings)
    assert any("unexpected/unapproved URL" in finding for finding in findings)


def test_docs_freshness_english_check_ignores_archive(tmp_path: Path) -> None:
    (tmp_path / "docs" / "archive" / "2026-11").mkdir(parents=True)
    (tmp_path / "docs" / "active.md").write_text("Bu dosya için yanlış.\n", encoding="utf-8")
    (tmp_path / "docs" / "archive" / "2026-11" / "old.md").write_text(
        "Tarihsel Türkçe plan kaydı.\n", encoding="utf-8"
    )
    findings = check_docs.check_content_policy(tmp_path)
    assert any(finding.startswith("docs/active.md:") for finding in findings)
    assert not any("archive/2026-11/old.md" in finding for finding in findings)


def test_docs_freshness_detects_stale_test_catalog(tmp_path: Path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_sample.py").write_text(
        "def test_one():\n    assert True\n", encoding="utf-8"
    )
    out = tmp_path / "catalog.md"
    out.write_text(
        test_catalog.render_catalog(tests_dir, "2026-01-01 00:00 UTC"),
        encoding="utf-8",
    )
    assert test_catalog.catalog_is_current(out, tests_dir) == []
    # A different timestamp does not make the body stale.
    out.write_text(
        test_catalog.render_catalog(tests_dir, "2030-12-31 23:59 UTC"),
        encoding="utf-8",
    )
    assert test_catalog.catalog_is_current(out, tests_dir) == []
    (tests_dir / "test_extra.py").write_text(
        "def test_two():\n    assert 1\n", encoding="utf-8"
    )
    assert test_catalog.catalog_is_current(out, tests_dir)

