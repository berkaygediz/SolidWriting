# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Packaging, Store templates, web and CI release-gate contract tests."""

from __future__ import annotations

import configparser
import plistlib
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

from tools.store_identity import PLACEHOLDER_VALUES

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ID = "io.github.berkaygediz.solidwriting"
LEGAL_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
)


def test_release_contract_msix_manifest_schema_and_gate_fields() -> None:
    manifest_path = REPO_ROOT / "packaging/desktop/windows/AppxManifest.xml"
    manifest_text = manifest_path.read_text(encoding="utf-8")
    root = ET.fromstring(manifest_text)
    ns = {
        "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
        "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
        "rescap": (
            "http://schemas.microsoft.com/appx/manifest/foundation/"
            "windows10/restrictedcapabilities"
        ),
    }
    identity = root.find("f:Identity", ns)
    assert identity is not None
    assert identity.attrib == {
        "Name": PLACEHOLDER_VALUES["identity_name"],
        "Publisher": PLACEHOLDER_VALUES["publisher"],
        "Version": "2.1.0.0",
        "ProcessorArchitecture": "x64",
    }
    assert root.findtext("f:Properties/f:DisplayName", namespaces=ns) == "SolidWriting"
    assert (
        root.findtext("f:Properties/f:PublisherDisplayName", namespaces=ns)
        == PLACEHOLDER_VALUES["publisher_display_name"]
    )
    assert root.findtext("f:Properties/f:Logo", namespaces=ns) == r"Assets\StoreLogo.png"
    properties = root.find("f:Properties", ns)
    assert properties is not None
    assert root.findtext("f:Properties/f:SupportUrl", namespaces=ns) is None
    assert root.findtext("f:Properties/f:PrivacyPolicyUrl", namespaces=ns) is None
    assert {child.tag.rsplit("}", 1)[-1] for child in properties} <= {
        "Framework",
        "DisplayName",
        "PublisherDisplayName",
        "Description",
        "Logo",
    }
    deps = root.find("f:Dependencies/f:TargetDeviceFamily", ns)
    assert deps is not None
    assert deps.attrib["Name"] == "Windows.Desktop"
    assert deps.attrib["MinVersion"] == "10.0.19041.0"
    assert deps.attrib["MaxVersionTested"] == "10.0.26100.0"
    resources = {
        element.attrib["Language"] for element in root.findall("f:Resources/f:Resource", ns)
    }
    assert resources == {"en-US", "tr-TR"}

    app = root.find("f:Applications/f:Application", ns)
    assert app is not None
    assert app.attrib["Executable"] == "SolidWriting.exe"
    assert "EntryPoint" not in app.attrib
    assert app.attrib[f"{{{ns['uap10']}}}TrustLevel"] == "mediumIL"
    assert app.attrib[f"{{{ns['uap10']}}}RuntimeBehavior"] == "win32App"
    visual = app.find("uap:VisualElements", ns)
    assert visual is not None
    assert visual.attrib["Square44x44Logo"] == r"Assets\Square44x44Logo.png"
    assert visual.attrib["Square150x150Logo"] == r"Assets\Square150x150Logo.png"
    assert "Wide310x150Logo" not in visual.attrib
    default_tile = visual.find("uap:DefaultTile", ns)
    assert default_tile is not None
    assert default_tile.attrib["Wide310x150Logo"] == r"Assets\Wide310x150Logo.png"
    assert default_tile.attrib["Square310x310Logo"] == r"Assets\Square310x310Logo.png"
    file_types = {
        element.text
        for element in app.findall(
            ".//uap:FileTypeAssociation/uap:SupportedFileTypes/uap:FileType", ns
        )
    }
    assert file_types == {".docx", ".doc", ".docm", ".odt", ".ott", ".fodt", ".rtf", ".md", ".html"}
    protocols = {
        element.attrib["Name"] for element in app.findall(".//uap:Protocol", ns)
    }
    assert protocols == {"meshranium"}
    caps = [element.attrib.get("Name") for element in root.findall(".//rescap:Capability", ns)]
    assert caps == ["runFullTrust"]
    assert not root.findall(".//uap:Capability", ns)
    parsed_text = ET.tostring(root, encoding="unicode")
    assert "uap:Extensions" not in parsed_text


