# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Filesystem-only tests for the native package audit."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.native_package_audit import (
    AuditError,
    audit_candidate,
    sha256_file,
)


def _write(path: Path, contents: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)


def _valid_candidate(root: Path) -> None:
    font_root = root / "solidwriting" / "assets" / "fonts"
    for index in range(42):
        _write(font_root / f"Face-{index}.ttf", bytes([index % 256 + 1]) * 32)
    for index in range(15):
        _write(font_root / f"Face-{index}-LICENSE.txt", b"license\n")
    for name in (
        "LICENSE",
        "LICENSE.PYTHON",
        "NOTICE",
        "THIRD_PARTY_NOTICES.md",
        "COPYING",
        "COPYING.LESSER",
    ):
        _write(root / name, name.encode())
    _write(root / "solidwriting" / "assets" / "icon.png", b"\x89PNG\r\n\x1a\n")
    _write(root / "SolidWriting.exe", b"MZ")
    _write(root / "PySide6" / "qt-plugins" / "platforms" / "qwindows.dll", b"dll")


def test_audits_a_minimal_valid_candidate(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    _valid_candidate(candidate)

    report = audit_candidate(candidate, "nuitka")

    assert report.files == 42 + 15 + 6 + 1 + 1 + 1
    assert report.ttf_count == 42
    assert report.font_license_count == 15
    assert report.legal_root_count == 6
    assert report.runtime_asset_icon_count == 1
    assert report.forbidden == ()
    assert report.plugins == ("qwindows.dll",)
    assert report.manifest.is_file()
    manifest_text = report.manifest.read_text(encoding="ascii").splitlines()[0]
    assert manifest_text.split()[-1].startswith(("COPYING", "LICENSE"))
    assert sha256_file(report.executable) == report.executable_sha256


def test_audits_a_pyinstaller_contents_directory_candidate(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    content = candidate / "_internal"
    font_root = content / "solidwriting" / "assets" / "fonts"
    for index in range(42):
        _write(font_root / f"Face-{index}.ttf", bytes([index % 256 + 1]) * 32)
    for index in range(15):
        _write(font_root / f"Face-{index}-LICENSE.txt", b"license\n")
    for name in (
        "LICENSE",
        "LICENSE.PYTHON",
        "NOTICE",
        "THIRD_PARTY_NOTICES.md",
        "COPYING",
        "COPYING.LESSER",
    ):
        _write(candidate / name, name.encode())
    _write(content / "solidwriting" / "assets" / "icon.png", b"\x89PNG\r\n\x1a\n")
    _write(candidate / "spyder.exe", b"MZ")
    _write(content / "PySide6" / "qt-plugins" / "platforms" / "qwindows.dll", b"dll")

    report = audit_candidate(candidate, "pyinstaller")

    assert report.runtime_asset_icon_count == 1


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("font", "TTFs"),
        ("font-license", "font licenses"),
        ("legal", "legal root files"),
        ("asset", "runtime asset icon"),
    ],
)
def test_audit_rejects_missing_required_components(
    tmp_path: Path, missing: str, message: str
) -> None:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    _valid_candidate(candidate)

    if missing == "font":
        font_root = candidate / "solidwriting" / "assets" / "fonts"
        next(font_root.glob("*.ttf")).unlink()
    elif missing == "font-license":
        font_root = candidate / "solidwriting" / "assets" / "fonts"
        next(font_root.glob("*-LICENSE.txt")).unlink()
    elif missing == "legal":
        (candidate / "COPYING").unlink()
    elif missing == "asset":
        (candidate / "solidwriting" / "assets" / "icon.png").unlink()

    with pytest.raises(AuditError, match=message):
        audit_candidate(candidate, "nuitka")


def test_audit_rejects_forbidden_paths(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    _valid_candidate(candidate)
    _write(candidate / "tests" / "test_not_packaged.py", b"test")

    with pytest.raises(AuditError, match="forbidden paths"):
        audit_candidate(candidate, "nuitka")


def test_audit_requires_exactly_one_executable(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    _valid_candidate(candidate)
    _write(candidate / "second.exe", b"MZ")

    with pytest.raises(AuditError, match="exactly one executable"):
        audit_candidate(candidate, "nuitka")


def test_manifest_has_stable_slash_separated_sorted_paths(tmp_path: Path) -> None:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    _valid_candidate(candidate)

    report = audit_candidate(candidate, "nuitka")
    manifest_text = report.manifest.read_text(encoding="ascii")
    entries = [line.split()[-1] for line in manifest_text.splitlines()]

    assert entries == sorted(entries)
    assert all("\\" not in entry for entry in entries)
