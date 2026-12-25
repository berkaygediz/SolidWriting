# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Build the native Android PDF runtime extensions from pinned sources.

Produces per-ABI ``PIL/_imaging``, ``PIL/_webp`` and ``uharfbuzz/_harfbuzz``
shared objects for the Chaquopy Python 3.14 target. Static codec libraries
(libjpeg-turbo, libtiff, libwebp) are compiled with the Android NDK and linked
into the Python extensions; no prebuilt binaries are stored in the repository.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_NDK = "30.0.16248370"
ANDROID_PLATFORM = 26
PYTHON_VERSION = "3.14.8"
CHAQUOPY_BUILD = "0"
PREFIX_MAP = "-ffile-prefix-map"
PAGE_SIZE_ARGS = ("-Wl,-z,max-page-size=16384", "-Wl,-z,common-page-size=16384")
ALLOWED_NEEDED = frozenset(
    {
        "libc.so",
        "libc++_shared.so",
        "libdl.so",
        "libm.so",
        "libpython3.14.so",
        "libz.so",
    }
)


class BuildError(RuntimeError):
    """Raised when a toolchain, download, compile, link or ELF check fails."""


@dataclass(frozen=True)
class AbiSpec:
    abi: str
    clang_target: str
    triple: str
    machine: int
    chaquopy_abi: str


@dataclass(frozen=True)
class SourceSpec:
    filename: str
    url: str
    sha256: str
    topdir: str


ABIS = {
    "arm64-v8a": AbiSpec(
        "arm64-v8a", "aarch64-linux-android26", "aarch64-linux-android", 183, "arm64-v8a"
    ),
    "x86_64": AbiSpec("x86_64", "x86_64-linux-android26", "x86_64-linux-android", 62, "x86_64"),
}

SOURCES = {
    "pillow": SourceSpec(
        "pillow-13.0.0.tar.gz",
        "https://files.pythonhosted.org/packages/ce/a4/"
        "9cc30690a394a8305e8be4c9036aa16d0dfddadd09079860b582f562496d/"
        "pillow-13.0.0.tar.gz",
        "cdcd1ba258178f7356d74170c9a81ba4eab6a5d55748bc402a5a2a6fe6be3510",
        "pillow-13.0.0",
    ),
    "uharfbuzz": SourceSpec(
        "uharfbuzz-0.57.0.tar.gz",
        "https://files.pythonhosted.org/packages/e6/48/"
        "0b293baafb87b5ccfec082f427fb1e81ce4d27098a8b2ac8db6c76e07e65/"
        "uharfbuzz-0.57.0.tar.gz",
        "55136df18a9dd09fec36d1ceb77965f3108de6d86c338b3825feedb0730d84b7",
        "uharfbuzz-0.57.0",
    ),
    "libjpeg_turbo": SourceSpec(
        "libjpeg-turbo-3.2.2.tar.gz",
        "https://github.com/libjpeg-turbo/libjpeg-turbo/releases/download/3.2.2/"
        "libjpeg-turbo-3.2.2.tar.gz",
        "6d47c2b56790451c118a7a5d6a905c7a0f0ca51ba7adeaf5321f576d95ed385a",
        "libjpeg-turbo-3.2.2",
    ),
    "libtiff": SourceSpec(
        "tiff-4.7.2.tar.gz",
        "https://download.osgeo.org/libtiff/tiff-4.7.2.tar.gz",
        "672bd7d10aee4606171afb864f3570b83340f6a33e2c186dc0512f7145ffdf6a",
        "tiff-4.7.2",
    ),
    "libwebp": SourceSpec(
        "libwebp-1.6.0.tar.gz",
        "https://github.com/webmproject/libwebp/archive/refs/tags/v1.6.0.tar.gz",
        "93a852c2b3efafee3723efd4636de855b46f9fe1efddd607e1f42f60fc8f2136",
        "libwebp-1.6.0",
    ),
}

CHAQUOPY_TARGETS = {
    "arm64-v8a": SourceSpec(
        "target-3.14.8-0-arm64-v8a.zip",
        "https://repo1.maven.org/maven2/com/chaquo/python/target/"
        "3.14.8-0/target-3.14.8-0-arm64-v8a.zip",
        "13e1b17b2bd52983e13bf830a47317109f51a00ed23ecd91e8bc7d007c3f9033",
        "target-3.14.8-0-arm64-v8a.zip",
    ),
    "x86_64": SourceSpec(
        "target-3.14.8-0-x86_64.zip",
        "https://repo1.maven.org/maven2/com/chaquo/python/target/"
        "3.14.8-0/target-3.14.8-0-x86_64.zip",
        "1708385fd325d69efd95b97c2c0006840d2f6a756426e6c20b0dd6fa1bdcfe0f",
        "target-3.14.8-0-x86_64.zip",
    ),
}

