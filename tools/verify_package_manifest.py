# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Verify packaging manifests and release-shaped artifacts against 1.0 lanes."""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping
from pathlib import Path

try:
    from tools.store_identity import (
        PLACEHOLDER_VALUES,
        STORE_ENV_VARS,
        StoreIdentity,
        StoreIdentityError,
        placeholder_store_identity,
        read_environment_store_identity,
    )
except ImportError:  # pragma: no cover - direct script execution from tools/
    from store_identity import (  # type: ignore[no-redef]
        PLACEHOLDER_VALUES,
        STORE_ENV_VARS,
        StoreIdentity,
        StoreIdentityError,
        placeholder_store_identity,
        read_environment_store_identity,
    )

ROOT = Path(__file__).resolve().parents[1]

WINDOWS_NS = {
    "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
    "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
    "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
}
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"

EXPECTED_WINDOWS = {
    "name": PLACEHOLDER_VALUES["identity_name"],
    "publisher": PLACEHOLDER_VALUES["publisher"],
    "publisher_display_name": PLACEHOLDER_VALUES["publisher_display_name"],
    "package_family_name": PLACEHOLDER_VALUES["package_family_name"],
    "store_id": PLACEHOLDER_VALUES["store_id"],
}
EXPECTED_ANDROID_APP_ID = "io.github.berkaygediz.solidwriting"
ALLOWED_ANDROID_PERMISSIONS = {"android.permission.INTERNET"}
PROVEN_ASSOCIATIONS = {".docx", ".doc", ".docm", ".odt", ".ott", ".fodt", ".rtf", ".md", ".html"}
APK_REQUIRED_LEGAL = {
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
}
PNG_LOGO_SIZES = {
    "StoreLogo.png": (50, 50),
    "Square44x44Logo.png": (44, 44),
    "Square150x150Logo.png": (150, 150),
    "Wide310x150Logo.png": (310, 150),
    "Square310x310Logo.png": (310, 310),
}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def check(self, condition: bool, message: str) -> None:
        if not condition:
            self.errors.append(message)


def _png_size(path: Path) -> tuple[int, int] | None:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def _zip_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return [name.replace("\\", "/") for name in archive.namelist()]


