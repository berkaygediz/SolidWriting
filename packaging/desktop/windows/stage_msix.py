#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage an MSIX layout from the canonical frozen Windows bundle (A2/A18/A32).

Tracked manifest values are placeholders only. Release identity values are
read from ``SOLIDWRITING_STORE_*`` environment variables (or explicit CLI build
inputs) and injected into the staging copy; missing or placeholder release
identity fails clearly and no secret value is written back into the repo.
"""

from __future__ import annotations

import argparse
import math
import shutil
import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.packaging_common import (  # noqa: E402
    PackagingError,
    assert_no_forbidden_paths,
    copy_tree_contents,
    prepare_legal_staging,
    read_version,
    validate_fonts,
    validate_frozen_bundle,
    validate_legal_payload,
    validate_png_rgba,
)
from tools.store_identity import (  # noqa: E402
    StoreIdentity,
    render_appx_manifest,
    resolve_store_identity,
)

WINDOWS_NS = {
    "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
    "rescap": (
        "http://schemas.microsoft.com/appx/manifest/foundation/"
        "windows10/restrictedcapabilities"
    ),
}
MSIX_LOGO_SIZES: dict[str, tuple[int, int]] = {
    "StoreLogo.png": (50, 50),
    "Square44x44Logo.png": (44, 44),
    "Square150x150Logo.png": (150, 150),
    "Wide310x150Logo.png": (310, 150),
    "Square310x310Logo.png": (310, 310),
}
SCALE_FACTORS: tuple[tuple[int, float], ...] = (
    (100, 1.0),
    (125, 1.25),
    (150, 1.5),
    (200, 2.0),
    (400, 4.0),
)
ALTFORM_TARGET_SIZES: tuple[int, ...] = (16, 24, 32, 44, 48, 256)


@dataclass(frozen=True, slots=True)
class StagedMsix:
    staging_dir: Path
    manifest: Path
    identity: StoreIdentity
    version: str


def _scaled_dimension(value: int, factor: float) -> int:
    return max(1, int(math.floor(value * factor + 0.5)))


def _resize_rgba(source: Path, target: Path, size: tuple[int, int]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as raw:
        image = raw.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    image.save(target, format="PNG", optimize=True, compress_level=9)


def generate_msix_assets(
    source_assets: Path, destination_assets: Path
) -> list[Path]:
    """Copy base logo PNGs and deterministically derive scale/altform variants."""
    if not source_assets.is_dir():
        raise PackagingError(f"MSIX source assets directory is missing: {source_assets}")
    destination_assets.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []
    for name, expected_size in MSIX_LOGO_SIZES.items():
        source = source_assets / name
        if not source.is_file():
            raise PackagingError(f"missing committed MSIX logo asset: {source}")
        validate_png_rgba(source, expected_size)
        target = destination_assets / name
        shutil.copy2(source, target)
        generated.append(target)
        stem = Path(name).stem
        width, height = expected_size
        for scale, factor in SCALE_FACTORS:
            size = (
                _scaled_dimension(width, factor),
                _scaled_dimension(height, factor),
            )
            if factor == 1.0:
                variant = destination_assets / f"{stem}.scale-{scale}.png"
                shutil.copy2(source, variant)
            else:
                variant = destination_assets / f"{stem}.scale-{scale}.png"
                _resize_rgba(source, variant, size)
            validate_png_rgba(variant, size)
            generated.append(variant)
        if width == height:
            target_size = f"targetsize-{width}"
        else:
            target_size = f"targetsize-{width}x{height}"
        unplated = destination_assets / f"{stem}.{target_size}_altform-unplated.png"
        shutil.copy2(source, unplated)
        validate_png_rgba(unplated, expected_size)
        generated.append(unplated)
    square44 = source_assets / "Square44x44Logo.png"
    for target_size in ALTFORM_TARGET_SIZES:
        size = (target_size, target_size)
        standard_target = (
            destination_assets
            / f"Square44x44Logo.targetsize-{target_size}.png"
        )
        _resize_rgba(square44, standard_target, size)
        validate_png_rgba(standard_target, size)
        generated.append(standard_target)
        unplated_target = (
            destination_assets
            / f"Square44x44Logo.altform-unplated_targetsize-{target_size}.png"
        )
        _resize_rgba(square44, unplated_target, size)
        validate_png_rgba(unplated_target, size)
        generated.append(unplated_target)
    for path in generated:
        validate_png_rgba(path)
    return generated


def manifest_logo_references(manifest_path: Path) -> set[str]:
    root = ET.parse(manifest_path).getroot()
    refs: set[str] = set()
    properties_logo = root.findtext("f:Properties/f:Logo", namespaces=WINDOWS_NS)
    if properties_logo:
        refs.add(properties_logo)
    for element in root.iter():
        for name, value in element.attrib.items():
            if name.rsplit("}", 1)[-1].endswith("Logo"):
                refs.add(value)
    return refs


def validate_manifest_assets(manifest_path: Path, staging_root: Path) -> None:
    refs = manifest_logo_references(manifest_path)
    if not refs:
        raise PackagingError(f"manifest declares no logo assets: {manifest_path}")
    for ref in refs:
        rel = ref.replace("\\", "/")
        asset = staging_root / rel
        if not asset.is_file():
            raise PackagingError(f"manifest logo asset missing from staging: {ref}")
        validate_png_rgba(asset)
    for base_name, expected_size in MSIX_LOGO_SIZES.items():
        asset = staging_root / "Assets" / base_name
        if not asset.is_file():
            raise PackagingError(f"required base MSIX asset missing: {asset}")
        validate_png_rgba(asset, expected_size)
        stem = Path(base_name).stem
        for scale, _factor in SCALE_FACTORS:
            variant = staging_root / "Assets" / f"{stem}.scale-{scale}.png"
            if not variant.is_file():
                raise PackagingError(f"required MSIX scale variant missing: {variant}")


def stage_msix(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    staging_dir: Path | None = None,
    identity: StoreIdentity | None = None,
    version: str | None = None,
    environ: Mapping[str, str] | None = None,
    overrides: Mapping[str, str] | None = None,
) -> StagedMsix:
    """Stage the complete MSIX layout without packing it."""
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    staging_dir = (
        staging_dir or repo_root / "build" / "msix" / "staging"
    ).resolve()
    if identity is None:
        identity = resolve_store_identity(
            environ, overrides=overrides, require_release=True
        )
    else:
        identity.validate(require_release=True)
    validate_frozen_bundle(bundle, executable_name="SolidWriting.exe")
    if staging_dir == repo_root or staging_dir in repo_root.parents:
        raise PackagingError(f"unsafe MSIX staging directory: {staging_dir}")
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)
    copy_tree_contents(bundle, staging_dir)
    prepare_legal_staging(repo_root, staging_dir)
    validate_legal_payload(staging_dir)

    template_path = (
        repo_root / "packaging" / "desktop" / "windows" / "AppxManifest.xml"
    )
    if not template_path.is_file():
        raise PackagingError(f"missing AppxManifest template: {template_path}")
    rendered = render_appx_manifest(
        template_path.read_text(encoding="utf-8"),
        version=version,
        identity=identity,
    )
    manifest_path = staging_dir / "AppxManifest.xml"
    manifest_path.write_text(rendered, encoding="utf-8", newline="\n")
    ET.parse(manifest_path)

    generate_msix_assets(
        repo_root / "packaging" / "desktop" / "windows" / "Assets",
        staging_dir / "Assets",
    )
    validate_manifest_assets(manifest_path, staging_dir)
    validate_fonts(staging_dir)
    assert_no_forbidden_paths(staging_dir)
    for required in (
        "SolidWriting.exe",
        "VERSION",
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY_NOTICES.md",
        "COPYING",
        "COPYING.LESSER",
        "LICENSE.PYTHON",
        "QT_LGPL_SOURCE_OFFER.md",
    ):
        if not (staging_dir / required).is_file():
            raise PackagingError(f"MSIX staging missing required file: {required}")
    if (staging_dir / "VERSION").read_text(encoding="utf-8").strip() != version:
        raise PackagingError("MSIX staging VERSION does not match root VERSION")
    return StagedMsix(
        staging_dir=staging_dir,
        manifest=manifest_path,
        identity=identity,
        version=version,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=None)
    parser.add_argument("--staging-dir", type=Path, default=None)
    parser.add_argument("--version", default=None)
    parser.add_argument("--identity-name", default=None)
    parser.add_argument("--publisher", default=None)
    parser.add_argument("--publisher-display-name", default=None)
    parser.add_argument("--package-family-name", default=None)
    parser.add_argument("--store-id", default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    overrides = {
        "identity_name": args.identity_name or "",
        "publisher": args.publisher or "",
        "publisher_display_name": args.publisher_display_name or "",
        "package_family_name": args.package_family_name or "",
        "store_id": args.store_id or "",
    }
    try:
        staged = stage_msix(
            bundle=args.bundle,
            staging_dir=args.staging_dir,
            version=args.version,
            overrides=overrides if any(overrides.values()) else None,
        )
    except (PackagingError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(staged.staging_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
