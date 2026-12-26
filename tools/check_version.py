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
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_URL_RE = re.compile(r"https?://[^\s\"'<>`]+", re.IGNORECASE)


def _has_forbidden_cdn_url(text: str) -> bool:
    for raw_url in _URL_RE.findall(text):
        host = (urlparse(raw_url).hostname or "").lower()
        if host == "cdn.jsdelivr.net" or host.startswith("cdn."):
            return True
    return False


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
        "tag": version,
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

    if tag is not None and tag != version:
        errors.append(f"tag {tag!r} does not match VERSION {version}")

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
        nsi = _text(root, "packaging/desktop/windows/solidwriting.nsi")
        match = re.search(r'!define\s+MyAppVersion\s+"([^"]+)"', nsi)
        if match is None or match.group(1) != version:
            errors.append(
                "packaging/desktop/windows/solidwriting.nsi MyAppVersion must be " + version
            )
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
        appdir_part = appimage.split("\nAppDir:\n", 1)[-1].split("\nAppImage:\n", 1)[0]
        appimage_part = appimage.split("\nAppImage:\n", 1)[-1]
        match = re.search(r"^\s+version:\s*(\S+)\s*$", appdir_part, re.MULTILINE)
        if match is None or match.group(1).strip("'\"") != version:
            errors.append("AppImageBuilder.yml AppDir.app_info.version must be " + version)
        expected_file = f"SolidWriting-{version}-x86_64.AppImage"
        file_match = re.search(r"^\s+file_name:\s*(\S+)\s*$", appimage_part, re.MULTILINE)
        if file_match is None or file_match.group(1).strip("'\"") != expected_file:
            errors.append(f"AppImageBuilder.yml file_name must be {expected_file}")
    except ValueError as exc:
        errors.append(str(exc))

    try:
        snap = _text(root, "packaging/desktop/linux/snapcraft.yaml")
        snap_match = re.search(r'^version:\s*["\']?([^"\'\s]+)["\']?\s*$', snap, re.MULTILINE)
        if snap_match is None or snap_match.group(1) != version:
            errors.append("snapcraft.yaml version must be " + version)
    except ValueError as exc:
        errors.append(str(exc))

    try:
        rpm_spec = _text(root, "packaging/desktop/linux/solidwriting.spec")
        rpm_match = re.search(
            r"%global\s+solidwriting_version\s+(\S+)\s*\}", rpm_spec
        )
        if rpm_match is None or rpm_match.group(1) != version:
            errors.append(
                "packaging/desktop/linux/solidwriting.spec solidwriting_version must be "
                + version
            )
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
        if _has_forbidden_cdn_url(worker):
            errors.append("solidwriting-web/worker.js must not use a CDN Pyodide URL")
        expected_wheel = f"solidwriting_web-{version}-py3-none-any.whl"
        wheel_match = re.search(
            r'const\s+EXPECTED_WHEEL_BASENAME\s*=\s*"([^"]+)"', worker
        )
        if wheel_match is None or wheel_match.group(1) != expected_wheel:
            errors.append(
                "solidwriting-web/worker.js EXPECTED_WHEEL_BASENAME must be "
                + expected_wheel
            )
    except ValueError as exc:
        errors.append(str(exc))

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate packaging drift")
    parser.add_argument("--tag", default=None, help="release tag expected as X.Y.Z")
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
