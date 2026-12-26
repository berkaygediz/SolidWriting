# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build the Linux x86_64 release package set from the canonical frozen bundle.

Channels: AppImage, DEB (shell script in packaging/desktop/linux), RPM, Snap,
Flatpak and tar.gz. External packaging tools are invoked only at the command
boundary and missing tools fail clearly; staging/legal/icon validation always
runs for real before a tool is called.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

from tools.packaging_common import (  # noqa: E402
    PackagingError,
    assert_no_forbidden_paths,
    build_deterministic_tar_gz,
    copy_tree_contents,
    prepare_legal_staging,
    read_version,
    source_qt_offer,
    validate_fonts,
    validate_frozen_bundle,
    validate_legal_payload,
    validate_legal_sources,
    validate_png_rgba,
    write_sha256sum,
)

CommandRunner = Callable[..., subprocess.CompletedProcess[str]]
APP_ID = "io.github.berkaygediz.solidwriting"
LEGAL_DOC_FILES = (
    "LICENSE",
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "COPYING",
    "COPYING.LESSER",
    "LICENSE.PYTHON",
    "VERSION",
    "QT_LGPL_SOURCE_OFFER.md",
    "copyright",
)


def _run(
    command: list[str],
    *,
    cwd: Path,
    runner: CommandRunner | None = None,
    label: str,
) -> subprocess.CompletedProcess[str]:
    execute = runner or subprocess.run
    completed = execute(
        command,
        cwd=str(cwd),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        output = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        raise PackagingError(
            f"{label} failed ({completed.returncode}): {' '.join(command)}\n{output}"
        )
    return completed


def _tool(explicit: str | Path | None, default: str, runner: CommandRunner | None) -> str:
    if explicit is not None:
        path = Path(explicit)
        if runner is None and not path.is_file():
            raise PackagingError(f"required packaging tool not found: {path}")
        return str(path)
    if runner is not None:
        return default
    found = shutil.which(default)
    if not found:
        raise PackagingError(
            f"required packaging tool {default!r} was not found on PATH"
        )
    return found


def _validate_inputs(
    repo_root: Path,
    bundle: Path,
    *,
    require_bundle: bool = True,
) -> None:
    validate_legal_sources(repo_root)
    validate_png_rgba(repo_root / "branding" / "icon.png", (512, 512))
    if require_bundle:
        stats = validate_frozen_bundle(bundle, executable_name="SolidWriting")
        validate_png_rgba(stats.runtime_icon)
        validate_fonts(bundle)


def stage_linux_payload(
    repo_root: Path,
    bundle: Path,
    destination: Path,
    *,
    version: str,
) -> None:
    """Copy the frozen bundle plus canonical legal payload into a stage root."""
    validate_frozen_bundle(bundle, executable_name="SolidWriting")
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    copy_tree_contents(bundle, destination)
    prepare_legal_staging(repo_root, destination)
    validate_legal_payload(destination)
    validate_fonts(destination)
    assert_no_forbidden_paths(destination)
    if (destination / "VERSION").read_text(encoding="utf-8").strip() != version:
        raise PackagingError("staged VERSION does not match root VERSION")


def _install_linux_docs_and_icons(
    repo_root: Path, root: Path
) -> None:
    """Place desktop/MIME/metainfo/legal/icon metadata under a package root."""
    linux = repo_root / "packaging" / "desktop" / "linux"
    applications = root / "usr" / "share" / "applications"
    scalable = root / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps"
    png_dir = root / "usr" / "share" / "icons" / "hicolor" / "512x512" / "apps"
    mime = root / "usr" / "share" / "mime" / "packages"
    metainfo = root / "usr" / "share" / "metainfo"
    docs = root / "usr" / "share" / "doc" / "solidwriting"
    for directory in (applications, scalable, png_dir, mime, metainfo, docs):
        directory.mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        linux / f"{APP_ID}.desktop", applications / f"{APP_ID}.desktop"
    )
    shutil.copy2(repo_root / "branding" / "icon.svg", scalable / f"{APP_ID}.svg")
    shutil.copy2(repo_root / "branding" / "icon.png", png_dir / f"{APP_ID}.png")
    shutil.copy2(linux / "solidwriting-mime.xml", mime / "solidwriting-mime.xml")
    shutil.copy2(linux / f"{APP_ID}.metainfo.xml", metainfo / f"{APP_ID}.metainfo.xml")
    for name in LEGAL_DOC_FILES:
        if name == "copyright":
            source = linux / "copyright"
        elif name == "QT_LGPL_SOURCE_OFFER.md":
            source = source_qt_offer(repo_root)
        else:
            source = repo_root / name
        if not source.is_file():
            raise PackagingError(f"missing Linux packaging metadata file: {source}")
        shutil.copy2(source, docs / name)