def _version_code(version: str) -> int:
    parts = [int(part) for part in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    build = parts[3] if len(parts) > 3 else 0
    return parts[0] * 1_000_000 + parts[1] * 10_000 + parts[2] * 100 + build


def _resolve_verification_identity(
    report: Report,
    environ: Mapping[str, str] | None,
    *,
    require_release_identity: bool,
) -> StoreIdentity:
    source = os.environ if environ is None else environ
    try:
        env_identity = read_environment_store_identity(source)
    except StoreIdentityError as exc:
        report.errors.append(str(exc))
        env_identity = None
    if require_release_identity and env_identity is None:
        report.errors.append(
            "Store release identity is required; set "
            + ", ".join(STORE_ENV_VARS.values())
        )
    if require_release_identity and env_identity is not None and env_identity.is_placeholder():
        report.errors.append(
            "Store release identity must not use committed placeholder values"
        )
    return env_identity or placeholder_store_identity()


def verify_windows(
    root: Path,
    report: Report,
    environ: Mapping[str, str] | None = None,
    *,
    require_release_identity: bool = False,
) -> None:
    expected_identity = _resolve_verification_identity(
        report, environ, require_release_identity=require_release_identity
    )
    expected_manifest = expected_identity.as_dict()
    expected_name = expected_manifest["identity_name"]
    expected_publisher = expected_manifest["publisher"]
    expected_display = expected_manifest["publisher_display_name"]
    manifest = root / "packaging" / "desktop" / "windows" / "AppxManifest.xml"
    report.check(manifest.is_file(), f"missing {manifest}")
    if not manifest.is_file():
        return
    try:
        tree = ET.parse(manifest)
    except ET.ParseError as exc:
        report.errors.append(f"{manifest}: invalid XML: {exc}")
        return
    package = tree.getroot()
    identity = package.find("f:Identity", WINDOWS_NS)
    report.check(identity is not None, "AppxManifest missing Identity")
    if identity is not None:
        report.check(
            identity.attrib.get("Name") == expected_name,
            "AppxManifest Identity Name mismatch",
        )
        report.check(
            identity.attrib.get("Publisher") == expected_publisher,
            "AppxManifest Publisher mismatch",
        )
        report.check(
            identity.attrib.get("ProcessorArchitecture") == "x64",
            "AppxManifest must target x64",
        )
        version = identity.attrib.get("Version", "")
        report.check(
            re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version) is not None,
            "AppxManifest Version must be four-part",
        )
    props = package.find("f:Properties", WINDOWS_NS)
    report.check(props is not None, "AppxManifest missing Properties")
    if props is not None:
        display = props.findtext("f:PublisherDisplayName", "", WINDOWS_NS)
        report.check(
            display == expected_display,
            "AppxManifest PublisherDisplayName mismatch",
        )
        report.check(
            props.find("f:SupportUrl", WINDOWS_NS) is None
            and props.find("f:PrivacyPolicyUrl", WINDOWS_NS) is None,
            "AppxManifest Properties must not contain non-schema URL elements",
        )
        logo = props.findtext("f:Logo", "", WINDOWS_NS)
        if logo:
            logo_path = manifest.parent / logo.replace("\\", "/")
            report.check(logo_path.is_file(), f"missing MSIX asset {logo}")
    deps = package.find("f:Dependencies", WINDOWS_NS)
    device = deps.find("f:TargetDeviceFamily", WINDOWS_NS) if deps is not None else None
    report.check(device is not None, "AppxManifest missing TargetDeviceFamily")
    if device is not None:
        report.check(
            device.attrib.get("MinVersion") == "10.0.19041.0",
            "AppxManifest MinVersion mismatch",
        )
    resources = {
        item.attrib.get("Language", "")
        for item in package.findall("f:Resources/f:Resource", WINDOWS_NS)
    }
    report.check(
        {"en-US", "tr-TR"}.issubset(resources), "AppxManifest resources missing en-US/tr-TR"
    )
    caps = {
        item.attrib.get("Name", "")
        for item in package.findall("f:Capabilities/rescap:Capability", WINDOWS_NS)
    }
    report.check(caps == {"runFullTrust"}, f"unexpected MSIX capabilities: {sorted(caps)}")
    app = package.find("f:Applications/f:Application", WINDOWS_NS)
    report.check(app is not None, "AppxManifest missing Application")
    if app is not None:
        report.check(
            "EntryPoint" not in app.attrib,
            "MSIX win32App application must not declare EntryPoint",
        )
        report.check(
            app.attrib.get(f"{{{WINDOWS_NS['uap10']}}}TrustLevel") == "mediumIL",
            "MSIX TrustLevel must be mediumIL",
        )
        report.check(
            app.attrib.get(f"{{{WINDOWS_NS['uap10']}}}RuntimeBehavior") == "win32App",
            "MSIX RuntimeBehavior must be win32App",
        )
        exts = app.findall("f:Extensions/uap:Extension", WINDOWS_NS)
        file_types = {
            node.text or ""
            for ext in exts
            if ext.attrib.get("Category") == "windows.fileTypeAssociation"
            for node in ext.findall(".//uap:FileType", WINDOWS_NS)
        }
        report.check(
            PROVEN_ASSOCIATIONS.issubset(file_types),
            f"MSIX missing proven associations: {sorted(PROVEN_ASSOCIATIONS - file_types)}",
        )
        report.check(
            file_types <= PROVEN_ASSOCIATIONS,
            f"MSIX advertises unproven associations: {sorted(file_types - PROVEN_ASSOCIATIONS)}",
        )
        protocols = {
            node.attrib.get("Name", "")
            for ext in exts
            if ext.attrib.get("Category") == "windows.protocol"
            for node in ext.findall("uap:Protocol", WINDOWS_NS)
        }
        report.check("meshranium" in protocols, "MSIX missing meshranium protocol")
    visual = app.find("uap:VisualElements", WINDOWS_NS) if app is not None else None
    if visual is not None:
        for attr in ("Square150x150Logo", "Square44x44Logo"):
            rel = visual.attrib.get(attr, "")
            report.check(
                bool(rel) and (manifest.parent / rel.replace("\\", "/")).is_file(),
                f"missing MSIX visual asset {rel}",
            )
    default_tile = visual.find("uap:DefaultTile", WINDOWS_NS) if visual is not None else None
    if default_tile is not None:
        for attr in ("Wide310x150Logo", "Square310x310Logo"):
            rel = default_tile.attrib.get(attr, "")
            report.check(
                bool(rel) and (manifest.parent / rel.replace("\\", "/")).is_file(),
                f"missing MSIX tile asset {rel}",
            )
    assets_dir = manifest.parent / "Assets"
    for name, expected in PNG_LOGO_SIZES.items():
        path = assets_dir / name
        if path.is_file():
            size = _png_size(path)
            report.check(
                size == expected,
                f"{name}: expected PNG {expected[0]}x{expected[1]}, got {size}",
            )

    iss = manifest.parent / "solidwriting.iss"
    report.check(iss.is_file(), f"missing {iss}")
    if iss.is_file():
        text = iss.read_text(encoding="utf-8")
        configured_signtool = any(
            line.strip().startswith("SignTool")
            for line in text.splitlines()
            if not line.lstrip().startswith(";") and not line.lstrip().startswith("#")
        )
        report.check(
            not configured_signtool,
            "solidwriting.iss must stay unsigned for the 1.0 non-Store lane",
        )
        report.check(
            "LicenseFile={#RepoRoot}\\LICENSE" in text,
            "solidwriting.iss must ship LICENSE",
        )
        report.check(
            "InfoAfterFile={#RepoRoot}\\NOTICE" in text,
            "solidwriting.iss must ship NOTICE",
        )
        report.check(
            "meshranium" in text and "assocdocs" in text,
            "solidwriting.iss must gate protocol and file associations",
        )


