# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Audit functions for native package candidate directories.

This module performs filesystem inspection only. It never launches an artifact,
downloads a dependency or modifies the repository. Callers report results and
make release decisions elsewhere; this module only returns bounded, explicit
evidence.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

LEGAL_ROOT_FILES = (
    "LICENSE",
    "LICENSE.PYTHON",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
)
EXPECTED_TTF_COUNT = 29
EXPECTED_FONT_LICENSE_COUNT = 11
EXPECTED_LEGAL_ROOT_COUNT = 6
BANNED_PATH_PARTS = frozenset(
    {
        ".opencode",
        "docs",
        "examples",
        "tests",
    }
)


class AuditError(RuntimeError):
    """Raised when a native candidate does not meet the audit contract."""


@dataclass(frozen=True, slots=True)
class AuditReport:
    kind: str
    files: int
    bytes: int
    executable: Path
    executable_sha256: str
    ttf_count: int
    font_license_count: int
    legal_root_count: int
    runtime_asset_icon_count: int
    forbidden: tuple[str, ...]
    plugins: tuple[str, ...]
    manifest: Path
    manifest_sha256: str
    manifest_bytes: int

    @property
    def passed(self) -> bool:
        return not self.forbidden

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "files": self.files,
            "bytes": self.bytes,
            "executable": str(self.executable),
            "executable_sha256": self.executable_sha256,
            "ttf_count": self.ttf_count,
            "font_license_count": self.font_license_count,
            "legal_root_count": self.legal_root_count,
            "runtime_asset_icon_count": self.runtime_asset_icon_count,
            "forbidden": list(self.forbidden),
            "plugins": list(self.plugins),
            "manifest": str(self.manifest),
            "manifest_sha256": self.manifest_sha256,
            "manifest_bytes": self.manifest_bytes,
            "passed": self.passed,
        }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative_files(root: Path) -> tuple[Path, ...]:
    return tuple(sorted(path for path in root.rglob("*") if path.is_file()))


def relative_posix(root: Path, path: Path) -> str:
    return PurePosixPath(path.relative_to(root).as_posix()).as_posix()


def find_executable(root: Path) -> Path:
    executables = tuple(path for path in root.rglob("*.exe") if path.is_file())
    if len(executables) != 1:
        raise AuditError(f"expected exactly one executable, found {len(executables)}")
    return executables[0]


def audit_candidate(root: Path, kind: str) -> AuditReport:
    if not root.is_dir():
        raise AuditError(f"candidate root is not a directory: {root}")

    files = relative_files(root)
    rels = tuple(sorted(relative_posix(root, path) for path in files))
    rel_index = {relative_posix(root, path): path for path in files}
    files = tuple(rel_index[rel] for rel in rels)
    ttf_count = sum(path.suffix.lower() == ".ttf" for path in files)
    font_license_count = sum(
        path.name.lower().endswith("license.txt")
        and any(part.lower() == "fonts" for part in path.relative_to(root).parts)
        for path in files
    )

    def content_rel(rel: str) -> str:
        # PyInstaller's contents directory carries the bundled content tree.
        return rel.removeprefix("_internal/")
    legal_root_count = sum(
        path.parent == root and path.name in LEGAL_ROOT_FILES for path in files
    )
    runtime_asset_icon_count = sum(
        content_rel(rel) == "solidwriting/assets/icon.png" for rel in rels
    )
    forbidden = tuple(
        sorted(
            rel
            for rel in rels
            if any(
                part.lower() in BANNED_PATH_PARTS
                for part in PurePosixPath(rel).parts
            )
        )
    )
    plugins = tuple(
        sorted(
            {
                path.name
                for path in files
                if path.suffix.lower() == ".dll"
                and any(
                    part.lower() in {"plugins", "qt-plugins"}
                    for part in path.relative_to(root).parts
                )
            }
        )
    )
    executable = find_executable(root)
    executable_sha256 = sha256_file(executable)
    total_bytes = sum(path.stat().st_size for path in files)
    manifest = root.parent / f"{root.name}_manifest.sha256"
    with manifest.open("w", encoding="ascii", newline="\n") as handle:
        for path, rel in zip(files, rels, strict=True):
            handle.write(f"{sha256_file(path)}  {rel}\n")
    manifest_bytes = manifest.stat().st_size

    report = AuditReport(
        kind=kind,
        files=len(files),
        bytes=total_bytes,
        executable=executable,
        executable_sha256=executable_sha256,
        ttf_count=ttf_count,
        font_license_count=font_license_count,
        legal_root_count=legal_root_count,
        runtime_asset_icon_count=runtime_asset_icon_count,
        forbidden=forbidden,
        plugins=plugins,
        manifest=manifest,
        manifest_sha256=sha256_file(manifest),
        manifest_bytes=manifest_bytes,
    )
    failures = []
    if report.ttf_count != EXPECTED_TTF_COUNT:
        failures.append(f"expected {EXPECTED_TTF_COUNT} TTFs, found {report.ttf_count}")
    if report.font_license_count != EXPECTED_FONT_LICENSE_COUNT:
        failures.append(
            f"expected {EXPECTED_FONT_LICENSE_COUNT} font licenses, "
            f"found {report.font_license_count}"
        )
    if report.legal_root_count != EXPECTED_LEGAL_ROOT_COUNT:
        failures.append(
            f"expected {EXPECTED_LEGAL_ROOT_COUNT} legal root files, "
            f"found {report.legal_root_count}"
        )
    if report.runtime_asset_icon_count != 1:
        failures.append(
            f"expected exactly one runtime asset icon, found {report.runtime_asset_icon_count}"
        )
    if report.forbidden:
        failures.append(f"forbidden paths: {sorted(report.forbidden)}")
    if failures:
        raise AuditError("; ".join(failures))
    return report