def build_tarball(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    version: str | None = None,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    _validate_inputs(repo_root, bundle)
    stage = dist_dir / f"SolidWriting-{version}-linux-x86_64"
    stage_linux_payload(repo_root, bundle, stage, version=version)
    output = dist_dir / f"SolidWriting-{version}-linux-x86_64.tar.gz"
    build_deterministic_tar_gz(
        stage,
        output,
        arcroot=f"SolidWriting-{version}-linux-x86_64",
    )
    write_sha256sum(output)
    return output


def build_appimage(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    version: str | None = None,
    runner: CommandRunner | None = None,
    tool: str | Path | None = None,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    _validate_inputs(repo_root, bundle)
    recipe = repo_root / "packaging" / "desktop" / "linux" / "AppImageBuilder.yml"
    if not recipe.is_file():
        raise PackagingError(f"missing AppImageBuilder recipe: {recipe}")
    recipe_text = recipe.read_text(encoding="utf-8")
    appdir_part = recipe_text.split("\nAppDir:\n", 1)[-1].split("\nAppImage:\n", 1)[0]
    appimage_part = recipe_text.split("\nAppImage:\n", 1)[-1]
    match = re.search(r"^\s+version:\s*(\S+)\s*$", appdir_part, re.MULTILINE)
    if match is None or match.group(1).strip("'\"") != version:
        raise PackagingError(
            "AppImageBuilder.yml version must match root VERSION " + version
        )
    expected_name = f"SolidWriting-{version}-x86_64.AppImage"
    file_match = re.search(r"^\s+file_name:\s*(\S+)\s*$", appimage_part, re.MULTILINE)
    if file_match is None or file_match.group(1).strip("'\"") != expected_name:
        raise PackagingError(
            "AppImageBuilder.yml file_name must match " + expected_name
        )
    for required in (
        "branding/icon.svg",
        "branding/icon.png",
        *LEGAL_DOC_FILES[:-1],
    ):
        if required not in recipe_text:
            raise PackagingError(
                f"AppImageBuilder.yml missing required payload entry: {required}"
            )
    command_tool = _tool(tool, "appimage-builder", runner)
    dist_dir.mkdir(parents=True, exist_ok=True)
    _run(
        [command_tool, "--recipe", str(recipe)],
        cwd=repo_root,
        runner=runner,
        label="appimage-builder",
    )
    expected_name = f"SolidWriting-{version}-x86_64.AppImage"
    candidates = (dist_dir / expected_name, repo_root / expected_name)
    produced = next((path for path in candidates if path.is_file()), None)
    if produced is None:
        raise PackagingError(
            f"appimage-builder did not produce expected {expected_name}"
        )
    output = dist_dir / expected_name
    if produced != output:
        shutil.move(str(produced), output)
    if output.stat().st_size == 0:
        raise PackagingError(f"AppImage output is empty: {output}")
    write_sha256sum(output)
    return output


def build_rpm(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    version: str | None = None,
    runner: CommandRunner | None = None,
    tool: str | Path | None = None,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    _validate_inputs(repo_root, bundle)
    spec_path = repo_root / "packaging" / "desktop" / "linux" / "solidwriting.spec"
    if not spec_path.is_file():
        raise PackagingError(f"missing RPM spec: {spec_path}")
    rpmbuild = _tool(tool, "rpmbuild", runner)
    topdir = (repo_root / "build" / "rpm").resolve()
    if topdir.exists():
        shutil.rmtree(topdir)
    for sub in ("BUILD", "BUILDROOT", "RPMS", "SOURCES", "SPECS", "SRPMS"):
        (topdir / sub).mkdir(parents=True, exist_ok=True)
    stage_linux_payload(repo_root, bundle, topdir / "SOURCES" / "SolidWriting", version=version)
    _install_linux_docs_and_icons(repo_root, topdir / "SOURCES")
    # Keep canonical source metadata layout expected by the spec %install.
    shutil.copy2(
        repo_root / "packaging" / "desktop" / "linux" / "solidwriting.spec",
        topdir / "SPECS" / "solidwriting.spec",
    )
    _run(
        [
            rpmbuild,
            "-bb",
            "--define",
            f"_topdir {topdir}",
            "--define",
            f"solidwriting_version {version}",
            str(topdir / "SPECS" / "solidwriting.spec"),
        ],
        cwd=repo_root,
        runner=runner,
        label="rpmbuild",
    )
    expected_rpm = topdir / "RPMS" / "x86_64" / f"solidwriting-{version}-1.x86_64.rpm"
    if not expected_rpm.is_file():
        raise PackagingError(
            f"rpmbuild did not produce expected RPM: {expected_rpm}"
        )
    dist_dir.mkdir(parents=True, exist_ok=True)
    output = dist_dir / expected_rpm.name
    shutil.copy2(expected_rpm, output)
    if output.stat().st_size == 0:
        raise PackagingError(f"RPM output is empty: {output}")
    write_sha256sum(output)
    return output


def build_snap(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    version: str | None = None,
    runner: CommandRunner | None = None,
    tool: str | Path | None = None,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    _validate_inputs(repo_root, bundle)
    recipe_path = repo_root / "packaging" / "desktop" / "linux" / "snapcraft.yaml"
    if not recipe_path.is_file():
        raise PackagingError(f"missing Snap recipe: {recipe_path}")
    recipe = recipe_path.read_text(encoding="utf-8")
    if not re.search(r"^name:\s*solidwriting\s*$", recipe, re.MULTILINE):
        raise PackagingError("snapcraft.yaml must declare name: solidwriting")
    snapcraft = _tool(tool, "snapcraft", runner)
    snap_build = (repo_root / "build" / "snap").resolve()
    if snap_build.exists():
        shutil.rmtree(snap_build)
    snap_build.mkdir(parents=True, exist_ok=True)
    payload = snap_build / "payload"
    stage_linux_payload(
        repo_root, bundle, payload / "opt" / "solidwriting", version=version
    )
    _install_linux_docs_and_icons(repo_root, payload)
    launcher = payload / "bin" / "solidwriting"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(
        '#!/bin/sh\nexec "$SNAP/opt/solidwriting/SolidWriting" "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    launcher.chmod(0o755)
    rendered = re.sub(
        r"^version:\s*.*$",
        f'version: "{version}"',
        recipe,
        count=1,
        flags=re.MULTILINE,
    )
    rendered_path = snap_build / "snapcraft.yaml"
    rendered_path.write_text(rendered, encoding="utf-8", newline="\n")
    _run(
        [snapcraft, "pack", "--destructive-mode"],
        cwd=snap_build,
        runner=runner,
        label="snapcraft pack",
    )
    expected_name = f"solidwriting_{version}_amd64.snap"
    produced = next(
        (
            path
            for path in (
                snap_build / expected_name,
                dist_dir / expected_name,
                repo_root / expected_name,
            )
            if path.is_file()
        ),
        None,
    )
    if produced is None:
        raise PackagingError(f"snapcraft did not produce expected {expected_name}")
    dist_dir.mkdir(parents=True, exist_ok=True)
    output = dist_dir / expected_name
    if produced != output:
        shutil.move(str(produced), output)
    if output.stat().st_size == 0:
        raise PackagingError(f"Snap output is empty: {output}")
    write_sha256sum(output)
    return output


def build_flatpak(
    *,
    repo_root: Path = REPO_ROOT,
    bundle: Path | None = None,
    dist_dir: Path | None = None,
    version: str | None = None,
    runner: CommandRunner | None = None,
    tool: str | Path | None = None,
    bundle_tool: str | Path | None = None,
) -> Path:
    repo_root = repo_root.resolve()
    version = version or read_version(repo_root)
    bundle = (bundle or repo_root / "dist" / "SolidWriting").resolve()
    dist_dir = (dist_dir or repo_root / "dist").resolve()
    _validate_inputs(repo_root, bundle)
    manifest = (
        repo_root
        / "packaging"
        / "desktop"
        / "linux"
        / f"{APP_ID}.yml"
    )
    if not manifest.is_file():
        raise PackagingError(f"missing Flatpak manifest: {manifest}")
    manifest_text = manifest.read_text(encoding="utf-8")
    for required in (
        f"app-id: {APP_ID}",
        "branding/icon.svg",
        "branding/icon.png",
        *LEGAL_DOC_FILES[:8],
    ):
        if required not in manifest_text:
            raise PackagingError(f"Flatpak manifest missing required entry: {required}")
    flatpak_builder = _tool(tool, "flatpak-builder", runner)
    flatpak = _tool(bundle_tool, "flatpak", runner)
    state = (repo_root / "build" / "flatpak").resolve()
    if state.exists():
        shutil.rmtree(state)
    build_dir = state / "build"
    repo_dir = state / "repo"
    build_dir.mkdir(parents=True, exist_ok=True)
    payload = state / "payload"
    stage_linux_payload(
        repo_root, bundle, payload / "opt" / "solidwriting", version=version
    )
    _install_linux_docs_and_icons(repo_root, payload)
    launcher = payload / "bin" / "solidwriting"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(
        '#!/bin/sh\nexec /app/opt/solidwriting/SolidWriting "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    launcher.chmod(0o755)
    rendered_manifest = state / "manifest.yml"
    rendered_manifest.write_text(manifest_text, encoding="utf-8", newline="\n")
    _run(
        [
            flatpak_builder,
            "--force-clean",
            "--disable-rofiles-fuse",
            "--default-branch=stable",
            "--repo",
            str(repo_dir),
            str(build_dir),
            str(rendered_manifest),
        ],
        cwd=state,
        runner=runner,
        label="flatpak-builder",
    )
    dist_dir.mkdir(parents=True, exist_ok=True)
    output = dist_dir / f"{APP_ID}-{version}-x86_64.flatpak"
    _run(
        [
            flatpak,
            "build-bundle",
            "--arch=x86_64",
            str(repo_dir),
            str(output),
            APP_ID,
            "stable",
        ],
        cwd=repo_root,
        runner=runner,
        label="flatpak build-bundle",
    )
    if not output.is_file() or output.stat().st_size == 0:
        raise PackagingError(f"flatpak build-bundle did not produce {output}")
    write_sha256sum(output)
    return output


def parse_channel_args(
    channel: str, argv: list[str] | None = None
) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=f"Build the SolidWriting Linux {channel} artifact"
    )
    parser.add_argument("--bundle", type=Path, default=None)
    parser.add_argument("--dist-dir", type=Path, default=None)
    parser.add_argument("--version", default=None)
    parser.add_argument("--tool", default=None, help="override external tool path")
    if channel == "flatpak":
        parser.add_argument(
            "--flatpak-tool", default=None, help="override the flatpak CLI path"
        )
    return parser.parse_args(argv)


def channel_main(channel: str, argv: list[str] | None = None) -> int:
    args = parse_channel_args(channel, argv)
    try:
        if channel == "appimage":
            output = build_appimage(
                bundle=args.bundle,
                dist_dir=args.dist_dir,
                version=args.version,
                tool=args.tool,
            )
        elif channel == "rpm":
            output = build_rpm(
                bundle=args.bundle,
                dist_dir=args.dist_dir,
                version=args.version,
                tool=args.tool,
            )
        elif channel == "snap":
            output = build_snap(
                bundle=args.bundle,
                dist_dir=args.dist_dir,
                version=args.version,
                tool=args.tool,
            )
        elif channel == "flatpak":
            output = build_flatpak(
                bundle=args.bundle,
                dist_dir=args.dist_dir,
                version=args.version,
                tool=args.tool,
                bundle_tool=args.flatpak_tool,
            )
        elif channel == "tarball":
            output = build_tarball(
                bundle=args.bundle,
                dist_dir=args.dist_dir,
                version=args.version,
            )
        else:  # pragma: no cover - caller bug
            raise PackagingError(f"unknown Linux packaging channel: {channel}")
    except (PackagingError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: linux_release.py CHANNEL [OPTIONS]", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(channel_main(sys.argv[1], sys.argv[2:]))