def verify_android(root: Path, report: Report, apk: Path | None) -> None:
    version_file = root / "VERSION"
    version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else ""
    manifest = root / "packaging" / "android" / "AndroidManifest.xml"
    report.check(manifest.is_file(), f"missing {manifest}")
    if manifest.is_file():
        try:
            tree = ET.parse(manifest)
        except ET.ParseError as exc:
            report.errors.append(f"{manifest}: invalid XML: {exc}")
        else:
            android = tree.getroot()
            report.check(
                android.attrib.get("package") == EXPECTED_ANDROID_APP_ID,
                "Android package mismatch",
            )
            report.check(
                android.attrib.get(f"{ANDROID_NS}versionName") == version,
                "Android versionName does not match VERSION",
            )
            report.check(
                android.attrib.get(f"{ANDROID_NS}versionCode") == str(_version_code(version)),
                "Android versionCode formula mismatch",
            )
            sdk = android.find("uses-sdk")
            report.check(sdk is not None, "Android uses-sdk missing")
            if sdk is not None:
                report.check(
                    sdk.attrib.get(f"{ANDROID_NS}targetSdkVersion") == "36",
                    "Android targetSdkVersion must be 36",
                )
                report.check(
                    sdk.attrib.get(f"{ANDROID_NS}minSdkVersion") == "26",
                    "Android minSdkVersion must be 26",
                )
            permissions = {
                node.attrib.get(f"{ANDROID_NS}name", "")
                for node in android.findall("uses-permission")
            }
            unexpected = sorted(permissions - ALLOWED_ANDROID_PERMISSIONS)
            report.check(
                permissions <= ALLOWED_ANDROID_PERMISSIONS,
                f"unexpected Android permissions: {unexpected}",
            )
            report.check(
                "android.permission.INTERNET" in permissions,
                "Android INTERNET permission missing for opt-in Meshranium loopback",
            )
            application = android.find("application")
            report.check(application is not None, "Android application missing")
            if application is not None:
                report.check(
                    application.attrib.get(f"{ANDROID_NS}allowBackup") == "false",
                    "Android allowBackup must be false",
                )
                report.check(
                    bool(application.attrib.get(f"{ANDROID_NS}dataExtractionRules")),
                    "Android dataExtractionRules missing",
                )
                report.check(
                    application.attrib.get(f"{ANDROID_NS}debuggable") != "true",
                    "Android manifest must not be debuggable",
                )
                report.check(
                    application.attrib.get(f"{ANDROID_NS}testOnly") != "true",
                    "Android manifest must not be testOnly",
                )
            activity = android.find("application/activity")
            report.check(activity is not None, "Android activity missing")
            if activity is not None:
                report.check(
                    activity.attrib.get(f"{ANDROID_NS}exported") == "true",
                    "Android launcher activity must be exported",
                )
                schemes = {
                    node.attrib.get(f"{ANDROID_NS}scheme", "")
                    for node in activity.findall(".//data")
                }
                report.check("meshranium" in schemes, "Android meshranium scheme missing")
                actions = {
                    node.attrib.get(f"{ANDROID_NS}name", "")
                    for node in activity.findall(".//action")
                }
                report.check(
                    "android.intent.action.VIEW" in actions,
                    "Android VIEW intent filter missing",
                )
    if apk is not None:
        report.check(apk.is_file(), f"missing APK: {apk}")
        if apk.is_file():
            try:
                names = _zip_names(apk)
            except zipfile.BadZipFile as exc:
                report.errors.append(f"{apk}: invalid zip: {exc}")
            else:
                lower = {name.lower() for name in names}
                report.check(
                    any(name.endswith("assets/solidwriting_app.zip") for name in lower),
                    "APK missing SolidWriting Python payload",
                )
                report.check(
                    not any(name.endswith((".pyd", ".pyd")) for name in lower),
                    "APK must not contain Windows .pyd artifacts",
                )
                # Release APK must not be signed with the publicly known debug key.
                with zipfile.ZipFile(apk) as archive:
                    cert_names = [
                        name
                        for name in archive.namelist()
                        if name.upper().startswith("META-INF/")
                        and name.upper().endswith((".RSA", ".DSA", ".EC"))
                    ]
                    has_v2_block = b"APK Sig Block 42" in apk.read_bytes()
                    if not cert_names and not has_v2_block:
                        report.errors.append("APK is not signed (no certificate/signing block)")
                    for cert_name in cert_names:
                        cert_data = archive.read(cert_name)
                        report.check(
                            b"Android Debug" not in cert_data,
                            "APK appears signed with Android Debug certificate",
                        )


