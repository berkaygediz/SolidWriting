#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage, pack with MakeAppx and validate the Windows MSIX artifact.

The script never fabricates an MSIX. It requires Windows SDK ``MakeAppx.exe``
for packing, then validates the real package's ``AppxManifest.xml``, logo
assets/scale variants, legal/font payload, ``[Content_Types].xml`` and
``AppxBlockMap.xml`` hashes.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.packaging_common import (  # noqa: E402
    BANNED_PATH_PARTS,
    EXPECTED_FONT_LICENSE_COUNT,
    EXPECTED_TTF_COUNT,
    LEGAL_ROOT_FILES,
    QT_LGPL_SOURCE_OFFER,
    SECRET_FILE_SUFFIXES,
    PackagingError,
    read_version,
    sha256_file,
    write_sha256sum,
)
from tools.store_identity import StoreIdentity, resolve_store_identity  # noqa: E402

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))
from stage_msix import (  # noqa: E402
    MSIX_LOGO_SIZES,
    SCALE_FACTORS,
    stage_msix,
)

BLOCK_MAP_NS = "http://schemas.microsoft.com/appx/2010/blockmap"
CONTENT_TYPES_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
BLOCK_SIZE = 64 * 1024
CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def find_makeappx(explicit: Path | str | None = None) -> Path:
    """Locate MakeAppx.exe (explicit path, env override, PATH or Windows Kits)."""
    if explicit is not None:
        path = Path(explicit)
        if not path.is_file():
            raise PackagingError(f"MakeAppx executable not found: {path}")
        return path
    env_path = os.environ.get("MAKEAPPX_PATH")
    if env_path:
        path = Path(env_path)
        if not path.is_file():
            raise PackagingError(f"MAKEAPPX_PATH does not exist: {path}")
        return path
    for name in ("MakeAppx.exe", "makeappx.exe", "makeappx"):
        found = shutil.which(name)
        if found:
            return Path(found)
    candidates: list[Path] = []
    for root in (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Windows Kits"
        / "10"
        / "bin",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Windows Kits"
        / "10"
        / "bin",
    ):
        if root.is_dir():
            candidates.extend(root.glob("*/x64/makeappx.exe"))
    if candidates:
        return max(candidates, key=lambda path: path.parent.parent.name)
    raise PackagingError(
        "MakeAppx.exe was not found; install Windows SDK or pass --makeappx / MAKEAPPX_PATH"
    )


def _validate_png_bytes(name: str, data: bytes) -> tuple[int, int]:
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise PackagingError(f"{name}: not a valid PNG")
    width, height = struct.unpack(">II", data[16:24])
    bit_depth, color_type = data[24], data[25]
    if bit_depth != 8 or color_type != 6:
        raise PackagingError(
            f"{name}: PNG must be 8-bit RGBA, got depth={bit_depth} type={color_type}"
        )
    return width, height


def _validate_content_types(data: bytes, names: set[str]) -> None:
    root = ET.fromstring(data)
    if _local_name(root.tag) != "Types":
        raise PackagingError("[Content_Types].xml root must be Types")
    defaults: dict[str, str] = {}
    overrides: dict[str, str] = {}
    for child in root:
        local = _local_name(child.tag)
        if local == "Default":
            extension = child.attrib.get("Extension", "").lower().lstrip(".")
            if extension:
                defaults[extension] = child.attrib.get("ContentType", "")
        elif local == "Override":
            part = child.attrib.get("PartName", "").lstrip("/").lower()
            if part:
                overrides[part] = child.attrib.get("ContentType", "")
    if not defaults and not overrides:
        raise PackagingError("[Content_Types].xml declares no defaults or overrides")
    missing: list[str] = []
    for name in sorted(names):
        if name in {"[Content_Types].xml"}:
            continue
        lower = name.lower()
        extension = PurePosixPath(lower).suffix.lstrip(".")
        if lower in overrides:
            continue
        if extension and extension in defaults:
            continue
        # Extensionless files must be explicitly overridden.
        missing.append(name)
    if missing:
        raise PackagingError(
            "[Content_Types].xml does not cover package entries: "
            + ", ".join(missing[:8])
        )
    if "/appxmanifest.xml" not in overrides and "xml" not in defaults:
        raise PackagingError("[Content_Types].xml must declare AppxManifest.xml")
    if "/appxblockmap.xml" not in overrides and "xml" not in defaults:
        raise PackagingError("[Content_Types].xml must cover AppxBlockMap.xml")


