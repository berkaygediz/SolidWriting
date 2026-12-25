# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Release packaging script/helper contracts for Windows, Linux and macOS.

External packagers (MakeAppx, ISCC, appimage-builder, rpmbuild, snapcraft,
flatpak-builder, flatpak) are mocked at the subprocess boundary only; staging,
manifest injection and validation operate on real generated files.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import shutil
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from tools.packaging_common import (
    LEGAL_ROOT_FILES,
    QT_LGPL_SOURCE_OFFER,
    PackagingError,
    prepare_legal_staging,
)
from tools.store_identity import (
    PLACEHOLDER_VALUES,
    STORE_ENV_VARS,
    StoreIdentity,
    StoreIdentityError,
    placeholder_store_identity,
    read_environment_store_identity,
    render_appx_manifest,
    resolve_store_identity,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FAKE_IDENTITY = StoreIdentity(
    identity_name="TestPublisher.TestApp",
    publisher="CN=TEST-PUBLISHER-ID",
    publisher_display_name="Test Publisher",
    package_family_name="TestPublisher.TestApp_0123456789abc",
    store_id="TEST-STORE-ID",
)
FAKE_ENV = {STORE_ENV_VARS[field]: getattr(FAKE_IDENTITY, field) for field in STORE_ENV_VARS}
VERSION = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()


def _load_script(name: str, relative: str) -> ModuleType:
    path = REPO_ROOT / relative
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _make_frozen_bundle(tmp_path: Path, *, executable_name: str) -> Path:
    bundle = tmp_path / "bundle"
    content = bundle / "_internal"
    fonts = content / "solidwriting" / "assets" / "fonts"
    fonts.mkdir(parents=True)
    for index in range(29):
        (fonts / f"Face-{index}.ttf").write_bytes(bytes([index + 1]) * 32)
    for index in range(11):
        (fonts / f"Face-{index}-LICENSE.txt").write_text("license\n", encoding="utf-8")
    icon = content / "solidwriting" / "assets" / "icon.png"
    shutil.copy2(REPO_ROOT / "branding" / "icon.png", icon)
    executable = bundle / executable_name
    executable.write_bytes(b"MZ" if executable_name.endswith(".exe") else b"#!/bin/sh\n")
    if not executable_name.endswith(".exe"):
        executable.chmod(0o755)
    return bundle


def _make_temp_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    for name in (*LEGAL_ROOT_FILES, "VERSION"):
        shutil.copy2(REPO_ROOT / name, repo / name)
    shutil.copy2(REPO_ROOT / QT_LGPL_SOURCE_OFFER, repo / QT_LGPL_SOURCE_OFFER)
    shutil.copytree(
        REPO_ROOT / "packaging" / "desktop" / "windows",
        repo / "packaging" / "desktop" / "windows",
    )
    shutil.copytree(
        REPO_ROOT / "packaging" / "desktop" / "linux",
        repo / "packaging" / "desktop" / "linux",
    )
    (repo / "branding").mkdir()
    for icon in ("icon.svg", "icon.png", "icon.ico"):
        shutil.copy2(REPO_ROOT / "branding" / icon, repo / "branding" / icon)
    return repo


def _write_msix_package(staging: Path, output: Path) -> None:
    files = {
        path.relative_to(staging).as_posix(): path.read_bytes()
        for path in sorted(staging.rglob("*"))
        if path.is_file()
    }
    types_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    types = ET.Element(f"{{{types_ns}}}Types")
    extensions = sorted(
        {
            Path(name).suffix.lower().lstrip(".")
            for name in files
            if Path(name).suffix
        }
    )
    for extension in extensions:
        ET.SubElement(
            types,
            f"{{{types_ns}}}Default",
            {"Extension": extension, "ContentType": "application/octet-stream"},
        )
    for name in files:
        if not Path(name).suffix:
            ET.SubElement(
                types,
                f"{{{types_ns}}}Override",
                {"PartName": "/" + name, "ContentType": "application/octet-stream"},
            )
    content_types = ET.tostring(types, encoding="utf-8", xml_declaration=True)
    block_ns = "http://schemas.microsoft.com/appx/2010/blockmap"
    blockmap = ET.Element(f"{{{block_ns}}}BlockMap")
    for name, payload in sorted(files.items()):
        entry = ET.SubElement(
            blockmap,
            f"{{{block_ns}}}File",
            {"Name": name, "Size": str(len(payload))},
        )
        size = 64 * 1024
        for offset in range(0, len(payload), size):
            chunk = payload[offset : offset + size]
            ET.SubElement(
                entry,
                f"{{{block_ns}}}Block",
                {
                    "Hash": base64.b64encode(hashlib.sha256(chunk).digest()).decode("ascii"),
                    "Size": str(len(chunk)),
                },
            )
    blockmap_bytes = ET.tostring(blockmap, encoding="utf-8", xml_declaration=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("AppxBlockMap.xml", blockmap_bytes)


class Runner:
    def __init__(self, handler: Callable[[list[str], dict[str, Any]], Any]) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self._handler = handler

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((list(command), kwargs))
        result = self._handler(list(command), kwargs)
        if isinstance(result, subprocess.CompletedProcess):
            return result
        return subprocess.CompletedProcess(list(command), 0, "ok", "")


def test_packaging_release_store_identity_placeholders_and_env_injection() -> None:
    placeholder = placeholder_store_identity()
    assert placeholder.as_dict() == PLACEHOLDER_VALUES
    assert placeholder.is_placeholder()
    assert read_environment_store_identity({}) is None
    with pytest.raises(StoreIdentityError, match="SOLIDWRITING_STORE_PUBLISHER_DISPLAY_NAME"):
        read_environment_store_identity({STORE_ENV_VARS["publisher"]: "CN=PARTIAL"})
    with pytest.raises(StoreIdentityError, match="missing Microsoft Store identity"):
        resolve_store_identity({}, require_release=True)
    assert resolve_store_identity({}) == placeholder

    env_identity = read_environment_store_identity(FAKE_ENV)
    assert env_identity == FAKE_IDENTITY
    resolved = resolve_store_identity(FAKE_ENV, require_release=True)
    assert resolved == FAKE_IDENTITY
    with pytest.raises(StoreIdentityError, match="placeholder"):
        resolve_store_identity(
            {STORE_ENV_VARS[field]: value for field, value in PLACEHOLDER_VALUES.items()},
            require_release=True,
        )

    template = (REPO_ROOT / "packaging/desktop/windows/AppxManifest.xml").read_text(
        encoding="utf-8"
    )
    rendered = render_appx_manifest(template, version=VERSION, identity=FAKE_IDENTITY)
    root = ET.fromstring(rendered)
    ns = {"f": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
    identity = root.find("f:Identity", ns)
    assert identity is not None
    assert identity.attrib["Name"] == FAKE_IDENTITY.identity_name
    assert identity.attrib["Publisher"] == FAKE_IDENTITY.publisher
    assert identity.attrib["Version"] == f"{VERSION}.0"
    assert root.findtext("f:Properties/f:PublisherDisplayName", namespaces=ns) == (
        FAKE_IDENTITY.publisher_display_name
    )
    # The committed template remains placeholders after rendering.
    assert "YourPublisher.YourApp" in template
    assert FAKE_IDENTITY.identity_name not in template


def test_packaging_release_verify_manifest_placeholders_and_fake_injection(
    tmp_path: Path,
) -> None:
    verifier = _load_script(
        "verify_package_manifest_test_target", "tools/verify_package_manifest.py"
    )
    assert verifier.run(REPO_ROOT).errors == []

    root = tmp_path / "root"
    shutil.copytree(REPO_ROOT / "packaging/desktop/windows", root / "packaging/desktop/windows")
    report = verifier.Report()
    verifier.verify_windows(root, report)
    assert report.errors == []

    manifest_path = root / "packaging/desktop/windows/AppxManifest.xml"
    template = manifest_path.read_text(encoding="utf-8")
    manifest_path.write_text(
        render_appx_manifest(template, version=VERSION, identity=FAKE_IDENTITY),
        encoding="utf-8",
        newline="\n",
    )
    injected = verifier.Report()
    verifier.verify_windows(
        root, injected, environ=FAKE_ENV, require_release_identity=True
    )
    assert injected.errors == []

    wrong = verifier.Report()
    wrong_env = dict(FAKE_ENV)
    wrong_env[STORE_ENV_VARS["publisher"]] = "CN=DIFFERENT-PUBLISHER"
    verifier.verify_windows(
        root, wrong, wrong_env, require_release_identity=True
    )
    assert any("Publisher mismatch" in error for error in wrong.errors)

    partial = verifier.Report()
    verifier.verify_windows(
        root,
        partial,
        environ={STORE_ENV_VARS["identity_name"]: FAKE_IDENTITY.identity_name},
    )
    assert any(
        "incomplete Microsoft Store identity environment" in error
        for error in partial.errors
    )


def test_packaging_release_msix_stage_layout_and_identity_requirement(tmp_path: Path) -> None:
    stage_msix = _load_script(
        "stage_msix_test_target",
        "packaging/desktop/windows/stage_msix.py",
    )
    repo = _make_temp_repo(tmp_path)
    bundle = _make_frozen_bundle(tmp_path, executable_name="SolidWriting.exe")
    staging = tmp_path / "msix-staging"

    with pytest.raises(StoreIdentityError):
        stage_msix.stage_msix(
            repo_root=repo,
            bundle=bundle,
            staging_dir=staging,
            environ={},
        )
    staged = stage_msix.stage_msix(
        repo_root=repo,
        bundle=bundle,
        staging_dir=staging,
        identity=FAKE_IDENTITY,
        version=VERSION,
    )
    assert staged.staging_dir == staging.resolve()
    manifest_text = (staging / "AppxManifest.xml").read_text(encoding="utf-8")
    assert FAKE_IDENTITY.identity_name in manifest_text
    assert FAKE_IDENTITY.publisher in manifest_text
    assert FAKE_IDENTITY.publisher_display_name in manifest_text
    for name in (*LEGAL_ROOT_FILES, "VERSION", QT_LGPL_SOURCE_OFFER, "SolidWriting.exe"):
        assert (staging / name).is_file(), name
    assert (staging / "_internal/solidwriting/assets/icon.png").is_file()
    fonts = list(staging.rglob("*.ttf"))
    licenses = [path for path in staging.rglob("*-LICENSE.txt")]
    assert len(fonts) == 29 and len(licenses) == 11
    assets = staging / "Assets"
    for name, (width, height) in stage_msix.MSIX_LOGO_SIZES.items():
        assert (assets / name).is_file()
        with Image.open(assets / name) as image:
            assert image.mode == "RGBA" and image.size == (width, height)
        for scale, factor in stage_msix.SCALE_FACTORS:
            variant = assets / f"{Path(name).stem}.scale-{scale}.png"
            assert variant.is_file()
            with Image.open(variant) as image:
                assert image.mode == "RGBA"
                assert image.size == (
                    int(width * factor + 0.5),
                    int(height * factor + 0.5),
                )
        assert any(
            path.name.startswith(f"{Path(name).stem}.")
            and "altform-unplated" in path.name
            for path in assets.iterdir()
        )
    assert not (staging / "AppxBlockMap.xml").exists()
    assert not (staging / "[Content_Types].xml").exists()


def test_packaging_release_msix_pack_invokes_makeappx_and_validates_blockmap(
    tmp_path: Path,
) -> None:
    stage_msix = _load_script(
        "stage_msix_pack_test_target",
        "packaging/desktop/windows/stage_msix.py",
    )
    build_msix = _load_script(
        "build_msix_test_target",
        "packaging/desktop/windows/build_msix.py",
    )
    repo = _make_temp_repo(tmp_path)
    bundle = _make_frozen_bundle(tmp_path, executable_name="SolidWriting.exe")
    staging = tmp_path / "staging"
    stage_msix.stage_msix(
        repo_root=repo,
        bundle=bundle,
        staging_dir=staging,
        identity=FAKE_IDENTITY,
        version=VERSION,
    )
    valid_msix = tmp_path / "prebuilt.msix"
    _write_msix_package(staging, valid_msix)
    report = build_msix.validate_msix_artifact(valid_msix)
    assert report["ttf_count"] == 29
    assert report["font_license_count"] == 11

    dist = tmp_path / "dist"
    output = dist / f"SolidWriting-{VERSION}-windows-x64.msix"
    fake_makeappx = tmp_path / "MakeAppx.exe"
    fake_makeappx.write_bytes(b"MZ")
    payload = valid_msix.read_bytes()
    build_staging = tmp_path / "build-staging"

    def handler(command: list[str], kwargs: dict[str, Any]) -> subprocess.CompletedProcess[str]:
        assert command[0] == str(fake_makeappx)
        assert command[1] == "pack"
        assert command[2] == "/d"
        assert command[3] == str(build_staging.resolve())
        assert command[4] == "/p"
        assert command[5] == str(output.resolve())
        assert command[6] == "/o"
        assert kwargs["cwd"] == str(repo.resolve())
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(payload)
        return subprocess.CompletedProcess(command, 0, "packed", "")

    runner = Runner(handler)
    built = build_msix.build_msix(
        repo_root=repo,
        bundle=bundle,
        staging_dir=build_staging,
        dist_dir=dist,
        output=output,
        makeappx=fake_makeappx,
        runner=runner,
        environ=FAKE_ENV,
        version=VERSION,
    )
    assert built == output.resolve()
    assert output.is_file()
    assert (output.with_name(output.name + ".sha256")).is_file()
    assert len(runner.calls) == 1

    with pytest.raises(PackagingError, match="MakeAppx executable not found"):
        build_msix.pack_msix(
            staging,
            dist / "missing.exe.msix",
            makeappx=tmp_path / "missing-MakeAppx.exe",
            runner=runner,
        )

    corrupt = tmp_path / "corrupt.msix"
    with zipfile.ZipFile(valid_msix) as source, zipfile.ZipFile(corrupt, "w") as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "AppxBlockMap.xml":
                data = data.replace(b'Hash="', b'Hash="AAAA', 1)
            target.writestr(info, data)
    with pytest.raises(PackagingError, match="block .* hash mismatch"):
        build_msix.validate_msix_artifact(corrupt)


def test_packaging_release_msix_blockmap_accepts_compressed_or_missing_block_size() -> None:
    import base64
    import hashlib

    build_msix = _load_script(
        "build_msix_blockmap_size_test",
        "packaging/desktop/windows/build_msix.py",
    )
    payload = b"Test"
    digest = base64.b64encode(hashlib.sha256(payload).digest()).decode("ascii")
    for size_attr in ("", ' Size="1"'):
        data = (
            '<BlockMap xmlns="http://schemas.microsoft.com/appx/2010/blockmap">'
            f'<File Name="file.bin" Size="{len(payload)}">'
            f'<Block Hash="{digest}"{size_attr}/>'
            "</File></BlockMap>"
        ).encode()
        build_msix._validate_block_map(data, {"file.bin": payload})


def test_packaging_release_inno_version_check_and_compile_invocation(tmp_path: Path) -> None:
    build_inno = _load_script(
        "build_inno_test_target",
        "packaging/desktop/windows/build_inno.py",
    )
    assert build_inno.parse_iscc_version(
        "Inno Setup Command-Line Compiler 7.1.1 (7.1.1)"
    ) == (7, 1, 1, 0)
    assert build_inno.parse_iscc_version("7.1.1\n") == (7, 1, 1, 0)
    assert build_inno.parse_iscc_version("Inno Setup 6.7.4") == (6, 7, 4, 0)
    assert build_inno.parse_iscc_version("7.2.0-preview-1\n") == (7, 2, 0, 0)
    assert build_inno.parse_iscc_version(
        "Inno Setup Command-Line Compiler 7.2.0-preview-1"
    ) == (7, 2, 0, 0)
    assert build_inno.parse_iscc_version(
        'Usage: ISCC.exe [options] script.iss -f"MyProgram-1.0"'
    ) is None
    assert build_inno.parse_iscc_version("not a version") is None

    repo = _make_temp_repo(tmp_path)
    bundle = _make_frozen_bundle(tmp_path, executable_name="SolidWriting.exe")
    prepare_legal_staging(repo, bundle)
    iscc = tmp_path / "ISCC.exe"
    iscc.write_bytes(b"MZ")
    dist = tmp_path / "dist"
    iversion = tmp_path / "iver"
    iversion.mkdir()

    version_runner = Runner(
        lambda command, kwargs: subprocess.CompletedProcess(
            command, 0, "Inno Setup Command-Line Compiler 7.1.1\n", ""
        )
    )
    assert build_inno.verify_iscc_version(iscc, runner=version_runner) == (7, 1, 1, 0)
    preview_runner = Runner(
        lambda command, kwargs: subprocess.CompletedProcess(
            command, 0, "7.2.0-preview-1\n", ""
        )
    )
    assert build_inno.verify_iscc_version(iscc, runner=preview_runner) == (7, 2, 0, 0)
    old_runner = Runner(
        lambda command, kwargs: subprocess.CompletedProcess(
            command, 0, "Inno Setup Command-Line Compiler 6.7.4.0\n", ""
        )
    )
    with pytest.raises(PackagingError, match="older than required 7.1.1"):
        build_inno.verify_iscc_version(iscc, runner=old_runner)

    def compile_handler(command: list[str], kwargs: dict[str, Any]) -> Any:
        if "--version" in command or "/?" in command or len(command) == 1:
            return subprocess.CompletedProcess(command, 0, "7.1.1\n", "")
        output = dist / f"SolidWriting-Setup-{VERSION}.exe"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"MZ" + b"\0" * 16)
        return subprocess.CompletedProcess(command, 0, "compiled", "")

    runner = Runner(compile_handler)
    built = build_inno.compile_inno(
        repo_root=repo,
        bundle=bundle,
        dist_dir=dist,
        iscc=iscc,
        runner=runner,
        version=VERSION,
    )
    assert built == dist / f"SolidWriting-Setup-{VERSION}.exe"
    compile_command = runner.calls[-1][0]
    assert compile_command[0] == str(iscc)
    assert f"/DMyAppVersion={VERSION}" in compile_command
    assert f"/O{dist.resolve()}" in compile_command
    assert f"/DBundleDir={bundle.resolve()}" in compile_command
    assert compile_command[-1].endswith("solidwriting.iss")
    iss_text = (
        repo / "packaging/desktop/windows/solidwriting.iss"
    ).read_text(encoding="utf-8")
    assert "#define BundleDir" in iss_text
    assert 'Source: "{#BundleDir}\\*"' in iss_text
    assert "OutputDir={#RepoRoot}\\dist" in (
        repo / "packaging/desktop/windows/solidwriting.iss"
    ).read_text(encoding="utf-8")

    with pytest.raises(PackagingError, match="ISCC executable not found"):
        build_inno.compile_inno(
            repo_root=repo,
            bundle=bundle,
            iscc=tmp_path / "missing-ISCC.exe",
            runner=runner,
        )
    with pytest.raises(PackagingError, match="did not create expected installer"):
        failing_runner = Runner(
            lambda command, kwargs: subprocess.CompletedProcess(command, 0, "", "")
        )
        build_inno.compile_inno(
            repo_root=repo,
            bundle=bundle,
            dist_dir=tmp_path / "empty-dist",
            iscc=iscc,
            runner=failing_runner,
            verify_version=False,
        )


def test_packaging_release_portable_zip_stages_legal_and_is_reproducible(tmp_path: Path) -> None:
    portable = _load_script(
        "build_portable_zip_test_target",
        "packaging/desktop/windows/build_portable_zip.py",
    )
    repo = _make_temp_repo(tmp_path)
    bundle = _make_frozen_bundle(tmp_path, executable_name="SolidWriting.exe")
    dist = tmp_path / "dist"
    first = portable.build_portable_zip(
        repo_root=repo, bundle=bundle, dist_dir=dist, version=VERSION
    )
    assert first.is_file()
    assert first.with_name(first.name + ".sha256").is_file()
    first_bytes = first.read_bytes()
    with zipfile.ZipFile(first) as archive:
        names = set(archive.namelist())
    prefix = f"SolidWriting-{VERSION}-windows-x64-portable/"
    for required in (*LEGAL_ROOT_FILES, "VERSION", QT_LGPL_SOURCE_OFFER, "SolidWriting.exe"):
        assert prefix + required in names
    assert any(name.endswith(".ttf") for name in names)
    second = portable.build_portable_zip(
        repo_root=repo, bundle=bundle, dist_dir=dist, version=VERSION
    )
    assert second.read_bytes() == first_bytes


def test_packaging_release_linux_tarball_stages_legal_icons_fonts(tmp_path: Path) -> None:
    linux_release = _load_script("linux_release_test_target", "tools/linux_release.py")
    repo = _make_temp_repo(tmp_path)
    bundle = _make_frozen_bundle(tmp_path, executable_name="SolidWriting")
    dist = tmp_path / "dist"
    first = linux_release.build_tarball(
        repo_root=repo, bundle=bundle, dist_dir=dist, version=VERSION
    )
    assert first.name == f"SolidWriting-{VERSION}-linux-x86_64.tar.gz"
    first_bytes = first.read_bytes()
    with tarfile.open(first, "r:gz") as archive:
        names = set(archive.getnames())
    prefix = f"SolidWriting-{VERSION}-linux-x86_64/"
    for required in (*LEGAL_ROOT_FILES, "VERSION", QT_LGPL_SOURCE_OFFER, "SolidWriting"):
        assert prefix + required in names
    assert sum(name.endswith(".ttf") for name in names) == 29
    assert sum(name.endswith("-LICENSE.txt") for name in names) == 11
    assert any(name.endswith("solidwriting/assets/icon.png") for name in names)
    second = linux_release.build_tarball(
        repo_root=repo, bundle=bundle, dist_dir=dist, version=VERSION
    )
    assert second.read_bytes() == first_bytes

    bad_bundle = _make_frozen_bundle(tmp_path / "bad", executable_name="SolidWriting")
    (bad_bundle / "tests").mkdir()
    (bad_bundle / "tests" / "test_leak.py").write_text("x", encoding="utf-8")
    with pytest.raises(PackagingError, match="forbidden files"):
        linux_release.build_tarball(
            repo_root=repo, bundle=bad_bundle, dist_dir=tmp_path / "bad-dist", version=VERSION
        )


def test_packaging_release_linux_external_channels_commands_and_staging(
    tmp_path: Path,
) -> None:
    linux_release = _load_script("linux_release_channels_test_target", "tools/linux_release.py")
    repo = _make_temp_repo(tmp_path)
    bundle = _make_frozen_bundle(tmp_path, executable_name="SolidWriting")
    dist = tmp_path / "dist"

    appimage_runner = Runner(
        lambda command, kwargs: (
            dist.mkdir(parents=True, exist_ok=True),
            (dist / f"SolidWriting-{VERSION}-x86_64.AppImage").write_bytes(b"AI"),
        )
    )
    appimage = linux_release.build_appimage(
        repo_root=repo,
        bundle=bundle,
        dist_dir=dist,
        version=VERSION,
        runner=appimage_runner,
    )
    assert appimage.name == f"SolidWriting-{VERSION}-x86_64.AppImage"
    command, kwargs = appimage_runner.calls[0]
    assert command[0] == "appimage-builder"
    assert command[1] == "--recipe"
    assert command[2].endswith("AppImageBuilder.yml")
    assert kwargs["cwd"] == str(repo.resolve())

    rpm_runner = Runner(
        lambda command, kwargs: (
            lambda topdir: (
                (topdir / "RPMS" / "x86_64").mkdir(parents=True, exist_ok=True),
                (topdir / "RPMS" / "x86_64" / f"solidwriting-{VERSION}-1.x86_64.rpm").write_bytes(
                    b"RPM"
                ),
            )
        )(
            Path(
                command[command.index("--define") + 1].split(" ", 1)[1]
                if "--define" in command
                else ""
            )
        )
    )
    rpm = linux_release.build_rpm(
        repo_root=repo,
        bundle=bundle,
        dist_dir=dist,
        version=VERSION,
        runner=rpm_runner,
    )
    assert rpm.name == f"solidwriting-{VERSION}-1.x86_64.rpm"
    rpm_command, _ = rpm_runner.calls[0]
    assert rpm_command[0] == "rpmbuild"
    assert rpm_command[1] == "-bb"
    topdir = repo / "build" / "rpm"
    sources = topdir / "SOURCES" / "SolidWriting"
    for required in (*LEGAL_ROOT_FILES, "VERSION", QT_LGPL_SOURCE_OFFER):
        assert (sources / required).is_file()
    assert (
        topdir / "SOURCES" / "usr/share/doc/solidwriting/QT_LGPL_SOURCE_OFFER.md"
    ).is_file()
    rpm_icon = (
        topdir
        / "SOURCES"
        / "usr/share/icons/hicolor/512x512/apps/io.github.berkaygediz.solidwriting.png"
    )
    assert rpm_icon.is_file()

    def snap_handler(command: list[str], kwargs: dict[str, Any]) -> Any:
        build_dir = Path(kwargs["cwd"])
        (build_dir / f"solidwriting_{VERSION}_amd64.snap").write_bytes(b"SNAP")
        return subprocess.CompletedProcess(command, 0, "ok", "")

    snap_runner = Runner(snap_handler)
    snap = linux_release.build_snap(
        repo_root=repo,
        bundle=bundle,
        dist_dir=dist,
        version=VERSION,
        runner=snap_runner,
    )
    assert snap.name == f"solidwriting_{VERSION}_amd64.snap"
    snap_command, snap_kwargs = snap_runner.calls[0]
    assert snap_command == ["snapcraft", "pack", "--destructive-mode"]
    assert Path(snap_kwargs["cwd"]) == repo / "build" / "snap"
    snap_build = repo / "build" / "snap"
    rendered = (snap_build / "snapcraft.yaml").read_text(encoding="utf-8")
    assert f'version: "{VERSION}"' in rendered
    assert "organize:" not in rendered
    assert (snap_build / "payload/opt/solidwriting/LICENSE").is_file()
    assert (snap_build / "payload/opt/solidwriting/VERSION").is_file()
    assert (snap_build / "payload/bin/solidwriting").is_file()
    assert (snap_build / "payload/usr/share/doc/solidwriting/QT_LGPL_SOURCE_OFFER.md").is_file()

    def flatpak_handler(command: list[str], kwargs: dict[str, Any]) -> Any:
        if "build-bundle" in command:
            output = Path(command[4])
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"FLATPAK")
        return subprocess.CompletedProcess(command, 0, "ok", "")

    flatpak_runner = Runner(flatpak_handler)
    flatpak = linux_release.build_flatpak(
        repo_root=repo,
        bundle=bundle,
        dist_dir=dist,
        version=VERSION,
        runner=flatpak_runner,
    )
    assert flatpak.name == f"io.github.berkaygediz.solidwriting-{VERSION}-x86_64.flatpak"
    builder_command, _ = flatpak_runner.calls[0]
    bundle_command, _ = flatpak_runner.calls[1]
    assert builder_command[0] == "flatpak-builder"
    assert "--force-clean" in builder_command
    assert str(repo / "build" / "flatpak" / "build") in builder_command
    flatpak_state = repo / "build" / "flatpak"
    assert (flatpak_state / "manifest.yml").is_file()
    assert (flatpak_state / "payload/opt/solidwriting/VERSION").is_file()
    assert (flatpak_state / "payload/bin/solidwriting").is_file()
    assert (flatpak_state / "payload/usr/share/doc/solidwriting/QT_LGPL_SOURCE_OFFER.md").is_file()
    assert bundle_command[:3] == ["flatpak", "build-bundle", "--arch=x86_64"]
    assert bundle_command[4] == str(flatpak.resolve())


def test_packaging_release_appimage_recipe_schema_shape() -> None:
    recipe = (REPO_ROOT / "packaging/desktop/linux/AppImageBuilder.yml").read_text(
        encoding="utf-8"
    )
    assert recipe.startswith("version: 1\n")
    appdir, appimage = recipe.split("\nAppDir:\n", 1)[1].split("\nAppImage:\n", 1)
    assert "app_info:" in appdir
    assert "id: io.github.berkaygediz.solidwriting" in appdir
    assert "name: SolidWriting" in appdir
    assert "icon: io.github.berkaygediz.solidwriting" in appdir
    assert f"version: {VERSION}" in appdir
    assert "exec: usr/bin/SolidWriting" in appdir
    assert "arch: x86_64" in appimage
    assert f"file_name: SolidWriting-{VERSION}-x86_64.AppImage" in appimage
    appimage_keys = {
        line.strip().split(":", 1)[0]
        for line in appimage.splitlines()
        if ":" in line
    }
    assert appimage_keys == {"arch", "file_name"}


def test_packaging_release_android_pdf_cmake_flags_quote_spaces(
    tmp_path: Path,
) -> None:
    module = _load_script(
        "build_pdf_native_android_test_target",
        "packaging/android/pdf_native/build_pdf_native_android.py",
    )
    source_dir = tmp_path / "Program Files (x86)" / "src"
    work_root = tmp_path / "Program Files (x86)" / "work"
    deps_prefix = work_root / "deps"
    ndk_dir = tmp_path / "Program Files (x86)" / "Android" / "Sdk" / "ndk" / "30.0.16248370"
    for directory in (source_dir, deps_prefix, ndk_dir):
        directory.mkdir(parents=True)
    entries = [(ndk_dir.parent.parent, "android-sdk")]
    direct = module._prefix_maps(entries)
    assert direct
    assert all('"' not in flag for flag in direct)
    escaped = module._prefix_maps(entries, quote_spaces=True)
    assert escaped
    assert all(
        '-ffile-prefix-map="' in flag and flag.endswith('"=android-sdk')
        for flag in escaped
    )

    captured: list[list[str]] = []

    def fake_run(cmd: list[Any], **kwargs: Any) -> str:
        captured.append([str(item) for item in cmd])
        return ""

    original_run_logged = module._run_logged
    module._run_logged = fake_run
    try:
        module._cmake_build(
            cmake_exe=Path("cmake"),
            ninja_exe=Path("ninja"),
            source_dir=source_dir,
            build_dir=tmp_path / "build",
            deps_prefix=deps_prefix,
            work_root=work_root,
            toolchain=tmp_path / "toolchain.cmake",
            ndk_dir=ndk_dir,
            abi=SimpleNamespace(abi="arm64-v8a"),
            options=[],
            log_path=tmp_path / "log.txt",
            jobs=2,
        )
    finally:
        module._run_logged = original_run_logged
    configure = captured[0]
    c_flags = next(item for item in configure if item.startswith("-DCMAKE_C_FLAGS="))
    assert '-ffile-prefix-map="' in c_flags
    assert '"=android-sdk' in c_flags


def test_packaging_release_linux_manifests_and_macos_script_contract() -> None:
    linux = REPO_ROOT / "packaging/desktop/linux"
    legal_tokens = (*LEGAL_ROOT_FILES, "VERSION", QT_LGPL_SOURCE_OFFER)
    for relative in (
        "build_deb.sh",
        "build_linux_packages.sh",
        "AppImageBuilder.yml",
        "solidwriting.spec",
        "snapcraft.yaml",
        "io.github.berkaygediz.solidwriting.yml",
    ):
        if relative == "build_linux_packages.sh":
            continue
        text = (linux / relative).read_text(encoding="utf-8")
        for token in ("branding/icon.svg", "branding/icon.png"):
            assert token in text, (relative, token)
        for token in legal_tokens:
            assert token in text, (relative, token)
    for script in (
        "build_appimage.py",
        "build_rpm.py",
        "build_snap.py",
        "build_flatpak.py",
        "build_tar_gz.py",
        "build_appimage.sh",
        "build_rpm.sh",
        "build_snap.sh",
        "build_flatpak.sh",
        "build_tar_gz.sh",
    ):
        assert (linux / script).is_file()
    spec = (linux / "solidwriting.spec").read_text(encoding="utf-8")
    assert "%files" in spec and "/opt/solidwriting" in spec
    assert "/usr/share/doc/solidwriting" in spec
    snap = (linux / "snapcraft.yaml").read_text(encoding="utf-8")
    assert "name: solidwriting" in snap and "confinement: strict" in snap
    flatpak = (linux / "io.github.berkaygediz.solidwriting.yml").read_text(encoding="utf-8")
    assert "app-id: io.github.berkaygediz.solidwriting" in flatpak
    assert "/app/share/icons/hicolor/512x512/apps/io.github.berkaygediz.solidwriting.png" in flatpak
    assert "cp -a opt/solidwriting/. /app/opt/solidwriting/" in flatpak
    assert "path: payload" in flatpak
    assert "pip install" not in flatpak

    macos = (REPO_ROOT / "packaging/desktop/macos/build_macos_dmg.sh").read_text(
        encoding="utf-8"
    )
    assert (
        "LEGAL_FILES=(LICENSE NOTICE THIRD_PARTY_NOTICES.md COPYING "
        "COPYING.LESSER LICENSE.PYTHON VERSION)" in macos
    )
    assert '--add-data "${legal}:."' in macos
    assert "QT_LGPL_SOURCE_OFFER.md" in macos
    assert "Contents/Resources/QT_LGPL_SOURCE_OFFER.md" in macos
    assert "codesign --force --options runtime" in macos
    assert "notarytool submit" in macos and "stapler staple" in macos
    assert "BEGIN " not in macos and "PRIVATE KEY" not in macos
