# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Automated desktop packaging spec, manifest, single-instance, and FileOpenEvent tests."""

from __future__ import annotations

import ast
import configparser
import os
import plistlib
import subprocess
import sys
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from PySide6.QtGui import QFileOpenEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from solidwriting.ui.single_instance import FileOpenEventFilter, SingleInstanceGuard
from tools.native_package_audit import LEGAL_ROOT_FILES
from tools.store_identity import PLACEHOLDER_VALUES

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_desktop_packaging_specs_parse_and_declare_associations() -> None:
    root_version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert root_version == "2.4.0"
    app_id = "io.github.berkaygediz.solidwriting"
    version = root_version

    # Branding icons (raster +ico + scalable vector SVG)
    svg_path = REPO_ROOT / "branding" / "icon.svg"
    assert svg_path.is_file()
    assert (REPO_ROOT / "branding" / "icon.ico").is_file()
    assert (REPO_ROOT / "branding" / "icon.png").is_file()
    assert (REPO_ROOT / "solidwriting" / "assets" / "icon.png").is_file()
    ET.fromstring(svg_path.read_text(encoding="utf-8"))

    # Canonical Windows NSIS installer script & MSIX manifest
    nsi_path = REPO_ROOT / "packaging" / "desktop" / "windows" / "solidwriting.nsi"
    assert nsi_path.is_file()
    nsi_text = nsi_path.read_text(encoding="utf-8")
    for ext in (".docx", ".doc", ".docm", ".odt", ".ott", ".fodt", ".rtf", ".md", ".html"):
        assert ext in nsi_text
    assert "meshranium" in nsi_text
    assert f'!define MyAppVersion "{version}"' in nsi_text
    assert 'MUI_PAGE_LICENSE "${RepoRoot}\\LICENSE"' in nsi_text
    assert "RunningX64" in nsi_text
    assert "SignTool" not in nsi_text
    assert '!define MyAppPublisher "Berkay Gediz"' in nsi_text

    appx_path = REPO_ROOT / "packaging" / "desktop" / "windows" / "AppxManifest.xml"
    appx_root = ET.fromstring(appx_path.read_text(encoding="utf-8"))
    ns = {
        "f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
        "uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
        "rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
    }
    identity = appx_root.find("f:Identity", ns)
    assert identity is not None
    assert identity.attrib["Name"] == PLACEHOLDER_VALUES["identity_name"]
    assert identity.attrib["Publisher"] == PLACEHOLDER_VALUES["publisher"]
    assert identity.attrib["Version"] == f"{version}.0"
    assert identity.attrib["ProcessorArchitecture"] == "x64"
    publisher_display_name = appx_root.findtext(
        "f:Properties/f:PublisherDisplayName", namespaces=ns
    )
    assert publisher_display_name == PLACEHOLDER_VALUES["publisher_display_name"]
    languages = {
        element.attrib["Language"]
        for element in appx_root.findall("f:Resources/f:Resource", ns)
    }
    assert languages == {"en-US", "tr-TR"}
    app = appx_root.find("f:Applications/f:Application", ns)
    assert app is not None
    assert "EntryPoint" not in app.attrib
    assert app.attrib[f"{{{ns['uap10']}}}TrustLevel"] == "mediumIL"
    assert app.attrib[f"{{{ns['uap10']}}}RuntimeBehavior"] == "win32App"
    file_types = {
        element.text
        for element in appx_root.findall(
            ".//uap:FileTypeAssociation/uap:SupportedFileTypes/uap:FileType", ns
        )
    }
    assert file_types == {".docx", ".doc", ".docm", ".odt", ".ott", ".fodt", ".rtf", ".md", ".html"}
    protocols = {
        element.attrib["Name"]
        for element in appx_root.findall(".//uap:Protocol", ns)
    }
    assert protocols == {"meshranium"}
    capabilities = [
        element.attrib.get("Name")
        for element in appx_root.findall(".//rescap:Capability", ns)
    ]
    assert capabilities == ["runFullTrust"]

    # macOS Info.plist & DMG script
    plist_path = REPO_ROOT / "packaging" / "desktop" / "macos" / "Info.plist"
    plist_data = plistlib.loads(plist_path.read_bytes())
    assert plist_data["CFBundleIdentifier"] == app_id
    assert plist_data["CFBundleShortVersionString"] == version
    assert plist_data["CFBundleVersion"] == version
    assert plist_data["LSMinimumSystemVersion"] == "12.0"
    assert plist_data["NSHumanReadableCopyright"] == (
        "Copyright 2026 Berkay Gediz and SolidWriting contributors"
    )
    assert plist_data["NSHighResolutionCapable"] is True
    doc_exts = {
        ext
        for entry in plist_data["CFBundleDocumentTypes"]
        for ext in entry["CFBundleTypeExtensions"]
    }
    assert doc_exts == {"docx", "docm", "odt", "ott", "fodt", "rtf", "md", "html", "doc"}
    url_schemes = {
        scheme
        for entry in plist_data["CFBundleURLTypes"]
        for scheme in entry["CFBundleURLSchemes"]
    }
    assert "meshranium" in url_schemes
    assert (REPO_ROOT / "packaging" / "desktop" / "macos" / "build_macos_dmg.sh").is_file()
    assert (REPO_ROOT / "packaging" / "desktop" / "macos" / "entitlements.plist").is_file()

    # Linux .desktop, shared MIME XML, AppStream metainfo, AppImage, deb, Flatpak, xdg-mime
    desktop_path = (
        REPO_ROOT / "packaging" / "desktop" / "linux" / f"{app_id}.desktop"
    )
    assert desktop_path.is_file()
    assert not (REPO_ROOT / "packaging" / "desktop" / "solidwriting.desktop").exists()
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(desktop_path.read_text(encoding="utf-8"))
    assert cp["Desktop Entry"]["Icon"] == app_id
    mime_types = cp["Desktop Entry"]["MimeType"]
    for expected_mime in (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
        "application/vnd.ms-word.document.macroEnabled.12",
        "application/vnd.oasis.opendocument.text",
        "application/vnd.oasis.opendocument.text-template",
        "application/vnd.oasis.opendocument.text-flat-xml",
        "application/rtf",
        "text/markdown",
        "text/html",
        "x-scheme-handler/meshranium",
    ):
        assert expected_mime in mime_types

    mime_xml = REPO_ROOT / "packaging" / "desktop" / "linux" / "solidwriting-mime.xml"
    mime_root = ET.fromstring(mime_xml.read_text(encoding="utf-8"))
    mime_ns = {"m": "http://www.freedesktop.org/standards/shared-mime-info"}
    mime_names = {
        element.attrib["type"] for element in mime_root.findall("m:mime-type", mime_ns)
    }
    assert "application/vnd.oasis.opendocument.text-template" in mime_names
    assert "application/vnd.oasis.opendocument.text-flat-xml" in mime_names
    assert "application/vnd.ms-word.document.macroEnabled.12" in mime_names
    assert "application/rtf" in mime_names
    assert "text/markdown" in mime_names
    assert "text/html" in mime_names

    metainfo_xml = (
        REPO_ROOT / "packaging" / "desktop" / "linux" / f"{app_id}.metainfo.xml"
    )
    meta_root = ET.fromstring(metainfo_xml.read_text(encoding="utf-8"))
    assert meta_root.findtext("id") == app_id
    assert meta_root.findtext("launchable") == f"{app_id}.desktop"
    assert meta_root.findtext("project_license") == "Apache-2.0"
    release = meta_root.find("releases/release")
    assert release is not None and release.attrib["version"] == version
    assert not (
        REPO_ROOT / "packaging" / "desktop" / "linux" / "org.solidwriting.SolidWriting.metainfo.xml"
    ).exists()

    for linux_file in (
        "AppImageBuilder.yml",
        "build_deb.sh",
        "build_appimage.py",
        "build_rpm.py",
        "solidwriting.spec",
        "build_snap.py",
        "snapcraft.yaml",
        "build_flatpak.py",
        "build_tar_gz.py",
        "build_linux_packages.sh",
        f"{app_id}.yml",
        "register_xdg_mime.sh",
    ):
        assert (REPO_ROOT / "packaging" / "desktop" / "linux" / linux_file).is_file()
    appimage = (REPO_ROOT / "packaging" / "desktop" / "linux" / "AppImageBuilder.yml").read_text(
        encoding="utf-8"
    )
    assert f"id: {app_id}" in appimage
    assert f"version: {version}" in appimage
    flatpak = (REPO_ROOT / "packaging" / "desktop" / "linux" / f"{app_id}.yml").read_text(
        encoding="utf-8"
    )
    assert f"app-id: {app_id}" in flatpak
    deb = (REPO_ROOT / "packaging" / "desktop" / "linux" / "build_deb.sh").read_text(
        encoding="utf-8"
    )
    assert "VERSION" in deb and "LICENSE.PYTHON" in deb