IMAGING_SOURCES = ("decode", "encode", "map", "display", "outline", "path")
PILLOW_COMMON_DEFINES = (
    "-DHAVE_LIBZ=1",
    "-DHAVE_LIBJPEG=1",
    "-DHAVE_LIBTIFF=1",
    '-DPILLOW_VERSION="13.0.0"',
)


def _version_key(value: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", value)
    return tuple(int(part) for part in parts) if parts else (0,)


def _default_cache_dir() -> Path:
    system = platform.system()
    if system == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "SolidWritingAndroidCache"
    if system == "Darwin":
        return Path.home() / "Library" / "Caches" / "SolidWritingAndroidCache"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "solidwriting-android-pdf-native"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_archive(cache_dir: Path, spec: SourceSpec) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / spec.filename
    if dest.is_file():
        actual = _sha256_file(dest)
        if actual != spec.sha256:
            raise BuildError(
                f"Cached archive checksum mismatch for {dest}: expected "
                f"{spec.sha256}, got {actual}. Delete it or use --clean-cache."
            )
        return dest
    print(f"[download] {spec.filename}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(spec.url, headers={"User-Agent": "SolidWriting-build"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response, tmp.open("wb") as out:
            shutil.copyfileobj(response, out)
        actual = _sha256_file(tmp)
        if actual != spec.sha256:
            raise BuildError(
                f"Downloaded archive checksum mismatch for {spec.filename}: expected "
                f"{spec.sha256}, got {actual}"
            )
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def _find_sdk_root(explicit: Path | None) -> Path:
    if explicit is not None:
        root = explicit.expanduser()
        if not root.is_dir():
            raise BuildError(f"Android SDK directory not found: {root}")
        return root.resolve()
    candidates: list[Path] = []
    for name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        raw = os.environ.get(name)
        if raw:
            candidates.append(Path(raw))
    home = Path.home()
    if platform.system() == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(Path(local) / "Android" / "Sdk")
        candidates.append(home / "AppData" / "Local" / "Android" / "Sdk")
    elif platform.system() == "Darwin":
        candidates.append(home / "Library" / "Android" / "sdk")
    else:
        candidates.extend(
            (home / "Android" / "Sdk", Path("/opt/android-sdk"), Path("/usr/lib/android-sdk"))
        )
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.resolve()
    raise BuildError("Android SDK not found; pass --sdk or set ANDROID_HOME/ANDROID_SDK_ROOT.")


def _find_ndk(sdk_root: Path, explicit: str | None) -> Path:
    if explicit:
        candidate = Path(explicit).expanduser()
        if candidate.is_dir():
            return candidate.resolve()
        versioned = sdk_root / "ndk" / explicit
        if versioned.is_dir():
            return versioned.resolve()
        raise BuildError(f"Android NDK not found: {explicit}")
    preferred = sdk_root / "ndk" / DEFAULT_NDK
    if preferred.is_dir():
        return preferred.resolve()
    ndk_root = sdk_root / "ndk"
    if ndk_root.is_dir():
        dirs = sorted(
            (path for path in ndk_root.iterdir() if path.is_dir()),
            key=lambda path: _version_key(path.name),
            reverse=True,
        )
        if dirs:
            return dirs[0].resolve()
    raise BuildError(f"Android NDK not found under {ndk_root}; pass --ndk.")


def _find_llvm_tools(ndk_dir: Path) -> tuple[Path, Path, Path, Path]:
    prebuilt_root = ndk_dir / "toolchains" / "llvm" / "prebuilt"
    if not prebuilt_root.is_dir():
        raise BuildError(f"NDK LLVM prebuilt directory not found: {prebuilt_root}")
    host_hint = {
        "Windows": "windows",
        "Darwin": "darwin",
        "Linux": "linux",
    }.get(platform.system(), "")
    choices = sorted(path for path in prebuilt_root.iterdir() if path.is_dir())
    choices.sort(key=lambda path: host_hint not in path.name.lower())
    for base in choices:
        bin_dir = base / "bin"
        suffix = ".exe" if platform.system() == "Windows" else ""
        clang = bin_dir / f"clang{suffix}"
        clangxx = bin_dir / f"clang++{suffix}"
        readelf = bin_dir / f"llvm-readelf{suffix}"
        if clang.is_file() and clangxx.is_file() and readelf.is_file():
            return clang, clangxx, readelf, base / "sysroot"
    raise BuildError(f"NDK Clang/llvm-readelf tools not found under {prebuilt_root}")


def _find_cmake_ninja(sdk_root: Path) -> tuple[Path, Path]:
    cmake_root = sdk_root / "cmake"
    if cmake_root.is_dir():
        versions = sorted(
            (path for path in cmake_root.iterdir() if path.is_dir()),
            key=lambda path: _version_key(path.name),
            reverse=True,
        )
        for version in versions:
            suffix = ".exe" if platform.system() == "Windows" else ""
            cmake = version / "bin" / f"cmake{suffix}"
            ninja = version / "bin" / f"ninja{suffix}"
            if cmake.is_file() and ninja.is_file():
                return cmake, ninja
    cmake_which = shutil.which("cmake")
    ninja_which = shutil.which("ninja")
    if cmake_which and ninja_which:
        return Path(cmake_which), Path(ninja_which)
    raise BuildError("SDK CMake/Ninja not found; install SDK cmake or put cmake and ninja on PATH.")


def _extract_tar(archive: Path, dest: Path, topdir: str) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(dest, filter="data")
    source_dir = dest / topdir
    if not source_dir.is_dir():
        raise BuildError(f"Extracted archive {archive.name} is missing top directory {topdir}")
    return source_dir


def _extract_target_zip(archive: Path, dest: Path, chaquopy_abi: str) -> tuple[Path, Path]:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for member in zf.namelist():
            if not (
                member.startswith("include/")
                or member.startswith(f"jniLibs/{chaquopy_abi}/")
            ):
                continue
            if ".." in Path(member).parts:
                raise BuildError(f"Refusing unsafe target zip member: {member}")
            zf.extract(member, dest)
    include_dir = dest / "include" / "python3.14"
    lib_dir = dest / "jniLibs" / chaquopy_abi
    if not (include_dir / "Python.h").is_file() or not (lib_dir / "libpython3.14.so").is_file():
        raise BuildError(f"Chaquopy target archive {archive.name} is incomplete")
    return include_dir, lib_dir


def _prefix_maps(
    entries: Sequence[tuple[Path, str]],
    *,
    quote_spaces: bool = False,
) -> list[str]:
    flags: list[str] = []
    for path, replacement in entries:
        if path.is_absolute() and path.exists():
            raw = str(path.resolve())
            variants = {raw, path.resolve().as_posix()}
            for variant in sorted(variants):
                rendered = variant
                if quote_spaces and any(char.isspace() for char in variant):
                    rendered = f'"{variant}"'
                flags.append(f"{PREFIX_MAP}={rendered}={replacement}")
    return flags


def _append_log(log_path: Path, text: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


def _run_logged(
    cmd: Sequence[Any],
    *,
    cwd: Path,
    log_path: Path,
    label: str,
    env: dict[str, str] | None = None,
) -> str:
    _append_log(log_path, f"$ {' '.join(str(item) for item in cmd)}")
    result = subprocess.run(
        [str(item) for item in cmd],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout:
        _append_log(log_path, result.stdout)
    if result.stderr:
        _append_log(log_path, result.stderr)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()[-3000:]
        raise BuildError(
            f"{label} failed (exit {result.returncode}). Log: {log_path}\n{detail}"
        )
    return result.stdout


def _cmake_build(
    *,
    cmake_exe: Path,
    ninja_exe: Path,
    source_dir: Path,
    build_dir: Path,
    deps_prefix: Path,
    work_root: Path,
    toolchain: Path,
    ndk_dir: Path,
    abi: AbiSpec,
    options: Sequence[str],
    log_path: Path,
    jobs: int,
) -> None:
    build_dir.mkdir(parents=True, exist_ok=True)
    py_include_placeholder = work_root / "targets" / abi.abi / "include" / "python3.14"
    mappings = [
        (source_dir, source_dir.name),
        (work_root, "build"),
        (deps_prefix, "deps"),
        (py_include_placeholder, "python3.14"),
        (ndk_dir, "android-ndk"),
        (ndk_dir.parent.parent, "android-sdk"),
    ]
    flags = ["-fPIC", "-O2", "-g0", *_prefix_maps(mappings, quote_spaces=True)]
    prefix = " ".join(flags)
    configure = [
        cmake_exe,
        "-G",
        "Ninja",
        "-S",
        source_dir,
        "-B",
        build_dir,
        f"-DCMAKE_MAKE_PROGRAM={ninja_exe}",
        f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
        f"-DANDROID_NDK={ndk_dir}",
        f"-DANDROID_ABI={abi.abi}",
        f"-DANDROID_PLATFORM=android-{ANDROID_PLATFORM}",
        "-DANDROID_STL=c++_shared",
        "-DCMAKE_BUILD_TYPE=Release",
        "-DCMAKE_POSITION_INDEPENDENT_CODE=ON",
        f"-DCMAKE_INSTALL_PREFIX={deps_prefix}",
        "-DCMAKE_INSTALL_LIBDIR=lib",
        "-DCMAKE_INSTALL_INCLUDEDIR=include",
        f"-DCMAKE_C_FLAGS={prefix}",
        "-DCMAKE_C_FLAGS_RELEASE=-O2 -DNDEBUG",
        f"-DCMAKE_CXX_FLAGS={prefix}",
        "-DCMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG",
        *options,
    ]
    _run_logged(
        configure,
        cwd=work_root,
        log_path=log_path,
        label=f"CMake configure ({source_dir.name}, {abi.abi})",
    )
    _run_logged(
        [cmake_exe, "--build", build_dir, "--parallel", str(jobs)],
        cwd=work_root,
        log_path=log_path,
        label=f"CMake build ({source_dir.name}, {abi.abi})",
    )
    _run_logged(
        [cmake_exe, "--build", build_dir, "--target", "install"],
        cwd=work_root,
        log_path=log_path,
        label=f"CMake install ({source_dir.name}, {abi.abi})",
    )


def _check_files(paths: Sequence[Path], context: str) -> None:
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise BuildError(f"{context} did not produce expected file(s): {', '.join(missing)}")


def _build_static_codecs(
    *,
    abi: AbiSpec,
    source_dirs: dict[str, Path],
    deps_prefix: Path,
    work_root: Path,
    cmake_exe: Path,
    ninja_exe: Path,
    toolchain: Path,
    ndk_dir: Path,
    clang: Path,
    jobs: int,
) -> None:
    logs = work_root / "logs"
    lib_dir = deps_prefix / "lib"
    inc_dir = deps_prefix / "include"
    sysroot = clang.parents[1] / "sysroot"
    zlib_include = sysroot / "usr" / "include"
    zlib_library = sysroot / "usr" / "lib" / abi.triple / str(ANDROID_PLATFORM) / "libz.so"
    if not zlib_include.is_dir() or not zlib_library.is_file():
        raise BuildError(f"NDK zlib headers/library not found for {abi.abi}")

    common: dict[str, Any] = {
        "cmake_exe": cmake_exe,
        "ninja_exe": ninja_exe,
        "deps_prefix": deps_prefix,
        "work_root": work_root,
        "toolchain": toolchain,
        "ndk_dir": ndk_dir,
        "abi": abi,
        "jobs": jobs,
    }

    jpeg_opts = [
        "-DENABLE_SHARED=OFF",
        "-DENABLE_STATIC=ON",
        "-DWITH_SIMD=OFF",
        "-DWITH_TURBOJPEG=OFF",
        "-DWITH_TOOLS=OFF",
        "-DWITH_TESTS=OFF",
        "-DWITH_FUZZ=OFF",
    ]
    _cmake_build(
        **common,
        source_dir=source_dirs["libjpeg_turbo"],
        build_dir=work_root / "cmake" / abi.abi / "libjpeg-turbo",
        options=jpeg_opts,
        log_path=logs / f"{abi.abi}-libjpeg-turbo.log",
    )
    _check_files(
        [lib_dir / "libjpeg.a", inc_dir / "jpeglib.h", inc_dir / "jconfig.h"],
        "libjpeg-turbo build",
    )

    tiff_opts = [
        "-DBUILD_SHARED_LIBS=OFF",
        "-Dtiff-static=ON",
        "-Dtiff-tools=OFF",
        "-Dtiff-tests=OFF",
        "-Dtiff-contrib=OFF",
        "-Dtiff-docs=OFF",
        "-Dtiff-cxx=OFF",
        "-Dtiff-deprecated=OFF",
        "-Dzlib=ON",
        "-Dlibdeflate=OFF",
        "-Djpeg=OFF",
        "-Dwebp=OFF",
        "-Dlzma=OFF",
        "-Dzstd=OFF",
        "-Djbig=OFF",
        "-Dlerc=OFF",
        "-Dold-jpeg=OFF",
        "-Dmdi=OFF",
        f"-DZLIB_INCLUDE_DIR={zlib_include}",
        f"-DZLIB_LIBRARY={zlib_library}",
    ]
    _cmake_build(
        **common,
        source_dir=source_dirs["libtiff"],
        build_dir=work_root / "cmake" / abi.abi / "libtiff",
        options=tiff_opts,
        log_path=logs / f"{abi.abi}-libtiff.log",
    )
    _check_files(
        [lib_dir / "libtiff.a", inc_dir / "tiffio.h", inc_dir / "tiffconf.h"],
        "libtiff build",
    )

    webp_opts = [
        "-DBUILD_SHARED_LIBS=OFF",
        "-DWEBP_LINK_STATIC=ON",
        "-DWEBP_BUILD_ANIM_UTILS=OFF",
        "-DWEBP_BUILD_CWEBP=OFF",
        "-DWEBP_BUILD_DWEBP=OFF",
        "-DWEBP_BUILD_GIF2WEBP=OFF",
        "-DWEBP_BUILD_IMG2WEBP=OFF",
        "-DWEBP_BUILD_VWEBP=OFF",
        "-DWEBP_BUILD_WEBPINFO=OFF",
        "-DWEBP_BUILD_WEBPMUX=OFF",
        "-DWEBP_BUILD_EXTRAS=OFF",
        "-DWEBP_BUILD_WEBP_JS=OFF",
        "-DWEBP_BUILD_LIBWEBPMUX=ON",
        "-DWEBP_ENABLE_SIMD=ON",
        "-DWEBP_USE_THREAD=ON",
    ]
    _cmake_build(
        **common,
        source_dir=source_dirs["libwebp"],
        build_dir=work_root / "cmake" / abi.abi / "libwebp",
        options=webp_opts,
        log_path=logs / f"{abi.abi}-libwebp.log",
    )
    _check_files(
        [
            lib_dir / "libwebp.a",
            lib_dir / "libwebpdemux.a",
            lib_dir / "libwebpmux.a",
            lib_dir / "libsharpyuv.a",
            inc_dir / "webp" / "encode.h",
            inc_dir / "webp" / "decode.h",
            inc_dir / "webp" / "mux.h",
            inc_dir / "webp" / "demux.h",
        ],
        "libwebp build",
    )


def _compile_c_batch(
    *,
    clang: Path,
    target: str,
    source_dir: Path,
    files: Sequence[Path],
    obj_dir: Path,
    flags: Sequence[str],
    jobs: int,
    log_path: Path,
) -> list[Path]:
    obj_dir.mkdir(parents=True, exist_ok=True)

    def compile_one(relative: Path) -> tuple[Path, subprocess.CompletedProcess[str]]:
        obj = obj_dir / (relative.as_posix().replace("/", "__") + ".o")
        cmd = [
            str(clang),
            f"--target={target}",
            *flags,
            "-c",
            relative.as_posix(),
            "-o",
            str(obj),
        ]
        result = subprocess.run(
            cmd,
            cwd=source_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return obj, result

    objects: list[Path] = []
    log_lines: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(compile_one, item) for item in files]
        for future in futures:
            obj, result = future.result()
            log_lines.append(f"== {obj.name} rc={result.returncode}")
            if result.stdout:
                log_lines.append(result.stdout)
            if result.stderr:
                log_lines.append(result.stderr)
            if result.returncode != 0:
                _append_log(log_path, "\n".join(log_lines))
                detail = (result.stderr or result.stdout or "").strip()[-3000:]
                raise BuildError(
                    f"Compiling {obj.name} failed (exit {result.returncode}). "
                    f"Log: {log_path}\n{detail}"
                )
            objects.append(obj)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
    return objects


def _build_pillow_extensions(
    *,
    abi: AbiSpec,
    pillow_dir: Path,
    py_include: Path,
    libpython_dir: Path,
    deps_prefix: Path,
    out_dir: Path,
    work_root: Path,
    clang: Path,
    jobs: int,
) -> tuple[Path, Path]:
    logs = work_root / "logs"
    src_dir = pillow_dir / "src"
    mappings = [
        (pillow_dir, "."),
        (deps_prefix, "deps"),
        (py_include, "python3.14"),
        (work_root, "build"),
    ]
    flags = [
        "-fPIC",
        "-O2",
        "-g0",
        "-fno-strict-aliasing",
        *PILLOW_COMMON_DEFINES,
        *_prefix_maps(mappings),
        f"-I{py_include}",
        f"-I{deps_prefix / 'include'}",
        "-Isrc",
        "-Isrc/libImaging",
        "-Isrc/thirdparty",
    ]
    imaging_files = [Path("src") / "_imaging.c"]
    imaging_files.extend(Path("src") / f"{name}.c" for name in IMAGING_SOURCES)
    imaging_files.extend(
        path.relative_to(pillow_dir)
        for path in sorted((src_dir / "libImaging").glob("*.c"))
    )
    obj_dir = work_root / "obj" / abi.abi / "pillow"
    objects = _compile_c_batch(
        clang=clang,
        target=abi.clang_target,
        source_dir=pillow_dir,
        files=imaging_files,
        obj_dir=obj_dir,
        flags=flags,
        jobs=jobs,
        log_path=logs / f"{abi.abi}-pillow-compile.log",
    )
    pil_out = out_dir / abi.abi / "PIL"
    pil_out.mkdir(parents=True, exist_ok=True)
    imaging_out = pil_out / f"_imaging.cpython-314-{abi.triple}.so"
    imaging_cmd = [
        clang,
        f"--target={abi.clang_target}",
        "-shared",
        *PAGE_SIZE_ARGS,
        "-Wl,--no-undefined",
        f"-Wl,-soname,{imaging_out.name}",
        "-o",
        imaging_out,
        *objects,
        f"-L{libpython_dir}",
        "-lpython3.14",
        f"-L{deps_prefix / 'lib'}",
        "-ltiff",
        "-ljpeg",
        "-lz",
        "-lm",
        "-ldl",
    ]
    _run_logged(
        imaging_cmd,
        cwd=work_root,
        log_path=logs / f"{abi.abi}-pillow-link.log",
        label=f"PIL._imaging link ({abi.abi})",
    )

    webp_obj = _compile_c_batch(
        clang=clang,
        target=abi.clang_target,
        source_dir=pillow_dir,
        files=[
            Path("src") / "_webp.c",
            Path("src") / "libImaging" / "Mode.c",
        ],
        obj_dir=work_root / "obj" / abi.abi / "webp",
        flags=flags,
        jobs=1,
        log_path=logs / f"{abi.abi}-webp-compile.log",
    )
    webp_out = pil_out / f"_webp.cpython-314-{abi.triple}.so"
    webp_cmd = [
        clang,
        f"--target={abi.clang_target}",
        "-shared",
        *PAGE_SIZE_ARGS,
        "-Wl,--no-undefined",
        f"-Wl,-soname,{webp_out.name}",
        "-o",
        webp_out,
        *webp_obj,
        f"-L{libpython_dir}",
        "-lpython3.14",
        f"-L{deps_prefix / 'lib'}",
        "-Wl,--start-group",
        "-lwebpmux",
        "-lwebpdemux",
        "-lwebp",
        "-lsharpyuv",
        "-Wl,--end-group",
        "-lm",
        "-ldl",
    ]
    _run_logged(
        webp_cmd,
        cwd=work_root,
        log_path=logs / f"{abi.abi}-webp-link.log",
        label=f"PIL._webp link ({abi.abi})",
    )
    return imaging_out, webp_out


def _build_uharfbuzz(
    *,
    abi: AbiSpec,
    uharfbuzz_dir: Path,
    py_include: Path,
    libpython_dir: Path,
    out_dir: Path,
    work_root: Path,
    clangxx: Path,
    jobs: int,
) -> Path:
    logs = work_root / "logs"
    mappings = [
        (uharfbuzz_dir, "."),
        (py_include, "python3.14"),
        (work_root, "build"),
    ]
    flags = [
        "-fPIC",
        "-O2",
        "-g0",
        "-std=c++11",
        "-DHB_NO_MT=1",
        "-DHB_HAS_SUBSET=1",
        "-DHB_HAS_RASTER=1",
        "-DPy_LIMITED_API=0x030B0000",
        "-DHAVE_MMAP=1",
        "-DHAVE_UNISTD_H=1",
        "-DHAVE_SYS_MMAN_H=1",
        *_prefix_maps(mappings),
        f"-I{py_include}",
        "-Iharfbuzz/src",
        "-Isrc/uharfbuzz",
    ]
    obj_dir = work_root / "obj" / abi.abi / "uharfbuzz"
    obj_dir.mkdir(parents=True, exist_ok=True)
    sources = (
        Path("harfbuzz") / "src" / "harfbuzz-world.cc",
        Path("src") / "uharfbuzz" / "_harfbuzz.cpp",
    )
    objects: list[Path] = []
    log_path = logs / f"{abi.abi}-uharfbuzz-compile.log"
    for relative in sources:
        obj = obj_dir / (relative.as_posix().replace("/", "__") + ".o")
        cmd = [
            clangxx,
            f"--target={abi.clang_target}",
            *flags,
            "-c",
            relative.as_posix(),
            "-o",
            str(obj),
        ]
        _run_logged(
            cmd,
            cwd=uharfbuzz_dir,
            log_path=log_path,
            label=f"{relative.as_posix()} ({abi.abi})",
        )
        objects.append(obj)

    out_path = out_dir / abi.abi / "uharfbuzz" / f"_harfbuzz.cpython-314-{abi.triple}.so"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    link_cmd = [
        clangxx,
        f"--target={abi.clang_target}",
        "-shared",
        *PAGE_SIZE_ARGS,
        "-Wl,--no-undefined",
        f"-Wl,-soname,{out_path.name}",
        "-o",
        str(out_path),
        *objects,
        f"-L{libpython_dir}",
        "-lpython3.14",
        "-lm",
        "-ldl",
    ]
    _run_logged(
        link_cmd,
        cwd=work_root,
        log_path=logs / f"{abi.abi}-uharfbuzz-link.log",
        label=f"uharfbuzz._harfbuzz link ({abi.abi})",
    )
    return out_path


def _read_elf_info(path: Path) -> tuple[int, int, int, list[int]]:
    data = path.read_bytes()
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise BuildError(f"{path} is not an ELF file")
    _, _, _, _, _, _, _, _, _, phentsize, phnum, _, _, _ = struct.unpack_from(
        "<16sHHIQQQIHHHHHH", data, 0
    )
    elf_class = data[4]
    data_encoding = data[5]
    e_type, e_machine = struct.unpack_from("<HH", data, 16)
    if elf_class != 2 or data_encoding != 1 or e_type != 3:
        raise BuildError(
            f"{path.name} must be little-endian ELF64 DYN, got "
            f"class={elf_class} data={data_encoding} type={e_type}"
        )
    if len(data) < 64 + phentsize * phnum:
        raise BuildError(f"{path.name} has a truncated program header table")
    phoff = struct.unpack_from("<Q", data, 32)[0]
    aligns: list[int] = []
    for index in range(phnum):
        offset = phoff + index * phentsize
        p_type, _, _, _, _, _, _, p_align = struct.unpack_from("<IIQQQQQQ", data, offset)
        if p_type == 1:
            aligns.append(p_align)
    return e_machine, e_type, elf_class, aligns


def _verify_output(
    path: Path,
    *,
    abi: AbiSpec,
    init_symbol: str,
    readelf: Path,
    forbidden_paths: Sequence[Path],
) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size == 0:
        raise BuildError(f"Expected output missing or empty: {path}")
    machine, e_type, elf_class, aligns = _read_elf_info(path)
    if machine != abi.machine or e_type != 3 or elf_class != 2:
        raise BuildError(f"{path.name} has wrong ELF machine/type: {machine}/{e_type}")
    if not aligns or any(align < 0x4000 or (align & (align - 1)) != 0 for align in aligns):
        raise BuildError(f"{path.name} LOAD segments are not 16 KiB aligned: {aligns}")

    dynamic = _run_logged(
        [readelf, "-d", path],
        cwd=path.parent,
        log_path=path.parent / ".verify.log",
        label=f"llvm-readelf -d {path.name}",
    )
    needed = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", dynamic)
    if "libpython3.14.so" not in needed:
        raise BuildError(f"{path.name} does not link libpython3.14.so: {needed}")
    unexpected = sorted(set(needed) - ALLOWED_NEEDED)
    if unexpected:
        raise BuildError(f"{path.name} has unexpected NEEDED libraries: {unexpected}")

    symbols = _run_logged(
        [readelf, "--dyn-syms", path],
        cwd=path.parent,
        log_path=path.parent / ".verify.log",
        label=f"llvm-readelf --dyn-syms {path.name}",
    )
    pattern = rf"FUNC\s+GLOBAL\s+DEFAULT\s+\S+\s+{re.escape(init_symbol)}\b"
    if re.search(pattern, symbols) is None:
        raise BuildError(f"{path.name} does not export {init_symbol}")

    blob = path.read_bytes()
    for forbidden in forbidden_paths:
        if not forbidden.is_absolute():
            continue
        variants = {str(forbidden.resolve()), forbidden.resolve().as_posix()}
        for variant in variants:
            if len(variant) > 4 and variant.encode("utf-8") in blob:
                raise BuildError(f"{path.name} embeds host path {variant!r}")
    return {
        "path": path,
        "size": path.stat().st_size,
        "sha256": _sha256_file(path),
        "needed": needed,
    }


def _parse_abis(raw: str) -> list[AbiSpec]:
    names = [part.strip() for part in re.split(r"[,\s]+", raw) if part.strip()]
    if not names:
        raise BuildError("At least one ABI must be requested.")
    result: list[AbiSpec] = []
    for name in names:
        if name not in ABIS:
            raise BuildError(f"Unsupported ABI {name!r}; supported: {', '.join(ABIS)}")
        spec = ABIS[name]
        if spec not in result:
            result.append(spec)
    return result


def _prepare_source_dirs(
    cache_dir: Path, work_root: Path
) -> tuple[dict[str, Path], dict[str, tuple[Path, Path]]]:
    archives = {
        key: _ensure_archive(cache_dir, spec) for key, spec in SOURCES.items()
    }
    source_root = work_root / "src"
    source_dirs = {
        key: _extract_tar(archives[key], source_root, spec.topdir)
        for key, spec in SOURCES.items()
    }
    targets: dict[str, tuple[Path, Path]] = {}
    for abi_name, spec in CHAQUOPY_TARGETS.items():
        archive = _ensure_archive(cache_dir, spec)
        targets[abi_name] = _extract_target_zip(
            archive, work_root / "targets" / abi_name, abi_name
        )
    return source_dirs, targets


def run(args: argparse.Namespace) -> int:
    abi_specs = _parse_abis(args.abis)
    sdk_root = _find_sdk_root(args.sdk)
    ndk_dir = _find_ndk(sdk_root, args.ndk)
    clang, clangxx, readelf, _sysroot = _find_llvm_tools(ndk_dir)
    cmake_exe, ninja_exe = _find_cmake_ninja(sdk_root)
    toolchain = ndk_dir / "build" / "cmake" / "android.toolchain.cmake"
    if not toolchain.is_file():
        raise BuildError(f"Android NDK CMake toolchain not found: {toolchain}")
    cache_dir = args.cache_dir.expanduser().resolve()
    out_dir = args.out.expanduser().resolve()
    if args.clean and out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = Path(tempfile.mkdtemp(prefix="solidwriting-pdf-native-")).resolve()
    print(f"[work] {work_root}")
    keep_work = bool(args.keep_work)
    try:
        source_dirs, targets = _prepare_source_dirs(cache_dir, work_root)
        all_results: dict[str, list[dict[str, Any]]] = {}
        expected = {
            "arm64-v8a": (
                "arm64-v8a/PIL/_imaging.cpython-314-aarch64-linux-android.so",
                "arm64-v8a/PIL/_webp.cpython-314-aarch64-linux-android.so",
                "arm64-v8a/uharfbuzz/_harfbuzz.cpython-314-aarch64-linux-android.so",
            ),
            "x86_64": (
                "x86_64/PIL/_imaging.cpython-314-x86_64-linux-android.so",
                "x86_64/PIL/_webp.cpython-314-x86_64-linux-android.so",
                "x86_64/uharfbuzz/_harfbuzz.cpython-314-x86_64-linux-android.so",
            ),
        }
        for abi in abi_specs:
            print(f"[build] {abi.abi}: static codecs")
            deps_prefix = work_root / "deps" / abi.abi
            _build_static_codecs(
                abi=abi,
                source_dirs=source_dirs,
                deps_prefix=deps_prefix,
                work_root=work_root,
                cmake_exe=cmake_exe,
                ninja_exe=ninja_exe,
                toolchain=toolchain,
                ndk_dir=ndk_dir,
                clang=clang,
                jobs=args.jobs,
            )
            print(f"[build] {abi.abi}: Pillow _imaging/_webp")
            py_include, libpython_dir = targets[abi.abi]
            pillow_out_dir = out_dir
            for stale in (
                pillow_out_dir / abi.abi / "PIL",
                pillow_out_dir / abi.abi / "uharfbuzz",
            ):
                if stale.exists():
                    shutil.rmtree(stale)
            imaging_out, webp_out = _build_pillow_extensions(
                abi=abi,
                pillow_dir=source_dirs["pillow"],
                py_include=py_include,
                libpython_dir=libpython_dir,
                deps_prefix=deps_prefix,
                out_dir=pillow_out_dir,
                work_root=work_root,
                clang=clang,
                jobs=args.jobs,
            )
            print(f"[build] {abi.abi}: uharfbuzz")
            harfbuzz_out = _build_uharfbuzz(
                abi=abi,
                uharfbuzz_dir=source_dirs["uharfbuzz"],
                py_include=py_include,
                libpython_dir=libpython_dir,
                out_dir=out_dir,
                work_root=work_root,
                clangxx=clangxx,
                jobs=args.jobs,
            )
            module_paths = (
                (imaging_out, "PyInit__imaging"),
                (webp_out, "PyInit__webp"),
                (harfbuzz_out, "PyInit__harfbuzz"),
            )
            forbidden = [
                work_root,
                cache_dir,
                source_dirs["pillow"].parent,
                source_dirs["uharfbuzz"].parent,
                deps_prefix,
                py_include.parent,
                sdk_root,
                ndk_dir,
            ]
            results: list[dict[str, Any]] = []
            for module_path, init_symbol in module_paths:
                results.append(
                    _verify_output(
                        module_path,
                        abi=abi,
                        init_symbol=init_symbol,
                        readelf=readelf,
                        forbidden_paths=forbidden,
                    )
                )
            expected_rel = set(expected[abi.abi])
            actual_rel = {
                path.relative_to(out_dir).as_posix() for path, _ in module_paths
            }
            if actual_rel != expected_rel:
                raise BuildError(
                    f"{abi.abi} layout mismatch: expected {sorted(expected_rel)}, "
                    f"got {sorted(actual_rel)}"
                )
            for verify_dir in (out_dir / abi.abi / "PIL", out_dir / abi.abi / "uharfbuzz"):
                (verify_dir / ".verify.log").unlink(missing_ok=True)
            all_results[abi.abi] = results
        if not keep_work:
            shutil.rmtree(work_root, ignore_errors=True)
        print("\nBuilt Android PDF native extensions:")
        for _abi_name, results in all_results.items():
            for result in results:
                needed = ", ".join(result["needed"])
                print(
                    f"  {result['path'].relative_to(out_dir).as_posix()} | "
                    f"{result['size']} bytes | sha256={result['sha256']} | "
                    f"NEEDED=[{needed}]"
                )
        return 0
    except Exception:
        if not keep_work and work_root.exists():
            print(f"[logs kept] {work_root}", file=sys.stderr)
        raise


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--abis",
        default="arm64-v8a,x86_64",
        help="Comma-separated Android ABIs (default: arm64-v8a,x86_64)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=REPO_ROOT / "build" / "android_pdf_native",
        help="Output directory for staged native extensions",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=_default_cache_dir(),
        help="Archive download/cache directory",
    )
    parser.add_argument("--sdk", type=Path, default=None, help="Android SDK root")
    parser.add_argument(
        "--ndk",
        default=None,
        help=f"Android NDK version or path (default: {DEFAULT_NDK} or newest)",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=os.cpu_count() or 4,
        help="Parallel compile jobs for CMake/Ninja and C compilation",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove the existing output directory before building",
    )
    parser.add_argument(
        "--keep-work",
        action="store_true",
        help="Keep the temporary build directory and logs after success",
    )
    args = parser.parse_args(argv)
    if args.jobs < 1:
        print("error: --jobs must be >= 1", file=sys.stderr)
        return 2
    try:
        return run(args)
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
