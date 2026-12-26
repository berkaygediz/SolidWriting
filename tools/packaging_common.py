# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared filesystem helpers for desktop release packaging scripts.

The helpers validate legal/asset/font payloads, generate deterministic
archives, and inspect PNG metadata without inventing build outputs. External
tool invocation remains in each platform builder.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import os
import re
import shutil
import struct
import tarfile
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[1]
LEGAL_ROOT_FILES: tuple[str, ...] = (
    "LICENSE",
    "LICENSE.PYTHON",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
)
VERSION_FILE = "VERSION"
QT_LGPL_SOURCE_OFFER = "QT_LGPL_SOURCE_OFFER.md"
EXPECTED_TTF_COUNT = 42
EXPECTED_FONT_LICENSE_COUNT = 15
BANNED_PATH_PARTS = frozenset(
    {
        ".git",
        ".opencode",
        "docs",
        "examples",
        "tests",
        "pymupdf",
        "fitz",
        "numpy",
        "onnxruntime",
    }
)
SECRET_FILE_SUFFIXES = (
    ".pem",
    ".pfx",
    ".p12",
    ".key",
    ".jks",
    ".keystore",
)


class PackagingError(RuntimeError):
    """Raised when a release payload or packaging input is incomplete."""


@dataclass(frozen=True, slots=True)
class FrozenBundleStats:
    root: Path
    executable: Path
    ttf_count: int
    font_license_count: int
    runtime_icon: Path
    files: int


def read_version(root: Path = REPO_ROOT) -> str:
    version_file = root / VERSION_FILE
    if not version_file.is_file():
        raise PackagingError(f"root VERSION file is missing: {version_file}")
    version = version_file.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise PackagingError(f"VERSION must be MAJOR.MINOR.PATCH, got {version!r}")
    return version


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sha256sum(path: Path, target_name: str | None = None) -> str:
    """Write a GNU-style checksum line for ``path`` and return the digest."""
    digest = sha256_file(path)
    name = target_name or path.name
    path.with_name(path.name + ".sha256").write_text(
        f"{digest}  {name}\n", encoding="ascii", newline="\n"
    )
    return digest


def copy_legal_payload(
    repo_root: Path,
    destination: Path,
    *,
    include_version: bool = True,
    include_offer: bool = True,
) -> list[Path]:
    """Copy the six root legal files plus VERSION/Qt offer into a package tree."""
    validate_legal_sources(repo_root)
    destination.mkdir(parents=True, exist_ok=True)
    names = list(LEGAL_ROOT_FILES)
    if include_version:
        names.append(VERSION_FILE)
    copied: list[Path] = []
    for name in names:
        target = destination / name
        shutil.copy2(repo_root / name, target)
        copied.append(target)
    if include_offer:
        target = destination / QT_LGPL_SOURCE_OFFER
        shutil.copy2(source_qt_offer(repo_root), target)
        copied.append(target)
    return copied


def validate_legal_sources(repo_root: Path) -> None:
    missing = [
        name
        for name in (*LEGAL_ROOT_FILES, VERSION_FILE)
        if not (repo_root / name).is_file()
    ]
    if missing:
        raise PackagingError(
            "missing required release legal files: " + ", ".join(missing)
        )
    source_qt_offer(repo_root)


def validate_legal_payload(
    root: Path,
    *,
    require_version: bool = True,
    require_offer: bool = True,
) -> None:
    required = list(LEGAL_ROOT_FILES)
    if require_version:
        required.append(VERSION_FILE)
    if require_offer:
        required.append(QT_LGPL_SOURCE_OFFER)
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        raise PackagingError(
            f"package payload missing legal files in {root}: " + ", ".join(missing)
        )


def source_qt_offer(repo_root: Path = REPO_ROOT) -> Path:
    """Return the tracked Qt LGPL source offer path."""
    candidate = repo_root / QT_LGPL_SOURCE_OFFER
    if candidate.is_file():
        return candidate
    raise PackagingError(
        "missing Qt LGPL source offer: " + QT_LGPL_SOURCE_OFFER
    )


def prepare_legal_staging(repo_root: Path, destination: Path) -> list[Path]:
    """Copy root legal files, VERSION and the tracked Qt offer to a staging root."""
    validate_legal_sources(repo_root)
    destination.mkdir(parents=True, exist_ok=True)
    names = [*LEGAL_ROOT_FILES, VERSION_FILE]
    copied: list[Path] = []
    for name in names:
        target = destination / name
        shutil.copy2(repo_root / name, target)
        copied.append(target)
    offer_target = destination / QT_LGPL_SOURCE_OFFER
    shutil.copy2(source_qt_offer(repo_root), offer_target)
    copied.append(offer_target)
    return copied


def validate_png_rgba(
    path: Path, expected_size: tuple[int, int] | None = None
) -> tuple[int, int]:
    """Validate PNG signature/IHDR and require 8-bit RGBA (color type 6)."""
    data = path.read_bytes()
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise PackagingError(f"not a PNG file: {path}")
    if data[12:16] != b"IHDR":
        raise PackagingError(f"PNG missing IHDR: {path}")
    width, height = struct.unpack(">II", data[16:24])
    bit_depth = data[24]
    color_type = data[25]
    if bit_depth != 8 or color_type != 6:
        raise PackagingError(
            f"PNG must be 8-bit RGBA (bit depth {bit_depth}, color type {color_type}): {path}"
        )
    if expected_size is not None and (width, height) != expected_size:
        raise PackagingError(
            f"PNG {path} has size {width}x{height}, expected "
            f"{expected_size[0]}x{expected_size[1]}"
        )
    return width, height


