#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage and archive the canonical Windows portable ZIP artifact (A35).

The script validates the PyInstaller one-folder bundle, stages the canonical
legal files/VERSION/Qt offer beside ``SolidWriting.exe`` and writes a
reproducible ZIP plus checksum. It fails when the bundle or assets are missing.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.packaging_common import (  # noqa: E402
    PackagingError,
    build_deterministic_zip,
    copy_tree_contents,
    prepare_legal_staging,
    read_version,
    validate_frozen_bundle,
    validate_legal_payload,
    write_sha256sum,
)


def build_portable_zip(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    version: str | None = None,
) -> Path:
    """Stage ``dist/SolidWriting-<version>-windows-x64-portable`` and ZIP it."""
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    validate_frozen_bundle(bundle, executable_name="SolidWriting.exe")
    stage_name = f"SolidWriting-{version}-windows-x64-portable"
    stage_dir = dist_dir / stage_name
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    copy_tree_contents(bundle, stage_dir)
    prepare_legal_staging(repo_root, stage_dir)
    validate_legal_payload(stage_dir)
    archive_path = dist_dir / f"{stage_name}.zip"
    build_deterministic_zip(stage_dir, archive_path, include_root_dir=True)
    write_sha256sum(archive_path)
    return archive_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=None)
    parser.add_argument("--dist-dir", type=Path, default=None)
    parser.add_argument("--version", default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        path = build_portable_zip(
            bundle=args.bundle,
            dist_dir=args.dist_dir,
            version=args.version,
        )
    except (PackagingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
