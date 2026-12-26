# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Android release contract: PDF staging, legal payload, manifest/Gradle/signing."""

from __future__ import annotations

import importlib.util
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def _load_builder() -> Any:
    script_path = (
        REPO_ROOT / "packaging" / "android" / "windows_native" / "build_windows_native_apk.py"
    )
    spec = importlib.util.spec_from_file_location("sw_android_builder_test", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _elf_header(machine: int, *, elf_class: int = 2) -> bytes:
    header = bytearray(20)
    header[:4] = b"\x7fELF"
    header[4] = elf_class
    header[5] = 1
    header[6] = 1
    header[18:20] = int(machine).to_bytes(2, "little")
    return bytes(header)


def _elf64_with_load_alignment(machine: int, align: int) -> bytes:
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2
    header[5] = 1
    header[6] = 1
    header[18:20] = int(machine).to_bytes(2, "little")
    header[32:40] = (64).to_bytes(8, "little")
    header[54:56] = (56).to_bytes(2, "little")
    header[56:58] = (1).to_bytes(2, "little")
    program = bytearray(56)
    program[0:4] = (1).to_bytes(4, "little")  # PT_LOAD
    program[4:8] = (4).to_bytes(4, "little")  # PF_R
    program[48:56] = int(align).to_bytes(8, "little")
    return bytes(header + program)


def _fake_pyjnius_wheel(
    path: Path,
    abi: str,
    *,
    align: int = 0x4000,
    machine: int | None = None,
    include_pure: bool = True,
) -> Path:
    suffix = "aarch64" if abi == "arm64-v8a" else "x86_64"
    elf_machine = machine if machine is not None else (183 if abi == "arm64-v8a" else 62)
    with zipfile.ZipFile(path, "w") as zf:
        if include_pure:
            for name in (
                "jnius/__init__.py",
                "jnius/env.py",
                "jnius/reflect.py",
                "jnius/signatures.py",
                "jnius_config/__init__.py",
                "jnius_config/env.py",
            ):
                zf.writestr(name, "# pure python\n")
        zf.writestr(
            f"jnius/jnius.cpython-314-{suffix}-linux-android.so",
            _elf64_with_load_alignment(elf_machine, align),
        )
        zf.writestr("pyjnius-1.9.0.dist-info/METADATA", "Name: pyjnius\nVersion: 1.9.0\n")
        zf.writestr("setup_sdist.py", "raise SystemExit\n")
    return path


def _fake_site_packages(tmp_path: Path) -> Path:
    site = tmp_path / "site-packages"
    files = {
        "reportlab/__init__.py": "__version__ = '5.1.0'\n",
        "reportlab/pdfgen/canvas.py": "class Canvas: pass\n",
        "reportlab/pdfbase/pdfdoc.py": "class PDFDocument: pass\n",
        "reportlab/fonts/Vera.ttf": "unused-font-data",
        "reportlab/graphics/testshapes.py": "raise SystemExit\n",
        "reportlab/graphics/testdrawings.py": "raise SystemExit\n",
        "charset_normalizer/__init__.py": "from .api import from_bytes\n",
        "charset_normalizer/api.py": "def from_bytes(data): return data\n",
        "charset_normalizer/md.cp314-win_amd64.pyd": "windows-only",
        "PIL/__init__.py": "__version__ = '13.0.0'\n",
        "PIL/Image.py": "from . import _imaging\n",
        "PIL/WebPImagePlugin.py": "from . import _webp\n",
        "PIL/_imaging.cp314-win_amd64.pyd": "windows-only",
        "PIL/_imaging.pyi": "class ImagingCore: ...\n",
        "uharfbuzz/__init__.py": "from ._harfbuzz import *\n",
        "uharfbuzz/_version.py": "version = '0.57.0'\n",
        "uharfbuzz/_harfbuzz.cp311-win_amd64.pyd": "windows-only",
        "fontTools/__init__.py": "__version__ = '4.68.0'\n",
        "reportlab-5.1.0.dist-info/METADATA": "Name: reportlab\nVersion: 5.1.0\n",
        "pillow-13.0.0.dist-info/METADATA": "Name: pillow\nVersion: 13.0.0\n",
        "uharfbuzz-0.57.0.dist-info/METADATA": "Name: uharfbuzz\nVersion: 0.57.0\n",
        "charset_normalizer-3.5.2.dist-info/METADATA": (
            "Name: charset-normalizer\nVersion: 3.5.2\n"
        ),
        "fonttools-4.68.0.dist-info/METADATA": "Name: fonttools\nVersion: 4.68.0\n",
    }
    for rel, content in files.items():
        path = site / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return site


def _native_pdf_dir(tmp_path: Path, abi_machine: int = 183) -> Path:
    root = tmp_path / "native"
    imaging = root / "PIL" / "_imaging.so"
    webp = root / "PIL" / "_webp.so"
    harfbuzz = root / "uharfbuzz" / "_harfbuzz.so"
    for path in (imaging, webp, harfbuzz):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_elf_header(abi_machine) + b"\0" * 64)
    return root