def font_stats(root: Path) -> tuple[int, int]:
    """Count bundled TTFs and font license text files under ``root``."""
    files = [path for path in root.rglob("*") if path.is_file()]
    ttf_count = sum(path.suffix.lower() == ".ttf" for path in files)
    license_count = sum(
        path.name.lower().endswith("license.txt")
        and any(part.lower() == "fonts" for part in path.relative_to(root).parts)
        for path in files
    )
    return ttf_count, license_count


def validate_fonts(root: Path) -> tuple[int, int]:
    ttf_count, license_count = font_stats(root)
    if ttf_count != EXPECTED_TTF_COUNT:
        raise PackagingError(
            f"expected {EXPECTED_TTF_COUNT} TTFs, found {ttf_count} under {root}"
        )
    if license_count != EXPECTED_FONT_LICENSE_COUNT:
        raise PackagingError(
            f"expected {EXPECTED_FONT_LICENSE_COUNT} font licenses, "
            f"found {license_count} under {root}"
        )
    return ttf_count, license_count


def _find_executable(root: Path, executable_name: str) -> Path:
    direct = root / executable_name
    if direct.is_file():
        return direct
    matches = [
        path
        for path in root.rglob(executable_name)
        if path.is_file()
    ]
    if len(matches) == 1:
        return matches[0]
    raise PackagingError(
        f"expected canonical executable {executable_name!r} under {root}"
    )


def _find_runtime_icon(root: Path) -> Path:
    candidates = [
        path
        for path in root.rglob("icon.png")
        if path.is_file()
        and PurePosixPath(path.relative_to(root).as_posix()).as_posix().endswith(
            "solidwriting/assets/icon.png"
        )
    ]
    if len(candidates) != 1:
        raise PackagingError(
            f"expected one runtime asset solidwriting/assets/icon.png under {root}, "
            f"found {len(candidates)}"
        )
    return candidates[0]


def validate_frozen_bundle(
    bundle: Path, *, executable_name: str = "SolidWriting.exe"
) -> FrozenBundleStats:
    if not bundle.is_dir():
        raise PackagingError(f"frozen bundle directory is missing: {bundle}")
    executable = _find_executable(bundle, executable_name)
    ttf_count, license_count = validate_fonts(bundle)
    runtime_icon = _find_runtime_icon(bundle)
    all_files = [path for path in bundle.rglob("*") if path.is_file()]
    assert_no_forbidden_paths(bundle)
    return FrozenBundleStats(
        root=bundle,
        executable=executable,
        ttf_count=ttf_count,
        font_license_count=license_count,
        runtime_icon=runtime_icon,
        files=len(all_files),
    )


def assert_no_forbidden_paths(root: Path) -> None:
    forbidden: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        rel_posix = rel.as_posix()
        if any(part.lower() in BANNED_PATH_PARTS for part in rel.parts):
            forbidden.append(rel_posix)
            continue
        lower = path.name.lower()
        if lower.endswith(SECRET_FILE_SUFFIXES) or lower == "id_rsa":
            forbidden.append(rel_posix)
    if forbidden:
        raise PackagingError(
            "forbidden files in package payload: " + ", ".join(sorted(forbidden)[:10])
        )


def copy_tree_contents(source: Path, destination: Path) -> None:
    """Copy all entries from ``source`` into an existing destination."""
    destination.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir():
        target = destination / entry.name
        if entry.is_dir():
            shutil.copytree(entry, target, dirs_exist_ok=True)
        else:
            shutil.copy2(entry, target)


def build_deterministic_zip(
    source_dir: Path, output_path: Path, *, include_root_dir: bool = True
) -> Path:
    """Create a reproducible ZIP (sorted, fixed timestamps, no extra metadata)."""
    if not source_dir.is_dir():
        raise PackagingError(f"zip source directory is missing: {source_dir}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(
        (path for path in source_dir.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(source_dir).as_posix(),
    )
    with zipfile.ZipFile(
        output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in files:
            rel = path.relative_to(source_dir).as_posix()
            arcname = (
                f"{source_dir.name}/{rel}" if include_root_dir else rel
            )
            info = zipfile.ZipInfo(arcname, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o644 & 0xFFFF) << 16
            info.create_system = 3
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    return output_path


def build_deterministic_tar_gz(
    source_dir: Path, output_path: Path, *, arcroot: str | None = None
) -> Path:
    """Create a reproducible tar.gz with fixed ownership and zero timestamps."""
    if not source_dir.is_dir():
        raise PackagingError(f"tar source directory is missing: {source_dir}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    root_name = arcroot or source_dir.name
    files = sorted(
        (path for path in source_dir.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(source_dir).as_posix(),
    )
    directories = sorted(
        (path for path in source_dir.rglob("*") if path.is_dir()),
        key=lambda path: path.relative_to(source_dir).as_posix(),
    )
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for directory in directories:
            rel = directory.relative_to(source_dir).as_posix()
            info = tarfile.TarInfo(f"{root_name}/{rel}")
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            archive.addfile(info)
        for path in files:
            rel = path.relative_to(source_dir).as_posix()
            payload = path.read_bytes()
            info = tarfile.TarInfo(f"{root_name}/{rel}")
            info.size = len(payload)
            executable = os.access(path, os.X_OK) or Path(rel).name == "SolidWriting"
            info.mode = 0o755 if executable else 0o644
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            archive.addfile(info, io.BytesIO(payload))
    raw_tar = buffer.getvalue()
    with output_path.open("wb") as raw_out:
        with gzip.GzipFile(
            filename="", mode="wb", fileobj=raw_out, mtime=0, compresslevel=9
        ) as gz:
            gz.write(raw_tar)
    return output_path


def iter_relative_files(root: Path) -> Iterable[Path]:
    return (path for path in sorted(root.rglob("*")) if path.is_file())
