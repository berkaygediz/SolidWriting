# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Version single-source (A16/A26/A43/A50) drift tests."""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

from tools.check_version import (
    android_version_code,
    check_repository,
    derived_versions,
    read_version,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_version_sync_root_version_pyproject_and_derived_values() -> None:
    assert read_version(REPO_ROOT) == "2.0.0"
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    assert project["dynamic"] == ["version"]
    assert "version" not in project
    setup_text = (REPO_ROOT / "setup.py").read_text(encoding="utf-8")
    assert "VERSION" in setup_text and "version=_project_version()" in setup_text

    derived = derived_versions("2.0.0")
    assert derived["tag"] == "v2.0.0"
    assert derived["msix_version"] == "2.0.0.0"
    assert derived["android_version_code"] == 2_000_000
    assert android_version_code("1.2.3") == 1_020_300
    assert android_version_code("1.2.3", build=7) == 1_020_307


def test_version_sync_repository_has_no_drift_and_tag_mismatch_fails() -> None:
    assert check_repository(REPO_ROOT, tag="v2.0.0") == []
    errors = check_repository(REPO_ROOT, tag="v9.9.9")
    assert any("does not match VERSION" in error for error in errors)


def test_version_sync_checker_cli_accepts_matching_tag_and_rejects_other() -> None:
    ok = subprocess.run(
        [sys.executable, "tools/check_version.py", "--check", "--tag", "v2.0.0"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "version drift check: OK" in ok.stdout

    bad = subprocess.run(
        [sys.executable, "tools/check_version.py", "--check", "--tag", "v9.9.9"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert bad.returncode == 1
    assert "version drift" in bad.stderr