def verify_web(root: Path, report: Report) -> None:
    web = root / "solidwriting-web"
    headers = web / "_headers"
    report.check(headers.is_file(), f"missing {headers}")
    if headers.is_file():
        text = headers.read_text(encoding="utf-8")
        for token in (
            "Content-Security-Policy",
            "X-Content-Type-Options",
            "Referrer-Policy",
            "Permissions-Policy",
            "Strict-Transport-Security",
        ):
            report.check(token in text, f"_headers missing {token}")
        report.check(
            "unsafe-eval" not in text or "wasm-unsafe-eval" in text,
            "_headers should not allow general unsafe-eval",
        )
    worker = web / "worker.js"
    report.check(worker.is_file(), f"missing {worker}")
    if worker.is_file():
        text = worker.read_text(encoding="utf-8")
        report.check(
            "jsdelivr" not in text.lower() and "cdn." not in text.lower(),
            "worker.js must self-host Pyodide without CDN",
        )
        report.check(
            "pyodide" in text.lower(), "worker.js must load self-hosted Pyodide"
        )
    wrangler = root / "packaging" / "web" / "wrangler.toml"
    report.check(wrangler.is_file(), f"missing {wrangler}")
    if wrangler.is_file():
        data = tomllib.loads(wrangler.read_text(encoding="utf-8"))
        report.check(bool(data.get("name")), "wrangler.toml missing name")
        report.check(bool(data.get("assets")), "wrangler.toml missing assets directory")
    for required in ("index.html", "bridge.py", "build_wheel.py"):
        report.check((web / required).is_file(), f"missing solidwriting-web/{required}")