def test_android_pdf_runtime_staging_required_auto_disabled_and_archive(
    tmp_path: Path,
) -> None:
    mod = _load_builder()
    site = _fake_site_packages(tmp_path)

    with pytest.raises(mod.MissingAndroidNativeArtifact) as excinfo:
        mod.stage_pdf_runtime(
            site, "arm64-v8a", mode="required", cache_dir=tmp_path / "cache"
        )
    message = str(excinfo.value)
    assert "PIL._imaging" in message
    assert "PIL._webp" in message
    assert "uharfbuzz._harfbuzz" in message
    assert "--pdf-runtime disabled" in message
    assert "pillow-<version>-*android*arm64_v8a*.whl" in message

    auto = mod.stage_pdf_runtime(
        site, "arm64-v8a", mode="auto", cache_dir=tmp_path / "cache"
    )
    assert auto.enabled is False
    assert "missing" in (auto.reason or "").lower()
    assert auto.pure_files == ()

    disabled = mod.stage_pdf_runtime(site, "arm64-v8a", mode="disabled")
    assert disabled.enabled is False
    assert "disabled" in (disabled.reason or "").lower()

    native = _native_pdf_dir(tmp_path)
    stage = mod.stage_pdf_runtime(
        site, "arm64-v8a", mode="required", native_dir=native
    )
    assert stage.enabled is True
    arcs = {arc for arc, _path in stage.pure_files}
    assert "reportlab/__init__.py" in arcs
    assert "reportlab/pdfgen/canvas.py" in arcs
    assert "charset_normalizer/api.py" in arcs
    assert "PIL/Image.py" in arcs
    assert "PIL/WebPImagePlugin.py" in arcs
    assert "uharfbuzz/__init__.py" in arcs
    assert "reportlab/fonts/Vera.ttf" not in arcs
    assert "reportlab/graphics/testshapes.py" not in arcs
    assert "reportlab/graphics/testdrawings.py" not in arcs
    assert not any(a.endswith((".pyd", ".so", ".pyi")) for a in arcs)
    assert {module for module, _path in stage.native_modules} == {
        "PIL._imaging",
        "PIL._webp",
        "uharfbuzz._harfbuzz",
    }
    assert stage.versions["reportlab"] == "5.1.0"
    assert stage.versions["Pillow"] == "13.0.0"
    assert stage.versions["uharfbuzz"] == "0.57.0"
    assert stage.versions["charset-normalizer"] == "3.5.2"

    with zipfile.ZipFile(tmp_path / "shiboken.whl", "w") as zf:
        zf.writestr("shiboken6/__init__.py", "value = 1\n")
    with zipfile.ZipFile(tmp_path / "pyside.whl", "w") as zf:
        zf.writestr("PySide6/__init__.py", "value = 1\n")
        zf.writestr("PySide6/Qt/lib/libQt6Core_arm64-v8a.so", b"binary")
    out_zip = tmp_path / "pyside_py.zip"
    with zipfile.ZipFile(tmp_path / "shiboken.whl") as szf, zipfile.ZipFile(
        tmp_path / "pyside.whl"
    ) as pzf:
        mod.package_pyside_py_zip(
            szf, pzf, out_zip, site_packages_dir=site, pdf_stage=stage
        )
    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())
        assert "reportlab/__init__.py" in names
        assert "PIL/Image.py" in names
        assert "PIL/WebPImagePlugin.py" in names
        assert "fontTools/__init__.py" in names
        assert "reportlab/fonts/Vera.ttf" not in names
        assert not any(name.endswith(".pyd") for name in names)

    disabled_zip = tmp_path / "pyside_no_pdf.zip"
    with zipfile.ZipFile(tmp_path / "shiboken.whl") as szf, zipfile.ZipFile(
        tmp_path / "pyside.whl"
    ) as pzf:
        mod.package_pyside_py_zip(
            szf, pzf, disabled_zip, site_packages_dir=site, pdf_stage=disabled
        )
    with zipfile.ZipFile(disabled_zip) as zf:
        names = set(zf.namelist())
        assert not any(name.startswith(("reportlab/", "PIL/", "uharfbuzz/")) for name in names)


