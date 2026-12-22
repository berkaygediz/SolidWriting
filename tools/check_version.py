#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Validate the single-version-source contract (decision A16/A26/A43/A50).

``VERSION`` at the repository root is the only version source. This checker
verifies that packaging metadata, manifests, installers, scripts and the web
payload agree with it. It is read-only and never edits or signs files.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def read_version(root: Path = REPO_ROOT) -> str:
    version_file = root / "VERSION"
    if not version_file.is_file():
        raise ValueError("VERSION file is missing")
    value = version_file.read_text(encoding="utf-8").strip()
    if not SEMVER_RE.fullmatch(value):
        raise ValueError(f"VERSION must be MAJOR.MINOR.PATCH, got {value!r}")
    return value


def version_parts(version: str) -> tuple[int, int, int]:
    match = SEMVER_RE.fullmatch(version)
    if match is None:
        raise ValueError(f"invalid semantic version: {version!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def android_version_code(version: str, build: int = 0) -> int:
    major, minor, patch = version_parts(version)
    if build < 0 or build > 99:
        raise ValueError("Android build component must be in 0..99")
    return major * 1_000_000 + minor * 10_000 + patch * 100 + build


def derived_versions(version: str, build: int = 0) -> dict[str, Any]:
    return {
        "version": version,
        "tag": f"v{version}",
        "msix_version": f"{version}.0",
        "android_version_code": android_version_code(version, build),
        "android_version_name": version,
    }


def _text(root: Path, relative: str) -> str:
    path = root / relative
    if not path.is_file():
        raise ValueError(f"missing required file: {relative}")
    return path.read_text(encoding="utf-8")


def check_repository(root: Path = REPO_ROOT, tag: str | None = None) -> list[str]:
    errors: list[str] = []
    try:
        version = read_version(root)
    except ValueError as exc:
        return [str(exc)]

    if tag is not None and tag != f"v{version}":
        errors.append(f"tag {tag!r} does not match VERSION v{version}")

    try:
        pyproject = tomllib.loads(_text(root, "pyproject.toml"))
        project = pyproject.get("project", {})
        dynamic = project.get("dynamic", [])
        if "version" not in dynamic:
            errors.append("pyproject.toml [project] must declare dynamic = [\"version\"]")
        if "version" in project:
            errors.append("pyproject.toml [project] must not hard-code a static version")
        setup_text = _text(root, "setup.py")
        if "VERSION" not in setup_text or "version=" not in setup_text:
            errors.append("setup.py must read and pass version from root VERSION")
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        errors.append(f"pyproject/setup version source error: {exc}")

    try:
        manifest = ET.fromstring(_text(root, "packaging/desktop/windows/AppxManifest.xml"))
        ns = {"f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
        identity = manifest.find("f:Identity", ns)
        if identity is None:
            errors.append("AppxManifest.xml missing Identity")
        elif identity.attrib.get("Version") != f"{version}.0":
            errors.append(
                "AppxManifest.xml Identity Version must be "
                f"{version}.0, got {identity.attrib.get('Version')!r}"
            )
    except (ValueError, ET.ParseError) as exc:
        errors.append(f"AppxManifest.xml version check failed: {exc}")

    try:
        iss = _text(root, "packaging/desktop/windows/solidwriting.iss")
        match = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', iss)
        if match is None or match.group(1) != version:
            errors.append(
                "packaging/desktop/windows/solidwriting.iss MyAppVersion must be " + version
            )
        if (root / "packaging/desktop/solidwriting.iss").exists():
            errors.append("duplicate root packaging/desktop/solidwriting.iss must be removed")
    except ValueError as exc:
        errors.append(str(exc))

    try:
        plist = plistlib.loads((root / "packaging/desktop/macos/Info.plist").read_bytes())
        for key in ("CFBundleShortVersionString", "CFBundleVersion"):
            if plist.get(key) != version:
                errors.append(f"Info.plist {key} must be {version}, got {plist.get(key)!r}")
    except (OSError, ValueError, plistlib.InvalidFileException) as exc:
        errors.append(f"Info.plist version check failed: {exc}")

    try:
        deb = _text(root, "packaging/desktop/linux/build_deb.sh")
        if 'VERSION="$(tr -d' not in deb and "VERSION=$(tr -d" not in deb:
            errors.append("build_deb.sh must read VERSION from repository root")
        if "VERSION=\"1.0.0\"" in deb or "Version: 1.0.0" in deb:
            errors.append("build_deb.sh must not hard-code version 1.0.0")
    except ValueError as exc:
        errors.append(str(exc))

    try:
        appimage = _text(root, "packaging/desktop/linux/AppImageBuilder.yml")
        match = re.search(r"^\s{2}version:\s*(\S+)\s*$", appimage, re.MULTILINE)
        if match is None or match.group(1).strip("'\"") != version:
            errors.append("AppImageBuilder.yml version must be " + version)
    except ValueError as exc:
        errors.append(str(exc))

    try:
        metainfo_name = "packaging/desktop/linux/io.github.berkaygediz.solidwriting.metainfo.xml"
        meta = ET.fromstring(_text(root, metainfo_name))
        release = meta.find("releases/release")
        if release is None or release.attrib.get("version") != version:
            errors.append("Linux metainfo release version must be " + version)
    except (ValueError, ET.ParseError) as exc:
        errors.append(f"Linux metainfo version check failed: {exc}")

    try:
        wheel_builder = _text(root, "solidwriting-web/build_wheel.py")
        if "VERSION" not in wheel_builder or "read_text" not in wheel_builder:
            errors.append("solidwriting-web/build_wheel.py must derive version from root VERSION")
        worker = _text(root, "solidwriting-web/worker.js")
        if "cdn.jsdelivr.net" in worker or "https://cdn." in worker:
            errors.append("solidwriting-web/worker.js must not use a CDN Pyodide URL")
    except ValueError as exc:
        errors.append(str(exc))

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate packaging drift")
    parser.add_argument("--tag", default=None, help="release tag expected as vX.Y.Z")
    parser.add_argument("--build", type=int, default=0, help="Android build component (0..99)")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--json", action="store_true", help="print derived values as JSON")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    try:
        version = read_version(root)
        derived = derived_versions(version, args.build)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(derived, indent=2, sort_keys=True))
    else:
        print(
            f"VERSION={version} tag={derived['tag']} msix={derived['msix_version']} "
            f"android_versionCode={derived['android_version_code']}"
        )

    if args.check or args.tag is not None:
        errors = check_repository(root, args.tag)
        if errors:
            for error in errors:
                print(f"version drift: {error}", file=sys.stderr)
            return 1
        print("version drift check: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