def verify_cross_platform(root: Path, report: Report) -> None:
    mac_plist = root / "packaging" / "desktop" / "macos" / "Info.plist"
    report.check(mac_plist.is_file(), f"missing {mac_plist}")
    if mac_plist.is_file():
        text = mac_plist.read_text(encoding="utf-8")
        report.check(
            EXPECTED_ANDROID_APP_ID in text, "macOS Info.plist bundle id mismatch"
        )
        report.check("12.0" in text, "macOS minimum system version missing")
    linux_desktop = (
        root
        / "packaging"
        / "desktop"
        / "linux"
        / "io.github.berkaygediz.solidwriting.desktop"
    )
    report.check(linux_desktop.is_file(), f"missing {linux_desktop}")
    if linux_desktop.is_file():
        text = linux_desktop.read_text(encoding="utf-8")
        report.check(
            "Exec=" in text and "solidwriting" in text.lower(),
            "Linux desktop entry missing Exec",
        )
        report.check(
            "MimeType=" in text,
            "Linux desktop entry missing document MIME types",
        )
    license_file = root / "LICENSE"
    report.check(license_file.is_file(), "missing root LICENSE")
    notice = root / "NOTICE"
    report.check(notice.is_file(), "missing root NOTICE")
    if notice.is_file():
        text = notice.read_text(encoding="utf-8")
        report.check(
            "Copyright 2026 Berkay Gediz and SolidWriting contributors" in text,
            "NOTICE copyright line mismatch",
        )
    for rel in (
        "THIRD_PARTY_NOTICES.md",
        "COPYING",
        "COPYING.LESSER",
        "LICENSE.PYTHON",
        "PRIVACY.md",
        "SECURITY.md",
        "SUPPORT.md",
        "ACCESSIBILITY.md",
        "CODE_OF_CONDUCT.md",
    ):
        report.check((root / rel).is_file(), f"missing required legal/public file {rel}")
    forbidden = re.compile(r"(BEGIN [A-Z ]*PRIVATE KEY|github_pat_[A-Za-z0-9_]+|AKIA[0-9A-Z]{16})")
    wrangler_rel = "packaging/web/wrangler.toml"
    wrangler_path = root / wrangler_rel
    if wrangler_path.is_file() and forbidden.search(wrangler_path.read_text(encoding="utf-8")):
        report.errors.append(f"{wrangler_rel}: contains secret-like material")


def run(
    root: Path,
    apk: Path | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    require_release_identity: bool = False,
) -> Report:
    report = Report()
    verify_windows(
        root,
        report,
        environ,
        require_release_identity=require_release_identity,
    )
    verify_android(root, report, apk)
    verify_web(root, report)
    verify_cross_platform(root, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--apk", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--require-store-identity",
        action="store_true",
        help="require real SOLIDWRITING_STORE_* environment values instead of placeholders",
    )
    args = parser.parse_args(argv)
    report = run(
        args.root,
        args.apk,
        require_release_identity=args.require_store_identity,
    )
    if args.json:
        print(json.dumps({"ok": not report.errors, "errors": report.errors}, indent=2))
    else:
        for error in report.errors:
            print(f"FAIL: {error}")
        if not report.errors:
            print("OK: packaging manifests and release contracts verified")
    return 0 if not report.errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