def test_android_pdf_runtime_wheel_staging_and_abi_validation(tmp_path: Path) -> None:
    mod = _load_builder()
    site = _fake_site_packages(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    with zipfile.ZipFile(
        cache / "pillow-13.0.0-0-cp314-cp314-android_24_arm64_v8a.whl", "w"
    ) as zf:
        zf.writestr("PIL/__init__.py", "")
        zf.writestr("PIL/_imaging.so", _elf_header(183) + b"\0" * 32)
        zf.writestr("PIL/_webp.so", _elf_header(183) + b"\0" * 32)
    with zipfile.ZipFile(
        cache / "uharfbuzz-0.57.0-cp311-abi3-android_24_arm64_v8a.whl", "w"
    ) as zf:
        zf.writestr("uharfbuzz/__init__.py", "")
        zf.writestr("uharfbuzz/_harfbuzz.so", _elf_header(183) + b"\0" * 32)

    stage = mod.stage_pdf_runtime(
        site,
        "arm64-v8a",
        mode="required",
        cache_dir=cache,
        extract_dir=tmp_path / "extracted",
    )
    assert stage.enabled is True
    native = dict(stage.native_modules)
    assert native["PIL._imaging"].is_file()
    assert native["PIL._webp"].is_file()
    assert native["uharfbuzz._harfbuzz"].is_file()

    (cache / "pillow-13.0.0-0-cp314-cp314-android_24_arm64_v8a.whl").unlink()
    with zipfile.ZipFile(
        cache / "pillow-12.0.0-0-cp314-cp314-android_24_arm64_v8a.whl", "w"
    ) as zf:
        zf.writestr("PIL/_imaging.so", _elf_header(183) + b"\0" * 32)
    with pytest.raises(mod.BuildConfigurationError, match="does not match"):
        mod.stage_pdf_runtime(site, "arm64-v8a", mode="required", cache_dir=cache)

    with pytest.raises(mod.BuildConfigurationError, match="no Android wheels"):
        mod.normalize_abis(["armeabi-v7a"])
    assert mod.normalize_abis(["arm64-v8a", "x86_64"]) == ("arm64-v8a", "x86_64")
    assert mod.normalize_abis(None) == ("arm64-v8a", "x86_64")
    with pytest.raises(mod.BuildConfigurationError, match="not an ELF shared library"):
        mod.stage_pdf_runtime(
            site,
            "arm64-v8a",
            mode="required",
            native_dir=_native_pdf_dir(tmp_path / "wrong", abi_machine=62),
        )
    with pytest.raises(mod.BuildConfigurationError, match="not an ELF shared library"):
        mod.stage_pdf_runtime(
            site,
            "x86_64",
            mode="required",
            native_dir=_native_pdf_dir(tmp_path / "aarch", abi_machine=183),
        )


def test_android_legal_payload_staging_and_app_zip_legal_resolution(tmp_path: Path) -> None:
    mod = _load_builder()
    fake_ndk = tmp_path / "ndk"
    (fake_ndk / "sources" / "cxx-stl" / "system").mkdir(parents=True)
    (fake_ndk / "toolchains" / "llvm" / "prebuilt" / "windows-x86_64").mkdir(parents=True)
    (fake_ndk / "NOTICE").write_text("Android NDK NOTICE test\n", encoding="utf-8")
    (fake_ndk / "sources" / "cxx-stl" / "system" / "NOTICE").write_text(
        "libc++ notice test\n", encoding="utf-8"
    )
    (fake_ndk / "toolchains" / "llvm" / "prebuilt" / "windows-x86_64" / "NOTICE").write_text(
        "toolchain notice test\n", encoding="utf-8"
    )
    assets = tmp_path / "assets"
    staged = mod.stage_legal_assets(REPO_ROOT, assets, ndk_dir=fake_ndk)
    legal = assets / "legal"

    for name in mod.LEGAL_ROOT_FILES:
        path = legal / name
        assert path.is_file() and path.stat().st_size > 0, name
        assert (assets / name).is_file()
        assert name in staged
    font_licenses = sorted((legal / "fonts").glob("*-LICENSE.txt"))
    assert len(font_licenses) == 11
    components = legal / "components"
    expected_components = (
        "Chaquopy-LICENSE.txt",
        "CPython-LICENSE.txt",
        "HarfBuzz-LICENSE.txt",
        "OpenSSL-LICENSE.txt",
        "OpenSSL-NOTICE.txt",
        "SQLite-NOTICE.txt",
        "Qt-PySide6-NOTICE.txt",
        "Shiboken6-NOTICE.txt",
        "Qt-Commercial-LicenseRef.txt",
        "ReportLab-LICENSE.txt",
        "ReportLab-BitstreamVera-LICENSE.txt",
        "ReportLab-DarkGarden-COPYING.txt",
        "ReportLab-DarkGarden-GPL-2.txt",
        "ReportLab-DarkGarden-README.txt",
        "Pillow-LICENSE.txt",
        "fontTools-LICENSE.txt",
        "fontTools-LICENSE.external.txt",
        "uharfbuzz-LICENSE.txt",
        "charset_normalizer-LICENSE.txt",
        "NDK-libc++-NOTICE.txt",
        "Bootstrap-Icons-MIT.txt",
        "PyJNIus-LICENSE.txt",
    )
    for name in expected_components:
        assert (components / name).is_file(), name
    pyjnius_license = (components / "PyJNIus-LICENSE.txt").read_text(encoding="utf-8")
    assert "MIT License" in pyjnius_license
    assert "Kivy Team" in pyjnius_license
    pillow_license = (components / "Pillow-LICENSE.txt").read_text(encoding="utf-8")
    for token in (
        "brotli",
        "freetype",
        "libjpeg-turbo",
        "libwebp",
        "openjpeg",
        "tiff-4.7.2",
        "zlib-ng",
    ):
        assert token in pillow_license.lower(), token
    assert "Bitstream Vera" in (components / "ReportLab-BitstreamVera-LICENSE.txt").read_text(
        encoding="utf-8"
    )
    assert "GNU GENERAL PUBLIC LICENSE" in (
        components / "ReportLab-DarkGarden-GPL-2.txt"
    ).read_text(encoding="utf-8")
    notices = (legal / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for token in (
        "Source Sans 3",
        "Source Serif 4",
        "Inter",
        "JetBrains Mono",
        "Bootstrap Icons",
        "PyJNIus",
        "Kivy Team",
    ):
        assert token in notices
    assert (legal / "ndk" / "NDK-NOTICE.txt").is_file()
    assert (legal / "ndk" / "NDK-libc++-NOTICE.txt").is_file()
    assert (legal / "ndk" / "NDK-toolchain-NOTICE.txt").is_file()
    manifest = json.loads((legal / "MANIFEST.json").read_text(encoding="utf-8"))
    entries = {entry["path"]: entry for entry in manifest["files"]}
    assert "LICENSE" in entries
    assert entries["LICENSE"]["bytes"] == (REPO_ROOT / "LICENSE").stat().st_size
    assert len(entries["LICENSE"]["sha256"]) == 64

    app_zip = tmp_path / "solidwriting_app.zip"
    mod.package_solidwriting_zip(REPO_ROOT, app_zip, extra_legal_dir=legal)
    with zipfile.ZipFile(app_zip) as zf:
        names = set(zf.namelist())
        assert "solidwriting/__main__.py" in names
        for name in mod.LEGAL_ROOT_FILES:
            assert name in names
        assert "legal/components/Pillow-LICENSE.txt" in names
        assert "legal/components/OpenSSL-LICENSE.txt" in names
        assert "legal/fonts/Arimo-LICENSE.txt" in names
        assert "legal/ndk/NDK-NOTICE.txt" in names
        assert not any(name.endswith((".pyc", ".pyd", ".c")) for name in names)


def test_android_manifest_gradle_identity_backup_and_abis(tmp_path: Path) -> None:
    mod = _load_builder()
    manifest_xml = mod.generate_manifest_xml(
        REPO_ROOT / "packaging" / "android" / "AndroidManifest.xml",
        version_name="1.0.0",
        version_code=1_000_000,
    )
    root = ET.fromstring(manifest_xml)
    assert "package" not in root.attrib
    assert root.attrib[f"{ANDROID_NS}versionCode"] == "1000000"
    assert root.attrib[f"{ANDROID_NS}versionName"] == "1.0.0"
    assert root.find("uses-sdk") is None
    permissions = [
        el.attrib[f"{ANDROID_NS}name"] for el in root.findall("uses-permission")
    ]
    assert permissions == ["android.permission.INTERNET"]
    application = root.find("application")
    assert application is not None
    assert application.attrib[f"{ANDROID_NS}allowBackup"] == "false"
    assert application.attrib[f"{ANDROID_NS}dataExtractionRules"] == "@xml/data_extraction_rules"
    assert application.attrib[f"{ANDROID_NS}fullBackupContent"] == "@xml/backup_rules"
    assert "io.github.berkaygediz.solidwriting.SolidWritingActivity" in manifest_xml
    assert "org.solidwriting.solidwriting" not in manifest_xml

    for xml_text in (
        mod.generate_backup_rules_xml(),
        mod.generate_data_extraction_rules_xml(),
    ):
        ET.fromstring(xml_text)
        for domain in ("root", "file", "database", "sharedpref", "external"):
            assert f'domain="{domain}"' in xml_text

    assert mod.read_repo_version(REPO_ROOT) == "2.1.1"
    assert mod.android_version_code("2.1.1") == 2_010_100
    assert mod.android_version_code("2.1.0") == 2_010_000
    assert mod.android_version_code("1.2.3", 4) == 1_020_304

    gradle = mod.generate_app_build_gradle()
    for token in (
        "applicationId = 'io.github.berkaygediz.solidwriting'",
        "namespace = 'io.github.berkaygediz.solidwriting'",
        "compileSdk = 36",
        "minSdk = 26",
        "targetSdk = 36",
        f"buildToolsVersion = '{mod.DEFAULT_BUILD_TOOLS_VERSION}'",
        f"ndkVersion = '{mod.DEFAULT_NDK_VERSION}'",
        "enableKotlin = false",
        "versionCode = 2010000",
        "versionName = '2.1.0'",
        "abiFilters.addAll(['arm64-v8a', 'x86_64'])",
        "useLegacyPackaging = true",
        "SOLIDWRITING_ANDROID_KEYSTORE",
        "SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD",
        "SOLIDWRITING_ANDROID_KEY_ALIAS",
        "SOLIDWRITING_ANDROID_KEY_PASSWORD",
        "signingConfigs.release",
        "signingConfig = signingConfigs.release",
        "debuggable = false",
        "debuggable = true",
    ):
        assert token in gradle, token
    assert "armeabi-v7a" not in gradle
    assert "debug.keystore" not in gradle
    assert "pass:android" not in gradle
    assert "package=" not in manifest_xml
    assert "uses-sdk" not in manifest_xml
    assert "extractNativeLibs" not in manifest_xml

    custom = mod.generate_app_build_gradle(
        application_id="com.example.custom",
        version_name="2.3.4",
        version_code=2030400,
        compile_sdk=35,
        target_sdk=35,
        min_sdk=24,
        abis=("arm64-v8a", "x86_64"),
    )
    assert "applicationId = 'com.example.custom'" in custom
    assert "targetSdk = 35" in custom
    assert "minSdk = 24" in custom
    assert "versionName = '2.3.4'" in custom
    assert "abiFilters.addAll(['arm64-v8a', 'x86_64'])" in custom
    assert "armeabi-v7a" not in custom


def test_android_release_signing_guard_uses_upload_keystore_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _load_builder()
    with pytest.raises(mod.SigningConfigurationError) as excinfo:
        mod.resolve_release_signing({})
    message = str(excinfo.value)
    assert "SOLIDWRITING_ANDROID_KEYSTORE" in message
    assert "Debug signing is never used for release builds" in message

    missing_file_env = {
        "SOLIDWRITING_ANDROID_KEYSTORE": str(tmp_path / "missing.jks"),
        "SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD": "store-secret",
        "SOLIDWRITING_ANDROID_KEY_ALIAS": "upload",
        "SOLIDWRITING_ANDROID_KEY_PASSWORD": "key-secret",
    }
    with pytest.raises(mod.SigningConfigurationError, match="not found"):
        mod.resolve_release_signing(missing_file_env)

    keystore = tmp_path / "upload.jks"
    keystore.write_bytes(b"test keystore")
    env = {
        "SOLIDWRITING_ANDROID_KEYSTORE": str(keystore),
        "SOLIDWRITING_ANDROID_KEYSTORE_PASSWORD": "store-secret",
        "SOLIDWRITING_ANDROID_KEY_ALIAS": "upload",
        "SOLIDWRITING_ANDROID_KEY_PASSWORD": "key-secret",
    }
    signing = mod.resolve_release_signing(env)
    assert signing.keystore == keystore
    assert signing.key_alias == "upload"
    alias_env = {
        "ANDROID_KEYSTORE": str(keystore),
        "ANDROID_KEYSTORE_PASSWORD": "store-secret",
        "ANDROID_KEY_ALIAS": "upload",
        "ANDROID_KEY_PASSWORD": "key-secret",
    }
    assert mod.resolve_release_signing(alias_env).keystore == keystore

    for name in list(env):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(mod.SigningConfigurationError):
        mod.build_apk(
            repo_root=REPO_ROOT,
            cache_dir=tmp_path / "cache",
            sdk_root=tmp_path / "sdk",
            ndk_dir=tmp_path / "ndk",
            out_apk=tmp_path / "release.aab",
            variant="release",
        )


def test_android_builder_selects_site_packages_with_pdf_stack(
    tmp_path: Path,
) -> None:
    mod = _load_builder()
    bare_repo_venv = tmp_path / "repo" / ".venv" / "Lib" / "site-packages"
    bare_repo_venv.mkdir(parents=True)
    interpreter_site = tmp_path / "interpreter-site"
    for package in mod.PDF_PURE_PACKAGES:
        (interpreter_site / package).mkdir(parents=True)
    selected = mod._select_site_packages((interpreter_site, bare_repo_venv))
    assert selected == interpreter_site
    assert mod._select_site_packages((bare_repo_venv,)) == bare_repo_venv


def test_android_gradle_toolchain_versions_wrapper_and_discovery(tmp_path: Path) -> None:
    mod = _load_builder()
    assert mod.ANDROID_GRADLE_PLUGIN_VERSION == "9.5.3"
    assert mod.GRADLE_VERSION == "9.9.4"
    assert mod.GRADLE_DISTRIBUTION_SHA256 == (
        "b2e9488498a2495d12f499d55c9a16fc48b1961ef051d384e13276e333de9f9b"
    )
    assert mod.DEFAULT_NDK_VERSION == "30.0.16248370"
    assert (mod.DEFAULT_COMPILE_SDK, mod.DEFAULT_TARGET_SDK, mod.DEFAULT_MIN_SDK) == (
        36,
        36,
        26,
    )

    root_gradle = mod.generate_root_build_gradle()
    assert "id 'com.android.application' version '9.5.3' apply false" in root_gradle
    assert "8.5.2" not in root_gradle

    wrapper = mod.generate_gradle_wrapper_properties()
    assert "gradle-9.9.4-bin.zip" in wrapper
    assert f"distributionSha256Sum={mod.GRADLE_DISTRIBUTION_SHA256}" in wrapper

    app_gradle = mod.generate_app_build_gradle(ndk_version="30.0.16248370")
    assert "ndkVersion = '30.0.16248370'" in app_gradle
    assert "buildToolsVersion = '37.0.0'" in app_gradle
    assert "enableKotlin = false" in app_gradle
    assert "JavaVersion.VERSION_17" in app_gradle
    assert "useLegacyPackaging = true" in app_gradle
    assert "noCompress.addAll(['zip'])" in app_gradle

    installs = tmp_path / "gradle_installs"
    for name in ("gradle-8.9", "gradle-9.9.4", "gradle-10.0.0-rc1"):
        bat = installs / name / "bin" / "gradle.bat"
        bat.parent.mkdir(parents=True)
        bat.write_text("@echo off\n", encoding="utf-8")
    assert mod.find_gradle_bat(installs) == installs / "gradle-9.9.4" / "bin" / "gradle.bat"
    stable_newer = installs / "gradle-10.0.0" / "bin" / "gradle.bat"
    stable_newer.parent.mkdir(parents=True)
    stable_newer.write_text("@echo off\n", encoding="utf-8")
    assert mod.find_gradle_bat(installs) == stable_newer

    prereleases = tmp_path / "gradle_prereleases"
    for name in ("gradle-10.0.0-rc2", "gradle-10.1.0-rc1"):
        bat = prereleases / name / "bin" / "gradle.bat"
        bat.parent.mkdir(parents=True)
        bat.write_text("@echo off\n", encoding="utf-8")
    assert mod.find_gradle_bat(prereleases) == (
        prereleases / "gradle-10.1.0-rc1" / "bin" / "gradle.bat"
    )

    ps1 = (
        REPO_ROOT / "packaging" / "android" / "build_windows_android.ps1"
    ).read_text(encoding="utf-8")
    assert '$NdkVersion = "30.0.16248370"' in ps1


def test_android_64bit_abi_defaults_and_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mod = _load_builder()
    assert mod.ANDROID_TARGET_ABIS == ("arm64-v8a", "x86_64")
    assert mod.ANDROID_BUILDABLE_ABIS == ("arm64-v8a", "x86_64")
    assert mod.normalize_abis(None) == ("arm64-v8a", "x86_64")
    assert mod._parse_abis(None) == ("arm64-v8a", "x86_64")
    assert mod._parse_abis("arm64-v8a, x86_64") == ("arm64-v8a", "x86_64")
    assert "armeabi-v7a" not in mod.ABI_SLUGS
    assert "armeabi-v7a" not in mod.ABI_ELF_MACHINE
    with pytest.raises(mod.BuildConfigurationError, match="no Android wheels"):
        mod.normalize_abis(["armeabi-v7a"])
    with pytest.raises(mod.BuildConfigurationError, match="no Android wheels"):
        mod.generate_app_build_gradle(abis=("armeabi-v7a",))
    with pytest.raises(mod.BuildConfigurationError, match="Unsupported Android ABI"):
        mod.normalize_abis(["mips64"])

    ps1 = (
        REPO_ROOT / "packaging" / "android" / "build_windows_android.ps1"
    ).read_text(encoding="utf-8")
    assert '$Abis = "arm64-v8a,x86_64"' in ps1

    captured: dict[str, Any] = {}

    def fake_build_apk(**kwargs: Any) -> Path:
        captured.update(kwargs)
        out = Path(kwargs["out_apk"])
        assert out.name == "SolidWriting-android-arm64-v8a-x86_64-debug.apk"
        return out

    monkeypatch.setattr(mod, "find_sdk_root", lambda explicit: tmp_path)
    monkeypatch.setattr(mod, "find_ndk_dir", lambda sdk_root, preferred: tmp_path)
    monkeypatch.setattr(mod, "read_repo_version", lambda repo_root: "1.0.0")
    monkeypatch.setattr(mod, "build_apk", fake_build_apk)
    assert mod.main([]) == 0
    assert captured["abis"] == ("arm64-v8a", "x86_64")

    assert mod.main(["--abis", "armeabi-v7a"]) == 2
    assert "no Android wheels" in capsys.readouterr().err


def test_android_pyjnius_wheel_staging_and_16k_alignment(tmp_path: Path) -> None:
    mod = _load_builder()
    assert mod.PYJNIUS_VERSION == "1.9.0"
    assert mod.PYJNIUS_NATIVE_MODULE == "jnius.jnius"
    assert mod.PYJNIUS_NATIVE_LIB == "libpyext_jnius_jnius.so"
    for abi in ("arm64-v8a", "x86_64"):
        filename, url, sha256 = mod.pyjnius_wheel_spec(abi)
        assert "pyjnius-1.9.0-cp314-cp314-android_24_" in filename
        assert abi.replace("-", "_") in filename
        assert filename in url
        assert len(sha256) == 64
    with pytest.raises(mod.BuildConfigurationError, match="Unsupported PyJNIus Android ABI"):
        mod.pyjnius_wheel_spec("armeabi-v7a")

    wheels: dict[str, Path] = {}
    for abi in ("arm64-v8a", "x86_64"):
        wheel = _fake_pyjnius_wheel(tmp_path / f"jnius-{abi}.whl", abi)
        wheels[abi] = wheel
        jni_libs = tmp_path / "jniLibs" / abi
        lib_name = mod.extract_pyjnius_native(wheel, abi, jni_libs)
        assert lib_name == mod.PYJNIUS_NATIVE_LIB
        assert (jni_libs / lib_name).is_file()
        assert (jni_libs / lib_name).read_bytes()[:4] == b"\x7fELF"

    wrong_abi = _fake_pyjnius_wheel(tmp_path / "wrong-abi.whl", "arm64-v8a", machine=62)
    with pytest.raises(mod.BuildConfigurationError, match="not a arm64-v8a ELF"):
        mod.extract_pyjnius_native(wrong_abi, "arm64-v8a", tmp_path / "bad-abi")
    assert not (tmp_path / "bad-abi" / mod.PYJNIUS_NATIVE_LIB).exists()

    misaligned = _fake_pyjnius_wheel(
        tmp_path / "misaligned.whl", "arm64-v8a", align=0x1000
    )
    with pytest.raises(mod.BuildConfigurationError, match="16 KiB page aligned"):
        mod.extract_pyjnius_native(misaligned, "arm64-v8a", tmp_path / "bad-align")
    assert not (tmp_path / "bad-align" / mod.PYJNIUS_NATIVE_LIB).exists()

    missing_pure = _fake_pyjnius_wheel(
        tmp_path / "missing-pure.whl", "arm64-v8a", include_pure=False
    )
    with pytest.raises(mod.BuildConfigurationError, match="missing required pure-Python"):
        mod.extract_pyjnius_native(missing_pure, "arm64-v8a", tmp_path / "bad-pure")

    shiboken = tmp_path / "shiboken.whl"
    pyside = tmp_path / "pyside.whl"
    with zipfile.ZipFile(shiboken, "w") as zf:
        zf.writestr("shiboken6/__init__.py", "value = 1\n")
    with zipfile.ZipFile(pyside, "w") as zf:
        zf.writestr("PySide6/__init__.py", "value = 1\n")
    out_zip = tmp_path / "pyside_py.zip"
    with zipfile.ZipFile(wheels["arm64-v8a"]) as jzf, zipfile.ZipFile(
        shiboken
    ) as szf, zipfile.ZipFile(pyside) as pzf:
        mod.package_pyside_py_zip(szf, pzf, out_zip, jnius_zf=jzf)
    with zipfile.ZipFile(out_zip) as zf:
        names = set(zf.namelist())
        for name in mod.REQUIRED_PYJNIUS_PURE_FILES:
            assert name in names
        assert not any(name.endswith(".so") for name in names)
        assert "setup_sdist.py" not in names
        assert not any(name.startswith("pyjnius-") for name in names)

    filename, _url, _sha256 = mod.pyjnius_wheel_spec("arm64-v8a")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / filename).write_bytes(b"x" * 20000)
    with pytest.raises(mod.BuildConfigurationError, match="checksum mismatch"):
        mod.resolve_pyjnius_wheel(cache, "arm64-v8a")