def _validate_block_map(data: bytes, files: Mapping[str, bytes]) -> None:
    root = ET.fromstring(data)
    if _local_name(root.tag) != "BlockMap":
        raise PackagingError("AppxBlockMap.xml root must be BlockMap")
    entries: dict[str, ET.Element] = {}
    for child in root:
        if _local_name(child.tag) != "File":
            continue
        name = child.attrib.get("Name", "")
        if not name:
            raise PackagingError("AppxBlockMap.xml File entry missing Name")
        normalized = name.replace("\\", "/")
        if normalized in entries:
            raise PackagingError(f"AppxBlockMap.xml duplicate File entry: {normalized}")
        entries[normalized] = child
    excluded = {"AppxBlockMap.xml", "[Content_Types].xml", "AppxSignature.p7x"}
    expected = set(files) - excluded
    missing = sorted(expected - set(entries))
    extra = sorted(set(entries) - expected)
    if missing:
        raise PackagingError(
            "AppxBlockMap.xml is missing package files: " + ", ".join(missing[:8])
        )
    if extra:
        raise PackagingError(
            "AppxBlockMap.xml references absent files: " + ", ".join(extra[:8])
        )
    for name, element in entries.items():
        payload = files[name]
        try:
            declared_size = int(element.attrib["Size"])
        except (KeyError, ValueError) as exc:
            raise PackagingError(f"AppxBlockMap.xml {name}: invalid Size") from exc
        if declared_size != len(payload):
            raise PackagingError(
                f"AppxBlockMap.xml {name}: Size {declared_size} != {len(payload)}"
            )
        blocks = [child for child in element if _local_name(child.tag) == "Block"]
        if declared_size == 0:
            if blocks:
                raise PackagingError(
                    f"AppxBlockMap.xml {name}: empty file must not declare blocks"
                )
            continue
        if not blocks:
            raise PackagingError(f"AppxBlockMap.xml {name}: missing Block entries")
        block_size = 65536
        expected_blocks = (len(payload) + block_size - 1) // block_size
        if len(blocks) != expected_blocks:
            raise PackagingError(
                f"AppxBlockMap.xml {name}: expected {expected_blocks} blocks, "
                f"found {len(blocks)}"
            )
        for index, block in enumerate(blocks):
            digest = block.attrib.get("Hash")
            if not digest:
                raise PackagingError(
                    f"AppxBlockMap.xml {name}: block {index} missing Hash"
                )
            raw_block_size = block.attrib.get("Size")
            if raw_block_size is not None:
                try:
                    parsed_block_size = int(raw_block_size)
                except ValueError as exc:
                    raise PackagingError(
                        f"AppxBlockMap.xml {name}: block {index} invalid Size"
                    ) from exc
                if parsed_block_size < 0:
                    raise PackagingError(
                        f"AppxBlockMap.xml {name}: block {index} invalid Size"
                    )
            start = index * block_size
            chunk = payload[start : start + block_size]
            expected_hash = base64.b64encode(hashlib.sha256(chunk).digest()).decode(
                "ascii"
            )
            if digest != expected_hash:
                raise PackagingError(
                    f"AppxBlockMap.xml {name}: block {index} hash mismatch"
                )


