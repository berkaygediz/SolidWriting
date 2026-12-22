#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compile the unsigned 2.0.0 Inno Setup installer with a checked ISCC.

Inno Setup 7.2.0.0 is the release toolchain baseline (A35 non-Store lane is
unsigned). The script locates ISCC, verifies its version, validates the
frozen bundle/legal payload and invokes ISCC with the version from VERSION.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.packaging_common import (  # noqa: E402
    PackagingError,
    read_version,
    validate_frozen_bundle,
    validate_legal_payload,
)

INNO_SETUP_VERSION = "7.2.0.0"
MIN_INNO_SETUP_TUPLE = (7, 2, 0, 0)
CommandRunner = Callable[..., subprocess.CompletedProcess[str]]
_VERSION_RE = re.compile(r"\b(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?\b")


def normalize_version(text: str) -> tuple[int, int, int, int]:
    parts = [int(part) for part in text.strip().split(".")]
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


def parse_iscc_version(output: str) -> tuple[int, int, int, int] | None:
    """Extract the Inno Setup version from ISCC banner/version output."""
    stripped = output.strip()
    if re.fullmatch(
        r"\d+\.\d+(?:\.\d+){0,2}(?:[-+][0-9A-Za-z._-]+)?", stripped
    ):
        numeric = re.match(r"\d+\.\d+(?:\.\d+){0,2}", stripped)
        if numeric is not None:
            return normalize_version(numeric.group(0))
    match = re.search(
        r"Inno\s+Setup[^\d]{0,80}?(\d+\.\d+(?:\.\d+){0,2})",
        output,
        re.IGNORECASE,
    )
    if match:
        return normalize_version(match.group(1))
    # Some ISCC builds print only "ISCC 7.2.0.0" / banner without full label.
    for line in output.splitlines():
        lowered = line.lower()
        if "usage" in lowered or "options" in lowered or "myprogram" in lowered:
            continue
        version_match = re.search(
            r"(?:Inno\s+Setup|ISCC)[^\n]{0,80}?(\d+\.\d+(?:\.\d+){0,2})",
            line,
            re.IGNORECASE,
        )
        if version_match:
            return normalize_version(version_match.group(1))
    return None


def find_iscc(explicit: Path | str | None = None) -> Path:
    if explicit is not None:
        path = Path(explicit)
        if not path.is_file():
            raise PackagingError(f"ISCC executable not found: {path}")
        return path
    env_path = os.environ.get("ISCC_PATH")
    if env_path:
        path = Path(env_path)
        if not path.is_file():
            raise PackagingError(f"ISCC_PATH does not exist: {path}")
        return path
    for name in ("ISCC.exe", "iscc.exe", "iscc"):
        found = shutil.which(name)
        if found:
            return Path(found)
    candidates: list[Path] = []
    roots = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
    ]
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in (
            "Inno Setup 7/ISCC.exe",
            "Inno Setup 6/ISCC.exe",
            "Inno Setup */ISCC.exe",
        ):
            candidates.extend(root.glob(pattern))
    if candidates:
        # Prefer newer major version installs when both 6 and 7 exist.
        def sort_key(path: Path) -> tuple[int, str]:
            match = re.search(r"(\d+)", path.parent.name)
            return (int(match.group(1)) if match else 0, str(path))

        return max(candidates, key=sort_key)
    raise PackagingError(
        "ISCC.exe was not found; install Inno Setup "
        f"{INNO_SETUP_VERSION} or pass --iscc / ISCC_PATH"
    )


def read_iscc_version(
    iscc: Path,
    *,
    runner: CommandRunner | None = None,
) -> tuple[int, int, int, int]:
    execute = runner or subprocess.run
    outputs: list[str] = []
    for args in (
        [str(iscc), "--version"],
        [str(iscc), "/?"],
        [str(iscc)],
    ):
        completed = execute(
            args,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            check=False,
        )
        outputs.append((completed.stdout or "") + "\n" + (completed.stderr or ""))
        parsed = parse_iscc_version(outputs[-1])
        if parsed is not None:
            return parsed
    raise PackagingError(
        f"could not determine ISCC version from {iscc}; expected Inno Setup "
        f"{INNO_SETUP_VERSION}"
    )


def verify_iscc_version(
    iscc: Path,
    *,
    minimum: tuple[int, int, int, int] = MIN_INNO_SETUP_TUPLE,
    runner: CommandRunner | None = None,
) -> tuple[int, int, int, int]:
    version = read_iscc_version(iscc, runner=runner)
    if version < minimum:
        raise PackagingError(
            f"Inno Setup ISCC {'.'.join(map(str, version))} is older than required "
            f"{INNO_SETUP_VERSION}; install Inno Setup {INNO_SETUP_VERSION}"
        )
    return version


def compile_inno(
    *,
    repo_root: Path = REPO_ROOT,
    iss_path: Path | None = None,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    iscc: Path | str | None = None,
    runner: CommandRunner | None = None,
    version: str | None = None,
    verify_version: bool = True,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    iss_path = (
        iss_path
        or repo_root / "packaging" / "desktop" / "windows" / "solidwriting.iss"
    ).resolve()
    if not iss_path.is_file():
        raise PackagingError(f"Inno Setup script is missing: {iss_path}")
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    validate_frozen_bundle(bundle, executable_name="SolidWriting.exe")
    validate_legal_payload(bundle)
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    dist_dir.mkdir(parents=True, exist_ok=True)
    executable = find_iscc(iscc)
    if verify_version:
        verify_iscc_version(executable, runner=runner)
    command = [
        str(executable),
        f"/DMyAppVersion={version}",
        f"/DBundleDir={bundle}",
        f"/O{dist_dir}",
        str(iss_path),
    ]
    execute = runner or subprocess.run
    completed = execute(
        command,
        cwd=str(repo_root),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        raise PackagingError(
            f"ISCC failed ({completed.returncode}): {' '.join(command)}\n{output}"
        )
    expected = dist_dir / f"SolidWriting-Setup-{version}.exe"
    if not expected.is_file():
        raise PackagingError(
            f"ISCC reported success but did not create expected installer: {expected}"
        )
    if expected.read_bytes()[:2] != b"MZ":
        raise PackagingError(f"installer output is not a PE executable: {expected}")
    return expected


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iss", type=Path, default=None)
    parser.add_argument("--bundle", type=Path, default=None)
    parser.add_argument("--dist-dir", type=Path, default=None)
    parser.add_argument("--iscc", type=Path, default=None)
    parser.add_argument("--version", default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        output = compile_inno(
            iss_path=args.iss,
            bundle=args.bundle,
            dist_dir=args.dist_dir,
            iscc=args.iscc,
            version=args.version,
        )
    except (PackagingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