def test_release_contract_installer_specs_single_canonical_and_gated() -> None:
    root_iss = REPO_ROOT / "packaging/desktop/solidwriting.iss"
    assert not root_iss.exists()
    iss_path = REPO_ROOT / "packaging/desktop/windows/solidwriting.iss"
    text = iss_path.read_text(encoding="utf-8")
    assert '#define MyAppVersion "2.1.0"' in text
    assert '#define MyAppPublisher "Berkay Gediz"' in text
    assert "LicenseFile={#RepoRoot}\\LICENSE" in text
    assert "InfoAfterFile={#RepoRoot}\\NOTICE" in text
    assert "ArchitecturesAllowed=x64compatible" in text
    assert "ArchitecturesInstallIn64BitMode=x64compatible" in text
    assert "CloseApplications=yes" in text
    assert "RestartApplications=no" in text
    assert "UninstallDisplayName=" in text
    assert "AppSupportURL=https://github.com/berkaygediz/solidwriting/issues" in text
    assert "VersionInfoVersion={#MyAppVersion}.0" in text
    assert "Copyright 2026 Berkay Gediz and SolidWriting contributors" in text
    assert "SignTool=" not in text
    assert "unsigned" in text.lower()

    for ext in (".docx", ".doc", ".docm", ".odt", ".ott", ".fodt", ".rtf", ".md", ".html"):
        assert f'Subkey: "Software\\Classes\\{ext}\\OpenWithProgids"' in text
    registry_lines = [
        line for line in text.splitlines() if line.startswith("Root: HKCU;")
    ]
    assert registry_lines
    for line in registry_lines:
        assert "Tasks: assocdocs" in line or "Tasks: meshranium" in line
    assert "Tasks: meshranium" in text
    assert "Flags: unchecked" in text

    spec = (REPO_ROOT / "packaging/desktop/windows/solidwriting.spec").read_text(
        encoding="utf-8"
    )
    assert "(ROOT / \"VERSION\")" in spec
    assert "solidwriting/assets/fonts" in spec
    assert "version=str(version_file)" in spec
    audit_source = (REPO_ROOT / "tools/native_package_audit.py").read_text(encoding="utf-8")
    assert "EXPECTED_TTF_COUNT = 29" in audit_source
    assert "EXPECTED_FONT_LICENSE_COUNT = 11" in audit_source


def test_release_contract_linux_and_macos_desktop_metadata() -> None:
    linux = REPO_ROOT / "packaging/desktop/linux"
    desktop_path = linux / f"{APP_ID}.desktop"
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(desktop_path.read_text(encoding="utf-8"))
    assert cp["Desktop Entry"]["Exec"] == "solidwriting %F"
    assert cp["Desktop Entry"]["Icon"] == APP_ID
    assert "x-scheme-handler/meshranium" in cp["Desktop Entry"]["MimeType"]
    desktop_lines = desktop_path.read_text(encoding="utf-8").splitlines()
    assert all(not line.startswith(" ") for line in desktop_lines)

    mime_root = ET.fromstring((linux / "solidwriting-mime.xml").read_text(encoding="utf-8"))
    ns = {"m": "http://www.freedesktop.org/standards/shared-mime-info"}
    mime_types = {el.attrib["type"] for el in mime_root.findall("m:mime-type", ns)}
    assert mime_types == {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
        "application/vnd.ms-word.document.macroEnabled.12",
        "application/vnd.oasis.opendocument.text",
        "application/vnd.oasis.opendocument.text-template",
        "application/vnd.oasis.opendocument.text-flat-xml",
        "application/rtf",
        "text/markdown",
        "text/html",
    }
    meta_root = ET.fromstring(
        (linux / f"{APP_ID}.metainfo.xml").read_text(encoding="utf-8")
    )
    assert meta_root.findtext("id") == APP_ID
    assert meta_root.findtext("launchable") == f"{APP_ID}.desktop"
    assert meta_root.findtext("url[@type='homepage']") == (
        "https://github.com/berkaygediz/SolidWriting"
    )
    assert meta_root.findtext("project_license") == "Apache-2.0"

    flatpak = (linux / f"{APP_ID}.yml").read_text(encoding="utf-8")
    assert flatpak.startswith(f"app-id: {APP_ID}\n")
    assert f"/app/share/applications/{APP_ID}.desktop" in flatpak
    assert f"/app/share/metainfo/{APP_ID}.metainfo.xml" in flatpak
    for legal in LEGAL_FILES:
        assert legal in flatpak
    assert not (linux / "org.solidwriting.SolidWriting.yml").exists()
    assert not (linux / "org.solidwriting.SolidWriting.metainfo.xml").exists()

    deb = (linux / "build_deb.sh").read_text(encoding="utf-8")
    assert 'VERSION="$(tr -d' in deb
    assert "Version: ${VERSION}" in deb
    assert "postinst" in deb and "prerm" in deb
    assert "Depends:" in deb
    assert "Maintainer: Berkay Gediz" in deb
    assert "SolidWriting Contributors" not in deb
    assert "/usr/share/doc/solidwriting" in deb
    copyright_text = (linux / "copyright").read_text(encoding="utf-8")
    assert "Copyright: 2026 Berkay Gediz and SolidWriting contributors" in copyright_text
    assert "Apache-2.0" in copyright_text
    register = (linux / "register_xdg_mime.sh").read_text(encoding="utf-8")
    assert f'DESKTOP_ID="{APP_ID}.desktop"' in register
    assert "application/vnd.oasis.opendocument.text-flat-xml" in register

    plist_path = REPO_ROOT / "packaging/desktop/macos/Info.plist"
    plist = plistlib.loads(plist_path.read_bytes())
    assert plist["CFBundleIdentifier"] == APP_ID
    assert plist["LSMinimumSystemVersion"] == "12.0"
    assert plist["LSApplicationCategoryType"] == "public.app-category.productivity"
    assert plist["NSHumanReadableCopyright"] == (
        "Copyright 2026 Berkay Gediz and SolidWriting contributors"
    )
    entitlements = plistlib.loads(
        (REPO_ROOT / "packaging/desktop/macos/entitlements.plist").read_bytes()
    )
    assert isinstance(entitlements, dict)
    assert "com.apple.security.app-sandbox" not in entitlements
    macos = (REPO_ROOT / "packaging/desktop/macos/build_macos_dmg.sh").read_text(
        encoding="utf-8"
    )
    assert 'VERSION="$(tr -d' in macos
    assert "--target-arch universal2" in macos
    assert "MACOSX_DEPLOYMENT_TARGET" in macos
    assert "notarytool submit" in macos
    assert "stapler staple" in macos
    assert "MACOS_SIGN_IDENTITY" in macos and "MACOS_NOTARY_PASSWORD" in macos
    for legal in LEGAL_FILES:
        assert legal in macos
    assert "BEGIN " not in macos and "PRIVATE KEY" not in macos