def test_windows_pyinstaller_spec_compiles_and_references_existing_assets() -> None:
    spec_path = REPO_ROOT / "packaging" / "desktop" / "windows" / "solidwriting.spec"
    source = spec_path.read_text(encoding="utf-8")
    ast.parse(source, filename=str(spec_path))

    assert (REPO_ROOT / "run_solidwriting.py").is_file()
    fonts_dir = REPO_ROOT / "solidwriting" / "assets" / "fonts"
    assert fonts_dir.is_dir()
    assert len(list(fonts_dir.glob("*.ttf"))) == 42
    assert len(list(fonts_dir.glob("*-LICENSE.txt"))) == 15
    assert "solidwriting/assets/fonts" in source
    assert "VERSION" in source
    assert "QT_LGPL_SOURCE_OFFER.md" in source
    for legal_name in LEGAL_ROOT_FILES:
        assert legal_name in source
        assert (REPO_ROOT / legal_name).is_file()


def test_single_instance_guard_forwards_paths_and_handles_activation(qapp: QApplication) -> None:
    if os.environ.get("SOLIDWRITING_SINGLE_INSTANCE_CHILD") != "1":
        env = dict(os.environ, SOLIDWRITING_SINGLE_INSTANCE_CHILD="1")
        node = f"{__file__}::test_single_instance_guard_forwards_paths_and_handles_activation"
        result = subprocess.run(
            [sys.executable, "-m", "pytest", node],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return

    key = f"solidwriting.test.single.{uuid.uuid4().hex}"
    received: list[Path] = []
    activated: list[bool] = []
    primary = SingleInstanceGuard(
        key,
        on_open_file=received.append,
        on_activate=lambda: activated.append(True),
    )
    forwarded: list[bool] = []
    done = threading.Event()
    sample_path = REPO_ROOT / "tools" / "fixtures" / "docx" / "00_real_word_basic.docx"

    def _client() -> None:
        sec = SingleInstanceGuard(key)
        try:
            forwarded.append(sec.try_forward([sample_path], connect_timeout_ms=2000))
        finally:
            done.set()

    try:
        assert primary.listen() is True
        worker = threading.Thread(target=_client, daemon=True)
        worker.start()

        deadline = time.monotonic() + 5.0
        while (not done.is_set() or not received) and time.monotonic() < deadline:
            QTest.qWait(10)
        worker.join(timeout=2.0)

        assert forwarded == [True]
        assert activated == [True]
        assert received == [sample_path]
    finally:
        primary.close()


def test_file_open_event_filter_dispatches_qfileopenevent(qapp: QApplication) -> None:
    opened: list[Path] = []
    flt = FileOpenEventFilter(opened.append)
    ev: Any = QFileOpenEvent("sample_open.docx")
    assert flt.eventFilter(qapp, ev) is True
    assert opened == [Path("sample_open.docx")]


def test_linux_rpm_flatpak_and_appimage_portable_packaging_contracts() -> None:
    linux = REPO_ROOT / "packaging" / "desktop" / "linux"
    rpm_spec = (linux / "solidwriting.spec").read_text(encoding="utf-8")
    assert "AutoReqProv:    no" in rpm_spec
    assert "%global _build_id_links none" in rpm_spec
    assert "libglvnd-glx" in rpm_spec and "libglvnd-egl" in rpm_spec
    assert "%post" in rpm_spec and "%postun" in rpm_spec

    flatpak = (linux / "io.github.berkaygediz.solidwriting.yml").read_text(encoding="utf-8")
    assert "runtime: org.freedesktop.Platform" in flatpak
    assert "runtime-version: '25.08'" in flatpak
    assert "sdk: org.freedesktop.Sdk" in flatpak
    assert "org.kde.Platform" not in flatpak

    appimage = (linux / "AppImageBuilder.yml").read_text(encoding="utf-8")
    assert "cp -a dist/SolidWriting/. AppDir/usr/bin/" in appimage
