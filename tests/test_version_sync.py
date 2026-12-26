# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Version single-source (A16/A26/A43/A50) drift tests."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from tools.check_version import (
    _has_forbidden_cdn_url,
    android_version_code,
    check_repository,
    derived_versions,
    read_version,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_version_sync_root_version_pyproject_and_derived_values() -> None:
    assert read_version(REPO_ROOT) == "2.1.1"
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    assert project["dynamic"] == ["version"]
    assert "version" not in project
    setup_text = (REPO_ROOT / "setup.py").read_text(encoding="utf-8")
    assert "VERSION" in setup_text and "version=_project_version()" in setup_text

    derived = derived_versions("2.1.1")
    assert derived["tag"] == "2.1.1"
    assert derived["msix_version"] == "2.1.1.0"
    assert derived["android_version_code"] == 2_010_100
    assert android_version_code("1.2.3") == 1_020_300
    assert android_version_code("1.2.3", build=7) == 1_020_307


def test_version_sync_repository_has_no_drift_and_tag_mismatch_fails() -> None:
    assert check_repository(REPO_ROOT, tag="2.1.1") == []
    errors = check_repository(REPO_ROOT, tag="9.9.9")
    assert any("does not match VERSION" in error for error in errors)
    prefixed = check_repository(REPO_ROOT, tag="v2.1.1")
    assert any("does not match VERSION" in error for error in prefixed)


def test_version_sync_detects_linux_manifest_drift_and_cdn_hosts(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    for rel in (
        "VERSION",
        "pyproject.toml",
        "setup.py",
        "packaging/desktop/windows/AppxManifest.xml",
        "packaging/desktop/windows/solidwriting.nsi",
        "packaging/desktop/macos/Info.plist",
        "packaging/desktop/linux/build_deb.sh",
        "packaging/desktop/linux/AppImageBuilder.yml",
        "packaging/desktop/linux/snapcraft.yaml",
        "packaging/desktop/linux/solidwriting.spec",
        "packaging/desktop/linux/io.github.berkaygediz.solidwriting.metainfo.xml",
        "solidwriting-web/build_wheel.py",
        "solidwriting-web/worker.js",
    ):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / rel, target)

    assert check_repository(repo, tag="2.1.1") == []

    appimage = repo / "packaging/desktop/linux/AppImageBuilder.yml"
    appimage.write_text(
        appimage.read_text(encoding="utf-8").replace(
            "file_name: SolidWriting-2.1.1-x86_64.AppImage",
            "file_name: SolidWriting-2.1.0-x86_64.AppImage",
        ),
        encoding="utf-8",
    )
    snap = repo / "packaging/desktop/linux/snapcraft.yaml"
    snap.write_text(
        snap.read_text(encoding="utf-8").replace('version: "2.1.1"', 'version: "2.1.0"'),
        encoding="utf-8",
    )
    rpm = repo / "packaging/desktop/linux/solidwriting.spec"
    rpm.write_text(
        rpm.read_text(encoding="utf-8").replace(
            "solidwriting_version 2.1.1", "solidwriting_version 2.1.0"
        ),
        encoding="utf-8",
    )
    errors = check_repository(repo, tag="2.1.1")
    assert any("AppImageBuilder.yml file_name" in err for err in errors)
    assert any("snapcraft.yaml version" in err for err in errors)
    assert any("solidwriting.spec solidwriting_version" in err for err in errors)

    assert _has_forbidden_cdn_url("https://cdn.jsdelivr.net/pyodide/pyodide.mjs") is True
    assert _has_forbidden_cdn_url("https://cdn.example.invalid/lib.js") is True
    assert _has_forbidden_cdn_url("https://example.invalid/cdn.jsdelivr.net/x") is False


def test_version_sync_checker_cli_accepts_matching_tag_and_rejects_other() -> None:
    ok = subprocess.run(
        [sys.executable, "tools/check_version.py", "--check", "--tag", "2.1.1"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "version drift check: OK" in ok.stdout

    bad = subprocess.run(
        [sys.executable, "tools/check_version.py", "--check", "--tag", "9.9.9"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert bad.returncode == 1
    assert "version drift" in bad.stderr