def validate_msix_artifact(path: Path) -> dict[str, Any]:
    """Validate a real MakeAppx-produced MSIX container."""
    if not path.is_file():
        raise PackagingError(f"MSIX artifact is missing: {path}")
    try:
        with zipfile.ZipFile(path) as archive:
            raw_files = {
                info.filename: archive.read(info.filename)
                for info in archive.infolist()
                if not info.is_dir()
            }
    except zipfile.BadZipFile as exc:
        raise PackagingError(f"MSIX is not a valid ZIP/OPC container: {path}") from exc
    names = {name.replace("\\", "/") for name in raw_files}
    if len(names) != len(raw_files):
        raise PackagingError("MSIX contains duplicate path names")
    files = {name.replace("\\", "/"): data for name, data in raw_files.items()}
    for name in names:
        parts = PurePosixPath(name).parts
        if any(part.lower() in BANNED_PATH_PARTS for part in parts):
            raise PackagingError(f"MSIX contains forbidden path: {name}")
        if name.lower().endswith(SECRET_FILE_SUFFIXES):
            raise PackagingError(f"MSIX contains certificate/key material: {name}")
    for required in (
        "AppxManifest.xml",
        "[Content_Types].xml",
        "AppxBlockMap.xml",
        "SolidWriting.exe",
        "VERSION",
        QT_LGPL_SOURCE_OFFER,
        *LEGAL_ROOT_FILES,
    ):
        if required not in names:
            raise PackagingError(f"MSIX missing required entry: {required}")
    try:
        manifest = ET.fromstring(files["AppxManifest.xml"])
    except ET.ParseError as exc:
        raise PackagingError(f"MSIX AppxManifest.xml is invalid: {exc}") from exc
    ns = {
        "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
        "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
        "rescap": (
            "http://schemas.microsoft.com/appx/manifest/foundation/"
            "windows10/restrictedcapabilities"
        ),
    }
    identity = manifest.find("f:Identity", ns)
    if identity is None:
        raise PackagingError("MSIX AppxManifest missing Identity")
    if identity.attrib.get("ProcessorArchitecture") != "x64":
        raise PackagingError("MSIX must target x64")
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", identity.attrib.get("Version", "")):
        raise PackagingError("MSIX Identity Version must be four-part")
    for attr in ("Name", "Publisher"):
        if not identity.attrib.get(attr):
            raise PackagingError(f"MSIX Identity missing {attr}")
    display = manifest.findtext("f:Properties/f:PublisherDisplayName", namespaces=ns)
    if not display:
        raise PackagingError("MSIX PublisherDisplayName missing")
    app = manifest.find("f:Applications/f:Application", ns)
    if app is None:
        raise PackagingError("MSIX Application element missing")
    if "EntryPoint" in app.attrib:
        raise PackagingError("MSIX win32App Application must not declare EntryPoint")
    if app.attrib.get(f"{{{ns['uap10']}}}TrustLevel") != "mediumIL":
        raise PackagingError("MSIX TrustLevel must be mediumIL")
    if app.attrib.get(f"{{{ns['uap10']}}}RuntimeBehavior") != "win32App":
        raise PackagingError("MSIX RuntimeBehavior must be win32App")
    file_types = {
        node.text or ""
        for node in manifest.findall(
            ".//uap:FileTypeAssociation/uap:SupportedFileTypes/uap:FileType", ns
        )
    }
    if file_types != {".docx", ".doc", ".docm", ".odt", ".ott", ".fodt", ".rtf", ".md", ".html"}:
        raise PackagingError(f"MSIX file associations mismatch: {sorted(file_types)}")
    capabilities = {
        node.attrib.get("Name")
        for node in manifest.findall(".//rescap:Capability", ns)
    }
    if capabilities != {"runFullTrust"}:
        raise PackagingError(f"MSIX capabilities mismatch: {sorted(capabilities)}")

    logo_refs: set[str] = set()
    properties_logo = manifest.findtext("f:Properties/f:Logo", namespaces=ns)
    if properties_logo:
        logo_refs.add(properties_logo)
    for element in manifest.iter():
        for key, value in element.attrib.items():
            if key.rsplit("}", 1)[-1].endswith("Logo"):
                logo_refs.add(value)
    for ref in logo_refs:
        rel = ref.replace("\\", "/")
        if rel not in files:
            raise PackagingError(f"MSIX manifest logo asset missing: {ref}")
        width, height = _validate_png_bytes(rel, files[rel])
        base = next(
            (size for name, size in MSIX_LOGO_SIZES.items() if name == Path(rel).name),
            None,
        )
        if base is not None and (width, height) != base:
            raise PackagingError(
                f"MSIX base asset {rel}: expected {base}, got {(width, height)}"
            )
    assets = {
        name[len("Assets/") :]
        for name in names
        if name.startswith("Assets/")
    }
    for base_name in MSIX_LOGO_SIZES:
        if base_name not in assets:
            raise PackagingError(f"MSIX Assets missing {base_name}")
        stem = Path(base_name).stem
        for scale, _factor in SCALE_FACTORS:
            variant = f"{stem}.scale-{scale}.png"
            if variant not in assets:
                raise PackagingError(f"MSIX Assets missing {variant}")
        if not any(item.startswith(f"{stem}.") and "altform-unplated" in item for item in assets):
            raise PackagingError(f"MSIX Assets missing altform-unplated variants for {stem}")
    for asset in sorted(assets):
        if asset.endswith(".png"):
            _validate_png_bytes(f"Assets/{asset}", files[f"Assets/{asset}"])

    ttf_count = sum(name.lower().endswith(".ttf") for name in names)
    license_count = sum(
        name.lower().endswith("license.txt")
        and any(part.lower() == "fonts" for part in PurePosixPath(name).parts)
        for name in names
    )
    if ttf_count != EXPECTED_TTF_COUNT:
        raise PackagingError(f"MSIX expected {EXPECTED_TTF_COUNT} TTFs, found {ttf_count}")
    if license_count != EXPECTED_FONT_LICENSE_COUNT:
        raise PackagingError(
            f"MSIX expected {EXPECTED_FONT_LICENSE_COUNT} font licenses, "
            f"found {license_count}"
        )
    runtime_icons = [
        name
        for name in names
        if name.endswith("solidwriting/assets/icon.png")
    ]
    if len(runtime_icons) != 1:
        raise PackagingError(
            f"MSIX expected exactly one runtime asset icon, found {len(runtime_icons)}"
        )
    _validate_png_bytes(runtime_icons[0], files[runtime_icons[0]])
    version_text = files["VERSION"].decode("utf-8", errors="replace").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version_text):
        raise PackagingError("MSIX VERSION entry is invalid")
    if identity.attrib.get("Version") != f"{version_text}.0":
        raise PackagingError("MSIX manifest Version does not match VERSION")

    _validate_content_types(files["[Content_Types].xml"], names)
    _validate_block_map(files["AppxBlockMap.xml"], files)
    return {
        "path": str(path),
        "files": len(names),
        "ttf_count": ttf_count,
        "font_license_count": license_count,
        "sha256": sha256_file(path),
    }