def test_release_contract_store_templates_and_legal_payload() -> None:
    """Root legal files exist and internal store drafts stay excluded from public tree."""
    for legal in LEGAL_FILES:
        assert (REPO_ROOT / legal).is_file()
    assert not (REPO_ROOT / "packaging/store").exists()


def _png_dimensions_and_validate(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path.name
    assert data[12:16] == b"IHDR", path.name
    width, height = struct.unpack(">II", data[16:24])
    offset = 8
    chunk_types: list[bytes] = []
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset : offset + 4])[0]
        chunk_type = data[offset + 4 : offset + 8]
        chunk_data = data[offset + 8 : offset + 8 + length]
        expected_crc = struct.unpack(
            ">I", data[offset + 8 + length : offset + 12 + length]
        )[0]
        assert (zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF) == expected_crc
        chunk_types.append(chunk_type)
        offset += 12 + length
        if chunk_type == b"IEND":
            break
    assert chunk_types and chunk_types[0] == b"IHDR"
    assert chunk_types[-1] == b"IEND"
    assert offset == len(data)
    return width, height


def test_release_contract_msix_logo_assets_exist_and_are_valid_pngs() -> None:
    manifest_path = REPO_ROOT / "packaging/desktop/windows/AppxManifest.xml"
    root = ET.fromstring(manifest_path.read_text(encoding="utf-8"))
    ns = {
        "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
    }
    logo_refs: set[str] = set()
    properties_logo = root.findtext("f:Properties/f:Logo", namespaces=ns)
    if properties_logo:
        logo_refs.add(properties_logo)
    for element in root.iter():
        for name, value in element.attrib.items():
            if name.rsplit("}", 1)[-1].endswith("Logo"):
                logo_refs.add(value)
    expected_logos = {
        r"Assets\StoreLogo.png": (50, 50),
        r"Assets\Square44x44Logo.png": (44, 44),
        r"Assets\Square150x150Logo.png": (150, 150),
        r"Assets\Wide310x150Logo.png": (310, 150),
        r"Assets\Square310x310Logo.png": (310, 310),
    }
    assert logo_refs == set(expected_logos)
    for rel, expected_size in expected_logos.items():
        asset_path = manifest_path.parent / rel.replace("\\", "/")
        assert asset_path.is_file(), rel
        assert asset_path.stat().st_size > 100
        assert _png_dimensions_and_validate(asset_path) == expected_size


def test_release_contract_packaging_icon_paths_exist_and_resolve() -> None:
    root = REPO_ROOT
    for rel in (
        "branding/icon.ico",
        "branding/icon.png",
        "branding/icon.svg",
        "solidwriting/assets/icon.png",
    ):
        assert (root / rel).is_file(), rel
    assert (root / "branding/icon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"

    iss_path = root / "packaging/desktop/windows/solidwriting.iss"
    iss_text = iss_path.read_text(encoding="utf-8")
    match = re.search(r"^SetupIconFile=(.+)$", iss_text, re.MULTILINE)
    assert match is not None
    raw_icon = match.group(1).strip().replace("{#RepoRoot}", r"..\..\..")
    resolved_iss_icon = (iss_path.parent / raw_icon.replace("\\", "/")).resolve()
    assert resolved_iss_icon == (root / "branding/icon.ico").resolve()
    assert resolved_iss_icon.is_file()

    spec_text = (root / "packaging/desktop/windows/solidwriting.spec").read_text(
        encoding="utf-8"
    )
    for token in (
        '"branding" / "icon.ico"',
        '"branding" / "icon.png"',
        '"branding" / "icon.svg"',
        '"assets" / "icon.png"',
    ):
        assert token in spec_text

    linux_dir = root / "packaging/desktop/linux"
    for script_name in (
        "build_deb.sh",
        "AppImageBuilder.yml",
        "io.github.berkaygediz.solidwriting.yml",
    ):
        script = (linux_dir / script_name).read_text(encoding="utf-8")
        assert "branding/icon.svg" in script, script_name
    ET.fromstring((root / "branding/icon.svg").read_text(encoding="utf-8"))
    desktop = (linux_dir / "io.github.berkaygediz.solidwriting.desktop").read_text(
        encoding="utf-8"
    )
    assert "Icon=io.github.berkaygediz.solidwriting" in desktop

    plist = plistlib.loads((root / "packaging/desktop/macos/Info.plist").read_bytes())
    icon_name = plist["CFBundleIconFile"]
    assert icon_name == "SolidWriting.icns"
    icns_path = root / "packaging/desktop/macos" / icon_name
    assert icns_path.is_file() and icns_path.stat().st_size > 1000
    assert icns_path.read_bytes()[:4] == b"icns"
    macos_script = (root / "packaging/desktop/macos/build_macos_dmg.sh").read_text(
        encoding="utf-8"
    )
    assert 'ICON_PNG="${REPO_ROOT}/branding/icon.png"' in macos_script
    assert 'ICNS_FALLBACK="${REPO_ROOT}/packaging/desktop/macos/SolidWriting.icns"' in (
        macos_script
    )

    web_icon = root / "solidwriting-web/icon.svg"
    assert web_icon.is_file()
    ET.fromstring(web_icon.read_text(encoding="utf-8"))
    index_html = (root / "solidwriting-web/index.html").read_text(encoding="utf-8")
    assert 'href="./icon.svg"' in index_html
    headers = (root / "solidwriting-web/_headers").read_text(encoding="utf-8")
    assert "Strict-Transport-Security: max-age=31536000; includeSubDomains" in headers


def test_release_contract_web_self_host_and_metadata() -> None:
    web = REPO_ROOT / "solidwriting-web"
    worker = (web / "worker.js").read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net" not in worker
    assert "pyodide.mjs" in worker
    assert "importScripts" not in worker
    assert "asset-manifest.json" in worker
    assert "fetchVerified" in worker
    assert "manifest.wheel" in worker
    app_js = (web / "src/app.js").read_text(encoding="utf-8")
    assert 'new Worker("worker.js", { type: "module" })' in app_js
    headers = (web / "_headers").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in headers
    assert "default-src 'self'" in headers
    assert "connect-src 'self'" in headers
    assert "Strict-Transport-Security: max-age=31536000; includeSubDomains" in headers
    assert "unsafe-eval" not in headers.replace("wasm-unsafe-eval", "")
    assert "https://cdn" not in headers
    vendor_readme = (web / "vendor/README.md").read_text(encoding="utf-8")
    assert "314.0.8" in vendor_readme and "SHA-256" in vendor_readme
    builder = (web / "build_wheel.py").read_text(encoding="utf-8")
    assert "solidwriting-web" in builder
    assert "VERSION" in builder
    assert "License-File:" in builder
    assert "ZIP_TIMESTAMP" in builder
    assert 'MIN_PYTHON_VERSION = "3.14"' in builder
    assert "Requires-Python: >={MIN_PYTHON_VERSION}" in builder
    assert "Pyodide" in builder and "314.0.8" in builder
    web_packaging = (REPO_ROOT / "packaging/web/README.md").read_text(encoding="utf-8")
    assert "https://github.com/berkaygediz/SolidWriting" in web_packaging
    assert "solidwriting-web" in web_packaging
    assert "wrangler.toml" in web_packaging
    wrangler = (REPO_ROOT / "packaging/web/wrangler.toml").read_text(encoding="utf-8")
    assert "assets" in wrangler


def test_release_contract_ci_and_release_workflows_sanity() -> None:
    workflows = REPO_ROOT / ".github/workflows"
    ci_path = workflows / "ci.yml"
    release_path = workflows / "release.yml"
    assert ci_path.is_file() and release_path.is_file()
    ci = ci_path.read_text(encoding="utf-8")
    release = release_path.read_text(encoding="utf-8")
    for text in (ci, release):
        assert "tools/check_version.py --check" in text
        assert "pytest" in text
        assert "AKIA" not in text
        assert "BEGIN " not in text and "PRIVATE KEY" not in text
    assert "${{ secrets." in release
    assert "${{ secrets." not in ci
    assert "pull_request:" in ci and "push:" in ci
    assert "python -m ruff check ." in ci
    assert "python -m mypy solidwriting" in ci
    assert "windows-latest" in ci and "ubuntu-latest" in ci
    assert "solidwriting-web/build_wheel.py" in ci
    assert "cmp dist/web-a/*.whl dist/web-b/*.whl" in ci

    assert '"v*.*.*"' in release
    assert "environment: release" in release
    assert "environment: cloudflare-production" in release
    assert "environment: microsoft-store" in release
    assert "CLOUDFLARE_API_TOKEN" in release and "CLOUDFLARE_ACCOUNT_ID" in release
    assert "dry guard" in release.lower()
    assert "ENABLE_LINUX_RELEASE" in release
    assert "ENABLE_MACOS_RELEASE" in release
    assert "ENABLE_ANDROID_RELEASE" in release
    assert "packaging/android/pdf_native/build_pdf_native_android.py" in release
    assert "--pdf-runtime required" in release
    assert "--pdf-native-dir dist/android-pdf-native" in release
    assert "--abis arm64-v8a,x86_64" in release
    assert "setup-java" in release
    assert 'gradle-version: "9.9.4"' in release
    assert 'python-version: "3.14.11"' in release
    for sdk_package in (
        "platforms;android-36",
        "build-tools;37.0.0",
        "ndk;30.0.16248370",
        "cmake;4.1.2",
    ):
        assert sdk_package in release
    for pin in (
        "Pillow==13.0.0",
        "uharfbuzz==0.57.0",
        "reportlab==5.1.3",
        "charset-normalizer==3.5.3",
        "fontTools==4.69.1",
        "pyinstaller==6.22.3",
    ):
        assert pin in release
    assert "ANDROID_KEYSTORE_BASE64" not in release
    assert "SHA256SUMS-android.txt" in release
    assert "android-debug-apk" in release
    assert "android-release-aab" not in release
    assert "armeabi-v7a" not in release
    compact_release = " ".join(release.split())
    assert "needs.verify.result == 'success'" in compact_release
    assert "needs.build-windows-unsigned.result == 'success'" in compact_release
    assert "needs.build-web-wheel.result == 'success'" in compact_release
    for guarded in ("build-linux", "build-macos", "build-android"):
        assert (
            f"(needs.{guarded}.result == 'success' || needs.{guarded}.result == 'skipped')"
            in compact_release
        )
    assert "ubuntu-24.04" in release
    assert "build-windows-unsigned" in release
    assert "Build unsigned Windows portable artifact" in release
    assert "sha256sum" in release or "SHA256SUMS" in release
    assert "git cat-file -t" in release and "git tag -v" in release
    assert "API_TOKEN" not in release.replace("CLOUDFLARE_API_TOKEN", "")
    assert "TWINE_PASSWORD" not in release
    assert "berkaygediz" + ".net" not in release

    try:
        import yaml
    except ImportError:  # pragma: no cover - optional local tooling
        yaml = None
    if yaml is not None:
        for path in (ci_path, release_path):
            parsed: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
            assert isinstance(parsed, dict)
            assert "jobs" in parsed
            assert isinstance(parsed["jobs"], dict)
            assert parsed["jobs"]
    # Workflow parser sanity fallback: every job has runs-on and steps.
    for text in (ci, release):
        assert text.count("runs-on:") >= 1
        assert text.count("steps:") >= 1