def run_checked(
    command: list[str],
    *,
    cwd: Path | None = None,
    runner: CommandRunner | None = None,
) -> subprocess.CompletedProcess[str]:
    execute = runner or subprocess.run
    completed = execute(
        command,
        cwd=str(cwd) if cwd is not None else None,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        raise PackagingError(
            f"command failed ({completed.returncode}): {' '.join(command)}\n{output}"
        )
    return completed


def pack_msix(
    staging_dir: Path,
    output_path: Path,
    *,
    makeappx: Path | None = None,
    runner: CommandRunner | None = None,
    cwd: Path | None = None,
) -> dict[str, Any]:
    """Invoke MakeAppx on a staged layout and validate the real output."""
    staging_dir = staging_dir.resolve()
    if not (staging_dir / "AppxManifest.xml").is_file():
        raise PackagingError(
            f"MSIX staging directory is incomplete (no AppxManifest.xml): {staging_dir}"
        )
    executable = find_makeappx(makeappx)
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()
    command = [
        str(executable),
        "pack",
        "/d",
        str(staging_dir),
        "/p",
        str(output_path),
        "/o",
    ]
    run_checked(command, cwd=cwd or staging_dir.parent, runner=runner)
    if not output_path.is_file():
        raise PackagingError(
            f"MakeAppx reported success but did not create {output_path}"
        )
    report = validate_msix_artifact(output_path)
    return {**report, "command": command}


def build_msix(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    staging_dir: Path | None = None,
    dist_dir: Path | None = None,
    output: Path | None = None,
    makeappx: Path | str | None = None,
    runner: CommandRunner | None = None,
    environ: Mapping[str, str] | None = None,
    overrides: Mapping[str, str] | None = None,
    version: str | None = None,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    identity: StoreIdentity = resolve_store_identity(
        environ, overrides=overrides, require_release=True
    )
    staged = stage_msix(
        repo_root=repo_root,
        bundle=bundle,
        staging_dir=staging_dir,
        identity=identity,
        version=version,
    )
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    output_path = (
        output or dist_dir / f"SolidWriting-{version}-windows-x64.msix"
    ).resolve()
    pack_msix(
        staged.staging_dir,
        output_path,
        makeappx=Path(makeappx) if isinstance(makeappx, str) else makeappx,
        runner=runner,
        cwd=repo_root,
    )
    write_sha256sum(output_path)
    return output_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=None)
    parser.add_argument("--staging-dir", type=Path, default=None)
    parser.add_argument("--dist-dir", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--makeappx", type=Path, default=None)
    parser.add_argument("--identity-name", default=None)
    parser.add_argument("--publisher", default=None)
    parser.add_argument("--publisher-display-name", default=None)
    parser.add_argument("--package-family-name", default=None)
    parser.add_argument("--store-id", default=None)
    parser.add_argument(
        "--stage-only",
        action="store_true",
        help="stage and validate layout without requiring MakeAppx",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    overrides = {
        key: value
        for key, value in {
            "identity_name": args.identity_name,
            "publisher": args.publisher,
            "publisher_display_name": args.publisher_display_name,
            "package_family_name": args.package_family_name,
            "store_id": args.store_id,
        }.items()
        if value
    }
    try:
        version = read_version(REPO_ROOT)
        if args.stage_only:
            identity = resolve_store_identity(
                overrides=overrides or None, require_release=True
            )
            staged = stage_msix(
                bundle=args.bundle,
                staging_dir=args.staging_dir,
                version=version,
                identity=identity,
            )
            print(staged.staging_dir)
            return 0
        output = build_msix(
            bundle=args.bundle,
            staging_dir=args.staging_dir,
            dist_dir=args.dist_dir,
            output=args.output,
            makeappx=args.makeappx,
            overrides=overrides or None,
            version=version,
        )
    except (PackagingError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
